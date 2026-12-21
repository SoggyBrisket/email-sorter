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
MARKER = common.ROOT / "data" / "run.json"
STATE = {"dir": None, "sig": None, "timer": None, "stop": None, "last_checkpoint": 0}
CP_LOCK = threading.RLock()
INTERVAL = 120


# ---------- working copy ----------

def _base_dir():
    shm = "/dev/shm"   # noqa: S108 (a new private folder is made in it with mkdtemp)
    if os.name == "posix" and os.path.isdir(shm) and os.access(shm, os.W_OK):
        return shm
    return tempfile.gettempdir()


def working_db():
    if not STATE["dir"]:
        raise vault.Locked("Locked")
    return Path(STATE["dir"]) / "sorter.db"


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


def _write_marker(d):
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    MARKER.write_text(json.dumps({"dir": str(d)}))


def _wipe_dir(d):
    d = Path(d)
    if d.is_dir():
        for f in d.iterdir():
            if f.is_file():
                vault.shred(f)
        try:
            d.rmdir()
        except OSError:
            shutil.rmtree(d, ignore_errors=True)
    try:
        MARKER.unlink()
    except OSError:
        pass


def _adopt_leftover():
    """A crash can leave the working copy behind (the encrypted copy is then up to a few minutes old). Use it."""
    try:
        d = Path(json.loads(MARKER.read_text())["dir"])
        if d.name.startswith("emailsorter-") and (d / "sorter.db").exists() and (not hasattr(os, 'getuid') or os.stat(d).st_uid == os.getuid()):
            return d
    except Exception:
        pass
    return None


def _open_workspace():
    if STATE["dir"]:
        return
    d = _adopt_leftover()
    if not d:
        d = Path(tempfile.mkdtemp(prefix="emailsorter-", dir=_base_dir()))
        if BLOB.exists():
            try:
                vault.decrypt_file(BLOB, d / "sorter.db", "db")
            except vault.Corrupt:
                prev = BLOB.with_name(BLOB.name + ".prev")
                if not prev.exists():
                    _wipe_dir(d)
                    raise
                vault.decrypt_file(prev, d / "sorter.db", "db")
    STATE["dir"] = str(d)
    STATE["sig"] = _sig(d)
    _write_marker(d)
    common.clear_caches()
    _start_timer()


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
        src = dst = None
        try:
            if (Path(d) / "sorter.db").exists():
                src = sqlite3.connect(Path(d) / "sorter.db", timeout=30)
                dst = sqlite3.connect(snap)
                src.backup(dst)
                dst.close(); dst = None
                src.close(); src = None
                BLOB.parent.mkdir(parents=True, exist_ok=True)
                if BLOB.exists():
                    os.replace(BLOB, BLOB.with_name(BLOB.name + ".prev"))
                vault.encrypt_file(snap, BLOB, "db")
            STATE["sig"], STATE["last_checkpoint"] = sig, time.time()
            return True
        finally:
            for c in (src, dst):
                if c:
                    c.close()
            if snap.exists():
                vault.shred(snap)


# ---------- unlock / lock ----------

def unlock(pin):
    """Raises vault.BadPin on a wrong PIN."""
    vault.unlock(pin)
    try:
        _open_workspace()
    except Exception:
        vault.lock()
        raise


def lock():
    """Save, then forget the key and delete the working copy."""
    with CP_LOCK:
        if STATE["stop"]:
            STATE["stop"].set()
        try:
            if vault.unlocked():
                checkpoint(force=True)
        finally:
            d, STATE["dir"] = STATE["dir"], None
            STATE["timer"] = STATE["stop"] = None
            if d:
                _wipe_dir(d)
            vault.lock()
            common.clear_caches()
            common._schema_done.clear()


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
    for extra in (BLOB, BLOB.with_name(BLOB.name + ".prev")):
        extra.unlink(missing_ok=True)


def change_pin(old, new):
    vault.change_pin(old, new)
