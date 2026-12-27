"""The app: a small web server on 127.0.0.1 plus the pages in web/. Run with start.py (or: python server.py).

Safety: listens on this computer only, rejects requests whose Host header is not local (DNS rebinding),
requires a custom header on every change, and only ever reads your export folders.
"""
import base64
import json
import mimetypes
import os
import re
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
from email.utils import getaddresses
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import addonask
import addonlink
import agenda
import aliases
import appctl
import changes
import common
import services
import updater
import tools
from common import CONFIG_DIR, ROOT, connect, get_profile, load_settings, profile_ids, read_json, source_of
import auth
import threads
import ingest
import invites
import jobs
import links
import security
import signin
import sorting
import vault

WEB = ROOT / "web"
EDITABLE = re.compile(r"^(rules_[a-z]+|risk|themes)\.json$")
HIDDEN_FOLDERS = {"sent", "drafts", "spam", "trash", "removed"}


class ApiError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


# ---------- helpers ----------

def inside(path, root):
    try:
        p, r = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(root))   # Windows ignores letter case
        return p == r or p.startswith(r + os.sep)
    except Exception:
        return False


def categories(conn, account, alias=""):
    w, p = ("account=? AND alias=?", (account, alias)) if alias else ("account=?", (account,))
    rows = conn.execute(f"SELECT category, subcategory, COUNT(*) n FROM emails WHERE {w} AND folder != 'removed' AND category IS NOT NULL "
                        "GROUP BY category, subcategory", p).fetchall()
    tree = {}
    for r in rows:
        t = tree.setdefault(r["category"], {"category": r["category"], "count": 0, "subs": []})
        t["count"] += r["n"]
        t["subs"].append({"sub": r["subcategory"], "count": r["n"]})
    out = sorted(tree.values(), key=lambda t: -t["count"])
    for t in out:
        t["subs"].sort(key=lambda s: -s["count"])
    unsorted = conn.execute(f"SELECT COUNT(*) FROM emails WHERE {w} AND folder != 'removed' AND category IS NULL", p).fetchone()[0]
    return out, unsorted


_acct_cache = {"t": 0.0, "v": None, "gen": -1}


def invalidate():
    _acct_cache["t"] = 0.0
    _scope_cache["key"] = None


def _accounts(s):
    """Per-profile counts and category trees: the costly part of the state. Reused for 3 seconds, dropped on any change."""
    if _acct_cache["v"] is not None and time.time() - _acct_cache["t"] < 3 and _acct_cache["gen"] == common.GEN["n"]:
        return _acct_cache["v"]
    conn = connect(check=False)
    acct = {}
    for p in s["profiles"]:
        a = p["id"]
        total = conn.execute("SELECT COUNT(*) FROM emails WHERE account=? AND folder != 'removed'", (a,)).fetchone()[0]
        tree, unsorted = categories(conn, a)
        risk = conn.execute("SELECT COUNT(*) FROM emails WHERE account=? AND folder != 'removed' AND risk_level>0 AND risk_ack=0", (a,)).fetchone()[0]
        kinds = {k: v for k, v in conn.execute("SELECT COALESCE(source,'none'), COUNT(*) FROM emails WHERE account=? GROUP BY 1", (a,))}
        acct[a] = {"total": total, "categories": tree, "unsorted": unsorted, "risk_open": risk, "by_source": kinds,
                   "source": p["source"], "name": p["name"], "kind": p["kind"], "effective_source": source_of(a),
                   **aliases.summary_for_state(conn, a)}
    conn.close()
    _acct_cache.update(t=time.time(), v=acct, gen=common.GEN["n"])
    return acct


_scope_cache = {"key": None, "t": 0.0, "v": None}


def _scope(s):
    """The same counts for the one address that is selected (settings: profile + alias), or None. An address with no mail (any more) does not count as selected."""
    a, alias = s.get("profile") or "", str(s.get("alias") or "").lower()
    if not alias or a not in [p["id"] for p in s["profiles"]]:
        return None
    key = (a, alias, common.GEN["n"])
    if _scope_cache["key"] == key and time.time() - _scope_cache["t"] < 3:
        return _scope_cache["v"]
    conn = connect(check=False)
    total, risk = conn.execute("SELECT COUNT(*), COALESCE(SUM(risk_level>0 AND risk_ack=0), 0) FROM emails WHERE account=? AND alias=? AND folder != 'removed'", (a, alias)).fetchone()
    tree, unsorted = categories(conn, a, alias)
    conn.close()
    v = {"alias": alias, "total": total, "risk_open": risk, "categories": tree, "unsorted": unsorted} if total else None
    _scope_cache.update(key=key, t=time.time(), v=v)
    return v


def state():
    s = load_settings()
    acct = _accounts(s)
    import importlib.util
    import ai_classify
    return {"settings": s, "accounts": acct, "scope": _scope(s), "kinds": common.KINDS, "app_version": updater.version(), "cores": __import__("pool").cores(), "jobs": common.all_jobs(), "running": jobs.running(), "running_all": jobs.running_all(),
            "ai": {"pending": ai_classify.pending_counts(), "sdk_installed": importlib.util.find_spec("anthropic") is not None,
                   "key_set": bool(os.environ.get("ANTHROPIC_API_KEY"))},
            "meta_keys": {p["id"]: common.kv_get(f"{p['id']}:meta_keys", {}) for p in s["profiles"]},
            "rule_errors": _rule_errors(), "root": str(ROOT),
            "security": security_status(),
            "betterbird": dict(ingest.status(), addon_bundled=addon_version()), "app": appctl.info(),
            "reminders": agenda.due()}


_rules_cache = {"stamp": None, "v": []}


def _rule_errors():
    stamp = tuple((p.name, p.stat().st_mtime_ns) for p in sorted(CONFIG_DIR.glob("*.json*")) if p.is_file())
    if _rules_cache["stamp"] != stamp:
        _rules_cache.update(stamp=stamp, v=sorting.RuleSet().errors + sorting.RiskSet().errors)
    return _rules_cache["v"]


def security_status():
    s = load_settings()
    return {"pin": vault.enabled(), "memory_backed": security.memory_backed(), "available": vault.available(),
            "auto_lock_minutes": s.get("security", {}).get("auto_lock_minutes", 15), "min_pin": vault.MIN_PIN,
            "offer": not vault.enabled() and not s.get("security", {}).get("skip_setup", False)}


def _row(mid):
    conn = connect(check=False)
    row = conn.execute("SELECT * FROM emails WHERE id=?", (mid,)).fetchone()
    conn.close()
    if not row:
        raise ApiError("No such message", 404)
    return row


def _pid(value):
    if value not in profile_ids():
        raise ApiError("Unknown profile", 404)
    return value


def list_messages(q):
    a = q.get("account", "")
    where, p = (["account=?"], [a]) if a else (["1=1"], [])
    if q.get("linked") == "1":
        where.append("id IN (SELECT email_id FROM links" + (" WHERE profile=?)" if a else ")"))
        p += [a] if a else []
    if q.get("category"):
        where.append("category=?"); p.append(q["category"])
        if q.get("sub"):
            where.append("subcategory=?"); p.append(q["sub"])
    if q.get("unsorted") == "1":
        where.append("category IS NULL")
    if q.get("sender"):
        where.append("group_key=?"); p.append(q["sender"])
    if q.get("alias"):
        where.append("alias=?"); p.append(q["alias"].lower())
    if q.get("noalias") == "1":
        where.append("alias IS NULL")
    if q.get("folder"):
        where.append("folder=?"); p.append(q["folder"])
    elif q.get("all") != "1":
        where.append("folder NOT IN ('spam','trash','removed')")
    else:
        where.append("folder != 'removed'")
    if q.get("risk") == "1":
        where.append("risk_level>0")
    if q.get("label"):
        where.append("labels LIKE ?"); p.append('%' + json.dumps(q["label"])[1:-1].replace('%', '') + '%')
    terms = (q.get("q") or "").split()[:6]
    conn = connect(check=False)
    if terms and common.has_fts(conn):
        # each word matches the start of a word in the subject, sender or preview
        expr = " ".join('"' + t.replace('"', '') + '"*' for t in terms if re.search(r"\w", t))
        if expr:
            where.append("id IN (SELECT rowid FROM emails_fts WHERE emails_fts MATCH ?)"); p.append(expr)
    else:
        for term in terms:
            like = "%" + term.replace("%", "").replace("_", r"\_") + "%"
            where.append("(subject LIKE ? ESCAPE '\\' OR from_addr LIKE ? ESCAPE '\\' OR from_name LIKE ? ESCAPE '\\' OR snippet LIKE ? ESCAPE '\\')")
            p += [like] * 4
    limit = min(int(q.get("limit", 60)), 200)
    offset = max(int(q.get("offset", 0)), 0)
    w = " AND ".join(where)
    cols = ("id, account, from_name, from_addr, group_key, subject, ts, category, subcategory, source, rule_id, "
            "confidence, risk_level, risk_types, unread, has_attach, folder, snippet, alias, thread, to_addr, rcpts")
    grouped = q.get("threads") == "1" and sqlite3.sqlite_version_info >= (3, 25, 0)
    if grouped:
        # One row per conversation: its newest message that is in this view, with how many messages the whole conversation has.
        key = "COALESCE(NULLIF(thread, ''), '#' || id)"
        total = conn.execute(f"SELECT COUNT(*) FROM (SELECT 1 FROM emails WHERE {w} GROUP BY account, {key})", p).fetchone()[0]
        rows = conn.execute(f"SELECT * FROM (SELECT {cols}, ROW_NUMBER() OVER (PARTITION BY account, {key} ORDER BY ts DESC, id DESC) rn, "
                            f"SUM(unread) OVER (PARTITION BY account, {key}) tunread FROM emails WHERE {w}) WHERE rn = 1 "
                            "ORDER BY ts DESC, id DESC LIMIT ? OFFSET ?", (*p, limit, offset)).fetchall()
        sizes = {}
        keys = sorted({(r["account"], r["thread"]) for r in rows if r["thread"]})
        for i in range(0, len(keys), 300):
            part = keys[i:i + 300]
            for r in conn.execute("SELECT account, thread, COUNT(*) n FROM emails WHERE folder != 'removed' AND (" + " OR ".join(["(account=? AND thread=?)"] * len(part)) + ") GROUP BY account, thread",
                                  [x for k in part for x in k]):
                sizes[(r["account"], r["thread"])] = r["n"]
    else:
        total = conn.execute(f"SELECT COUNT(*) FROM emails WHERE {w}", p).fetchone()[0]
        rows = conn.execute(f"SELECT {cols} FROM emails WHERE {w} ORDER BY ts DESC, id DESC LIMIT ? OFFSET ?", (*p, limit, offset)).fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d["snippet"] = (d["snippet"] or "")[:110]
        everyone = (d.pop("rcpts") or "").split()
        if d["folder"] in aliases.SENT and everyone:
            d["to_addr"] = shown([t.lstrip("*") for t in everyone])
        d["risk_types"] = json.loads(d["risk_types"]) if d["risk_types"] else []
        if grouped:
            d["tcount"] = max(1, sizes.get((d["account"], d["thread"]), 1)) if d.get("thread") else 1
            d["unread"] = 1 if (d.pop("tunread", 0) or 0) > 0 else 0
            d.pop("rn", None)
        out.append(d)
    return {"total": total, "rows": out, "threads": grouped}


# ---------- composing: addresses, attachments, drafts, contacts ----------
ADDR_OK = re.compile(r"^[^@\s<>\",;]+@[^@\s<>\",;]+\.[^@\s<>\",;]+$")
MAX_RCPTS = 50


def disposition(name):
    """Content-Disposition for a download. A header holds only plain ASCII, so other names go in the encoded form browsers understand."""
    name = "".join(c for c in os.path.basename(str(name or "")) if c.isprintable() and c not in '\\/:*?"<>|')[:150].strip(". ") or "file"
    plain = re.sub(r"[^A-Za-z0-9_.\- ]", "_", name)
    return f"attachment; filename=\"{plain}\"" + ("" if plain == name else "; filename*=UTF-8''" + quote(name, safe=""))


def _file_name(name):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", os.path.basename(str(name or "file")))[:120].strip(". ") or "file"


def files_of(b):
    """Attachments from the browser: [{name, type, b64}] -> [{name, type, data}], checked."""
    out, total = [], 0
    raw = b.get("attachments") or []
    if not isinstance(raw, list) or len(raw) > ingest.MAX_FILES:
        raise ApiError(f"Attach at most {ingest.MAX_FILES} files.", 400)
    for f in raw:
        if not isinstance(f, dict):
            raise ApiError("An attachment could not be read.", 400)
        name = _file_name(f.get("name"))
        try:
            data = base64.b64decode(str(f.get("b64") or ""), validate=True)
        except Exception:
            raise ApiError(f"The attachment {name} could not be read.", 400)
        ctype = str(f.get("type") or "")[:100]
        if not re.fullmatch(r"[\w.+-]+/[\w.+-]+", ctype):
            ctype = "application/octet-stream"
        if len(data) > ingest.MAX_FILE_BYTES:
            raise ApiError(f"{name} is larger than {ingest.MAX_FILE_BYTES / 1e6:.0f} MB.", 400)
        total += len(data)
        out.append({"name": name, "type": ctype, "data": data})
    if total > ingest.MAX_FILES_TOTAL:
        raise ApiError(f"Attachments together are larger than {ingest.MAX_FILES_TOTAL / 1e6:.0f} MB.", 400)
    return out


def people_of(value, label):
    """Recipients from the page ([{addr, name}] or text) -> [{addr, name}], checked."""
    items = value if isinstance(value, list) else []
    if isinstance(value, str):
        items = [{"name": n, "addr": a} for n, a in getaddresses([value]) if a or n]
    out = []
    for x in items[:200]:
        x = x if isinstance(x, dict) else {"addr": str(x)}
        a = str(x.get("addr") or "").strip()
        if not ADDR_OK.match(a) or len(a) > 200 or not a.isascii():
            raise ApiError(f"{label}: \"{a[:60]}\" is not an address that can be used.", 400)
        if a.lower() not in [p["addr"].lower() for p in out]:
            out.append({"addr": a, "name": " ".join("".join(c if c.isprintable() else " " for c in str(x.get("name") or "")).split())[:100]})
    return out


def recipients_of(b):
    """To, Cc and Bcc. Nobody is in two of them (the first one counts), so nobody gets the message twice."""
    to, cc, bcc = people_of(b.get("to"), "To"), people_of(b.get("cc"), "Cc"), people_of(b.get("bcc"), "Bcc")
    seen = {p["addr"].lower() for p in to}
    cc = [p for p in cc if p["addr"].lower() not in seen]
    seen |= {p["addr"].lower() for p in cc}
    bcc = [p for p in bcc if p["addr"].lower() not in seen]
    if len(to) + len(cc) + len(bcc) > MAX_RCPTS:
        raise ApiError(f"At most {MAX_RCPTS} recipients per message.", 400)
    return to, cc, bcc


def own_addresses(account):
    """The addresses that are certainly yours: listed on a profile, added by hand, or one Betterbird can send from.
    Not the aliases the app worked out from the mail (aliases.mine_set): those can be other people, and replies depend on this."""
    out = {i["email"] for i in ingest.identities()}
    for p in load_settings()["profiles"]:
        out |= {str(a).lower() for a in p.get("addresses", [])}
    if account:
        out |= set(aliases.conf(account)["add"])
    return out


def senders_for(conn, account, wanted, answering=True):
    """The From list for a message, which one to start with, and a remark if that is not the address the mail came to."""
    have = ingest.identities()
    emails = [i["email"] for i in have]
    known = [w for w in dict.fromkeys(w.strip().lower() for w in wanted if w)]
    prof = [str(a).lower() for a in (get_profile(account) or {}).get("addresses", [])] if account else []
    same = {ingest._canon(e): e for e in emails}      # proton.me, pm.me and protonmail.com are one mailbox
    pick = next((w for w in known if w in emails), "") or next((same[ingest._canon(w)] for w in known if ingest._canon(w) in same), "")
    note = ""
    if not pick:
        pick = next((p for p in prof if p in emails), "") or next((same[ingest._canon(p)] for p in prof if ingest._canon(p) in same), "") or (emails[0] if emails else "")
        if known and pick:
            note = f"{'This came to' if answering else 'You selected'} {known[0]}, which Betterbird has no sender address for. It will be sent from {pick}. (You can add the other one in Betterbird: Account Settings > Manage Identities.)"
    by = {}
    for p in load_settings()["profiles"]:
        for a in p.get("addresses", []):
            by.setdefault(ingest._canon(str(a)), p["id"])
    return {"senders": [dict(i, profile=by.get(ingest._canon(i["email"]), "")) for i in have], "from": pick, "from_note": note}


def write_start(q):
    """What the write window starts with."""
    import outgoing
    kind = q.get("kind") or "new"
    if kind not in ingest.KINDS:
        raise ApiError("Unknown kind of message", 400)
    conn = connect(check=False)
    try:
        if kind == "new":
            acct = str(q.get("account") or "")
            return dict(senders_for(conn, acct if acct in profile_ids() else "", [q.get("alias") or ""], answering=False), to=[], cc=[], subject="", quote="", files=[])
        row = _row(int(q.get("id") or 0))
        try:
            out = outgoing.begin(row, read_raw(row), kind, own_addresses(row["account"]))
        except outgoing.TooLarge:
            raise ApiError("This email is too long to quote. Reply to it in Betterbird.", 400)
        return dict(out, **senders_for(conn, row["account"], [row["alias"] or ""]))
    finally:
        conn.close()


def all_files(b):
    """The files the page carries, plus the ones of the email being forwarded (named by their place in it, so they do not travel through the page)."""
    files = files_of(b)
    row = raw = None
    for i in (b.get("original_files") or [])[:50]:
        if row is None:
            row = _row(int(b.get("ref_id") or 0))
            raw = read_raw(row)
        import mailview
        name, data = mailview.attachment_bytes(raw, int(i))
        if name is None:
            raise ApiError("An attachment of the original email could not be read.", 400)
        files.append({"name": _file_name(name), "type": mimetypes.guess_type(name)[0] or "application/octet-stream", "data": data})
    if len(files) > ingest.MAX_FILES or sum(len(f["data"]) for f in files) > ingest.MAX_FILES_TOTAL:
        raise ApiError(f"Attach at most {ingest.MAX_FILES} files, {ingest.MAX_FILES_TOTAL / 1e6:.0f} MB together.", 400)
    return files


def send_mail(b):
    """The Send button, after its confirmation. Builds the finished email and queues it for Betterbird."""
    import outgoing
    if b.get("confirmed") is not True:
        raise ApiError("Nothing was sent: the confirmation is missing.", 400)
    kind = str(b.get("kind") or "new")
    if kind not in ingest.KINDS:
        raise ApiError("Unknown kind of message", 400)
    to, cc, bcc = recipients_of(b)
    sender = str(b.get("from") or "").strip().lower()
    who = next((i for i in ingest.identities() if i["email"] == sender), {"email": sender, "name": ""})
    irt = refs = ""
    if kind in ("reply", "replyAll", "forward") and b.get("ref_id"):
        row = _row(int(b["ref_id"]))
        irt, refs = outgoing.thread_headers(read_raw(row), row["msgid"])
        if kind == "forward":
            irt = ""
    rt = people_of(b.get("reply_to") or "", "Reply-To")
    answer = None
    if b.get("answer"):
        if kind != "reply" or not b.get("ref_id"):
            raise ApiError("The invitation this answers is no longer here, so nothing was sent.", 400)
        conn = connect(check=False)
        try:
            answer = invites.reply(read_raw(row), str(b["answer"]), sender, who["name"], own_addresses(row["account"]), [row["alias"], row["to_addr"]])
        except ValueError as e:
            raise ApiError(str(e), 400)
        finally:
            conn.close()
        if answer["to"].lower() not in [p["addr"].lower() for p in to]:
            raise ApiError(f"The answer to an invitation has to go to its organizer: add {answer['to']} to To.", 400)
    try:
        m = outgoing.build({"addr": sender, "name": who["name"]}, to, cc, bcc, str(b.get("subject") or "")[:900], b.get("html"), all_files(b), reply_to=rt[0]["addr"] if rt else "",
                           plain=bool(b.get("plain")), priority=str(b.get("priority") or ""), receipt=bool(b.get("receipt")), in_reply_to=irt, references=refs, answer=answer["ics"] if answer else b"")
        only = lambda ps: [p["addr"] for p in ps]
        return {"id": ingest.request_send(m["raw"], m["id"], sender, only(to), only(cc), only(bcc), dsn=bool(b.get("dsn")), draft=int(b.get("draft") or 0),
                                          then=(lambda: _with_db(invites.answered, answer["done"])) if answer else None)}
    except ConnectionError as e:
        raise ApiError(str(e), 409)
    except ValueError as e:
        raise ApiError(str(e), 400)


def _with_db(fn, *args):
    """Runs fn(conn, ...) and keeps what it changed, all of it or nothing."""
    conn = connect(check=False)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            return fn(conn, *args)
    finally:
        conn.close()


def invite_show(mid):
    """The meeting invitation in an email, and what your calendar has of it."""
    row = _row(mid)
    conn = connect(check=False)
    try:
        return invites.show(conn, row, read_raw(row), own_addresses(row["account"]), read_raw)
    finally:
        conn.close()


def invite_change(b, fn):
    """The buttons on an invitation: add to the calendar (or change what is there), take out of it."""
    r = _with_db(fn, read_raw(_row(int(b.get("id") or 0))), int(b.get("n") or 0))
    agenda.kick()
    return r


def contacts_for(q):
    """Address suggestions while typing: people who wrote to you and people you wrote to, most frequent first. No bulk or no-reply senders."""
    term, everyone = (q.get("q") or "").strip().lower()[:60], q.get("all") == "1"      # all=1: the Contacts window, which starts with a list
    if len(term) < 2 and not everyone:
        return {"contacts": []}
    like = "%" + term.replace("%", "").replace("_", "\\_") + "%"
    a = q.get("account", "")
    acct, ap = ("account=? AND", [a]) if a else ("", [])
    conn = connect(check=False)
    start = term.replace("%", "").replace("_", "\\_") + "%"
    rows = conn.execute(
        "SELECT addr, MAX(name) name, SUM(n) n, MAX(LOWER(addr) LIKE ? ESCAPE '\\' OR LOWER(name) LIKE ? ESCAPE '\\' OR LOWER(name) LIKE '% ' || ? ESCAPE '\\') pre FROM ("
        f" SELECT from_addr addr, from_name name, COUNT(*) n FROM emails WHERE {acct} is_bulk=0 AND is_auto=0 AND folder NOT IN ('spam','trash','removed','sent','drafts')"
        "  AND (from_addr LIKE ? ESCAPE '\\' OR LOWER(from_name) LIKE ? ESCAPE '\\') GROUP BY from_addr"
        " UNION ALL"
        f" SELECT to_addr addr, '' name, COUNT(*) * 3 n FROM emails WHERE {acct} folder='sent' AND to_addr LIKE ? ESCAPE '\\' GROUP BY to_addr"
        ") WHERE addr != '' GROUP BY addr ORDER BY pre DESC, n DESC LIMIT " + ("400" if everyone else "30"), (start, start, start, *ap, like, like, *ap, like)).fetchall()
    conn.close()
    skip = re.compile(r"(no-?reply|do-?not-?reply|mailer-daemon|postmaster|bounce)", re.I)
    return {"contacts": [{"addr": r["addr"], "name": r["name"] or "", "n": r["n"]} for r in rows if not skip.search(r["addr"])][:200 if everyone else 8]}


DRAFT_COLS = "id, account, kind, ref_id, sender, to_addr, cc, bcc, subject, html, body, files, opts, updated"


def draft_out(r, with_files):
    files = json.loads(r["files"] or "[]")
    d = {"id": r["id"], "account": r["account"], "kind": r["kind"], "ref_id": r["ref_id"], "from": r["sender"] or "", "to": r["to_addr"] or "", "cc": r["cc"] or "",
         "bcc": r["bcc"] or "", "subject": r["subject"] or "", "html": r["html"] or "", "body": r["body"] or "", "updated": r["updated"], "opts": json.loads(r["opts"] or "{}"),
         "files": [{"name": f["name"], "size": f.get("size", 0), **({"type": f["type"], "b64": f["b64"]} if with_files else {})} for f in files]}
    return d


def drafts_list(q):
    a, alias = q.get("account", ""), q.get("alias", "").lower() if q.get("account") else ""
    conn = connect(check=False)
    rows = conn.execute(f"SELECT {DRAFT_COLS} FROM drafts" + (" WHERE account=?" if a else "") + (" AND LOWER(sender)=?" if alias else "") + " ORDER BY updated DESC LIMIT 100", [x for x in (a, alias) if x]).fetchall()
    conn.close()
    return {"drafts": [dict(draft_out(r, False), html="", body=(r["body"] or "")[:140]) for r in rows]}


def draft_get(did):
    conn = connect(check=False)
    r = conn.execute(f"SELECT {DRAFT_COLS} FROM drafts WHERE id=?", (did,)).fetchone()
    conn.close()
    if not r:
        raise ApiError("That draft is gone.", 404)
    return draft_out(r, True)


def draft_save(b):
    """Saves (or updates) a draft in this app only. Nothing is sent. Attachments are kept only when the request carries them."""
    acct = str(b.get("account") or "")
    if acct and acct not in profile_ids():
        raise ApiError("Unknown profile", 404)
    kind = str(b.get("kind") or "new")
    if kind not in ingest.KINDS:
        raise ApiError("Unknown draft kind", 400)
    import outgoing
    try:
        safe_html = outgoing.clean(b.get("html"), hold=True)[0]
    except ValueError as e:
        raise ApiError(str(e), 400)
    mine = re.split(r'<div data-orig="1">', safe_html, maxsplit=1)[0]   # the list shows your words, not the quoted email
    text = outgoing.text_of(mine)
    fields = [acct, kind, int(b.get("ref_id") or 0) or None, str(b.get("from") or "")[:200], str(b.get("to") or "")[:2000], str(b.get("cc") or "")[:2000],
              str(b.get("bcc") or "")[:2000], str(b.get("subject") or "")[:300], safe_html, text[:50_000], int(time.time())]
    opts, has_files = outgoing.options_of(b), "attachments" in b
    files = None
    if has_files:
        files = json.dumps([{"name": f["name"], "type": f["type"], "size": len(f["data"]), "b64": base64.b64encode(f["data"]).decode("ascii")} for f in all_files(b)])
    conn = connect(check=False)
    did = int(b.get("id") or 0)
    if did and conn.execute("SELECT 1 FROM drafts WHERE id=?", (did,)).fetchone():
        conn.execute("UPDATE drafts SET account=?, kind=?, ref_id=?, sender=?, to_addr=?, cc=?, bcc=?, subject=?, html=?, body=?, updated=?, opts=? WHERE id=?", (*fields, opts, did))
        if has_files:
            conn.execute("UPDATE drafts SET files=? WHERE id=?", (files, did))
    else:
        if conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] >= 100:
            conn.close()
            raise ApiError("You have 100 drafts. Delete some first.", 409)
        cur = conn.execute("INSERT INTO drafts(account, kind, ref_id, sender, to_addr, cc, bcc, subject, html, body, updated, files, opts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (*fields, files or "[]", opts))
        did = cur.lastrowid
    conn.commit(); conn.close()
    common.notify()
    return {"id": did, "updated": fields[-1]}


def draft_delete(did):
    conn = connect(check=False)
    conn.execute("DELETE FROM drafts WHERE id=?", (did,))
    conn.commit(); conn.close()
    common.notify()
    return {"ok": True}


def thread_of(mid):
    """Every message of the conversation this message belongs to (any folder except removed), oldest first."""
    row = _row(mid)
    conn = connect(check=False)
    if row["thread"]:
        rows = conn.execute("SELECT id, from_name, from_addr, subject, ts, folder, unread, has_attach, snippet FROM emails "
                            "WHERE account=? AND thread=? AND folder != 'removed' ORDER BY ts ASC, id ASC LIMIT 200", (row["account"], row["thread"])).fetchall()
    else:
        rows = conn.execute("SELECT id, from_name, from_addr, subject, ts, folder, unread, has_attach, snippet FROM emails WHERE id=?", (mid,)).fetchall()
    conn.close()
    return {"id": mid, "messages": [dict(r, snippet=(r["snippet"] or "")[:140]) for r in rows]}


def relocate(src, root):
    """If src was inside a folder with the same name as root but at another place, return the matching file under root."""
    parts = os.path.normpath(src).replace("\\", "/").split("/")
    name = os.path.basename(os.path.normpath(root)).lower()
    for i in range(len(parts) - 2, -1, -1):
        if parts[i].lower() == name:
            cand = os.path.join(root, *parts[i + 1:])
            return cand if os.path.exists(cand) and inside(cand, root) else None
    return None


def read_raw(row):
    s = source_of(row["account"])
    src = row["src"]
    # Mail pushed from Betterbird lives in the app's own copy (data/ingest/<profile>), whatever the profile kind is.
    own = [str(common.ingest_dir(row["account"])), str(common.ROOT / "data" / "demo")]   # folders the app made itself
    ok = bool(src) and ((bool(s) and inside(src, s)) or any(inside(src, o) for o in own))
    if bool(src) and not ok and s:
        # The export folder moved (new drive letter, renamed parent folder, restored backup). Look for the same file under the folder
        # now set for this profile, matching on the folder's own name. The result must still sit inside that folder.
        moved = relocate(src, s)
        if moved:
            src, ok = moved, True
    if not ok:
        raise ApiError(f"This message is outside your export folder, or the folder setting changed. "
                       f"It was read from: {src or '(unknown)'}. This profile's folder is: {s or '(not set)'}. "
                       "Set the folder again under Import and profiles (in the top menu), then Quick run.", 404)
    if not os.path.exists(src):
        raise ApiError("The file is no longer there. Is the export folder still in place?", 404)
    if src.endswith(".enc"):
        import security
        return security.load_file(src)
    with open(src, "rb") as f:
        if row["off"] is not None:
            f.seek(row["off"])
            return f.read(row["len"])
        return f.read()


def shown(addrs, most=10):
    """Addresses for a line on the screen."""
    return ", ".join(addrs[:most]) + (f" and {len(addrs) - most} more" if len(addrs) > most else "")


def to_line(row, raw):
    """Who a message was addressed to. to_addr holds one address and is empty when there are several, so those are read from the message."""
    if row["to_addr"] and len((row["rcpts"] or "").split()) < 2:
        return row["to_addr"]
    import outgoing
    from mailparse import parse_bytes
    return shown([p["addr"] for p in outgoing._people_of(parse_bytes(raw[:aliases.HEAD_BYTES], headers_only=True), "To")]) or row["to_addr"]


def message_detail(mid, remote):
    import mailview
    conn = connect(check=False)
    row = conn.execute("SELECT * FROM emails WHERE id=?", (mid,)).fetchone()
    conn.close()
    if not row:
        raise ApiError("No such message", 404)
    raw = read_raw(row)
    allow = bool(remote) and True
    view = mailview.render_message(raw, allow_remote=allow)
    labels = json.loads(row["labels"] or "[]")
    conn = connect(check=False)
    mentions = [dict(x, other_name=(get_profile(x["other"]) or {}).get("name", x["other"])) for x in links.links_for_message(conn, mid)]
    conn.close()
    return {"mentions": mentions, "profile_name": (get_profile(row["account"]) or {}).get("name", row["account"]), "id": row["id"], "account": row["account"], "from_name": row["from_name"], "from_addr": row["from_addr"],
            "reply_to": row["reply_to"], "can_reply_all": len((row["rcpts"] or "").split()) > 1,
            "group_key": row["group_key"], "to": to_line(row, raw), "alias": row["alias"], "rcpts": [t.lstrip("*") for t in (row["rcpts"] or "").split()], "subject": row["subject"], "ts": row["ts"], "labels": labels,
            "folder": row["folder"], "category": row["category"], "subcategory": row["subcategory"], "source": row["source"],
            "rule_id": row["rule_id"], "confidence": row["confidence"], "risk_level": row["risk_level"],
            "risk_types": json.loads(row["risk_types"] or "[]"), "risk_reasons": row["risk_reasons"], "risk_ack": row["risk_ack"],
            "auth": row["auth"], "has_unsub": row["has_unsub"], "list_id": row["list_id"],
            "has_cal": bool(row["has_cal"]) or any(a["name"].lower().endswith(".ics") for a in view["attachments"]),
            "frame": mailview.frame_document(view["body_html"], allow), "blocked_images": view["blocked_images"],
            "attachments": view["attachments"], "headers": view["headers"], "unread": row["unread"], "mailbox": changes.for_message(row),
            "proton_meta": json.loads(row["extra"]) if row["extra"] else None}


def attachment(mid, index):
    import mailview
    conn = connect(check=False)
    row = conn.execute("SELECT * FROM emails WHERE id=?", (mid,)).fetchone()
    conn.close()
    if not row:
        raise ApiError("No such message", 404)
    name, data = mailview.attachment_bytes(read_raw(row), index)
    if data is None:
        raise ApiError("No such attachment", 404)
    return name, data


def risk_list(q):
    where, p = ["risk_level>0"], []
    if q.get("account") in profile_ids():
        where.append("account=?"); p.append(q["account"])
        if q.get("alias"):
            where.append("alias=?"); p.append(q["alias"].lower())
    mine, mp = " AND ".join(where), list(p)      # the mailbox (or address) that is selected: the counts at the top are for that too
    where.append("risk_ack=?"); p.append(1 if q.get("ack") == "1" else 0)
    if q.get("level"):
        where.append("risk_level=?"); p.append(int(q["level"]))
    if q.get("type"):
        where.append("risk_types LIKE ?"); p.append('%"' + q["type"].replace("%", "") + '"%')
    if q.get("days"):
        where.append("ts>=?"); p.append(int(time.time()) - int(q["days"]) * 86400)
    limit, offset = min(int(q.get("limit", 100)), 300), int(q.get("offset", 0))
    conn = connect(check=False)
    w = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) FROM emails WHERE {w}", p).fetchone()[0]
    rows = conn.execute("SELECT id, account, from_name, from_addr, subject, ts, risk_level, risk_types, risk_reasons, category, "
                        f"subcategory, folder FROM emails WHERE {w} ORDER BY risk_level DESC, ts DESC LIMIT ? OFFSET ?",
                        (*p, limit, offset)).fetchall()
    types = {}
    for r in conn.execute(f"SELECT risk_types FROM emails WHERE {mine} AND risk_ack=0", mp):
        for t in json.loads(r[0] or "[]"):
            types[t] = types.get(t, 0) + 1
    lv = {r[0]: r[1] for r in conn.execute(f"SELECT risk_level, COUNT(*) FROM emails WHERE {mine} AND risk_ack=0 GROUP BY 1", mp)}
    conn.close()
    out = [dict(r, risk_types=json.loads(r["risk_types"] or "[]")) for r in rows]
    labels = (read_json(CONFIG_DIR / "risk.json", {}) or {}).get("types", {})
    return {"total": total, "rows": out, "types": types, "levels": lv, "type_labels": labels}


def breach_list(q):
    import breaches
    acct = q.get("account") if q.get("account") in profile_ids() else None
    ack = {"1": True, "0": False}.get(q.get("ack", "0"))
    conn = connect(check=False)
    try:
        r = breaches.scan(conn, account=acct, alias=(q.get("alias") or "").lower() if acct else "", ack=ack, days=int(q["days"]) if q.get("days") else None)
    finally:
        conn.close()
    for g in r["groups"]:
        g["accounts"] = [pname_of(a) for a in g["accounts"]]
    for m in r["rows"]:
        m["profile"] = pname_of(m["account"])
    return r


def pname_of(a):
    p = get_profile(a)
    return (p or {}).get("name") or a


def label_inventory(account):
    conn = connect(check=False)
    counts = {}
    for r in conn.execute("SELECT labels, COUNT(*) n FROM emails WHERE (account=? OR ?='') GROUP BY labels", (account, account)):
        for l in json.loads(r["labels"] or "[]"):
            counts[l] = counts.get(l, 0) + r["n"]
    conn.close()
    return sorted(({"label": k, "count": v} for k, v in counts.items()), key=lambda x: -x["count"])


def senders(q):
    conn = connect(check=False)
    where, p = ["account=?"], [q.get("account", "")]
    if q.get("category"):
        where.append("category=?"); p.append(q["category"])
        if q.get("sub"):
            where.append("subcategory=?"); p.append(q["sub"])
    if q.get("unsorted") == "1":
        where.append("category IS NULL")
    rows = conn.execute(f"SELECT group_key, COUNT(*) n, MAX(from_name) name FROM emails WHERE {' AND '.join(where)} "
                        "GROUP BY group_key ORDER BY n DESC LIMIT 60", p).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def fs_list(path):
    path = path or str(Path.home())
    p = Path(path).expanduser()
    if not p.is_dir():
        raise ApiError("Not a folder")
    dirs, eml, mbox = [], 0, 0
    try:
        for e in sorted(os.scandir(p), key=lambda e: e.name.lower()):
            if e.is_dir(follow_symlinks=False) and not e.name.startswith("."):
                dirs.append(e.name)
            elif e.name.lower().endswith(".eml"):
                eml += 1
            elif e.name.lower().endswith(".mbox"):
                mbox += 1
    except PermissionError:
        raise ApiError("No permission to open that folder")
    roots = [str(Path.home())] + ([f"{c}:\\" for c in "CDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{c}:\\")] if os.name == "nt" else ["/"])
    return {"path": str(p.resolve()), "parent": str(p.resolve().parent), "dirs": dirs, "eml": eml, "mbox": mbox, "roots": roots}


# ---------- config files ----------

def config_names():
    return sorted(p.name for p in CONFIG_DIR.glob("*.json") if EDITABLE.match(p.name)) + ["settings.json"]


def validate_config(name, data):
    from engine import Rule, compile_cond
    if name.startswith("rules_"):
        items = data.get("rules") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError('Expected a list of rules, or {"rules": [...]}')
        ids = set()
        for i, raw in enumerate(items):
            try:
                Rule(raw, "user")
            except Exception as exc:
                raise ValueError(f"Rule #{i + 1} ({raw.get('id', '?') if isinstance(raw, dict) else '?'}): {exc}")
            if raw.get("id") in ids:
                raise ValueError(f"Duplicate rule id {raw.get('id')}")
            ids.add(raw.get("id"))
    elif name == "risk.json":
        for i, raw in enumerate(data.get("rules", [])):
            try:
                compile_cond(raw.get("match") or {})
                if raw.get("exclude"):
                    compile_cond(raw["exclude"])
            except Exception as exc:
                raise ValueError(f"Risk rule #{i + 1} ({raw.get('id', '?')}): {exc}")
    elif name == "themes.json":
        if not isinstance(data, dict) or not all(isinstance(v, dict) and isinstance(v.get("vars"), dict) for v in data.values()):
            raise ValueError("Each theme needs a name, a mode and a vars object")


def save_config(name, text):
    if name not in config_names():
        raise ApiError("Unknown config file", 404)
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ApiError(f"Not valid JSON: {exc}")
    try:
        validate_config(name, data)
    except ValueError as exc:
        raise ApiError(str(exc))
    if name == "settings.json" and isinstance(data, dict) and (data.get("betterbird") or {}).get("mailbox_changes") and not changes.on():
        raise ApiError("Switch on changes in your mailbox under Settings > Betterbird, where it says what that means.")
    path = CONFIG_DIR / name
    old = common.read_text(path)
    common.write_text(path, text if text.endswith("\n") else text + "\n")
    if name == "settings.json":
        try:
            common.check_safe_paths()
        except RuntimeError as exc:
            if old is None:
                path.unlink(missing_ok=True)
            else:
                common.write_text(path, old)
            raise ApiError(str(exc))



def addon_version():
    try:
        return json.loads((ROOT / "betterbird_addon" / "manifest.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return ""


def save_addon():
    """Writes the add-on into your Downloads folder and shows it there (a download link does not work in the app's own window)."""
    data = addon_package()
    folder = Path.home() / "Downloads"
    if not folder.is_dir():
        folder = Path.home()
    out = folder / f"email-sorter-betterbird-{addon_version() or 'addon'}.xpi"
    out.write_bytes(data)
    try:
        if os.name == "nt":
            subprocess.Popen([common.system_exe("explorer.exe"), "/select,", str(out)])
        elif sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/open", "-R", str(out)])
        else:
            subprocess.Popen(["xdg-open", str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)   # noqa: S607 (found on your own PATH; its place differs per Linux)
    except OSError:
        pass
    return {"path": str(out), "version": addon_version()}


def addon_package():
    """The Betterbird add-on as an .xpi (a zip), built from the betterbird_addon folder."""
    import io
    import zipfile
    buf = io.BytesIO()
    folder = ROOT / "betterbird_addon"
    try:   # never hand out a broken add-on: every file must be present and the manifest must parse
        man = json.loads((folder / "manifest.json").read_text("utf-8"))
        assert man.get("version") and man.get("manifest_version") == 2
        for name in ("background.js", "sign.js", "changes.js", "send_api.js", "send_schema.json", "link_api.js", "link_schema.json", "options.js", "options.html", "icon.svg"):
            assert (folder / name).stat().st_size > 0, name
    except Exception as e:
        raise ApiError("The add-on files in this install are damaged (" + str(e)[:80] + "). Install the newest version again.")
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(folder).as_posix())
    return buf.getvalue()


def _clean_profile(b, existing=None):
    name = str(b.get("name") or "").strip()[:60]
    kind = b.get("kind") or (existing or {}).get("kind")
    if not name:
        raise ApiError("Give the profile a name")
    if kind not in common.KINDS:
        raise ApiError("Unknown kind")
    addrs = b.get("addresses", (existing or {}).get("addresses", []))
    if isinstance(addrs, str):
        addrs = re.split(r"[,\s;]+", addrs)
    addrs = [a.strip().lower() for a in addrs if "@" in a]
    return {"name": name, "kind": kind, "source": str(b.get("source", (existing or {}).get("source", "")) or "").strip(), "addresses": addrs}


def _save_profiles(profs, old):
    common.save_settings({"profiles": profs})
    try:
        common.check_safe_paths()
    except RuntimeError as exc:
        common.save_settings({"profiles": old})
        raise ApiError(str(exc))


def profile_add(b):
    old = load_settings()["profiles"]
    p = _clean_profile(b)
    p["id"] = common.new_profile_id(p["name"], [x["id"] for x in old])
    _save_profiles(old + [p], old)
    return p


def profile_update(pid, b):
    old = load_settings()["profiles"]
    cur = next((x for x in old if x["id"] == pid), None)
    if not cur:
        raise ApiError("No such profile", 404)
    new = {**_clean_profile(b, cur), "id": pid}
    _save_profiles([new if x["id"] == pid else x for x in old], old)
    return new


def profile_delete(pid):
    old = load_settings()["profiles"]
    if pid not in [x["id"] for x in old]:
        raise ApiError("No such profile", 404)
    if jobs.running():
        raise ApiError("A job is running. Wait for it to finish first.", 409)
    conn = connect(check=False)
    conn.execute("DELETE FROM emails WHERE account=?", (pid,))
    conn.execute("DELETE FROM links WHERE profile=? OR other=?", (pid, pid))
    conn.execute("DELETE FROM jobs WHERE key LIKE ?", (pid + ":%",))
    changes.forget(conn, pid)
    conn.commit(); conn.close()
    common.save_settings({"profiles": [x for x in old if x["id"] != pid]})
    if load_settings()["profile"] == pid:
        common.save_settings({"profile": ""})
    return {"ok": True}


def testlab_clear():
    """Remove everything the fake Betterbird put into the app: its profiles, their mail, and the stored copies."""
    import testlab
    removed = []
    for p in list(load_settings()["profiles"]):
        if any(str(a).lower().endswith("@" + testlab.DOMAIN) for a in p.get("addresses", [])):
            profile_delete(p["id"])
            shutil.rmtree(common.ingest_dir(p["id"]), ignore_errors=True)
            removed.append(p["name"])
    testlab.LAB.update(size=0, next=0)
    common.bump()
    common.notify()
    return {"removed": removed}


def rules_listing(account):
    from engine import RuleSet
    hits = sorting.rule_hits(account)
    rs = RuleSet(account if account in profile_ids() else None)
    builtin = []
    for r in rs.rules:
        if r.origin == "user":
            continue
        builtin.append({"id": r.id, "name": r.name, "category": r.category, "subcategory": r.sub, "confidence": r.conf,
                        "origin": r.origin, "hits": hits.get(r.id, 0)})
    user = sorting.user_rules()
    for u in user:
        u["hits"] = hits.get(u.get("id"), 0)
    conn = sorting.connect(check=False)
    acct_sql, params = ("account=?", (account,)) if account in profile_ids() else ("1=1", ())
    by = {r["source"] or "none": r["n"] for r in conn.execute(
        f"SELECT source, COUNT(*) n FROM emails WHERE {acct_sql} AND folder != 'removed' AND category IS NOT NULL GROUP BY source", params)}
    noid = conn.execute(f"SELECT COUNT(*) FROM emails WHERE {acct_sql} AND source IN ('rule','user') AND rule_id IS NULL", params).fetchone()[0]
    total = conn.execute(f"SELECT COUNT(*) FROM emails WHERE {acct_sql} AND folder != 'removed'", params).fetchone()[0]
    conn.close()
    return {"user": user, "builtin": builtin, "summary": {"total": total, "by_source": by, "rule_without_id": noid}}


def rerun_rules(account):
    """Apply rules right away for small mailboxes; otherwise start a background job."""
    conn = connect(check=False)
    n = conn.execute("SELECT COUNT(*) FROM emails WHERE account=?", (account,)).fetchone()[0]
    conn.close()
    if n <= 20000 and not jobs.running():
        res = sorting.apply_rules([account])
        return {"applied": True, "changed": res.get("changed", 0)}
    if jobs.running():
        return {"applied": False, "message": f"{jobs.running()} is running; press Run rules when it finishes."}
    jobs.start(account, "rules")
    return {"applied": False, "message": "Large mailbox: re-sorting in the background."}


# ---------- HTTP ----------

def make_demo():
    import demo
    dest = ROOT / "data" / "demo"
    shutil.rmtree(dest, ignore_errors=True)
    res = demo.build(dest, 16000)
    common.save_settings({"profiles": [
        {"id": "proton", "name": "Proton", "kind": "proton", "source": res["proton"], "addresses": ["you@example.com"]},
        {"id": "gmail", "name": "Gmail", "kind": "gmail", "source": res["gmail"], "addresses": ["alex.demo@gmail.com"]},
        {"id": "gmail-work", "name": "Gmail (work)", "kind": "gmail", "source": res["gmail2"], "addresses": ["alex.work@gmail.com"]}]})
    return res


mimetypes.add_type("image/svg+xml", ".svg")   # Windows can map .svg to something else in its registry

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https: http:; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")


class Server(ThreadingHTTPServer):
    """One port for both: plain HTTP for the app's own window, HTTPS for the Betterbird add-on (addonlink.py). A TLS connection starts with byte 0x16."""
    daemon_threads = True

    def finish_request(self, request, client_address):   # runs in the connection's own thread
        request.settimeout(Handler.timeout)
        if request.recv(1, socket.MSG_PEEK) != b"\x16":
            return super().finish_request(request, client_address)
        ctx = addonlink.context()
        if ctx:
            with ctx.wrap_socket(request, server_side=True) as tls:
                super().finish_request(tls, client_address)

    def handle_error(self, request, client_address):
        pass   # a browser or the add-on closing a connection half-way is not an error


class Handler(BaseHTTPRequestHandler):
    _cookies = ()
    _signer = None       # (session key, counter) of the signed add-on request being answered
    _body_done = True    # False while the request's body has not been read off the connection
    server_version = "EmailSorter"
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True   # head and body are written separately; without this the system holds the body back (about 40 ms per answer on Linux)
    timeout = 60         # seconds a connection may stall while sending us something (long polls do not read, so they are not affected)

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", extra=None):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Content-Security-Policy", CSP)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        for c in self._cookies:
            self.send_header("Set-Cookie", c)
        if self._signer:   # proves to the add-on that this answer comes from the app it paired with (see ingest.sign_response)
            self.send_header(ingest.RESPONSE_HEADER, ingest.sign_response(*self._signer, code, body))
            self.send_header("Access-Control-Expose-Headers", ingest.RESPONSE_HEADER)
        if not self._body_done:
            # The request was answered without reading its body. The unread bytes must never be taken for the next request
            # (a web page could smuggle one in that way), so this connection ends here.
            self.close_connection = True
            self.send_header("Connection", "close")
        try:
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionError, ssl.SSLError):   # the window or the add-on went away before it got its answer
            self.close_connection = True

    def _host_ok(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        return host in ("127.0.0.1", "localhost", "::1")

    def _port(self):
        return self.server.server_address[1]

    def _session_ok(self, purpose="app"):
        from http.cookies import SimpleCookie
        jar = SimpleCookie(self.headers.get("Cookie") or "")
        m = jar.get(auth.cookie_name(self._port(), purpose))
        return auth.valid(m.value if m else None, purpose)

    def _link_binding(self):
        """What ties the pairing to this connection: the fingerprint of the certificate it uses. None = not HTTPS, so no add-on may use it.
        The test edition's fake Betterbird is a page in a browser, which cannot accept the certificate. It is let in without HTTPS, but only from
        a window that is signed in to the app like the app's own."""
        if isinstance(self.connection, ssl.SSLSocket):
            return addonlink.fingerprint()
        if (ROOT / "testlab.py").exists() and self._session_ok():
            return "test-lab"
        return None

    def _origin_ok(self, ingest_path):
        """Writes must come from this very page (or, for the Betterbird add-on, from the add-on)."""
        origin = self.headers.get("Origin")
        if origin and origin != "null":
            host = self.headers.get("Host") or ""
            if origin not in (f"http://{host}",):
                if not (ingest_path and origin.startswith("moz-extension://")):
                    return False
        elif origin == "null":
            return False
        site = self.headers.get("Sec-Fetch-Site")
        if site and site not in ("same-origin", "none") and not (ingest_path and site == "cross-site"):
            return False
        return True

    def _dispatch(self, method):
        self._cookies, self._signer = [], None
        self._body_done = self.headers.get("Transfer-Encoding") is None and (self.headers.get("Content-Length") or "0").strip() == "0"
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        if self.headers.get("Transfer-Encoding") is not None or len(self.headers.get_all("Content-Length") or []) > 1:
            return self._send(400, {"error": "unsupported request"})
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if not url.path.startswith("/api/"):
            if isinstance(self.connection, ssl.SSLSocket):
                return self._send(404, {"error": "only the add-on uses this"})
            return self._static(url.path) if method == "GET" else self._send(405, {"error": "no"})
        api = url.path[5:]
        is_ingest = api.startswith("ingest/")
        if not self._origin_ok(is_ingest):
            return self._send(403, {"error": "cross-site request refused"})
        if is_ingest and api != "ingest/hello" and not self._link_binding():
            ingest.STATE["no_https_at"] = time.time()
            return self._send(426, {"error": "This add-on is too old: it does not use HTTPS. Install the one from Settings > Betterbird in the app."}, extra={"Upgrade": "TLS/1.2"})
        if not is_ingest and isinstance(self.connection, ssl.SSLSocket):
            return self._send(404, {"error": "only the add-on uses this"})
        # Who is asking is settled before a body is read, so a program that is not signed in cannot make the app hold a large upload.
        public = api in auth.PUBLIC
        if is_ingest:
            if not public and not ingest.known_session(self.headers):
                return self._refuse_ingest()
        else:
            if method != "GET" and self.headers.get("X-Requested-With") != "sorter":
                return self._send(403, {"error": "missing header"})
            if not public:
                if not self._session_ok() and not (api in auth.SIGNIN_ONLY and self._session_ok("signin")):
                    if vault.enabled() and not vault.unlocked():
                        return self._send(423, {"error": "Locked", "locked": True})
                    return self._send(401, {"error": "Not signed in", "need": "pin" if vault.enabled() else "link"})
                if vault.enabled() and not vault.unlocked():
                    return self._send(423, {"error": "Locked", "locked": True})
        body_raw = b""
        if method != "GET":
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._send(400, {"error": "bad length"})
            if n < 0 or n > (100_000 if public else 80_000_000 if is_ingest else 32_000_000 if api in ("send", "drafts/save") else 800_000_000 if api in ("backup/inspect", "backup/restore") else 8_000_000):
                return self._send(413, {"error": "too large"})
            body_raw = self.rfile.read(n) if n else b""
            if len(body_raw) != n:
                return self._send(400, {"error": "incomplete request"})
            self._body_done = True
        if api not in auth.NO_ACTIVITY and not is_ingest:
            auth.touch()
        if is_ingest and not public:
            self._signer = ingest.verify_request(self.headers, method, url.path, body_raw)
            if not self._signer:
                return self._refuse_ingest()
        try:
            body = {"blob": body_raw} if api in ("backup/inspect", "backup/restore") else json.loads(body_raw) if body_raw else {}
        except (ValueError, RecursionError):
            return self._send(400, {"error": "bad JSON"})
        if not isinstance(body, dict):
            return self._send(400, {"error": "bad request"})
        if method != "GET":
            common.bump()
        try:
            res = route(method, api, q, body, self)
            if (method != "GET" and not is_ingest and api not in ("reply/ai",)) or api in ("ingest/push", "ingest/done"):
                common.notify()   # the open window redraws its numbers and lists
            if isinstance(res, tuple):  # (bytes, content-type, extra headers)
                return self._send(200, res[0], res[1], res[2] if len(res) > 2 else None)
            self._send(200, res)
        except ApiError as exc:
            self._send(exc.status, {"error": str(exc)})
        except vault.Locked:
            self._send(423, {"error": "Locked", "locked": True})
        except PermissionError as exc:
            self._send(401 if not str(exc).startswith("Too many") else 429, {"error": str(exc)})
        except (ValueError, KeyError) as exc:
            self._send(400, {"error": str(exc.args[0]) if exc.args else "bad request"})
        except RecursionError:   # mail built with thousands of parts inside parts
            self._send(422, {"error": "This message is built in a way that cannot be read safely."})
        except RuntimeError as exc:
            self._send(409, {"error": str(exc)})
        except Exception as exc:
            import traceback
            traceback.print_exc()
            self._send(500, {"error": f"{type(exc).__name__}: {exc}"})

    def _refuse_ingest(self):
        if vault.enabled() and not vault.unlocked():
            return self._send(423, {"error": "The app is locked. Open it and enter the PIN.", "locked": True})
        return self._send(401, {"error": "Not paired or the signature is wrong. Open Settings > Betterbird and re-enter the pairing code."})

    def _static(self, path):
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        if not re.fullmatch(r"[A-Za-z0-9_\-]+(?:[./][A-Za-z0-9_\-]+)*", name):   # no backslash, colon or "..": on Windows those could name another drive or computer
            return self._send(404, b"not found", "text/plain")
        f = (WEB / name).resolve()
        if name in ("addon-files/sign.js", "addon-files/changes.js", "addon-files/background.js"):   # the test lab runs the real add-on code unchanged
            f = (ROOT / "betterbird_addon" / name.split("/")[1]).resolve()
        elif not inside(f, WEB) or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")

    def do_GET(self): self._dispatch("GET")
    def do_POST(self): self._dispatch("POST")
    def do_PUT(self): self._dispatch("PUT")
    def do_DELETE(self): self._dispatch("DELETE")


def route(method, path, q, b, req=None):
    g = method == "GET"
    if path.startswith("auth/"):
        return auth_route(method, path, b, req)
    if g and path == "state":
        return state()
    if g and path == "messages":
        return list_messages(q)
    if g and path == "thread":
        return thread_of(int(q.get("id", 0)))
    if g and path == "message":
        return message_detail(int(q["id"]), q.get("remote") == "1")
    if g and path == "attachment":
        name, data = attachment(int(q["id"]), int(q["index"]))
        return data, "application/octet-stream", {"Content-Disposition": disposition(name)}
    if g and path == "risk":
        return risk_list(q)
    if g and path == "risk/breaches":
        return breach_list(q)
    if g and path == "labels":
        return label_inventory(q.get("account", ""))
    if g and path == "senders":
        return senders(q)
    if g and path == "fs":
        return fs_list(q.get("path"))
    if g and path == "themes":
        return read_json(CONFIG_DIR / "themes.json", {})
    if g and path == "reports":
        return common.list_outputs()
    if g and path in ("report", "report/download"):
        name = os.path.basename(q.get("name", ""))
        text = common.read_output(name)
        if text is None:
            raise ApiError("No such report. Run the reports step first.", 404)
        if path.endswith("download"):
            return text.encode("utf-8"), "application/octet-stream", {"Content-Disposition": disposition(name)}
        return {"name": name, "text": text}
    if g and path == "rules":
        return rules_listing(q.get("account"))
    if g and path == "coverage":
        return sorting.coverage(q.get("account"))
    if g and path == "config/files":
        return config_names()
    if g and path == "config/file":
        name = q.get("name", "")
        if name not in config_names():
            raise ApiError("Unknown config file", 404)
        text = common.read_text(CONFIG_DIR / name)
        if text is None:
            if name == "settings.json":
                text = common.fmt_json(common.DEFAULT_SETTINGS) + "\n"
            else:
                raise ApiError("No such file", 404)
        return {"name": name, "text": text}
    if g and path == "ai/test":
        import ai_classify
        return ai_classify.test_connection()

    if method == "POST" and path == "run":
        return {"key": jobs.start(b["account"], b["step"])}
    if method == "POST" and path == "stop":
        return {"stopped": jobs.stop(b.get("account"))}
    if method == "POST" and path == "settings":
        old = load_settings()
        if isinstance(b.get("betterbird"), dict):   # changes in the mailbox are switched on in one place only, with the notice: mailbox/option
            b = dict(b, betterbird={k: v for k, v in b["betterbird"].items() if k != "mailbox_changes"})
        if "profile" in b:   # choosing a mailbox means all of it, unless one of its addresses is named too
            b = dict(b, alias=str(b.get("alias") or "").strip().lower()[:200] if b["profile"] else "")
        common.save_settings(b)
        appctl.write_launcher_prefs()
        try:
            common.check_safe_paths()
        except RuntimeError as exc:
            common.write_json(CONFIG_DIR / "settings.json", old)
            raise ApiError(str(exc))
        return load_settings()
    if path == "demo" or path.startswith("testlab/"):
        if not (ROOT / "testlab.py").exists():
            raise ApiError("The test tools are only in the test edition of Email Sorter.", 404)
    if method == "POST" and path == "demo":
        return make_demo()
    # ----- test lab (a pretend Betterbird; see testlab.py) -----
    if g and path == "testlab/config":
        import testlab
        return {"token": common.betterbird_token(), "domain": testlab.DOMAIN, "auto_create": bool(load_settings()["betterbird"]["auto_create_profiles"])}
    if g and path == "testlab/manifest":
        import testlab
        return testlab.manifest(q.get("size"), q.get("reset") == "1")
    if g and path == "testlab/raw":
        import testlab
        return {"raw": testlab.raw(int(q.get("i", 0)))}
    if g and path == "testlab/preview":
        import testlab
        return testlab.preview(int(q.get("i", 0)))
    if method == "POST" and path == "testlab/window":
        # opens the fake Betterbird in its own window, next to this one. The window signs in with a one-time link that only this session can make.
        url = f"http://127.0.0.1:{req.server.server_address[1]}/testlab.html?k={auth.new_extra_key()}"
        import window
        return {"opened": window.open_lab(url), "url": url}
    if method == "POST" and path == "testlab/new":
        import testlab
        return testlab.arrive(b.get("count", 1), bool(b.get("silent")), b.get("invite"))
    if method == "POST" and path == "testlab/clear":
        return testlab_clear()
    if method == "POST" and path == "messages/category":
        ids = [int(i) for i in b["ids"]]
        cat, sub = str(b["category"])[:40].strip(), str(b.get("sub") or "General")[:40].strip()
        if not cat:
            raise ApiError("Category is empty")
        conn = connect(check=False)
        conn.executemany("UPDATE emails SET category=?, subcategory=?, source='manual', rule_id=NULL, confidence=1.0 WHERE id=?",
                         [(cat, sub, i) for i in ids])
        conn.commit(); conn.close()
        return {"updated": len(ids)}
    if method == "POST" and path == "risk/ack":
        conn = connect(check=False)
        conn.executemany("UPDATE emails SET risk_ack=? WHERE id=?", [(1 if b.get("ack", True) else 0, int(i)) for i in b["ids"]])
        conn.commit(); conn.close()
        return {"updated": len(b["ids"])}
    if method == "POST" and path == "rules/recount":
        acct = b.get("account")
        if acct not in profile_ids():
            raise ValueError("Unknown profile")
        return rerun_rules(acct)
    if method == "POST" and path == "rules":
        r = sorting.add_user_rule(b["rule"])
        return {"rule": r, **(rerun_rules(b["account"]) if b.get("apply") and b.get("account") else {})}
    if method == "PUT" and path.startswith("rules/"):
        r = sorting.update_user_rule(path[6:], b["rule"])
        return {"rule": r, **(rerun_rules(b["account"]) if b.get("apply") and b.get("account") else {})}
    if method == "DELETE" and path.startswith("rules/"):
        sorting.delete_user_rule(path[6:])
        return {"ok": True, **(rerun_rules(q["account"]) if q.get("apply") and q.get("account") else {})}
    if method == "POST" and path.startswith("rules/move/"):
        sorting.move_user_rule(path[11:], int(b["delta"]))
        return {"ok": True}
    if method == "POST" and path == "rules/preview":
        return sorting.preview_rule(b["rule"], b.get("account"))
    if method == "POST" and path == "rules/test":
        return sorting.test_email(b.get("account"), b["email"])
    if method == "POST" and path == "rules/validate":
        sorting.validate_rule(b["rule"])
        return {"ok": True}
    if method == "PUT" and path == "config/file":
        save_config(b["name"], b["text"])
        return {"ok": True}
    if method == "POST" and path == "quit":
        shutdown()
        return {"ok": True}

    # ----- profiles -----
    if method == "POST" and path == "profiles":
        return profile_add(b)
    if method == "PUT" and path.startswith("profiles/"):
        return profile_update(path[9:], b)
    if method == "DELETE" and path.startswith("profiles/"):
        return profile_delete(path[9:])
    # ----- updates from GitHub (Windows: runs the new installer) -----
    if g and path == "update/check":
        try:
            return updater.check()
        except ConnectionError as e:
            raise ApiError(str(e), 502)
    if method == "POST" and path == "update/install":
        if jobs.running_all():
            raise ApiError("A job is running. Wait for it or stop it first.", 409)
        try:
            return updater.start(str(b.get("version") or ""), shutdown)
        except ValueError as e:
            raise ApiError(str(e), 400)
        # the installer waits for the app to close, updates it and opens it again
    if g and path == "update/status":
        return updater.progress()
    # ----- writing and sending -----
    if g and path == "write/start":
        return write_start(q)
    if method == "POST" and path == "send":
        return send_mail(b)
    if g and path == "send/status":
        return ingest.send_status(str(q.get("id", "")))
    # ----- changes in the mailbox, through Betterbird (off unless you switched it on) -----
    if g and path == "mailbox":
        return changes.listing()
    if g and path == "mailbox/status":
        return changes.status(str(q.get("id", "")))
    if method == "POST" and path == "mailbox/option":
        return changes.set_on(b.get("on") is True, b.get("confirmed"))
    if method == "POST" and path == "mailbox/folders":
        return changes.folders(_pid(b.get("account")))
    if method == "POST" and path == "mailbox/preview":
        return changes.preview(_pid(b.get("account")), str(b.get("sender") or ""))
    if method == "POST" and path == "mailbox/change":
        return changes.request(b)
    if method == "POST" and path == "mailbox/undo":
        return changes.undo(str(b.get("id") or ""))
    # ----- calendar -----
    if g and path == "calendar":
        return agenda.listing(q.get("from", ""), q.get("to", ""))
    if method == "POST" and path == "calendar/save":
        return agenda.save(b)
    if method == "POST" and path == "calendar/mark":
        return agenda.mark(b.get("id"), b.get("occ"), str(b.get("action") or ""), b.get("minutes"))
    if g and path == "invite":
        return invite_show(int(q.get("id") or 0))
    if method == "POST" and path in ("invite/add", "invite/remove"):
        return invite_change(b, invites.add if path == "invite/add" else invites.remove)
    if method == "DELETE" and path.startswith("calendar/"):
        return agenda.delete(path[9:])
    if method == "POST" and path == "calendar/test":
        import toasts
        if not toasts.available():
            raise ApiError("On this system reminders are shown inside the app only.")
        return toasts.show("This is a test", "Reminders from the Email Sorter calendar look like this.")
    # ----- the small window with a sign-in code or link -----
    if g and path == "signin/cards":
        return signin.listing()
    if method == "POST" and path == "signin/dismiss":
        return signin.dismiss(int(b["id"]) if b.get("id") else None)
    if method == "POST" and path == "signin/example":
        return signin.sample()
    # ----- drafts and address suggestions -----
    if g and path == "contacts":
        return contacts_for(q)
    if g and path == "drafts":
        return drafts_list(q)
    if g and path == "draft":
        return draft_get(int(q.get("id", 0)))
    if method == "POST" and path == "drafts/save":
        return draft_save(b)
    if method == "DELETE" and path.startswith("drafts/"):
        return draft_delete(int(path[7:] or 0))
    if g and path == "reply/templates":
        import replies
        return {"templates": replies.templates_for(_row(int(q["id"])))}
    if method == "POST" and path == "reply/ai":
        import replies
        row = _row(int(b.get("id", 0)))
        try:
            return replies.generate(row, read_raw(row), str(b.get("action") or "draft"), str(b.get("instruction") or ""), str(b.get("tone") or ""), str(b.get("current") or ""))
        except ValueError as e:
            raise ApiError(str(e), 400)
        except RuntimeError as e:
            raise ApiError(str(e), 409)
    if g and path == "reply/ai-test":
        import replies
        return replies.test_ai()
    if g and path == "reply/user-templates":
        import replies
        return {"templates": replies.user_templates(), "builtin": replies.builtin_templates()}
    if method == "POST" and path == "reply/user-templates":
        import replies
        return {"templates": replies.save_user_templates(b.get("templates") or [])}
    # ----- Tools tab: bulk clean, duplicates, digest, backup, self-check -----
    if g and path == "tools/senders":
        return tools.bulk_senders(q)
    if g and path == "tools/unsub":
        conn = connect(check=False)
        row = conn.execute("SELECT * FROM emails WHERE group_key=? AND has_unsub=1 AND folder != 'removed'" + (" AND account=?" if q.get("account") else "") + " ORDER BY ts DESC LIMIT 1",
                           (q["sender"], q["account"]) if q.get("account") else (q["sender"],)).fetchone()
        conn.close()
        if not row:
            return {"options": [], "one_click": False, "raw": ""}
        return tools.unsub_options(read_raw(row))
    if method == "POST" and path == "tools/remove/preview":
        return tools.remove_preview(b.get("account") or "", b.get("sender") or "", b.get("ids"))
    if method == "POST" and path == "tools/remove":
        res = tools.remove(b.get("account") or "", b.get("sender") or "", b.get("expect"), b.get("confirm"), b.get("ids"))
        invalidate()
        return res
    if g and path == "tools/removed":
        return tools.removed_list(q.get("account", ""))
    if method == "POST" and path == "tools/restore":
        res = tools.restore(b.get("account") or "", b["sender"])
        invalidate()
        return res
    if method == "POST" and path == "tools/purge":
        res = tools.purge(b.get("account") or "", b.get("expect"), b.get("confirm"))
        invalidate()
        return res
    if g and path == "tools/duplicates":
        return tools.duplicates(q.get("account", ""))
    if g and path == "tools/attachments":
        return tools.big_attachments(q.get("account", ""))
    if g and path == "tools/digest":
        return tools.digest(q.get("account", ""))
    if method == "POST" and path == "tools/digest/seen":
        return tools.digest_seen(b.get("newest_id", 0))
    if g and path == "tools/selfcheck":
        return tools.self_check()
    if method == "POST" and path == "backup/create":
        blob, mode = tools.make_backup(str(b.get("mode")), str(b.get("passphrase") or ""))
        name = f"email-sorter-{'full' if mode == 'full' else 'raw'}-{time.strftime('%Y%m%d-%H%M')}.esbk"
        return blob, "application/octet-stream", {"Content-Disposition": f'attachment; filename="{name}"'}
    if method == "POST" and path == "backup/inspect":
        from urllib.parse import unquote
        return tools.inspect_backup(b["blob"], unquote(req.headers.get("X-Pass") or ""))
    if method == "POST" and path == "backup/restore":
        from urllib.parse import unquote
        res = tools.restore_backup(b["blob"], unquote(req.headers.get("X-Pass") or ""), req.headers.get("X-Confirm") == "1", req.headers.get("X-Rules", "1") == "1")
        invalidate()
        return res
    # ----- aliases -----
    if g and path == "aliases":
        return aliases.overview(_pid(q.get("account")))
    if method == "POST" and path == "aliases/scan":
        pid = _pid(b.get("account"))
        aliases.compute(pid)
        return aliases.overview(pid)
    if method == "POST" and path == "aliases/config":
        pid = _pid(b.get("account"))
        aliases.save_conf(pid, add=b.get("add"), ignore=b.get("ignore"), notes=b.get("notes"), primary=b.get("primary"))
        aliases.compute(pid)
        return aliases.overview(pid)
    # ----- linked accounts (services) -----
    if g and path == "services":
        return services.overview(_pid(q.get("account")))
    if method == "POST" and path == "services/scan":
        pid = _pid(b.get("account"))
        services.compute(pid)
        return services.overview(pid)
    # ----- links -----
    if g and path == "links":
        return links.overview()
    if g and path == "links/messages":
        return links.link_messages(q["in"], q["mentions"])
    if method == "POST" and path == "links/refresh":
        return {"found": links.compute()}
    # ----- Betterbird -----
    if g and path == "app/alive":
        appctl.touch(q.get("closing") == "1")
        return {"ok": True}
    if method == "POST" and path == "app/native/install":
        appctl.install_native_component()
        return {"ok": True, "message": "Trying to add the native window component. Restart the app afterwards."}
    if method == "POST" and path == "betterbird/open":
        try:
            return appctl.open_betterbird()
        except FileNotFoundError as exc:
            raise ApiError(str(exc))
    if method == "POST" and path == "betterbird/show":
        return appctl.show_betterbird()
    if method == "POST" and path == "app/shortcut":
        import shortcut
        kind = "start" if b.get("kind") == "start" else "desktop"
        try:
            return {"path": shortcut.create(kind)}
        except Exception as exc:
            raise ApiError(f"Could not make the shortcut: {exc}")
    if g and path == "events":
        since = str(q.get("since") or "")
        if not since.isdigit():
            return {"gen": common.CHG["n"], "changed": False}
        appctl.event_open(1)
        try:
            n = common.wait_change(int(since), 25)
        finally:
            appctl.event_open(-1)
        return {"gen": n, "changed": n != int(since)}
    if g and path == "ingest/hello":
        if isinstance(req.connection, ssl.SSLSocket) and (req.headers.get("Origin") or req.headers.get("Sec-Fetch-Site")):   # the add-on itself, not its look at the certificate
            ingest.STATE["hello_at"] = time.time()
        return {"app": "email-sorter", "version": 3, "https": True, "locked": vault.enabled() and not vault.unlocked()}
    if method == "POST" and path == "ingest/challenge":
        return ingest.challenge(b.get("cn"), req._link_binding())
    if method == "POST" and path == "ingest/session":
        return ingest.open_session(b.get("cn"), b.get("sn"), b.get("proof"), req._link_binding())
    if method == "POST" and path == "ingest/link-ask":
        return addonask.ask(b.get("commit"), req._link_binding())
    if method == "POST" and path in ("ingest/link-show", "ingest/link-done", "ingest/link-cancel"):
        return {"show": addonask.show, "done": addonask.done, "cancel": addonask.cancel}[path[12:]](str(b.get("id")), str(b.get("a")), req._link_binding())
    if g and path == "ingest/ping":
        return ingest.ping()
    if method == "POST" and path == "ingest/wait":
        return ingest.wait_ping(b.get("seconds", 20), b.get("ver"), b.get("ev"), b.get("caps"), b.get("ids"))
    if method == "POST" and path == "ingest/send-part":
        return ingest.send_part(b.get("id"), b.get("n"))
    if method == "POST" and path == "ingest/send-claim":
        return ingest.send_claim(b.get("id"))
    if method == "POST" and path == "ingest/send-result":
        did = ingest.send_result(b.get("id"), b.get("ok") is True, b.get("message"))
        if did:
            draft_delete(did)
        return {"ok": True}
    if method == "POST" and path == "ingest/mailbox-claim":
        return changes.look(b.get("id")) if b.get("look") is True else changes.claim(b.get("id"))
    if method == "POST" and path == "ingest/mailbox-plan":
        return changes.plan(b)
    if method == "POST" and path == "ingest/mailbox-result":
        return changes.result(b)
    if method == "POST" and path == "ingest/mailbox-folders":
        return changes.set_folders(b)
    if method == "POST" and path == "ingest/ack":
        ingest.STATE["want_sync"] = False
        return {"ok": True}
    if method == "POST" and path == "ingest/have":
        pid = ingest.resolve_profile(b.get("account") or {})
        if not pid:
            return {"profile": None, "missing": [], "message": "No profile for this account. Add its address to a profile."}
        ids = [str(i) for i in b.get("ids", [])]
        prints = ingest.clean_prints(ids, b.get("prints"))
        if prints is None:   # an older add-on
            return {"profile": pid, "missing": ingest.missing(pid, ids, {str(k): str(v) for k, v in (b.get("kinds") or {}).items()})}
        return {"profile": pid, "missing_at": ingest.missing(pid, ids, prints=prints, fresh=b.get("fresh") is True)}
    if method == "POST" and path == "ingest/push":
        pid = b.get("profile")
        if pid not in profile_ids():
            raise ApiError("Unknown profile")
        res = ingest.push(pid, b.get("messages", []))
        invalidate()
        return res
    if method == "POST" and path == "ingest/done":
        pid = b.get("profile")
        if pid not in profile_ids():
            raise ApiError("Unknown profile")
        res = ingest.finish_quick(pid) if b.get("quick") else ingest.finish(pid)
        invalidate()
        return res
    if method == "POST" and path == "betterbird/sync":
        ingest.request_sync()
        return ingest.status()
    if g and path == "betterbird/addon":
        return addon_package(), "application/x-xpinstall", {"Content-Disposition": 'attachment; filename="email-sorter-betterbird.xpi"'}
    if method == "POST" and path == "betterbird/addon/save":
        return save_addon()
    if method == "POST" and path == "betterbird/link":   # your answer to "Link Betterbird?"
        return addonask.answer(str(b.get("id")), b.get("yes") is True)
    if method == "POST" and path == "betterbird/token/reset":
        common.save_settings({"betterbird": {"token": ""}})
        common.betterbird_token()
        ingest.drop_sessions()
        return ingest.status()
    raise ApiError("Unknown request", 404)


def auth_route(method, path, b, req):
    port = req._port()
    cookie = lambda sid: auth.cookie(port, sid)
    locked = vault.enabled() and not vault.unlocked()
    if method == "GET" and path == "auth/status":
        ok = req._session_ok() and not locked
        out = {"pin": vault.enabled(), "locked": locked, "authed": ok, "wait": auth.throttled(),
               "needs_link": not vault.enabled() and not ok}
        if ok:
            out["security"] = security_status()
        if locked:
            out["lost"] = security.lost()   # the last save before locking failed: the PIN screen says so
        return out
    if method == "POST" and path == "auth/show-window":
        # The app was started a second time: that start proves itself with the launch key (from the private instance file), asks this and ends.
        # It gets nothing back but "ok". With a PIN set and locked, the window that comes up asks for the PIN as always.
        import window
        if not auth.check_launch(req.headers.get("X-Launch-Key")):
            raise ApiError("Not available", 401)
        if CLOSING.is_set() or not window.WINDOW["url"]:
            raise ApiError("The app is closing.", 503)
        return {"ok": True, "how": window.show()}
    if method == "POST" and path == "auth/launch":
        k = req.headers.get("X-Launch-Key") or b.get("key")
        sid = "" if locked else auth.check_extra(k)
        if sid:
            req._cookies.append(cookie(sid))
            return {"ok": True}
        if vault.enabled():
            raise ApiError("A PIN is set. Enter the PIN instead.", 400)
        if not auth.check_launch(req.headers.get("X-Launch-Key") or b.get("key")):
            raise ApiError("That link is not valid for this run. Use the address printed in the window that started the app.", 401)
        req._cookies.append(cookie(auth.new_session()))
        return {"ok": True}
    if method == "POST" and path == "auth/unlock":
        if not vault.enabled():
            raise ApiError("No PIN is set.", 400)
        auth.try_pin(str(b.get("pin") or ""))
        auth.touch()
        _after_unlock()
        req._cookies.append(cookie(auth.new_session()))
        return {"ok": True}
    # everything below needs a signed-in browser
    if not req._session_ok() or locked:
        raise ApiError("Not signed in", 401)
    if method == "POST" and path == "auth/lock":
        if not vault.enabled():
            raise ApiError("No PIN is set, so there is nothing to lock.", 400)
        auth.lock_now()
        return {"ok": True}
    if method == "POST" and path == "auth/setup":
        if vault.enabled():
            raise ApiError("A PIN is already set.", 400)
        if jobs.running():
            raise ApiError(f"Wait for {jobs.running()} to finish first.", 409)
        try:
            security.enable(str(b.get("pin") or ""))
        finally:
            if vault.enabled():   # also when the PIN is set but a file could not be encrypted yet
                auth.drop_all()
                agenda.kick()   # takes the words of your reminders back out of Windows
                req._cookies.append(cookie(auth.new_session()))
                invalidate()
        return {"ok": True}
    if method == "POST" and path == "auth/skip":
        common.save_settings({"security": {"skip_setup": True}})
        return {"ok": True}
    if method == "POST" and path == "auth/change":
        auth.try_pin(str(b.get("old") or ""))
        try:
            security.change_pin(str(b.get("old") or ""), str(b.get("new") or ""))
        except vault.BadPin as exc:
            raise ApiError(str(exc))
        auth.drop_all()   # anyone signed in with the old PIN has to enter the new one
        req._cookies.append(cookie(auth.new_session()))
        return {"ok": True}
    if method == "POST" and path == "auth/disable":
        if jobs.running():
            raise ApiError(f"Wait for {jobs.running()} to finish first.", 409)
        auth.try_pin(str(b.get("pin") or ""))
        security.disable(str(b.get("pin") or ""))
        agenda.kick()
        auth.drop_all()
        ingest.drop_sessions()
        req._cookies.append(cookie(auth.new_session()))
        invalidate()
        return {"ok": True}
    if method == "POST" and path == "auth/autolock":
        m = int(b.get("minutes"))
        if not 0 <= m <= 1440:
            raise ApiError("Minutes must be 0 to 1440 (0 = never)")
        common.save_settings({"security": {"auto_lock_minutes": m}})
        return {"ok": True}
    raise ApiError("Unknown request", 404)


def _after_unlock():
    """Things that need the database, done once the PIN has opened it."""
    conn = connect(check=False)
    conn.execute("UPDATE jobs SET status='stopped', message='Interrupted (the app was closed)' WHERE status IN ('running','stopping')")
    conn.commit(); conn.close()
    invalidate()
    agenda.kick()
    threads.kick()   # conversation keys for mail imported before threads existed


def _quit_on_close():
    try:
        return bool(load_settings().get("window", {}).get("quit_on_close", True))
    except Exception:
        return True


def _auto_open_wanted():
    try:
        return bool(load_settings().get("betterbird", {}).get("auto_open"))
    except Exception:
        return False


CLOSING = threading.Event()


def shutdown(code=0):
    """Save, lock (which wipes the working copy) and exit. Code 75 asks the launcher to start the app again."""
    if CLOSING.is_set():
        return
    CLOSING.set()

    def go():
        try:
            import window
            window.clear_instance()
            try:
                agenda.flush()
            except Exception as e:
                print("calendar:", e, flush=True)
            try:
                if vault.enabled():
                    security.lock()
            except Exception as e:   # still close everything below
                print("locking:", e, flush=True)
            signin.close()
            window.close_own()   # an open window would only show a page that no longer works, and would keep an update waiting
        finally:
            os._exit(code)
    threading.Timer(0.3, go).start()


def free_port(start=8765):
    for port in range(start, start + 40):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free port found")


def main(open_browser=True):
    try:
        import faulthandler
        faulthandler.enable(all_threads=True)   # a crash inside Python's C parts is written to data/app.log (the launcher sends output there)
    except Exception:
        pass
    import window
    if open_browser and not os.environ.get("SORTER_PORT") and not os.environ.get("SORTER_NO_BROWSER"):
        first = window.first_copy("app", 30)
        if first is False:
            print("Email Sorter is already running. Its window is shown now.", flush=True)
            return
        if first is None:
            sys.exit("Email Sorter is already running in this folder but does not answer. End it first, then start it again.")
    common.private_folders()
    if not vault.enabled():
        _after_unlock()
    port = int(os.environ.get("SORTER_PORT") or free_port())
    srv = Server(("127.0.0.1", port), Handler)
    addonlink.prepare()
    url = f"http://127.0.0.1:{port}/?k={auth.LAUNCH}"
    print(f"Email Sorter is running. Open this address (it works for this run only):\n  {url}\n"
          "Close this window, or use Quit in the app, to stop it.", flush=True)
    if open_browser and not os.environ.get("SORTER_NO_BROWSER"):
        window.WINDOW["url"] = lambda: f"http://127.0.0.1:{port}/" + ("" if vault.enabled() else f"?k={auth.new_extra_key()}")
        window.write_instance(port, url)
        signin.STATE["base"] = f"http://127.0.0.1:{port}"

        def _open():
            if window.show() != "tab":
                appctl.ALIVE["mode"] = "window"   # closing that window now stops the app (Settings > App can turn this off)
        threading.Timer(0.6, _open).start()
        window.ON_CLOSED = lambda: shutdown() if _quit_on_close() else None
        appctl.start_quit_watcher(shutdown, jobs.running)
        appctl.watch_betterbird()
        appctl.write_launcher_prefs()
        if _auto_open_wanted():
            threading.Timer(4.0, lambda: appctl.open_betterbird() if not appctl.running() else None).start()
    auth.start_watchdog()
    agenda.start()

    def _sched():
        while True:
            time.sleep(60)
            try:
                tools.schedule_tick()
            except Exception:
                pass
    threading.Thread(target=_sched, daemon=True).start()
    import atexit, signal
    atexit.register(window.clear_instance)
    atexit.register(lambda: vault.enabled() and vault.unlocked() and security.lock())
    for sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGHUP", None)):
        if sig:
            try:
                signal.signal(sig, lambda *a: (security.lock() if vault.enabled() and vault.unlocked() else None, os._exit(0)))
            except (ValueError, OSError):
                pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if vault.enabled() and vault.unlocked():
            security.lock()


if __name__ == "__main__":
    main()
