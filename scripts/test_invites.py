"""Checks for meeting invitations (app/invites.py), run by test_units.py. Every invitation here is made up, in the forms that Google, Outlook and Apple use:
UTC and named time zones, whole days, repeating meetings with changed dates, updates, cancellations, and ones that are broken on purpose.

The times are checked against this computer's own time zone, whatever it is, so the checks mean something on every machine.
"""
import base64
import email
import re
import sqlite3
from datetime import datetime, timedelta, timezone

ME, DANA = "you@example.com", "dana@example.org"
# Outlook names its zones its own way and lets their rules begin in 1601
OUTLOOK_ZONE = """BEGIN:VTIMEZONE
TZID:Pacific Standard Time
BEGIN:STANDARD
DTSTART:16010101T020000
TZOFFSETFROM:-0700
TZOFFSETTO:-0800
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=1SU;BYMONTH=11
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:16010101T020000
TZOFFSETFROM:-0800
TZOFFSETTO:-0700
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=2SU;BYMONTH=3
END:DAYLIGHT
END:VTIMEZONE"""
# Apple lists the old rules too, each with an end
APPLE_ZONE = """BEGIN:VTIMEZONE
TZID:Europe/Berlin
BEGIN:DAYLIGHT
TZOFFSETFROM:+0100
RRULE:FREQ=YEARLY;UNTIL=19950326T010000Z;BYMONTH=3;BYDAY=-1SU
DTSTART:19810329T020000
TZNAME:CEST
TZOFFSETTO:+0200
END:DAYLIGHT
BEGIN:DAYLIGHT
TZOFFSETFROM:+0100
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
DTSTART:19960331T020000
TZOFFSETTO:+0200
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:+0200
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
DTSTART:19961027T030000
TZOFFSETTO:+0100
END:STANDARD
END:VTIMEZONE"""


def event(**k):
    f = dict({"UID": "abc@google.com", "DTSTAMP": "20260101T000000Z", "SEQUENCE": "0", "SUMMARY": "Planning", f"ORGANIZER;CN=Dana Example:mailto:{DANA}": None,
              f"ATTENDEE;PARTSTAT=NEEDS-ACTION;RSVP=TRUE;CN={ME}:mailto:{ME}": None, f"ATTENDEE;PARTSTAT=ACCEPTED:mailto:{DANA}": None})
    f.update({a.replace("_", "-"): v for a, v in k.pop("more", {}).items()})
    f.update({a.replace("_", "-"): v for a, v in k.items()})
    out = []
    for name, v in f.items():
        if v is not False:
            out.append(name if v is None else name + (v if v.startswith(";") else ":" + v))
    return "BEGIN:VEVENT\n" + "\n".join(out) + "\nEND:VEVENT"


def mail(*parts, method="REQUEST", twice=False, sender=DANA, enc="base64", subject="Invitation: Planning"):
    ics = "\r\n".join("\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", *([f"METHOD:{method}"] if method else []), *parts, "END:VCALENDAR", ""]).split("\n"))
    body = base64.encodebytes(ics.encode()).decode() if enc == "base64" else ics
    one = lambda t, extra="": f"--b\r\nContent-Type: {t}\r\nContent-Transfer-Encoding: {enc}\r\n{extra}\r\n{body}\r\n"
    return (f"From: Dana <{sender}>\r\nTo: {ME}\r\nSubject: {subject}\r\nMessage-ID: <i1@example.org>\r\nMIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=b\r\n\r\n"
            "--b\r\nContent-Type: text/plain\r\n\r\nYou are invited.\r\n" + one(f'text/calendar; charset="UTF-8"; method={method or "PUBLISH"}')
            + (one("application/ics; name=invite.ics", 'Content-Disposition: attachment; filename="invite.ics"\r\n') if twice else "") + "--b--\r\n").encode()


def here(text):
    """A UTC time -> what the clock on this computer shows"""
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%dT%H:%M")


def invite_checks(check, raises):
    import agenda
    import common
    import invites
    import mailparse
    import outgoing
    import server
    says = lambda ok, text: check(ok, "invitations: " + text)
    y = datetime.now().year + 1      # always in the future
    conn = common.connect(check=False)
    db = {}

    def show(raw, mid=1, account="p", ts=1000, folder="inbox"):
        """Files the email and says what the page would show."""
        db[mid] = raw
        head = email.message_from_bytes(raw)
        conn.execute("INSERT OR REPLACE INTO emails(id, uid, account, from_addr, subject, ts, folder, has_cal, to_addr) VALUES (?,?,?,?,?,?,?,1,?)",
                     (mid, f"p:{mid}", account, re.search(r"<(.*)>", head["From"])[1], head["Subject"], ts, folder, ME))
        row = conn.execute("SELECT * FROM emails WHERE id=?", (mid,)).fetchone()
        return invites.show(conn, row, raw, {ME}, lambda r: db[r["id"]])["items"]
    entries = lambda: [dict(r) for r in conn.execute("SELECT * FROM calendar ORDER BY start")]
    dates = lambda e: (e["dates"] or e["start"]).split(",")

    def shown(a, b):
        conn.commit()
        return [(x["occ"], x["title"]) for x in agenda.listing(a, b)["items"]]

    def clean():
        for t in ("calendar", "calendar_marks", "invites", "emails"):
            conn.execute(f"DELETE FROM {t}")

    # ----- times -----
    google = mail(event(DTSTART=f"{y}0310T170000Z", DTEND=f"{y}0310T174500Z", LOCATION="Room 2\\, upstairs", DESCRIPTION="Agenda:<br>1. <b>Budget</b><br>2. Plans"), twice=True)
    x = show(google)
    says(len(x) == 1 and x[0]["kind"] == "invite" and x[0]["start"] == here(f"{y}-03-10 17:00") and x[0]["ends"] == here(f"{y}-03-10 17:45"), "Google: a UTC time is shown in local time, and the copy in the attachment is not a second meeting")
    says(x[0]["can_answer"] and x[0]["can_add"] and not x[0]["in_calendar"] and x[0]["me"] == ME and x[0]["organizer"] == {"addr": DANA, "name": "Dana Example", "answer": ""}, "a new one can be answered and added")
    says(entries() == [], "looking at an invitation adds nothing")
    outlook = lambda m, d: mail(OUTLOOK_ZONE, event(UID="040000008200E0@outlook", DTSTART=f";TZID=Pacific Standard Time:{y}{m}{d}T090000", DTEND=f";TZID=Pacific Standard Time:{y}{m}{d}T100000"))
    says(show(outlook("01", "15"))[0]["start"] == here(f"{y}-01-15 17:00") and show(outlook("07", "15"))[0]["start"] == here(f"{y}-07-15 16:00"), "Outlook: its own time zone names, in winter and in summer")
    apple = lambda m: mail(APPLE_ZONE, event(DTSTART=f";TZID=Europe/Berlin:{y}{m}15T090000", DTEND=f";TZID=Europe/Berlin:{y}{m}15T093000"), enc="8bit")
    says(show(apple("01"))[0]["start"] == here(f"{y}-01-15 08:00") and show(apple("07"))[0]["start"] == here(f"{y}-07-15 07:00"), "Apple: a time zone with a history")
    x = show(mail(event(DTSTART=f";TZID=Made Up Time:{y}0115T090000")))[0]
    says("Made Up Time" in x["problem"] and not x["can_add"] and x["start"] == "", "a time zone it cannot work out is said, and the meeting cannot be added at a guessed time")
    x = show(mail(event(DTSTART=f";VALUE=DATE:{y}0501", DTEND=f";VALUE=DATE:{y}0504")))[0]
    says(x["all_day"] and x["start"][:10] == f"{y}-05-01" and x["ends"][:10] == f"{y}-05-03", "a whole-day meeting ends on its last day, not on the day after")
    x = show(mail(OUTLOOK_ZONE, event(DTSTART=f";TZID=Pacific Standard Time:{y}0501T000000", DTEND=f";TZID=Pacific Standard Time:{y}0502T000000", X_MICROSOFT_CDO_ALLDAYEVENT="TRUE")))[0]
    says(x["all_day"] and x["start"][:10] == x["ends"][:10] == f"{y}-05-01", "Outlook: a whole day written as midnight to midnight is that day here too")
    says(show(mail(event(DTSTART=f"{y}0310T170000Z", DTEND=False, DURATION="PT1H30M")))[0]["ends"] == here(f"{y}-03-10 18:30"), "a length instead of an end")
    x = show(mail(event(DTSTART="20200310T170000Z", DTEND="20200310T180000Z")))[0]
    says(x["over"] and not x["can_answer"], "a meeting that is over is not answered any more")

    # ----- adding, changing, cancelling -----
    show(google)
    r = invites.add(conn, google, 0)
    e = entries()
    says(len(e) == 1 and e[0]["title"] == "Planning" and e[0]["remind"] == 10 and e[0]["start"] == here(f"{y}-03-10 17:00") == r["start"], "a click adds it, with a reminder")
    says(e[0]["notes"].startswith("Where: Room 2, upstairs\nOrganizer: Dana Example <dana@example.org>") and "<b>" not in e[0]["notes"] and "1. Budget" in e[0]["notes"], "place, organizer and text are in the notes, without web code")
    x = show(google)[0]
    says(x["in_calendar"] and not x["can_add"] and not x["changed"], "the email then says it is in the calendar")
    invites.add(conn, google, 0)
    says(len(entries()) == 1, "adding it twice makes one entry")
    conn.execute("UPDATE calendar SET remind=30, notes=notes || ' bring cake'")
    moved = mail(event(DTSTART=f"{y}0311T170000Z", DTEND=f"{y}0311T174500Z", SEQUENCE="1", DTSTAMP="20260102T000000Z"), subject="Updated invitation: Planning")
    x = show(google, 1, ts=1000)[0], show(moved, 2, ts=2000)[0], show(google, 1, ts=1000)[0]
    says(x[1]["changed"] and x[1]["can_add"] and x[1]["was"] == here(f"{y}-03-10 17:00"), "a change is recognised and shows the old time")
    says(entries()[0]["start"] == here(f"{y}-03-10 17:00"), "a change does nothing by itself")
    says(x[2]["newer"] == {"id": 2, "cancelled": False} and not x[2]["can_add"] and not x[2]["can_answer"], "the first email points to the later one and cannot be answered any more")
    invites.add(conn, moved, 0)
    e = entries()
    says(len(e) == 1 and e[0]["start"] == here(f"{y}-03-11 17:00") and e[0]["remind"] == 30 and "bring cake" in e[0]["notes"], "changing it keeps your reminder and your notes")
    says(show(google, 1)[0]["older"] and raises(lambda: invites.add(conn, google, 0), "newer version"), "an older email cannot change it back")
    fake = mail(event(DTSTART=f"{y}0312T170000Z", SEQUENCE="9", more={f"ORGANIZER;CN=Dana Example:mailto:{DANA}": False, "ORGANIZER:mailto:mallory@example.net": None}), sender="mallory@example.net")
    x = show(fake, 9, ts=9000)[0]
    says(x["other_organizer"] == DANA, "a change that names another organizer is pointed out")
    says(not show(moved, 2, ts=2000)[0]["newer"], "and does not count as a later version of the real one")
    conn.execute("DELETE FROM emails WHERE id=9")
    cancel = mail(event(DTSTART=f"{y}0311T170000Z", SEQUENCE="2", STATUS="CANCELLED", DTSTAMP="20260103T000000Z"), method="CANCEL", subject="Cancelled event: Planning")
    x = show(cancel, 3, ts=3000)[0]
    says(x["kind"] == "cancelled" and x["in_calendar"] and not x["can_add"] and not x["can_answer"] and len(entries()) == 1, "a cancellation is shown and removes nothing by itself")
    says(show(moved, 2, ts=2000)[0]["newer"] == {"id": 3, "cancelled": True} and raises(lambda: invites.add(conn, cancel, 0), "can be added"), "an earlier email says that a later one cancels it")
    invites.remove(conn, cancel, 0)
    says(entries() == [] and not show(cancel, 3, ts=3000)[0]["in_calendar"], "a click takes it out")

    # ----- repeating -----
    clean()
    weekly = lambda *extra, seq="0", at="090000", **k: mail(OUTLOOK_ZONE, event(DTSTART=f";TZID=Pacific Standard Time:{y}0301T{at}", DTEND=f";TZID=Pacific Standard Time:{y}0301T{at[:2]}3000", SEQUENCE=seq,
                                                            DTSTAMP=f"2026010{int(seq) + 1}T000000Z", RRULE="FREQ=DAILY;COUNT=20", **k), *extra)
    raw = weekly(EXDATE=f";TZID=Pacific Standard Time:{y}0305T090000")
    utc = [here(f"{y}-03-{d:02} {17 if datetime(y, 3, d) < _second_sunday(y) else 16}:00") for d in range(1, 21) if d != 5]
    x = show(raw)[0]
    says(x["repeat"] == {"step": "every day", "left_out": 0, "more": False, "count": 19, "last": utc[-1]}, "a repeating meeting: how often, how many, until when")
    invites.add(conn, raw, 0)
    says(len(entries()) == 1 and dates(entries()[0]) == utc, "every date has the right time here, also when the clocks change there, and the date that was taken out is missing")
    one = event(RECURRENCE_ID=f";TZID=Pacific Standard Time:{y}0303T090000", DTSTART=f";TZID=Pacific Standard Time:{y}0303T140000", DTEND=f";TZID=Pacific Standard Time:{y}0303T150000", SEQUENCE="1", SUMMARY="Planning (later)")
    single = mail(OUTLOOK_ZONE, one)
    x = show(single, 2, ts=2000)[0]
    says(x["one_date"] and x["changed"] and x["can_add"], "a change of one date is recognised")
    invites.add(conn, single, 0)
    got = shown(f"{y}-03-02", f"{y}-03-05")
    says((here(f"{y}-03-03 22:00"), "Planning (later)") in got and here(f"{y}-03-03 17:00") not in [o for o, _ in got] and len([o for o, t in got if t == "Planning"]) >= 2, "it moves that date only")
    off = mail(OUTLOOK_ZONE, event(RECURRENCE_ID=f"{y}0302T170000Z", DTSTART=f"{y}0302T170000Z", SEQUENCE="1", STATUS="CANCELLED"), method="CANCEL")
    says(show(off, 4, ts=2500)[0]["in_calendar"], "one cancelled date is recognised, also when it is written as UTC")
    invites.remove(conn, off, 0)
    says(here(f"{y}-03-02 17:00") not in [o for o, _ in shown(f"{y}-03-01", f"{y}-03-04")] and len(entries()) == 2 and not show(off, 4, ts=2500)[0]["in_calendar"], "and only that date goes")
    later = weekly(one, seq="2", at="100000")
    invites.add(conn, later, 0)
    says(len(entries()) == 2 and here(f"{y}-03-04 18:00") in dates(entries()[0]) + dates(entries()[1]), "a change of the whole series moves every date")
    iid = next(e["id"] for e in entries() if e["dates"])
    conn.commit()
    agenda.save({"id": iid, "kind": "event", "title": "My name for it", "start": f"{y}-01-01T00:00", "remind": 5, "notes": "mine"})
    e = next(e for e in entries() if e["id"] == iid)
    says(e["title"] == "My name for it" and e["remind"] == 5 and e["dates"] and e["start"] == here(f"{y}-03-01 18:00"), "editing a series changes your parts of it, never its dates")
    copy = sqlite3.connect(":memory:")
    copy.row_factory = sqlite3.Row
    conn.commit()
    conn.backup(copy)
    invites.remove(conn, later, 0)
    says(entries() == [], "removing the series removes its changed dates too")
    conn.execute("DELETE FROM invites")
    says(agenda.restore(copy, conn) == 2 and len(entries()) == 2 and show(later, 5, ts=5000)[0]["in_calendar"], "a backup brings the entries back, and the email still knows them")
    clean()
    old = sqlite3.connect(":memory:")
    old.row_factory = sqlite3.Row
    old.executescript("CREATE TABLE calendar(id INTEGER PRIMARY KEY, uid TEXT, kind TEXT, title TEXT, notes TEXT, start TEXT, ends TEXT, all_day INTEGER, repeat TEXT, until TEXT, remind INTEGER, since INTEGER);"
                      "CREATE TABLE calendar_marks(uid TEXT, occ TEXT, done INTEGER, skip INTEGER, ack INTEGER, snooze INTEGER);"
                      "INSERT INTO calendar VALUES (1,'0123456789abcdef','event','old','','2026-01-01T09:00','2026-01-01T10:00',0,'','',NULL,0)")
    says(agenda.restore(old, conn) == 1, "a backup made before invitations existed still restores")
    clean()
    x = show(mail(event(DTSTART=f"{y}0301T090000Z", RRULE="FREQ=WEEKLY")))[0]
    says(x["repeat"]["more"] and 85 < x["repeat"]["count"] < 160, "one without an end gets about three years of dates, and says so")
    for rule in ("FREQ=HOURLY", "FREQ=DAILY;BYHOUR=9,15", "FREQ=YEARLY;BYWEEKNO=20", "FREQ=WEEKLY;BYDAY=1MO", "FREQ=WEEKLY;INTERVAL=0", "nonsense"):
        x = show(mail(event(DTSTART=f"{y}0301T090000Z", RRULE=rule)))[0]
        says("cannot work out" in x["problem"] and not x["can_add"] and x["can_answer"], f"no guessing: {rule}")
    for rule, want in (("FREQ=MONTHLY;BYDAY=-1FR;COUNT=3", [30, 27, 27]), ("FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=1;COUNT=3", [2, 2, 2])):
        first = datetime(2026, 1, want[0], 9)
        says([d.day for d in invites._dates(first, invites._rule(rule))] == want, rule)

    # ----- answering -----
    clean()
    show(google)
    for word, stat in invites.ANSWERS.items():
        a = invites.reply(google, word, ME, "Me; \"Myself\"", {ME})
        ics = a["ics"].decode().replace("\r\n ", "")
        says(a["to"] == DANA and "METHOD:REPLY" in ics and "UID:abc@google.com\r\n" in ics and "SEQUENCE:0\r\n" in ics and f"ATTENDEE;PARTSTAT={stat};CN=\"Me; Myself\":mailto:{ME}\r\n" in ics
             and f"DTSTART:{y}0310T170000Z" in ics and f"DTEND:{y}0310T174500Z" in ics and all(len(x) <= 75 for x in a["ics"].split(b"\r\n")), f"the answer: {word}")
    says(f"RECURRENCE-ID:{y}0303T170000Z" in invites.reply(single, "accepted", ME, "", {ME})["ics"].decode(), "an answer about one date names the date")
    says('SENT-BY="mailto:other@example.com":mailto:' + ME in invites.reply(google, "accepted", "other@example.com", "", {ME, "other@example.com"})["ics"].decode().replace("\r\n ", ""), "sent from another address of yours, it still answers for the one that was invited")
    tagged = mail(event(DTSTART=f"{y}0310T170000Z", more={f"ATTENDEE;PARTSTAT=NEEDS-ACTION;RSVP=TRUE;CN={ME}:mailto:{ME}": False, "ATTENDEE;PARTSTAT=NEEDS-ACTION:mailto:you+work@example.com": None}))
    says("SENT-BY=" in (ics := invites.reply(tagged, "accepted", ME, "", {ME})["ics"].decode().replace("\r\n ", "")) and ":mailto:you+work@example.com\r\n" in ics, "invited with a +tag: it answers for that spelling of your address")
    says(raises(lambda: invites.reply(mail(event(DTSTART=f"{y}0310T170000Z", more={f"ORGANIZER;CN=Dana Example:mailto:{DANA}": False, "ORGANIZER:mailto:you+team@example.com": None})), "accepted", ME, "", {ME}), "yourself"), "a meeting you organize under a +tag is your own")
    trick = mail(event(DTSTART=f"{y}0310T170000Z", SUMMARY="x\\nEND:VEVENT\\nBEGIN:VEVENT", UID="u\rX-EVIL:1"))
    ics = invites.reply(trick, "accepted", ME, 'a"\r\nX-EVIL:1', {ME})["ics"].decode()
    says(ics.count("\r\nBEGIN:VEVENT") == 1 and "\r\nX-EVIL" not in ics, "an invitation cannot put lines of its own into your answer")
    says(raises(lambda: invites.reply(google, "maybe", ME, "", {ME}), "Unknown answer") and raises(lambda: invites.reply(cancel, "accepted", ME, "", {ME}), "no invitation") and raises(lambda: invites.reply(google, "accepted", ME, "", {ME, DANA}), "yourself"),
         "refused: unknown answers, cancelled meetings, your own meetings")
    for who in ("mailto:a@b.co,c@d.co", "mailto:<a@b.co>", "https://example.org", "mailto:a@b.co\\nBcc: x@y.zz"):
        x = mail(event(DTSTART=f"{y}0310T170000Z", more={f"ORGANIZER;CN=Dana Example:mailto:{DANA}": False, "ORGANIZER:" + who: None}))
        says(not show(x)[0]["can_answer"] and raises(lambda x=x: invites.reply(x, "accepted", ME, "", {ME}), "who organizes"), f"an organizer that is not one plain address gets no answer: {who!r}")
    a = invites.reply(google, "accepted", ME, "Me", {ME})
    for plain in (False, True):
        m = outgoing.build({"addr": ME, "name": "Me"}, [{"addr": DANA, "name": ""}], [], [], "Accepted: Planning", "<p>Fine.</p>", plain=plain, answer=a["ics"])
        parts = [p for p in email.message_from_bytes(m["raw"]).walk() if not p.is_multipart()]
        says([p.get_content_type() for p in parts] == ["text/plain", *([] if plain else ["text/html"]), "text/calendar"] and parts[-1].get_param("method") == "REPLY" and parts[-1].get_payload(decode=True) == a["ics"],
             "the finished email carries the answer unchanged" + (", as plain text too" if plain else ""))
    says(mailparse.summarize(mailparse.parse_bytes(m["raw"]))["has_cal"] == 1 and show(m["raw"].replace(b"From: Me", b"From: Me "), 6)[0]["from"]["answer"] == "accepted", "an answer that comes back is shown as one")
    invites.answered(conn, a["done"])
    x = show(google)[0]
    says(x["answer"] == "accepted" and not x["answer_old"] and not x["in_calendar"], "after sending, the email says what you answered")
    says(show(moved, 2, ts=500)[0]["answer_old"], "and that a later change was not covered by it")

    # ----- the Send button -----
    conn.commit()
    keep = server.read_raw, server.ingest.identities, server.ingest.request_send
    calls = []
    server.read_raw, server.ingest.identities = (lambda row: google), (lambda: [{"email": ME, "name": "Me"}])
    server.ingest.request_send = lambda raw, *a, **k: calls.append((raw, k)) or "id"
    try:
        b = {"kind": "reply", "ref_id": 1, "from": ME, "to": [{"addr": DANA}], "subject": "Accepted: Planning", "html": "<p>Yes</p>", "answer": "declined"}
        says(raises(lambda: server.send_mail(b), "confirmation") and not calls, "nothing goes out without the confirmation")
        says(raises(lambda: server.send_mail(dict(b, confirmed=True, to=[{"addr": "else@example.net"}])), "organizer") and not calls, "an answer that would not reach the organizer is refused")
        says(raises(lambda: server.send_mail(dict(b, confirmed=True, kind="new")), "no longer here") and not calls, "nor one without its invitation")
        server.send_mail(dict(b, confirmed=True))
        says(b"text/calendar" in calls[0][0] and show(google)[0]["answer"] == "accepted", "it is queued with the answer, which does not count before it was sent")
        conn.commit()
        calls[0][1]["then"]()
        says(show(google)[0]["answer"] == "declined", "once sent, it counts")
        server.send_mail({"kind": "new", "from": ME, "to": [{"addr": DANA}], "subject": "x", "html": "x", "confirmed": True})
        says(b"text/calendar" not in calls[1][0], "other emails carry no calendar part")
    finally:
        server.read_raw, server.ingest.identities, server.ingest.request_send = keep

    # ----- files and nonsense -----
    x = show(mail(event(DTSTART=f"{y}0310T170000Z"), event(UID="two", SUMMARY="Return flight", DTSTART=f"{y}0320T170000Z"), method=""))
    says([i["title"] for i in x] == ["Planning", "Return flight"] and all(i["kind"] == "event" and i["can_add"] and not i["can_answer"] for i in x), "a calendar file with two entries: each can be added, none answered")
    own = show(mail(event(DTSTART=f"{y}0310T170000Z", more={f"ORGANIZER;CN=Dana Example:mailto:{DANA}": False, f"ORGANIZER:mailto:{ME}": None})))[0]
    says(own["own"] and not own["can_answer"], "your own invitation is not answered")
    for name, bad in (("no date", event()), ("a wrong date", event(DTSTART="20261399T990000Z")), ("the year 1", event(DTSTART="00010101T000000Z")), ("ends before it starts", event(DTSTART=f"{y}0310T170000Z", DTEND=f"{y}0309T170000Z")),
                      ("a change of all later dates", event(DTSTART=f"{y}0310T170000Z", RECURRENCE_ID=f";RANGE=THISANDFUTURE:{y}0310T170000Z")), ("a century long", event(DTSTART=f"{y}0310T170000Z", DTEND="20990309T170000Z"))):
        raw = mail(bad)
        x = show(raw)[0]
        says(x["problem"] and not x["can_add"] and raises(lambda raw=raw: invites.add(conn, raw, 0)), f"broken: {name}")
    says(show(mail("BEGIN:VEVENT\nBEGIN:X\n" * 500)) == [{**i} for i in show(mail("BEGIN:VEVENT\nBEGIN:X\n" * 500))], "broken: never closed")
    says(raises(lambda: invites.add(conn, google, 5), "no such invitation") and raises(lambda: invites.add(conn, google, -1), "no such invitation"), "an entry that is not there")
    slow = [event(UID=f"u{i}", DTSTART=f"{y}0101T090000Z", RRULE="FREQ=DAILY;BYMONTH=2;BYMONTHDAY=31") for i in range(300)]
    t = datetime.now()
    show(mail(*slow))
    rules = "\n".join(["BEGIN:VTIMEZONE\nTZID:Z"] + ["BEGIN:STANDARD\nDTSTART:16010101T000000\nTZOFFSETTO:+0100\nTZOFFSETFROM:+0200\nRRULE:FREQ=YEARLY;COUNT=99999;BYMONTHDAY=1,2,3,4,5,6,7,8,9\nEND:STANDARD"] * 200 + ["END:VTIMEZONE"])
    says(show(mail(rules, event(DTSTART=f";TZID=Z:{y}0101T090000", RRULE="FREQ=DAILY")))[0]["problem"] and datetime.now() - t < timedelta(seconds=15), "invitations made to be slow are stopped")
    clean()
    conn.commit()
    conn.close()


def _second_sunday(y):
    first = datetime(y, 3, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7 + 7)
