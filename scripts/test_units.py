"""Unit checks for the mail-client parts that need no browser and no Betterbird: conversation keys, address and attachment
validation, the send gate, and filling in conversation keys for mail imported before they existed.

    python scripts/test_units.py

It works on a temporary copy of the app, so your own data is never touched.
"""
import base64
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKIP = shutil.ignore_patterns(".git", ".github", "build", "dist", ".venv", "python", "data", "output", "backups", "__pycache__", "docs", "installer", "scripts")
FAILS = []


def check(cond, msg):
    print(("ok    " if cond else "FAIL  ") + msg)
    if not cond:
        FAILS.append(msg)


def raises(fn, text=None):
    try:
        fn()
    except Exception as e:   # ApiError carries the message in args[0]
        return text is None or text.lower() in str(e).lower()
    return False


def reply_checks(work):
    """Who a reply goes to, through the app's own import and alias guessing. A wrong guess must never decide it."""
    import aliases
    import common
    import ingest
    import parse_folder
    import parse_proton
    import server
    before = common.load_settings()["profiles"]
    common.save_settings({"profiles": [{"id": "who", "name": "Who", "kind": "imap", "source": str(work / "who"), "addresses": ["me@fam.test", "me@pm.me"]}]})
    (work / "who").mkdir()
    conn = common.connect(check=False)
    ids = {}

    def mail(key, frm, to, folder="inbox", **more):
        raw = "".join(f"{k.replace('_', '-')}: {v}\r\n" for k, v in dict({"From": frm, "To": to, "Message-ID": f"<{key}@t.test>", "Subject": key}, **more).items() if v).encode() + b"\r\nx"
        p = work / "who" / f"{key}.eml"
        p.write_bytes(raw)
        cur = conn.execute(parse_proton.INSERT, parse_folder.row_from(raw, "who:" + key, "who", str(p), None, len(raw), p.name, folder))
        conn.commit()
        ids[key] = cur.lastrowid

    def goes(key, kind="reply"):
        s = server.write_start({"id": ids[key], "kind": kind})
        return [p["addr"] for p in s["to"]], [p["addr"] for p in s["cc"]]
    me = "me@fam.test"
    for i in range(3):   # these make the app take carl, ben and anna for aliases of yours
        mail(f"self{i}", "carl@club.test", "carl@club.test")
    mail("ben", "ben@fam.test", f"anna@fam.test, {me}")
    mail("listed", "zed@else.test", "list@else.test", Delivered_To="team@else.test")
    mail("carl", "Carl <carl@club.test>", me)
    mail("carlall", "carl@club.test", f"{me}, dave@x.test", Cc="erin@x.test")
    mail("anna", "anna@fam.test", me)
    mail("dora", "dora@x.test", f"{me}, anna@fam.test")
    mail("team", "team@else.test", me)
    mail("sent", me, "bob@x.test, zoe@x.test", "sent", Cc="kim@x.test")
    mail("sentalias", "shop@fam.test", "bob@x.test", "sent")
    mail("sentself", me, "me@pm.me", "sent")
    mail("misfiled", "friend@x.test", me, "sent")
    mail("misfiled2", "friend@x.test", f"{me}, bob@x.test", "sent", Delivered_To=me)
    mail("form", me, me, Reply_To="visitor@x.test")
    mail("form2", me, f"{me}, bob@x.test", Reply_To="visitor@x.test")
    mail("toself", "me@pm.me", me)
    mail("replytome", "friend@x.test", me, Reply_To=me)
    mail("spelling", "friend@x.test", "me@proton.me, me+shop@fam.test, bob@x.test")
    mail("blind", "friend@x.test", "undisclosed-recipients:;", Delivered_To=me)
    mail("many", me, ", ".join(f"u{i}@x.test" for i in range(12)), "sent")
    aliases.compute("who")
    guessed = {r[0] for r in conn.execute("SELECT DISTINCT alias FROM emails WHERE account='who'")}
    check({"carl@club.test", "anna@fam.test", "team@else.test"} <= guessed, "reply: (the app does guess these addresses are yours, or the next checks prove nothing)")
    check(goes("carl") == (["carl@club.test"], []), "reply: to the sender, also when he writes to himself with everybody in Bcc")
    check(goes("carlall", "replyAll") == (["carl@club.test", "dave@x.test"], ["erin@x.test"]), "reply all: the sender is on it, you are not")
    check(goes("anna") == (["anna@fam.test"], []) and goes("team") == (["team@else.test"], []), "reply: to somebody on your own domain, or known from a delivery line")
    check(goes("dora", "replyAll") == (["dora@x.test", "anna@fam.test"], []), "reply all: nobody is left out because of a guess")
    check(goes("sent") == (["bob@x.test", "zoe@x.test"], []) and goes("sent", "replyAll") == (["bob@x.test", "zoe@x.test"], ["kim@x.test"]), "reply: your own sent mail goes to the people you wrote to")
    check(goes("sentalias") == (["bob@x.test"], []) and goes("sentself") == (["me@pm.me"], []), "reply: also when it was sent from an alias you have not listed, or to yourself")
    check(goes("misfiled") == (["friend@x.test"], []) and goes("misfiled2") == (["friend@x.test"], []), "reply: somebody else's mail in Sent still goes to its sender")
    check(goes("form") == (["visitor@x.test"], []) and goes("form2") == (["visitor@x.test"], []), "reply: a contact form that writes in your name goes to the visitor")
    check(goes("toself") == (["me@pm.me"], []) and goes("replytome") == (["friend@x.test"], []), "reply: from your other address to that one; a Reply-To with your own address is not followed")
    check(goes("spelling", "replyAll") == (["friend@x.test", "bob@x.test"], []), "reply all: your address in another spelling (+tag, Proton domain) is still you")
    check(goes("blind", "replyAll") == (["friend@x.test"], []), "reply: a mail you got in Bcc goes to its sender")
    aliases.save_conf("who", add=["anna@fam.test"])
    check(goes("dora", "replyAll") == (["dora@x.test"], []), "reply all: an alias you added yourself is you")
    was = ingest.STATE.get("identities")
    ingest.STATE["identities"] = [{"email": "bob@x.test", "name": ""}]
    check(goes("spelling", "replyAll") == (["friend@x.test"], []), "reply all: an address Betterbird can send from is you")
    ingest.STATE["identities"] = was
    rows = {r["id"]: r for r in server.list_messages({"account": "who", "limit": 200})["rows"]}
    check(rows[ids["sent"]]["to_addr"] == "bob@x.test, zoe@x.test, kim@x.test" and rows[ids["many"]]["to_addr"].endswith("u9@x.test and 2 more") and "rcpts" not in rows[ids["sent"]], "list: Sent shows everybody a mail went to")
    see = lambda key: server.message_detail(ids[key], False)["to"]
    check(see("sent") == "bob@x.test, zoe@x.test" and see("dora") == f"{me}, anna@fam.test" and see("carl") == me, "reader: To shows all of them, without the Cc")
    conn.execute("DELETE FROM emails WHERE account='who'")
    conn.commit()
    conn.close()
    common.kv_set("who:aliasconf", {})
    common.save_settings({"profiles": before})


def calendar_checks():
    """Events and reminders: dates, what is due, what Windows is given, and (on Windows) that Windows really takes it."""
    import sqlite3
    import time
    from datetime import datetime, timedelta
    import agenda
    import common
    import toasts
    ts = lambda s: int(datetime.strptime(s, agenda.FMT).timestamp())
    one = lambda **k: dict(agenda.clean(dict({"kind": "event", "title": "x", "start": "2026-01-31T09:00"}, **k)), id=1, uid="a" * 16, since=0)
    dates = lambda it, a, b: [d.strftime("%m-%d") for d in agenda.starts(it, datetime.strptime(a, "%Y-%m-%d"), datetime.strptime(b, "%Y-%m-%d"))]
    check(dates(one(repeat="monthly"), "2026-01-01", "2026-06-01") == ["01-31", "02-28", "03-31", "04-30", "05-31"], "calendar: the 31st of every month is the last day of shorter months")
    check(dates(one(repeat="yearly", start="2024-02-29T09:00"), "2025-01-01", "2029-01-01") == ["02-28", "02-28", "02-28", "02-29"], "calendar: 29 February repeats every year")
    check(dates(one(repeat="weekdays", start="2026-01-30T09:00"), "2026-01-30", "2026-02-04") == ["01-30", "02-02", "02-03"], "calendar: weekdays skip the weekend")
    check(dates(one(repeat="weekly", until="2026-02-14"), "2026-02-01", "2027-01-01") == ["02-07", "02-14"], "calendar: the last date of a repeat counts")
    for rep in agenda.REPEATS[1:]:   # jumping ahead gives the same dates as counting from the start
        it = one(repeat=rep, start="2020-01-31T09:00")
        far = [d for d in agenda.starts(it, datetime(2020, 1, 1), datetime(2033, 1, 1)) if d >= datetime(2031, 3, 5)]
        check(far == list(agenda.starts(it, datetime(2031, 3, 5), datetime(2033, 1, 1))), f"calendar: {rep} dates far ahead are right")
    for bad, why in (({"title": " "}, "title"), ({"start": "soon"}, "date"), ({"ends": "2026-01-30T09:00"}, "ends before"), ({"repeat": "hourly"}, "repeat"), ({"start": "1900-01-01T00:00"}, "year"), ({"remind": 99999}, "4 weeks")):
        check(raises(lambda b=bad: one(**b), why), f"calendar: refused: {bad}")

    def due(it, now, marks=()):
        hits, plan = agenda.compute(ts(now), [it], {("a" * 16, k): v for k, v in dict(marks).items()})
        return [d.strftime(agenda.FMT) for _, d, _ in hits], [datetime.fromtimestamp(p[0]).strftime(agenda.FMT) for p in plan]
    it = one(remind=10)
    check(due(it, "2026-01-31T08:49") == ([], ["2026-01-31T08:50"]) and due(it, "2026-01-31T08:50") == (["2026-01-31T09:00"], []), "calendar: a reminder comes when it should")
    check(due(it, "2026-04-20T12:00")[0] == ["2026-01-31T09:00"], "calendar: one missed while the computer was off is shown later")
    check(due(it, "2026-04-20T12:00", {"2026-01-31T09:00": {"ack": 1}})[0] == [], "calendar: a dismissed one stays away")
    check(due(it, "2026-01-31T08:55", {"2026-01-31T09:00": {"snooze": ts("2026-01-31T09:05")}}) == ([], ["2026-01-31T09:05"]), "calendar: snoozing moves it")
    check(due(dict(it, since=ts("2026-01-31T08:55")), "2026-01-31T08:55")[0] and not due(dict(it, since=ts("2026-02-01T00:00")), "2026-02-01T00:00")[0], "calendar: entered late it reminds at once, entered afterwards not at all")
    daily = one(repeat="daily", remind=0)
    check(due(daily, "2026-02-10T10:00")[0] == ["2026-02-10T09:00"] and len(due(daily, "2026-02-10T10:00")[1]) == agenda.PER_ITEM, "calendar: missed days of a daily one are not piled up")
    check(due(daily, "2026-02-10T10:00", {"2026-02-10T09:00": {"ack": 1}})[0] == [], "calendar: dismissing the newest does not bring up older ones")
    check(due(one(repeat="daily", until="2026-02-01", remind=0), "2026-05-01T10:00")[0] == ["2026-02-01T09:00"], "calendar: the last one of a finished repeat can still be missed and shown")
    check(due(one(all_day=True, remind=1440), "2026-01-30T08:00")[1] == ["2026-01-30T09:00"], "calendar: all-day entries remind at 9:00")

    now = int(time.time())
    add, _ = agenda.toast_plan(now, [one(title="Secret plan", notes="hush", start=(datetime.now() + timedelta(days=1)).strftime(agenda.FMT), remind=0)], {}, True)
    check(len(add) == 1 and "Secret" not in str(add) and "hush" not in str(add), "calendar: with a PIN the words of a reminder are not given to Windows")

    # the database: save, change, remove one date, restore from a backup
    soon = datetime.now().replace(second=0, microsecond=0) + timedelta(days=2)
    iid = agenda.save({"kind": "reminder", "title": "Water <plants> & \"herbs\"", "start": soon.strftime(agenda.FMT), "repeat": "daily"})["id"]
    span = lambda: [x["occ"] for x in agenda.listing(soon.strftime("%Y-%m-%d"), (soon + timedelta(days=2)).strftime("%Y-%m-%d"))["items"]]
    check(len(span()) == 3, "calendar: a daily reminder is listed on every day")
    agenda.mark(iid, soon.strftime(agenda.FMT), "skip")
    check(len(span()) == 2, "calendar: one date can be removed")
    check(raises(lambda: agenda.mark(iid, (soon + timedelta(minutes=1)).strftime(agenda.FMT), "done"), "another time"), "calendar: a date it does not have is refused")
    conn = common.connect(check=False)
    copy = sqlite3.connect(":memory:")
    copy.row_factory = sqlite3.Row
    conn.backup(copy)
    copy.execute("INSERT INTO calendar(uid, title, start) VALUES ('../../x', 'bad', '2026-01-01T00:00')")
    copy.execute("INSERT INTO calendar(uid, title, start) VALUES ('0123456789abcdef', 'no date', 'x')")
    check(agenda.restore(copy, conn) == 0, "calendar: restoring adds nothing that is there, and no broken entries")
    conn.rollback()
    agenda.delete(iid)
    check(span() == [] and agenda.restore(copy, conn) == 1, "calendar: restoring brings a deleted entry back")
    conn.commit()
    conn.close()
    check(len(span()) == 2, "calendar: with the date that was removed still removed")

    if toasts.available():
        items, marks = agenda._read()
        add, keep = agenda.toast_plan(now, items, marks, False)
        r = toasts.sync(add[:5], keep)
        check(not r["failed"] and sorted(r["tags"]) == sorted(a["tag"] for a in add[:5]), f"calendar: Windows holds the reminders ({r['setting']}, {len(r['tags'])}) {r['why']}")
        check(r["setting"] != "", "calendar: Windows knows the app (it drops the reminders of one it does not know, without a word)")
        r = toasts.sync(add[1:3])
        check(sorted(r["tags"]) == sorted(a["tag"] for a in add[1:3]), "calendar: Windows gives back the ones that are not wanted any more")
        check(toasts.sync([])["tags"] == [], "calendar: and all of them")
        toasts.sync([{"tag": "soon", "at": int(time.time()) + 8, "title": "Email Sorter test", "text": "It comes with nothing of the app running."}])
        end, seen = time.time() + 40, []
        while time.time() < end and "soon" not in seen:
            time.sleep(4)
            try:
                seen = toasts.shown()
            except RuntimeError as e:
                seen = [str(e)]
        check("soon" in seen, f"calendar: Windows puts up a reminder by itself when its time comes {seen}")
        import winapi
        check(toasts.turned_off(winapi.APP_ID) == "", "calendar: notifications that were never turned off count as on")


def mailbox_checks():
    """Changes in the mailbox: off by default, once or not at all, what is remembered for undo, and what an interruption leaves behind. The add-on is played by this test."""
    import time
    import changes
    import common
    import ingest
    import server
    post = lambda path, **b: server.route("POST", path, {}, b)
    clock, real = [time.time()], time.time
    raw = lambda n: (f"From: Friend <friend@example.org>\r\nTo: me@example.com\r\nSubject: Mail {n}\r\nMessage-ID: <m{n}@example.org>\r\n\r\nx\r\n").encode()
    give = lambda n, t="inbox", p="/INBOX": ingest.push("me", [{"id": f"m{n}@example.org", "raw": base64.b64encode(raw(n)).decode(), "read": False, "folder_type": t, "folder_path": p}])
    common.save_settings({"profiles": [{"id": "me", "name": "Me", "kind": "imap", "source": "", "addresses": ["example@pm.me"]}]})
    for n in range(1, 7):
        give(n)

    def q(sql, *p):
        conn = common.connect(check=False)
        try:
            return conn.execute(sql, p).fetchall()
        finally:
            conn.close()
    ids = {int(r["subject"][5:]): r["id"] for r in q("SELECT id, subject FROM emails WHERE account='me'")}
    folder = lambda n: q("SELECT folder FROM emails WHERE id=?", ids[n])[0][0]
    I, T = {"a": "a1", "p": "/INBOX", "t": "inbox"}, {"a": "a1", "p": "/Trash", "t": "trash"}
    hello = lambda caps=("send-v1", "mailbox-v1"): ingest.wait_ping(0, "1.16.0", None, list(caps), None)

    hello()
    off = lambda: raises(lambda: post("mailbox/change", action="trash", ids=[ids[1]], confirmed=True), "switched off")
    check(off() and server.message_detail(ids[1], False)["mailbox"] is None and hello()["mailbox"] == {"changes": [], "folders": False}, "mailbox: off by default, refused, and the add-on is told nothing")
    check(not q("SELECT 1 FROM sqlite_master WHERE name='mailbox_changes'"), "mailbox: while it is off nothing is kept about it")
    post("settings", betterbird={"mailbox_changes": True, "banner": True})
    check(off() and raises(lambda: post("mailbox/option", on=True), "notice"), "mailbox: it cannot be switched on past the notice")
    check(raises(lambda: server.save_config("settings.json", '{"betterbird": {"mailbox_changes": true}}'), "Settings > Betterbird"), "mailbox: nor in the settings file")
    post("mailbox/option", on=True, confirmed=True)
    check(server.message_detail(ids[1], False)["mailbox"]["can"], "mailbox: after the notice it is on")
    ingest.STATE["mailbox_caps_at"] = 0
    check("mailbox" not in hello(("send-v1",)) and raises(lambda: post("mailbox/change", action="read", ids=[ids[1]]), "1.16.0"), "mailbox: an older add-on is told nothing, and the app says which one is needed")
    ingest.STATE["last_seen"] = 0
    check(raises(lambda: post("mailbox/change", action="read", ids=[ids[1]]), "not connected") and folder(1) == "inbox", "mailbox: Betterbird closed: nothing happens")
    hello()
    check(raises(lambda: post("mailbox/change", action="trash", ids=[ids[1]]), "confirmation") and raises(lambda: post("mailbox/change", action="delete", ids=[ids[1]]), "Unknown")
          and raises(lambda: post("mailbox/change", action="back", ids=[ids[1]]), "Unknown"), "mailbox: delete needs its yes, and there is no other kind of delete")
    conn = common.connect(check=False)
    conn.execute("INSERT INTO emails(uid, account, msgid, folder, subject) VALUES ('me:export1', 'me', 'exp@example.org', 'inbox', 'From an export')")
    conn.commit(); conn.close()
    exp = q("SELECT * FROM emails WHERE uid='me:export1'")[0]
    check(raises(lambda: post("mailbox/change", action="read", ids=[exp["id"]]), "export") and changes.for_message(exp)["can"] is False, "mailbox: an email from an export has no live mailbox")

    def play(cid, plans, results=None):
        """the add-on: claim, plan, result"""
        o = post("ingest/mailbox-claim", id=cid)
        go = post("ingest/mailbox-plan", id=cid, items=plans)
        if results is not None:
            post("ingest/mailbox-result", id=cid, items=results)
        return o, go
    c = post("mailbox/change", action="trash", ids=[ids[1]], confirmed=True)["id"]
    check(hello()["mailbox"]["changes"] == [{"id": c, "look": False}] and hello()["mailbox"]["changes"] == [], "mailbox: the add-on is told once, not in a circle")
    o, go = play(c, [{"i": 0, "from": I, "to": T, "read": False}], [{"i": 0, "here": False, "there": T, "acted": True}])
    check(o["do"] == "trash" and o["items"][0]["mid"] == "m1@example.org" and "example@proton.me" in o["addresses"] and go["go"] == [0], "mailbox: the order names the email, the folder and the account")
    check(folder(1) == "trash" and changes.status(c)["state"] == "done" and post("ingest/mailbox-claim", id=c) == {"ok": False}, "mailbox: done, the app's list follows, and it is not given out twice")
    check(ingest.missing("me", ["m1@example.org"], {"m1@example.org": "trash"}) == [], "mailbox: the moved email is not taken for a new one")
    check(raises(lambda: post("mailbox/change", action="trash", ids=[ids[1]], confirmed=True), "never deletes for good"), "mailbox: delete in Trash is refused")
    u = post("mailbox/undo", id=c)["id"]
    check(raises(lambda: post("mailbox/undo", id=c), "already"), "mailbox: one undo at a time")
    o, _ = play(u, [{"i": 0, "from": T, "to": I, "read": False}], [{"i": 0, "here": False, "there": I, "acted": True}])
    row = q("SELECT folder, labels, extra FROM emails WHERE id=?", ids[1])[0]
    check(o["do"] == "back" and o["items"][0]["at"] == T and o["items"][0]["home"] == I and tuple(row) == ("inbox", '["/INBOX"]', '{"betterbird_folder": "/INBOX"}'), "mailbox: undo puts it back exactly as it was")
    check(raises(lambda: post("mailbox/undo", id=c), "nothing to undo") and raises(lambda: post("mailbox/undo", id=u), "not in the list"), "mailbox: and only once")
    check(ingest.missing("me", ["m1@example.org"], {"m1@example.org": "inbox"}) == [], "mailbox: back in the Inbox it is still the same email")
    c = post("mailbox/change", action="archive", ids=[ids[1]])["id"]
    play(c, [{"i": 0, "from": I, "to": None}], [{"i": 0, "here": False, "there": {"a": "a1", "p": "/Archives/2026", "t": ""}, "acted": True}])
    check(folder(1) == "archive" and ingest.missing("me", ["m1@example.org"], {"m1@example.org": "inbox"}) == [], "mailbox: archived here and put back by hand in Betterbird: no second copy")

    c = post("mailbox/change", action="read", ids=[ids[2], ids[3]])["id"]
    play(c, [{"i": 0, "from": I, "read": False}, {"i": 1, "from": I, "read": True, "same": True}], [{"i": 0, "here": True, "read": True, "acted": True}])
    check([r[0] for r in q("SELECT unread FROM emails WHERE id IN (?,?)", ids[2], ids[3])] == [0, 0] and changes.status(c)["can_undo"] == 1, "mailbox: undo of mark as read leaves alone what was read before")

    # half failed, and closed in the middle
    c = post("mailbox/change", action="trash", ids=[ids[4], ids[5]], confirmed=True)["id"]
    play(c, [{"i": 0, "from": I, "to": T}, {"i": 1, "err": "gone"}], [{"i": 0, "here": True, "there": None, "acted": True, "err": "server says no"}])
    s = changes.status(c)
    check(s["state"] == "failed" and "server says no" in s["message"] and not s["can_undo"] and folder(4) == "inbox", f"mailbox: a refusal is said, and the app's list stays right ({s['message']})")
    time.time = lambda: clock[0]
    try:
        def wait(s):
            clock[0] += s
            hello()
        clock[0] = real()
        c = post("mailbox/change", action="trash", ids=[ids[4]], confirmed=True)["id"]
        wait(61)
        check(changes.status(c)["state"] == "failed" and post("ingest/mailbox-claim", id=c) == {"ok": False} and folder(4) == "inbox", "mailbox: not picked up within a minute: it is not done later by surprise")
        c = post("mailbox/change", action="trash", ids=[ids[4], ids[5], ids[6]], confirmed=True)["id"]
        o, go = play(c, [{"i": 0, "from": I, "to": T}, {"i": 1, "from": I, "to": T}])
        clock[0] += 181
        s, first = changes.status(c), hello()["mailbox"]["changes"]
        check(s["state"] == "unknown" and not s["can_undo"] and first == [{"id": c, "look": True}], "mailbox: Betterbird closed in the middle: the app says it does not know, and asks only to look")
        check(post("ingest/mailbox-plan", id=c, items=[{"i": 2, "from": I, "to": T}]) == {"ok": False}, "mailbox: nothing more is allowed after that")
        o = post("ingest/mailbox-claim", id=c, look=True)
        post("ingest/mailbox-result", id=c, items=[{"i": 0, "here": False, "there": T}, {"i": 1, "here": True, "there": None}])
        check([x["i"] for x in o["items"]] == [0, 1] and changes.status(c)["state"] == "unknown" and folder(4) == "trash" and folder(5) == "inbox", "mailbox: what was moved is known; the rest may still be on its way")
        clock[0] += 900
        post("ingest/mailbox-result", id=c, items=[{"i": 1, "here": True, "there": None}])
        s = changes.status(c)
        check(s["state"] == "partly" and s["ok"] == 1 and s["can_undo"] == 1 and folder(5) == folder(6) == "inbox", f"mailbox: in the end 1 of 3 moved, and that one can be undone ({s['message']})")
        clock[0] += 5
        hello()
        c = post("mailbox/change", action="trash", ids=[ids[6]], confirmed=True)["id"]
        post("ingest/mailbox-claim", id=c)
        post("mailbox/option", on=False)
        check(post("ingest/mailbox-plan", id=c, items=[{"i": 0, "from": I, "to": T}]) == {"ok": False} and hello()["mailbox"]["changes"] == [], "mailbox: switching it off stops a change that has not started")
        post("mailbox/option", on=True, confirmed=True)
    finally:
        time.time = real
    hello()
    n = post("mailbox/preview", account="me", sender="friend@example.org")["count"] or post("mailbox/preview", account="me", sender="example.org")["count"]
    check(n == 5 and raises(lambda: post("mailbox/change", action="trash", account="me", sender=q("SELECT group_key FROM emails WHERE id=?", ids[2])[0][0], expect=2, confirmed=True), "number changed"), f"mailbox: a whole sender only with the number you saw ({n})")
    post("ingest/mailbox-folders", accounts=[{"identities": ["example@proton.me"], "folders": [I, T, {"a": "a1", "p": "/Drafts", "t": "drafts"}]}, {"identities": ["other@example.com"], "folders": [{"a": "a2", "p": "/INBOX", "t": "inbox"}]}])
    check(changes.folders_of("me") == [I, T] and raises(lambda: post("mailbox/change", action="move", ids=[ids[2]], target={"a": "a2", "p": "/INBOX"}), "Pick another"), "mailbox: move only to folders of the same account")
    import shutil as sh
    import sqlite3
    import tools
    tmp, db = tools._db_copy("full")
    con = sqlite3.connect(db)
    check(not con.execute("SELECT 1 FROM sqlite_master WHERE name='mailbox_changes'").fetchone(), "mailbox: the list of changes is not in a backup")
    con.close()
    sh.rmtree(tmp, ignore_errors=True)
    server.profile_delete("me")
    check(not q("SELECT 1 FROM mailbox_changes"), "mailbox: deleting a profile deletes its list")
    post("mailbox/option", on=False)
    common.save_settings({"profiles": common.DEFAULT_SETTINGS["profiles"]})
    ingest.STATE.update(last_seen=0, caps_at=0, mailbox_caps_at=0)


def main():
    work = Path(tempfile.mkdtemp(prefix="es-units-"))
    app = work / "app"
    shutil.copytree(REPO / "app", app, ignore=SKIP)
    (app / "config" / "rules_user.json").write_text('{"rules": []}')
    sys.path[:0] = [str(app), str(REPO / "scripts")]
    os.chdir(app)
    import common
    import mailparse
    import server
    import threads

    from test_invites import invite_checks
    invite_checks(check, raises)
    calendar_checks()   # first: checks below replace subprocess and time.sleep
    mailbox_checks()

    # ----- conversation keys -----
    def key(headers, msgid=""):
        raw = ("".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\nbody").encode()
        return mailparse.thread_key(mailparse.parse_bytes(raw, headers_only=True), msgid)
    check(key({"Subject": "x"}, "Own@Id.test") == "own@id.test", "a message on its own is its own conversation")
    check(key({"In-Reply-To": "<Root@Id.test>"}, "me@x") == "root@id.test", "a reply belongs to the message it answers")
    check(key({"References": "<root@id.test> <mid@id.test>", "In-Reply-To": "<mid@id.test>"}, "me@x") == "root@id.test", "the first id in References starts the conversation")
    check(key({"Subject": "Statement", "From": "bank@x.test"}, "a@x") != key({"Subject": "Statement", "From": "bank@x.test"}, "b@x"), "same subject without real headers is never merged")
    check(key({"Subject": "x"}, "") == "", "no ids at all gives an empty key (listed alone)")

    # ----- addresses -----
    po = server.people_of
    names = lambda ps: [(p["addr"], p["name"]) for p in ps]
    check(names(po('Bob <bob@x.com>, "Doe, Jane" <jane@y.com>', "To")) == [("bob@x.com", "Bob"), ("jane@y.com", "Doe, Jane")], "addresses: names and commas in names are read")
    check(names(po([{"addr": "a@x.com", "name": "A\r\nBcc: thief@evil.example"}, {"addr": "A@x.com"}], "To")) == [("a@x.com", "A Bcc: thief@evil.example")], "addresses: a line break in a name is only a space, and nobody is listed twice")
    check(po("", "To") == [] and po(None, "To") == [], "addresses: empty is fine")
    check(raises(lambda: po("nobody", "To"), "is not an address"), "addresses: text that is not an address is refused")
    check(raises(lambda: po("a@b", "Cc"), "Cc"), "addresses: no dot after the @ is refused, and the field is named")
    check(raises(lambda: po("a@x.com, bad address", "Bcc")), "addresses: one bad entry refuses the whole field")
    check(raises(lambda: server.recipients_of({"to": ", ".join(f"u{i}@x.com" for i in range(51))}), "At most"), "recipients: more than 50 is refused")
    to, cc, bcc = server.recipients_of({"to": "a@x.com", "cc": "A@x.com, b@x.com", "bcc": "b@x.com, c@x.com"})
    check([names(x) for x in (to, cc, bcc)] == [[("a@x.com", "")], [("b@x.com", "")], [("c@x.com", "")]], "recipients: nobody is in two fields")

    # ----- attachments -----
    def f(name="a.txt", data=b"hello", typ="text/plain"):
        return {"name": name, "type": typ, "b64": base64.b64encode(data).decode()}
    out = server.files_of({"attachments": [f("../evil:name?.txt"), f("b.bin", b"\x00\x01", "bogus type")]})
    check(out[0]["name"] == "evil_name_.txt" and out[0]["data"] == b"hello", "attachments: unsafe characters and folders are removed from the name")
    check(out[1]["type"] == "application/octet-stream", "attachments: an invalid type becomes octet-stream")
    check(server.files_of({}) == [], "attachments: none is fine")
    check(raises(lambda: server.files_of({"attachments": [f() for _ in range(31)]}), "at most"), "attachments: more than 30 files is refused")
    check(raises(lambda: server.files_of({"attachments": [{"name": "x", "b64": "!!!"}]}), "could not be read"), "attachments: broken base64 is refused")
    big = base64.b64encode(b"\0" * 15_000_001).decode()
    check(raises(lambda: server.files_of({"attachments": [{"name": "big", "type": "a/b", "b64": big}]}), "larger"), "attachments: a file that is too large is refused")
    mid = base64.b64encode(b"\0" * 9_000_000).decode()
    check(raises(lambda: server.files_of({"attachments": [{"name": f"m{i}", "type": "a/b", "b64": mid} for i in range(2)]}), "together"), "attachments: too much together is refused")

    # ----- the finished email -----
    import email as em
    import outgoing
    from email import policy
    P = lambda a, n="": {"addr": a, "name": n}
    png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    html = (f'<p onclick="x()">Hällo <b>there</b></p><script>bad()</script><style>p{{}}</style><iframe src="x"></iframe><img src="{png}" onerror="x()"><a href="javascript:x()">l</a>'
            '<p style="background:url(http://t.example/x)">s</p><div data-orig="1"><blockquote type="cite">old<img src="data:image/gif;base64,R0lG" data-remote="https://t.example/p.gif?a=1&amp;b=2"></blockquote></div>')
    m = outgoing.build(P("me@x.org", "Mé, Too"), [P("bob@x.org", "Bob, Jr")], [P("zoe@x.org", "Zoë")], [P("s1@x.org", "Se Cret"), P("s2@x.org")], "Grüße " * 30, html,
                       [{"name": "résumé.pdf", "type": "application/pdf", "data": b"%PDF" * 9999}, {"name": "m.eml", "type": "message/rfc822", "data": b"a: b\r\n\r\nc"}], in_reply_to="<" + "a" * 100 + "@x>", references="<" + "b" * 100 + "@x> <" + "a" * 100 + "@x>")
    raw, top = m["raw"], m["raw"].split(b"\r\n\r\n")[0].decode("ascii")
    p = em.message_from_bytes(raw, policy=policy.default)
    check(b"\n" not in raw.replace(b"\r\n", b"") and max(map(len, raw.split(b"\r\n"))) < 998 and raw.isascii(), "email: proper line ends, no line too long, plain ASCII")
    check([a.addr_spec for a in p["to"].addresses] == ["bob@x.org"] and p["to"].addresses[0].display_name == "Bob, Jr" and p["cc"].addresses[0].display_name == "Zoë" and p["from"].addresses[0].display_name == "Mé, Too" and p["subject"] == ("Grüße " * 30).strip(), "email: names, subject and special letters arrive as written")
    check(top.count("\r\nBcc: ") == 1 and all(ln[:1] == " " or ":" in ln for ln in top.split("\r\n")) and "\r\nBcc: Se Cret <s1@x.org>,\r\n s2@x.org\r\n" in top, "email: the Bcc line is written so that Betterbird can take it out whole")
    check(top.startswith("Message-ID: " + m["id"] + "\r\n") and "\r\nIn-Reply-To: <aaa" in top and p["references"].count("@x>") == 2, "email: long ids stay on their line")
    page = p.get_body(("html",)).get_content()
    check(not any(x in page for x in ("bad()", "onclick", "onerror", "javascript", "<style", "iframe", "url(", "data-", "data:")) and "<b>there</b>" in page, "email: nothing that runs is sent")
    check("cid:" in page and 'src="https://t.example/p.gif?a=1&amp;b=2"' in page and [x.get_content_type() for x in p.walk() if x.get("Content-ID")] == ["image/png"], "email: your pictures are inside it, the quoted one keeps its address")
    check("> old" in p.get_body(("plain",)).get_content() and [x.get_filename() for x in p.iter_attachments()] == ["résumé.pdf", "m.eml"], "email: plain text twin and attachments")
    check("javascript" not in outgoing.clean(html, hold=True)[0] and 'src="https' not in outgoing.clean(html, hold=True)[0], "editor: a quoted email loads nothing from the internet")
    check(raises(lambda: outgoing.build(P("me@x.org"), [P("b@x.org")], [], [], "s", "x", [{"name": "a", "type": "a/b", "data": b"\0" * 16_000_000}]), "The most that can be sent"), "email: too large is said, not sent")
    check(raises(lambda: outgoing.build(P("me@x.org"), [P("b@x.org")], [], [], "s", "x" * 2_100_000), "too long"), "email: a text that is too long is refused, not cut")
    plain = em.message_from_bytes(outgoing.build(P("me@x.org"), [], [], [P("b@x.org")], "a\r\nBcc: thief@evil.example", "<p>a</p><p>b</p>", plain=True)["raw"], policy=policy.default)
    check(plain.get_content_type() == "text/plain" and plain.get_content().split() == ["a", "b"] and [a.addr_spec for a in plain["bcc"].addresses] == ["b@x.org"] and "thief" in plain["subject"], "email: plain text only; a line break in the subject cannot add a recipient")

    # ----- what a reply starts with -----
    row = {"from_addr": "ann@x.org", "from_name": "Ann", "subject": "Re: Hi", "ts": 1766300000, "folder": "inbox"}
    src = (b"From: Ann <ann@x.org>\r\nTo: Me <me@x.org>, =?utf-8?q?Doe=2C_evil=40e=2Eexample?= <jo@x.org>\r\nCc: kim@x.org, me2@x.org\r\nReply-To: list@x.org\r\nMessage-ID: <m1@x.org>\r\nReferences: <m0@x.org>\r\n"
           b"Subject: Re: Hi\r\nContent-Type: text/html\r\n\r\n<p>Body</p><img src=http://t.example/a.png>")
    b = outgoing.begin(row, src, "replyAll", {"me@x.org", "me2@x.org"})
    check([x["addr"] for x in b["to"]] == ["list@x.org", "jo@x.org"] and [x["addr"] for x in b["cc"]] == ["kim@x.org"], "reply all: Reply-To first, the others where they were, never you; a name cannot invent a recipient")
    check([x["addr"] for x in outgoing.begin(row, src, "reply", {"me@x.org"})["to"]] == ["list@x.org"] and b["subject"] == "Re: Hi", "reply: to Reply-To, one Re:")
    check([x["addr"] for x in outgoing.begin(row, src, "reply", {"ann@x.org"})["to"]] == ["list@x.org"] and [x["addr"] for x in outgoing.begin(dict(row, folder="sent"), src, "reply", {"ann@x.org"})["to"]] == ["me@x.org", "jo@x.org"], "reply: answering your own sent mail goes to the people you wrote to")
    fw = outgoing.begin(row, src, "forward", {"me@x.org"})
    check(fw["to"] == [] and fw["subject"] == "Fwd: Hi" and "Forwarded Message" in fw["quote"], "forward: to nobody yet, with the original")
    check(outgoing.thread_headers(src, "m1@x.org") == ("<m1@x.org>", "<m0@x.org> <m1@x.org>"), "reply: stays in the conversation")

    reply_checks(work)

    # ----- handing it to Betterbird: sent once or not at all -----
    import hashlib
    import ingest
    import time as _t
    ingest.STATE["last_seen"] = _t.time()
    ingest.STATE["caps_at"] = 0
    q = lambda **k: ingest.request_send(k.get("raw", b"x" * 10), "<i@x>", k.get("sender", "me@x.test"), ["bob@x.test"], [], ["s@x.test"], draft=7)
    ingest.wait_ping(0, "1.14.0", None, ["compose-v5"])   # an older add-on
    check(raises(q, "cannot send yet"), "send: refused while only an old add-on is connected")
    V, IDS = ["send-v1"], [{"email": "Me@X.test", "name": " Me  Too "}, {"email": "me@x.test"}, {"email": "no address"}, "junk", {"email": 'a"<b@x.test'}]
    ingest.wait_ping(0, "1.15.0", None, V, IDS)
    check(ingest.identities() == [{"email": "me@x.test", "name": "Me Too"}], "send: the addresses Betterbird can send from are kept, cleaned")
    check(raises(lambda: q(sender="other@x.test"), "no sender address"), "send: only from an address Betterbird has")
    big = bytes(range(256)) * 30000
    cid = q(raw=big)
    check(ingest.ping(False)["send"] == [] and not ingest.send_claim(cid)["ok"], "send: an add-on that cannot do it is told nothing, and nothing can be claimed before it is fetched")
    got = ingest.wait_ping(0, "1.15.0", None, V)["send"]
    parts = b"".join(base64.b64decode(ingest.send_part(cid, n)["b64"]) for n in range(got[0]["parts"]))
    check(len(got) == 1 and got[0]["to"] == ["bob@x.test"] and got[0]["bcc"] == ["s@x.test"] and parts == big and got[0]["sha256"] == hashlib.sha256(big).hexdigest() and got[0]["size"] == len(big), "send: the add-on gets the whole message, with its fingerprint")
    check(ingest.send_result(cid, True, "Sent.") == 0 and ingest.send_status(cid)["state"] == "delivered", "send: it does not count as sent if the add-on never asked to send it")
    check(ingest.send_claim(cid)["ok"] and not ingest.send_claim(cid)["ok"], "send: permission to send is given exactly once")
    check(not ingest.send_part(cid, 0)["ok"] and ingest.wait_ping(0, "1.15.0", None, V)["send"] == [], "send: after that it is not offered again")
    check(ingest.send_result(cid, True, "Sent.") == 7 and ingest.send_status(cid) == {"state": "done", "message": "Sent."} and ingest.OUT[cid]["raw"] == b"", "send: done, the draft can go, and the app keeps no copy")
    cid = q()
    ingest.OUT[cid]["t"] -= 61
    check(ingest.wait_ping(0, "1.15.0", None, V)["send"] == [] and ingest.send_status(cid)["state"] == "failed" and not ingest.send_claim(cid)["ok"], "send: not picked up within a minute means not sent, also not later")
    cid = q()
    ingest.wait_ping(0, "1.15.0", None, V)
    ingest.send_claim(cid)
    ingest.OUT[cid]["claimed"] -= 181
    check(ingest.send_status(cid)["state"] == "unknown" and "look in Sent" in ingest.send_status(cid)["message"], "send: no answer from Betterbird is called unknown, not failed")
    ingest._sent_at[:] = [_t.time()] * 30
    check(raises(q, "safety limit"), "send: at most 30 in 10 minutes")
    ingest._sent_at.clear()
    ingest.OUT.clear()
    check(raises(lambda: server.send_mail({"from": "me@x.test", "to": "a@x.test"}), "confirmation is missing") and not ingest.OUT, "send: nothing without the confirmation")

    # ----- a sub account (one address of a mailbox) that stays selected -----
    conn = common.connect(check=False)
    for i, (al, cat, sub, risk, ack) in enumerate([("shop@m.test", "Shopping", "Orders", 0, 0), ("shop@m.test", "Shopping", "Returns", 3, 0), ("shop@m.test", None, None, 0, 0), ("main@m.test", "Work", "Email", 2, 0), ("main@m.test", "Shopping", "Orders", 2, 1), (None, "Work", "Email", 1, 0)]):
        conn.execute("INSERT INTO emails(uid, account, src, msgid, folder, ts, alias, category, subcategory, risk_level, risk_ack, risk_types, subject) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (f"al{i}", "proton", "x", f"al{i}@t", "inbox", 10 + i, al, cat, sub, risk, ack, '["bill_due"]' if risk else None, "s"))
    conn.commit()
    server.invalidate()
    pick = lambda **k: server.route("POST", "settings", {}, k, None) and (server.invalidate() or server.state())
    s = pick(profile="proton", alias="Shop@m.test")
    tree = lambda x: {c["category"]: (c["count"], {y["sub"]: y["count"] for y in c["subs"]}) for c in x["categories"]}
    check(s["scope"]["alias"] == "shop@m.test" and tree(s["scope"]) == {"Shopping": (2, {"Orders": 1, "Returns": 1})} and (s["scope"]["total"], s["scope"]["unsorted"], s["scope"]["risk_open"]) == (3, 1, 1), "sub account: categories and counts are its own")
    check(tree(s["accounts"]["proton"])["Shopping"][0] == 3 and s["accounts"]["proton"]["risk_open"] == 3, "sub account: the mailbox keeps its own counts")
    check(server.list_messages({"account": "proton", "alias": "shop@m.test", "category": "Shopping"})["total"] == 2, "sub account: a category lists only its mail")
    r = server.risk_list({"account": "proton", "alias": "shop@m.test"})
    check(r["total"] == 1 and r["levels"] == {3: 1} and r["types"] == {"bill_due": 1}, "sub account: Urgent and its totals are its own")
    check(server.risk_list({"account": "proton"})["levels"] == {3: 1, 2: 1, 1: 1} and server.risk_list({"account": "gmail"})["levels"] == {}, "Urgent: the totals are for the selected account")
    check(pick(theme="harbor")["scope"]["alias"] == "shop@m.test", "sub account: other settings do not change it")
    check(pick(profile="proton")["scope"] is None and pick(profile="", alias="shop@m.test")["scope"] is None and pick(profile="proton", alias="gone@m.test")["scope"] is None, "sub account: choosing a mailbox shows all of it; an address without mail is not kept")
    conn.execute("DELETE FROM emails WHERE uid LIKE 'al%'")
    conn.commit()
    conn.close()
    server.invalidate()

    # ----- one-time links for extra windows (the fake Betterbird) -----
    import auth
    k1 = auth.new_extra_key()
    check(not auth.check_extra("nope") and not auth.check_extra(""), "extra link: a wrong or empty key is refused")
    check(auth.check_extra(k1), "extra link: a key made by a signed-in session works once")
    check(not auth.check_extra(k1), "extra link: the same key a second time is refused")
    k2 = auth.new_extra_key(ttl=-1)
    check(not auth.check_extra(k2), "extra link: an expired key is refused")
    check(not auth.check_launch(auth.new_extra_key()), "extra link: it is not the app's own launch key")

    # ----- the menu setting -----
    check(common.DEFAULT_SETTINGS["menu"] == {"placement": {}, "order": [], "hidden_cats": []}, "menu: nothing is customised by default")

    # ----- conversation keys for mail imported before they existed -----
    conn = common.connect(check=False)
    mails = work / "mails"
    mails.mkdir()
    rows = [("root@t.test", "Message-ID: <root@t.test>\r\nSubject: Hi\r\n\r\nx"),
            ("r1@t.test", "Message-ID: <r1@t.test>\r\nIn-Reply-To: <root@t.test>\r\nReferences: <root@t.test>\r\nSubject: Re: Hi\r\n\r\ny"),
            ("alone@t.test", "Message-ID: <alone@t.test>\r\nSubject: Other\r\n\r\nz")]
    for i, (mid, text) in enumerate(rows):
        p = mails / f"{i}.eml"
        p.write_bytes(text.encode())
        conn.execute("INSERT INTO emails(uid, account, src, msgid, folder, ts) VALUES (?,?,?,?,?,?)", (f"u{i}", "demo", str(p), mid, "inbox", 1000 + i))
    conn.execute("INSERT INTO emails(uid, account, src, msgid, folder, ts) VALUES ('gone', 'demo', ?, 'gone@t.test', 'inbox', 1)", (str(mails / "missing.eml"),))
    conn.commit()
    done, failed = threads.backfill_some(100)
    got = {r["msgid"]: r["thread"] for r in conn.execute("SELECT msgid, thread FROM emails")}
    check(done == 3 and len(failed) == 1, f"backfill: reads what it can ({done} done, {len(failed)} unreadable)")
    check(got["root@t.test"] == got["r1@t.test"] == "root@t.test" and got["alone@t.test"] == "alone@t.test", "backfill: a reply joins its conversation")
    check(got["gone@t.test"] is None, "backfill: an unreadable file is left for next time")
    done2, failed2 = threads.backfill_some(100, tuple(failed))
    check(done2 == 0 and not failed2, "backfill: nothing is redone")
    conn.close()

    # ----- updates from GitHub: the right release for each edition, and only an installer that matches its checksum -----
    import hashlib
    import updater
    rel = lambda tag, names, pre=False: {"tag_name": tag, "prerelease": pre, "html_url": "u", "body": "", "assets": [{"name": n, "browser_download_url": "https://x/" + n, "size": 5} for n in names]}
    rs = [rel("test-v2026.12.22.1", ["EmailSorter-Setup-2026.12.22.1-Test.exe", "SHA256SUMS.txt"], True),
          rel("v2099.1.1.9", ["EmailSorter-Setup-2099.1.1.9.exe", "SHA256SUMS.txt"]),
          rel("v2099.1.1.10", ["EmailSorter-Setup-2099.1.1.10.exe", "SHA256SUMS.txt"]),
          rel("v2026.12.21.01", []), rel("v2026.12.20.5", ["EmailSorter-Setup-2026.12.20.5.exe", "SHA256SUMS.txt"])]
    p = updater.pick(rs, False, "2026.12.21.7")
    check(p and p["version"] == "2099.1.1.10" and p["setup"]["name"] == "EmailSorter-Setup-2099.1.1.10.exe", "update: the newest normal release is offered (10 is newer than 9)")
    check(updater.pick(rs, True, "2026.12.21.7")["setup"]["name"].endswith("-Test.exe"), "update: the test edition only follows test releases")
    check(updater.pick(rs, False, "2099.1.1.10") is None, "update: nothing is offered when you have the newest")
    good = b"installer bytes"
    sums = (hashlib.sha256(good).hexdigest() + "  EmailSorter-Setup-2099.1.1.10.exe\n").encode()
    calls = {"setup": good}
    updater._releases = lambda: rs
    updater.installed_with_setup = lambda root=None: True
    updater.test_edition = lambda root=None: False
    updater._get = lambda url, limit=0, timeout=0, on_part=None: sums if url.endswith("SHA256SUMS.txt") else calls["setup"]
    started = []
    class Setup:
        returncode = None

        def poll(self):
            return self.returncode
    updater.subprocess.Popen = lambda *a, **k: started.append(a[0]) or Setup()
    import threading
    import time
    real_sleep = time.sleep
    updater.time.sleep = lambda s: None
    calls["setup"] = b"tampered"
    check(raises(lambda: updater.download_and_run("2099.1.1.10"), "does not match") and not started, "update: an installer that does not match the checksum is never started")
    calls["setup"] = good
    check(raises(lambda: updater.download_and_run("2099.1.1.9"), "no longer offered") and not started, "update: only the version you were shown is installed")
    # the page: one press, then progress until it is done or failed
    closed, slow = [], threading.Event()
    real_get = updater._get
    def slow_get(url, limit=0, timeout=0, on_part=None):
        if on_part:
            on_part(3)
            slow.wait(5)
        return real_get(url)
    updater._get = slow_get
    updater.start("2099.1.1.10", lambda: closed.append(1))
    for _ in range(500):
        if updater.progress()["state"] == "downloading" and updater.progress()["done"]:
            break
        real_sleep(0.01)
    p = updater.start("2099.1.1.10", lambda: closed.append(2))
    check(p["state"] == "downloading" and p["done"] == 3 and p["total"] == 5 and not started, "update: a second press starts nothing, it shows how far the first one is")
    slow.set()
    for _ in range(500):
        if closed:
            break
        real_sleep(0.01)
    check(closed == [1] and len(started) == 1 and updater.progress()["state"] == "closing", "update: one installer is started, then the app closes once")
    updater._progress.update(state="idle")
    calls["setup"] = b"tampered"
    updater.start("2099.1.1.10", lambda: closed.append(3))
    for _ in range(500):
        if updater.progress()["state"] == "failed":
            break
        real_sleep(0.01)
    check(updater.progress()["state"] == "failed" and "does not match" in updater.progress()["error"] and closed == [1], "update: a failure is shown, the app stays open and you can try again")
    calls["setup"], updater._get = good, real_get
    started.clear()
    r = updater.download_and_run("2099.1.1.10")
    check(started and "/UPDATE=1" in started[0] and r["version"] == "2099.1.1.10", "update: a matching installer is started in update mode")

    # ----- installing a newer zip over an installed copy keeps your data and own rules -----
    import install
    dst = work / "installed"
    install.copy_app(dst)
    (dst / "config" / "rules_user.json").write_text('{"rules": [{"mine": 1}]}')
    (dst / "data").mkdir(exist_ok=True)
    (dst / "data" / "sorter.db").write_text("my mail")
    (dst / "config" / "settings.json").write_text("{}")
    install.copy_app(dst, update=True)
    check("mine" in (dst / "config" / "rules_user.json").read_text() and (dst / "data" / "sorter.db").read_text() == "my mail", "zip update: your rules and data are kept")
    check((dst / "server.py").exists() and (dst / "VERSION").read_text() == (app / "VERSION").read_text(), "zip update: the program files are replaced")

    shutil.rmtree(work, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} check(s) failed")
        sys.exit(1)
    print("\nunit checks: all good")


if __name__ == "__main__":
    main()
