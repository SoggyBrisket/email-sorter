"""Alias sorter: which of your addresses each email was sent to.

Proton (and others) let one mailbox receive mail for many addresses: the main address, aliases made in Proton's
settings, a custom domain, SimpleLogin / Pass aliases, Gmail "+tag" addresses. They all land in the same inbox, so
the app works out which one each message used and lists the aliases nested under the main address.

How an email's alias is found (first match wins):
  1. Sent / draft mail: the From address, when it is one of yours.
  2. The envelope headers (X-Original-To, Delivered-To ...), then To, Cc.
An address counts as yours when: you listed it on the profile or in the alias list, it shows up in an envelope header
of received mail, it sits on your own custom domain, it is a "+tag" form of one of yours, or it was the only recipient
of at least 3 received emails. You can mark an address as "not an alias" or add one by hand.
"""
import json
import time
from collections import Counter, defaultdict

from common import connect, get_profile, kv_get, kv_set, set_job
from mailparse import parse_bytes, rcpts_of

PUBLIC_DOMAINS = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com", "icloud.com",
                  "me.com", "aol.com", "proton.me", "protonmail.com", "pm.me", "protonmail.ch", "gmx.com", "mail.com"}
# proton.me, pm.me, protonmail.com and protonmail.ch are ONE address: the same name at any of them reaches the same
# mailbox (pm.me is the paid-plan spelling). They are never shown as aliases of each other.
PROTON_DOMAINS = {"proton.me", "protonmail.com", "pm.me", "protonmail.ch"}
SENT = ("sent", "drafts")


def fold_map(listed):
    """name -> the address as you listed it, for your Proton-family addresses."""
    out = {}
    for a in listed:
        local, _, dom = a.partition("@")
        if dom in PROTON_DOMAINS:
            out.setdefault(local.split("+")[0], a)
    return out


def fold(a, fm):
    """Same name at another Proton domain (and its +tag forms) -> the address as you listed it."""
    local, _, dom = (a or "").partition("@")
    if dom in PROTON_DOMAINS:
        base = local.split("+")[0]
        if base in fm:
            tag = local[len(base):]
            if not tag:
                return fm[base]
            l2, _, d2 = fm[base].partition("@")
            return f"{l2}{tag}@{d2}"
    return a


def mailbox(a):
    """What two spellings of one mailbox have in common: no +tag, one Proton domain. For comparing only, never for writing to."""
    local, _, dom = (a or "").strip().lower().partition("@")
    return f"{local.split('+')[0] or local}@{'proton.me' if dom in PROTON_DOMAINS else dom}"


MIN_SOLE = 3
HEAD_BYTES = 65536


def conf(pid):
    c = kv_get(f"{pid}:aliasconf", None) or {}
    return {"add": list(c.get("add", [])), "ignore": list(c.get("ignore", [])), "notes": dict(c.get("notes", {})), "primary": c.get("primary", "")}


def save_conf(pid, add=None, ignore=None, notes=None, primary=None):
    c = conf(pid)
    clean = lambda items: sorted({str(a).strip().lower() for a in items if "@" in str(a)})
    if add is not None:
        c["add"] = clean(add)
    if ignore is not None:
        c["ignore"] = clean(ignore)
    if notes is not None:
        c["notes"] = {str(k).strip().lower(): str(v)[:200] for k, v in notes.items() if str(v).strip() and "@" in str(k)}
    if primary is not None:
        c["primary"] = str(primary).strip().lower()
    c["add"] = [a for a in c["add"] if a not in c["ignore"]]
    kv_set(f"{pid}:aliasconf", c)
    return c


def listed_addresses(pid):
    p = get_profile(pid) or {}
    return [a.strip().lower() for a in p.get("addresses", []) if "@" in a]


def primary_of(pid, c=None):
    c = c or conf(pid)
    if c["primary"]:
        return c["primary"]
    listed = listed_addresses(pid)
    return listed[0] if listed else ""


def plus_base(addr):
    local, _, dom = addr.partition("@")
    return (local.split("+")[0] + "@" + dom) if "+" in local else addr


def tokens(s):
    out = []
    for t in (s or "").split():
        star = t.startswith("*")
        out.append((t.lstrip("*"), star))
    return out


# ---------- recipients of mail imported by an older version ----------

def _head(src, off, ln):
    if src.endswith(".enc"):
        import security
        return security.load_file(src)[:HEAD_BYTES]
    with open(src, "rb") as f:
        if off is not None:
            f.seek(off)
            return f.read(min(ln or HEAD_BYTES, HEAD_BYTES))
        return f.read(HEAD_BYTES)


def _from_meta(extra):
    """Proton's metadata lists who the message was sent to (ToList / CCList / BCCList)."""
    try:
        d = json.loads(extra) if extra else {}
    except Exception:
        return []
    low = {str(k).lower(): v for k, v in d.items()} if isinstance(d, dict) else {}
    out = []
    for key in ("tolist", "cclist", "bcclist"):
        for it in low.get(key) or []:
            a = str((it or {}).get("Address", "") if isinstance(it, dict) else "").strip().lower()
            if "@" in a:
                out.append(a)
    return out


def backfill(pid, job_key=None):
    """Fill in the recipients of emails imported before this feature existed. Reads headers only."""
    conn = connect(check=False)
    rows = conn.execute("SELECT id, src, off, len, to_addr, extra FROM emails WHERE account=? AND rcpts IS NULL", (pid,)).fetchall()
    if job_key and rows:
        set_job(job_key, message=f"Reading recipients of {len(rows):,} emails", total=len(rows), done=0)
    done = 0
    for r in rows:
        val = ""
        try:
            val = rcpts_of(parse_bytes(_head(r["src"], r["off"], r["len"]), headers_only=True))
        except Exception:
            val = r["to_addr"] or ""
        have = {t for t, _ in tokens(val)}
        extra = [a for a in _from_meta(r["extra"]) if a not in have]
        if extra:
            val = (val + " " + " ".join(extra)).strip()
        conn.execute("UPDATE emails SET rcpts=? WHERE id=?", (val, r["id"]))
        done += 1
        if done % 500 == 0:
            conn.commit()
            if job_key:
                set_job(job_key, done=done)
    conn.commit()
    conn.close()
    return len(rows)


# ---------- deciding what is yours ----------

def mine_set(conn, pid, c):
    listed = set(listed_addresses(pid)) | set(c["add"])
    ignore = set(c["ignore"])
    custom = {a.rpartition("@")[2] for a in listed if a.rpartition("@")[2] not in PUBLIC_DOMAINS}
    fm = fold_map(listed)
    ignore = {fold(a, fm) for a in ignore} | ignore
    seen_env, sole = set(), Counter()
    for r in conn.execute("SELECT rcpts FROM emails WHERE account=? AND rcpts != '' AND folder NOT IN ('sent','drafts')", (pid,)):
        t = [(fold(a, fm), star) for a, star in tokens(r[0])]
        for a, star in t:
            if star:
                seen_env.add(a)
        if len(t) == 1:
            sole[t[0][0]] += 1
    return {"fm": fm, "listed": listed, "ignore": ignore, "custom": custom, "env": seen_env - ignore,
            "sole": {a for a, n in sole.items() if n >= MIN_SOLE} - ignore}


def kind_of_address(a, m):
    if a in m["listed"]:
        return "listed"
    if a in m["env"]:
        return "seen"
    if a.rpartition("@")[2] in m["custom"]:
        return "domain"
    if "+" in a.partition("@")[0] and plus_base(a) in (m["listed"] | m["env"] | m["sole"]):
        return "plus"
    if a in m["sole"]:
        return "detected"
    return ""


def is_mine(a, m):
    return a not in m["ignore"] and bool(kind_of_address(a, m))


def compute(pid, job_key=None):
    """Work out the alias of every email of a profile. Returns the number of emails that have one."""
    backfill(pid, job_key)
    c = conf(pid)
    conn = connect(check=False)
    m = mine_set(conn, pid, c)
    changes = []
    n = 0
    for r in conn.execute("SELECT id, rcpts, folder, from_addr, alias FROM emails WHERE account=?", (pid,)).fetchall():
        alias = None
        if r["folder"] in SENT:
            fa = fold(r["from_addr"], m["fm"])
            if fa and is_mine(fa, m):
                alias = fa
        else:
            for a, _star in tokens(r["rcpts"]):
                a = fold(a, m["fm"])
                if is_mine(a, m):
                    alias = a
                    break
        n += alias is not None
        if alias != r["alias"]:
            changes.append((alias, r["id"]))
    conn.executemany("UPDATE emails SET alias=? WHERE id=?", changes)
    conn.commit()
    conn.close()
    return n


# ---------- what the app shows ----------

def overview(pid):
    c = conf(pid)
    conn = connect(check=False)
    m = mine_set(conn, pid, c)
    base = conn.execute("SELECT alias, COUNT(*) n, SUM(folder IN ('sent','drafts')) sent, MIN(ts) first, MAX(ts) last FROM emails "
                        "WHERE account=? AND alias IS NOT NULL GROUP BY alias", (pid,)).fetchall()
    cats, senders = defaultdict(Counter), defaultdict(Counter)
    for r in conn.execute("SELECT alias, category, group_key FROM emails WHERE account=? AND alias IS NOT NULL AND folder NOT IN ('sent','drafts')", (pid,)):
        if r["category"]:
            cats[r["alias"]][r["category"]] += 1
        if r["group_key"]:
            senders[r["alias"]][r["group_key"]] += 1
    untagged = conn.execute("SELECT COUNT(*) FROM emails WHERE account=? AND alias IS NULL", (pid,)).fetchone()[0]
    pending = conn.execute("SELECT COUNT(*) FROM emails WHERE account=? AND rcpts IS NULL", (pid,)).fetchone()[0]
    conn.close()
    items = []
    for r in base:
        a = r["alias"]
        recv = r["n"] - (r["sent"] or 0)
        items.append({"address": a, "count": r["n"], "received": recv, "sent": r["sent"] or 0, "first": r["first"], "last": r["last"],
                      "kind": kind_of_address(a, m) or "listed", "note": c["notes"].get(a, ""),
                      "categories": cats[a].most_common(3), "senders": senders[a].most_common(3)})
    for a in sorted(m["listed"] - {i["address"] for i in items}):   # listed but no mail yet
        items.append({"address": a, "count": 0, "received": 0, "sent": 0, "first": None, "last": None, "kind": "listed",
                      "note": c["notes"].get(a, ""), "categories": [], "senders": []})
    items.sort(key=lambda i: -i["count"])
    primary = primary_of(pid, c) or (items[0]["address"] if items else "")
    return {"primary": primary, "aliases": items, "unassigned": untagged, "pending": pending,
            "ignored": c["ignore"], "added": c["add"], "notes": c["notes"]}


def summary_for_state(conn, pid):
    """Small, cacheable piece for the app state: the main address and the busiest aliases."""
    rows = conn.execute("SELECT alias, COUNT(*) n FROM emails WHERE account=? AND alias IS NOT NULL GROUP BY alias ORDER BY n DESC LIMIT 40", (pid,)).fetchall()
    primary = primary_of(pid) or (rows[0][0] if rows else "")
    return {"alias_primary": primary, "aliases": [{"address": r[0], "count": r[1]} for r in rows]}


def ago(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else "never"


def sender_options(conn, pid, current=None):
    """Addresses of yours a reply can be sent from: the profile's, the ones you added, and the aliases seen in its mail."""
    c = conf(pid)
    out = []
    for a in ([current] if current else []) + listed_addresses(pid) + c["add"] + [r[0] for r in conn.execute(
            "SELECT alias FROM emails WHERE account=? AND alias IS NOT NULL GROUP BY alias ORDER BY COUNT(*) DESC LIMIT 30", (pid,))]:
        a = (a or "").strip().lower()
        if a and a not in out and a not in c["ignore"]:
            out.append(a)
    return out
