"""Changes that reach your mailbox: mark as read, archive, move to a folder and delete (= move to Trash), carried out by the add-on in Betterbird.

Off unless you switch it on in Settings > Betterbird and accept the notice (settings.betterbird.mailbox_changes). While it is off the add-on is
told nothing, every request here is refused, and the app shows none of the buttons.

Nothing is ever deleted for good: the only orders that exist are the ones in DO, and the add-on has no permission to delete.

One change goes like this, so that it happens once or not at all, and the app always knows what to undo:
  queued    the add-on is told a change is waiting (only one that knows how: CAP)
  claimed   it asks for the details. They are given once, and only within PICKUP seconds of your click
            it looks up a few emails at a time and says where each one is now (plan). That is stored first; then the app says go
            it acts, looks again, and reports where each email is afterwards (result)
  done / partly / failed
  unknown   Betterbird stopped answering in between. When it is back it is asked only to LOOK where those emails are; nothing is tried again
The list is kept in the database (encrypted when a PIN is set), so undo works after a restart too.
"""
import json
import re
import secrets
import sqlite3
import threading
import time

import common
import ingest
from common import connect, get_profile, load_settings, profile_ids

CAP = "mailbox-v1"
ADDON_NEEDED = "1.16.0"
DO = ("read", "unread", "archive", "trash", "move", "back")   # back = undo of a move. There is no order that deletes
PICKUP = 60           # seconds to be claimed in. After that it is not done any more, whatever happens
ANSWER = 180          # seconds without a word from the add-on before the outcome counts as unknown
REOFFER = 10          # seconds before a waiting change is offered again
GIVE_UP = 900         # an email that is still at its old place this long after Betterbird went silent was not moved
MAX_ITEMS = 500       # emails in one change
KEEP = 300            # changes remembered (for undo)
VERB = {"read": "Mark as read", "unread": "Mark as unread", "archive": "Archive", "trash": "Delete", "move": "Move", "back": "Undo"}
NO_FOLDERS = ("drafts", "templates", "outbox")   # not places to move mail to

_lock = threading.RLock()
_offered = {}                    # change id -> when the add-on was last told about it
_open = {"maybe": True}          # False = nothing is waiting, so the long poll does not have to look in the database
FOLDERS = {"at": 0.0, "want": 0.0, "list": []}
SCHEMA = ("CREATE TABLE IF NOT EXISTS mailbox_changes (id TEXT PRIMARY KEY, at REAL, t REAL, account TEXT, action TEXT, label TEXT, target TEXT, state TEXT, "
          "message TEXT DEFAULT '', undo_of TEXT DEFAULT '', items TEXT)")


def on():
    return load_settings()["betterbird"].get("mailbox_changes") is True


def ready():
    """A recent call came from an add-on that knows these orders."""
    return time.time() - ingest.STATE.get("mailbox_caps_at", 0) < 90


def set_on(value, confirmed):
    if value and confirmed is not True:
        raise ValueError("Read and accept the notice first.")
    common.save_settings({"betterbird": {"mailbox_changes": bool(value)}})
    if value:
        FOLDERS["want"] = time.time()
        ingest.wake()
    return {"on": on()}


def _db():
    conn = connect(check=False)
    conn.execute(SCHEMA)
    return conn


def _get(conn, cid):
    r = conn.execute("SELECT * FROM mailbox_changes WHERE id=?", (str(cid),)).fetchone()
    return dict(r, items=json.loads(r["items"]), target=json.loads(r["target"] or "null")) if r else None


def _put(conn, c):
    conn.execute("UPDATE mailbox_changes SET t=?, state=?, message=?, items=? WHERE id=?", (c["t"], c["state"], c["message"], json.dumps(c["items"]), c["id"]))
    conn.commit()


# ---------- which emails can be changed ----------

def live_id(row):
    """The Message-ID Betterbird knows this email by, or "" when it did not come from Betterbird (an email from an export has no live mailbox)."""
    pid, _, name = str(row["uid"]).partition(":")
    fits = lambda mid: bool(mid) and pid == row["account"] and name in (ingest.file_id(mid) + ".eml", ingest.file_id(mid + "#in") + ".eml")
    mid = str(row["msgid"] or "").strip("<> ")
    if fits(mid):
        return mid
    if re.fullmatch(r"[0-9a-f]{24}\.eml", name):   # from Betterbird, but the stored id was cut short: read the whole one
        try:
            import server
            from mailparse import parse_bytes
            mid = " ".join(str(parse_bytes(server.read_raw(row), headers_only=True).get("Message-ID", "") or "").split()).strip("<> ")
        except Exception:
            return ""
        if fits(mid):
            return mid
    return ""


def for_message(row):
    """What the reading pane needs to know, or None while the option is off."""
    if not on():
        return None
    if row["folder"] in ("drafts", "removed"):
        return {"can": False, "why": ""}
    if not live_id(row):
        return {"can": False, "why": "This email was read from an export, so there is no live mailbox to change."}
    return {"can": True, "why": ""}


def _extra(row):
    try:
        d = json.loads(row["extra"] or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _path_of(row):
    labels = json.loads(row["labels"] or "[]")
    return str(_extra(row).get("betterbird_folder") or (labels[0] if labels else ""))


# ---------- asking for a change ----------

def _require():
    if not on():
        raise RuntimeError("Changes in your mailbox are switched off (Settings > Betterbird).")
    if time.time() - ingest.STATE["last_seen"] > 90:
        raise RuntimeError("Betterbird is not connected, so nothing was changed. Open Betterbird (with the Email Sorter add-on) and try again.")
    if not ready():
        raise RuntimeError(f"The Email Sorter add-on in Betterbird ({ingest.STATE.get('addon') or 'an older version'}) cannot do this yet, so nothing was changed. "
                           f"Install add-on {ADDON_NEEDED}: Settings > Betterbird > Save the add-on, then restart Betterbird.")


def _store(account, action, label, target, items, undo_of=""):
    now, cid = time.time(), secrets.token_urlsafe(9)
    with _lock:
        conn = _db()
        conn.execute("INSERT INTO mailbox_changes(id, at, t, account, action, label, target, state, undo_of, items) VALUES (?,?,?,?,?,?,?,'queued',?,?)",
                     (cid, now, now, account, action, label, json.dumps(target), undo_of, json.dumps(items)))
        conn.execute("DELETE FROM mailbox_changes WHERE id NOT IN (SELECT id FROM mailbox_changes ORDER BY at DESC LIMIT ?)", (KEEP,))
        conn.commit(); conn.close()
        _open["maybe"] = True
    ingest.wake()
    return {"id": cid}


def sender_rows(conn, account, sender):
    """The emails of one sender that can be moved to Trash (the ones Bulk clean counts, when they came from Betterbird), newest first."""
    import tools
    rows = conn.execute(f"SELECT * FROM emails WHERE account=? AND group_key=? AND {tools.HIDE} ORDER BY ts DESC, id DESC LIMIT 5000", (account, sender)).fetchall()
    return [r for r in rows if live_id(r)][:MAX_ITEMS]


def preview(account, sender):
    if not on():
        raise RuntimeError("Changes in your mailbox are switched off (Settings > Betterbird).")
    conn = connect(check=False)
    n = len(sender_rows(conn, account, sender))
    conn.close()
    return {"count": n, "max": MAX_ITEMS}


def request(b):
    """One change you asked for: {action, ids or account + sender + expect, target, confirmed}."""
    action = str(b.get("action") or "")
    if action not in DO or action == "back":
        raise ValueError("Unknown change")
    _require()
    if action == "trash" and b.get("confirmed") is not True:
        raise ValueError("Nothing was deleted: the confirmation is missing.")
    conn = connect(check=False)
    try:
        if b.get("sender"):
            rows = sender_rows(conn, str(b.get("account") or ""), str(b["sender"]))
            if int(b.get("expect") or 0) != len(rows):
                raise RuntimeError(f"The number changed: you confirmed {b.get('expect')} but {len(rows)} match now. Look again before confirming.")
        else:
            ids = list(dict.fromkeys(int(i) for i in b.get("ids") or []))
            if len(ids) > MAX_ITEMS:
                raise ValueError(f"At most {MAX_ITEMS} emails at once.")
            rows = conn.execute(f"SELECT * FROM emails WHERE id IN ({','.join('?' * len(ids))}) AND folder NOT IN ('removed','drafts')", ids).fetchall()
            if len(rows) != len(ids):
                raise ValueError("An email is no longer there. Look again.")
    finally:
        conn.close()
    if not rows:
        raise ValueError("Choose an email first.")
    account = rows[0]["account"]
    if account not in profile_ids() or any(r["account"] != account for r in rows):
        raise ValueError("Emails of different mailboxes cannot be changed together.")
    if action == "trash" and any(r["folder"] == "trash" for r in rows):
        raise ValueError("This email is in Trash already. This app never deletes for good; do that in Betterbird.")
    target = None
    if action == "move":
        t = b.get("target") if isinstance(b.get("target"), dict) else {}
        target = next((f for f in folders_of(account) if f["a"] == t.get("a") and f["p"] == t.get("p")), None)
        if not target:
            raise ValueError("That folder is not in Betterbird any more. Pick another one.")
    items = []
    for r in rows:
        mid = live_id(r)
        if not mid:
            raise ValueError("This email was read from an export, so there is no live mailbox to change.")
        items.append({"uid": r["uid"], "mid": mid, "path": _path_of(r), "inbox": r["folder"] == "inbox", "state": "queued", "error": ""})
    label = f"“{(rows[0]['subject'] or '(no subject)')[:80]}”" if len(rows) == 1 else f"{len(rows)} emails" + (f" from {str(b['sender'])[:80]}" if b.get("sender") else "")
    return _store(account, action, label, target, items)


def undo(cid):
    """Put back what a change did, email by email. Only what it really changed and what was not put back already."""
    _require()
    with _lock:
        conn = _db()
        try:
            c = _get(conn, cid)
            if not c or c["action"] == "back" or c["undo_of"]:
                raise ValueError("That change is not in the list any more.")
            if conn.execute("SELECT 1 FROM mailbox_changes WHERE undo_of=? AND state IN ('queued','claimed','unknown')", (c["id"],)).fetchone():
                raise RuntimeError("This is being undone already.")
        finally:
            conn.close()
        todo = [i for i in c["items"] if _can_undo(i)]
        if not todo:
            raise ValueError("There is nothing to undo.")
        reading = c["action"] in ("read", "unread")
        items = []
        for i in todo:
            it = {"uid": i["uid"], "mid": i["mid"], "inbox": False, "state": "queued", "error": "", "row": i.get("row")}
            it.update({"path": i["from"]["p"], "at": i["from"]} if reading else {"path": (i.get("to") or {}).get("p", ""), "at": i.get("to"), "home": i["from"]})
            items.append(it)
        return _store(c["account"], {"read": "unread", "unread": "read"}[c["action"]] if reading else "back", c["label"], None, items, c["id"])


def _can_undo(i):
    return i["state"] == "ok" and i.get("changed") and not i.get("undone") and bool(i.get("from"))


# ---------- the add-on's side (signed requests only, see ingest.py) ----------

def _settle_time(conn, c, now):
    """Time limits. True when something changed."""
    if c["state"] == "queued" and now - c["at"] > PICKUP:
        for i in c["items"]:
            i.update(state="failed", error="")
        c.update(state="failed", message="Betterbird did not pick this up in time, so nothing was changed. Is Betterbird open with the Email Sorter add-on?")
        return True
    if c["state"] == "claimed" and now - c["t"] > ANSWER:
        for i in c["items"]:
            if i["state"] == "queued":   # never told to go, so nothing happened to it
                i.update(state="failed", error="Betterbird stopped before this email, so it was not changed.")
        if any(i["state"] == "going" for i in c["items"]):
            c.update(state="unknown", message="Betterbird stopped answering in the middle. When it is back, the app looks where the emails are. Nothing is tried again.")
        else:
            _finish(conn, c)
        return True
    return False


def _finish(conn, c):
    ok, bad = sum(i["state"] == "ok" for i in c["items"]), [i for i in c["items"] if i["state"] == "failed"]
    c["state"] = "done" if not bad else "partly" if ok else "failed"
    why = next((i["error"] for i in bad if i["error"]), "")
    c["message"] = "" if not bad else why if len(c["items"]) == 1 else f"{ok} of {len(c['items'])} done, {len(bad)} not. {why}".strip()
    if c["undo_of"]:
        _mark_undone(conn, c)


def _pending(conn, now):
    out = []
    for r in conn.execute("SELECT id FROM mailbox_changes WHERE state IN ('queued','claimed','unknown') ORDER BY at").fetchall():
        c = _get(conn, r["id"])
        if _settle_time(conn, c, now):
            _put(conn, c)
            common.notify()
        if c["state"] in ("queued", "claimed", "unknown"):
            out.append(c)
    return out


def _to_offer(now):
    """[{id, look}] the add-on should be told about now."""
    if not _open["maybe"] or not on():
        return []
    with _lock:
        conn = _db()
        try:
            waiting = _pending(conn, now)
        finally:
            conn.close()
        _open["maybe"] = bool(waiting)
        for k in [k for k in _offered if k not in [c["id"] for c in waiting]]:
            _offered.pop(k)
        return [{"id": c["id"], "look": c["state"] == "unknown"} for c in waiting
                if c["state"] != "claimed" and now - _offered.get(c["id"], 0) > (REOFFER if c["state"] == "queued" else 30)]


def _want_folders(now):
    return FOLDERS["want"] > FOLDERS["at"] and now - FOLDERS.get("asked", 0) > REOFFER and on()


def waiting():
    now = time.time()
    return bool(_to_offer(now)) or _want_folders(now)


def offer():
    """What the answer to the add-on's long poll carries. Empty while the option is off."""
    now = time.time()
    out = _to_offer(now)
    for x in out:
        _offered[x["id"]] = now
    want = _want_folders(now)
    if want:
        FOLDERS["asked"] = now
    return {"changes": out, "folders": want}


def _addresses(pid):
    """The profile's addresses, with the other ways to write a Proton one, so the add-on finds the account."""
    out = set()
    for a in (get_profile(pid) or {}).get("addresses", []):
        a = str(a).strip().lower()
        out.add(a)
        if ingest._canon(a) != a or a.endswith("@proton.me"):
            out |= {a.partition("@")[0] + "@" + d for d in ingest._PM}
    return sorted(out)


def _order(c, states):
    return {"ok": True, "id": c["id"], "do": c["action"], "target": c["target"], "addresses": _addresses(c["account"]),
            "items": [dict({k: i.get(k) for k in ("mid", "path", "inbox", "at", "home", "from", "to")}, i=n) for n, i in enumerate(c["items"]) if i["state"] in states]}


def claim(cid):
    """The add-on takes on a change. The details are given once."""
    with _lock:
        conn = _db()
        try:
            c = _get(conn, cid)
            if not c or not on():
                return {"ok": False}
            if _settle_time(conn, c, time.time()) or c["state"] != "queued":
                _put(conn, c)
                return {"ok": False}
            c.update(state="claimed", t=time.time())
            _put(conn, c)
            return _order(c, ("queued",))
        finally:
            conn.close()


def look(cid):
    """For a change with an unknown outcome: the emails to look for. The add-on answers with result(), and changes nothing."""
    with _lock:
        conn = _db()
        try:
            c = _get(conn, cid)
            return _order(c, ("going",)) if c and on() and c["state"] == "unknown" else {"ok": False}
        finally:
            conn.close()


def _place(p):
    """{a: account id, p: folder path, t: folder type} as the add-on names a folder, or None"""
    if not isinstance(p, dict) or not isinstance(p.get("a"), str) or not isinstance(p.get("p"), str) or not p["p"]:
        return None
    return {"a": p["a"][:200], "p": p["p"][:900], "t": str(p.get("t") or "").lower()[:20]}


def _each(c, b):
    for x in (b.get("items") or [])[:MAX_ITEMS]:
        if isinstance(x, dict) and isinstance(x.get("i"), int) and 0 <= x["i"] < len(c["items"]):
            yield x["i"], x, c["items"][x["i"]]


def plan(b):
    """The add-on says where some emails are now and where they will go. Stored first, so undo knows it whatever happens next. -> which may go."""
    with _lock:
        conn = _db()
        try:
            c = _get(conn, b.get("id"))
            if not c or not on() or c["state"] != "claimed" or _settle_time(conn, c, time.time()):
                if c:
                    _put(conn, c)
                return {"ok": False}
            go = []
            for n, x, i in _each(c, b):
                if i["state"] != "queued":
                    continue
                if x.get("err") or not _place(x.get("from")):
                    i.update(state="failed", error=_words(x.get("err")) or "This email was not found in Betterbird.")
                    continue
                i.update({"from": _place(x["from"]), "to": _place(x.get("to")), "was_read": x.get("read") is True})
                if x.get("same") is True:   # already so: nothing to do and nothing to undo
                    i.update(state="ok", changed=False)
                    _apply(conn, c, i)
                else:
                    i["state"] = "going"
                    go.append(n)
            c["t"] = time.time()
            if all(i["state"] in ("ok", "failed") for i in c["items"]):
                _finish(conn, c)
                common.bump(); common.notify()
            _put(conn, c)
            return {"ok": True, "go": go}
        finally:
            conn.close()


def _words(v):
    return " ".join(str(v or "").split())[:300]


def result(b):
    """Where the emails are after the add-on acted (or looked): {i, here: still at the old place, there: the new place or null, read, err, acted}."""
    with _lock:
        conn = _db()
        try:
            c = _get(conn, b.get("id"))
            if not c or c["state"] not in ("claimed", "unknown"):
                return {"ok": False}
            now = time.time()
            for _, x, i in _each(c, b):
                if i["state"] != "going":
                    continue
                verdict = _verdict(c, i, x, now)
                if verdict is None:
                    continue   # still not known
                i.update(state="ok" if verdict == "" else "failed", error=verdict, changed=verdict == "")
                if verdict == "":
                    i["to"] = _place(x.get("there")) or i.get("to")
                    _apply(conn, c, i)
            if c["state"] == "claimed":
                c["t"] = now
            if all(i["state"] in ("ok", "failed") for i in c["items"]):
                _finish(conn, c)
            _put(conn, c)
            common.bump(); common.notify()
            return {"ok": True}
        finally:
            conn.close()


def _verdict(c, i, x, now):
    """"" = it happened, None = cannot be said yet, else why it did not."""
    acted, err = x.get("acted") is True and not x.get("err"), _words(x.get("err"))
    if c["action"] in ("read", "unread"):
        if x.get("here") is True and x.get("read") is (c["action"] == "read"):
            return ""
        if x.get("here") is not True:
            return err or "The email is no longer in that folder. Look for it in Betterbird."
        return err or "Betterbird did not change this email."
    here, there = x.get("here") is True, _place(x.get("there"))
    if there and not here or acted and (there or not here):
        return ""   # moved. A server can need a moment to show the copy at the new place, so its absence alone is no error when Betterbird said it worked
    if there:
        return "Betterbird was interrupted: this email is now in both " + i["from"]["p"].strip("/") + " and " + there["p"].strip("/") + ". Delete the one you do not want in Betterbird."
    if here:
        if c["state"] == "unknown" and now - c["t"] < GIVE_UP:
            return None   # a slow server may still be busy with it
        if c["state"] == "unknown":
            return "Betterbird was interrupted before it did this, so this email is where it was."
        return err or "Betterbird left this email where it was. Is this kind of change allowed for this account?"
    return err or "This email is no longer at its old place and was not found at the new one. Look for it in Betterbird."


def _apply(conn, c, i):
    """The app's own list follows what happened in the mailbox."""
    r = conn.execute("SELECT * FROM emails WHERE uid=?", (i["uid"],)).fetchone()
    if not r:
        return
    if c["action"] in ("read", "unread"):
        conn.execute("UPDATE emails SET unread=? WHERE id=?", (int(c["action"] == "unread"), r["id"]))
        return
    old = i.get("row") if c["action"] == "back" else None
    if old:
        folder, labels, extra = old["folder"], old["labels"], old["extra"]
    else:
        to = i.get("to") or {"p": "", "t": "archives" if c["action"] == "archive" else ""}
        folder = ingest.FOLDER_TYPES.get(to.get("t") or "") or ("archive" if c["action"] != "trash" else "trash")
        have, before = json.loads(r["labels"] or "[]"), _extra(r)
        path = before.get("betterbird_folder")
        labels = json.dumps(([to["p"]] if to["p"] else []) + [x for x in have if x != path])
        # was: its folder kind when it was first synced, so that a copy seen in the Inbox again is known to be this same email (see ingest._stored_name)
        extra = json.dumps(dict(before, betterbird_folder=to["p"], was=before.get("was") or r["folder"]))
        i["row"] = {"folder": r["prev_folder"] or "inbox" if r["folder"] == "removed" else r["folder"], "labels": r["labels"], "extra": r["extra"]}
    if r["folder"] == "removed":   # hidden in the app: it stays hidden, and Restore brings it back to the right folder
        conn.execute("UPDATE emails SET prev_folder=?, labels=?, extra=? WHERE id=?", (folder, labels, extra, r["id"]))
    else:
        conn.execute("UPDATE emails SET folder=?, labels=?, extra=? WHERE id=?", (folder, labels, extra, r["id"]))


def _mark_undone(conn, c):
    first = _get(conn, c["undo_of"])
    if first:
        back = {i["uid"] for i in c["items"] if i["state"] == "ok" and i.get("changed")}   # one that seemed to be back already keeps its Undo
        for i in first["items"]:
            if i["uid"] in back:
                i["undone"] = True
        _put(conn, first)


def set_folders(b):
    """The folders of every Betterbird account, for the "Move to folder" list."""
    out = []
    for a in (b.get("accounts") or [])[:100]:
        who = [str(e).strip().lower() for e in (a.get("identities") or [])[:200]]
        for f in (a.get("folders") or [])[:3000]:
            p = _place(f)
            if p and p["t"] not in NO_FOLDERS:
                out.append(dict(p, who=who))
    FOLDERS.update(at=time.time(), list=out)
    return {"ok": True}


def folders_of(account):
    mine = set(_addresses(account))
    return [{k: f[k] for k in ("a", "p", "t")} for f in FOLDERS["list"] if mine & set(f["who"])]


def folders(account):
    """For the page: a fresh list from Betterbird, or the last one if it does not answer within a few seconds."""
    _require()
    if time.time() - FOLDERS["at"] > 60:
        FOLDERS.update(want=time.time(), asked=0)
        ingest.wake()
        for _ in range(60):
            if FOLDERS["at"] >= FOLDERS["want"]:
                break
            time.sleep(0.1)
    return {"folders": folders_of(account)}


# ---------- for the page ----------

def _public(c):
    n = lambda f: sum(1 for i in c["items"] if f(i))
    return {"id": c["id"], "at": c["at"], "account": c["account"], "action": c["action"], "verb": VERB[c["action"]], "label": c["label"], "to": (c["target"] or {}).get("p", "").strip("/"),
            "state": c["state"], "message": c["message"], "undo_of": c["undo_of"], "total": len(c["items"]), "ok": n(lambda i: i["state"] == "ok"), "changed": n(lambda i: i.get("changed")),
            "can_undo": 0 if c["undo_of"] or c["state"] in ("queued", "claimed") else n(_can_undo), "undone": n(lambda i: i.get("undone"))}


def status(cid):
    with _lock:
        conn = _db()
        try:
            c = _get(conn, cid)
            if not c:
                raise ValueError("That change is not in the list any more.")
            if _settle_time(conn, c, time.time()):
                _put(conn, c)
            return _public(c)
        finally:
            conn.close()


def listing():
    with _lock:
        conn = _db()
        try:
            _pending(conn, time.time())
            ids = [r["id"] for r in conn.execute("SELECT id FROM mailbox_changes ORDER BY at DESC LIMIT 100")]
            return {"on": on(), "ready": ready(), "changes": [_public(_get(conn, x)) for x in ids]}
        finally:
            conn.close()


def forget(conn, account):
    """A profile is deleted: its list goes too."""
    try:
        conn.execute("DELETE FROM mailbox_changes WHERE account=?", (account,))
    except sqlite3.OperationalError:
        pass   # nothing was ever changed, so there is no list
