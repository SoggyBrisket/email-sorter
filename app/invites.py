"""Meeting invitations in emails (iCalendar, RFC 5545 and 5546): reading them, putting them into the app's calendar, and the answer to them.

Nothing here happens by itself. Opening an email only reads its invitation; the calendar changes when you press a button on it, and an answer is an
ordinary email that goes through the write window and "Send this?". Invitations come from strangers too: every text is treated as plain text, the
sizes and loops have limits, and what an answer contains is written here and not copied from the invitation.

Times are turned into this computer's local time with the time zone rules that the invitation itself carries (VTIMEZONE), because Python has no list
of time zones on Windows. If a time zone cannot be worked out, the invitation is shown but cannot be added: a meeting at a wrong time is worse than none.
"""
import bisect
import calendar as months
import hashlib
import re
import time
from datetime import datetime, timedelta, timezone

import agenda
from aliases import mailbox
from mailparse import parse_bytes

MAX_ICS = 1_000_000          # bytes of one calendar file
MAX_EVENTS, MAX_ITEMS = 500, 10
AHEAD, BACK = timedelta(days=3 * 366), timedelta(days=60)   # of a repeating meeting, these dates go into the calendar
ANSWERS = {"accepted": "ACCEPTED", "tentative": "TENTATIVE", "declined": "DECLINED"}
ADDR = re.compile(r"[^\s@<>\",;:\\()\[\]]+@[^\s@<>\",;:\\()\[\]]+\.[^\s@<>\",;:\\()\[\]]+\Z")
DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


class Unclear(ValueError):
    """The time or the repeat rule cannot be worked out. The words are for the person."""


# ---------- the file format ----------

def _prop(line):
    """NAME;PARAM="x":value -> (name, {param: x}, value), or None."""
    quoted = False
    for i, c in enumerate(line[:4000]):
        if c == '"':
            quoted = not quoted
        elif c == ":" and not quoted:
            head = line[:i]
            params = {k.upper(): v.replace('"', "") for k, v in re.findall(r';([A-Za-z0-9-]+)=((?:"[^"]*"|[^";])*)', head)}
            return head.split(";")[0].strip().upper(), params, line[i + 1:]
    return None


def _components(text):
    """The outermost components, each {"name", "props": [(name, params, value)], "subs": [...]}."""
    root = {"name": "", "props": [], "subs": []}
    stack = [root]
    text = re.sub(r"\n[ \t]", "", text.replace("\r\n", "\n").replace("\r", "\n"))
    for line in text.split("\n"):
        p = _prop(line)
        if not p:
            continue
        name, _, value = p
        if name == "BEGIN":
            c = {"name": value.strip().upper(), "props": [], "subs": []}
            if len(stack) > 8:
                break
            stack[-1]["subs"].append(c)
            stack.append(c)
        elif name == "END":
            if len(stack) > 1 and stack[-1]["name"] == value.strip().upper():
                stack.pop()
        else:
            stack[-1]["props"].append(p)
    return root["subs"]


def _get(comp, name):
    return next((p for p in comp["props"] if p[0] == name), None)


def _all(comp, name):
    return [p for p in comp["props"] if p[0] == name]


def _words(value, limit=200):
    """An escaped text value -> plain text."""
    out = re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], value[:200_000], flags=re.S)
    return "".join(c for c in out if c.isprintable() or c == "\n").strip()[:limit]


def _line(comp, name, limit=200):
    p = _get(comp, name)
    return " ".join(_words(p[2], limit).split()) if p else ""


# ---------- time zones ----------

def _span(value):
    m = re.fullmatch(r"([+-]?)(\d\d)(\d\d)(\d\d)?", value.strip())
    if not m or int(m[2]) > 23:
        raise Unclear("The time zone of this invitation cannot be read.")
    d = timedelta(hours=int(m[2]), minutes=int(m[3]), seconds=int(m[4] or 0))
    return -d if m[1] == "-" else d


class Zone:
    """The rules of one VTIMEZONE: which offset from UTC applies at a time on the clock there."""

    def __init__(self, comp):
        self.parts, self.cache, self.work = [], {}, 0
        for s in comp["subs"][:200]:
            at, to, before = _get(s, "DTSTART"), _get(s, "TZOFFSETTO"), _get(s, "TZOFFSETFROM")
            if s["name"] not in ("STANDARD", "DAYLIGHT") or not at or not to:
                continue
            rule = _get(s, "RRULE")
            rule = _rule(rule[2]) if rule else None
            if rule and rule["FREQ"] != "YEARLY":
                raise Unclear("The time zone of this invitation cannot be read.")
            to = _span(to[2])
            extra = [_clock(v)[0] for p in _all(s, "RDATE") for v in p[2].split(",")[:300]]
            self.parts.append((_clock(at[2])[0], to, _span(before[2]) if before else to, rule, extra))
        if not self.parts:
            raise Unclear("The time zone of this invitation cannot be read.")

    def _changes(self, year):
        """The changes that can matter in one year, in order: ([time on the clock], [offset from then on])"""
        if year not in self.cache:
            out = []
            for at, to, _, rule, extra in self.parts:
                out += [(x, to) for x in [at, *extra] if x.year <= year]
                if rule and at.year <= year:
                    first = at
                    if not rule["COUNT"] and rule["INTERVAL"] == 1 and at.year < year - 1:
                        try:
                            first = at.replace(year=year - 1)   # Outlook's rules begin in the year 1601: no need to count from there
                            first = first.replace(month=1, day=1) if rule["BYMONTH"] else first
                        except ValueError:   # 29 February
                            first = at.replace(year=year - 1, day=28)
                    last = _until(rule, to)
                    for x in _dates(first, rule, exact=True):
                        if x.year > year or (last and x > last):
                            break
                        self.work += 1
                        if self.work > 50_000:   # no real time zone has that many changes
                            raise Unclear("The time zone of this invitation cannot be read.")
                        out.append((x, to))
            out.sort(key=lambda x: x[0])
            self.cache[year] = ([x for x, _ in out], [to for _, to in out])
        return self.cache[year]

    def offset(self, wall):
        at, to = self._changes(wall.year)
        n = bisect.bisect_right(at, wall)
        return to[n - 1] if n else min(self.parts, key=lambda p: p[0])[2]


class _Known:
    """A time zone the invitation only names, where this computer knows the name."""

    def __init__(self, tz):
        self.tz = tz

    def offset(self, wall):
        return self.tz.utcoffset(wall)


def _zone(name, zones):
    if name in zones:
        z = zones[name]
        if isinstance(z, dict):
            z = zones[name] = Zone(z)
        return z
    if name.upper() in ("UTC", "GMT", "Z", "ETC/UTC", "ETC/GMT"):
        return _Known(timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        if re.fullmatch(r"[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+){0,2}", name):
            return _Known(ZoneInfo(name))
    except Exception:
        pass
    raise Unclear(f"It uses the time zone \"{name[:60]}\", which it does not explain, so the time here cannot be worked out.")


# ---------- dates and times ----------

def _clock(value):
    """20261231T090000Z -> (datetime, is a whole day, is UTC)"""
    m = re.fullmatch(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)?(Z?))?", value.strip())
    try:
        d = datetime(int(m[1]), int(m[2]), int(m[3]), int(m[4] or 0), int(m[5] or 0), min(int(m[6] or 0), 59))
    except (TypeError, ValueError):
        raise Unclear("A date in this invitation cannot be read.")
    return d, m[4] is None, m[7] == "Z"


class When:
    """One moment as the invitation says it: a time on the clock (wall) in a zone, or a whole day, or a time that is the same clock time everywhere."""

    def __init__(self, wall, day=False, zone=None, name=""):
        self.wall, self.day, self.zone, self.name = wall, day, zone, name

    def at(self, wall):
        return When(wall, self.day, self.zone, self.name)

    def utc(self):
        return self.wall - self.zone.offset(self.wall) if self.zone else self.wall

    def local(self):
        """What the clock on this computer shows then."""
        if self.day or not self.zone:
            return self.wall
        try:
            return self.utc().replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        except (OSError, OverflowError, ValueError):
            raise Unclear("A date in this invitation cannot be read.")

    def key(self):
        """The same for the same moment, however it is written. Names one date of a repeating meeting."""
        if self.day:
            return self.wall.strftime("%Y%m%d")
        return self.utc().strftime("%Y%m%dT%H%M%S") + ("Z" if self.zone else "")


def _when(p, zones):
    wall, day, utc = _clock(p[2])
    name = p[1].get("TZID", "")
    if day:
        return When(wall, True)
    if utc:
        return When(wall, False, _Known(timezone.utc), "UTC")
    return When(wall, False, _zone(name, zones), name) if name else When(wall)


def _length(value):
    m = re.fullmatch(r"([+-]?)P(?:(\d{1,4})W)?(?:(\d{1,4})D)?(?:T(?:(\d{1,5})H)?(?:(\d{1,6})M)?(?:(\d{1,7})S)?)?", value.strip().upper())
    if not m or m[1] == "-":
        raise Unclear("How long this meeting takes cannot be read.")
    w, d, h, mi, s = (int(x or 0) for x in m.groups()[1:])
    return timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)


# ---------- repeating ----------

def _rule(text):
    """An RRULE -> its parts. Kinds of repeat that are not handled raise Unclear, so no wrong dates are made up."""
    no = Unclear("It repeats in a way this app cannot work out.")
    r = {k.strip().upper(): v.strip().upper() for k, _, v in (x.partition("=") for x in text.strip().strip(";").split(";"))}
    if r.get("FREQ") not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY") or set(r) - {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYMONTH", "BYSETPOS", "WKST"}:
        raise no

    def nums(name, lo, hi):
        out = [int(x) for x in r[name].split(",")] if r.get(name) else []
        if any(not lo <= abs(x) <= hi for x in out):
            raise no
        return out
    try:
        days = []
        for x in r["BYDAY"].split(",") if r.get("BYDAY") else []:
            m = re.fullmatch(r"([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)", x.strip())
            days.append((int(m[1] or 0), DAYS.index(m[2])))
        out = {"FREQ": r["FREQ"], "INTERVAL": int(r.get("INTERVAL") or 1), "COUNT": int(r.get("COUNT") or 0), "UNTIL": r.get("UNTIL") or "", "BYDAY": days,
               "BYMONTHDAY": nums("BYMONTHDAY", 1, 31), "BYMONTH": nums("BYMONTH", 1, 12), "BYSETPOS": nums("BYSETPOS", 1, 366), "WKST": DAYS.index(r.get("WKST") or "MO")}
    except (ValueError, TypeError):
        raise no
    if not 1 <= out["INTERVAL"] <= 1000 or out["COUNT"] < 0 or any(m < 1 for m in out["BYMONTH"]):
        raise no
    if any(n for n, _ in days) and (out["FREQ"] in ("DAILY", "WEEKLY") or any(abs(n) > 5 for n, _ in days)):
        raise no
    if out["FREQ"] == "YEARLY" and days and not out["BYMONTH"] or out["FREQ"] == "WEEKLY" and out["BYMONTHDAY"]:
        raise no
    return out


def _until(rule, offset):
    """The last moment of a rule, on the clock of a zone that is `offset` from UTC."""
    if not rule["UNTIL"]:
        return None
    d, day, utc = _clock(rule["UNTIL"])
    return d + timedelta(hours=23, minutes=59, seconds=59) if day else d + offset if utc else d


def _in_month(y, m, rule, own_day):
    """The days of one month that a rule names."""
    size = months.monthrange(y, m)[1]
    by_date = {n if n > 0 else size + 1 + n for n in rule["BYMONTHDAY"]}
    if rule["BYDAY"]:
        out = set()
        for n, wd in rule["BYDAY"]:
            all_of = [d for d in range(1, size + 1) if datetime(y, m, d).weekday() == wd]
            out |= set(all_of) if not n else {all_of[n - 1 if n > 0 else n]} if abs(n) <= len(all_of) else set()
        return out & by_date if by_date else out
    return {d for d in (by_date or {own_day}) if 1 <= d <= size}


def _dates(first, rule, exact=False):
    """Every date of a rule from `first` on, in order (UNTIL is the caller's). The first date always counts, also if the rule does not name it (exact: only if it does)."""
    freq, step, given, months_ok = rule["FREQ"], rule["INTERVAL"], 0, set(rule["BYMONTH"])
    week = first - timedelta(days=(first.weekday() - rule["WKST"]) % 7)
    for k in range(40_000):
        n = k * step
        try:
            if freq == "DAILY":
                d = first + timedelta(days=n)
                size = months.monthrange(d.year, d.month)[1]
                ok = (not months_ok or d.month in months_ok) and (not rule["BYDAY"] or d.weekday() in {w for _, w in rule["BYDAY"]}) \
                    and (not rule["BYMONTHDAY"] or d.day in rule["BYMONTHDAY"] or d.day - size - 1 in rule["BYMONTHDAY"])
                got = [d] if ok else []
                year = d.year
            elif freq == "WEEKLY":
                wanted = {w for _, w in rule["BYDAY"]} or {first.weekday()}
                got = [d for d in (week + timedelta(days=7 * n + i) for i in range(7)) if d.weekday() in wanted and (not months_ok or d.month in months_ok)]
                year = (week + timedelta(days=7 * n)).year
            elif freq == "MONTHLY":
                m = first.month - 1 + n
                year, m = first.year + m // 12, m % 12 + 1
                got = [first.replace(year=year, month=m, day=d) for d in sorted(_in_month(year, m, rule, first.day))] if not months_ok or m in months_ok else []
            else:
                year = first.year + n
                which = sorted(months_ok) or (range(1, 13) if rule["BYMONTHDAY"] else [first.month])
                got = [first.replace(year=year, month=m, day=d) for m in which for d in sorted(_in_month(year, m, rule, first.day))]
        except (ValueError, OverflowError):
            return
        if year > 2101:
            return
        if rule["BYSETPOS"]:
            got = sorted({got[p - 1 if p > 0 else p] for p in rule["BYSETPOS"] if abs(p) <= len(got)})
        got = [d for d in got if d >= first]
        if not k and not exact and first not in got:
            got.insert(0, first)
        for d in got:
            yield d
            given += 1
            if given == rule["COUNT"]:
                return


# ---------- reading an email ----------

def _person(p):
    m = re.match(r"\s*mailto:(.*)", p[2], re.I | re.S)
    addr = (m[1] if m else p[1].get("EMAIL", "") or p[2]).strip()
    name = " ".join(_words(p[1].get("CN", ""), 100).split())
    return {"addr": addr if len(addr) <= 200 and addr.isascii() and ADDR.match(addr) else "", "name": "" if name.lower() == addr.lower() else name, "answer": p[1].get("PARTSTAT", "").upper()}


def _event(comp, zones):
    ev = {"comp": comp, "zones": zones, "uid": "".join(c for c in (_get(comp, "UID") or ("", {}, ""))[2].strip() if c.isprintable())[:1000], "title": _line(comp, "SUMMARY") or "(no title)", "problem": "",
          "where": _line(comp, "LOCATION", 400), "cancelled": _line(comp, "STATUS").upper() == "CANCELLED"}
    org = _get(comp, "ORGANIZER")
    ev["organizer"] = _person(org) if org else {"addr": "", "name": "", "answer": ""}
    ev["guests"] = [_person(p) for p in _all(comp, "ATTENDEE")[:1000]]
    seq = _line(comp, "SEQUENCE")
    stamp = _get(comp, "DTSTAMP")
    try:
        ev["key"] = (min(int(seq), 2 ** 40) if seq.isdecimal() else 0, stamp and _clock(stamp[2])[0].strftime("%Y%m%d%H%M%S") or "")
    except Unclear:
        ev["key"] = (0, "")
    ev["start"], ev["length"], ev["rid"], ev["rid_when"] = None, timedelta(0), "", None
    try:
        rid, start, end, dur = (_get(comp, n) for n in ("RECURRENCE-ID", "DTSTART", "DTEND", "DURATION"))
        if rid:
            ev["rid"] = "?" + rid[2][:40]   # until it is understood
            ev["rid_when"] = _when(rid, zones)
            ev["rid"] = ev["rid_when"].key()
            if rid[1].get("RANGE"):
                raise Unclear("It changes one date and all later ones together, which this app cannot work out.")
        if not start:
            raise Unclear("It does not say when it is.")
        s = _when(start, zones)
        e = _when(end, zones) if end else s.at(s.wall + _length(dur[2])) if dur else s.at(s.wall + timedelta(days=1)) if s.day else s
        if _line(comp, "X-MICROSOFT-CDO-ALLDAYEVENT").upper() == "TRUE" and not s.day and not any((s.wall.hour, s.wall.minute, e.wall.hour, e.wall.minute)):
            s, e = When(s.wall, True), When(e.wall, True)   # Outlook writes a whole day as midnight to midnight where the organiser is
        length = e.wall - s.wall if s.day else e.utc() - s.utc()
        if s.day:
            length = max(timedelta(0), length - timedelta(days=1))   # the calendar here names the last day, iCalendar the day after it
        if length < timedelta(0):
            raise Unclear("It ends before it starts.")
        ev.update(start=s, length=length)
    except OverflowError:
        ev["problem"] = "A date in this invitation cannot be read."
    except Unclear as e:
        ev["problem"] = str(e)
    want = ("DTSTART", "DTEND", "DURATION", "RRULE", "RDATE", "EXDATE", "SUMMARY", "LOCATION", "DESCRIPTION", "STATUS", "RECURRENCE-ID")
    ev["sig"] = hashlib.sha256(repr(sorted((n, v) for n, _, v in comp["props"] if n in want)).encode("utf-8", "replace")).hexdigest()[:16]
    return ev


def _files(raw):
    """The calendar files in an email -> [(method, text)]"""
    out = []
    for part in parse_bytes(raw).walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        if ctype not in ("text/calendar", "application/ics") and not str(part.get_filename() or "").lower().endswith(".ics"):
            continue
        data = part.get_payload(decode=True) or b""
        if not data or len(data) > MAX_ICS or len(out) >= MAX_ITEMS:
            continue
        for enc in ("utf-8-sig", part.get_content_charset() or "utf-8", "latin-1"):
            try:
                text = data.decode(enc)
                break
            except (LookupError, UnicodeDecodeError):
                continue
        out.append((str(part.get_param("method") or "").upper(), text))
    return out


def read(raw):
    """-> {"method", "items"}. One item is one meeting: {"uid", "rid", "ev": the event (or one changed date), "others": changed dates of a repeating one}."""
    method, items = "", {}
    for hinted, text in _files(raw):
        for cal in _components(text):
            if cal["name"] != "VCALENDAR":
                continue
            mine = _line(cal, "METHOD").upper() or hinted or "PUBLISH"
            if items and (method != "PUBLISH" or mine != "PUBLISH"):
                continue   # Google puts the same invitation in twice, as text and as a file
            zones = {}
            for c in cal["subs"]:
                p = _get(c, "TZID") if c["name"] == "VTIMEZONE" else None
                if p:
                    zones.setdefault(p[2].strip(), c)
            events = [_event(c, zones) for c in [c for c in cal["subs"] if c["name"] == "VEVENT"][:MAX_EVENTS]]
            if not events:
                continue
            method = mine
            whole = {e["uid"] for e in events if not e["rid"]}
            for e in sorted(events, key=lambda e: e["key"]):      # the newest one counts if a date is there twice
                if not e["rid"]:
                    items.setdefault((e["uid"], ""), {"others": {}}).update(uid=e["uid"], rid="", ev=e)
                elif e["uid"] in whole:
                    items.setdefault((e["uid"], ""), {"others": {}})["others"][e["rid"]] = e
                else:
                    items[(e["uid"], e["rid"])] = {"uid": e["uid"], "rid": e["rid"], "ev": e, "others": {}}
    return {"method": method, "items": list(items.values())}


def _series(item, now=None):
    """The dates of a meeting: ([start here], says how it repeats or None)."""
    ev = item["ev"]
    s, comp = ev["start"], ev["comp"]
    if ev["problem"] or not s:
        raise Unclear(ev["problem"] or "It does not say when it is.")
    rules, extra = _all(comp, "RRULE"), _all(comp, "RDATE")
    if item["rid"] or not (rules or extra):
        return [s.local()], None
    if len(rules) > 1 or _get(comp, "EXRULE"):
        raise Unclear("It repeats in a way this app cannot work out.")
    now = now or datetime.now()
    gone, gone_days = set(item["others"]), {o["rid_when"].wall.strftime("%Y%m%d") for o in item["others"].values() if s.day and o["rid_when"]}
    for p in _all(comp, "EXDATE"):
        for v in p[2].split(",")[:2000]:
            w = _when((p[0], p[1], v), ev["zones"])
            gone.add(w.key())
            if w.day or s.day:   # some programs write one as a day and the other as a time
                gone_days.add(w.wall.strftime("%Y%m%d"))
    found, more, step = {}, False, ""
    if rules:
        rule = _rule(rules[0][2])
        word, n = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}[rule["FREQ"]], rule["INTERVAL"]
        step = f"every {word}" if n == 1 else f"every {n} {word}s"
        if rule["FREQ"] == "WEEKLY" and rule["BYDAY"]:
            step += " on " + ", ".join(months.day_name[d] for d in sorted({d for _, d in rule["BYDAY"]}))
        for d in _dates(s.wall, rule):
            last = _until(rule, s.zone.offset(d) if s.zone else timedelta(0))
            if last and d > last:
                break
            if d > now + AHEAD:
                more = True
                break
            found[s.at(d).key()] = s.at(d)
    else:
        found[s.key()] = s
    for p in extra:
        for v in p[2].split(",")[:2000]:
            if p[1].get("VALUE", "").upper() == "PERIOD" or "/" in v:
                raise Unclear("It repeats in a way this app cannot work out.")
            w = _when((p[0], p[1], v), ev["zones"])
            found[w.key()] = w
    dates = sorted({w.local() for k, w in found.items() if k not in gone and w.wall.strftime("%Y%m%d") not in gone_days})
    total, dates = len(dates), [d for d in dates if d >= now - BACK]
    more = more or len(dates) > agenda.MAX_DATES
    return dates[:agenda.MAX_DATES], {"step": step, "left_out": total - len(dates), "more": more}


def _details(ev):
    """The notes of the calendar entry."""
    p = _get(ev["comp"], "DESCRIPTION")
    text = _words(p[2], 20_000) if p else ""
    if re.search(r"<(br|p|a|b|div|span|ul|li|html)\b", text, re.I):   # Google sends formatted text here
        import outgoing
        text = outgoing.text_of(text)
    link = next((v for v in (_line(ev["comp"], n, 800) for n in ("X-GOOGLE-CONFERENCE", "X-MICROSOFT-SKYPETEAMSMEETINGURL", "URL")) if re.match(r"https?://\S+\Z", v)), "")
    who = ev["organizer"]
    lines = [ev["where"] and "Where: " + ev["where"], link and link not in text and link not in ev["where"] and "Link: " + link,
             who["addr"] and "Organizer: " + (f"{who['name']} <{who['addr']}>" if who["name"] else who["addr"])]
    return "\n".join(x for x in lines if x) + ("\n\n" + text if text else "")


def _entry(item):
    """The calendar entry for a meeting. Raises ValueError with words for the person."""
    ev = item["ev"]
    dates, _ = _series(item)
    if not dates:
        raise Unclear("All its dates are over or were taken out.")
    return agenda.clean({"kind": "event", "title": ev["title"], "notes": _details(ev), "all_day": ev["start"].day, "start": dates[0].strftime(agenda.FMT),
                         "ends": (dates[0] + ev["length"]).strftime(agenda.FMT), "remind": None if ev["start"].day else 10,
                         "dates": ",".join(d.strftime(agenda.FMT) for d in dates) if len(dates) > 1 else ""})


# ---------- what the calendar has of it ----------

def _known(conn, uid):
    """{date of a repeating meeting or "": what is remembered}, with the calendar entry's id if it is still there."""
    return {r["rid"]: dict(r) for r in conn.execute("SELECT i.*, c.id entry, c.start, c.ends, c.all_day, c.dates, c.uid cuid, c.notes FROM invites i LEFT JOIN calendar c ON c.uid = i.cal AND i.cal != '' WHERE i.uid=?", (uid,))}


def _in_series(conn, series, ev):
    """The one date of a repeating entry that a change is about: its start here, if the calendar still shows it."""
    if not series or not series["entry"] or not ev["rid_when"]:
        return ""
    occ = ev["rid_when"].local().strftime(agenda.FMT)
    if occ not in ((series["dates"] or "").split(",") if series["dates"] else [series["start"]]):
        return ""
    r = conn.execute("SELECT skip FROM calendar_marks WHERE uid=? AND occ=?", (series["cuid"], occ)).fetchone()
    return "" if r and r["skip"] else occ


def _later(conn, row, item, read_raw):
    """A newer email about the same meeting: a change or a cancellation you may not have seen."""
    ev, org = item["ev"], item["ev"]["organizer"]["addr"].lower()
    if not org or not row["ts"]:
        return None
    title = "%" + re.sub(r"([\\%_])", r"\\\1", ev["title"]) + "%"
    for r in conn.execute("SELECT * FROM emails WHERE account=? AND has_cal=1 AND id!=? AND ts>=? AND folder NOT IN ('spam','removed','sent','drafts') AND (from_addr IN (?,?) OR subject LIKE ? ESCAPE '\\')"
                          " ORDER BY ts DESC LIMIT 25", (row["account"], row["id"], row["ts"], row["from_addr"], org, title)).fetchall():
        try:
            m = read(read_raw(r))
        except Exception:   # its file may be gone
            continue
        if m["method"] not in ("REQUEST", "CANCEL"):
            continue
        for x in m["items"]:
            if x["uid"] == item["uid"] and x["rid"] in ("", item["rid"]) and x["ev"]["key"] > ev["key"] and x["ev"]["organizer"]["addr"].lower() == org \
                    and (x["ev"]["sig"] != ev["sig"] or m["method"] == "CANCEL"):
                return {"id": r["id"], "cancelled": m["method"] == "CANCEL" or x["ev"]["cancelled"]}
    return None


def _me(ev, mine, prefer=()):
    """Which of your addresses was invited, as the guest list spells it. `mine` = your mailboxes (aliases.mailbox)."""
    invited = [g["addr"] for g in ev["guests"] if mailbox(g["addr"]) in mine]
    return next((a for p in prefer for a in invited if a.lower() == str(p or "").lower()), invited[0] if invited else "")


def show(conn, row, raw, mine, read_raw):
    """Everything the page needs to show the invitations in an email. Changes nothing."""
    m = read(raw)
    mine, out = {mailbox(a) for a in mine}, []
    one = len({i["uid"] for i in m["items"]}) == 1
    for n, item in enumerate(m["items"][:MAX_ITEMS]):
        ev, known = item["ev"], _known(conn, item["uid"])
        org, saved = ev["organizer"], known.get(item["rid"])
        x = {"n": n, "title": ev["title"], "where": ev["where"], "organizer": org, "guests": len(ev["guests"]), "problem": ev["problem"], "one_date": bool(item["rid"]),
             "me": _me(ev, mine, [row["alias"], row["to_addr"]]), "answer": "", "can_add": False, "can_answer": False, "start": "", "newer": None, "repeat": None, "was": ""}
        if ev["start"]:
            try:
                dates, rep = _series(item)
                first = next((d for d in dates if d + ev["length"] >= datetime.now()), dates[-1] if dates else ev["start"].local())
                over = (first + ev["length"] + timedelta(days=1 if ev["start"].day else 0)) < datetime.now()
                x.update(start=first.strftime(agenda.FMT), ends=(first + ev["length"]).strftime(agenda.FMT), all_day=ev["start"].day, over=over)
                if rep:
                    x["repeat"] = dict(rep, count=len(dates), last=dates[-1].strftime(agenda.FMT) if dates else "")
                    if not dates:
                        x["problem"] = "All its dates are over or were taken out."
                elif ev["start"].zone and ev["start"].name != "UTC" and ev["start"].wall != dates[0]:
                    x["there"] = {"start": ev["start"].wall.strftime(agenda.FMT), "zone": ev["start"].name[:60]}
                if not x["problem"]:
                    _entry(item)   # says now what the calendar would not take
            except ValueError as e:
                x["problem"] = str(e)
        whole = known.get("")
        shown = bool(saved and saved["entry"]) or bool(item["rid"] and _in_series(conn, whole, ev))
        x["in_calendar"] = shown
        x["at"] = saved["start"] if saved and saved["entry"] and not saved["dates"] else x["start"]   # where the calendar has it, which can differ from this email
        kind = "cancelled" if m["method"] == "CANCEL" or ev["cancelled"] else {"REPLY": "reply", "COUNTER": "counter", "REQUEST": "invite", "PUBLISH": "event"}.get(m["method"], "other")
        x["kind"] = kind
        own = mailbox(org["addr"]) in mine
        x["own"] = own
        if kind == "reply":
            g = ev["guests"][0] if ev["guests"] else {"addr": "", "name": "", "answer": ""}
            x["from"] = dict(g, answer=g["answer"].lower())
        elif kind == "cancelled":
            x["older"] = bool(saved and saved["entry"] and (saved["seq"], saved["stamp"]) > ev["key"])
        elif kind in ("invite", "event"):
            have = (saved["seq"], saved["stamp"]) if saved and saved["entry"] else None
            x["older"] = bool(have and have > ev["key"] and saved["sig"] != ev["sig"])
            x["changed"] = bool(have and not x["older"] and saved["sig"] != ev["sig"]) or bool(item["rid"] and not have and shown)
            if x["changed"] and have:
                x["was"] = saved["start"]
            if kind == "invite" and not x["older"]:
                x["newer"] = _later(conn, row, item, read_raw)
            usable = not x["older"] and not x["newer"]
            x["can_add"] = usable and not x["problem"] and (not shown or x["changed"])
            x["can_answer"] = kind == "invite" and usable and one and n == 0 and not own and bool(org["addr"] and item["uid"]) and not x.get("over") and not (ev["problem"] and not ev["start"])
            if saved and saved["answer"]:
                x["answer"], x["answer_old"] = saved["answer"], saved["answer_sig"] != ev["sig"]
        if whole and whole["organizer"] and org["addr"] and whole["organizer"] != org["addr"].lower():
            x["other_organizer"] = whole["organizer"]
        out.append(x)
    return {"id": row["id"], "items": out, "more": max(0, len(m["items"]) - MAX_ITEMS)}


# ---------- changing the calendar (only from a button) ----------

def _remember(conn, item_uid, rid, **values):
    conn.execute("INSERT OR IGNORE INTO invites(uid, rid) VALUES (?, ?)", (item_uid, rid))
    conn.execute(f"UPDATE invites SET {', '.join(k + '=?' for k in values)} WHERE uid=? AND rid=?", (*values.values(), item_uid, rid))


def _hide(conn, cuid, occ):
    conn.execute("INSERT OR IGNORE INTO calendar_marks(uid, occ) VALUES (?, ?)", (cuid, occ))
    conn.execute("UPDATE calendar_marks SET skip=1 WHERE uid=? AND occ=?", (cuid, occ))


def _put(conn, item, old):
    """Writes one entry. A change keeps your reminder, and your own notes if you wrote any."""
    ev, row = item["ev"], _entry(item)
    wrote = hashlib.sha256(row["notes"].encode()).hexdigest()[:16]
    if old and old["entry"]:
        now = conn.execute("SELECT remind, notes FROM calendar WHERE id=?", (old["entry"],)).fetchone()
        row["remind"] = now["remind"]
        if now["notes"] and hashlib.sha256(now["notes"].encode()).hexdigest()[:16] != old["wrote"]:
            row["notes"] = (row["notes"][:1900] + "\n\nYour notes before the change:\n" + now["notes"])[:4000]
            wrote = ""
    iid, cuid = agenda.put(conn, row, old["entry"] if old else None)
    _remember(conn, item["uid"], item["rid"], cal=cuid, seq=ev["key"][0], stamp=ev["key"][1], sig=ev["sig"], wrote=wrote, organizer=ev["organizer"]["addr"].lower())
    return iid, row


def _pick(raw, n):
    m = read(raw)
    if not 0 <= int(n) < min(len(m["items"]), MAX_ITEMS):
        raise ValueError("This email has no such invitation.")
    return m, m["items"][int(n)]


def add(conn, raw, n):
    """Puts a meeting (or its change) into the calendar."""
    m, item = _pick(raw, n)
    ev, known = item["ev"], _known(conn, item["uid"])
    old = known.get(item["rid"])
    if m["method"] not in ("REQUEST", "PUBLISH") or ev["cancelled"]:
        raise ValueError("This email does not hold a meeting that can be added.")
    if old and old["entry"] and (old["seq"], old["stamp"]) > ev["key"] and old["sig"] != ev["sig"]:
        raise ValueError("Your calendar has a newer version of this meeting.")
    if item["uid"]:
        hide = _in_series(conn, known.get(""), ev) if item["rid"] else ""
        iid, row = _put(conn, item, old)
        if hide:
            _hide(conn, known[""]["cuid"], hide)
    else:   # without an id nothing can be recognised later
        iid, row = agenda.put(conn, _entry(item))[0], _entry(item)
    if not item["rid"] and item["uid"]:
        cuid = conn.execute("SELECT uid FROM calendar WHERE id=?", (iid,)).fetchone()[0]
        for rid, e in item["others"].items():      # dates of a repeating meeting that differ from the rest
            if e["cancelled"]:
                _drop(conn, known.get(rid))
            elif not e["problem"] and (e["start"].local() + e["length"]) >= datetime.now() - BACK:
                _put(conn, {"uid": item["uid"], "rid": rid, "ev": e, "others": {}}, known.get(rid))
        dates = set((row["dates"] or row["start"]).split(","))
        for rid, k in known.items():               # ones added earlier that this email does not mention: they stay only if the date is still one of the meeting's
            if rid and rid not in item["others"] and k["entry"]:
                occ = _occ(rid)
                if occ in dates:
                    _hide(conn, cuid, occ)
                else:
                    _drop(conn, k)
    return {"entry": iid, "start": row["start"], "remind": row["remind"]}


def _occ(rid):
    """The key of one date -> its start here."""
    d, day, utc = _clock(rid)
    return When(d, day, _Known(timezone.utc) if utc else None).local().strftime(agenda.FMT)


def _drop(conn, k):
    if k and k["entry"]:
        agenda.drop(conn, k["entry"])
        conn.execute("UPDATE invites SET cal='' WHERE uid=? AND rid=?", (k["uid"], k["rid"]))


def remove(conn, raw, n):
    """Takes a meeting out of the calendar; of a repeating one only the date the email is about, if it is about one date."""
    _, item = _pick(raw, n)
    known = _known(conn, item["uid"]) if item["uid"] else {}
    if item["rid"]:
        occ = _in_series(conn, known.get(""), item["ev"])
        if occ:
            _hide(conn, known[""]["cuid"], occ)
        _drop(conn, known.get(item["rid"]))
    else:
        for k in known.values():
            _drop(conn, k)
    return {"ok": True}


# ---------- the answer ----------

def _esc(text):
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line):
    out, cur = [], b""
    for c in line:
        b = c.encode("utf-8", "replace")
        if len(cur) + len(b) > 73:
            out.append(cur)
            cur = b" "
        cur += b
    return b"\r\n".join([*out, cur]) + b"\r\n"


def _stamp(name, w):
    if w.day:
        return f"{name};VALUE=DATE:{w.wall:%Y%m%d}"
    return f"{name}:{w.utc():%Y%m%dT%H%M%S}{'Z' if w.zone else ''}"


def reply(raw, answer, sender, name, mine, prefer=()):
    """The calendar part of an answer -> {"ics": bytes, "to": the organizer, "done": what to remember once it was sent}."""
    if answer not in ANSWERS:
        raise ValueError("Unknown answer.")
    m = read(raw)
    items = m["items"]
    if m["method"] != "REQUEST" or not items or not items[0]["uid"] or len({i["uid"] for i in items}) != 1:
        raise ValueError("This email holds no invitation that can be answered.")
    to = items[0]["ev"]["organizer"]["addr"]
    if not to:
        raise ValueError("The invitation does not say who organizes the meeting, so it cannot be answered.")
    mine = {mailbox(a) for a in mine}
    if mailbox(to) in mine:
        raise ValueError("You organize this meeting yourself.")
    lines = ["BEGIN:VCALENDAR", "PRODID:-//Email Sorter//Calendar//EN", "VERSION:2.0", "CALSCALE:GREGORIAN", "METHOD:REPLY"]
    for i in items:
        ev = i["ev"]
        me = _me(ev, mine, [sender, *prefer]) or sender
        cn = re.sub(r'["\x00-\x1f\x7f]', "", name or "").strip()
        lines += ["BEGIN:VEVENT", "UID:" + i["uid"], f"SEQUENCE:{ev['key'][0]}", "DTSTAMP:" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), "ORGANIZER:mailto:" + to,
                  f"ATTENDEE;PARTSTAT={ANSWERS[answer]}" + (f';CN="{cn}"' if cn else "") + (f';SENT-BY="mailto:{sender}"' if me.lower() != sender.lower() else "") + ":mailto:" + me]
        if i["rid"]:
            if not ev["rid_when"]:
                raise ValueError("The date this invitation is about cannot be read, so it cannot be answered here.")
            lines.append(_stamp("RECURRENCE-ID", ev["rid_when"]))
        if ev["start"]:
            s = ev["start"]
            end = s.at(s.wall + ev["length"] + timedelta(days=1)) if s.day else When(s.utc() + ev["length"], False, _Known(timezone.utc) if s.zone else None)
            lines += [_stamp("DTSTART", s), _stamp("DTEND", end)]
        lines += ["SUMMARY:" + _esc(ev["title"]), "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return {"ics": b"".join(_fold(x) for x in lines), "to": to, "done": [(i["uid"], i["rid"], answer, i["ev"]["sig"]) for i in items]}


def answered(conn, done):
    """The answer was sent: remember it, so the email shows it."""
    for uid, rid, answer, sig in done:
        _remember(conn, uid, rid, answer=answer, answer_sig=sig)


# ---------- backups ----------

def restore(src, conn, new):
    """Brings back which calendar entries came from which invitation, for the entries (their uids) that a restore just added."""
    if not src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='invites'").fetchone():
        return
    cols = ("uid", "rid", "cal", "seq", "stamp", "sig", "wrote", "organizer", "answer", "answer_sig")
    for r in src.execute(f"SELECT {', '.join(cols)} FROM invites"):
        if r["cal"] in new and r["uid"]:
            v = [int(r[c] or 0) if c == "seq" else str(r[c] or "")[:1000] for c in cols]
            if v[8] in ("", *ANSWERS):
                conn.execute(f"INSERT OR REPLACE INTO invites({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", v)

