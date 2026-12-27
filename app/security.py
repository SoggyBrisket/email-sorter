"""Encryption at rest: turning the PIN on and off, locking and unlocking, and where the working copy lives.

With a PIN set, on disk there is only encrypted data:
  data/sorter.db.enc        the database (kept in memory-backed storage, /dev/shm, while unlocked when the OS has it)
  config/settings.json.enc  your settings (folders, addresses, Betterbird pairing code)
  config/rules_user.json.enc your own rules
  output/*.enc              the reports
  data/ingest/*/*.eml.enc   mail pushed from Betterbird
While unlocked the database is a normal SQLite file in a private temporary folder (so searching and sorting stay fast).
It is re-encrypted every couple of minutes and on lock or quit, and the working copy is overwritten and deleted.
"""
import contextlib
import errno
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

import common
import vault

BLOB = common.ROOT / "data" / "sorter.db.enc"
PREV = BLOB.with_name(BLOB.name + ".prev")
SAVED = BLOB.with_name(BLOB.name + ".saved")   # there is an encrypted database: if it is gone, that is a loss and not a fresh start
MARKER = common.ROOT / "data" / "run.json"
INGEST = common.ROOT / "data" / "ingest"
UNFINISHED = common.ROOT / "data" / "pin-unfinished"   # "enable" or "disable": plain files may lie next to the encrypted ones. The next unlock clears that up
LOST = common.ROOT / "data" / "save-failed.txt"
STATE = {"dir": None, "sig": None, "timer": None, "stop": None, "last_checkpoint": 0, "main_ok": False, "lost": ""}
CP_LOCK = threading.RLock()   # taken before common.exclusive(), never while a database connection is open
INTERVAL = 120


# ---------- working copy ----------

def _base_dir(need=0):
    """Memory-backed storage when the OS has it (and `need` bytes free in it), else the normal temporary folder."""
    shm = "/dev/shm"   # noqa: S108 (a new private folder is made in it with mkdtemp)
    if os.name == "posix" and os.path.isdir(shm) and os.access(shm, os.W_OK):
        try:
            if shutil.disk_usage(shm).free > need:
                return shm
        except OSError:
            pass
    return tempfile.gettempdir()


def private_dir(prefix, need=0):
    """A new folder that only you can look into, for unencrypted data while the PIN is on. Delete it with wipe()."""
    return Path(tempfile.mkdtemp(prefix=prefix, dir=_base_dir(need)))


def wipe(d):
    """Overwrite and delete everything in a folder made with private_dir()."""
    for root, _dirs, files in os.walk(d):
        for f in files:
            vault.shred(os.path.join(root, f))
    shutil.rmtree(d, ignore_errors=True)


def working_db():
    if not STATE["dir"]:
        raise vault.Locked("Locked")
    db = Path(STATE["dir"]) / "sorter.db"
    if not db.exists() and _was_saved():   # a program that empties the temporary folder, for example. A new, empty one would soon be saved over the good copies
        raise RuntimeError("The open copy of your mail list was deleted by another program. Lock the app and unlock it to go back to the last save.")
    return db


def _was_saved():
    return any(p.exists() for p in (BLOB, PREV, SAVED))


def memory_backed():
    return bool(STATE["dir"]) and str(STATE["dir"]).startswith("/dev/shm")   # noqa: S108


def _sig(d):
    out = []
    for n in ("sorter.db", "sorter.db-wal"):
        try:
            st = (Path(d) / n).stat()
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


def _write_marker(d, ready=True):
    """Where the working copy is. ready=False: it is not complete yet or is being deleted, so after a crash it may only be wiped."""
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    vault.write_file(MARKER, json.dumps({"dir": str(d), "ready": ready}).encode())


def _wipe_dir(d):
    try:
        _write_marker(d, ready=False)
    except OSError:   # disk full: better forgotten than used half wiped
        _delete(MARKER)
    wipe(d)
    _delete(MARKER)


def _delete(path):
    """True when it is gone."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def _healthy(db):
    try:
        conn = sqlite3.connect(f"{Path(db).as_uri()}?mode=rw", uri=True)   # rw: never makes a new, empty one
        try:
            return conn.execute("PRAGMA quick_check").fetchone()[0] == "ok" and bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name='emails'").fetchone())
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def _leftover():
    """(folder, usable) of the working copy that a crash left behind, or (None, False)."""
    try:
        note = json.loads(MARKER.read_text())
        d = Path(note["dir"])
        if d.name.startswith("emailsorter-") and d.is_dir() and (not hasattr(os, "getuid") or os.stat(d).st_uid == os.getuid()):
            return d, note.get("ready", True)
    except Exception:
        pass
    return None, False


def _adopt_leftover():
    """The encrypted copy is up to a few minutes older than a working copy that a crash left behind. Use it if it is whole."""
    d, ready = _leftover()
    if d and ready and _healthy(d / "sorter.db"):
        return d
    if d:
        _wipe_dir(d)
    return None


def _size(*paths):
    return sum(os.path.getsize(p) for p in paths if os.path.exists(p))


def _copy_db(src, dst):
    a, b = sqlite3.connect(src, timeout=30), sqlite3.connect(dst)
    try:
        a.backup(b)
    finally:
        b.close()
        a.close()


def _fill(d):
    """Put the last saved database into the new folder d. Returns True when it came from the newest encrypted copy."""
    db, error = d / "sorter.db", None
    for p in (BLOB, PREV):
        try:
            vault.decrypt_file(p, db, "db")
            if p == PREV:
                print("The newest encrypted database is missing or damaged. The one saved before it is used.", flush=True)
            return p == BLOB
        except (OSError, vault.Corrupt) as exc:
            if not vault.damaged(exc):
                raise
            error = error or (None if isinstance(exc, FileNotFoundError) else exc)
    plain = _plain_db()
    if plain.exists() and (UNFINISHED.exists() or not error):   # setting the PIN was interrupted before the first encrypted copy
        _copy_db(plain, db)
        if not UNFINISHED.exists():
            vault.write_file(UNFINISHED, b"enable")
        return False
    if error or SAVED.exists() or next(_ingest_files(".eml.enc"), None):
        raise RuntimeError(f"The encrypted database ({BLOB}) is missing or damaged, and so is the copy saved before it. Nothing was changed. "
                           "Put one of them back from your own backup of the data folder. To start over instead, delete the data folder and config/vault.json, then import again.")
    return False   # a new vault without a database yet


def _open_workspace():
    if STATE["dir"]:
        return
    d, newest = _adopt_leftover(), False
    if not d:
        d = private_dir("emailsorter-", 3 * _size(BLOB if BLOB.exists() else PREV))
        try:
            _write_marker(d, ready=False)
            newest = _fill(d)
        except BaseException:
            _wipe_dir(d)
            raise
    try:
        _use(d, newest)
    except BaseException:
        STATE["dir"] = None
        _wipe_dir(d)
        raise
    _start_timer()


def _use(d, saved=False):
    """d is the working copy from now on. saved: the newest encrypted copy is good and holds the same."""
    _write_marker(d)
    STATE.update(dir=str(d), sig=_sig(d) if saved else None, main_ok=saved or vault.opens(BLOB, "db"))
    common.clear_caches()
    common._schema_done.clear()


def _start_timer():
    stop = threading.Event()
    STATE["stop"] = stop

    def loop():
        while not stop.wait(INTERVAL):
            try:
                checkpoint()
            except Exception:
                pass
    t = threading.Thread(target=loop, daemon=True, name="checkpoint")
    STATE["timer"] = t
    t.start()


def checkpoint(force=False):
    """Encrypt a consistent snapshot of the working database into data/sorter.db.enc."""
    with CP_LOCK:
        d = STATE["dir"]
        if not d or not vault.unlocked():
            return False
        sig = _sig(d)
        if not force and sig == STATE["sig"]:
            return False
        snap = Path(d) / "snapshot.db"
        try:
            if (Path(d) / "sorter.db").exists():
                _delete(snap)   # half a snapshot from a crash
                _copy_db(Path(d) / "sorter.db", snap)
                BLOB.parent.mkdir(parents=True, exist_ok=True)
                # .prev is only replaced by a copy known to be good, and only when the new one is completely on the disk
                vault.encrypt_file(snap, BLOB, "db", keep=PREV if STATE["main_ok"] else None)
                STATE["main_ok"] = True
                if not SAVED.exists():
                    with contextlib.suppress(OSError):
                        SAVED.touch()
            elif _was_saved():
                raise FileNotFoundError(errno.ENOENT, "the open copy was deleted by another program")
            STATE["sig"], STATE["last_checkpoint"] = sig, time.time()
            return True
        finally:
            if snap.exists():
                vault.shred(snap)


# ---------- unlock / lock ----------

def unlock(pin):
    """Raises vault.BadPin on a wrong PIN."""
    with CP_LOCK:
        vault.unlock(pin)
        try:
            _open_workspace()
        except Exception:
            vault.lock()
            raise
        try:
            with common.exclusive(5):
                _finish_on()
        except Exception as exc:   # the mail is there; the rest is tried again at the next unlock
            print("Encrypting leftover files:", exc, flush=True)
        STATE["lost"] = ""
        _delete(LOST)


def lock():
    """Save, then forget the key and delete the working copy. Always ends locked. False when the last save failed (see lost())."""
    with CP_LOCK:
        saved = True
        try:
            if vault.unlocked():
                checkpoint(force=True)
        except Exception as exc:
            saved = _sig(STATE["dir"]) == STATE["sig"]   # nothing had changed since the last save
            if not saved:
                _note_lost(exc)
        finally:
            _forget()
        return saved


def _forget():
    if STATE["stop"]:
        STATE["stop"].set()
    d, STATE["dir"] = STATE["dir"], None
    STATE.update(timer=None, stop=None, sig=None, main_ok=False)
    try:
        if d:
            _wipe_dir(d)
    finally:
        vault.lock()
        common.clear_caches()
        common._schema_done.clear()


def _note_lost(exc):
    when = time.strftime(" (%Y-%m-%d %H:%M)", time.localtime(STATE["last_checkpoint"])) if STATE["last_checkpoint"] else ""
    STATE["lost"] = f"The last save before locking failed ({getattr(exc, 'strerror', None) or type(exc).__name__}). Changes since the save before it{when} are lost.{' Is the disk full?' if getattr(exc, 'errno', None) == errno.ENOSPC else ''}"
    print(STATE["lost"], flush=True)
    try:
        vault.write_file(LOST, STATE["lost"].encode("utf-8"))
    except OSError:
        pass


def lost():
    """For the PIN screen: what the last lock or quit could not save, or "". Gone after the next unlock."""
    if not STATE["lost"]:
        try:
            STATE["lost"] = LOST.read_text(encoding="utf-8")[:500]
        except OSError:
            pass
    return STATE["lost"]


# ---------- mail files pushed from Betterbird ----------

def store_eml(folder, name, raw):
    """Save a raw message under folder; encrypted when a PIN is set. Returns the path."""
    folder = Path(folder)
    with common.writing():
        folder.mkdir(parents=True, exist_ok=True)
        if vault.enabled():
            p = folder / (name + ".enc")
            if not vault.opens(p, "eml"):   # not there, or made with the key of a PIN that is gone
                tmp = folder / (name + ".enc.tmp")
                tmp.write_bytes(vault.encrypt_bytes(raw, "eml"))
                os.replace(tmp, p)
            return p
        p = folder / name
        if not p.exists():
            p.write_bytes(raw)
        return p


def load_file(path):
    """Bytes of a mail file, decrypting it if it is one of ours."""
    data = Path(path).read_bytes()
    return vault.decrypt_bytes(data, "eml") if str(path).endswith(".enc") else data


# ---------- turning the PIN on and off ----------

def _plain_db():
    return common.resolve_path(common.load_settings()["db_path"])


def _ingest_files(suffix):
    for root, _dirs, files in os.walk(INGEST):
        for f in files:
            if f.endswith(suffix):
                yield Path(root) / f


def _enc(p):
    return p.with_name(p.name + ".enc")


def _shred_db(path):
    for extra in ("", "-wal", "-shm", "-journal"):
        vault.shred(str(path) + extra)


def _own_file(src, folders):
    """The unencrypted path under data/ingest that a stored path means, or None. An older row can hold it in other words: other slashes or
    letter case (Windows), through a link, or from before the app's folder was moved. folders: a cache for the caller to keep."""
    folder, _, name = src.replace("\\", "/").rpartition("/")
    if folder not in folders:
        real, base = os.path.realpath(folder), os.path.realpath(INGEST)
        at = folder.lower().rfind("/data/ingest/")
        if os.path.normcase(real).startswith(os.path.normcase(base) + os.sep):
            folders[folder] = INGEST / real[len(base) + 1:]
        else:
            folders[folder] = INGEST / folder[at + 13:] if at >= 0 and ".." not in folder.split("/") else None
    if folders[folder] is None:
        return None
    return folders[folder] / (name[:-4] if name.endswith(".enc") else name)


def _own_rows(conn, suffix):
    """{normcase(path of the unencrypted file): [ids]} for the mails in data/ingest whose stored path ends with suffix."""
    out, folders = {}, {}
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='emails'").fetchone():
        for i, src in conn.execute("SELECT id, src FROM emails WHERE src LIKE ?", ("%" + suffix,)):
            p = _own_file(src, folders)
            if p:
                out.setdefault(os.path.normcase(p), []).append(i)
    return out


def _batches(files, count=1000, size=200_000_000):
    out, total = [], 0
    for p in files:
        out.append(p)
        total += p.stat().st_size
        if len(out) >= count or total >= size:
            yield out
            out, total = [], 0
    if out:
        yield out


def _set_aside():
    """Without a PIN there is no key for these: config/vault.json was deleted by hand. Nothing may mistake them for its own."""
    for p in [BLOB, PREV] + [common.CONFIG_DIR / (n + x) for n in common.PRIVATE for x in (".enc", ".enc.bak")]:
        if p.exists():
            os.replace(p, p.with_name(p.name + ".old"))


@contextlib.contextmanager
def _plain_errors():
    """A full disk or a file in use gets a sentence. Without this, "access denied" would look like a wrong PIN (server._dispatch)."""
    try:
        yield
    except OSError as exc:
        raise RuntimeError(f"The PIN could not be changed, and nothing is lost: {exc.strerror or exc}. Try again in a moment.") from exc


@_plain_errors()
def enable(pin, log=lambda m: None):
    """Set a PIN and encrypt everything that is on disk. Nothing is deleted until its encrypted copy has been checked.
    If it is interrupted, the next unlock finishes it (_finish_on)."""
    if vault.enabled():
        raise RuntimeError("A PIN is already set.")
    vault.check_pin_rules(pin)
    if not vault.available():
        raise RuntimeError("The 'cryptography' package is not installed and could not be downloaded.")
    with CP_LOCK, common.exclusive():
        if vault.enabled():
            raise RuntimeError("A PIN is already set.")
        finish_off()
        if vault.OFF.exists():
            raise RuntimeError("Files of the PIN you removed before could not be deleted yet. Restart the app and try again.")
        plain_db = _plain_db()
        _set_aside()
        UNFINISHED.parent.mkdir(parents=True, exist_ok=True)
        vault.write_file(UNFINISHED, b"enable")
        try:
            log("Creating the key")
            vault.create(pin)
            d = private_dir("emailsorter-", 3 * _size(plain_db))
            STATE["dir"] = str(d)
            _write_marker(d, ready=False)
            if plain_db.exists():
                log("Encrypting the database")
                _copy_db(plain_db, d / "sorter.db")
            _use(d)
            checkpoint(force=True)
            if plain_db.exists():  # check the encrypted copy opens and is a healthy database before touching the original
                probe = d / "probe.db"
                vault.decrypt_file(BLOB, probe, "db")
                ok = _healthy(probe)
                vault.shred(probe)
                if not ok:
                    raise RuntimeError("The encrypted database failed its check. Nothing was deleted.")
        except Exception:   # nothing unencrypted was touched yet: back to no PIN
            _forget()
            if vault.enabled():
                vault.retire()
                finish_off()
            else:
                _delete(UNFINISHED)
            raise
        _start_timer()
        try:
            _finish_on(log)
        except Exception as exc:
            raise RuntimeError(f"The PIN is set, but not everything is encrypted yet: {exc}. The rest is done the next time you unlock.") from exc


def _finish_on(log=lambda m: None):
    """With the PIN on: encrypt what is still unencrypted, and destroy unencrypted copies. This is the main part of enable(), it tidies up after a
    disable() that failed, and it runs at every unlock in case either was interrupted (or an older version left mail behind).
    Call it with the vault open and inside common.exclusive()."""
    settings = common.load_settings()
    todo = UNFINISHED.read_text() if UNFINISHED.exists() else ""
    gone = []

    def destroy(p):
        vault.shred(p)
        gone.append(p)
    log("Encrypting settings and rules")
    for name in sorted(common.PRIVATE):
        p, purpose = common.CONFIG_DIR / name, "cfg|" + name
        if p.exists():
            if not vault.opens(_enc(p), purpose) and not vault.opens(common._bak_path(_enc(p)), purpose):
                vault.encrypt_file(p, _enc(p), purpose)
            destroy(p)
        for extra in (p.with_name(name + ".bak"), p.with_name(name + ".tmp"), p.with_suffix(".tmp")):
            if extra.exists():
                destroy(extra)
    common.clear_caches()
    out = common.resolve_path(settings["output_dir"])
    if todo and out.exists():
        log("Encrypting reports")
        for p in list(out.iterdir()):
            if p.name.endswith((".md.tmp", ".xml.tmp")) and _enc(p.with_name(p.name[:-4])).exists():
                destroy(p)
            elif p.suffix in (".md", ".xml") and p.is_file() and (todo == "enable" or _enc(p).exists()):   # after a disable(), one without an encrypted copy is yours
                if not vault.opens(_enc(p), "out|" + p.name):
                    vault.encrypt_file(p, _enc(p), "out|" + p.name)
                destroy(p)
    log("Encrypting mail pushed from Betterbird")
    for p in list(_ingest_files(".tmp")):
        destroy(p)
    db = working_db()
    conn = sqlite3.connect(db, timeout=30) if db.exists() else None
    try:
        rows = _own_rows(conn, ".eml") if conn else {}

        def move(files):
            new = [(str(_enc(p)), i) for p in files for i in rows.pop(os.path.normcase(p), ())]
            if new:
                conn.executemany("UPDATE emails SET src=? WHERE id=?", new)
                conn.commit()
            checkpoint(force=bool(new))
        for batch in _batches(list(_ingest_files(".eml"))):
            for p in batch:
                if not vault.opens(_enc(p), "eml"):
                    vault.encrypt_file(p, _enc(p), "eml")
            move(batch)   # the new paths are in the encrypted database before the first file is destroyed
            for p in batch:
                destroy(p)
        if rows:   # the unencrypted file is gone, but the database never heard of the new one
            move([p.with_name(p.name[:-4]) for p in _ingest_files(".eml.enc") if os.path.normcase(str(p)[:-4]) in rows])
    finally:
        if conn:
            conn.close()
    plain_db = _plain_db()
    if todo and plain_db.exists():
        checkpoint(force=True)
        if not vault.opens(BLOB, "db"):
            raise RuntimeError("the encrypted database failed its check")
    if todo:
        for p in (plain_db, Path(str(plain_db) + ".tmp")):
            _shred_db(p)
            gone.append(p)
    for p in [BLOB, MARKER, LOST, UNFINISHED, vault.VAULT_FILE] + [_enc(common.CONFIG_DIR / n) for n in common.PRIVATE]:
        _delete(p.with_name(p.name + ".tmp"))   # half written when the app was killed
    if any(p.exists() for p in gone):
        raise RuntimeError("some unencrypted files could not be deleted (is another program using them?)")
    _delete(UNFINISHED)


@_plain_errors()
def disable(pin, log=lambda m: None):
    """Remove the PIN. Every plain file is written and checked first, while the PIN still works. Only then the PIN goes, and the encrypted files last.
    Interrupted before that point, the next unlock removes the plain files again; after it, the next start deletes the encrypted ones."""
    with CP_LOCK, common.exclusive():
        if not vault.enabled():
            raise RuntimeError("No PIN is set.")
        vault.verify_pin(pin)
        vault.require()
        import ingest
        ingest.drop_sessions()
        checkpoint(force=True)
        if not UNFINISHED.exists():
            vault.write_file(UNFINISHED, b"disable")
        try:
            _write_plain(log)
            vault.retire()
        except Exception as why:
            try:
                _finish_on()
            except Exception as exc:   # the next unlock tries again
                print("Removing the unencrypted copies again:", exc, flush=True)
            if isinstance(why, OSError):
                raise RuntimeError(f"The PIN was not removed, and nothing is lost: {why.strerror or why}.") from why
            raise
        _forget()
        try:
            finish_off()
        except Exception as exc:   # the PIN is off and everything is there as plain files; the next start tries again
            print("Deleting the encrypted files:", exc, flush=True)


def _write_plain(log):
    settings = common.load_settings()
    target, out = common.resolve_path(settings["db_path"]), common.resolve_path(settings["output_dir"])

    def refuse(enc):
        raise RuntimeError(f"{enc} is damaged, so the PIN was not removed. Move that file somewhere else and try again.")

    def plain(enc, purpose):
        try:
            vault.decrypt_file(enc, enc.with_name(enc.name[:-4]), purpose)
            return True
        except vault.Corrupt:
            return False
    log("Decrypting mail")
    damaged = [enc for enc in list(_ingest_files(".eml.enc")) if not plain(enc, "eml")]
    if damaged:   # one that no email in the list uses (left without its key by an older version) stays where it is and stops nothing
        conn = sqlite3.connect(working_db(), timeout=30)
        try:
            used = _own_rows(conn, ".eml.enc")
        finally:
            conn.close()
        for enc in damaged:
            if os.path.normcase(str(enc)[:-4]) in used:
                refuse(enc)
    log("Decrypting settings and reports")
    for name in sorted(common.PRIVATE):
        try:
            text = common.read_text(common.CONFIG_DIR / name)   # from the .bak if that is the good one
        except vault.Corrupt:
            raise RuntimeError(f"{name}.enc is damaged, so the PIN was not removed. Move that file (in the config folder) somewhere else and try again.")
        if text is not None:
            vault.write_file(common.CONFIG_DIR / name, text.encode("utf-8"))
    for enc in list(out.iterdir()) if out.exists() else []:
        if enc.name.endswith((".md.enc", ".xml.enc")) and not plain(enc, "out|" + enc.name[:-4]):
            refuse(enc)
    log("Decrypting the database")
    if not working_db().exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(target) + ".tmp")
    _shred_db(tmp)
    _copy_db(working_db(), tmp)   # nobody writes any more, so this has every last change
    conn = sqlite3.connect(tmp)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")   # one single file, so that it can be moved
        rows = _own_rows(conn, ".eml.enc")
        conn.executemany("UPDATE emails SET src=? WHERE id=?", [(str(p), i) for p in _ingest_files(".eml") for i in rows.get(os.path.normcase(p), ())])
        conn.commit()
        if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("The decrypted database failed its check, so the PIN was not removed.")
    finally:
        conn.close()
    with open(tmp, "r+b") as f:
        os.fsync(f.fileno())
    _shred_db(target)   # an old -wal next to the new file would damage it
    os.replace(tmp, target)
    vault.sync_dir(target.parent)


def finish_off():
    """With the PIN removed: delete the encrypted files whose plain file is there, and at the very end the key. After a crash, common.connect() calls it."""
    if vault.enabled() or not vault.OFF.exists():
        return
    d, _ready = _leftover()
    if d:
        _wipe_dir(d)
    settings = common.load_settings()
    out = common.resolve_path(settings["output_dir"])
    plain = [common.CONFIG_DIR / n for n in common.PRIVATE] + [p.with_name(p.name[:-4]) for p in _ingest_files(".eml.enc")]
    plain += [p.with_name(p.name[:-4]) for p in out.iterdir() if p.name.endswith((".md.enc", ".xml.enc"))] if out.exists() else []
    old = [_enc(p).with_name(p.name + x) for p in plain if p.exists() for x in (".enc", ".enc.bak", ".enc.tmp")]
    if _plain_db().exists():
        old += [BLOB, PREV, BLOB.with_name(BLOB.name + ".tmp")]
    old += [SAVED, LOST, UNFINISHED, MARKER]
    if all([_delete(p) for p in old]):   # a list: all are tried
        _delete(vault.OFF)


def change_pin(old, new):
    with CP_LOCK:   # not while the PIN is being removed
        if not vault.enabled():
            raise RuntimeError("No PIN is set.")
        vault.change_pin(old, new)
