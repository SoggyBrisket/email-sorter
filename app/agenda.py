"""The calendar: events and reminders, kept in the app's own database (so a PIN and backups cover them too).

Times are what the clock on the wall shows ("2026-12-31T09:00"), so 9:00 stays 9:00 when the clocks change.
A repeating item is stored once; its dates are worked out when they are needed. A repeating meeting from an invitation (invites.py) has its
dates written out instead ("dates"), because its rule and time zone can be anything. What you did with one date (done, dismissed, snoozed,
removed) is a row in calendar_marks. (The file is not called calendar.py because Python has a module with that name.)
"""
import calendar as months
import hashlib
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta

import common
import toasts
import vault

REPEATS = ("", "daily", "weekdays", "weekly", "monthly", "yearly")
FMT = "%Y-%m-%dT%H:%M"
COLS = "uid, kind, title, notes, start, ends, all_day, repeat, until, remind, since, dates"
MAX_ITEMS = 5000
MORNING = 9              # an all-day item reminds at 9:00
PER_ITEM, IN_TOTAL, AHEAD = 60, 500, 400 * 86400   # what is handed to Windows in advance
MAX_REMIND = 28 * 1440
MAX_DATES = 1200         # of one repeating meeting from an invitation


# ---------- dates ----------

def _dt(text):
    d = datetime.strptime(str(text or "")[:16], FMT)
    if not 2000 <= d.year <= 2100:
        raise ValueError("Pick a year between 2000 and 2100.")
    return d


def _ts(d):
    return int(d.timestamp())


def _nth(first, repeat, n):
    """The n-th date of a repeating item. The 31st becomes the last day of a shorter month, so no month is left out."""
    if repeat in ("daily", "weekdays"):
        return first + timedelta(days=n)
    if repeat == "weekly":
        return first + timedelta(days=7 * n)
    m = first.month - 1 + n * (12 if repeat == "yearly" else 1)
    y, m = first.year + m // 12, m % 12 + 1
    return first.replace(year=y, month=m, day=min(first.day, months.monthrange(y, m)[1]))


def starts(item, lo, hi):
    """Every start of this item with lo <= start < hi, in order."""
    first, rep = _dt(item["start"]), item["repeat"]
    if item.get("dates"):
        lo, hi = lo.strftime(FMT + ":%S"), hi.strftime(FMT + ":%S")   # in this form, text sorts like time
        yield from (_dt(d) for d in item["dates"].split(",") if lo <= d + ":00" < hi)
        return
    if not rep:
        if lo <= first < hi:
            yield first
        return
    if item["until"]:
        hi = min(hi, datetime.strptime(item["until"], "%Y-%m-%d") + timedelta(days=1))
    n = 0
    if lo > first:   # jump close to lo instead of counting from the first one
        days = (lo - first).days
        n = max(0, {"weekly": days // 7, "monthly": days // 31, "yearly": days // 366}.get(rep, days) - 1)
    while True:
        d = _nth(first, rep, n)
        if d >= hi:
            return
        if d >= lo and not (rep == "weekdays" and d.weekday() > 4):
            yield d
        n += 1


def _alert(item, start):
    base = start.replace(hour=MORNING, minute=0) if item["all_day"] else start
    return _ts(base - timedelta(minutes=item["remind"]))


# ---------- the items ----------

def clean(b):
    """What the page (or a backup) sends -> a row that is safe to store. Raises ValueError with words for the person."""
    text = lambda v, n: "".join(c for c in str(v or "") if c.isprintable() or c == "\n")[:n].strip()
    kind = "reminder" if b.get("kind") == "reminder" else "event"
    title = " ".join(text(b.get("title"), 200).split())
    if not title:
        raise ValueError("Give it a title.")
    all_day = 1 if b.get("all_day") else 0
    try:
        start = _dt(b.get("start"))
        end = _dt(b.get("ends")) if b.get("ends") and kind == "event" else start
        until = str(b.get("until") or "")
        until = datetime.strptime(until, "%Y-%m-%d").strftime("%Y-%m-%d") if until else ""
    except ValueError as e:
        raise ValueError(str(e) if "Pick a year" in str(e) else "Pick a date and a time.")
    if all_day:
        start, end = start.replace(hour=0, minute=0), end.replace(hour=0, minute=0)
    if end < start:
        raise ValueError("It ends before it starts.")
    if end - start > timedelta(days=366):
        raise ValueError("An event can last a year at most.")
    repeat = str(b.get("repeat") or "")
    if repeat not in REPEATS:
        raise ValueError("Unknown kind of repeat.")
    if not repeat:
        until = ""
    elif until and until < start.strftime("%Y-%m-%d"):
        raise ValueError("It stops repeating before it starts.")
    if repeat == "weekdays" and start.weekday() > 4:
        raise ValueError("It repeats on weekdays, so start it on a weekday.")
    dates = sorted({_dt(d).strftime(FMT) for d in str(b.get("dates") or "").split(",")[:MAX_DATES]}) if b.get("dates") else []
    if dates and (repeat or kind != "event" or dates[0] != start.strftime(FMT)):
        raise ValueError("The dates do not fit together.")
    remind = b.get("remind")
    remind = None if remind is None or remind == "" else int(remind)
    if remind is None and kind == "reminder":
        remind = 0
    if remind is not None and not 0 <= remind <= MAX_REMIND:
        raise ValueError("A reminder can come at most 4 weeks ahead.")
    return {"kind": kind, "title": title, "notes": text(b.get("notes"), 4000), "start": start.strftime(FMT), "ends": end.strftime(FMT),
            "all_day": all_day, "repeat": repeat, "until": until, "remind": remind, "dates": ",".join(dates) if len(dates) > 1 else ""}


def _load(conn):
    items = [dict(r) for r in conn.execute(f"SELECT id, {COLS} FROM calendar")]
    marks = {(r["uid"], r["occ"]): dict(r) for r in conn.execute("SELECT uid, occ, done, skip, ack, snooze FROM calendar_marks")}
    return items, marks


def _read():
    conn = common.connect(check=False)
    try:
        return _load(conn)
    finally:
        conn.close()


def _row(conn, iid):
    r = conn.execute(f"SELECT id, {COLS} FROM calendar WHERE id=?", (int(iid or 0),)).fetchone()
    if not r:
        raise ValueError("That entry is gone.")
    return dict(r)


def put(conn, row, iid=None):
    """Writes a cleaned row, as a new entry or over an existing one -> (id, uid). The caller commits and calls kick()."""
    row, now = dict(row), int(time.time())
    if iid:
        old = _row(conn, iid)
        if any(old[k] != row[k] for k in ("start", "all_day", "repeat", "remind", "dates")):
            row["since"] = now   # a new time is a new reminder; one that already went off for the old time says nothing about it
            conn.execute("UPDATE calendar_marks SET ack=0, snooze=0 WHERE uid=?", (old["uid"],))
        conn.execute(f"UPDATE calendar SET {', '.join(k + '=?' for k in row)} WHERE id=?", (*row.values(), iid))
        return iid, old["uid"]
    if conn.execute("SELECT COUNT(*) FROM calendar").fetchone()[0] >= MAX_ITEMS:
        raise ValueError(f"The calendar holds {MAX_ITEMS} entries at most. Delete some first.")
    row.update(uid=secrets.token_hex(8), since=now)
    return conn.execute(f"INSERT INTO calendar({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values())).lastrowid, row["uid"]


def save(b):
    row = clean(dict(b, dates=""))
    conn = common.connect(check=False)
    try:
        iid = int(b.get("id") or 0)
        old = _row(conn, iid) if iid else {}
        if old.get("dates"):   # a repeating meeting from an invitation: its dates are the organizer's, the rest is yours
            row.update({k: old[k] for k in ("kind", "start", "ends", "all_day", "repeat", "until", "dates")})
        iid, _ = put(conn, row, iid)
        conn.commit()
    finally:
        conn.close()
    kick()
    return {"id": iid}


def drop(conn, iid):
    r = _row(conn, iid)
    conn.execute("DELETE FROM calendar WHERE id=?", (r["id"],))
    conn.execute("DELETE FROM calendar_marks WHERE uid=?", (r["uid"],))


def delete(iid):
    conn = common.connect(check=False)
    try:
        drop(conn, iid)
        conn.commit()
    finally:
        conn.close()
    kick()
    return {"ok": True}


def mark(iid, occ, action, minutes=10):
    """What you did with one date of an item: done, undone, dismiss, snooze or skip (remove this date only)."""
    sets = {"done": {"done": 1, "ack": 1}, "undone": {"done": 0}, "dismiss": {"ack": 1, "snooze": 0}, "skip": {"skip": 1},
            "snooze": {"ack": 0, "snooze": int(time.time()) + 60 * max(1, min(int(minutes or 10), 14 * 1440))}}.get(action)
    if sets is None:
        raise ValueError("Unknown action.")
    conn = common.connect(check=False)
    try:
        r, d = _row(conn, iid), _dt(occ)
        if d not in starts(r, d, d + timedelta(minutes=1)):
            raise ValueError("That entry has another time now.")
        occ = d.strftime(FMT)
        conn.execute("INSERT OR IGNORE INTO calendar_marks(uid, occ) VALUES (?, ?)", (r["uid"], occ))
        conn.execute(f"UPDATE calendar_marks SET {', '.join(k + '=?' for k in sets)} WHERE uid=? AND occ=?", (*sets.values(), r["uid"], occ))
        conn.commit()
    finally:
        conn.close()
    kick()
    return {"ok": True}


def _out(item, d, m):
    ends = d + (_dt(item["ends"]) - _dt(item["start"]))
    return dict({k: item[k] for k in ("id", "kind", "title", "notes", "all_day", "repeat", "until", "remind")}, occ=d.strftime(FMT), ends=ends.strftime(FMT),
                first=item["start"], first_end=item["ends"], dates=item["dates"].count(",") + 1 if item.get("dates") else 0, done=bool(m.get("done")))


def listing(first_day, last_day):
    """Everything that touches the days first_day..last_day (both included)."""
    try:
        lo, hi = _dt(f"{first_day}T00:00"), _dt(f"{last_day}T00:00") + timedelta(days=1)
    except ValueError:
        raise ValueError("Unknown dates.")
    if not timedelta(0) < hi - lo <= timedelta(days=400):
        raise ValueError("Ask for at most a year.")
    items, marks = _read()
    out = []
    for it in items:
        length = _dt(it["ends"]) - _dt(it["start"])
        for d in starts(it, lo - length, hi):
            m = marks.get((it["uid"], d.strftime(FMT)), {})
            if m.get("skip") or (d + length <= lo and d < lo and not (it["all_day"] and d + length == lo)):
                continue
            out.append(_out(it, d, m))
    out.sort(key=lambda x: (x["occ"][:10], not x["all_day"], x["occ"], x["title"].lower()))
    return {"items": out, "notify": status()}


# ---------- what is due, and what comes next ----------

_LOOK_BACK = {"daily": 2, "weekdays": 4, "weekly": 8, "monthly": 32, "yearly": 367}


def _due_of(it, marks, now):
    """The newest date of this item whose reminder time has come, unless you dealt with it. Earlier ones of a repeating item are not piled up."""
    lead = timedelta(minutes=it["remind"])
    hi = datetime.fromtimestamp(now) + lead + timedelta(days=1)
    if it["until"]:   # it has stopped repeating: its last date still counts
        hi = min(hi, datetime.strptime(it["until"], "%Y-%m-%d") + timedelta(days=2))
    lo = hi - timedelta(days=_LOOK_BACK[it["repeat"]] + 2) if it["repeat"] else datetime(2000, 1, 1)
    last = None
    for d in starts(it, lo, hi):
        m = marks.get((it["uid"], d.strftime(FMT)), {})
        if not m.get("skip") and _alert(it, d) <= now:
            last = (d, m)
    if not last:
        return None
    d, m = last
    # Entered after its reminder time had passed: remind at once if it has not begun yet, and not at all if it is history.
    begins = _ts(d + timedelta(days=1)) if it["all_day"] else _ts(d)
    if m.get("ack") or m.get("done") or (_alert(it, d) < it["since"] and begins < it["since"]):
        return None
    return d, m


def compute(now, items, marks):
    """-> (due now, [(when, item, date)] still to come)"""
    due, plan = [], []
    here = datetime.fromtimestamp(now)
    for it in items:
        if it["remind"] is None:
            continue
        hit = _due_of(it, marks, now)
        if hit and (hit[1].get("snooze") or 0) > now:
            plan.append((hit[1]["snooze"], it, hit[0]))
        elif hit:
            due.append((it, *hit))
        n = 0
        for d in starts(it, here - timedelta(days=1), here + timedelta(seconds=AHEAD)):
            at, m = _alert(it, d), marks.get((it["uid"], d.strftime(FMT)), {})
            if at <= now or m.get("skip") or m.get("done") or m.get("ack"):
                continue
            plan.append((at, it, d))
            n += 1
            if n >= PER_ITEM:
                break
    plan.sort(key=lambda p: (p[0], p[1]["id"]))
    return due, plan


_cache = {"key": None, "until": 0, "v": []}
_version = {"n": 0}


def due():
    """The reminders to show in the app now. Part of the state the page asks for every few seconds, so it is only worked out when something can have changed."""
    now, key = time.time(), (_version["n"], str(common.db_path()))
    if _cache["key"] != key or not _cache["until"] - 3600 <= now < _cache["until"]:   # the first test also notices a clock that was set back
        items, marks = _read()
        hits, plan = compute(int(now), items, marks)
        v = sorted((_out(it, d, m) for it, d, m in hits), key=lambda x: x["occ"])
        _cache.update(key=key, v=v, until=min(plan[0][0] if plan else now + 3600, now + 3600))
    return _cache["v"]


# ---------- handing reminders to Windows ----------

STATE = {"error": "", "setting": "", "held": 0, "synced": 0}
_wake, _started, _busy = threading.Event(), [], threading.Lock()


def status():
    """For the page: do reminders reach you when the app is closed? If not, why not."""
    off = ""
    if toasts.available():
        import winapi
        off = toasts.turned_off(winapi.APP_ID) or {"DisabledForUser": "user", "DisabledForApplication": "app", "DisabledByGroupPolicy": "policy"}.get(STATE["setting"], "")
    return {"windows": toasts.available(), "off": off, "error": STATE["error"]}


def _tag(at, it, d, private):
    words = "" if private else it["title"] + "\n" + it["notes"][:120]
    return hashlib.sha256(f"{it['uid']}|{d.strftime(FMT)}|{at}|{it['all_day']}|{words}".encode("utf-8")).hexdigest()[:16]


def toast_plan(now, items, marks, private):
    """What Windows should hold: (reminders to come, tags of ones already shown that you may have snoozed there).
    With a PIN set the text would leave the encrypted store, so Windows then only gets a neutral sentence."""
    hits, plan = compute(now, items, marks)
    add = []
    for at, it, d in plan[:IN_TOTAL]:
        r = {"tag": _tag(at, it, d, private), "at": at}
        if private:
            r.update(title="You have a reminder", text="Open Email Sorter to see it.")
        else:
            r.update(title=it["title"], text=" ".join(it["notes"].split())[:120], start=_ts(d), all_day=bool(it["all_day"]))
        add.append(r)
    return add, [_tag(at, it, d, private) for it, d, m in hits for at in {_alert(it, d), m.get("snooze") or 0}]


def sync_now():
    if not toasts.available() or (vault.enabled() and not vault.unlocked()):
        return
    with _busy:
        _wake.clear()
        try:
            add, keep = toast_plan(int(time.time()), *_read(), vault.enabled())
            if not add and not keep and not common.kv_get("calendar:in_windows"):
                return   # an empty calendar, and Windows holds nothing of ours: leave it alone
            common.kv_set("calendar:in_windows", True)
            r = toasts.sync(add, keep)
            if not r["tags"]:
                common.kv_set("calendar:in_windows", False)
            STATE.update(setting=r["setting"], held=len(r["tags"] or []), synced=int(time.time()),
                         error=f"Windows refused {r['failed']} reminder(s): {r['why']}" if r["failed"] else "" if r["setting"] else "Windows does not accept notifications from Email Sorter on this computer.")
        except vault.Locked:
            pass   # locked in between; unlocking calls kick()
        except sqlite3.Error:
            threading.Timer(30, _wake.set).start()
        except Exception as e:
            STATE["error"] = str(e)[:300] or type(e).__name__
            print("calendar: reminders could not be handed to Windows:", STATE["error"], flush=True)


def kick():
    """Something changed: work out what is due again, and tell Windows soon."""
    _version["n"] += 1
    _wake.set()


def flush():
    """Before the app closes: do not lose a reminder that was only just entered."""
    if not _started:
        return
    if _busy.acquire(timeout=30):   # one is on its way: let it finish
        _busy.release()
    if _wake.is_set():
        sync_now()


def start():
    """Runs while the app is open. Every six hours it also tops up what Windows holds of repeating items."""
    if _started or not toasts.available():
        return

    def loop():
        while True:
            _wake.wait(6 * 3600)
            time.sleep(0.7)   # several changes in a row make one call
            before = (STATE["error"], STATE["setting"])
            sync_now()
            if (STATE["error"], STATE["setting"]) != before:
                common.notify()
            if vault.enabled() and not vault.unlocked():
                _wake.clear()
    _started.append(True)
    threading.Thread(target=loop, daemon=True, name="calendar-reminders").start()


# ---------- backups ----------

def restore(src, conn):
    """Bring back entries from a backup that are not in the calendar now. What is there now is never changed or removed. Returns how many."""
    if not src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='calendar'").fetchone():
        return 0
    have = {r[0] for r in conn.execute("SELECT uid FROM calendar")}
    n = len(have)
    new = set()
    cols = COLS if "dates" in {r[1] for r in src.execute("PRAGMA table_info(calendar)")} else COLS.replace(", dates", "")   # made by an older version
    for r in src.execute(f"SELECT {cols} FROM calendar LIMIT {MAX_ITEMS}"):
        uid = str(r["uid"] or "")
        if uid in have or uid in new or not (len(uid) == 16 and all(c in "0123456789abcdef" for c in uid)) or n + len(new) >= MAX_ITEMS:
            continue
        try:
            row = dict(clean(dict(r)), uid=uid, since=int(r["since"] or 0))
        except (ValueError, TypeError):
            continue
        conn.execute(f"INSERT INTO calendar({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        new.add(uid)
    for r in src.execute("SELECT uid, occ, done, skip, ack, snooze FROM calendar_marks"):
        if r["uid"] in new:
            try:
                conn.execute("INSERT OR IGNORE INTO calendar_marks(uid, occ, done, skip, ack, snooze) VALUES (?,?,?,?,?,?)",
                             (r["uid"], _dt(r["occ"]).strftime(FMT), *(int(r[k] or 0) for k in ("done", "skip", "ack", "snooze"))))
            except (ValueError, TypeError):
                continue
    import invites
    invites.restore(src, conn, new)
    return len(new)
