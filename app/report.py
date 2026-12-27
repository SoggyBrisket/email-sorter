"""Writes the markdown reports and the filters you paste into Proton or import into Gmail.

  output/PROGRESS-<account>.md     how far along the sort is
  output/CATEGORIES-<account>.md   categories and subcategories with counts
  output/FILTERS-proton.md         Sieve filters for Proton + folders to create
  output/FILTERS-gmail.md          Gmail filter search strings + labels to create
  output/gmail-filters.xml         importable in Gmail: Settings > Filters > Import filters
  output/RISK.md                   urgent emails across both accounts
"""
import json
import re
import time
from collections import defaultdict
from xml.sax.saxutils import quoteattr

import common
from common import CONFIG_DIR, connect, get_profile, kind_of, load_settings, output_dir, profile_ids, read_json, set_job
from engine import _as_list
from mailparse import safe_sender
from sorting import user_rules

NO_FILTER = {"Junk", "Sent", "Personal", "Mail System"}
FILTER_KEYS = {"domain_is": "sender domain", "from_contains": "sender address", "subject_contains": "subject", "list_id_contains": "mailing list ID"}
LEVEL = {3: "critical", 2: "high", 1: "medium"}


# Control characters, everything a reader may take for a line end, and what no UTF-8 or XML file can hold.
BREAKS = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff\ufffe\uffff]")


def one_line(text):
    """Text without line breaks. Names can come from an AI that read a stranger's mail, and a new line in a filter is a new command."""
    text = str(text)
    return " ".join(BREAKS.sub(" ", text).split()) if BREAKS.search(text) else text


def code(text):
    """Markdown code. A backtick inside needs a longer fence around it."""
    text = one_line(text)
    if "`" not in text:
        return f"`{text}`"
    fence = "`" * (max(map(len, re.findall("`+", text))) + 1)
    return f"{fence} {text} {fence}"


def nice(pid):
    p = get_profile(pid)
    return one_line(p["name"]) if p else pid


def bar(done, total, width=24):
    pct = done / total if total else 0
    n = round(pct * width)
    return f"{'█' * n}{'░' * (width - n)} {pct:.0%}"


def safe_name(template, category, sub):
    name = template.format(category=category, subcategory=sub)
    return one_line(re.sub(r"[\"\\`]", "", name))


def sieve_str(value):
    return '"' + one_line(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def sieve_list(items):
    return "[" + ", ".join(sieve_str(i) for i in items) + "]"


# ---------- filter planning (shared by Proton and Gmail) ----------

def plan_filters(conn, account, settings):
    """Which senders to move where. Only senders with enough mail that is clearly one category."""
    f = settings["filters"]
    rows = conn.execute(
        "SELECT group_key, category, subcategory, COUNT(*) n FROM emails WHERE account=? AND category IS NOT NULL "
        "AND folder NOT IN ('sent','drafts','spam','trash','removed') GROUP BY group_key, category, subcategory", (account,)).fetchall()
    by_sender = defaultdict(lambda: defaultdict(int))
    for r in rows:
        by_sender[r["group_key"]][(one_line(r["category"]), one_line(r["subcategory"]))] += r["n"]   # older versions stored names with line breaks
    targets = defaultdict(lambda: {"senders": [], "emails": 0})
    for sender, items in by_sender.items():
        total = sum(items.values())
        best = max(items, key=items.get)
        if best[0] in NO_FILTER or not safe_sender(sender) or total < f["min_emails"] or items[best] / total < f["dominance"]:
            continue
        t = targets[best]
        t["senders"].append((sender, items[best]))
        t["emails"] += items[best]
    return targets


class NoFilter(Exception):
    """Why a rule can't be written as a filter. A filter that moves more than the rule does is worse than none."""


def filter_values(cond):
    """The conditions of a rule as {key: [text, ...]}: every key has to fit, any one of its texts is enough."""
    out = {}
    for key, val in cond.items():
        if key not in FILTER_KEYS:
            raise NoFilter(f"a filter can't check {code(key)}")
        words = [str(w) for w in _as_list(val) if str(w)]
        if not words:
            raise NoFilter(f"the {FILTER_KEYS[key]} is empty")
        out[key] = [w for w in words if not BREAKS.search(w)]   # sender, subject and list are one line in the app, so these never fit
        if not out[key]:
            raise NoFilter(f"the {FILTER_KEYS[key]} holds a line break, which no email has there")
    return out


def rule_title(rule):
    return one_line(rule.get("name") or rule.get("id") or "Rule")


def user_rule_filters(account, write):
    """Your own rules as filters. write(match, exclude) returns the filter and what it had to leave out, or raises NoFilter.
    -> [(rule, filter)], [(rule name, why it has no filter or a narrower one)]"""
    done, notes = [], []
    for r in user_rules():
        accts = r.get("accounts")
        if r.get("enabled", True) is False or (accts and account not in accts and kind_of(account) not in accts):
            continue
        title = rule_title(r)
        try:
            if not r.get("match"):
                raise NoFilter("it has no conditions")
            written, missing = write(filter_values(r["match"]), filter_values(r.get("exclude") or {}))
        except NoFilter as why:
            notes.append((title, f"no filter, because {why}."))
            continue
        done.append((r, written))
        if missing:
            notes.append((title, "the filter leaves out " + ", ".join(code(w) for w in missing) + ", because the search can't find it."))
    return done, notes


def notes_md(notes):
    if not notes:
        return []
    return ["", "## Your rules that a filter can't follow", "", "They keep working in the app. A filter for them would move the wrong mail, so there is none, or a narrower one.", ""] + [
        f"- **{title}**: {why}" for title, why in notes]


def chunked(items, size):
    return [items[i:i + size] for i in range(0, len(items), size)]


# ---------- Proton (Sieve) ----------

def sieve_tests(domains=(), addresses=(), subjects=(), lists=()):
    tests = []
    if domains:
        pats = []
        for d in domains:
            pats += [d, "*." + d]
        tests.append(f'address :domain :matches "from" {sieve_list(pats)}')
    if addresses:
        tests.append(f'address :is "from" {sieve_list(addresses)}')
    if subjects:
        tests.append(f'header :contains "subject" {sieve_list(subjects)}')
    if lists:
        tests.append(f'header :contains "list-id" {sieve_list(lists)}')
    return tests


def cased(words):
    """Sieve ignores upper and lower case for A to Z only, so other letters are listed in the usual ways to write them."""
    out = []
    for w in words:
        out += [w] if w.isascii() else [w] + [v for v in (w.lower(), w.upper(), w.capitalize(), w.title()) if len(v) == len(w)]
    return list(dict.fromkeys(out))


def sieve_rule(match, exclude):
    """The tests for one of your rules. All of them have to be true."""
    if any(w.lower() != w.upper() and not w.isascii() for words in exclude.values() for w in words):
        raise NoFilter("its exception has letters that Proton compares by upper and lower case")

    def tests(cond):
        out = []
        if "domain_is" in cond:
            out += sieve_tests(domains=[re.sub(r"([*?\\])", r"\\\1", d) for d in cond["domain_is"]])   # a * is not a wildcard in a rule
        if "from_contains" in cond:
            out.append(f'address :contains "from" {sieve_list(cased(cond["from_contains"]))}')
        return out + sieve_tests(subjects=cased(cond.get("subject_contains", [])), lists=cased(cond.get("list_id_contains", [])))
    out, veto = tests(match), tests(exclude)
    if veto:
        out.append("not " + (veto[0] if len(veto) == 1 else f"allof ({', '.join(veto)})"))
    return out, []


def sieve_block(title, tests, folder, join="anyof"):
    body = ",\n    ".join(tests)
    cond = f"{join} (\n    {body}\n)" if len(tests) > 1 else tests[0]
    return ["```sieve", 'require ["fileinto"];', f"# {one_line(title)}", f"if {cond} {{", f"    fileinto {sieve_str(folder)};", "}", "```", ""]


def filters_proton_md(conn, settings, now, pid):
    f = settings["filters"]
    targets = plan_filters(conn, pid, settings)
    mine, notes = user_rule_filters(pid, sieve_rule)
    lines = [f"# Suggested Proton filters for {nice(pid)}", "", f"_Updated {now}_", "",
             f"Senders with at least {f['min_emails']} emails that are {f['dominance']:.0%}+ one category get a filter.",
             "To use one: Proton Mail > Settings > Filters > Add filter > Add Sieve filter, then paste a block.",
             "Create each folder (or label) below first. A filter that points at a missing folder does nothing.", ""]
    folders = {}
    for (cat, sub), t in targets.items():
        folders[safe_name(f["proton_folder_template"], cat, sub)] = f"{cat} / {sub}"
    for r, _ in mine:
        folders[safe_name(f["proton_folder_template"], r["category"], r.get("subcategory", "General"))] = one_line(f"{r['category']} / {r.get('subcategory', 'General')}")
    if not folders:
        return "\n".join(lines + ["No filters to suggest yet. Import and sort some mail first."] + notes_md(notes) + [""])
    lines += ["## Folders to create", ""]
    for name in sorted(folders):
        lines.append(f"- [ ] `{name}`  ({folders[name]})")
    if mine:
        lines += ["", "## Your rules as filters", ""]
        for r, tests in mine:
            folder = safe_name(f["proton_folder_template"], r["category"], r.get("subcategory", "General"))
            title = rule_title(r)
            lines += [f"### {title}", ""] + sieve_block(title, tests, folder, "allof")
    lines += notes_md(notes)
    lines += ["", "## Filters from your mail", ""]
    for (cat, sub), t in sorted(targets.items(), key=lambda kv: -kv[1]["emails"]):
        folder = safe_name(f["proton_folder_template"], cat, sub)
        senders = sorted(t["senders"], key=lambda s: -s[1])
        parts = chunked(senders, f["max_senders_per_filter"])
        for i, chunk in enumerate(parts, 1):
            domains = [s for s, _ in chunk if "@" not in s]
            addrs = [s for s, _ in chunk if "@" in s]
            title = f"{cat} / {sub}" + (f" (part {i} of {len(parts)})" if len(parts) > 1 else "")
            lines += [f"### {title}", "", f"Matches about {sum(n for _, n in chunk):,} existing emails.", ""]
            lines += sieve_block(title, sieve_tests(domains, addrs), folder)
    return "\n".join(lines) + "\n"


# ---------- Gmail (search strings + importable XML) ----------

def gmail_query(domains=(), addresses=(), subjects=(), lists=()):
    parts = []
    senders = list(domains) + list(addresses)
    if senders:
        parts.append("from:(" + " OR ".join(senders) + ")")
    if subjects:
        parts.append("subject:(" + " OR ".join(f'"{s}"' for s in subjects) + ")")
    if lists:
        parts.append("(" + " OR ".join(f"list:{x}" for x in lists) + ")")
    return one_line(" ".join(parts))


def gmail_rule(match, exclude):
    """The Gmail search for one of your rules. Gmail finds whole words and passes over punctuation, a rule finds any piece of text. For a condition
    that only makes the filter narrower. For an exception it lets through mail that the rule leaves alone, so only whole senders can be one."""
    parts, missing = [], []
    if len(exclude) > 1:
        raise NoFilter("Gmail can't check an exception with several conditions")
    for cond, minus in ((match, ""), (exclude, "-")):
        for key, words in cond.items():
            if key in ("domain_is", "from_contains"):
                words = [w.lower() for w in words]
                if not all(safe_sender(w) and ("@" in w) == (key == "from_contains") for w in words):
                    raise NoFilter("Gmail finds only whole sender addresses and domains")
                parts.append(minus + gmail_query(words))
                continue
            if minus:
                raise NoFilter(f"Gmail can't check an exception on the {FILTER_KEYS[key]} exactly")
            good = [w for w in words if (re.search(r"\w", w) if key == "subject_contains" else re.fullmatch(r"\w[\w.@-]*", w))]
            if not good:
                raise NoFilter(f"Gmail can't search for this {FILTER_KEYS[key]}")
            missing += [w for w in words if w not in good]
            parts.append(gmail_query(subjects=[w.replace('"', " ").strip() for w in good]) if key == "subject_contains" else gmail_query(lists=good))
    return " ".join(parts), missing


def gmail_entries(conn, settings, pid):
    f = settings["filters"]
    entries = []  # (title, query, label, covered)
    for r, q in user_rule_filters(pid, gmail_rule)[0]:
        entries.append((rule_title(r), q, safe_name(f["gmail_label_template"], r["category"], r.get("subcategory", "General")), None))
    for (cat, sub), t in sorted(plan_filters(conn, pid, settings).items(), key=lambda kv: -kv[1]["emails"]):
        label = safe_name(f["gmail_label_template"], cat, sub)
        senders = sorted(t["senders"], key=lambda s: -s[1])
        chunk, size = [], 0
        for s, n in senders:
            if chunk and (len(chunk) >= f["max_senders_per_filter"] or size + len(s) + 4 > 1200):
                entries.append((f"{cat} / {sub}", gmail_query([c for c, _ in chunk if "@" not in c], [c for c, _ in chunk if "@" in c]), label, sum(x for _, x in chunk)))
                chunk, size = [], 0
            chunk.append((s, n))
            size += len(s) + 4
        if chunk:
            entries.append((f"{cat} / {sub}", gmail_query([c for c, _ in chunk if "@" not in c], [c for c, _ in chunk if "@" in c]), label, sum(x for _, x in chunk)))
    return entries


def filters_gmail_md(entries, now, settings, pid):
    lines = [f"# Suggested Gmail filters for {nice(pid)}", "", f"_Updated {now}_", "",
             "Fastest way: import `gmail-filters-" + pid + ".xml` (Gmail > Settings > See all settings > Filters and Blocked Addresses > Import filters).",
             "Gmail creates the labels for you. Filters apply to new mail; when importing, tick 'Apply to matching conversations' to sort what is already there.",
             "They do not archive anything, so mail still lands in your inbox with a label. Edit the XML if you want 'Skip the Inbox'.",
             "Gmail finds whole words: a rule for the subject 'invoice' also finds 'invoices' in the app, but not in Gmail.", ""]
    notes = notes_md(user_rule_filters(pid, gmail_rule)[1])
    if not entries:
        return "\n".join(lines + ["No filters to suggest yet. Import and sort some mail first."] + notes + [""])
    lines += ["## Labels", ""] + [f"- `{lab}`" for lab in sorted({e[2] for e in entries})] + ["", "## Filters", ""]
    for title, query, label, covered in entries:
        lines += [f"### {title}", "" + (f"Matches about {covered:,} existing emails." if covered else "From your own rules."), "",
                  f"Search: {code(query)}", f"Apply label: `{label}`", ""]
    return "\n".join(lines + notes[1:]) + "\n"


def gmail_xml(entries):
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out = ["<?xml version='1.0' encoding='UTF-8'?>",
           "<feed xmlns='http://www.w3.org/2005/Atom' xmlns:apps='http://schemas.google.com/apps/2006'>", "\t<title>Mail Filters</title>"]
    for i, (_title, query, label, _c) in enumerate(entries, 1):
        out += ["\t<entry>", "\t\t<category term='filter'></category>", "\t\t<title>Mail Filter</title>",
                f"\t\t<id>tag:mail.google.com,2008:filter:sorter{i}</id>", f"\t\t<updated>{stamp}</updated>", "\t\t<content></content>",
                f"\t\t<apps:property name='hasTheWord' value={quoteattr(query)}/>",
                f"\t\t<apps:property name='label' value={quoteattr(label)}/>", "\t</entry>"]
    out.append("</feed>")
    return "\n".join(out) + "\n"


# ---------- progress, categories, risk ----------

def progress_md(conn, account, now):
    q = lambda sql, *p: conn.execute(sql, p).fetchone()[0]
    total = q("SELECT COUNT(*) FROM emails WHERE account=?", account)
    kinds = {k: q("SELECT COUNT(*) FROM emails WHERE account=? AND source=?", account, k) for k in ("rule", "user", "ai", "manual")}
    classified = q("SELECT COUNT(*) FROM emails WHERE account=? AND category IS NOT NULL", account)
    low = q("SELECT COUNT(*) FROM emails WHERE account=? AND category IS NOT NULL AND confidence < 0.6", account)
    risky = q("SELECT COUNT(*) FROM emails WHERE account=? AND risk_level>0 AND risk_ack=0", account)
    lines = [f"# {nice(account)} sort progress", "", f"_Updated {now}_", "",
             f"`{bar(classified, total)}`  {classified:,} of {total:,} emails sorted", "",
             "| | Emails |", "|---|---:|", f"| Imported | {total:,} |", f"| Sorted by built-in rules | {kinds['rule']:,} |",
             f"| Sorted by your rules | {kinds['user']:,} |", f"| Sorted by AI | {kinds['ai']:,} |", f"| Sorted by hand | {kinds['manual']:,} |",
             f"| Not sorted yet | {total - classified:,} |", f"| Low confidence (under 0.6) | {low:,} |",
             f"| Urgent emails not yet marked handled | {risky:,} |", "", "## Steps", "",
             "| Step | Status | Progress | Last message | Updated |", "|---|---|---|---|---|"]
    jobs = {r["key"]: r for r in conn.execute("SELECT * FROM jobs")}
    for name, label in (("import", "1. Import"), ("rules", "2. Rules and risk"), ("ai", "3. AI sort"), ("report", "4. Reports")):
        j = jobs.get(f"{account}:{name}") or jobs.get(f"all:{name}")
        if j:
            lines.append(f"| {label} | {j['status']} | {j['done']:,}/{j['total']:,} | {one_line(j['message'])} | {j['updated']} |")
        else:
            lines.append(f"| {label} | not run | | | |")
    review = conn.execute("SELECT group_key, COUNT(*) n FROM emails WHERE account=? AND category IS NOT NULL AND confidence < 0.6 "
                          "GROUP BY group_key ORDER BY n DESC LIMIT 15", (account,)).fetchall()
    if review:
        lines += ["", "## Worth a look (low-confidence senders)", ""] + [f"- {one_line(r['group_key'])} ({r['n']:,})" for r in review]
    return "\n".join(lines) + "\n"


def categories_md(conn, account, now):
    rows = conn.execute("SELECT category, subcategory, group_key, COUNT(*) n FROM emails WHERE account=? AND category IS NOT NULL "
                        "GROUP BY category, subcategory, group_key", (account,)).fetchall()
    tree = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
    for r in rows:
        tree[one_line(r["category"])][one_line(r["subcategory"])][one_line(r["group_key"])] += r["n"]
    totals = {c: sum(n for senders in s.values() for n in senders.values()) for c, s in tree.items()}
    unsorted = conn.execute("SELECT COUNT(*) FROM emails WHERE account=? AND category IS NULL", (account,)).fetchone()[0]
    lines = [f"# {nice(account)} categories", "", f"_Updated {now}_", ""]
    for cat in sorted(totals, key=totals.get, reverse=True):
        lines += [f"## {cat} ({totals[cat]:,})", ""]
        subs = {s: sum(v.values()) for s, v in tree[cat].items()}
        for sub in sorted(subs, key=subs.get, reverse=True):
            top = ", ".join(f"{k} ({n:,})" for n, k in sorted(((n, k) for k, n in tree[cat][sub].items()), reverse=True)[:3])
            lines.append(f"- **{sub}** ({subs[sub]:,}): {top}")
        lines.append("")
    lines.append(f"## Not sorted yet ({unsorted:,})")
    return "\n".join(lines) + "\n"


def risk_md(conn, now, settings):
    labels = (read_json(CONFIG_DIR / "risk.json", {}) or {}).get("types", {})
    rows = conn.execute("SELECT account, ts, from_addr, subject, risk_level, risk_types, risk_reasons, risk_ack FROM emails "
                        "WHERE risk_level>0 ORDER BY risk_ack, risk_level DESC, ts DESC").fetchall()
    open_rows = [r for r in rows if not r["risk_ack"]]
    lines = ["# Urgent emails", "", f"_Updated {now}_", "",
             f"{len(open_rows):,} not yet marked handled ({len(rows) - len(open_rows):,} handled).", ""]
    by_type = defaultdict(int)
    for r in open_rows:
        for t in json.loads(r["risk_types"] or "[]"):
            by_type[t] += 1
    if by_type:
        lines += ["| Type | Open |", "|---|---:|"] + [f"| {one_line(labels.get(t, t))} | {n:,} |" for t, n in sorted(by_type.items(), key=lambda kv: -kv[1])] + [""]
    for lv in (3, 2, 1):
        group = [r for r in open_rows if r["risk_level"] == lv][:40]
        if not group:
            continue
        lines += [f"## {LEVEL[lv].capitalize()}", ""]
        for r in group:
            day = time.strftime("%Y-%m-%d", time.gmtime(r["ts"])) if r["ts"] else "no date"
            lines.append(f"- {day} [{r['account']}] {one_line(r['from_addr'])}: {one_line(r['subject'])}  \n  _{one_line(r['risk_reasons'])}_")
        lines.append("")
    return "\n".join(lines) + "\n"


def filters_generic_md(conn, settings, now, pid):
    """Outlook / Betterbird: no importable format here, so a sender-to-folder table to build rules from."""
    targets = plan_filters(conn, pid, settings)
    lines = [f"# Suggested folders and rules for {nice(pid)}", "", f"_Updated {now}_", "",
             "Create a folder for each line, then add a rule that moves mail from these senders into it",
             "(Outlook: Home > Rules > Manage Rules. Betterbird: Tools > Message Filters).", ""]
    if not targets:
        return "\n".join(lines + ["No suggestions yet. Import and sort some mail first.", ""])
    for (cat, sub), t in sorted(targets.items(), key=lambda kv: -kv[1]["emails"]):
        senders = sorted(t["senders"], key=lambda s: -s[1])
        lines += [f"## {cat} / {sub}  ({t['emails']:,} emails)", "", ", ".join(code(s) for s, _ in senders[:60]), ""]
    return "\n".join(lines) + "\n"


_RUN_LOCK = __import__("threading").RLock()


def aliases_md(conn, settings, now, pid):
    """Which address each email was sent to, nested under the main address, with a Proton filter per busy alias."""
    import aliases
    o = aliases.overview(pid)
    items = [i for i in o["aliases"] if i["address"]]
    f = settings["filters"]
    lines = [f"# Aliases for {nice(pid)}", "", f"_Updated {now}_", ""]
    if not items:
        return "\n".join(lines + ["No aliases found yet. Import mail and press Run rules, or add addresses on the profile.", ""])
    main = o["primary"]
    total = sum(i["count"] for i in items)
    lines += [f"Main address: **{one_line(main or 'not set')}**. {len(items)} addresses deliver to this mailbox, "
              f"{total:,} emails traced to one of them" + (f", {o['unassigned']:,} could not be traced." if o["unassigned"] else "."), "",
              "| Address | Emails | Sent | Last mail | Mostly | From |", "|---|---:|---:|---|---|---|"]
    ordered = sorted(items, key=lambda i: (i["address"] != main, -i["count"]))
    for i in ordered:
        addr = one_line(i["address"])
        mark = "**" + addr + "** (main)" if i["address"] == main else "↳ " + addr
        cats = ", ".join(one_line(c) for c, _ in i["categories"][:2]) or "-"
        snd = ", ".join(one_line(s) for s, _ in i["senders"][:2]) or "-"
        lines.append(f"| {mark} | {i['count']:,} | {i['sent']:,} | {aliases.ago(i['last'])} | {cats} | {snd} |")
    one = [i for i in items if i["address"] != main and i["received"] >= 3 and i["senders"] and i["senders"][0][1] >= 0.9 * i["received"]]
    if one:
        lines += ["", "## Aliases that serve one sender", "",
                  "These look like one alias per service. If you stop using the service, the alias can be disabled."]
        lines += [f"- {code(i['address'])} - {one_line(i['senders'][0][0])} ({i['received']:,} emails)" for i in one]
    dormant = [i for i in items if i["address"] != main and i["last"] and i["last"] < time.time() - 365 * 86400]
    if dormant:
        lines += ["", "## Quiet for over a year", ""] + [f"- {code(i['address'])} - last mail {aliases.ago(i['last'])}" for i in dormant]
    if kind_of(pid) == "proton":
        picks = []
        for i in ordered:
            if i["address"] == main or not safe_sender(i["address"]) or i["received"] < f["min_emails"] or not i["categories"]:
                continue
            cat = i["categories"][0]
            conn_n = conn.execute("SELECT subcategory, COUNT(*) n FROM emails WHERE account=? AND alias=? AND category=? AND folder NOT IN ('sent','drafts') "
                                  "GROUP BY subcategory ORDER BY n DESC LIMIT 1", (pid, i["address"], cat[0])).fetchone()
            if cat[1] >= f["dominance"] * i["received"] and conn_n:
                picks.append((i, cat[0], conn_n[0]))
        if picks:
            lines += ["", "## Filters by alias", "",
                      "An alias with one main kind of mail can be filed by the address it was sent to. In Proton Mail: Settings > Filters > "
                      "Add filter > Add Sieve filter. Create the folder first.", ""]
            for i, cat, sub in picks:
                folder = safe_name(f["proton_folder_template"], cat, sub)
                lines += [one_line(f"### {i['address']} → {cat} / {sub}"), ""]
                lines += ["```sieve", 'require ["fileinto"];', f"# alias {one_line(i['address'])}",
                          f'if anyof (address :is "to" {sieve_str(i["address"])}, header :contains "x-original-to" {sieve_str(i["address"])}) {{',
                          f"    fileinto {sieve_str(folder)};", "}", "```", ""]
    return "\n".join(lines) + "\n"


def services_md(now, pid):
    import services
    o = services.overview(pid)
    prov = {"google": "Google", "apple": "Apple", "facebook": "Facebook", "github": "GitHub", "microsoft": "Microsoft"}
    lines = [f"# Accounts linked to {nice(pid)}", "", f"_Updated {now}_", ""]
    if not o["items"]:
        return "\n".join(lines + ["No accounts found yet. Import mail and press Run rules.", ""])
    by = {}
    for i in o["items"]:
        by.setdefault(i["confidence"], []).append(i)
    lines += [f"{len(o['items'])} accounts: {len(by.get('signup', []))} with signup mail, {len(by.get('activity', []))} from account mail "
              f"(password resets, receipts, sign-in alerts), {len(by.get('grant', []))} known only from a Google/Facebook/GitHub alert.", "",
              "| Service | Evidence | Since | Address used | Signs in with |", "|---|---|---|---|---|"]
    for i in o["items"]:
        since = time.strftime("%Y-%m-%d", time.localtime(i["first"])) if i["first"] else "-"
        ways = ", ".join(prov.get(m["provider"], m["provider"]) + (f" ({'likely ' if m['probable'] else ''}{nice(m['via'])})" if m["via"] else "") for m in i["methods"]) or "-"
        lines.append(one_line(f"| {i['name']}{' (' + i['domain'] + ')' if i['domain'] else ''} | {i['confidence']} | {since} | {i['alias'] or '-'} | {ways} |"))
    return "\n".join(lines) + "\n"


def run(accounts=None, job_key=None):
    with _RUN_LOCK:   # several profiles may finish at once; the shared RISK file is written one at a time
        return _run(accounts, job_key)


def _run(accounts=None, job_key=None):
    accounts = accounts or profile_ids()
    settings = load_settings()
    out = output_dir()
    out.mkdir(parents=True, exist_ok=True)
    now = time.strftime("%Y-%m-%d %H:%M")
    if job_key:
        set_job(job_key, total=len(accounts) * 3 + 1, done=0, message="Writing reports")
    conn = connect()
    done = 0
    written = []
    for acct in accounts:
        common.write_output(f"PROGRESS-{acct}.md", progress_md(conn, acct, now))
        common.write_output(f"CATEGORIES-{acct}.md", categories_md(conn, acct, now))
        kind = kind_of(acct)
        if kind == "proton":
            common.write_output(f"FILTERS-{acct}.md", filters_proton_md(conn, settings, now, acct))
        elif kind == "gmail":
            entries = gmail_entries(conn, settings, acct)
            common.write_output(f"FILTERS-{acct}.md", filters_gmail_md(entries, now, settings, acct))
            common.write_output(f"gmail-filters-{acct}.xml", gmail_xml(entries))
        else:
            common.write_output(f"FILTERS-{acct}.md", filters_generic_md(conn, settings, now, acct))
        try:
            if conn.execute("SELECT 1 FROM emails WHERE account=? AND alias IS NOT NULL LIMIT 1", (acct,)).fetchone():
                common.write_output(f"ALIASES-{acct}.md", aliases_md(conn, settings, now, acct))
            common.write_output(f"ACCOUNTS-{acct}.md", services_md(now, acct))
        except Exception:
            pass   # the alias and account reports are extra; never block the other reports
        written.append(acct)
        done += 3
        if job_key:
            set_job(job_key, done=done)
    common.write_output("RISK.md", risk_md(conn, now, settings))
    conn.close()
    if job_key:
        set_job(job_key, done=done + 1, message=f"Wrote reports for {', '.join(written)} to {out}")
