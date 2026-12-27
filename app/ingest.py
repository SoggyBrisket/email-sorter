"""Receives mail from the Betterbird add-on. The add-on runs inside Betterbird, talks only to 127.0.0.1 over HTTPS (addonlink.py),
and proves itself with the token shown in Settings > Betterbird.

Flow: ping (is the app up, does it want a sync?) -> have (which message ids are new?) -> push (raw messages) -> done.
Raw messages are kept as .eml files under data/ingest/<profile>/, so the app can show them later.
"""
import threading
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from email.utils import parseaddr

import addonask
import addonlink
import changes
import common
import mailparse
import samemail
import security
import signin
import vault
from common import connect, ingest_dir, kv_get, kv_set, load_settings, profile_ids, save_settings

STATE = {"want_sync": True, "syncing": False, "last_seen": 0, "recent": {}, "heavy_at": {}}  # True at start: sync when the app runs
FOLDER_TYPES = {"inbox": "inbox", "sent": "sent", "drafts": "drafts", "trash": "trash", "junk": "spam", "archives": "archive",
                "templates": "archive", "outbox": "drafts"}
MAX_BYTES = 40_000_000


# ---- pairing: the pairing code (settings.betterbird.token) never travels. Both sides prove they know it. ----
# All of it runs over HTTPS (addonlink.py). fp is the SHA-256 fingerprint of the app's certificate, as each side sees it on its own end of the
# connection. It is part of every proof, so a program in between, which has to show another certificate, cannot pass the proofs on.
# 1. add-on sends a random nonce cn          -> app answers with its nonce sn and HMAC(code, "srv2|cn|sn|fp")
#    (the add-on checks this first, so it never sends mail to an impostor on the port)
# 2. add-on sends HMAC(code, "cli2|cn|sn|fp")    -> app answers with a session id; both derive key = HMAC(code, "sk2|cn|sn|fp")
# 3. every request carries a counter and HMAC(key, "seq|METHOD|path|sha256(body)"); the counter must go up,
#    so a captured request cannot be replayed.
# 4. every answer to those carries HMAC(key, "res|seq|status|sha256(body)"); the add-on uses nothing from an answer without it.
NONCES = {}      # sn -> (cn, time, fp)
_SEQ_LOCK = threading.Lock()
ISESSIONS = {}   # sid -> {key, seq, t0}
FAILS = {"n": 0, "until": 0.0}
SESSION_TTL = 600


def _mac(secret, msg):
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()


def drop_sessions():
    ISESSIONS.clear()
    NONCES.clear()
    addonask.drop()


def _throttle():
    if time.time() < FAILS["until"]:
        raise PermissionError("Too many failed pairing attempts. Wait a moment.")


def _fail():
    FAILS["n"] += 1
    if FAILS["n"] >= 5:
        FAILS["until"] = time.time() + min(120, 2 ** (FAILS["n"] - 4))


def challenge(cn, fp):
    _throttle()
    if not fp:
        raise PermissionError("no HTTPS")
    if not isinstance(cn, str) or not (8 <= len(cn) <= 128):
        raise ValueError("bad nonce")
    secret = common.betterbird_token()   # raises Locked when the app is locked
    now = time.time()
    for k in [k for k, v in list(NONCES.items()) if now - v[1] > 30]:
        NONCES.pop(k, None)
    if len(NONCES) > 200:
        raise PermissionError("Busy")
    sn = secrets.token_hex(16)
    NONCES[sn] = (cn, now, fp)
    STATE["asked_at"] = now
    return {"sn": sn, "proof": _mac(secret, f"srv2|{cn}|{sn}|{fp}")}


def open_session(cn, sn, proof, fp):
    _throttle()
    entry = NONCES.pop(sn, None)
    secret = common.betterbird_token()
    if not fp or not entry or entry[0] != cn or entry[2] != fp or time.time() - entry[1] > 30 or not hmac.compare_digest(str(proof), _mac(secret, f"cli2|{cn}|{sn}|{fp}")):
        _fail()
        raise PermissionError("Pairing code does not match. Copy it again from Settings > Betterbird.")
    FAILS["n"] = 0
    now = STATE["paired_at"] = time.time()
    for k in [k for k, v in list(ISESSIONS.items()) if now - v["t0"] > SESSION_TTL]:
        ISESSIONS.pop(k, None)
    sid = secrets.token_urlsafe(18)
    ISESSIONS[sid] = {"key": _mac(secret, f"sk2|{cn}|{sn}|{fp}"), "seq": 0, "t0": now}
    return {"sid": sid, "ttl": SESSION_TTL}


RESPONSE_HEADER = "X-Sorter-Res"


def known_session(headers):
    """The session a request names, if it is one of ours and still valid. Says nothing yet about the request itself."""
    sid = headers.get("X-Sorter-Sid") or ""
    s = ISESSIONS.get(sid)
    if not s or time.time() - s["t0"] > SESSION_TTL:
        ISESSIONS.pop(sid, None)
        return None
    return s


def sign_response(key, seq, status, body):
    """Answers are signed too. Otherwise, after the app closes, another program could take over its port and the add-on, still using the
    session it made with the real app, would hand it mail and follow its orders. The counter ties an answer to one request."""
    return _mac(key, f"res|{seq}|{status}|{hashlib.sha256(body).hexdigest()}")


def verify_request(headers, method, path, body):
    """(session key, counter) when the request was signed by the paired add-on, else None."""
    s = known_session(headers)
    if not s:
        return None
    try:
        seq = int(headers.get("X-Sorter-Seq") or "")
    except ValueError:
        return None
    expect = _mac(s["key"], f"{seq}|{method}|{path}|{hashlib.sha256(body).hexdigest()}")
    if not hmac.compare_digest((headers.get("X-Sorter-Sig") or "").encode("utf-8", "replace"), expect.encode()):
        return None
    # Requests can arrive slightly out of order when the add-on sends two at once, so a counter is accepted if it is new
    # and within 64 of the highest seen. Each counter works only once, so a captured request cannot be replayed.
    with _SEQ_LOCK:
        seen = s.setdefault("seen", set())
        if seq in seen or seq <= s["seq"] - 64 or seq <= 0:
            return None
        seen.add(seq)
        if seq > s["seq"]:
            s["seq"] = seq
            if len(seen) > 256:
                s["seen"] = {x for x in seen if x > seq - 64}
    return s["key"], seq


def kind_for(address):
    d = (address or "").rpartition("@")[2].lower()
    if d in ("gmail.com", "googlemail.com"):
        return "gmail"
    if d.startswith(("outlook.", "hotmail.", "live.", "msn.")) or d.endswith(("office365.com", "onmicrosoft.com")):
        return "outlook"
    if d in ("proton.me", "protonmail.com", "pm.me", "protonmail.ch"):
        return "proton"
    return "imap"


_PM = {"proton.me", "protonmail.com", "pm.me", "protonmail.ch"}


def _canon(a):
    """proton.me, pm.me, protonmail.com and protonmail.ch are the same address."""
    local, _, dom = a.strip().lower().partition("@")
    return f"{local}@proton.me" if dom in _PM else a.strip().lower()


def resolve_profile(account):
    """Betterbird account {name, identities:[emails]} -> profile id (creates the profile if allowed)."""
    idents = [i.strip().lower() for i in account.get("identities", []) if "@" in i]
    for p in load_settings()["profiles"]:
        if {_canon(a) for a in p.get("addresses", [])} & {_canon(i) for i in idents}:
            return p["id"]
    if not idents or not load_settings()["betterbird"]["auto_create_profiles"]:
        return None
    pid = common.new_profile_id(idents[0].split("@")[0] + "-" + idents[0].split("@")[1].split(".")[0], profile_ids())
    profs = load_settings()["profiles"] + [{"id": pid, "name": idents[0], "kind": kind_for(idents[0]), "source": "", "addresses": idents}]
    save_settings({"profiles": profs})
    return pid


def file_id(msgid):
    return hashlib.sha1(msgid.encode("utf-8", "replace")).hexdigest()[:24]


def _stored_name(conn, pid, msgid, ftype):
    """File name for a message. Normally one per Message-ID. Mail you send to yourself has one Message-ID but two copies
    (Sent and Inbox): if the Sent copy is already stored, the Inbox copy gets its own name so it shows up as received mail."""
    base = file_id(msgid) + ".eml"
    if str(ftype or "").lower() == "inbox":
        r = conn.execute("SELECT folder, extra FROM emails WHERE uid=?", (f"{pid}:{base}",)).fetchone()
        if r and r[0] != "inbox" and not _was_inbox(r[1]):
            return file_id(msgid + "#in") + ".eml"
    return base


def _was_inbox(extra):
    """An Inbox email that this app moved (changes.py). Seen in the Inbox again, it is the same email and not a second copy."""
    try:
        return bool(extra) and json.loads(extra).get("was") == "inbox"
    except (ValueError, AttributeError):
        return False


# ---- several emails with one Message-ID ----
# The sender chooses the Message-ID, so a second, different email can carry one that is taken. The add-on therefore sends a "print" with each id:
#   {"kind": folder type, "from", "date" (seconds), "subject", "size", "copy": "2/3" when one folder holds several that look the same,
#    "several": true when this id was found with more than one print}
# An unknown print of a known id only means "look": the app asks for the mail, compares what it shows (samemail.py), and keeps it as an email of
# its own if it differs. Either way the print is remembered, so nothing is asked for twice.
PRINTS = "CREATE TABLE IF NOT EXISTS mail_prints (account TEXT, id TEXT, print TEXT, uid TEXT, PRIMARY KEY (account, id, print)) WITHOUT ROWID"
OWN = samemail.OWN   # a draft changes with every save, and that is not another email


def _digest(p):
    return hashlib.sha256(json.dumps([p.get(k) for k in ("from", "date", "subject", "size", "copy")]).encode()).hexdigest()[:32]


def _remember(conn, pid, msgid, p, uid):
    conn.execute("INSERT OR REPLACE INTO mail_prints(account, id, print, uid) VALUES (?, ?, ?, ?)", (pid, file_id(msgid), _digest(p) if p else uid, uid))


def _known_print(conn, pid, msgid, p):
    return conn.execute("SELECT 1 FROM mail_prints p JOIN emails e ON e.uid = p.uid WHERE p.account=? AND p.id=? AND p.print=?", (pid, file_id(msgid), _digest(p))).fetchone()


def _wanted(conn, pid, msgid, kind, p, fresh):
    row = conn.execute("SELECT * FROM emails WHERE uid=?", (f"{pid}:{_stored_name(conn, pid, msgid, kind)}",)).fetchone()
    if not row:   # new, unless it could only be kept under a name of its own (see _place)
        own = conn.execute("SELECT p.print FROM mail_prints p JOIN emails e ON e.uid = p.uid WHERE p.account=? AND p.id=? AND substr(p.uid, 1, ?) = ?",
                           (pid, file_id(msgid), len(pid) + 2, pid + ":v")).fetchall()
        return _digest(p) not in [r[0] for r in own] if p else not own
    if not p or str(kind or "").lower() in OWN:
        return False
    if fresh:   # it arrived just now, so it is no old acquaintance in another folder
        return True
    if _known_print(conn, pid, msgid, p):
        return False
    if not p.get("several") and not conn.execute("SELECT 1 FROM mail_prints WHERE account=? AND id=? AND uid=?", (pid, file_id(msgid), row["uid"])).fetchone() \
            and samemail.fits(row, p.get("from"), p.get("date"), p.get("subject")):
        _remember(conn, pid, msgid, p, row["uid"])   # stored before there were prints. The size is not compared: mail servers may report a rough one
        return False
    return True


def missing(pid, ids, kinds=None, prints=None, fresh=False):
    """Which of these the app wants: ids, or places in the list when the add-on sent prints. An older add-on sends none and is asked for unknown ids only."""
    kinds = kinds or {}
    conn = connect(check=False)
    try:
        conn.execute(PRINTS)
        if prints is None:
            return [i for i in ids if _wanted(conn, pid, i, kinds.get(i), None, False)]
        out = [n for n, (i, p) in enumerate(zip(ids, prints)) if _wanted(conn, pid, i, p["kind"], p, fresh)]
        conn.commit()
        return out
    finally:
        conn.close()


def clean_prints(ids, prints):
    """The prints as the add-on sent them, one per id, or None."""
    if not isinstance(prints, list) or len(prints) != len(ids):
        return None
    out = []
    for p in prints:
        p = p if isinstance(p, dict) else {}
        num = lambda k: int(p[k]) if isinstance(p.get(k), (int, float)) and abs(p[k]) < 1e15 else None
        out.append({"kind": str(p.get("kind") or ""), "from": str(p.get("from") or "")[:1000], "date": num("date"), "subject": str(p.get("subject") or "")[:1000],
                    "size": num("size"), "copy": str(p.get("copy") or "")[:20], "several": p.get("several") is True})
    return out


def _stored(d, name):
    """The app's own copy of a stored email, or None if it is gone or damaged."""
    for p in ([d / (name + ".enc")] if vault.enabled() else []) + [d / name]:
        try:
            return security.load_file(p)
        except (OSError, vault.Corrupt) as exc:
            if not vault.damaged(exc):   # only held by another program, say: try again at the next sync
                raise
    return None


def _place(conn, pid, d, m, raw):
    """(name, is it new) for a message that came in. One with an ID that is taken is compared with the email that has it."""
    msgid, kind = m["id"], str(m.get("folder_type") or "").lower()
    name = _stored_name(conn, pid, msgid, kind)
    row = conn.execute("SELECT * FROM emails WHERE uid=?", (f"{pid}:{name}",)).fetchone()
    if row and samemail.own_copy(row, parseaddr(_shown(raw)[0])[1].strip().lower(), kind):
        return name, False
    if not row:   # a file without a row (its email was erased from the list): never take a different file for this email
        left = _stored(d, name)
        return (name if left is None or left == raw or samemail.alike(samemail.content(left), samemail.content(raw)) else samemail.other_id(msgid, samemail.content(raw)) + ".eml"), True
    what = samemail.content(raw)
    other = samemail.other_id(msgid, what) + ".eml"
    if conn.execute("SELECT 1 FROM emails WHERE uid=?", (f"{pid}:{other}",)).fetchone():
        return other, False
    for n in dict.fromkeys((name, file_id(msgid) + ".eml", file_id(msgid + "#in") + ".eml")):
        r = row if n == name else conn.execute("SELECT * FROM emails WHERE uid=?", (f"{pid}:{n}",)).fetchone()
        if not r:
            continue
        have = _stored(d, n)
        if have is not None and (have == raw or samemail.alike(samemail.content(have), what)):
            return n, False
        if have is None and samemail.fits(r, *_shown(raw)):
            security.store_eml(d, n, raw)   # its file was lost: here it is again
            return n, False
    return other, True


def _shown(raw):
    msg = mailparse.parse_bytes(raw, headers_only=True)
    return str(msg.get("From", "")), mailparse.to_ts(msg.get("Date")), str(msg.get("Subject", ""))


def push(pid, messages):
    from parse_folder import row_from
    from parse_proton import INSERT
    d = ingest_dir(pid)
    d.mkdir(parents=True, exist_ok=True)
    conn = connect()
    conn.execute(PRINTS)
    new = bad = 0
    fresh, arrived = [], []
    for m in messages:
        try:
            raw = base64.b64decode(m["raw"])
            if len(raw) > MAX_BYTES:
                bad += 1
                continue
            name, is_new = _place(conn, pid, d, m, raw)
            uid, seen = f"{pid}:{name}", clean_prints([m["id"]], [m.get("print")]) if m.get("print") else None
            if not is_new:
                if seen:
                    _remember(conn, pid, m["id"], seen[0], uid)
                continue
            path = security.store_eml(d, name, raw)
            folder_path = str(m.get("folder_path") or "")
            row = row_from(raw, uid, pid, str(path), None, None, name,
                           folder=FOLDER_TYPES.get(str(m.get("folder_type") or "").lower()) or None)
            if row["folder"] == "inbox" and not m.get("folder_type"):
                row["folder"] = "archive"
            tags = [str(t) for t in (m.get("tags") or [])]
            row.update(labels=json.dumps(([folder_path] if folder_path else []) + tags), unread=int(not m.get("read", True)),
                       starred=int(bool(m.get("flagged"))), extra=json.dumps({"betterbird_folder": folder_path})[:500])
            cur = conn.execute(INSERT, row)
            if seen or name.startswith("v"):
                _remember(conn, pid, m["id"], seen and seen[0], uid)
            new += cur.rowcount
            if cur.rowcount:
                fresh.append(uid)
                arrived.append((raw, row, bool(m.get("read", True))))
        except Exception:
            bad += 1
    conn.commit()
    conn.close()
    STATE["recent"].setdefault(pid, []).extend(fresh)
    signin.offer(arrived)   # a one-time code or a "confirm" link gets its own small window
    return {"new": new, "failed": bad}


HEAVY_EVERY = 600  # seconds between the full refresh of aliases, services, reports and links after quick pushes


def finish_quick(pid):
    """A few new messages arrived (new-mail event): sort only those. The slow whole-mailbox refresh runs at most every 10 minutes."""
    import sorting
    uids = STATE["recent"].pop(pid, [])
    if uids:
        if len(uids) > 900:
            return finish(pid)
        sorting.apply_rules([pid], uids=uids)
        invalidate_cache()
    if time.time() - STATE["heavy_at"].get(pid, 0) >= HEAVY_EVERY:
        STATE["heavy_at"][pid] = time.time()
        return finish(pid)
    return {"sorted": True, "quick": len(uids)}


def invalidate_cache():
    try:
        import server
        server.invalidate()
    except Exception:
        pass


def finish(pid):
    """After a sync: sort the new mail, refresh reports and links. Skipped if another job is running."""
    import jobs
    import links
    import report
    import sorting
    busy = next((k for k in jobs.running_all() if k.startswith(pid + ":")), None)
    if busy:
        return {"sorted": False, "message": f"{busy} is running; press Run rules when it finishes."}
    conn = connect(check=False)
    n = conn.execute("SELECT COUNT(*) FROM emails WHERE account=?", (pid,)).fetchone()[0]
    conn.execute(PRINTS)
    conn.execute("DELETE FROM mail_prints WHERE uid NOT IN (SELECT uid FROM emails)")   # of emails that were erased from the list
    conn.commit()
    conn.close()
    if n > 20000:
        jobs.start(pid, "rules")
        return {"sorted": False, "message": "Large mailbox: sorting in the background."}
    sorting.apply_rules([pid])
    import aliases
    aliases.compute(pid)
    import services
    services.compute(pid)
    report.run([pid])
    links.compute()
    kv_set("betterbird:last", {"profile": pid, "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    STATE["recent"].pop(pid, None)
    STATE["heavy_at"][pid] = time.time()
    return {"sorted": True}


# ---- sending mail ----
# The app builds the finished email (outgoing.py) after you pressed Send and confirmed. It is handed over like this, so that it is sent once or not at all:
#   queued     the add-on is told about it (only one that knows how: SEND_CAP) and fetches it in parts, over the signed link
#   claimed    just before handing it to Betterbird the add-on asks "may I send this now?". Yes is said once, and only within a minute of your click
#   done / failed / unknown   what Betterbird answered. Unknown = claimed, but no answer: it may have been sent, so nothing tries again
OUT = {}
OUT_TTL = 1800
PICKUP = 60         # seconds to be claimed in. After that it is not sent any more, whatever happens
ANSWER = 180        # seconds Betterbird gets to answer before the page says to look in Sent
PART = 3_000_000
SEND_CAP = "send-v1"
HTTPS_ADDON = "1.17.0"      # older ones know only plain HTTP and are turned away (server.Handler._link_binding)
ADDON_NEEDED = "1.15.0"   # older ones could open a write window at most; some very old ones could pick the wrong recipient. They are told nothing
MAX_FILES, MAX_FILE_BYTES, MAX_FILES_TOTAL = 30, 14_500_000, 14_500_000   # attachments on one message (see outgoing.MAX_MESSAGE)
MAX_PER_10_MIN = 30
KINDS = ("reply", "replyAll", "forward", "new")
_sent_at = []
_ctl = threading.Lock()
WAKE = threading.Condition()   # long-poll: woken when a message is queued or a sync is asked for
_gen = {"n": 0}


def wake():
    with WAKE:
        _gen["n"] += 1
        WAKE.notify_all()


def _settle(v, now):
    """Time limits. Call with _ctl held."""
    if v["state"] in ("queued", "delivered") and now - v["t"] > PICKUP:
        v.update(state="failed", raw=b"", message="Betterbird did not pick this up in time, so it was not sent. Is Betterbird open with the Email Sorter add-on?")
    elif v["state"] == "claimed" and now - v["claimed"] > ANSWER:
        v.update(state="unknown", raw=b"", message="Betterbird has not said whether this was sent. It may be waiting for you (a password, for example): show its window, and look in Sent before you send it again.")


def request_send(raw, msgid, sender, to, cc, bcc, dsn=False, draft=0, then=None):
    """Queue one finished email. Called only from the Send button's request (server.py). then: called once Betterbird says it was sent."""
    now = time.time()
    if now - STATE["last_seen"] > 90 and turned_away():
        raise ConnectionError(f"The Email Sorter add-on in Betterbird is too old for this app (it does not use HTTPS), so nothing was sent. "
                              f"Install add-on {HTTPS_ADDON}: Settings > Betterbird > Save the add-on, then restart Betterbird.")
    if now - STATE["last_seen"] > 90:
        raise ConnectionError("Betterbird is not connected, so nothing was sent. Open Betterbird (with the Email Sorter add-on) and try again.")
    if not send_ready():
        raise ConnectionError(f"The Email Sorter add-on in Betterbird ({STATE.get('addon') or 'an older version'}) cannot send yet, so nothing was sent. "
                              f"Install add-on {ADDON_NEEDED}: Settings > Betterbird > Save the add-on, then restart Betterbird.")
    if sender not in [i["email"] for i in identities()]:
        raise ValueError(f"Betterbird has no sender address {sender}, so nothing was sent.")
    if not (to or cc or bcc):
        raise ValueError("Add at least one recipient.")
    with _ctl:
        for k in [k for k, v in OUT.items() if now - v["t"] > OUT_TTL]:
            OUT.pop(k)
        _sent_at[:] = [x for x in _sent_at if now - x < 600]
        if len(_sent_at) >= MAX_PER_10_MIN:
            raise ConnectionError(f"{MAX_PER_10_MIN} emails were sent in the last 10 minutes. As a safety limit, wait a little before the next one.")
        _sent_at.append(now)
        cid = secrets.token_urlsafe(9)
        OUT[cid] = {"state": "queued", "message": "", "t": now, "raw": raw, "draft": draft, "then": then,
                    "head": {"id": cid, "from": sender, "to": to, "cc": cc, "bcc": bcc, "dsn": bool(dsn), "msgid": msgid, "size": len(raw),
                             "parts": (len(raw) + PART - 1) // PART, "sha256": hashlib.sha256(raw).hexdigest()}}
    wake()
    return cid


REOFFER_AFTER = 10   # seconds: a message the add-on was told about but has not fetched is offered again (Betterbird may have closed in between)


def _needs_offer(v, now):
    return v["state"] == "queued" or (v["state"] == "delivered" and not v.get("acked") and now - v.get("delivered_at", now) > REOFFER_AFTER)


def send_pending():
    out, now = [], time.time()
    with _ctl:
        for v in OUT.values():
            _settle(v, now)
            if _needs_offer(v, now):
                v.update(state="delivered", delivered_at=now)
                out.append(v["head"])
    return out


def send_part(cid, n):
    with _ctl:
        v = OUT.get(str(cid))
        if v:
            _settle(v, time.time())
        if not v or v["state"] != "delivered" or not isinstance(n, int) or not 0 <= n < v["head"]["parts"]:
            return {"ok": False}
        v["acked"] = True
        return {"ok": True, "b64": base64.b64encode(v["raw"][n * PART:(n + 1) * PART]).decode("ascii")}


def send_claim(cid):
    """The add-on has the whole message and asks to send it now. Yes is said once."""
    with _ctl:
        v = OUT.get(str(cid))
        if v:
            _settle(v, time.time())
        if not v or v["state"] != "delivered":
            return {"ok": False}
        v.update(state="claimed", claimed=time.time())
        return {"ok": True}


def send_result(cid, ok, message):
    """What Betterbird answered. Returns the draft to delete when it was sent."""
    with _ctl:
        v = OUT.get(str(cid))
        if not v or v["state"] not in ("delivered", "claimed", "unknown") or (ok and v["state"] == "delivered"):
            return 0
        v.update(state="done" if ok else "failed", raw=b"", message=" ".join(str(message or "").split())[:400])
        then = v.get("then") if ok else None
    if then:
        try:
            then()
        except Exception as e:   # it was sent, whatever happens here
            print("after sending:", e, flush=True)
    return v["draft"] if ok else 0


def send_status(cid):
    with _ctl:
        v = OUT.get(str(cid))
        if not v:
            return {"state": "unknown", "message": "The app was restarted meanwhile. Look in Sent before you send this again."}
        _settle(v, time.time())
        return {"state": v["state"], "message": v["message"]}


def request_sync():
    STATE["want_sync"] = True
    wake()


def _has_queued(sends, mailbox):
    if mailbox and changes.waiting():
        return True
    if not sends:
        return False
    now = time.time()
    with _ctl:
        return any(_needs_offer(v, now) for v in OUT.values())


def turned_away():
    """An add-on without HTTPS tried to connect a moment ago, and no newer one is connected."""
    now = time.time()
    return now - STATE.get("no_https_at", 0) < 120 and now - STATE["last_seen"] > 90


def link():
    """How the add-on and the app stand, for the window: linked, old (an add-on without HTTPS), wrong_code, no_code, or none (nothing heard)."""
    now = time.time()
    if ISESSIONS and now - STATE["last_seen"] < 90:   # (a new pairing code ends all sessions)
        return "linked"
    if turned_away():
        return "old"
    # It checks first that the app knows its code. One that stops there has another code.
    if now - STATE.get("asked_at", 0) < 90 and STATE.get("paired_at", 0) < STATE["asked_at"] < now - 3:
        return "wrong_code"
    return "no_code" if now - STATE.get("hello_at", 0) < 90 and STATE.get("asked_at", 0) < STATE["hello_at"] - 60 else "none"


def send_ready():
    """A recent call came from an add-on that can send a finished message (SEND_CAP)."""
    return time.time() - STATE.get("caps_at", 0) < 90


def _identities(raw):
    """The addresses Betterbird can send from, as the add-on lists them: [{email, name}]."""
    out, seen = [], set()
    for x in raw[:200] if isinstance(raw, list) else []:
        email = str(x.get("email") or "").strip().lower()[:200] if isinstance(x, dict) else ""
        if re.fullmatch(r"[^@\s<>\",;]+@[^@\s<>\",;]+", email) and email not in seen:
            seen.add(email)
            out.append({"email": email, "name": " ".join(str(x.get("name") or "").split())[:80]})
    return out


def identities():
    return STATE.get("identities") or []


def wait_ping(seconds, ver=None, ev=None, caps=None, ids=None):
    """Long poll: answer at once if something is waiting, else hold the request up to `seconds` until something is."""
    seconds = max(0, min(float(seconds or 0), 25))
    capable, mailbox = (isinstance(caps, list) and c in caps for c in (SEND_CAP, changes.CAP))
    STATE["last_seen"] = time.time()
    STATE["wait_at"] = time.time()
    if ver:
        STATE["addon"] = str(ver)[:20]
    if capable:
        STATE["caps_at"] = time.time()
    if mailbox:
        STATE["mailbox_caps_at"] = time.time()
    if isinstance(ids, list) and _identities(ids) != identities():
        STATE["identities"] = _identities(ids)
        common.notify()
    if isinstance(ev, dict):
        STATE["addon_ev"] = {k: ev.get(k) for k in ("events", "last_event", "last_check", "last_new", "checks", "folder_ev", "moved_ev", "sent_ev", "watch_ev", "watch_n", "last_signal") if isinstance(ev.get(k), (int, float))}
    with WAKE:
        start = _gen["n"]
        end = time.time() + seconds
        while not _has_queued(capable, mailbox) and _gen["n"] == start:
            left = end - time.time()
            if left <= 0:
                break
            WAKE.wait(min(left, 1.0))
            STATE["last_seen"] = time.time()
            if capable:
                STATE["caps_at"] = time.time()
            if mailbox:
                STATE["mailbox_caps_at"] = time.time()
    return dict(ping(capable), **({"mailbox": changes.offer()} if mailbox else {}))


def ping(capable=False):
    """Answer to the add-on. Mail to send goes only to a current add-on (see SEND_CAP)."""
    STATE["last_seen"] = time.time()
    want = STATE["want_sync"]
    return {"app": "email-sorter", "version": 1, "want_sync": want, "auto_sync": load_settings()["betterbird"]["auto_sync"], "send": send_pending() if capable else [],
            "sync_minutes": load_settings()["betterbird"]["sync_minutes"]}


def status():
    return {"connected": time.time() - STATE["last_seen"] < 90, "last_seen": STATE["last_seen"], "want_sync": STATE["want_sync"],
            "last_sync": kv_get("betterbird:last", None), "token": common.betterbird_token(), "addon": STATE.get("addon", ""), "addon_ev": STATE.get("addon_ev", {}),
            "send_ready": send_ready(), "addon_needed": ADDON_NEEDED, "identities": identities(),
            "mailbox_ready": changes.ready(), "mailbox_addon_needed": changes.ADDON_NEEDED,
            "https": addonlink.info(), "https_addon_needed": HTTPS_ADDON, "no_https": turned_away(),
            "link": link(), "link_ask": addonask.pending()}
