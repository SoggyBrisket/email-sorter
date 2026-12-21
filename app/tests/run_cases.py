"""Regression check for the rule files.  Run:  python tests/run_cases.py

Each case in cases.json is a made-up email with the category/risk it should get.
Edit the rules, run this, and see what broke. Add your own cases as you go.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import RiskSet, RuleSet, prepare  # noqa: E402
from mailparse import FREEMAIL, reg_domain  # noqa: E402
from email.utils import parseaddr  # noqa: E402


def make_row(case, account="proton"):
    name, addr = parseaddr(case["f"])
    addr = addr.lower()
    domain = addr.rpartition("@")[2]
    unsub = int(bool(case.get("u")))
    return {"id": 0, "account": account, "from_addr": addr, "from_name": name, "from_domain": domain,
            "subject": case["s"], "snippet": case.get("b", ""), "list_id": "", "labels": json.dumps(case.get("l", [])),
            "folder": "inbox", "has_unsub": unsub, "has_attach": 0, "has_cal": 0, "is_reply": int(bool(case.get("reply"))),
            "is_bulk": unsub, "is_auto": 0, "auth": "none"}


def evaluate(cases, account="proton"):
    rs, risk = RuleSet(account), RiskSet()
    bad = []
    for c in cases:
        e = prepare(make_row(c, account))
        m = rs.first_match(e)
        got = f"{m.category}/{m.sub}" if m else None
        # a match below 0.6 confidence is "left for the AI step"
        confident = got if (m and m.conf >= 0.6) else None
        lv, types, _ = risk.evaluate(e)
        want, want_risk = c["x"], c["r"]
        cat_ok = (want == got) if want else (confident is None)
        risk_ok = (want_risk in types) if want_risk else (lv == 0)
        if not (cat_ok and risk_ok):
            bad.append((c, got, m.id if m else None, types))
    return bad


def main():
    cases = json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))
    errors = RuleSet().errors + RiskSet().errors
    for err in errors:
        print("RULE ERROR:", err)
    bad = evaluate(cases)
    for c, got, rid, types in bad:
        print(f"FAIL  {c['f'][:48]:48} | {c['s'][:55]}")
        print(f"      want {c['x']} / risk {c['r']}   got {got} [{rid}] / risk {types}")
    print(f"\n{len(cases) - len(bad)} of {len(cases)} cases pass")
    sys.exit(1 if bad or errors else 0)


if __name__ == "__main__":
    main()
