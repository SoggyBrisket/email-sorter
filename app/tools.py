"""Tools tab: bulk clean (senders, unsubscribe, remove from the app), duplicates and big attachments, the daily digest,
backup and restore, and the self-check.

Nothing in this file touches your export folders, your mailbox or your mail server (changes in the mailbox are in changes.py, off by default):
  - "Remove" only hides emails inside this app (they get the folder 'removed' and can be restored). Because the row stays,
    a later import or Betterbird sync does not bring them back.
  - "Unsubscribe" only SHOWS the link or address from the email; you open it yourself after a confirmation.
  - Nothing is applied to Proton, Gmail or Betterbird.
"""
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path

import common
import vault
from common import CONFIG_DIR, ROOT, connect, kv_get, kv_set, load_settings, profile_ids

HIDE = "folder NOT IN ('sent','drafts','spam','trash','removed')"


# ---------- bulk clean ----------

def bulk_senders(q):
    """Senders ranked by volume, with whether any of their mail carries an unsubscribe header."""
    account = q.get("account", "")
    where, p = [HIDE if q.get("junk") != "1" else "folder != 'removed'"], []
    if account:
        where.append("account=?"); p.append(account)
    if q.get("only_unsub") == "1":
        where.append("has_unsub=1")
    if q.get("q"):
        where.append("(group_key LIKE ? OR from_name LIKE ?)"); p += ["%" + q["q"].replace("%", "") + "%"] * 2
    conn = connect(check=False)
    minimum = max(int(q.get("min", 3)), 1)
    rows = conn.execute(
        "SELECT group_key, MAX(from_name) name, MAX(from_addr) addr, COUNT(*) n, SUM(unread) unread, MAX(has_unsub) unsub, "
        "SUM(has_unsub) n_unsub, MAX(ts) last_ts, MIN(ts) first_ts, SUM(size) bytes, MAX(category) category, COUNT(DISTINCT account) accounts "
        f"FROM emails WHERE {' AND '.join(where)} GROUP BY group_key HAVING COUNT(*) >= ? ORDER BY n DESC LIMIT 300", (*p, minimum)).fetchall()
    conn.close()
    return {"rows": [dict(r) for r in rows]}


def unsub_options(raw):
    """What the sender offers for unsubscribing, read from the List-Unsubscribe header. Nothing is contacted."""
    from mailparse import parse_bytes
    msg = parse_bytes(raw, headers_only=True)
    hdr = " ".join(str(msg.get("List-Unsubscribe") or "").split())
    out = []
    for m in re.finditer(r"<([^<>]+)>", hdr):
        u = m.group(1).strip()
        if re.match(r"https?://", u, re.I):
            out.append({"kind": "web", "url": u[:600]})
        elif u.lower().startswith("mailto:"):
            out.append({"kind": "mail", "url": u[:400]})
    one_click = "one-click" in str(msg.get("List-Unsubscribe-Post") or "").lower()
    return {"options": out[:4], "one_click": one_click, "raw": hdr[:500]}


def _ids_for(conn, account, group_key, ids):
    if ids:
        marks = ",".join("?" * len(ids))
        return [r[0] for r in conn.execute(f"SELECT id FROM emails WHERE id IN ({marks}) AND folder != 'removed'", [int(i) for i in ids])]
    where, p = ["group_key=?", HIDE], [group_key]
    if account:
        where.append("account=?"); p.append(account)
    return [r[0] for r in conn.execute(f"SELECT id FROM emails WHERE {' AND '.join(where)}", p)]


def remove_preview(account, group_key, ids=None):
    conn = connect(check=False)
    n = len(_ids_for(conn, account, group_key, ids))
    conn.close()
    return {"count": n}


def remove(account, group_key, expect, confirm, ids=None):
    """Hide emails inside the app. `expect` is the count the person confirmed; if the real count differs nothing happens."""
    if confirm is not True:
        raise ValueError("Confirmation is needed.")
    conn = connect(check=False)
    found = _ids_for(conn, account, group_key, ids)
    if int(expect) != len(found):
        conn.close()
        raise RuntimeError(f"The number changed: you confirmed {expect} but {len(found)} match now. Look again before confirming.")
    conn.executemany("UPDATE emails SET prev_folder=folder, folder='removed' WHERE id=?", [(i,) for i in found])
    conn.commit(); conn.close()
    return {"removed": len(found)}


def removed_list(account):
    conn = connect(check=False)
    where, p = ["folder='removed'"], []
    if account:
        where.append("account=?"); p.append(account)
    rows = conn.execute(f"SELECT group_key, MAX(from_name) name, COUNT(*) n, MAX(ts) last_ts FROM emails WHERE {' AND '.join(where)} GROUP BY group_key ORDER BY n DESC LIMIT 200", p).fetchall()
    conn.close()
    return {"rows": [dict(r) for r in rows]}


def restore(account, group_key):
    conn = connect(check=False)
    where, p = ["folder='removed'", "group_key=?"], [group_key]
    if account:
        where.append("account=?"); p.append(account)
    cur = conn.execute(f"UPDATE emails SET folder=COALESCE(prev_folder,'inbox'), prev_folder=NULL WHERE {' AND '.join(where)}", p)
    conn.commit(); n = cur.rowcount; conn.close()
    return {"restored": n}


def purge(account, expect, confirm):
    """Erase the removed emails from this app's database for good (the files in your export folder stay untouched).
    A later import of the same export can bring them back."""
    if confirm is not True:
        raise ValueError("Confirmation is needed.")
    conn = connect(check=False)
    where, p = ["folder='removed'"], []
    if account:
        where.append("account=?"); p.append(account)
    n = conn.execute(f"SELECT COUNT(*) FROM emails WHERE {' AND '.join(where)}", p).fetchone()[0]
    if int(expect) != n:
        conn.close()
        raise RuntimeError(f"The number changed: you confirmed {expect} but {n} match now.")
    conn.execute(f"DELETE FROM links WHERE email_id IN (SELECT id FROM emails WHERE {' AND '.join(where)})", p)
    conn.execute(f"DELETE FROM emails WHERE {' AND '.join(where)}", p)
    conn.commit(); conn.close()
    return {"purged": n}


# ---------- duplicates and big attachments (reports only) ----------

def duplicates(account=""):
    conn = connect(check=False)
    where = "msgid IS NOT NULL AND msgid != '' AND folder != 'removed'" + (" AND account=?" if account else "")
    p = [account] if account else []
    groups = conn.execute(f"SELECT msgid, COUNT(*) n, COUNT(DISTINCT account) accounts, MAX(size) size FROM emails WHERE {where} "
                          "GROUP BY msgid HAVING COUNT(*) > 1 ORDER BY n DESC, size DESC LIMIT 100", p).fetchall()
    out = []
    for g in groups:
        rows = conn.execute("SELECT id, account, folder, subject, from_addr, ts, size FROM emails WHERE msgid=? AND folder != 'removed' ORDER BY ts, id LIMIT 8", (g["msgid"],)).fetchall()
        out.append({"msgid": g["msgid"][:80], "count": g["n"], "accounts": g["accounts"], "rows": [dict(r) for r in rows]})
    total_extra = conn.execute(f"SELECT COALESCE(SUM(n-1),0) FROM (SELECT COUNT(*) n FROM emails WHERE {where} GROUP BY msgid HAVING COUNT(*) > 1)", p).fetchone()[0]
    conn.close()
    return {"groups": out, "extra_copies": total_extra}


def big_attachments(account="", limit=100):
    conn = connect(check=False)
    where = "has_attach=1 AND folder != 'removed'" + (" AND account=?" if account else "")
    p = [account] if account else []
    rows = conn.execute(f"SELECT id, account, subject, from_addr, ts, size, folder FROM emails WHERE {where} ORDER BY size DESC LIMIT ?", (*p, limit)).fetchall()
    total = conn.execute(f"SELECT COUNT(*), COALESCE(SUM(size),0) FROM emails WHERE {where}", p).fetchone()
    conn.close()
    return {"rows": [dict(r) for r in rows], "count": total[0], "bytes": total[1]}


# ---------- digest ----------

def digest(account=""):
    seen = kv_get("digest:seen", None) or {"max_id": 0, "at": 0}
    conn = connect(check=False)
    ac, p = (" AND account=?", [account]) if account else ("", [])
    mx = seen["max_id"]
    new = conn.execute(f"SELECT account, COUNT(*) n FROM emails WHERE id>? AND {HIDE}{ac} GROUP BY account", (mx, *p)).fetchall()
    top = conn.execute(f"SELECT group_key, COUNT(*) n FROM emails WHERE id>? AND {HIDE}{ac} GROUP BY group_key ORDER BY n DESC LIMIT 5", (mx, *p)).fetchall()
    risk = conn.execute(f"SELECT id, subject, from_addr, risk_level, risk_types, ts FROM emails WHERE id>? AND risk_level>0 AND risk_ack=0 AND folder NOT IN ('spam','trash','removed'){ac} "
                        "ORDER BY risk_level DESC, ts DESC LIMIT 8", (mx, *p)).fetchall()
    bills = conn.execute(f"SELECT id, subject, from_addr, ts FROM emails WHERE risk_ack=0 AND risk_types LIKE '%bill_due%' AND folder NOT IN ('spam','trash','removed'){ac} "
                         "ORDER BY ts DESC LIMIT 8", p).fetchall()
    old_cats = {r[0] for r in conn.execute(f"SELECT DISTINCT category || ' / ' || COALESCE(subcategory,'') FROM emails WHERE id<=? AND category IS NOT NULL{ac}", (mx, *p))}
    all_cats = {r[0]: r[1] for r in conn.execute(f"SELECT category || ' / ' || COALESCE(subcategory,''), COUNT(*) FROM emails WHERE id>? AND category IS NOT NULL{ac} GROUP BY 1", (mx, *p))}
    new_cats = sorted(((c, n) for c, n in all_cats.items() if c not in old_cats), key=lambda x: -x[1])[:8] if mx else []
    unsorted = conn.execute(f"SELECT COUNT(*) FROM emails WHERE category IS NULL AND {HIDE}{ac}", p).fetchone()[0]
    newest = conn.execute("SELECT COALESCE(MAX(id),0) FROM emails").fetchone()[0]
    conn.close()
    return {"since": seen["at"], "first": not mx, "new": {r["account"]: r["n"] for r in new}, "new_total": sum(r["n"] for r in new),
            "top_senders": [dict(r) for r in top], "risk": [dict(r, risk_types=json.loads(r["risk_types"] or "[]")) for r in risk],
            "bills": [dict(r) for r in bills], "new_categories": [{"name": c, "count": n} for c, n in new_cats], "unsorted": unsorted,
            "schedule": kv_get("schedule:last", None), "newest_id": newest}


def digest_seen(newest_id):
    kv_set("digest:seen", {"max_id": int(newest_id), "at": int(time.time())})
    return {"ok": True}


# ---------- backup and restore ----------
# File format: b"ESBK1" + 16-byte salt + 12-byte nonce + AES-256-GCM(zip). The key comes from your passphrase (scrypt).
MAGIC = b"ESBK1"
MODES = ("full", "raw")
MAX_UNPACKED = 8_000_000_000   # bytes, all files in a backup together
SAFE_NAMES = re.compile(r"^(manifest\.json|data/sorter\.db|config/(rules_user|replies_user|settings)\.json|output/[\w .\-]{1,120}\.(md|xml))$")
FILTER_COLS = ("category", "subcategory", "source", "rule_id", "confidence", "ai_checked")


def _key(passphrase, salt):
    import hashlib
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=2 ** 15, r=8, p=1, dklen=32, maxmem=2 ** 27)


def _aes(passphrase, salt):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise RuntimeError("Backups need the 'cryptography' package, which the launcher installs. Run the app through start.py / Start.bat.")
    return AESGCM(_key(passphrase, salt))


def _check_pass(p):
    if not isinstance(p, str) or len(p) < 8:
        raise ValueError("Use a backup passphrase of at least 8 characters. It is separate from your PIN; keep it safe, there is no recovery.")


def _private_dir(prefix, need):
    """A private folder for an unencrypted copy of the database. With a PIN set, in the same kind of place as the working copy."""
    if vault.enabled():
        import security
        return str(security.private_dir(prefix, need))
    return tempfile.mkdtemp(prefix=prefix)


def _drop_dir(d):
    if vault.enabled():
        import security
        security.wipe(d)
    else:
        shutil.rmtree(d, ignore_errors=True)


def _db_copy(mode):
    """A consistent copy of the database in a private temp file."""
    db = str(common.db_path())
    tmpdir = _private_dir("sorter-bk-", 3 * sum(os.path.getsize(p) for p in (db, db + "-wal") if os.path.exists(p)))
    try:
        dst = os.path.join(tmpdir, "sorter.db")
        out = sqlite3.connect(dst)
        try:
            out.execute("PRAGMA temp_store=MEMORY")   # or VACUUM puts another unencrypted copy into the system's temporary folder
            _fill_copy(out, mode)
        finally:
            out.close()
        return tmpdir, dst
    except BaseException:
        _drop_dir(tmpdir)
        raise


def _fill_copy(out, mode):
    src = connect(check=False)
    try:
        src.backup(out)
    finally:
        src.close()
    out.execute("PRAGMA journal_mode=MEMORY")   # the copy starts out as WAL: SQLite would write it all to a -wal file and delete that without overwriting it
    for trig in ("emails_ai", "emails_ad", "emails_au"):
        out.execute(f"DROP TRIGGER IF EXISTS {trig}")
    out.execute("DROP TABLE IF EXISTS emails_fts")
    out.execute("DELETE FROM kv WHERE k IN ('sendlog', 'betterbird:last')")
    out.execute("DELETE FROM jobs")
    out.execute("DROP TABLE IF EXISTS mailbox_changes")   # what was changed in the mailbox and can be undone belongs to this computer
    if mode == "raw":
        # raw = the imported emails only: no categories, no rules applied, no filters
        out.execute("UPDATE emails SET category=NULL, subcategory=NULL, source=NULL, rule_id=NULL, confidence=NULL, ai_checked=0")
        out.execute("DELETE FROM kv WHERE k LIKE '%:services'")
        out.execute("DELETE FROM calendar")
        out.execute("DELETE FROM calendar_marks")
        out.execute("DELETE FROM invites")
    out.commit()
    out.execute("VACUUM")


def make_backup(mode, passphrase):
    if mode not in MODES:
        raise ValueError("Unknown backup type")
    _check_pass(passphrase)
    tmpdir, dbfile = _db_copy(mode)
    try:
        buf = io.BytesIO()
        s = load_settings()
        counts = {}
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(dbfile, "data/sorter.db")
            if mode == "full":
                safe = json.loads(json.dumps(s))
                safe.get("betterbird", {}).pop("token", None)       # the pairing code never goes into a backup
                z.writestr("config/settings.json", json.dumps(safe, indent=2))
                for name in ("rules_user.json", "replies_user.json"):
                    t = common.read_text(CONFIG_DIR / name)
                    if t:
                        z.writestr("config/" + name, t)
                for name in common.list_outputs():          # the generated reports and suggested filters
                    t = common.read_output(name)
                    if t is not None:
                        z.writestr("output/" + name, t)
                        counts["reports"] = counts.get("reports", 0) + 1
            conn = connect(check=False)
            counts["emails"] = conn.execute("SELECT COUNT(*) FROM emails").fetchone()[0]
            conn.close()
            z.writestr("manifest.json", json.dumps({"app": "email-sorter", "version": (ROOT / "VERSION").read_text().strip() if (ROOT / "VERSION").exists() else "",
                                                    "mode": mode, "created": int(time.time()), "profiles": profile_ids(), "counts": counts}))
        salt, nonce = os.urandom(16), os.urandom(12)
        blob = MAGIC + salt + nonce + _aes(passphrase, salt).encrypt(nonce, buf.getvalue(), MAGIC)
        return blob, mode
    finally:
        _drop_dir(tmpdir)


def _open_backup(blob, passphrase):
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 29:
        raise ValueError("This is not an Email Sorter backup file.")
    salt, nonce, ct = blob[5:21], blob[21:33], blob[33:]
    try:
        data = _aes(passphrase, salt).decrypt(nonce, ct, MAGIC)
    except RuntimeError:
        raise
    except Exception:
        raise ValueError("Wrong passphrase, or the file is damaged.")
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()
    if len(set(names)) != len(names) or sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
        raise ValueError("The backup is not built like one of ours, so it was not opened.")
    if any(not SAFE_NAMES.fullmatch(n) for n in names) or "manifest.json" not in names or "data/sorter.db" not in names:
        raise ValueError("The backup holds unexpected files, so it was not opened.")
    return z, json.loads(z.read("manifest.json"))


def inspect_backup(blob, passphrase):
    z, man = _open_backup(blob, passphrase)
    return {"mode": man.get("mode"), "created": man.get("created"), "version": man.get("version"), "profiles": man.get("profiles", []),
            "counts": man.get("counts", {}), "has_rules": "config/rules_user.json" in z.namelist()}


COPY_COLS = None


def restore_backup(blob, passphrase, confirm, replace_rules=True):
    """Put a backup back. Replaces the email index for the profiles that exist here; your export folders are not touched."""
    if confirm is not True:
        raise ValueError("Confirmation is needed.")
    z, man = _open_backup(blob, passphrase)
    # a safety copy of the current state first
    pre, _ = make_backup("full", passphrase)
    bdir = ROOT / "backups"
    bdir.mkdir(exist_ok=True)
    (bdir / f"before-restore-{time.strftime('%Y%m%d-%H%M%S')}.esbk").write_bytes(pre)
    tmpdir = _private_dir("sorter-rs-", 2 * z.getinfo("data/sorter.db").file_size)
    src = conn = None
    try:
        dbfile = os.path.join(tmpdir, "in.db")
        Path(dbfile).write_bytes(z.read("data/sorter.db"))
        src = sqlite3.connect(dbfile)
        src.execute("PRAGMA temp_store=MEMORY")
        src.execute("PRAGMA trusted_schema=OFF")   # a database from a file: nothing stored in it may run functions
        if src.execute("PRAGMA quick_check").fetchone()[0] != "ok" or src.execute("SELECT type FROM sqlite_master WHERE name='emails'").fetchone() != ("table",):
            raise ValueError("The database in this backup is damaged, so nothing was changed.")
        src.row_factory = sqlite3.Row
        have = {r[1] for r in src.execute("PRAGMA table_info(emails)")}
        conn = connect(check=False)
        mine = [r[1] for r in conn.execute("PRAGMA table_info(emails)") if r[1] != "id"]
        cols = [c for c in mine if c in have]
        ok_accts = set(profile_ids())
        # a full restore also brings back your rules, templates and settings (not the pairing code or PIN)
        n = skipped = 0
        conn.execute("BEGIN")
        for a in {r[0] for r in src.execute("SELECT DISTINCT account FROM emails")} & ok_accts:
            conn.execute("DELETE FROM links WHERE profile=? OR other=?", (a, a))
            conn.execute("DELETE FROM emails WHERE account=?", (a,))
        marks = ",".join("?" * len(cols))
        for r in src.execute(f"SELECT {','.join(cols)} FROM emails"):
            if r["account"] in ok_accts:
                conn.execute(f"INSERT OR IGNORE INTO emails ({','.join(cols)}) VALUES ({marks})", tuple(r))
                n += 1
            else:
                skipped += 1
        for k, v in src.execute("SELECT k, v FROM kv"):
            if k not in ("sendlog", "betterbird:last"):
                conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)", (k, v))
        import agenda
        entries = agenda.restore(src, conn)
        conn.commit(); conn.close(); src.close()
        agenda.kick()
        import threads
        threads.kick()
        done = {"emails": n, "skipped_unknown_profile": skipped, "rules": False, "settings": False, "reports": 0, "calendar": entries}
        if replace_rules and man.get("mode") == "full":
            for name in ("rules_user.json", "replies_user.json"):
                if "config/" + name in z.namelist():
                    common.write_text(CONFIG_DIR / name, z.read("config/" + name).decode("utf-8"))
                    done["rules"] = done["rules"] or name == "rules_user.json"
            if "config/settings.json" in z.namelist():
                old = load_settings()
                bk = json.loads(z.read("config/settings.json"))
                keep = {"betterbird": {"token": old["betterbird"].get("token", "")}, "security": old.get("security", {}), "profiles": old["profiles"], "profile": old.get("profile", "")}
                # the folders for the profiles stay as they are on this computer
                for k in ("betterbird", "security", "profiles", "profile"):
                    bk.pop(k, None)
                bk["betterbird"] = keep["betterbird"]
                # Where files are written, and where mail text may go, is decided here and never by a file you restore.
                for k in ("db_path", "output_dir"):
                    bk.pop(k, None)
                for k in ("allow_remote_model",):
                    (bk.get("reply") if isinstance(bk.get("reply"), dict) else {}).pop(k, None)
                (bk.get("ai") if isinstance(bk.get("ai"), dict) else {}).pop("ollama_url", None)
                common.save_settings(bk)
                done["settings"] = True
            for name in z.namelist():
                if name.startswith("output/"):
                    common.write_output(name[7:], z.read(name).decode("utf-8"))
                    done["reports"] += 1
        common.bump(); common.clear_caches()
        return done
    finally:
        for c in (conn, src):   # closed before the files are overwritten (Windows does not delete an open file)
            if c:
                c.close()
        _drop_dir(tmpdir)


# ---------- scheduled sync ----------

SCHED = {"last": 0.0}


def schedule_tick():
    """Called about once a minute while the app runs. Imports and sorts (no AI, no network) on the interval you chose."""
    if vault.enabled() and not vault.unlocked():
        return
    cfg = load_settings().get("schedule") or {}
    if not cfg.get("enabled"):
        return
    minutes = max(5, int(cfg.get("minutes") or 60))
    last = kv_get("schedule:last", None) or {}
    if time.time() - max(SCHED["last"], float(last.get("at") or 0)) < minutes * 60:
        return
    import jobs
    import ingest
    if jobs.running_all():
        return
    SCHED["last"] = time.time()
    started = []
    for p in load_settings()["profiles"]:
        if common.source_of(p["id"]):
            try:
                jobs.start(p["id"], "quick"); started.append(p["id"])
            except Exception:
                pass
    if time.time() - ingest.STATE["last_seen"] < 90:
        ingest.request_sync()
    kv_set("schedule:last", {"at": int(time.time()), "profiles": started, "betterbird": time.time() - ingest.STATE["last_seen"] < 90})


# ---------- self-check ----------

def self_check():
    import ingest
    checks = []

    def add(id_, title, status, detail, fix=""):
        checks.append({"id": id_, "title": title, "status": status, "detail": detail, "fix": fix})

    s = load_settings()
    try:
        c = connect(check=False)
        fts = common.has_fts(c)
        c.close()
        add("db", "Database", "ok", "SQLite " + sqlite3.sqlite_version + (", fast search on" if fts else ", fast search unavailable (using slower search)"),
            "" if fts else "This Python's SQLite has no FTS5; search still works but is slower on big mailboxes.")
    except Exception as e:
        add("db", "Database", "fail", str(e)[:200], "Check that the data folder is writable.")
    try:
        import cryptography  # noqa
        add("crypto", "Encryption library", "ok", "Installed (PIN encryption and backups available).")
    except ImportError:
        add("crypto", "Encryption library", "fail", "The 'cryptography' package is missing.", "Start the app with start.py / Start.bat so it installs requirements.")
    add("pin", "PIN and encryption at rest", "ok" if vault.enabled() else "warn", "On." if vault.enabled() else "Off: your data is stored unencrypted.",
        "" if vault.enabled() else "Turn it on in Settings > Security.")
    for p in s["profiles"]:
        src = common.source_of(p["id"])
        name = p["name"]
        if not src:
            add("src:" + p["id"], f"Export folder: {name}", "warn", "No folder chosen." if not common.ingest_dir(p["id"]).exists() else "No export folder (mail comes from Betterbird).",
                "Choose it under Import and profiles (in the top menu), or sync from Betterbird.")
            continue
        pth = Path(src)
        if not pth.is_dir():
            add("src:" + p["id"], f"Export folder: {name}", "fail", f"{src} is not a folder on this computer.", "Choose the folder again under Import and profiles (in the top menu).")
            continue
        eml = js = mbox = 0
        seen = 0
        for root, _d, files in os.walk(pth):
            for f in files:
                low = f.lower(); seen += 1
                eml += low.endswith(".eml"); js += low.endswith(".json"); mbox += low.endswith(".mbox")
            if seen > 20000:
                break
        kind = p["kind"]
        if eml + mbox == 0:
            add("src:" + p["id"], f"Export folder: {name}", "fail", "No .eml or .mbox files found.", "Point to the folder that holds the export (the one with the messages).")
        elif kind == "proton" and js == 0:
            add("src:" + p["id"], f"Export folder: {name}", "warn", f"{eml} .eml found but no Proton .json files, so labels and folders will be guessed.", "Use the Proton export tool's full output folder.")
        else:
            add("src:" + p["id"], f"Export folder: {name}", "ok", f"{eml} .eml, {mbox} .mbox, {js} .json found" + (" (counted the first 20,000 files)" if seen > 20000 else "") + ".")
    bb = ingest.status()
    ago = time.time() - bb["last_seen"] if bb["last_seen"] else None
    if ago is not None and ago < 90:
        add("bb", "Betterbird add-on", "ok", f"Connected (seen {int(ago)} s ago)" + (f", add-on {ingest.STATE.get('addon')}" if ingest.STATE.get("addon") else "") + ".")
        if ingest.STATE.get("addon") and ingest.STATE.get("wait_at") and time.time() - ingest.STATE["wait_at"] < 40:
            add("lp", "Instant pickup (long poll)", "ok", "The add-on is waiting for replies, so New message and Reply are picked up at once.")
        else:
            add("lp", "Instant pickup (long poll)", "warn", "The add-on is checking every 2 seconds (older add-on).", "Reinstall the add-on from Settings > Betterbird (version 1.4 or newer).")
    else:
        add("bb", "Betterbird add-on", "warn", "Not connected right now.", "Open Betterbird with the Email Sorter add-on installed, and check the pairing code in its options.")
    try:
        import replies
        r = replies.test_ai()
        add("reply_ai", "Local reply AI (Ollama)", "ok" if r["ok"] else "warn", r["message"], "" if r["ok"] else "Start Ollama and pull a model, or ignore this: built-in replies still work.")
    except Exception as e:
        add("reply_ai", "Local reply AI (Ollama)", "warn", str(e)[:200])
    try:
        free = shutil.disk_usage(str(ROOT)).free
        add("disk", "Disk space", "ok" if free > 500e6 else "warn", f"{free / 1e9:.1f} GB free.", "" if free > 500e6 else "Free some space; the database and reports grow with your mail.")
    except OSError:
        pass
    add("os", "System", "ok", f"{os.name} / Python {__import__('sys').version.split()[0]} / {os.cpu_count()} cores")
    worst = "fail" if any(c["status"] == "fail" for c in checks) else "warn" if any(c["status"] == "warn" for c in checks) else "ok"
    return {"checks": checks, "overall": worst, "at": int(time.time())}
