"""Links between profiles.

Two profiles are linked when an address that belongs to one of them shows up in the other one's mail:
as sender, recipient, reply-to, in the subject, or in the first part of the body. The message that
shows the link is recorded, so you can read it ("your recovery email is now ..."). Typical case: you moved
a service from email 1 to email 2, and email 2's mail mentions email 1.

An address belongs to a profile when you list it on the profile, or when it is the address most mail was sent to.
"""
import time
from collections import Counter
from email.utils import getaddresses

from common import connect, get_profile, profile_ids, profiles, set_job

WHERE_ORDER = ("from", "to", "reply-to", "subject", "body")


def detect_addresses(conn, pid, limit=3):
    """Addresses most of this profile's received mail was sent to."""
    rows = conn.execute("SELECT to_addr FROM emails WHERE account=? AND folder NOT IN ('sent','drafts') AND to_addr IS NOT NULL "
                        "ORDER BY id DESC LIMIT 4000", (pid,)).fetchall()
    counts, total = Counter(), 0
    for r in rows:
        addrs = {a.lower() for _, a in getaddresses([r[0]]) if "@" in a}
        if len(addrs) == 1:  # a single recipient is delivery to that mailbox, not a mailing list
            counts.update(addrs)
            total += 1
    return [a for a, n in counts.most_common(limit) if n >= max(3, 0.03 * total)]


def addresses_of(conn, pid):
    p = get_profile(pid) or {}
    listed = [a.strip().lower() for a in p.get("addresses", []) if a.strip()]
    detected = [a for a in detect_addresses(conn, pid) if a not in listed]
    return listed, detected


def find_where(row, addr):
    checks = (("from", row["from_addr"]), ("to", row["to_addr"]), ("reply-to", row["reply_to"]),
              ("subject", row["subject"]), ("body", row["snippet"]))
    for where, text in checks:
        if text and addr in text.lower():
            return where
    return None


_LOCK = __import__("threading").Lock()


def compute(job_key=None):
    with _LOCK:
        return _compute(job_key)


def _compute(job_key=None):
    conn = connect()
    ids = profile_ids()
    owned = {}
    for pid in ids:
        listed, detected = addresses_of(conn, pid)
        owned[pid] = listed + detected
    conn.execute("DELETE FROM links")
    n = 0
    for pid in ids:
        for addr in owned[pid]:
            for other in ids:
                if other == pid or addr in owned[other]:
                    continue
                rows = conn.execute(
                    "SELECT id, ts, from_addr, to_addr, reply_to, subject, snippet FROM emails WHERE account=? AND "
                    "(instr(lower(from_addr), ?) > 0 OR instr(lower(to_addr), ?) > 0 OR instr(lower(reply_to), ?) > 0 "
                    "OR instr(lower(subject), ?) > 0 OR instr(lower(snippet), ?) > 0)", (other, addr, addr, addr, addr, addr)).fetchall()
                for r in rows:
                    where = find_where(r, addr)
                    if where:
                        # "profile" = where the message lives, "other" = whose address it mentions
                        conn.execute("INSERT INTO links(profile, other, address, email_id, found_in, ts) VALUES (?,?,?,?,?,?)",
                                     (other, pid, addr, r["id"], where, r["ts"]))
                        n += 1
    conn.commit()
    conn.close()
    if job_key:
        set_job(job_key, message=f"{n:,} linking messages found")
    return n


def overview():
    conn = connect(check=False)
    ids = profile_ids()
    people = []
    for p in profiles():
        listed, detected = addresses_of(conn, p["id"])
        people.append({"id": p["id"], "name": p["name"], "kind": p["kind"], "addresses": listed, "detected": detected})
    pairs = []
    for r in conn.execute("SELECT profile, other, COUNT(*) n, COUNT(DISTINCT address) a, MIN(ts) first, MAX(ts) last FROM links GROUP BY profile, other"):
        pairs.append({"in_profile": r["profile"], "mentions": r["other"], "count": r["n"], "addresses": r["a"], "first": r["first"], "last": r["last"]})
    conn.close()
    return {"profiles": people, "pairs": [p for p in pairs if p["in_profile"] in ids and p["mentions"] in ids]}


def link_messages(in_profile, mentions, limit=200):
    conn = connect(check=False)
    rows = conn.execute("SELECT e.id, e.from_name, e.from_addr, e.subject, e.ts, e.category, e.subcategory, l.address, l.found_in, e.snippet FROM links l "
                        "JOIN emails e ON e.id = l.email_id WHERE l.profile=? AND l.other=? ORDER BY e.ts DESC LIMIT ?",
                        (in_profile, mentions, limit)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def links_for_message(conn, email_id):
    return [dict(r) for r in conn.execute("SELECT other, address, found_in FROM links WHERE email_id=?", (email_id,))]
