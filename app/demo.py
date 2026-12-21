"""Makes fake mail to try the app with: a Proton-style export (.eml + .metadata.json) and a Gmail Takeout-style .mbox.

Nothing here is real mail. Used for testing and by Settings > "Create demo data".
Usage: python demo.py <output folder> [count]
"""
import json
import random
import zlib
import sys
import time
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# The demo Proton mailbox: one main address and aliases that all deliver to it (one alias per kind of service).
PROTON_MAIN = "alex.demo@proton.me"
PROTON_ALIASES = ["shop.alex@pm.me", "bank.alex@pm.me", "news.alex@pm.me", "travel.alex@pm.me"]


def load_cases():
    return json.loads((ROOT / "tests" / "cases.json").read_text(encoding="utf-8"))


def make_eml(c, when, n, rnd, to="you@example.com", body_extra="", parent=None):
    name, _, addr = c["f"].rpartition("<")
    addr = addr.rstrip(">") if addr else c["f"]
    hdr = [f"From: {c['f']}", f"To: {to}", f"Subject: {c['s']}", f"Date: {format_datetime(when)}",
           f"Message-ID: <demo{n}@example.test>", "MIME-Version: 1.0", "Content-Type: text/html; charset=utf-8"]
    if c.get("u"):
        hdr.append("List-Unsubscribe: <mailto:unsub@example.test>")
        hdr.append("Precedence: bulk")
    if parent is not None:   # a real reply: points at the message it answers (and the start of the conversation)
        chain = parent if isinstance(parent, list) else [parent]
        hdr.append(f"In-Reply-To: <demo{chain[-1]}@example.test>")
        hdr.append("References: " + " ".join(f"<demo{x}@example.test>" for x in chain))
    elif c.get("reply"):
        hdr.append(f"In-Reply-To: <earlier{n}@example.test>")   # answers something that is not in the mailbox, so it joins no other message's conversation
    body = (f"<html><body><h2>{c['s']}</h2><p>Hello, this is a demo message from {addr}.</p><p>{body_extra}</p><p>{c.get('b', '')}</p>"
            f"<p><a href='https://example.test/x'>Open</a></p><img src='https://tracker.example.test/p.gif'></body></html>")
    return "\r\n".join(hdr) + "\r\n\r\n" + body + "\r\n"


# Rough share of a real inbox that each top-level category takes (the rest is mail the rules leave for the AI step).
CATEGORY_SHARE = {"Shopping": 21, "Newsletters": 13, "Marketing": 11, "Finance": 9, "Social": 7, "Accounts": 7, "Work": 4,
                  "Bills": 4, "Travel": 3, "Dev": 3, "Media & Entertainment": 3, "Food & Dining": 3, "Calendar": 2,
                  "Personal": 2, "Junk": 1.5, "Health": 1, "Education": 1, "Causes & Politics": 1, "Government": 0.5,
                  "Home & Auto": 0.5, "Mail System": 0.5, None: 5}


def case_weights(cases):
    """One weight per case: the category's share, split over its cases with a few senders sending most of the mail."""
    groups = {}
    for i, c in enumerate(cases):
        groups.setdefault((c["x"] or "").split("/")[0] or None, []).append(i)
    w = [1.0] * len(cases)
    for cat, idx in groups.items():
        raw = [1 / (k + 1) ** 0.7 for k in range(len(idx))]
        for k, i in enumerate(idx):
            w[i] = CATEGORY_SHARE.get(cat, 1) * raw[k] / sum(raw)
    return w


def vary(c, rnd):
    """Same sender and wording, but a different order number or date so the mailbox is not 200 subjects repeated."""
    if rnd.random() < 0.5 and not any(ch.isdigit() for ch in c["s"]):
        tag = rnd.choice(["#%d", "(Ref %d)", "- %d"]) % rnd.randint(1000, 999999)
        return {**c, "s": f"{c['s']} {tag}"}
    return c


def build(out, count=600, seed=7):
    rnd = random.Random(seed)
    out = Path(out)
    cases = load_cases()
    weights = case_weights(cases)
    now = datetime.now(timezone.utc)
    prot = out / "proton_export" / "mail_demo"
    prot.mkdir(parents=True, exist_ok=True)
    mbox = out / "gmail_takeout" / "Takeout" / "Mail"
    mbox.mkdir(parents=True, exist_ok=True)
    pieces = []
    for n in range(count):
        c = vary(rnd.choices(cases, weights)[0], rnd)
        when = now - timedelta(days=int(rnd.triangular(0, 900, 60)), minutes=rnd.randint(0, 1400))
        pool = [PROTON_MAIN] + PROTON_ALIASES
        to = pool[zlib.crc32(c["f"].encode()) % len(pool)]
        raw = make_eml(c, when, n, rnd, to)
        folder = rnd.choices(["0", "6", "4", "3", "7"], [70, 20, 4, 2, 4])[0]
        if folder == "7":   # sent mail goes out from the alias that was used
            raw = make_eml({**c, "f": f"Alex <{to}>"}, when, n, rnd, "friend@example.org")
        elif n % 3 == 0:    # some messages carry the envelope header that names the alias
            raw = f"X-Original-To: {to}\r\nDelivered-To: {PROTON_MAIN}\r\n" + raw
        (prot / f"msg{n:05d}.eml").write_bytes(raw.encode("utf-8"))
        if folder == "0" and not c.get("u") and not c.get("reply") and rnd.random() < 0.07 and "@" in c["f"]:
            # A short conversation: you answer, and sometimes they answer back. Real In-Reply-To / References headers.
            when2 = when + timedelta(hours=rnd.randint(1, 30))
            ans = {**c, "f": f"Alex <{to}>", "s": "Re: " + c["s"], "u": False}
            r_raw = make_eml(ans, when2, 400000 + n, rnd, c["f"].rpartition("<")[2].rstrip(">"), parent=[n])
            (prot / f"msg{n:05d}r.eml").write_bytes(r_raw.encode("utf-8"))
            (prot / f"msg{n:05d}r.metadata.json").write_text(json.dumps({"Version": 1, "Payload": {"ID": f"id{n}r", "LabelIDs": ["7", "5"], "Unread": 0,
                "Time": int(when2.timestamp()), "Subject": ans["s"], "Sender": {"Name": "", "Address": to}}}), encoding="utf-8")
            if rnd.random() < 0.5:
                when3 = when2 + timedelta(hours=rnd.randint(1, 48))
                back = {**c, "s": "Re: " + c["s"]}
                b_raw = make_eml(back, when3, 500000 + n, rnd, to, parent=[n, 400000 + n])
                (prot / f"msg{n:05d}s.eml").write_bytes(b_raw.encode("utf-8"))
                (prot / f"msg{n:05d}s.metadata.json").write_text(json.dumps({"Version": 1, "Payload": {"ID": f"id{n}s", "LabelIDs": ["0", "5"], "Unread": 1,
                    "Time": int(when3.timestamp()), "Subject": back["s"], "Sender": {"Name": "", "Address": c["f"].rpartition("<")[2].rstrip(">")}}}), encoding="utf-8")
        meta = {"Version": 1, "Payload": {"ID": f"id{n}", "LabelIDs": [folder, "5"], "Unread": rnd.randint(0, 1),
                                          "Time": int(when.timestamp()), "Subject": c["s"],
                                          "Sender": {"Name": "", "Address": c["f"].rpartition("<")[2].rstrip(">")}}}
        (prot / f"msg{n:05d}.metadata.json").write_text(json.dumps(meta), encoding="utf-8")
        labels = ["Inbox"] + ([l for l in (c.get("l") or [])] if isinstance(c.get("l"), list) else [])
        if folder == "4":
            labels = ["Spam"]
        if n < count // 2:   # the Gmail account holds about half as much
            pieces.append(f"From {n}@xxx Mon Jan 01 00:00:00 +0000 2024\r\nX-Gmail-Labels: {','.join(labels)}\r\nX-GM-THRID: {1000 + n}\r\n" + make_eml(c, when, n, rnd))
    # Gmail profile 1 gets mail to alex.demo@gmail.com; a few messages mention the work address
    link_cases = [
        {"f": "Google <no-reply@accounts.google.com>", "s": "Forwarding confirmation: alex.work@gmail.com", "x": None},
        {"f": "Netflix <info@mailer.netflix.com>", "s": "We moved your account", "x": None},
    ]
    pieces = [p.replace("To: you@example.com", "To: alex.demo@gmail.com") for p in pieces]
    for k, c in enumerate(link_cases * 3):
        when = now - timedelta(days=30 + k * 11)
        raw = make_eml(c, when, 9000 + k, rnd, "alex.demo@gmail.com", "Your viewing history now lives in alex.work@gmail.com.")
        pieces.append(f"From {9000 + k}@xxx Mon Jan 01 00:00:00 +0000 2024\r\nX-Gmail-Labels: Inbox\r\nX-GM-THRID: {9000 + k}\r\n" + raw)
    (mbox / "All mail Including Spam and Trash.mbox").write_bytes(("\r\n".join(pieces) + "\r\n").encode("utf-8"))
    # Gmail profile 2: its own mail, plus messages that mention the first address (the link)
    mbox2 = out / "gmail2_takeout" / "Takeout" / "Mail"
    mbox2.mkdir(parents=True, exist_ok=True)
    pieces2 = []
    ref = [
        {"f": "Google <no-reply@accounts.google.com>", "s": "Recovery email changed", "x": None},
        {"f": "Spotify <no-reply@spotify.com>", "s": "Your account email was updated", "x": None},
        {"f": "alex.demo@gmail.com", "s": "Note to self: move subscriptions", "x": None},
    ]
    for n in range(max(60, count // 5)):
        c = vary(rnd.choices(cases, weights)[0], rnd)
        when = now - timedelta(days=rnd.randint(0, 600), minutes=rnd.randint(0, 1400))
        pieces2.append(f"From w{n}@xxx Mon Jan 01 00:00:00 +0000 2024\r\nX-Gmail-Labels: Inbox\r\nX-GM-THRID: {5000 + n}\r\n" + make_eml(c, when, 5000 + n, rnd, "alex.work@gmail.com"))
    for k, c in enumerate(ref * 3):
        when = now - timedelta(days=20 + k * 9)
        raw = make_eml(c, when, 8000 + k, rnd, "alex.work@gmail.com", "The previous email on this account was alex.demo@gmail.com.")
        pieces2.append(f"From {8000 + k}@xxx Mon Jan 01 00:00:00 +0000 2024\r\nX-Gmail-Labels: Inbox\r\nX-GM-THRID: {8000 + k}\r\n" + raw)
    (mbox2 / "All mail Including Spam and Trash.mbox").write_bytes(("\r\n".join(pieces2) + "\r\n").encode("utf-8"))
    return {"proton": str(out / "proton_export"), "gmail": str(out / "gmail_takeout"), "gmail2": str(out / "gmail2_takeout"), "count": count, "gmail_count": count // 2, "gmail2_count": max(60, count // 5)}


if __name__ == "__main__":
    print(build(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 600))
