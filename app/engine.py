"""Rule engine: compiles the JSON rule files into fast matchers.

Conditions inside a rule's "match" are ANDed; a list of values inside one
condition is ORed. "exclude" holds conditions that veto the rule.

  subject_contains / subject_regex     text in the subject
  from_contains / from_regex           sender address
  name_contains / name_regex           sender display name
  domain_is                            domain or any subdomain of it
  domain_suffix / domain_contains      e.g. ".edu", "bank"
  local_is / local_contains / local_regex   the part before the @
  body_contains / body_regex           first ~800 characters of the body
  any_contains / any_regex             subject + body preview
  list_id_contains
  has_unsubscribe, has_attachment, has_calendar, is_reply, is_bulk, is_auto, freemail   true/false
  labels_any / labels_none             Gmail labels (or Proton label ids)
  folder_is                            inbox, archive, sent, drafts, trash, spam
  auth                                 "pass" | "fail" | "none"
  account                              profile id or kind ("proton", "gmail", "outlook", "imap")
"""
import json
import re

from common import CONFIG_DIR, read_json
from mailparse import FREEMAIL

TIER_USER, TIER_DEFAULT = 0, 5
FLAG_KEYS = {"has_unsubscribe": "has_unsub", "has_attachment": "has_attach", "has_calendar": "has_cal",
             "is_reply": "is_reply", "is_bulk": "is_bulk", "is_auto": "is_auto"}
REGEX_KEYS = {"subject_regex": "subject", "from_regex": "from_addr", "name_regex": "from_name",
              "local_regex": "local", "body_regex": "snippet", "any_regex": "text"}
CONTAINS_KEYS = {"subject_contains": "subject", "from_contains": "from_addr", "name_contains": "from_name",
                 "local_contains": "local", "body_contains": "snippet", "any_contains": "text",
                 "list_id_contains": "list_id", "domain_contains": "domain"}
ALL_KEYS = set(REGEX_KEYS) | set(CONTAINS_KEYS) | set(FLAG_KEYS) | {
    "domain_is", "domain_suffix", "local_is", "freemail", "labels_any", "labels_none", "folder_is", "auth", "account"}


def _as_list(v):
    return list(v) if isinstance(v, (list, tuple)) else [v]


def compile_cond(cond):
    """Turn a conditions dict into a function(e) -> bool."""
    checks = []
    for key, val in cond.items():
        if key not in ALL_KEYS:
            raise ValueError(f"unknown condition '{key}'")
        if key in CONTAINS_KEYS:
            words = [str(w) for w in _as_list(val) if str(w)]
            rx, field = re.compile("|".join(re.escape(w) for w in words), re.I), CONTAINS_KEYS[key]
            checks.append(lambda e, rx=rx, f=field: rx.search(e[f]) is not None)
        elif key in REGEX_KEYS:
            rx, field = re.compile("|".join(f"(?:{p})" for p in _as_list(val)), re.I), REGEX_KEYS[key]
            checks.append(lambda e, rx=rx, f=field: rx.search(e[f]) is not None)
        elif key in FLAG_KEYS:
            want, field = bool(val), FLAG_KEYS[key]
            checks.append(lambda e, w=want, f=field: bool(e[f]) == w)
        elif key == "domain_is":
            doms = {str(d).lower() for d in _as_list(val)}
            checks.append(lambda e, d=doms: any(x in d for x in e["chain"]))
        elif key == "domain_suffix":
            suf = tuple(str(s).lower() for s in _as_list(val))
            checks.append(lambda e, s=suf: e["domain"].endswith(s))
        elif key == "local_is":
            loc = {str(s).lower() for s in _as_list(val)}
            checks.append(lambda e, s=loc: e["local"] in s)
        elif key == "freemail":
            checks.append(lambda e, w=bool(val): (e["domain"] in FREEMAIL) == w)
        elif key == "labels_any":
            labs = {str(s).lower() for s in _as_list(val)}
            checks.append(lambda e, s=labs: not s.isdisjoint(e["labels_l"]))
        elif key == "labels_none":
            labs = {str(s).lower() for s in _as_list(val)}
            checks.append(lambda e, s=labs: s.isdisjoint(e["labels_l"]))
        elif key == "folder_is":
            fol = {str(s).lower() for s in _as_list(val)}
            checks.append(lambda e, s=fol: e["folder"] in s)
        elif key == "auth":
            checks.append(lambda e, w=str(val).lower(): e["auth"] == w)
        elif key == "account":
            checks.append(lambda e, w=str(val).lower(): w in (e["account"], e.get("kind")))
    if not checks:
        return lambda e: True
    if len(checks) == 1:
        return checks[0]
    return lambda e: all(c(e) for c in checks)


def _kind(pid):
    from common import kind_of
    return kind_of(pid)


def prepare(row):
    """Row from the emails table -> the dict the matchers read."""
    addr = (row["from_addr"] or "").lower()
    domain = (row["from_domain"] or "").lower()
    chain, d = [], domain
    while d:
        chain.append(d)
        d = d.partition(".")[2]
    try:
        labels = json.loads(row["labels"]) if row["labels"] else []
    except ValueError:
        labels = []
    subject, snippet = row["subject"] or "", row["snippet"] or ""
    return {
        "id": row["id"], "account": row["account"], "kind": _kind(row["account"]), "from_addr": addr, "from_name": row["from_name"] or "",
        "domain": domain, "chain": chain, "local": addr.partition("@")[0],
        "subject": subject, "snippet": snippet, "text": subject + "\n" + snippet,
        "list_id": (row["list_id"] or ""), "labels_l": {str(x).lower() for x in labels},
        "folder": row["folder"] or "inbox", "auth": row["auth"] or "none",
        **{k: row[k] or 0 for k in FLAG_KEYS.values()},
    }


class Rule:
    def __init__(self, raw, origin):
        self.raw, self.origin = raw, origin
        self.id = raw.get("id") or ""
        self.name = raw.get("name") or self.id
        self.category = raw.get("category") or ""
        self.sub = raw.get("subcategory") or "General"
        self.conf = float(raw.get("confidence", 0.8))
        self.tier = TIER_USER if origin == "user" else int(raw.get("tier", TIER_DEFAULT))
        match = raw.get("match") or {}
        self.fn = compile_cond(match)
        self.ex = compile_cond(raw["exclude"]) if raw.get("exclude") else None
        self.domains = {str(d).lower() for d in _as_list(match["domain_is"])} if "domain_is" in match else None

    def hits(self, e):
        return self.fn(e) and not (self.ex and self.ex(e))


def load_rule_file(name):
    data = read_json(CONFIG_DIR / name, None)
    if data is None:
        return []
    return data.get("rules", []) if isinstance(data, dict) else data


class RuleSet:
    """Ordered rules for one account: user rules, account rules, shared rules."""
    def __init__(self, account=None):
        self.rules, self.errors = [], []
        files = [("user", "rules_user.json")]
        from common import kind_of
        kind = kind_of(account) if account else None
        if kind:
            files.append((kind, f"rules_{kind}.json"))
        files.append(("common", "rules_common.json"))
        seen = set()
        for rank, (origin, fname) in enumerate(files):
            try:
                raws = load_rule_file(fname)
            except ValueError as exc:
                self.errors.append({"file": fname, "id": "", "error": str(exc)})
                continue
            for i, raw in enumerate(raws):
                if raw.get("enabled", True) is False:
                    continue
                accts = raw.get("accounts")
                if account and accts and account not in accts and kind not in accts:
                    continue
                try:
                    r = Rule(raw, origin)
                except Exception as exc:
                    self.errors.append({"file": fname, "id": raw.get("id", f"#{i + 1}"), "error": str(exc)})
                    continue
                if r.id in seen:
                    self.errors.append({"file": fname, "id": r.id, "error": "duplicate rule id"})
                r.rank = rank
                seen.add(r.id)
                self.rules.append(r)
        self.rules.sort(key=lambda r: (r.tier, r.rank))
        self.generic = [i for i, r in enumerate(self.rules) if r.domains is None]
        self.by_dom = {}
        for i, r in enumerate(self.rules):
            for d in (r.domains or ()):
                self.by_dom.setdefault(d, []).append(i)
        self._cache = {}

    def candidates(self, e):
        key = e["domain"]
        c = self._cache.get(key)
        if c is None:
            idx = set(self.generic)
            for d in e["chain"]:
                idx.update(self.by_dom.get(d, ()))
            c = self._cache[key] = sorted(idx)
        return c

    def first_match(self, e):
        for i in self.candidates(e):
            r = self.rules[i]
            if r.hits(e):
                return r
        return None

    def all_matches(self, e, limit=8):
        out = [r for r in self.rules if r.hits(e)]
        return out[:limit]


LEVELS = {"critical": 3, "high": 2, "medium": 1}
LEVEL_NAMES = {3: "critical", 2: "high", 1: "medium", 0: "none"}


class RiskSet:
    """Urgent-email detector. Runs on every email regardless of its category."""
    def __init__(self):
        data = read_json(CONFIG_DIR / "risk.json", {}) or {}
        self.errors, self.rules = [], []
        self.types = data.get("types", {})
        for i, raw in enumerate(data.get("rules", [])):
            if raw.get("enabled", True) is False:
                continue
            try:
                fn = compile_cond(raw.get("match") or {})
                ex = compile_cond(raw["exclude"]) if raw.get("exclude") else None
                self.rules.append((raw, fn, ex, LEVELS.get(raw.get("level", "medium"), 1)))
            except Exception as exc:
                self.errors.append({"file": "risk.json", "id": raw.get("id", f"#{i + 1}"), "error": str(exc)})
        self.brands = []
        for brand, doms in (data.get("brands") or {}).items():
            self.brands.append((re.compile(r"\b" + re.escape(brand) + r"\b", re.I), {d.lower() for d in doms}, brand))
        self.brand_level = LEVELS.get(data.get("brand_level", "medium"), 1)

    def evaluate(self, e):
        """-> (level, [types], [reasons])"""
        level, types, reasons = 0, [], []
        for raw, fn, ex, lv in self.rules:
            if fn(e) and not (ex and ex(e)):
                t = raw.get("type", raw.get("id", "risk"))
                if t not in types:
                    types.append(t)
                reasons.append(raw.get("label", t))
                level = max(level, lv)
        if level and e["auth"] == "fail":
            types.append("spoof_suspect")
            reasons.append("Failed sender checks (SPF/DKIM/DMARC): possible phishing")
            level = max(level, 2)
        for rx, doms, brand in self.brands:
            if e["domain"] and rx.search(e["from_name"]) and not any(d in doms for d in e["chain"]):
                types.append("lookalike_sender")
                reasons.append(f"Name says {brand} but sent from {e['domain']}")
                level = max(level, self.brand_level)
                break
        return level, types, reasons
