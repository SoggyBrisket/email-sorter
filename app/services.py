"""Accounts linked to your email: which online services you signed up to with it, and how you sign in.

Found from the mail itself, nothing is sent anywhere:
  * signup mail   "Welcome to ...", "Confirm your email", "Your account has been created" -> an account exists (high confidence)
  * account mail  password resets, sign-in alerts, security codes, receipts, terms updates -> an account probably exists
  * sign-in method  a service saying "Sign in with Google/Apple/Facebook/GitHub", an Apple "Hide My Email" relay address,
                    or a provider telling you "<service> was granted access to your Google Account" (a Google security alert)
Provider alerts in one profile are matched to services found in the others, so a Spotify account in your Proton
profile that signs in with the Google account of your Gmail profile shows that link.
"""
import re
import time
from collections import Counter, defaultdict

from common import connect, kv_get, kv_set, profile_ids

SIGNUP_STRONG = re.compile(
    r"confirm your (e-?mail|account|registration|subscription|address)|verify your (e-?mail|account|address)|activate your account|"
    r"account (has been |was )?(created|activated|registered|set up)|your new .{0,30}account|complete your (registration|sign-?up)|"
    r"registration (confirm|complete|successful)|you(?:'|’)re (now )?(registered|signed up|all set)|you are (now )?(registered|signed up)|"
    r"(thanks|thank you) for (signing up|registering|creating|joining)|finish (setting up|signing up|creating)|set up your account|"
    r"(created|creating) your .{0,30}account|welcome to your new|e-?mail verification|please verify|verify your email", re.I)
SIGNUP_WEAK = re.compile(r"^\W*(welcome(?! back)|get started|getting started|you(?:'|’)re in\b|thanks for joining)", re.I)
ACTIVITY = re.compile(
    r"reset your password|password (reset|changed|was changed|has been changed)|new (sign-?in|login|device)|sign-?in (attempt|from|alert|detected)|"
    r"log-?in (attempt|alert)|security (alert|code)|verification code|login code|one-time (code|password)|two-factor|\b2fa\b|"
    r"your (receipt|order|invoice|payment|subscription|membership|statement)|terms (of service|and conditions|of use)|privacy (policy|notice) (update|change)|"
    r"account (statement|summary|activity|security)", re.I)

METHODS = {
    "google": re.compile(r"sign(?:ed|ing)?[ -]?in (?:with|using|via) google|log(?:ged|ging)?[ -]?in (?:with|using|via) google|continue with google|"
                         r"(?:signed up|registered|created)[^.]{0,30}(?:with|using) (?:your )?google", re.I),
    "apple": re.compile(r"sign(?:ed|ing)?[ -]?in (?:with|using) apple|hide my email|privaterelay\.appleid\.com", re.I),
    "facebook": re.compile(r"log(?:ged|ging)?[ -]?in (?:with|using) facebook|sign(?:ed|ing)?[ -]?in (?:with|using) facebook|continue with facebook|connected (?:with|to) facebook", re.I),
    "github": re.compile(r"sign(?:ed|ing)?[ -]?in (?:with|using) github|log(?:ged|ging)?[ -]?in (?:with|using) github", re.I),
    "microsoft": re.compile(r"sign(?:ed|ing)?[ -]?in (?:with|using) microsoft|log(?:ged|ging)?[ -]?in (?:with|using) microsoft", re.I),
}
PROVIDER_NAMES = {"google": "Google", "apple": "Apple", "facebook": "Facebook", "github": "GitHub", "microsoft": "Microsoft"}

NAME = r"([A-Z0-9][\w&'.-]*(?: [A-Za-z0-9][\w&'.-]*){0,3})"
GRANTS = {   # provider -> (sender test, regexes whose group 1 is the service name)
    "google": (lambda r: r["from_addr"].endswith("@accounts.google.com") or (r["reg_domain"] == "google.com" and "security alert" in (r["subject"] or "").lower()),
               [re.compile(NAME + r" (?:was|has been) granted access to your Google Account"),
                re.compile(r"(?:signed in to|sign-in to|sign in to) " + NAME + r" with Google", re.I),
                re.compile(r"(?:you|You) (?:allowed|gave|granted) " + NAME + r" (?:access|permission)")]),
    "facebook": (lambda r: r["reg_domain"] in ("facebookmail.com", "facebook.com"),
                 [re.compile(r"(?:logged|signed|log|sign) in to " + NAME + r" with Facebook", re.I),
                  re.compile(r"connected " + NAME + r" to your Facebook", re.I)]),
    "github": (lambda r: r["reg_domain"] == "github.com",
               [re.compile(r"(?:OAuth application|application)[: ]+\"?" + NAME + r"\"? (?:with|was recently|has been)[^.]{0,60}authori[sz]ed", re.I),
                re.compile(r"authori[sz]ed (?:the )?(?:OAuth )?(?:application )?\"?" + NAME + r"\"? (?:OAuth|application|to access)", re.I)]),
    "apple": (lambda r: r["reg_domain"] == "apple.com",
              [re.compile(r"(?:Sign in with Apple|Hide My Email) (?:for|with) " + NAME, re.I)]),
}
SKIP_DOMAINS = {"google.com", "gmail.com", "googlemail.com", "facebookmail.com", "facebook.com", "apple.com", "proton.me", "protonmail.com", "pm.me",
                "simplelogin.io", "simplelogin.com", "outlook.com", "hotmail.com", "live.com", "microsoft.com", "yahoo.com", "icloud.com"}
SKIP_PROVIDER_SENDERS = {"google.com", "facebookmail.com", "facebook.com", "apple.com"}
CLEAN = re.compile(r"\b(no-?reply|noreply|team|support|notifications?|accounts?|security|mailer|info|hello|the)\b", re.I)


def norm(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def label_of(domain):
    return (domain or "").split(".")[0]


def display_name(names, domain):
    for n, _ in names.most_common(4):
        n = CLEAN.sub("", n or "").strip(" -_,.")
        if 2 <= len(n) <= 40 and "@" not in n:
            return n
    return label_of(domain).title()


def name_matches(grant_name, label):
    g = norm(grant_name)
    return bool(g and label and (g == label or (len(label) >= 4 and label in g) or (len(g) >= 4 and g in label)))


def compute(pid, job_key=None):
    """Scan one profile and store what was found. Returns the number of accounts."""
    conn = connect(check=False)
    rows = conn.execute("SELECT id, ts, from_addr, from_name, group_key, reg_domain, subject, snippet, alias, rcpts FROM emails "
                        "WHERE account=? AND folder NOT IN ('sent','drafts','spam','trash','removed') AND from_addr != '' ORDER BY ts, id", (pid,)).fetchall()
    conn.close()
    svc, grants = {}, []
    for r in rows:
        subj, snip = r["subject"] or "", r["snippet"] or ""
        blob = subj + " " + snip[:500]
        dom = r["reg_domain"] or ""
        for prov, (test, regs) in GRANTS.items():
            if test(r):
                for rg in regs:
                    m = rg.search(blob)
                    if m:
                        words = m.group(1).split()
                        for k in range(len(words) - 1, -1, -1):   # keep only what follows the account address / "Security alert"
                            if "@" in words[k]:
                                words = words[k + 1:]
                                break
                        while words and words[0].lower().strip(":.,") in ("security", "alert", "google"):
                            words = words[1:]
                        name = " ".join(words).strip()
                        if name and norm(name) not in ("your", "google", "facebook", "github", "apple"):
                            grants.append({"provider": prov, "name": name, "key": norm(name), "id": r["id"], "ts": r["ts"]})
                        break
        if dom in SKIP_PROVIDER_SENDERS or not dom or "@" in (r["group_key"] or "") or dom in SKIP_DOMAINS:
            continue
        s = svc.setdefault(dom, {"domain": dom, "first": r["ts"], "last": r["ts"], "n": 0, "names": Counter(), "alias": Counter(), "signup": None,
                                 "activity": 0, "methods": {}, "seen": 0, "act_id": None})
        s["n"] += 1
        s["last"] = r["ts"] or s["last"]
        if r["from_name"]:
            s["names"][r["from_name"]] += 1
        if r["alias"]:
            s["alias"][r["alias"]] += 1
        strong = SIGNUP_STRONG.search(subj)
        weak = SIGNUP_WEAK.search(subj) and s["seen"] < 3
        if (strong or weak) and s["signup"] is None:
            s["signup"] = {"id": r["id"], "subject": subj[:160], "ts": r["ts"], "alias": r["alias"], "strong": bool(strong)}
        elif strong and s["signup"] and not s["signup"]["strong"]:
            s["signup"] = {"id": r["id"], "subject": subj[:160], "ts": r["ts"], "alias": r["alias"], "strong": True}
        if ACTIVITY.search(subj):
            s["activity"] += 1
            s["act_id"] = s["act_id"] or r["id"]
        for prov, rg in METHODS.items():
            if prov not in s["methods"] and (rg.search(blob) or (prov == "apple" and "privaterelay.appleid.com" in (r["rcpts"] or ""))):
                s["methods"][prov] = {"provider": prov, "id": r["id"], "via": None, "how": "the service's own mail says so", "probable": False}
        s["seen"] += 1
    items, used = [], set()
    for dom, s in svc.items():
        if not s["signup"] and not s["activity"]:
            continue
        label = label_of(dom)
        for g in grants:
            if name_matches(g["name"], label) and g["provider"] not in s["methods"]:
                s["methods"][g["provider"]] = {"provider": g["provider"], "id": g["id"], "via": pid, "how": f"{PROVIDER_NAMES[g['provider']]} alert in this mailbox", "probable": False}
                used.add(g["key"])
            elif name_matches(g["name"], label):
                used.add(g["key"])
        sg = s["signup"]
        items.append({"key": dom, "name": display_name(s["names"], dom), "domain": dom, "confidence": "signup" if sg else "activity",
                      "first": sg["ts"] if sg else s["first"], "last": s["last"], "count": s["n"],
                      "signup_id": sg["id"] if sg else s["act_id"], "signup_subject": sg["subject"] if sg else "",
                      "alias": (sg or {}).get("alias") or (s["alias"].most_common(1)[0][0] if s["alias"] else None),
                      "aliases": [a for a, _ in s["alias"].most_common(4)], "methods": list(s["methods"].values())})
    seen_g = set()
    for g in grants:   # a provider alert for a service we found no mail from: the account exists anyway
        if g["key"] in used or (g["provider"], g["key"]) in seen_g:
            continue
        seen_g.add((g["provider"], g["key"]))
        items.append({"key": "grant:" + g["key"], "name": g["name"], "domain": "", "confidence": "grant", "first": g["ts"], "last": g["ts"], "count": 0,
                      "signup_id": g["id"], "signup_subject": f"{PROVIDER_NAMES[g['provider']]}: {g['name']} was given access", "alias": None, "aliases": [],
                      "methods": [{"provider": g["provider"], "id": g["id"], "via": pid, "how": f"{PROVIDER_NAMES[g['provider']]} alert in this mailbox", "probable": False}]})
    items.sort(key=lambda i: (i["first"] or 0))
    kv_set(f"{pid}:services", {"at": int(time.time()), "items": items, "grants": grants[:500]})
    return len(items)


def overview(pid):
    data = kv_get(f"{pid}:services", None) or {"at": None, "items": [], "grants": []}
    items = [dict(i, methods=[dict(m) for m in i["methods"]]) for i in data["items"]]
    others = {o: (kv_get(f"{o}:services", None) or {}).get("grants", []) for o in profile_ids() if o != pid}
    for it in items:   # a Google/Apple/... alert in ANOTHER profile naming this service: probably how this account signs in
        label = label_of(it["domain"]) if it["domain"] else it["key"].replace("grant:", "")
        have = {m["provider"] for m in it["methods"]}
        for o, gl in others.items():
            for g in gl:
                if g["provider"] not in have and name_matches(g["name"], label):
                    it["methods"].append({"provider": g["provider"], "id": g["id"], "via": o, "how": f"{PROVIDER_NAMES[g['provider']]} alert in another profile", "probable": True})
                    have.add(g["provider"])
    return {"at": data["at"], "items": items}
