"""Shared core: settings, database, job tracking, JSON formatting.

Everything the web UI shows comes from the database, so progress survives
restarts. The export folders you point the app at are only ever read.
"""
import contextlib
import copy
import gc
import json
import threading
import os
import re
import secrets
import sqlite3
import time
import urllib.request
import weakref
from pathlib import Path
from urllib.parse import urlsplit

import vault

ROOT = Path(__file__).resolve().parent
CONFIG_DIR = ROOT / "config"
VERBOSE = False  # the CLI turns this on to print progress messages
KINDS = {"proton": "Proton", "gmail": "Gmail", "outlook": "Outlook", "imap": "Betterbird / other"}

DEFAULT_SETTINGS = {
    "theme": "harbor",
    "profiles": [
        {"id": "proton", "name": "Proton", "kind": "proton", "source": "", "addresses": []},
        {"id": "gmail", "name": "Gmail", "kind": "gmail", "source": "", "addresses": []},
    ],
    "profile": "",                          # which profile the top-bar switcher shows ("" = all)
    "alias": "",                            # ...and which of its addresses ("" = the whole mailbox). Choosing a profile clears it
    "security": {"auto_lock_minutes": 15},
    "window": {"app_mode": True, "quit_on_close": True, "show_console": False, "engine": "auto", "ui_scale": 0},           # open in its own window (Edge/Chrome/Chromium/Brave app mode) instead of a browser tab
    "betterbird": {"token": "", "auto_sync": True, "sync_minutes": 1, "auto_create_profiles": True, "app_name": "betterbird", "exe_path": "",
                   "hide_mode": "hidden", "auto_open": False, "banner": True,
                   "mailbox_changes": False},   # changes in your real mailbox (changes.py). Only Settings > Betterbird switches it on, after its notice
    "signin": {"window": True},             # a small window with the code or link of a sign-in mail that just arrived
    "db_path": "data/sorter.db",
    "output_dir": "output",
    "ai": {
        "provider": "anthropic",            # anthropic | ollama (runs offline on your machine)
        "model": "claude-haiku-5-5",
        "ollama_url": "http://127.0.0.1:11434",
        "ollama_model": "llama3.1:8b",
        "groups_per_call": 15,
        "samples_per_group": 6,
        "send_snippets": True,
    },
    "filters": {
        "min_emails": 5,
        "dominance": 0.8,
        "max_senders_per_filter": 40,
        "proton_folder_template": "{category}-{subcategory}",
        "gmail_label_template": "{category}/{subcategory}",
        "subject_rules": True,
    },
    "risk": {"include_junk_folders": False, "recent_days_default": 60},
    "viewer": {"page_size": 50, "load_remote_images": False},
    # 0 = automatic: every core for the first import of a mailbox, half of them afterwards
    "performance": {"first_import_workers": 0, "workers": 0},
    # while the app is open: import + sort (no AI, no network) every N minutes, and ask Betterbird to sync
    "schedule": {"enabled": False, "minutes": 60},
    # the top menu: placement = {item id: "bar" | "more" | "advanced" | "off"} (Urgent and Categories live in the side bar: "side" | "off"),
    # order = item ids in the order they should appear (empty = built-in order), hidden_cats = categories (or "Category > Sub") left out of the side bar,
    # layout = 2 once saved by a version with the Advanced tab (menuPlace in web/app.js explains why)
    "menu": {"placement": {}, "order": [], "hidden_cats": []},
    "reply": {"my_name": "", "signature": "", "signatures": {}, "tone": "friendly", "language": "English", "model": "",
              "allow_remote_model": False},
}


def deep_merge(base, patch):
    out = copy.deepcopy(base)
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def fmt_json(obj, indent=2, width=100):
    """Readable JSON: short lists of strings stay on one line, long ones wrap."""
    def enc(o, level):
        pad = " " * (indent * level)
        inner = pad + " " * indent
        if isinstance(o, dict):
            if not o:
                return "{}"
            items = [f"{inner}{json.dumps(k, ensure_ascii=False)}: {enc(v, level + 1)}" for k, v in o.items()]
            return "{\n" + ",\n".join(items) + "\n" + pad + "}"
        if isinstance(o, list):
            if not o:
                return "[]"
            if all(not isinstance(x, (dict, list)) for x in o):
                flat = "[" + ", ".join(json.dumps(x, ensure_ascii=False) for x in o) + "]"
                if len(flat) + len(pad) <= width:
                    return flat
                lines, cur = [], ""
                for x in o:
                    tok = json.dumps(x, ensure_ascii=False) + ","
                    if cur and len(inner) + len(cur) + len(tok) + 1 > width:
                        lines.append(cur)
                        cur = tok
                    else:
                        cur = (cur + " " + tok) if cur else tok
                lines.append(cur)
                lines[-1] = lines[-1].rstrip(",")
                return "[\n" + "\n".join(inner + ln for ln in lines) + "\n" + pad + "]"
            return "[\n" + ",\n".join(inner + enc(x, level + 1) for x in o) + "\n" + pad + "]"
        return json.dumps(o, ensure_ascii=False)
    return enc(obj, 0) + "\n"


# ---------- one change of the PIN, or many writers ----------
# While the PIN is set or removed, every file moves to another place. Whatever is being written at that moment is finished first, and anything
# new waits and then goes to the new place. A mail pushed meanwhile is therefore never lost.
_gate = threading.Condition()
_gate_by = {"thread": None, "writers": {}}   # who is changing the PIN; thread -> how many writes it is in the middle of
_open = weakref.WeakSet()                    # open database connections (one that nobody closed falls out by itself)


class Connection(sqlite3.Connection):
    owner = None

    def close(self):
        super().close()
        with _gate:
            _open.discard(self)
            _gate.notify_all()


@contextlib.contextmanager
def writing():
    """Around every write to a file or start of a database connection. Waits while the PIN is being changed, unless this thread already is
    in the middle of something that the change is waiting for."""
    me, writers = threading.get_ident(), _gate_by["writers"]
    with _gate:
        if _gate_by["thread"] == me:
            raise vault.Locked("The PIN is being changed")   # the change itself uses none of this
        while _gate_by["thread"] and me not in writers and not any(c.owner == me for c in _open):
            _gate.wait()
        writers[me] = writers.get(me, 0) + 1
    try:
        yield
    finally:
        with _gate:
            writers[me] -= 1
            if not writers[me]:
                del writers[me]
            _gate.notify_all()


@contextlib.contextmanager
def exclusive(seconds=30):
    """Nobody else writes meanwhile. RuntimeError (and nothing happened) if something does not finish in time. Held by one thread at a time
    (security.CP_LOCK)."""
    me, end = threading.get_ident(), time.monotonic() + seconds
    try:
        with _gate:
            _gate_by["thread"] = me
            while _gate_by["writers"] or any(c.owner != me for c in _open):
                if time.monotonic() > end:
                    raise RuntimeError("The app is still busy with your mail. Try again in a moment.")
                _gate.wait(0.2)
                gc.collect()   # connections left open by something that failed
        yield
    finally:
        with _gate:
            _gate_by["thread"] = None
            _gate.notify_all()


PRIVATE = {"settings.json", "rules_user.json", "replies_user.json"}   # config files that hold your data; encrypted when a PIN is set


def _enc_path(path):
    return path.with_name(path.name + ".enc")


def _bak_path(path):
    return path.with_name(path.name + ".bak")


def read_text(path):
    """Text of a config file, or None. Private files come from their encrypted twin when a PIN is set."""
    path = Path(path)
    if path.name in PRIVATE and vault.enabled():
        ep, error = _enc_path(path), None
        for p in (ep, _bak_path(ep)):   # a save that failed at the last step, or a damaged file: the version before
            try:
                return vault.decrypt_bytes(p.read_bytes(), "cfg|" + path.name).decode("utf-8")
            except (OSError, vault.Corrupt) as exc:
                if not vault.damaged(exc):
                    raise
                error = error or (None if isinstance(exc, FileNotFoundError) else exc)
        if error:
            raise error   # never quietly go on with the defaults
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def write_text(path, text):
    """Write a config file, keeping the previous version as .bak (encrypted too for private files)."""
    with writing():
        _write_text(Path(path), text)


def _write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.name in PRIVATE and vault.enabled():
        vault.key()  # raises Locked
        ep, purpose = _enc_path(path), "cfg|" + path.name
        try:
            good = vault.opens(ep, purpose)
        except OSError:
            good = False
        try:
            vault.write_file(ep, vault.encrypt_bytes(text.encode("utf-8"), purpose), keep=_bak_path(ep) if good else None)   # a damaged file never replaces a good .bak
        finally:
            _settings_cache["stamp"] = None
        for leftover in (path, path.with_suffix(path.suffix + ".bak")):
            if leftover.exists():
                vault.shred(leftover)
        _settings_cache["stamp"] = None
        return
    if path.exists():
        path.with_suffix(path.suffix + ".bak").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)
    _settings_cache["stamp"] = None


def read_json(path, default=None):
    text = read_text(path)
    if text is None:
        return default
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{Path(path).name} is not valid JSON: {exc}")


def write_json(path, obj):
    write_text(path, fmt_json(obj))


def _migrate(raw):
    """Settings from the first version had sources: {proton, gmail}. Turn them into profiles."""
    raw = dict(raw or {})
    old = raw.pop("sources", None)
    if old is not None and "profiles" not in raw:
        raw["profiles"] = [dict(p, source=old.get(p["id"], "")) for p in DEFAULT_SETTINGS["profiles"]]
    # Version .11: the old default of 10 minutes was too slow. Move it to 1 once; a value you choose afterwards is kept.
    bb = dict(raw.get("betterbird") or {})
    if bb and not bb.get("fast_check"):
        if bb.get("sync_minutes") == 10:
            bb["sync_minutes"] = 1
        bb["fast_check"] = True
        raw["betterbird"] = bb
    return raw


GEN = {"n": 0}   # bumped by anything that changes mail data, so cached summaries are dropped


def bump():
    GEN["n"] += 1


# Told to the open app window so it can redraw numbers and lists at once (long poll: api/events).
CHG = {"n": 0}
_chg = threading.Condition()


def notify():
    with _chg:
        CHG["n"] += 1
        _chg.notify_all()


def wait_change(since, seconds):
    end = time.time() + seconds
    with _chg:
        while CHG["n"] == since and time.time() < end:
            _chg.wait(min(1.0, max(0.05, end - time.time())))
        return CHG["n"]


_settings_cache = {"stamp": None, "data": None}


def _settings_stamp():
    base = CONFIG_DIR / "settings.json"
    enc = _enc_path(base)
    for p in (enc, _bak_path(enc), base) if vault.enabled() else (base,):   # without a PIN an encrypted leftover says nothing
        try:
            st = p.stat()
            return (p.name, st.st_mtime_ns, st.st_size, vault.unlocked())
        except OSError:
            continue
    return ("none", 0, 0, vault.unlocked())


def load_settings():
    if vault.enabled():
        vault.require()
    stamp = _settings_stamp()
    if _settings_cache["stamp"] != stamp:
        _settings_cache["data"] = _migrate(read_json(CONFIG_DIR / "settings.json", {}))
        _settings_cache["stamp"] = stamp
    return deep_merge(DEFAULT_SETTINGS, _settings_cache["data"])


def clear_caches():
    _settings_cache["stamp"] = None
    _kinds["stamp"] = None


_saving = threading.RLock()


def save_settings(patch):
    with writing(), _saving:   # reading and writing belong together: not while the PIN is being changed, and one at a time
        current = _migrate(read_json(CONFIG_DIR / "settings.json", {}))
        write_json(CONFIG_DIR / "settings.json", deep_merge(current, patch))


# ---------- profiles ----------

def profiles():
    return load_settings()["profiles"]


def profile_ids():
    return [p["id"] for p in profiles()]


def get_profile(pid):
    for p in profiles():
        if p["id"] == pid:
            return p
    return None


_kinds = {"stamp": None, "map": {}}


def kind_of(pid):
    """Provider kind of a profile id (cached, since the rule engine asks for every email)."""
    stamp = _settings_stamp()
    if _kinds["stamp"] != stamp:
        _kinds["map"] = {p["id"]: p["kind"] for p in profiles()}
        _kinds["stamp"] = stamp
    return _kinds["map"].get(pid, pid)


def ingest_dir(pid):
    return ROOT / "data" / "ingest" / (re.sub(r"[^\w.-]", "_", pid).lstrip(".") or "_")   # never "..", which would be the data folder itself


def private_folders():
    """macOS and Linux: only your own user may look into the folders that hold mail, settings and logs (new files are readable by
    everyone there by default). On Windows the app lives in your user profile, which already is private."""
    if os.name != "posix":
        return
    for name in ("data", "config", "output", "backups"):
        d = ROOT / name
        try:
            if name == "data":
                d.mkdir(parents=True, exist_ok=True)
            if d.is_dir() and not d.is_symlink():
                os.chmod(d, 0o700)
        except OSError:
            pass


def system_exe(name):
    """Full path of a program that comes with Windows, so a file of the same name in the app's folder is never started instead."""
    if os.name != "nt":
        return name
    win = Path(os.environ.get("SystemRoot") or r"C:\Windows")
    for p in (win / "System32" / name, win / "System32" / "WindowsPowerShell" / "v1.0" / name, win / name):
        if p.is_file():
            return str(p)
    return name


def open_local(req, timeout):
    """Open an address on this computer directly. Python would otherwise send it through the system's proxy, and with it the text of a mail."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout)


def is_local(url):
    return (urlsplit(url).hostname or "").lower() in ("127.0.0.1", "localhost", "::1")


def open_ollama(req, timeout):
    """A request to the Ollama address from the settings (never file: or another kind of address)."""
    if urlsplit(req.full_url).scheme not in ("http", "https"):
        raise RuntimeError("The Ollama address has to start with http:// or https://")
    return open_local(req, timeout) if is_local(req.full_url) else urllib.request.urlopen(req, timeout=timeout)   # noqa: S310 (checked above)


def source_of(pid):
    """Folder the profile's mail is read from. Betterbird-fed profiles keep their own copy under data/ingest."""
    p = get_profile(pid)
    if not p:
        return ""
    return p["source"] or (str(ingest_dir(pid)) if p["kind"] in ("imap", "outlook") else "")


def new_profile_id(name, existing):
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "profile"
    pid, n = base, 2
    while pid in existing:
        pid, n = f"{base}-{n}", n + 1
    return pid


def betterbird_token():
    tok = load_settings()["betterbird"]["token"]
    if not tok:
        tok = secrets.token_urlsafe(24)
        save_settings({"betterbird": {"token": tok}})
    return tok


def resolve_path(value):
    p = Path(str(value)).expanduser()
    return p if p.is_absolute() else ROOT / p


def db_path():
    if vault.enabled():
        import security
        return security.working_db()
    return resolve_path(load_settings()["db_path"])


def output_dir():
    return resolve_path(load_settings()["output_dir"])


def check_safe_paths(extra=None):
    """Export folders are only read. Refuse to run if anything we write
    (database, reports) would land inside one of them."""
    s = load_settings()
    exports = [Path(p["source"]).expanduser().resolve() for p in s["profiles"] if p.get("source")]
    if extra:
        exports.append(Path(extra).expanduser().resolve())
    for key, target in (("database", db_path()), ("report folder", output_dir())):
        target = target.resolve()
        for ex in exports:
            if target == ex or ex in target.parents:
                raise RuntimeError(
                    f"The {key} ({target}) would be inside your export folder ({ex}). "
                    "Pick an export folder that does not contain this app, so the export stays untouched.")


SCHEMA = """
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT UNIQUE NOT NULL,
    account TEXT NOT NULL,
    src TEXT, off INTEGER, len INTEGER, msgid TEXT,
    from_name TEXT, from_addr TEXT, from_domain TEXT, reg_domain TEXT, group_key TEXT,
    to_addr TEXT, subject TEXT, date TEXT, ts INTEGER, list_id TEXT, reply_to TEXT,
    has_unsub INTEGER DEFAULT 0, has_attach INTEGER DEFAULT 0, has_cal INTEGER DEFAULT 0,
    is_reply INTEGER DEFAULT 0, is_bulk INTEGER DEFAULT 0, is_auto INTEGER DEFAULT 0,
    auth TEXT, size INTEGER, folder TEXT, labels TEXT, unread INTEGER DEFAULT 0, starred INTEGER DEFAULT 0,
    snippet TEXT, extra TEXT, rcpts TEXT, alias TEXT,
    category TEXT, subcategory TEXT, source TEXT, rule_id TEXT, confidence REAL, ai_checked INTEGER DEFAULT 0,
    risk_level INTEGER DEFAULT 0, risk_types TEXT, risk_reasons TEXT, risk_ack INTEGER DEFAULT 0, thread TEXT
);
CREATE INDEX IF NOT EXISTS ix_acct_ts ON emails(account, ts);
CREATE INDEX IF NOT EXISTS ix_acct_cat ON emails(account, category, subcategory);
CREATE INDEX IF NOT EXISTS ix_acct_group ON emails(account, group_key);
CREATE INDEX IF NOT EXISTS ix_acct_risk ON emails(account, risk_level);
CREATE TABLE IF NOT EXISTS jobs (
    key TEXT PRIMARY KEY, status TEXT DEFAULT 'idle', total INTEGER DEFAULT 0,
    done INTEGER DEFAULT 0, message TEXT DEFAULT '', updated TEXT
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, account TEXT, kind TEXT, ref_id INTEGER, sender TEXT,
    to_addr TEXT, cc TEXT, bcc TEXT, subject TEXT, html TEXT, body TEXT, files TEXT, opts TEXT, updated INTEGER
);
CREATE TABLE IF NOT EXISTS calendar (
    id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT UNIQUE NOT NULL, kind TEXT, title TEXT, notes TEXT, start TEXT, ends TEXT, all_day INTEGER DEFAULT 0,
    repeat TEXT DEFAULT '', until TEXT DEFAULT '', remind INTEGER, since INTEGER DEFAULT 0, dates TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS calendar_marks (
    uid TEXT, occ TEXT, done INTEGER DEFAULT 0, skip INTEGER DEFAULT 0, ack INTEGER DEFAULT 0, snooze INTEGER DEFAULT 0, PRIMARY KEY (uid, occ)
);
CREATE TABLE IF NOT EXISTS invites (
    uid TEXT, rid TEXT, cal TEXT DEFAULT '', seq INTEGER DEFAULT 0, stamp TEXT DEFAULT '', sig TEXT DEFAULT '', wrote TEXT DEFAULT '', organizer TEXT DEFAULT '',
    answer TEXT DEFAULT '', answer_sig TEXT DEFAULT '', PRIMARY KEY (uid, rid)
);
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT, other TEXT, address TEXT, email_id INTEGER, found_in TEXT, ts INTEGER
);
CREATE INDEX IF NOT EXISTS ix_links_pair ON links(profile, other);
CREATE INDEX IF NOT EXISTS ix_links_email ON links(email_id);
"""


def _migrate_db(conn):
    """Databases made by older versions get the columns added later (recipients and alias)."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(emails)")}
    for col in ("rcpts", "alias", "prev_folder", "thread"):
        if col not in have:
            conn.execute(f"ALTER TABLE emails ADD COLUMN {col} TEXT")
    if "opts" not in {r[1] for r in conn.execute("PRAGMA table_info(drafts)")}:
        conn.execute("ALTER TABLE drafts ADD COLUMN opts TEXT")
    if "dates" not in {r[1] for r in conn.execute("PRAGMA table_info(calendar)")}:
        conn.execute("ALTER TABLE calendar ADD COLUMN dates TEXT DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_acct_alias ON emails(account, alias)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_msgid ON emails(msgid)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_acct_thread ON emails(account, thread)")
    _ensure_fts(conn)
    conn.commit()


def _ensure_fts(conn):
    """Full-text index over subject, sender and preview, so search stays quick on very large mailboxes.
    If this SQLite has no FTS5, search quietly falls back to a slower scan."""
    try:
        fresh = not conn.execute("SELECT 1 FROM sqlite_master WHERE name='emails_fts'").fetchone()
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS emails_fts USING fts5(subject, from_addr, from_name, snippet, "
                     "content='emails', content_rowid='id', tokenize='unicode61 remove_diacritics 2')")
        conn.executescript("""
CREATE TRIGGER IF NOT EXISTS emails_ai AFTER INSERT ON emails BEGIN
  INSERT INTO emails_fts(rowid, subject, from_addr, from_name, snippet) VALUES (new.id, new.subject, new.from_addr, new.from_name, new.snippet);
END;
CREATE TRIGGER IF NOT EXISTS emails_ad AFTER DELETE ON emails BEGIN
  INSERT INTO emails_fts(emails_fts, rowid, subject, from_addr, from_name, snippet) VALUES ('delete', old.id, old.subject, old.from_addr, old.from_name, old.snippet);
END;
CREATE TRIGGER IF NOT EXISTS emails_au AFTER UPDATE OF subject, from_addr, from_name, snippet ON emails BEGIN
  INSERT INTO emails_fts(emails_fts, rowid, subject, from_addr, from_name, snippet) VALUES ('delete', old.id, old.subject, old.from_addr, old.from_name, old.snippet);
  INSERT INTO emails_fts(rowid, subject, from_addr, from_name, snippet) VALUES (new.id, new.subject, new.from_addr, new.from_name, new.snippet);
END;""")
        if fresh:
            conn.execute("INSERT INTO emails_fts(emails_fts) VALUES('rebuild')")
    except sqlite3.Error:
        pass


def has_fts(conn):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name='emails_fts'").fetchone())


_schema_done = set()
_schema_lock = __import__("threading").Lock()


def connect(check=True):
    with writing():
        return _connect(check)


def _connect(check):
    if check:
        check_safe_paths()
    path = db_path()
    fresh = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, factory=Connection)
    conn.owner = threading.get_ident()
    with _gate:
        _open.add(conn)
    conn.row_factory = sqlite3.Row
    key = str(path)
    if fresh or key not in _schema_done:
        with _schema_lock:
            if vault.OFF.exists():
                import security
                security.finish_off()   # removing the PIN was interrupted after the last plain file was written
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            _migrate_db(conn)
            _schema_done.add(key)
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA cache_size=-65536")
    return conn


def kv_get(key, default=None):
    conn = connect(check=False)
    try:
        row = conn.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default
    finally:
        conn.close()


def kv_set(key, value):
    conn = connect(check=False)
    try:
        conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)", (key, json.dumps(value)))
        conn.commit()
    finally:
        conn.close()


def set_job(key, **fields):
    """Create or update a job row; only the fields passed are changed."""
    fields["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    conn = connect(check=False)
    try:
        conn.execute("INSERT OR IGNORE INTO jobs(key) VALUES (?)", (key,))
        cols = ", ".join(f"{k}=?" for k in fields)
        conn.execute(f"UPDATE jobs SET {cols} WHERE key=?", (*fields.values(), key))
        conn.commit()
    finally:
        conn.close()
    if "status" in fields:
        bump()
        notify()
    if VERBOSE and fields.get("message"):
        print(f"[{key}] {fields['message']}", flush=True)


def get_job(key):
    conn = connect(check=False)
    try:
        row = conn.execute("SELECT * FROM jobs WHERE key=?", (key,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def all_jobs():
    conn = connect(check=False)
    try:
        return {r["key"]: dict(r) for r in conn.execute("SELECT * FROM jobs")}
    finally:
        conn.close()


def should_stop(key):
    job = get_job(key)
    return bool(job) and job["status"] == "stopping"


# ---------- report files (encrypted when a PIN is set) ----------

def write_output(name, text):
    with writing():
        _write_output(name, text)


def _write_output(name, text):
    d = output_dir()
    d.mkdir(parents=True, exist_ok=True)
    if vault.enabled():
        vault.key()
        vault.write_file(d / (name + ".enc"), vault.encrypt_bytes(text.encode("utf-8"), "out|" + name))
        if (d / name).exists():
            vault.shred(d / name)
    else:
        (d / name).write_text(text, encoding="utf-8")


def list_outputs():
    d = output_dir()
    if not d.exists():
        return []
    names = set()
    for p in d.iterdir():
        n = p.name[:-4] if p.name.endswith(".enc") else p.name
        if n.endswith((".md", ".xml")):
            names.add(n)
    return sorted(names)


def read_output(name):
    """Report text, or None if there is no such report."""
    name = os.path.basename(name)
    d = output_dir()
    if (d / (name + ".enc")).exists() and vault.enabled():
        return vault.decrypt_bytes((d / (name + ".enc")).read_bytes(), "out|" + name).decode("utf-8")
    if (d / name).exists() and name.endswith((".md", ".xml")):
        return (d / name).read_text(encoding="utf-8")
    return None
