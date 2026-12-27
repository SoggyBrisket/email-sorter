"""Sign-in codes and links: when a new mail holds a one-time code, a "confirm your account" link or a "yes, sign me in" link, a small
window shows it at once, also while you work in another program.

Only unread mail that your mail server received in the last 30 minutes counts (less when the mail says its code ends sooner), however late it
reaches the app, so a first sync or a catch-up never opens windows for old mail. What was found is kept in memory only, until that time is
over, and forgotten when the app locks. Nothing is opened, followed or copied without your
click. Fake sign-in mail is a common trick, so the window always shows the sender's address and the site a link really goes to.
"""
import ipaddress
import re
import threading
import time
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

from mailparse import FREEMAIL, _decode, parse_bytes, reg_domain, sender_checks

LIFE = 1800            # seconds after the mail server received it. Older mail opens no window, and an open one drops its card then
MAX_CARDS = 5
MAX_MAIL = 3_000_000   # sign-in mail is small
MAX_MARKUP, MAX_TEXT = 300_000, 20_000


# ---------- the words of a mail ----------

BLOCKS = {"p", "div", "br", "tr", "td", "th", "table", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "blockquote", "center", "section", "pre"}
_INVISIBLE = dict.fromkeys([0xAD, 0x34F, 0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x2060, 0xFEFF])


# Comments, as a browser takes them: one that is never closed runs to the end. Python before 3.13 looks for that end again at every "<!--".
_COMMENT = re.compile(r"<!--(?:-?>|.*?(?:--!?>|\Z))", re.S)


class _Reader(HTMLParser):
    """Text with one line per block, and every link as [text, address, where it is in the pieces]."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.links, self.skip, self.link = [], [], "", None

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        if tag in ("script", "style", "title"):
            self.skip = tag
        elif tag == "a":
            self.link = [[], dict(attrs).get("href") or "", len(self.out)]
            self.links.append(self.link)
        elif tag == "img":
            self.handle_data(" " + (dict(attrs).get("alt") or "")[:100] + " ")   # a button is often a picture
        elif tag in BLOCKS:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if self.skip:
            self.skip = "" if tag == self.skip else self.skip
        elif tag == "a":
            self.link = None
        elif tag in BLOCKS:
            self.out.append("\n")

    def handle_data(self, data):
        if self.skip:
            return
        data = re.sub(r"\s+", " ", data)
        self.out.append(data)
        if self.link:
            self.link[0].append(data)


def _tidy(s):
    s = re.sub(r"[^\S\n]+", " ", s.translate(_INVISIBLE))
    return "\n".join(x.strip() for x in s.split("\n") if x.strip())


_URL = re.compile(r"https?://[^\s<>\"']{4,2000}", re.I)


def read(msg):
    """-> (text, [(link text, address, the words just before it)])"""
    plain = markup = ""
    for part in msg.walk():
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        if part.get_content_type() == "text/plain" and not plain:
            plain = _decode(part)[:MAX_MARKUP]
        elif part.get_content_type() == "text/html" and not markup:
            markup = _decode(part)[:MAX_MARKUP]
    if markup:
        r = _Reader()
        r.feed(_COMMENT.sub("", markup))
        r.close()
        text = _tidy("".join(r.out))[:MAX_TEXT]
        links = [(" ".join("".join(t).translate(_INVISIBLE).split())[:200], href, _tidy("".join(r.out[max(0, at - 12):at]))[-300:]) for t, href, at in r.links[:200]]
        if text:
            return text, links
    text = _tidy(plain)[:MAX_TEXT]
    return text, [(m.group().rstrip(".,;:!?)]"), m.group().rstrip(".,;:!?)]"), text[max(0, m.start() - 300):m.start()]) for m in list(_URL.finditer(text))[:200]]


# ---------- codes ----------

_KIND = r"(?:verification|verify|security|confirmation|log-?in|sign[- ]?in|sign[- ]?up|registration|one[- ]?time|single[- ]use|access|authentication|authenticator|authori[sz]ation|auth|activation|temporary|2fa|mfa|two[- ]factor|(?:2|two)[- ]step|magic)"
CODE_WORDS = re.compile(
    rf"\b{_KIND} (?:{_KIND} )?(?:code|pin|passcode)\b|\botp\b|\bpasscode\b|\bone[- ]time (?:pin|password|pass)\b"
    r"|\byour (?:[\w'’&.-]{1,20} ){0,3}code\b|\b(?:enter|use|type) (?:this|the|following|the following)(?: [\w'’-]{1,20}){0,2} (?:code|pin)\b"
    r"|(?:^|\n)(?:code|pin) ?:"
    r"|\b(?:best(?:ä|ae)tigungs|verifizierungs|sicherheits|einmal|anmelde|zugangs)-?code\b"
    r"|\bcode (?:de|d['’]) ?(?:v[ée]rification|s[ée]curit[ée]|confirmation|connexion|validation|authentification)\b"
    r"|\bc[óo]digo de (?:verificaci[óo]n|seguridad|confirmaci[óo]n|acceso|verifica[çc][ãa]o|seguran[çc]a|acesso|confirma[çc][ãa]o)\b"
    r"|\bcodice (?:di )?(?:verifica|sicurezza|conferma|accesso)\b|\b(?:verificatie|beveiligings|bevestigings)code\b", re.I)
# "your ... code" that is no sign-in code
OTHER_CODE = re.compile(r"\b(?:promo\w*|discount|coupon|voucher|gift|referral|refer|invit\w+|offer|rewards?|zip|postal|post|area|country|sort|swift|bar|qr|error|source|dress|tracking|"
                        r"booking|reservation|order|reference|product|item|tax|color|colour|morse|building|unlock)\b", re.I)
SHOP = re.compile(r"\b(?:promo code|discount code|coupon|voucher|gift card|at checkout|\d ?% off)\b", re.I)
# "confirmation code" and "authorization code" are also printed on bookings and card receipts
VAGUE = re.compile(r"\b(?:confirmation|authori[sz]ation|access|pin|code) ?(?:code|:)", re.I)
BOOKING = re.compile(r"\b(?:reservation|booking|flight|itinerary|boarding|hotel|check-?in|trip|guests?|appointment|receipt|invoice|total|amount|visa|mastercard|order (?:number|#|confirm\w+)|tickets?)\b", re.I)

_DIGITS = r"\d{3}[ -]\d{3}|\d{4}[ -]\d{4}|\d{4,8}"
TOKEN = re.compile(rf"(?<![\w@#$€£.,:/+&=%-])(?:{_DIGITS}|[A-Z]-\d{{4,8}}|[A-Z0-9]{{3,5}}-[A-Z0-9]{{3,5}}|[A-Za-z0-9]{{5,10}}|\d(?:\s\d){{3,7}})(?![\w@%/]|[.,:]\d|-\w)")
TOKEN_AFTER_COLON = re.compile(rf"[:#] ?({_DIGITS}|[A-Z]-\d{{4,8}}|[A-Z0-9]{{3,5}}-[A-Z0-9]{{3,5}}|[A-Z0-9]{{5,10}})(?![\w@%/]|[.,:]\d|-\w)")
BEFORE_BAD = re.compile(r"\b(?:phone|tel|call|text|order|invoice|ref|reference|ticket|case|account|ending(?: in)?|ends in|zip|suite|street|box|fax|customer|member|number|no|copyright|since|usd|eur|vat|id)\b[ .:#]*$|[©$€£] ?$", re.I)
AFTER_BAD = re.compile(r"^ ?(?:minutes?|mins?|hours?|days?|seconds?|digits?|characters?|usd|eur|points|people|street|st\b|ave|road|rd\b)", re.I)


def find_code(subject, text):
    """The one-time code of a mail, as written there, or ""."""
    whole = subject + "\n" + text
    words = []
    for m in CODE_WORDS.finditer(whole):
        if OTHER_CODE.search(m.group()) or OTHER_CODE.search(whole[max(0, m.start() - 14):m.start()].rpartition("\n")[2]):
            continue
        if VAGUE.search(m.group()) and BOOKING.search(whole[:3000]):
            continue
        words.append((m.start(), m.end()))
        if len(words) >= 40:
            break
    if not words:
        return ""
    best, found = 49, ""
    cands = [(m.start(), m.end()) for m in TOKEN.finditer(whole)] + [m.span(1) for m in TOKEN_AFTER_COLON.finditer(whole)]
    for a, b in cands[:400]:
        tok = whole[a:b]
        single = bool(re.fullmatch(r"\d(?:\s\d){3,7}", tok))   # every digit in a box of its own
        ls, le = whole.rfind("\n", 0, a) + 1, whole.find("\n", b)
        alone = whole[ls:a].strip() == "" and whole[b:le if le >= 0 else len(whole)].strip(" .") == ""
        if not any(c.isdigit() for c in tok):   # letters only: "BCD-FGH" on a line of its own, never an ordinary word
            if not (alone and "-" in tok and tok.isupper()):
                continue
        elif tok != tok.upper() and not alone:
            continue
        if not single and "\n" in tok:
            continue
        score = 0
        for s, e in words:
            if a >= e and a - e <= 250:
                score = max(score, 100 - (a - e) / 5)
            elif s >= b and s - b <= 60:
                score = max(score, 90 - (s - b) / 2)
        if not score:
            continue
        near = whole[max(0, a - 80):b + 80]
        if SHOP.search(near):
            continue
        score += 40 * alone + 5 * (a < len(subject))
        if re.fullmatch(r"(?:19|20)\d\d", tok) and not alone:
            score -= 60
        if BEFORE_BAD.search(whole[max(ls, a - 25):a]) or AFTER_BAD.match(whole[b:b + 14]):
            score -= 80
        if score > best:
            best, found = score, "".join(tok.split()) if single else tok
    return found


def to_copy(code):
    """What goes into the clipboard: "123 456" is typed as 123456, and the box for "G-123456" already shows the G-."""
    if re.fullmatch(r"[\d -]+", code):
        return re.sub(r"\D", "", code)
    m = re.fullmatch(r"[A-Z]-(\d{4,8})", code)
    return m.group(1) if m else code


# ---------- links ----------

_IN = r"(?:sign(?:ing)?|log(?:ging)?)[ -]?in"
_THING = r"(?:e-?mail|address|account|registration|sign[- ]?up|subscription|identity|membership|" + _IN + r"|device|browser|computer|it['’]?s (?:really )?you|it was you|new location)"
ASKS = re.compile(rf"\b(?:confirm|verify|validate|activate|authori[sz]e|approve|complete|finish)\b[^\n.]{{0,45}}\b{_THING}\b", re.I)
MAGIC = re.compile(rf"\b(?:magic|{_IN}|one[- ]time|secure) (?:link|url)\b|\b(?:link|button|url)\b[^\n.]{{0,60}}\bto (?:\w+ )?{_IN}\b|\b(?:click|tap|press)\b[^\n.]{{0,40}}\bto (?:\w+ )?{_IN}\b", re.I)
SHORT_LIVED = re.compile(r"\b(?:expires?|valid (?:for|until)|only be used once|used only once|can be used once|single[- ]use|one[- ]time)\b|\bdid(?:n['’]?t| not) (?:request|try|ask|make|initiate|attempt|sign)|\bif (?:this was(?:n['’]?t| not)|you did(?:n['’]?t| not))", re.I)
DO_CONFIRM = re.compile(r"^\W*(?:please |yes,? |click (?:here )?to |tap to )?(?:confirm|verify|validate|activate)\b|\b(?:complete|finish|continue)\b.{0,20}\b(?:sign[- ]?up|registration|setting up)", re.I)
DO_ALLOW = re.compile(r"^\W*(?:please |yes,? |click (?:here )?to |tap to )?(?:authori[sz]e|approve|allow)\b|\byes,? (?:it['’]?s|it was|this was|that was|this is) me\b|^\W*(?:it was|this was|that was|it['’]?s) me\b", re.I)
DO_SIGNIN = re.compile(rf"^\W*(?:click (?:here )?to |tap to |securely |continue to )?{_IN}\b", re.I)
PLAIN = re.compile(r"^\W*(?:click(?: here)?|here|(?:this|the) link|link|continue|get started|button|open)\W*$|^https?://", re.I)
NOT_LINK = re.compile(r"unsubscribe|opt[- ]?out|\bnot me\b|\bwasn['’]?t\b|\bdidn['’]?t\b|\bdon['’]?t\b|\bdeny\b|\breject\b|\bdecline\b|report|secure your|reset|(?:change|new|forgot\w*) (?:your )?password|privacy|terms|\bhelp\b|support|"
                      r"preferences|view (?:this|in)|\border\b|payment|purchase|booking|reservation|appointment|attendance|delivery|receipt|invoice|shipping|transaction|transfer|meeting|rsvp|refund|offer|\bsave\b", re.I)
PATH_WORDS = re.compile(r"verif|confirm|activat|validat|magic|auth|sign-?in|log-?in|token|one-?time|otp", re.I)
RESET = re.compile(r"\b(?:reset|forgot|forgotten|recover|change|new)\b.{0,20}\bpassword\b|\bpassword (?:reset|recovery|change)\b", re.I)


def find_link(subject, text, links):
    """The link that confirms a sign-up ("confirm") or lets somebody in ("signin"): (kind, link text, address) or None."""
    if RESET.search(subject):   # not asked for in the window; the most faked mail there is
        return None
    head = subject + "\n" + text[:6000]
    asks, magic, short = ASKS.search(head), MAGIC.search(head), SHORT_LIVED.search(text)
    if not asks and not magic:
        return None
    second = None
    for words, href, before in links:
        if not re.match(r"\s*https?:", href, re.I) or NOT_LINK.search(words if not words.lower().startswith("http") else ""):
            continue
        if len(words) <= 90:
            if DO_ALLOW.search(words) and asks:
                return "signin", words, href
            if DO_CONFIRM.search(words) and asks:
                return ("signin" if re.search(_IN + r"|device|it['’]?s", words, re.I) else "confirm"), words, href
            if DO_SIGNIN.search(words) and magic and short:
                return "signin", words, href
        if not second and PLAIN.search(words) and not RESET.search(before) and not re.search(r"unsubscribe|report|not you|privacy|help|support", before[-60:], re.I):
            says = before + " " + words
            is_url = words.lower().startswith("http")
            if (ASKS.search(says) or MAGIC.search(says) and short) and (not is_url or PATH_WORDS.search(urlsplit_or_none(href, "path") + " " + words)):
                second = ("signin" if MAGIC.search(says) and not ASKS.search(says) else "confirm"), words, href
    return second


def urlsplit_or_none(url, what):
    try:
        u = urlsplit(url)
        return u.path + "?" + u.query if what == "path" else u
    except ValueError:
        return "" if what == "path" else None


def safe_link(href):
    """-> (address to open, its site) or ("", "") for one that is written so that it shows another site than it opens.
    The site is put back into the address the way it is shown, so the browser cannot read it differently."""
    href = href.strip()
    if len(href) > 4000 or re.search(r"[\x00-\x20\x7f\\]", href):   # browsers read \ as / and drop line breaks; Python does not
        return "", ""
    u = urlsplit_or_none(href, "all")
    if not u or u.scheme not in ("http", "https") or not u.netloc or "@" in u.netloc or "%" in u.netloc:
        return "", ""
    try:
        host, port = u.hostname or "", u.port
        if ":" in host:
            ipaddress.IPv6Address(host)
            shown = f"[{host}]"
        else:
            shown = (host if host.isascii() else host.encode("idna").decode("ascii")).lower().rstrip(".")
            if not re.fullmatch(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*", shown):
                return "", ""
    except ValueError:   # also UnicodeError
        return "", ""
    return urlunsplit((u.scheme, shown + (f":{port}" if port else ""), u.path, u.query, u.fragment)), shown


def _domain_in(words):
    """The site a link's own text names, if it names one: "https://bank.example/login" or "bank.example"."""
    m = re.fullmatch(r"\W*(?:https?://)?((?:[a-z0-9-]{1,63}\.){1,5}[a-z]{2,24})(?:[/:?#]\S*)?\W*", words.strip()[:300], re.I)
    return m.group(1).lower() if m else ""


# ---------- one mail ----------

def arrived(msg):
    """When your mail server received it. The sender writes the Date header, so that only counts when there is nothing better."""
    top = msg.get("Received")
    for value in ((str(top).rpartition(";")[2],) if top else ()) + (str(msg.get("Date") or ""),):
        try:
            return parsedate_to_datetime(value.strip()).timestamp()
        except (ValueError, TypeError, IndexError, OverflowError):
            continue
    return 0


def fresh(msg, now):
    return now - LIFE < arrived(msg) < now + 86400   # a little ahead: this computer's clock is slow


_ENDS = re.compile(r"\b(?:expires?|expiring|valid|good|active|works?|lasts?|use (?:it|this)|within|next)\b[^\n.\d]{0,40}(\d{1,3}|one|two|three|five|ten|fifteen|twenty|thirty)[ -]?(sec|min|hour|hr)", re.I)
_NUMBERS = {"one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30}


def life(text):
    """Seconds a code or link from this mail is worth showing: what the mail says ("expires in 10 minutes"), at most LIFE."""
    times = [int(_NUMBERS.get(m.group(1).lower(), m.group(1))) * {"s": 1, "m": 60, "h": 3600}[m.group(2)[0].lower()] for m in _ENDS.finditer(text)]
    return min([LIFE] + [t for t in times if t > 0])


def look(raw, row, brands=None):
    """A card for this mail, or None. `brands`: (sender name, domain) -> a sentence when the name is a known company and the address is not."""
    subject = row["subject"] or ""
    if re.match(r"\s*(?:re|fwd?|aw|wg|sv|tr) ?:", subject, re.I):   # somebody quoting one
        return None
    msg = parse_bytes(raw)
    text, links = read(msg)
    code, hit = find_code(subject, text), find_link(subject, text, links)
    if not code and not hit:
        return None
    now = time.time()
    got = min(arrived(msg), now)
    until = got + life(text)
    if until <= now:
        return None
    warn, danger = [], False
    addr, dom = row["from_addr"] or "", row["reg_domain"] or ""
    name = row["from_name"] or ""
    checks, dmarc_failed = sender_checks(msg)
    if dmarc_failed:
        danger = True
        warn.append("Your mail server says this did not come from the address it shows.")
    elif checks == "fail":
        warn.append("A sender check failed, so the address may be made up.")
    other = re.search(r"@([\w.-]+\.\w+)", name)
    if other and reg_domain(other.group(1)) != dom:
        danger = True
        warn.append(f"The sender's name shows another address than the real one, {addr}.")
    about = brands(name, dom) if brands else ""
    if about:
        danger = True
        warn.append(about)
    elif dom in FREEMAIL:
        warn.append(f"It came from a personal mail address ({dom}), not from a company's.")
    kind, url, site, note = ("code" if not hit else hit[0]), "", "", ""
    if hit:
        url, site = safe_link(hit[2])
        if not url:
            danger = True
            warn.append("The link's address is written in a way that hides where it goes, so it is not offered here.")
        else:
            says = _domain_in(hit[1])
            if says and reg_domain(says) != reg_domain(site):
                danger = True
                warn.append(f"The mail shows {says}, but the link goes to {site}.")
            if site.startswith("[") or re.fullmatch(r"[\d.]+", site):
                danger = True
                warn.append("The link goes to a bare number address, which real services do not use.")
            elif "xn--" in site:
                danger = True
                warn.append("The site's name has special letters that can imitate another name.")
            elif reg_domain(site) != dom:
                note = f"This is not the sender's own site ({dom or 'unknown'}). Many services use another one for their links, and so do fakes."
            if url.startswith("http:"):
                warn.append("The link is not encrypted (http).")
    return {"kind": kind, "code": code, "copy": to_copy(code), "url": url, "site": site, "note": note, "warn": warn, "danger": danger, "name": name[:80], "addr": addr[:200],
            "subject": subject[:160], "to": (row.get("to_addr") or "")[:200], "at": int(got), "until": int(until)}


# ---------- the cards, and the window that shows them ----------

_lock = threading.Lock()
CARDS = []                                        # newest first; in memory only
STATE = {"base": "", "n": 0, "served": 0, "polled": 0.0}   # base: this run's address; "" = no windows (tests, a server without one)
_opening = threading.Lock()
WIN = {"proc": None, "key": "", "tab": False, "native_failed": False, "again": 0.0}


def wanted():
    import common
    return bool(common.load_settings().get("signin", {}).get("window", True))


def _brand_check():
    """The company names the Urgent list knows, with their real domains (config/risk.json)."""
    from engine import RiskSet
    brands = RiskSet().brands

    def check(name, dom):
        for rx, doms, brand in brands:
            if dom and rx.search(name) and not any(reg_domain(d) == dom for d in doms):
                return f"The name says {brand}, but {dom} is not a known address of {brand}."
        return ""
    return check


def offer(items):
    """New mail from the add-on, as it comes in: [(raw, row, already read)]. Returns at once; the looking happens beside it."""
    now, take = time.time(), []
    for raw, row, seen in items:
        if seen or row["folder"] not in ("inbox", "archive") or len(raw) > MAX_MAIL:   # not spam: a window would make it look trustworthy
            continue
        try:
            if fresh(parse_bytes(raw, headers_only=True), now):
                take.append((raw, dict(row)))
        except Exception:
            continue
    if take:
        threading.Thread(target=_take, args=(take[-20:],), daemon=True, name="signin-look").start()


def _take(items):
    try:
        if not wanted():
            return
        brands, new = _brand_check(), []
        for raw, row in items:
            try:
                card = look(raw, row, brands)
            except Exception as e:   # odd mail must never cost more than its own window
                print("sign-in window: a mail could not be read:", type(e).__name__, flush=True)
                continue
            if card:
                new.append(card)
        if new:
            add(new)
    except Exception as e:   # locked in between, for example
        print("sign-in window:", type(e).__name__, flush=True)


def add(new):
    import vault
    with _lock:
        if vault.enabled() and not vault.unlocked():
            return
        for c in sorted(new, key=lambda c: c["at"]):
            STATE["n"] += 1
            c["id"] = STATE["n"]
            # "Send it again" makes the earlier code useless, so the newer mail takes its place
            CARDS[:] = [c] + [x for x in CARDS if (x["addr"], x["to"], bool(x["code"])) != (c["addr"], c["to"], bool(c["code"]))][:MAX_CARDS - 1]
    show()


def cards():
    now = time.time()
    with _lock:
        CARDS[:] = [c for c in CARDS if c["until"] > now]
        return [dict(c) for c in CARDS]


def listing():
    """What the window asks for every second."""
    import common
    out = cards()
    STATE["polled"] = time.time()
    if out:
        STATE["served"] = max(STATE["served"], out[0]["id"])
    themes = common.read_json(common.CONFIG_DIR / "themes.json", {}) or {}
    t = themes.get(common.load_settings().get("theme")) or {}
    return {"cards": out, "now": int(time.time()), "theme": t.get("vars", {}), "mode": t.get("mode", "light")}


def dismiss(cid=None):
    with _lock:
        CARDS[:] = [c for c in CARDS if cid is not None and c["id"] != cid]
    return {"ok": True}


def close():
    """The app locks or stops: forget everything and take the window away."""
    with _lock:
        CARDS.clear()
    p = WIN["proc"]
    if p and p.poll() is None:
        try:
            p.terminate()
        except OSError:
            pass
    _cancel(WIN["key"])


def _cancel(key):
    import auth
    auth.cancel_extra(key)


def sample():
    """Settings > App > Show an example."""
    add([{"kind": "signin", "code": "123 456", "copy": "123456", "url": "https://example.com/", "site": "example.com", "note": "", "warn": [], "danger": False,
          "name": "Example", "addr": "no-reply@example.com", "subject": "This is only an example", "to": "", "at": int(time.time()), "until": int(time.time()) + 300}])
    return {"ok": bool(STATE["base"])}


def _is_open():
    p = WIN["proc"]
    return p.poll() is None if p else WIN["tab"] and time.time() - STATE["polled"] < 4   # a browser tab has no process of its own


def show():
    """Open the window unless it is there; an open one picks up new cards by itself."""
    with _opening:
        if not STATE["base"] or _is_open() or not cards():
            return
        import auth
        import window
        _cancel(WIN["key"])   # of the window before this one; a tab does not tell when it is closed
        WIN["key"] = key = auth.new_signin_key()
        WIN["proc"], native = window.open_signin(f"{STATE['base']}/signin.html?k={key}", WIN["native_failed"])
        WIN["tab"] = not WIN["proc"]
        if WIN["proc"]:
            threading.Thread(target=_watch, args=(WIN["proc"], native, key), daemon=True, name="signin-window").start()


def _watch(proc, native, key):
    empty, start = 0, time.time()
    while proc.poll() is None:
        time.sleep(0.5)
        empty = 0 if cards() else empty + 1
        if empty > 8:   # it closes itself when nothing is left; this is for one that cannot
            proc.terminate()
    if proc.poll() != 0 or time.time() - start > 3:   # one that ends well at once handed the window to a browser that was already running: the
        _cancel(key)   # key then ends by its age, and its session with the next window, close() or a lock
    with _lock:   # what it showed does not come back with the next one
        CARDS[:] = [c for c in CARDS if c["id"] > STATE["served"]]
        left = bool(CARDS)
    if not left:
        return
    if native and proc.poll() != 0:   # it could not start: use a browser window from now on
        WIN["native_failed"] = True
    elif time.time() - WIN["again"] < 5:
        return
    WIN["again"] = time.time()
    show()   # or a mail came in just while it was closing
