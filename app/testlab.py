"""Test lab: a pretend Betterbird mailbox, so the add-on and the app can be tried with no real email.

The browser side (web/testlab_worker.js) plays Betterbird: it gives the real, unmodified add-on a fake `messenger` API and a mailbox
made here. Everything is made up and nothing is sent anywhere. Mail is generated from a seed, so the same message always comes back
the same, and the page can ask for a message's raw text only when the add-on wants it.
"""
import random
import time
from datetime import datetime, timedelta, timezone

import demo

DOMAIN = "lab.example"   # every test address ends with this; "remove test mail" looks for it
ACCOUNTS = [
    {"id": "lab1", "name": "Lab account one", "type": "imap", "email": f"test.one@{DOMAIN}", "share": 0.65},
    {"id": "lab2", "name": "Lab account two", "type": "imap", "email": f"test.two@{DOMAIN}", "share": 0.35},
]
FOLDERS = [("Inbox", "inbox", 80), ("Sent", "sent", 7), ("Junk", "junk", 5), ("Trash", "trash", 5), ("Drafts", "drafts", 3), ("Archives", "archives", 0), ("Receipts", "", 0)]
LAB = {"seed": 1, "now": 0.0, "size": 0, "next": 0}   # next = index of the next message that will "arrive"
_cases = {}


def _setup():
    if not _cases:
        cases = demo.load_cases()
        _cases["cases"], _cases["weights"] = cases, demo.case_weights(cases)


def _base(i):
    """Everything about message number i, the same every time for one seed (before it can turn into a reply)."""
    _setup()
    rnd = random.Random(LAB["seed"] * 1_000_003 + i)
    c = demo.vary(rnd.choices(_cases["cases"], _cases["weights"])[0], rnd)
    acc = rnd.choices(range(len(ACCOUNTS)), [a["share"] for a in ACCOUNTS])[0]
    if i >= LAB["size"]:   # mail that arrives later always lands in the Inbox, newest
        folder = 0
        when = datetime.fromtimestamp(LAB["now"] + (i - LAB["size"]) * 7, timezone.utc)
    else:
        folder = rnd.choices(range(len(FOLDERS)), [f[2] for f in FOLDERS])[0]
        when = datetime.fromtimestamp(LAB["now"], timezone.utc) - timedelta(days=int(rnd.triangular(0, 900, 60)), minutes=rnd.randint(0, 1400))
    read = 1 if (folder != 0 or i < LAB["size"] and rnd.random() < 0.7) else 0
    return c, acc, folder, when, read, rnd


def _pick(i):
    """Like _base, but about 8% of the older messages are your own reply to an earlier inbox message (same conversation)."""
    c, acc, folder, when, read, rnd = _base(i)
    if i >= LAB["size"] or i < 20:
        return c, acc, folder, when, read, rnd, None
    r = random.Random(LAB["seed"] * 7_000_001 + i)
    if r.random() < 0.08:
        for _ in range(6):
            j = r.randrange(max(0, i - 200), i)
            pc, pacc, pfolder, pwhen, _pr, _ = _base(j)
            if pfolder == 0 and not pc.get("u") and "@" in pc["f"]:
                sent = next(k for k, f in enumerate(FOLDERS) if f[1] == "sent")
                return ({**pc, "f": f"Test User <{ACCOUNTS[pacc]['email']}>", "s": "Re: " + pc["s"], "u": False}, pacc, sent,
                        pwhen + timedelta(hours=r.randint(1, 30)), 1, rnd, (j, pc))
    return c, acc, folder, when, read, rnd, None


def message(i, with_raw=False):
    c, acc, folder, when, read, _, parent = _pick(i)
    email = ACCOUNTS[acc]["email"]
    if parent:   # a reply to an earlier message: written to its sender, with the headers that tie it to that conversation
        j, pc = parent
        raw = demo.make_eml(c, when, LAB["seed"] * 1_000_000 + i, random.Random(i), pc["f"].rpartition("<")[2].rstrip(">"), parent=[LAB["seed"] * 1_000_000 + j])
    elif FOLDERS[folder][1] in ("sent", "drafts"):
        c = {**c, "f": f"Test User <{email}>"}
        raw = demo.make_eml(c, when, LAB["seed"] * 1_000_000 + i, random.Random(i), "friend@example.org")
    else:
        raw = demo.make_eml(c, when, LAB["seed"] * 1_000_000 + i, random.Random(i), email)
    head = {"i": i, "a": acc, "f": folder, "ts": int(when.timestamp() * 1000), "read": read, "from": c["f"], "subject": c["s"],
            "mid": f"demo{LAB['seed'] * 1_000_000 + i}@example.test"}
    if with_raw:
        head["raw"] = raw
    return head


def manifest(size=None, reset=False, seed=None):
    if reset or not LAB["size"]:
        LAB.update(seed=int(seed or time.time()) % 100000 or 1, now=time.time(), size=int(size or 1000), next=0)
        LAB["next"] = LAB["size"]
    return {"seed": LAB["seed"], "size": LAB["size"], "next": LAB["next"],
            "accounts": [{k: a[k] for k in ("id", "name", "type", "email")} for a in ACCOUNTS],
            "folders": [{"name": n, "type": t} for n, t, _ in FOLDERS],
            "messages": [message(i) for i in range(LAB["next"])]}


def raw(i):
    return message(i, True)["raw"]


def arrive(count, silent=False):
    """New mail lands in the Inbox. Silent: it arrives while the fake Betterbird is closed (the add-on finds it when it starts)."""
    if not LAB["size"]:
        manifest()
    count = max(1, min(int(count), 200))
    start = LAB["next"]
    LAB["next"] += count
    return {"next": LAB["next"], "messages": [] if silent else [message(i, True) for i in range(start, LAB["next"])]}


def preview(i):
    """What the fake Betterbird shows for message number i: its headers and plain text (the add-on gets the full raw message separately)."""
    import email
    from email import policy
    msg = email.message_from_string(raw(i), policy=policy.default)
    body = msg.get_body(preferencelist=("plain", "html"))
    text = ""
    if body is not None:
        text = body.get_content()
        if body.get_content_type() == "text/html":
            import mailparse
            text = mailparse.strip_html(text)
    return {"i": i, "from": str(msg["From"] or ""), "to": str(msg["To"] or ""), "subject": str(msg["Subject"] or ""), "date": str(msg["Date"] or ""),
            "text": text[:20000]}
