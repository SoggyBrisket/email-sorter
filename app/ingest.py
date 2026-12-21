"""Receives mail from the Betterbird add-on. The add-on runs inside Betterbird, talks only to 127.0.0.1,
and proves itself with the token shown in Settings > Betterbird.

Flow: ping (is the app up, does it want a sync?) -> have (which message ids are new?) -> push (raw messages) -> done.
Raw messages are kept as .eml files under data/ingest/<profile>/, so the app can show them later.
"""
import threading
import base64
import hashlib
import hmac
import json
import secrets
import time

import common
import security
from common import connect, ingest_dir, kv_get, kv_set, load_settings, profile_ids, save_settings

STATE = {"want_sync": True, "syncing": False, "last_seen": 0, "recent": {}, "heavy_at": {}}  # True at start: sync when the app runs
FOLDER_TYPES = {"inbox": "inbox", "sent": "sent", "drafts": "drafts", "trash": "trash", "junk": "spam", "archives": "archive",
                "templates": "archive", "outbox": "drafts"}
MAX_BYTES = 40_000_000


# ---- pairing: the pairing code (settings.betterbird.token) never travels. Both sides prove they know it. ----
# 1. add-on sends a random nonce cn          -> app answers with its nonce sn and HMAC(code, "srv|cn|sn")
#    (the add-on checks this first, so it never sends mail to an impostor on the port)
# 2. add-on sends HMAC(code, "cli|cn|sn")    -> app answers with a session id; both derive key = HMAC(code, "sk|cn|sn")
# 3. every request carries a counter and HMAC(key, "seq|METHOD|path|sha256(body)"); the counter must go up,
#    so a captured request cannot be replayed.
# 4. every answer to those carries HMAC(key, "res|seq|status|sha256(body)"); the add-on uses nothing from an answer without it.
NONCES = {}      # sn -> (cn, time)
_SEQ_LOCK = threading.Lock()
ISESSIONS = {}   # sid -> {key, seq, t0}
FAILS = {"n": 0, "until": 0.0}
SESSION_TTL = 600


def _mac(secret, msg):
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()


def drop_sessions():
    ISESSIONS.clear()
    NONCES.clear()


def _throttle():
    if time.time() < FAILS["until"]:
        raise PermissionError("Too many failed pairing attempts. Wait a moment.")


def _fail():
    FAILS["n"] += 1
    if FAILS["n"] >= 5:
        FAILS["until"] = time.time() + min(120, 2 ** (FAILS["n"] - 4))


def challenge(cn):
    _throttle()
    if not isinstance(cn, str) or not (8 <= len(cn) <= 128):
        raise ValueError("bad nonce")
    secret = common.betterbird_token()   # raises Locked when the app is locked
    now = time.time()
    for k in [k for k, v in list(NONCES.items()) if now - v[1] > 30]:
        NONCES.pop(k, None)
    if len(NONCES) > 200:
        raise PermissionError("Busy")
    sn = secrets.token_hex(16)
    NONCES[sn] = (cn, now)
    return {"sn": sn, "proof": _mac(secret, f"srv|{cn}|{sn}")}


def open_session(cn, sn, proof):
    _throttle()
    entry = NONCES.pop(sn, None)
    secret = common.betterbird_token()
    if not entry or entry[0] != cn or time.time() - entry[1] > 30 or not hmac.compare_digest(str(proof), _mac(secret, f"cli|{cn}|{sn}")):
        _fail()
        raise PermissionError("Pairing code does not match. Copy it again from Settings > Betterbird.")
    FAILS["n"] = 0
    now = time.time()
    for k in [k for k, v in list(ISESSIONS.items()) if now - v["t0"] > SESSION_TTL]:
        ISESSIONS.pop(k, None)
    sid = secrets.token_urlsafe(18)
    ISESSIONS[sid] = {"key": _mac(secret, f"sk|{cn}|{sn}"), "seq": 0, "t0": now}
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
        r = conn.execute("SELECT folder FROM emails WHERE uid=?", (f"{pid}:{base}",)).fetchone()
        if r and r[0] != "inbox":
            return file_id(msgid + "#in") + ".eml"
    return base


def missing(pid, ids, kinds=None):
    kinds = kinds or {}
    conn = connect(check=False)
    known = {r[0] for r in conn.execute("SELECT uid FROM emails WHERE account=?", (pid,))}
    out = [i for i in ids if f"{pid}:{_stored_name(conn, pid, i, kinds.get(i))}" not in known]
    conn.close()
    return out


def push(pid, messages):
    from parse_folder import row_from
    from parse_proton import INSERT
    d = ingest_dir(pid)
    d.mkdir(parents=True, exist_ok=True)
    conn = connect()
    new = bad = 0
    fresh = []
    for m in messages:
        try:
            raw = base64.b64decode(m["raw"])
            if len(raw) > MAX_BYTES:
                bad += 1
                continue
            name = _stored_name(conn, pid, m["id"], m.get("folder_type"))
            path = security.store_eml(d, name, raw)
            folder_path = str(m.get("folder_path") or "")
            row = row_from(raw, f"{pid}:{name}", pid, str(path), None, None, name,
                           folder=FOLDER_TYPES.get(str(m.get("folder_type") or "").lower()) or None)
            if row["folder"] == "inbox" and not m.get("folder_type"):
                row["folder"] = "archive"
            tags = [str(t) for t in (m.get("tags") or [])]
            row.update(labels=json.dumps(([folder_path] if folder_path else []) + tags), unread=int(not m.get("read", True)),
                       starred=int(bool(m.get("flagged"))), extra=json.dumps({"betterbird_folder": folder_path})[:500])
            cur = conn.execute(INSERT, row)
            new += cur.rowcount
            if cur.rowcount:
                fresh.append(f"{pid}:{name}")
        except Exception:
            bad += 1
    conn.commit()
    conn.close()
    STATE["recent"].setdefault(pid, []).extend(fresh)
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


# ---- reply / forward: the app never sends mail. It asks the add-on to open a compose window in Betterbird. ----
COMPOSE = {}      # request id -> {kind, msgid, body, from, state, message, t}
COMPOSE_TTL = 1800
REVIEW_TTL = 600   # seconds you have to answer "Send this?" before the message is left unsent in Betterbird
DECISION_REOFFER = 15
COMPOSE_KINDS = ("reply", "replyAll", "forward", "new")
# Only an add-on that says it checks recipients before sending (1.11.0 and newer) is handed anything to open or send.
# Older add-ons treated a new message as a reply to "the message with no id", which matched any message, so they are shut out.
# 1.12.0 also prepares a send without sending, shows Betterbird's own message in the app, and sends only after you confirm that.
# 1.13.0 also checks that every answer really comes from this app (see sign_response), so nobody else can give it a message to send.
COMPOSE_CAP = "compose-v4"
ADDON_NEEDED = "1.13.0"
MAX_FILES, MAX_FILE_BYTES, MAX_FILES_TOTAL = 10, 15_000_000, 20_000_000   # attachments on one outgoing message
_ctl = __import__("threading").Lock()
WAKE = threading.Condition()   # long-poll: woken when a reply is queued or a sync is asked for
_gen = {"n": 0}


def wake():
    with WAKE:
        _gen["n"] += 1
        WAKE.notify_all()


def _event(v, step):
    """Timeline for one request: each step with the seconds since it was queued (shown in the reply window)."""
    ev = v.setdefault("events", [])
    if len(ev) < 24:
        ev.append({"step": str(step)[:80], "at": round(time.time() - v["t"], 1)})


CLEAN_IN, CLEAN_OUT, MAX_TEXT = 80_000, 40_000, 20_000   # characters of formatted text read and kept, and of plain text


class _Clean(__import__("html.parser", fromlist=["HTMLParser"]).HTMLParser):
    """Keeps only plain formatting from the reply editor (bold, italic, underline, lists, quotes, links) and builds the plain-text twin."""
    OK = {"p", "div", "br", "b", "strong", "i", "em", "u", "s", "ul", "ol", "li", "blockquote", "a"}
    BLOCK = {"p", "div", "li", "blockquote"}
    DROP = {"script", "style", "head", "title", "iframe", "object", "embed", "template"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.html, self.text, self.stack, self.lists, self.skip = [], [], [], [], 0

    def _nl(self, n=1):
        have, empty = 0, True   # line ends already at the end of the text (looked up from the back: the text can be long)
        for piece in reversed(self.text):
            if not piece:
                continue
            empty = False
            bare = piece.rstrip("\n")
            have += len(piece) - len(bare)
            if bare:
                break
        if not empty and have < n:
            self.text.append("\n" * (n - have))

    def handle_starttag(self, tag, attrs):
        if tag in self.DROP:
            self.skip += 1
            return
        if self.skip or tag not in self.OK:
            return
        tag = "div" if tag == "div" else {"strong": "b", "em": "i"}.get(tag, tag)
        if tag == "br":
            self.html.append("<br>"); self.text.append("\n"); return
        if tag == "a":
            href = next((v for k, v in attrs if k == "href"), "") or ""
            href = href.strip()
            if not href.lower().startswith(("http://", "https://", "mailto:")) or len(href) > 500 or any(c in href for c in '"<> \n\r'):
                self.stack.append(None); return
            self.html.append('<a href="' + href.replace("&", "&amp;") + '">'); self.stack.append(("a", href)); return
        self.stack.append(tag)
        self.html.append(f"<{tag}>")
        if tag in ("ul", "ol"):
            self.lists.append([tag, 0]); self._nl()
        elif tag == "li":
            self._nl()
            if self.lists:
                self.lists[-1][1] += 1
                self.text.append("- " if self.lists[-1][0] == "ul" else f"{self.lists[-1][1]}. ")
        elif tag == "blockquote":
            self._nl(); self.text.append("> ")
        elif tag in ("p", "div"):
            self._nl()

    def handle_endtag(self, tag):
        if tag in self.DROP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in self.OK or tag == "br":
            return
        tag = {"strong": "b", "em": "i"}.get(tag, tag)
        for i in range(len(self.stack) - 1, -1, -1):
            top = self.stack[i]
            name = top[0] if isinstance(top, tuple) else top
            if name == tag or (top is None and tag == "a"):
                for _ in range(len(self.stack) - i):   # close anything left open inside it
                    t = self.stack.pop()
                    if t is None:
                        continue
                    n = t[0] if isinstance(t, tuple) else t
                    self.html.append(f"</{n}>")
                    if isinstance(t, tuple):
                        self.text.append(f" ({t[1]})" if t[1] not in "".join(self.text) else "")
                    if n in self.BLOCK:
                        self._nl(2 if n == "p" else 1)
                    if n in ("ul", "ol") and self.lists:
                        self.lists.pop(); self._nl()
                break

    def handle_data(self, data):
        if self.skip:
            return
        esc = data.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.html.append(esc)
        self.text.append(data.replace("\u00a0", " "))

    def result(self):
        while self.stack:
            t = self.stack.pop()
            if t is not None:
                self.html.append(f"</{t[0] if isinstance(t, tuple) else t}>")
        import re as _re
        text = _re.sub(r"\n{3,}", "\n\n", "".join(self.text)).strip()
        return "".join(self.html)[:CLEAN_OUT], text


def clean_html(html):
    """-> (safe html, plain text). Anything but simple formatting is dropped: no scripts, images, styles or other attributes."""
    c = _Clean()
    try:
        c.feed(str(html or "")[:CLEAN_IN]); c.close()
    except Exception:
        return "", _clean_body(html)
    return c.result()


def _clean_subject(text):
    return " ".join("".join(ch for ch in str(text or "") if ord(ch) >= 32).split())[:200]


def _clean_body(text):
    text = "".join(ch for ch in str(text or "") if ch in "\n\t" or ord(ch) >= 32)
    return text[:MAX_TEXT]


def request_compose(msgid, kind, body, from_addr="", send=False, to=None, note=None, subject="", html="", cc=None, bcc=None, files=None, allowed=None, expect_from=""):
    """Queue a request for the add-on. msgid comes from our own database, never from the browser.
    kind "new" starts a message of its own (no msgid); `files` are attachments: [{name, type, data}] checked by the caller.
    `allowed` = every address the message may go to (what you confirmed in the app); the add-on refuses to send to anyone else.
    `expect_from` = the sender of the message being answered, so the add-on can tell it found the right one."""
    if kind not in COMPOSE_KINDS:
        raise ValueError("Unknown action")
    msgid = str(msgid or "").strip("<> ")
    if not msgid and kind != "new":
        raise ValueError("This message has no Message-ID, so Betterbird cannot find it.")
    files = list(files or [])
    if len(files) > MAX_FILES or sum(len(f["data"]) for f in files) > MAX_FILES_TOTAL or any(len(f["data"]) > MAX_FILE_BYTES for f in files):
        raise ValueError(f"Attach at most {MAX_FILES} files, {MAX_FILE_BYTES // 1_000_000} MB each and {MAX_FILES_TOTAL // 1_000_000} MB together.")
    if time.time() - STATE["last_seen"] > 90:
        raise ConnectionError("The Betterbird add-on is not connected. Open Betterbird (with the Email Sorter add-on), or use your default mail app.")
    if not compose_ready():
        raise ConnectionError(f"The Email Sorter add-on in Betterbird ({STATE.get('addon') or 'an older version'}) is too old to open or send mail from the app safely. "
                              f"Install add-on {ADDON_NEEDED} or newer: Settings > Betterbird > Save the add-on. Until then, use your default mail app.")
    allowed = sorted({str(a).strip().lower() for a in (allowed or []) if str(a).strip()})
    if send and not allowed:
        raise ValueError("There is no recipient to check, so it cannot be sent from here.")
    safe_html, text_from_html = clean_html(html) if html else ("", "")
    if len(str(html or "")) > CLEAN_IN or len(safe_html) >= CLEAN_OUT or len(text_from_html if safe_html else str(body or "")) > MAX_TEXT:
        raise ValueError("This text is too long to hand to Betterbird in one piece, and part of it would be missing. Shorten it, or attach it as a file.")
    now = time.time()
    with _ctl:
        for k in [k for k, v in COMPOSE.items() if now - v["t"] > COMPOSE_TTL]:
            COMPOSE.pop(k, None)
        if len(COMPOSE) > 50:
            raise ConnectionError("Too many pending replies. Wait for Betterbird to pick them up.")
        cid = secrets.token_urlsafe(9)
        COMPOSE[cid] = {"kind": kind, "msgid": msgid, "body": _clean_body(text_from_html if safe_html else body), "html": safe_html, "subject": _clean_subject(subject), "from": str(from_addr or "").strip().lower()[:200],
                        "send": bool(send), "to": [str(a)[:200] for a in (to or [])][:20], "cc": [str(a)[:200] for a in (cc or [])][:20], "bcc": [str(a)[:200] for a in (bcc or [])][:20],
                        "files": files, "note": note or {}, "allowed": allowed[:60], "expect_from": str(expect_from or "").strip().lower()[:200],
                        "state": "queued", "message": "", "t": now}
        _event(COMPOSE[cid], "Queued in the app")
    wake()
    return cid


def pending_sends():
    with _ctl:
        return sum(1 for v in COMPOSE.values() if v["send"] and v["state"] in ("queued", "delivered", "review"))


REOFFER_AFTER = 10   # seconds: a handed-over request the add-on has not acknowledged is offered again


def _needs_offer(v, now):
    """Queued, or handed over but never acknowledged (the add-on may have closed while its long poll was open, so the answer went nowhere)."""
    return v["state"] == "queued" or (v["state"] == "delivered" and not v.get("acked") and now - v.get("delivered_at", now) > REOFFER_AFTER)


def _expire_reviews(now):
    """No answer to "Send this?" in time: the message is not sent and stays open in Betterbird."""
    for v in COMPOSE.values():
        if v["state"] == "review" and not v.get("decision") and now - v.get("review_at", now) > REVIEW_TTL:
            v["decision"] = "keep"
            _event(v, "No answer in time: not sent")


def _needs_decision(v, now):
    return v["state"] == "review" and v.get("decision") and now - v.get("decision_at", 0) > DECISION_REOFFER


def compose_decisions():
    """Your answers to "Send this?", for the add-on. Offered again until it reports back (its long poll may have been cut)."""
    out = []
    now = time.time()
    with _ctl:
        _expire_reviews(now)
        for cid, v in COMPOSE.items():
            if _needs_decision(v, now):
                v["decision_at"] = now
                out.append({"id": cid, "decision": v["decision"], "fp": v.get("review_fp", "")})
    return out


def compose_review(cid, preview):
    """The add-on prepared a send in Betterbird and reports exactly what Betterbird would send. You confirm it in the app."""
    if not isinstance(preview, dict):
        return {"ok": False}
    with _ctl:
        v = COMPOSE.get(str(cid))
        if not v or not v["send"] or v["state"] not in ("queued", "delivered"):
            return {"ok": False}
        addrs = lambda k: [str(a)[:200] for a in (preview.get(k) or [])][:60] if isinstance(preview.get(k), list) else []
        full = str(preview.get("html") or preview.get("text") or "")
        safe_html, text = clean_html(full) if preview.get("html") else ("", _clean_body(full))
        cut = len(full) > (CLEAN_IN if preview.get("html") else MAX_TEXT) or len(safe_html) >= CLEAN_OUT   # you must know when you are not seeing all of it
        v["preview"] = {"from": str(preview.get("from") or "")[:200], "to": addrs("to"), "cc": addrs("cc"), "bcc": addrs("bcc"),
                        "subject": _clean_subject(preview.get("subject")), "html": safe_html, "text": text,
                        "attachments": [{"name": str(a.get("name") or "")[:200], "size": int(a.get("size") or 0)} for a in (preview.get("attachments") or [])[:20] if isinstance(a, dict)],
                        "problems": ([str(x)[:300] for x in (preview.get("problems") or [])] + (["This message is long: only its beginning is shown here. Check the rest in Betterbird."] if cut else []))[:11], "blocked": bool(preview.get("blocked"))}
        v["review_fp"] = str(preview.get("fp") or "")[:200]
        v["state"] = "review"
        v["review_at"] = time.time()
        v["acked"] = True
        _event(v, "Ready in Betterbird: waiting for you to confirm" if not preview.get("blocked") else "Stopped in Betterbird: " + "; ".join(v["preview"]["problems"])[:60])
    return {"ok": True}


def compose_decide(cid, action):
    """Your answer to Betterbird's message: "send", "cancel" (close it in Betterbird) or "keep" (leave it open there)."""
    if action not in ("send", "cancel", "keep"):
        raise ValueError("Unknown answer.")
    send = action == "send"
    with _ctl:
        v = COMPOSE.get(str(cid))
        if not v or v["state"] != "review":
            raise ValueError("This message is no longer waiting for you. Nothing was sent.")
        if v.get("decision"):
            raise ValueError("You already answered for this message.")
        if send and v["preview"].get("blocked"):
            raise ValueError("Betterbird's message did not pass the checks, so it cannot be sent from here.")
        v["decision"] = action
        _event(v, {"send": "You confirmed: send", "cancel": "You cancelled", "keep": "You chose to check it in Betterbird"}[action])
    wake()
    return {"ok": True}


def compose_pending():
    out = []
    now = time.time()
    with _ctl:
        for cid, v in COMPOSE.items():
            if _needs_offer(v, now):
                if v["state"] == "queued":
                    _event(v, "Picked up by the Betterbird add-on")
                v["state"] = "delivered"
                v["delivered_at"] = now
                out.append({"id": cid, "kind": v["kind"], "msgid": v["msgid"], "body": v["body"], "html": v.get("html", ""), "subject": v.get("subject", ""), "from": v["from"], "send": v["send"], "to": v["to"],
                            "cc": v.get("cc", []), "bcc": v.get("bcc", []), "allowed": v.get("allowed", []), "expect_from": v.get("expect_from", ""), "files": [{"n": i, "name": f["name"], "size": len(f["data"])} for i, f in enumerate(v.get("files", []))]})
    return out


def compose_done(cid, ok, message):
    with _ctl:
        v = COMPOSE.get(str(cid))
        if v and v["state"] in ("queued", "delivered", "review"):
            v["state"] = "done" if ok else "failed"
            v.pop("files", None)   # the attachments are no longer needed
            v["message"] = str(message or "")[:300]
            _event(v, ("Finished: " if ok else "Failed: ") + v["message"][:60])
            if ok and v["send"] and str(message).startswith("Sent"):
                import replies
                replies.log_send(dict(v["note"], kind=v["kind"], via=v["from"] or "default identity"))
    return {"ok": True}


def compose_file(cid, n):
    """One attachment of a request the add-on has been handed (it fetches them one by one, so no response is huge)."""
    with _ctl:
        v = COMPOSE.get(str(cid))
        files = (v or {}).get("files") or []
        if not v or v["state"] not in ("queued", "delivered") or not isinstance(n, int) or not 0 <= n < len(files):
            return {"ok": False}
        f = files[n]
        return {"ok": True, "name": f["name"], "type": f["type"], "b64": base64.b64encode(f["data"]).decode("ascii")}


def compose_status(cid):
    with _ctl:
        v = COMPOSE.get(cid)
        if not v:
            return {"state": "gone", "message": "Request expired."}
        if v["state"] in ("queued", "delivered") and time.time() - v["t"] > 120:
            return {"state": "failed", "message": "Betterbird did not pick this up. Is it running with the Email Sorter add-on?"}
        out = {"state": v["state"], "message": v["message"], "events": list(v.get("events", [])), "elapsed": round(time.time() - v["t"], 1)}
        if v["state"] == "review":
            out["preview"] = v["preview"]
            out["decision"] = v.get("decision") or ""
            out["left"] = max(0, int(REVIEW_TTL - (time.time() - v.get("review_at", time.time()))))
        return out


def request_sync():
    STATE["want_sync"] = True
    wake()


def compose_progress(cid, step):
    """The add-on reports what it is doing (compose window opened, sending...) so a delay can be placed."""
    with _ctl:
        v = COMPOSE.get(str(cid))
        if v and v["state"] in ("queued", "delivered", "review"):
            v["acked"] = True
            _event(v, step)
    return {"ok": True}


def _has_queued():
    now = time.time()
    with _ctl:
        return any(_needs_offer(v, now) or _needs_decision(v, now) for v in COMPOSE.values())


def compose_ready():
    """A recent call came from an add-on that checks recipients before sending."""
    return time.time() - STATE.get("caps_at", 0) < 90


def wait_ping(seconds, ver=None, ev=None, caps=None):
    """Long poll: answer at once if something is waiting, else hold the request up to `seconds` until something is."""
    seconds = max(0, min(float(seconds or 0), 25))
    capable = isinstance(caps, list) and COMPOSE_CAP in caps
    STATE["last_seen"] = time.time()
    STATE["wait_at"] = time.time()
    if ver:
        STATE["addon"] = str(ver)[:20]
    if capable:
        STATE["caps_at"] = time.time()
    if isinstance(ev, dict):
        STATE["addon_ev"] = {k: ev.get(k) for k in ("events", "last_event", "last_check", "last_new", "checks", "folder_ev", "moved_ev", "sent_ev", "watch_ev", "watch_n", "last_signal") if isinstance(ev.get(k), (int, float))}
    with WAKE:
        start = _gen["n"]
        end = time.time() + seconds
        while not (capable and _has_queued()) and _gen["n"] == start:
            left = end - time.time()
            if left <= 0:
                break
            WAKE.wait(min(left, 1.0))
            STATE["last_seen"] = time.time()
            if capable:
                STATE["caps_at"] = time.time()
    return ping(capable)


def ping(capable=False):
    """Answer to the add-on. Requests to open or send mail go only to an add-on that checks recipients (see COMPOSE_CAP)."""
    STATE["last_seen"] = time.time()
    want = STATE["want_sync"]
    return {"app": "email-sorter", "version": 1, "want_sync": want, "auto_sync": load_settings()["betterbird"]["auto_sync"], "compose": compose_pending() if capable else [], "decisions": compose_decisions() if capable else [],
            "sync_minutes": load_settings()["betterbird"]["sync_minutes"]}


def status():
    return {"connected": time.time() - STATE["last_seen"] < 90, "last_seen": STATE["last_seen"], "want_sync": STATE["want_sync"],
            "last_sync": kv_get("betterbird:last", None), "token": common.betterbird_token(), "addon": STATE.get("addon", ""), "addon_ev": STATE.get("addon_ev", {}),
            "compose_ready": compose_ready(), "addon_needed": ADDON_NEEDED}
