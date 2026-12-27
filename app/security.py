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
LOST = common.ROOT / "data" / "save-failed.txt"
STATE = {"dir": None, "sig": None, "timer": None, "stop": None, "last_checkpoint": 0, "main_ok": False, "lost": ""}
CP_LOCK = threading.RLock()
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
    if error or SAVED.exists() or _all_ingest_files(".eml.enc"):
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
    folder.mkdir(parents=True, exist_ok=True)
    if vault.enabled():
        p = folder / (name + ".enc")
        if not p.exists():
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


def _all_ingest_files(suffix):
    base = common.ROOT / "data" / "ingest"
    return [p for p in base.rglob("*") if p.is_file() and p.name.endswith(suffix)] if base.exists() else []


def enable(pin, log=lambda m: None):
    """Set a PIN and encrypt everything that is on disk. Nothing is deleted until its encrypted copy has been checked."""
    if vault.enabled():
        raise RuntimeError("A PIN is already set.")
    vault.check_pin_rules(pin)
    if not vault.available():
        raise RuntimeError("The 'cryptography' package is not installed and could not be downloaded.")
    plain_db = _plain_db()
    settings = common.load_settings()
    log("Creating the key")
    vault.create(pin)
    try:
        d = Path(tempfile.mkdtemp(prefix="emailsorter-", dir=_base_dir()))
        if plain_db.exists():
            log("Encrypting the database")
            src, dst = sqlite3.connect(plain_db, timeout=30), sqlite3.connect(d / "sorter.db")
            src.backup(dst)
            src.close(); dst.close()
        STATE["dir"] = str(d)
        STATE["sig"] = _sig(d)
        _write_marker(d)
        common.clear_caches()
        common._schema_done.clear()
        checkpoint(force=True)
        if BLOB.exists():  # check the encrypted copy opens and is a healthy database before touching the original
            probe = d / "probe.db"
            vault.decrypt_file(BLOB, probe, "db")
            ok = sqlite3.connect(probe).execute("PRAGMA quick_check").fetchone()[0] == "ok"
            vault.shred(probe)
            if not ok:
                raise RuntimeError("The encrypted database failed its check. Nothing was deleted.")
        for suffix in ("", "-wal", "-shm"):
            f = Path(str(plain_db) + suffix)
            if f.exists():
                vault.shred(f)
        log("Encrypting settings and rules")
        for name in common.PRIVATE:
            p = common.CONFIG_DIR / name
            if p.exists():
                common.write_text(p, p.read_text(encoding="utf-8"))
        log("Encrypting reports")
        out = common.resolve_path(settings["output_dir"])
        if out.exists():
            for p in list(out.iterdir()):
                if p.is_file() and p.suffix in (".md", ".xml"):
                    common.write_output(p.name, p.read_text(encoding="utf-8"))
        log("Encrypting mail pushed from Betterbird")
        conn = common.connect(check=False)
        for p in _all_ingest_files(".eml"):
            new = p.with_name(p.name + ".enc")
            vault.encrypt_file(p, new, "eml")
            conn.execute("UPDATE emails SET src=? WHERE src=?", (str(new), str(p)))
            vault.shred(p)
        conn.commit()
        conn.close()
        checkpoint(force=True)
        _start_timer()
    except Exception:
        # leave the vault in place if the database is already protected, otherwise back out
        if not BLOB.exists():
            lock()
            vault.remove_vault_file()
        raise


def disable(pin, log=lambda m: None):
    """Remove the PIN and write everything back as plain files."""
    vault.verify_pin(pin)
    checkpoint(force=True)
    settings = common.load_settings()
    target = common.resolve_path(settings["db_path"])
    out_dir = common.resolve_path(settings["output_dir"])
    texts = {n: common.read_text(common.CONFIG_DIR / n) for n in common.PRIVATE if (common.CONFIG_DIR / (n + ".enc")).exists()}
    outs = {n: common.read_output(n) for n in common.list_outputs() if (out_dir / (n + ".enc")).exists()}
    log("Decrypting the database")
    target.parent.mkdir(parents=True, exist_ok=True)
    vault.decrypt_file(BLOB, str(target) + ".tmp", "db") if BLOB.exists() else None
    ingest = {}
    for p in _all_ingest_files(".eml.enc"):
        ingest[p] = vault.decrypt_bytes(p.read_bytes(), "eml")
    lock()
    vault.remove_vault_file()
    common.clear_caches()
    common._schema_done.clear()
    if Path(str(target) + ".tmp").exists():
        os.replace(str(target) + ".tmp", target)
    for n, t in texts.items():
        (common.CONFIG_DIR / n).write_text(t, encoding="utf-8")
        for extra in (n + ".enc", n + ".enc.bak"):
            f = common.CONFIG_DIR / extra
            if f.exists():
                f.unlink()
    out_dir.mkdir(parents=True, exist_ok=True)
    for n, t in outs.items():
        (out_dir / n).write_text(t, encoding="utf-8")
        (out_dir / (n + ".enc")).unlink(missing_ok=True)
    conn = sqlite3.connect(target)
    for p, raw in ingest.items():
        plain = p.with_name(p.name[:-4])
        plain.write_bytes(raw)
        conn.execute("UPDATE emails SET src=? WHERE src=?", (str(plain), str(p)))
        p.unlink()
    conn.commit()
    conn.close()
    for extra in (BLOB, PREV, SAVED):
        extra.unlink(missing_ok=True)


def change_pin(old, new):
    vault.change_pin(old, new)
