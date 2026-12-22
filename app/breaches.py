"""Finds data-breach disclosure emails in the local database and describes them.

Read-only: nothing here changes mail or sends anything. It looks at subject + stored preview text only, so the
"data exposed" list is what the preview mentions, not necessarily the full notice.
"""
import json
import re
from urllib.parse import quote  # noqa: F401  (kept for callers building links)

STRONG = re.compile(
    r"\b(data|security|privacy) (breach|incident|event|compromise)\b"
    r"|\bnotice of (a )?(data )?(breach|security incident)\b"
    r"|\b(breach|compromise) of (your|our|customer|user)\b"
    r"|\bunauthori[sz]ed (access|party|person|third party|actor|individual|activity)\b"
    r"|\b(personal|your|customer|user|account) (information|data|details|credentials|passwords?)\b.{0,70}"
    r"\b(was|were|has been|have been|may have been|might have been) (accessed|exposed|stolen|acquired|compromised|leaked|obtained)\b"
    r"|\bwe (recently )?(discovered|detected|identified|learned of|became aware of) (a|an|unauthori[sz]ed|suspicious)\b"
    r"|\b(appeared|found|listed|exposed) in (a )?(data )?breach\b|\bpwned\b", re.I)
NOT_A_NOTICE = re.compile(r"\b\d+% off\b|\bsale\b|\bnewsletter\b|\bcoupon\b|\bwebinar\b|\bthis week\b|\bdigest\b|\broundup\b"
                          r"|\bpodcast\b|\bhow to\b|\bprevent(ing)?\b|\bbreach(ed)? (news|report|week)\b|\bnews\b", re.I)

# What the notice says was exposed. Matched on the stored preview text.
DATA_KINDS = [
    ("Passwords", r"\bpasswords?\b|\bpassphrase\b|\bcredentials?\b|\bhashed\b"),
    ("Email addresses", r"\be-?mail address(es)?\b|\bemail (and|or) (password|phone)"),
    ("Names", r"\b(full |first |last |customer )?names\b|\b(your|user|customer|patient) name\b"),
    ("Phone numbers", r"\bphone( numbers?)?\b|\btelephone\b|\bmobile numbers?\b"),
    ("Home address", r"\b(home|mailing|billing|street|postal|physical) address(es)?\b|\baddresses\b"),
    ("Date of birth", r"\bdates? of birth\b|\bbirth ?dates?\b|\bDOB\b"),
    ("Social Security / ID number", r"\bsocial security\b|\bSSN\b|\bnational id\b|\bpassport\b|\bdriver'?s licen[sc]e\b|\btax id\b"),
    ("Payment card", r"\b(credit|debit|payment) cards?\b|\bcard numbers?\b|\bCVV\b"),
    ("Bank account", r"\bbank account\b|\brouting number\b|\bIBAN\b|\bfinancial (account|information)\b"),
    ("Usernames", r"\busernames?\b|\buser ?ids?\b|\blogin (names?|details)\b"),
    ("Security questions", r"\bsecurity (questions?|answers?)\b"),
    ("IP address / device", r"\bIP address(es)?\b|\bdevice (id|information)\b"),
    ("Health information", r"\b(medical|health|insurance|patient|diagnos\w+) (records?|information|data|details)\b"),
    ("Purchase history", r"\b(order|purchase|transaction) (history|details|records?)\b"),
]
DATA_KINDS = [(k, re.compile(v, re.I)) for k, v in DATA_KINDS]
ADVICE = [
    ("Change your password", re.compile(r"\b(reset|change|update|create a new) (your |a new )?passwords?\b", re.I)),
    ("Turn on two-step sign-in", re.compile(r"\b(2fa|two[- ]factor|two[- ]step|multi[- ]factor|mfa)\b", re.I)),
    ("Free credit / identity monitoring offered", re.compile(r"\b(credit|identity) (monitoring|protection)\b|\bfree (monitoring|membership)\b", re.I)),
    ("Watch for phishing", re.compile(r"\b(phishing|suspicious (emails?|messages?|calls?)|be cautious|stay vigilant)\b", re.I)),
]
SKIP_FOLDERS = ("removed", "spam", "trash", "junk", "sent", "drafts")
SUSPECT = {"spoof_suspect": "Failed sender checks (SPF/DKIM/DMARC)", "lookalike_sender": "Sender name looks like a brand it is not"}

# Prefilter so the whole mailbox is not scanned in Python.
_PRE = ("breach", "unauthori", "compromis", "security incident", "security event", "exposed", "stolen", "leaked", "pwned", "data incident")


def _company(name, domain, addr):
    name = (name or "").strip().strip('"')
    generic = re.compile(r"^(no-?reply|noreply|security|support|alerts?|notifications?|privacy|info|team|help|accounts?|service|do-?not-?reply)\b", re.I)
    if name and not generic.match(name) and "@" not in name:
        return re.sub(r"\s+(security|support|team|alerts?|notifications?|privacy)$", "", name, flags=re.I).strip() or name
    dom = (domain or addr.split("@")[-1]).lower()
    parts = dom.split(".")
    base = parts[-2] if len(parts) >= 2 and parts[-2] not in ("co", "com", "org", "net", "gov") else parts[0]
    return base.capitalize()


def scan(conn, account=None, alias="", ack=None, days=None, limit=400):
    """-> {"groups": [...], "rows": [...], "total": n}. Newest first inside each group."""
    where = ["folder NOT IN (%s)" % ",".join("?" * len(SKIP_FOLDERS))]
    p = list(SKIP_FOLDERS)
    if account:
        where.append("account=?"); p.append(account)
    if alias:
        where.append("alias=?"); p.append(alias)
    if days:
        import time
        where.append("ts>=?"); p.append(int(time.time()) - int(days) * 86400)
    like = " OR ".join(["lower(subject) LIKE ? OR lower(snippet) LIKE ?"] * len(_PRE))
    like_p = [x for k in _PRE for x in (f"%{k}%", f"%{k}%")]
    where.append(f"(risk_types LIKE '%\"data_breach\"%' OR {like})")
    rows = conn.execute("SELECT id, account, from_name, from_addr, from_domain, subject, snippet, ts, risk_level, risk_types, "
                        "risk_ack, has_unsub FROM emails WHERE " + " AND ".join(where) + " ORDER BY ts DESC LIMIT 3000", p + like_p).fetchall()
    out = []
    for r in rows:
        types = json.loads(r["risk_types"] or "[]")
        text = f"{r['subject'] or ''}\n{r['snippet'] or ''}"
        flagged = "data_breach" in types
        if not flagged:
            if r["has_unsub"] or NOT_A_NOTICE.search(r["subject"] or "") or not STRONG.search(text):
                continue
        elif NOT_A_NOTICE.search(r["subject"] or "") and r["has_unsub"]:
            continue
        if ack is not None and bool(r["risk_ack"]) != ack:
            continue
        exposed = [k for k, rx in DATA_KINDS if rx.search(r["snippet"] or "")]
        advice = [k for k, rx in ADVICE if rx.search(text)]
        out.append({"id": r["id"], "account": r["account"], "company": _company(r["from_name"], r["from_domain"], r["from_addr"] or ""),
                    "domain": (r["from_domain"] or (r["from_addr"] or "").split("@")[-1]).lower(), "from_addr": r["from_addr"],
                    "subject": r["subject"], "ts": r["ts"], "level": r["risk_level"], "ack": r["risk_ack"], "exposed": exposed,
                    "advice": advice, "suspect": [SUSPECT[t] for t in types if t in SUSPECT]})
        if len(out) >= limit:
            break
    groups = {}
    for m in out:
        g = groups.setdefault((m["company"].lower(), m["domain"]), {"company": m["company"], "domain": m["domain"], "count": 0, "open": 0,
                                                                   "latest": 0, "first": m["ts"], "exposed": [], "advice": [], "suspect": [], "ids": [],
                                                                   "accounts": []})
        g["count"] += 1; g["open"] += 0 if m["ack"] else 1
        g["latest"] = max(g["latest"], m["ts"]); g["first"] = min(g["first"], m["ts"])
        for key in ("exposed", "advice", "suspect"):
            for x in m[key]:
                if x not in g[key]:
                    g[key].append(x)
        if m["account"] not in g["accounts"]:
            g["accounts"].append(m["account"])
        g["ids"].append(m["id"])
    gl = sorted(groups.values(), key=lambda g: -g["latest"])
    return {"groups": gl, "rows": out, "total": len(out)}
