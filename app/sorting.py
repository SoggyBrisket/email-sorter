"""Applying rules and risk checks to the database, plus the helpers the rule
editor needs (preview, test, coverage, editing your own rules file)."""
import json
import time

from common import CONFIG_DIR, profile_ids, connect, load_settings, read_json, set_job, should_stop, write_json
from engine import LEVEL_NAMES, RiskSet, RuleSet, compile_cond, prepare, Rule

COLS = ("id, account, from_addr, from_name, from_domain, subject, snippet, list_id, labels, folder, has_unsub, "
        "has_attach, has_cal, is_reply, is_bulk, is_auto, auth, category, subcategory, source, rule_id, "
        "confidence, risk_level, risk_types, risk_reasons")
FOLDER_CATS = {"sent": ("Sent", "Sent"), "drafts": ("Sent", "Drafts"), "spam": ("Junk", "Spam"), "trash": ("Junk", "Trash")}
QUIET_FOLDERS = {"sent", "drafts", "spam", "trash", "removed"}
PAGE = 4000


def _pages(conn, account, extra_where="", params=()):
    last = 0
    while True:
        rows = conn.execute(f"SELECT {COLS} FROM emails WHERE account=? AND id>? {extra_where} ORDER BY id LIMIT {PAGE}",
                            (account, last, *params)).fetchall()
        if not rows:
            return
        last = rows[-1]["id"]
        yield rows


def classify(rs, e, row):
    """-> (category, sub, source, rule_id, conf) or None to leave the row's label alone/cleared."""
    folder_cat = FOLDER_CATS.get(e["folder"])
    if folder_cat:
        return (*folder_cat, "rule", "_folder", 1.0)
    m = rs.first_match(e)
    if m:
        if row["source"] == "ai" and m.origin != "user":
            return "keep"
        return (m.category, m.sub, "user" if m.origin == "user" else "rule", m.id, m.conf)
    return None


def apply_rules(accounts=None, job_key=None, uids=None):
    """Re-run category rules and risk checks. Manual and AI labels are kept
    unless one of your own rules matches. With `uids`, only those emails are checked (used for a few new messages)."""
    accounts = accounts or profile_ids()
    where, wparams = ("", ())
    if uids is not None:
        uids = list(uids)[:900]
        where, wparams = f"AND uid IN ({','.join('?' * len(uids))})", tuple(uids)
    s, risk = load_settings(), RiskSet()
    include_junk = s["risk"]["include_junk_folders"]
    conn = connect()
    totals = {a: conn.execute("SELECT COUNT(*) FROM emails WHERE account=?", (a,)).fetchone()[0] for a in accounts} if uids is None else {a: len(uids) for a in accounts}
    grand, done, changed, flagged = sum(totals.values()), 0, 0, 0
    for acct in accounts:
        rs = RuleSet(acct)
        for page in (_pages(conn, acct, where, wparams) if uids else ([] if uids is not None else _pages(conn, acct))):
            cat_updates, risk_updates = [], []
            for row in page:
                e = prepare(row)
                if row["source"] != "manual":
                    res = classify(rs, e, row)
                    if res != "keep":
                        new = res or (None, None, None, None, None)
                        old = (row["category"], row["subcategory"], row["source"], row["rule_id"], row["confidence"])
                        clear_only = res is None and row["source"] not in ("rule", "user")
                        if not clear_only and new != old:
                            cat_updates.append((*new, row["id"]))
                if e["folder"] in QUIET_FOLDERS and not include_junk:
                    lv, ty, rsn = 0, [], []
                else:
                    lv, ty, rsn = risk.evaluate(e)
                if (lv, json.dumps(ty) if ty else None) != (row["risk_level"] or 0, row["risk_types"]):
                    risk_updates.append((lv, json.dumps(ty) if ty else None, "; ".join(rsn) or None, row["id"]))
                flagged += 1 if lv else 0
            conn.executemany("UPDATE emails SET category=?, subcategory=?, source=?, rule_id=?, confidence=? WHERE id=?",
                             cat_updates)
            conn.executemany("UPDATE emails SET risk_level=?, risk_types=?, risk_reasons=? WHERE id=?", risk_updates)
            conn.commit()
            changed += len(cat_updates)
            done += len(page)
            if job_key:
                set_job(job_key, done=done, total=grand, message=f"{done:,} of {grand:,} checked ({acct})")
                if should_stop(job_key):
                    conn.close()
                    return {"changed": changed, "stopped": True}
    conn.close()
    errs = RuleSet().errors + risk.errors
    return {"changed": changed, "flagged": flagged, "errors": errs}


# ---------- helpers for the rule editor ----------

def _scan(account, rule_fn, limit_samples=8):
    conn = connect(check=False)
    count = would_change = 0
    samples = []
    for page in _pages(conn, account):
        for row in page:
            e = prepare(row)
            if rule_fn(e):
                count += 1
                if row["source"] != "manual":
                    would_change += 1
                if len(samples) < limit_samples:
                    samples.append({"from": row["from_addr"], "subject": row["subject"],
                                    "category": row["category"], "subcategory": row["subcategory"]})
    conn.close()
    return count, would_change, samples


def preview_rule(raw, account):
    """How many emails a rule would match, without saving anything."""
    r = Rule({**raw, "id": raw.get("id") or "preview"}, "user")
    accounts = [account] if account in profile_ids() else profile_ids()
    total = changed = 0
    samples = []
    for a in accounts:
        c, w, s = _scan(a, r.hits)
        total += c
        changed += w
        samples += s
    return {"matches": total, "would_change": changed, "samples": samples[:8]}


def test_email(account, fields):
    """Run a made-up email through the rules and risk checks."""
    from mailparse import reg_domain
    addr = (fields.get("from") or "").strip().lower()
    domain = addr.rpartition("@")[2]
    row = {"id": 0, "account": account or (profile_ids() or ["proton"])[0], "from_addr": addr, "from_name": fields.get("name", ""),
           "from_domain": domain, "subject": fields.get("subject", ""), "snippet": fields.get("body", ""),
           "list_id": fields.get("list_id", ""), "labels": json.dumps(fields.get("labels", [])),
           "folder": fields.get("folder", "inbox"), "has_unsub": int(bool(fields.get("unsub"))), "has_attach": 0,
           "has_cal": 0, "is_reply": 0, "is_bulk": int(bool(fields.get("unsub") or fields.get("list_id"))),
           "is_auto": 0, "auth": fields.get("auth", "none")}
    e = prepare(row)
    rs = RuleSet(row["account"])
    hits = rs.all_matches(e, 10)
    lv, ty, rsn = RiskSet().evaluate(e)
    return {"winner": _rule_info(hits[0]) if hits else None, "also": [_rule_info(r) for r in hits[1:]],
            "risk": {"level": LEVEL_NAMES[lv], "types": ty, "reasons": rsn}, "reg_domain": reg_domain(domain)}


def _rule_info(r):
    return {"id": r.id, "name": r.name, "category": r.category, "subcategory": r.sub,
            "confidence": r.conf, "origin": r.origin}


def coverage(account, limit=80):
    """Senders the rules did not place confidently: where new rules pay off most."""
    conn = connect(check=False)
    acct_sql, params = ("account=?", (account,)) if account in profile_ids() else ("1=1", ())
    rows = conn.execute(
        f"SELECT group_key, COUNT(*) n, MAX(subject) subject, MAX(account) account FROM emails WHERE {acct_sql} "
        "AND (category IS NULL OR confidence < 0.6) AND source IS NOT 'manual' AND folder NOT IN ('sent','drafts','spam','trash','removed') "
        "GROUP BY group_key ORDER BY n DESC LIMIT ?", (*params, limit)).fetchall()
    out = [dict(r) for r in rows]
    unsorted = conn.execute(f"SELECT COUNT(*) FROM emails WHERE {acct_sql} AND category IS NULL", params).fetchone()[0]
    total = conn.execute(f"SELECT COUNT(*) FROM emails WHERE {acct_sql}", params).fetchone()[0]
    conn.close()
    return {"senders": out, "unsorted": unsorted, "total": total}


def rule_hits(account=None):
    conn = connect(check=False)
    acct_sql, params = ("account=?", (account,)) if account in profile_ids() else ("1=1", ())
    rows = conn.execute(f"SELECT rule_id, COUNT(*) n FROM emails WHERE {acct_sql} AND rule_id IS NOT NULL GROUP BY rule_id",
                        params).fetchall()
    conn.close()
    return {r["rule_id"]: r["n"] for r in rows}


# ---------- editing the user's own rules file ----------

USER_FILE = CONFIG_DIR / "rules_user.json"


def user_rules():
    data = read_json(USER_FILE, {"rules": []}) or {"rules": []}
    return data.get("rules", []) if isinstance(data, dict) else data


def save_user_rules(rules):
    write_json(USER_FILE, {"_help": "Your rules. They run first and override everything else. Edit in the app or here.",
                           "rules": rules})


def validate_rule(raw):
    if not raw.get("category"):
        raise ValueError("Pick a category")
    if not raw.get("match"):
        raise ValueError("Add at least one condition")
    compile_cond(raw["match"])
    if raw.get("exclude"):
        compile_cond(raw["exclude"])


def add_user_rule(raw):
    validate_rule(raw)
    rules = user_rules()
    raw = dict(raw)
    raw["id"] = raw.get("id") or "u-" + format(int(time.time() * 1000), "x")
    raw.setdefault("subcategory", "General")
    raw.setdefault("confidence", 0.95)
    rules.insert(0, raw)
    save_user_rules(rules)
    return raw


def update_user_rule(rid, raw):
    validate_rule(raw)
    rules = user_rules()
    for i, r in enumerate(rules):
        if r.get("id") == rid:
            rules[i] = {**raw, "id": rid}
            save_user_rules(rules)
            return rules[i]
    raise KeyError(rid)


def delete_user_rule(rid):
    save_user_rules([r for r in user_rules() if r.get("id") != rid])


def move_user_rule(rid, delta):
    rules = user_rules()
    for i, r in enumerate(rules):
        if r.get("id") == rid and 0 <= i + delta < len(rules):
            rules[i], rules[i + delta] = rules[i + delta], rules[i]
            save_user_rules(rules)
            return
