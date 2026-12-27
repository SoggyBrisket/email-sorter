"""Reading message headers into the flat fields the database stores."""
import html
import re
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr, parsedate_to_datetime

FREEMAIL = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com",
    "yahoo.com", "ymail.com", "aol.com", "icloud.com", "me.com", "mac.com", "proton.me",
    "protonmail.com", "pm.me", "gmx.com", "gmx.net", "mail.com", "zoho.com", "fastmail.com",
    "yahoo.co.uk", "hotmail.co.uk", "live.co.uk", "outlook.fr", "hotmail.fr", "yahoo.fr",
    "web.de", "t-online.de", "qq.com", "163.com", "126.com", "yandex.com", "yandex.ru",
    "mail.ru", "hey.com", "tutanota.com", "tuta.com", "duck.com",
}
_SLD = {"co", "com", "org", "net", "gov", "edu", "ac", "or", "ne", "go"}
_TAG = re.compile(r"<[^>]+>")
_CODE = re.compile(r"<(script|style)[^>]*>", re.I)
_CODE_END = {"script": re.compile(r"</script>", re.I), "style": re.compile(r"</style>", re.I)}
MAX_HEADER = 20_000   # characters kept of one header: Python's address reader takes minutes on a header with a hundred thousand addresses


class _Policy(policy.EmailPolicy):
    """Python's default rules for reading mail, with a limit on the length of a single header."""
    def header_source_parse(self, sourcelines):
        name, value = super().header_source_parse(sourcelines)
        return name, value[:MAX_HEADER]


_POLICY = _Policy()
_WS = re.compile(r"\s+")


def reg_domain(domain):
    """e.chase.com -> chase.com ; news.bbc.co.uk -> bbc.co.uk"""
    parts = [p for p in (domain or "").lower().split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    if len(parts[-1]) == 2 and parts[-2] in _SLD:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


_LABEL = r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?"
_DOMAIN_OK = re.compile(rf"(?:{_LABEL}\.)+[a-z][a-z0-9-]{{0,61}}[a-z0-9]")
_LOCAL_OK = re.compile(r"[a-z0-9.!#$%&'+/=^_{|}~-]{1,64}")


def safe_sender(sender):
    """True for a normal address or domain. A made-up From can hold "*" or just "com", and a filter for that would catch everyone's mail."""
    local, at, domain = str(sender or "").rpartition("@")
    if at and not _LOCAL_OK.fullmatch(local):
        return False
    parts = domain.split(".")
    if len(domain) > 253 or not _DOMAIN_OK.fullmatch(domain):
        return False
    return bool(at) or not (len(parts) == 2 and len(parts[1]) == 2 and parts[0] in _SLD)   # "co.uk" is not one company


def group_key(addr, domain):
    return addr if (domain in FREEMAIL or not domain) else reg_domain(domain)


def text(value, limit=500):
    if value is None:
        return ""
    return _WS.sub(" ", str(value)).strip()[:limit]


def parse_bytes(raw, headers_only=False):
    return BytesParser(policy=_POLICY).parsebytes(raw, headersonly=headers_only)


def strip_html(markup):
    """Text of an HTML mail. The work grows in step with the length even for markup made to be slow: a script or style that is never
    closed is searched for once, and nothing after the last ">" can be a tag."""
    out, pos, unclosed = [], 0, set()
    end = markup.rfind(">") + 1
    while True:
        m = _CODE.search(markup, pos, end)
        if not m:
            break
        name = m.group(1).lower()
        close = None if name in unclosed else _CODE_END[name].search(markup, m.end())
        if close:
            out += [markup[pos:m.start()], " "]
            pos = close.end()
        else:
            unclosed.add(name)
            out.append(markup[pos:m.end()])
            pos = m.end()
    out.append(markup[pos:max(pos, end)])
    return _WS.sub(" ", html.unescape(_TAG.sub(" ", "".join(out)) + markup[max(pos, end):])).strip()


def _decode(part):
    try:
        return part.get_content()
    except Exception:
        try:
            payload = part.get_payload(decode=True) or b""
            return payload.decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:
            return ""


def snippet_of(msg, limit=800):
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
    except Exception:
        return ""
    if part is None:
        return ""
    body = _decode(part)
    if part.get_content_type() == "text/html":
        body = strip_html(body)
    return _WS.sub(" ", body).strip()[:limit]


_AUTH_MARKS = re.compile(r'"((?:[^"\\]|\\.)*)("?)|\\.|[()]', re.S)
_AUTH_METHOD = re.compile(r"(?:^|;)\s*(dmarc|spf|dkim)\s*(?:/\s*\d+\s*)?=\s*([a-z]+)(?=[\s;]|$)")
_AUTH_BAD = {"fail", "softfail", "permerror"}
_AUTH_FAIL = re.compile(r"(?<![\w.-])(dmarc|spf|dkim)\s*=\s*(fail|softfail|permerror)\b")   # bad news counts also where a server forgot the ";"
_ICLOUD = {f"{x}.icloud.com" for x in ("bimi", "arc", "dmarc", "dkim-verifier", "spf")}   # one server that signs each check with its own name


def _auth_plain(value):
    """(an Authentication-Results value without comments and quotes, what follows a comment or quote that is never closed).
    Both can hold words the sender chose, so what looks like a result in there must not read as one. Quotes count inside comments too:
    servers repeat the sender's address there, and "a)b"@example.com must not end the comment."""
    out, pos, depth, start = [], 0, 0, 0
    for m in _AUTH_MARKS.finditer(value):
        c = m.group()
        if c[0] == '"':
            if not m.group(2):   # never closed
                return "".join(out) + ("" if depth else value[pos:m.start()]), value[start if depth else m.start(1):]
            if not depth:
                out += [value[pos:m.start()], re.sub(r"[;=\s]", "_", m.group(1))]
                pos = m.end()
        elif c == "(":
            if not depth:
                out += [value[pos:m.start()], " "]
                start = m.end()
            depth += 1
        elif c == ")" and depth:
            depth -= 1
            pos = m.end()
    return ("".join(out), value[start:]) if depth else ("".join(out) + value[pos:], "")


def sender_checks(msg):
    """(pass / fail / none, True when DMARC failed): what the receiving server says about the sender.

    Anybody can write an Authentication-Results header into a mail. Servers put theirs on top, so only headers with the same server name
    as the topmost one count (RFC 8601: the name comes first). A server may write several, one per check. Outlook leaves the name out and
    writes one header, so without a name only the topmost counts.
    A fail wins. Only an SPF softfail ("probably not", common for forwarded mail) is outweighed by the same server's dmarc=pass.
    What stays unprovable: with a server that adds no header of its own, the topmost one is the sender's. And a sender who copies the real
    server's name is caught only by the server, which should remove such a header; here it cannot undo a fail, except a softfail from a
    server that says nothing about DMARC."""
    server, received, seen = None, "", {"dmarc": set(), "spf": set(), "dkim": set()}
    for name, value in msg.raw_items():   # raw: decoding =?...?= words could turn the sender's text into a result
        name, value = name.lower(), str(value).lower()
        if name == "received-spf" and server is None and not received:   # below the first result it may be anybody's
            received = value.strip() or "none"
        if name != "authentication-results":
            continue
        plain, tail = _auth_plain(value)
        who = (plain.partition(";")[0].split() or [""])[0]
        if "=" in who:
            who, rest = "", plain
        else:
            rest = plain.lstrip()[len(who):]
            who = who.rstrip(".")
        who = "icloud.com" if who in _ICLOUD else who
        if server is None or who and who == server:
            server = who
            for method, result in _AUTH_METHOD.findall(rest) + _AUTH_FAIL.findall(rest):
                seen[method].add(result)
            for method, result in _AUTH_METHOD.findall(tail):   # out of a broken header only bad news is believed
                if result in _AUTH_BAD:
                    seen[method].add(result)
    if received.startswith("fail"):   # some servers write only this one
        seen["spf"].add("fail")
    elif server is None and received.startswith("pass"):
        seen["spf"].add("pass")
    if seen["dmarc"] == {"pass"}:
        seen["spf"].discard("softfail")
    results = set().union(*seen.values())
    return ("fail" if results & _AUTH_BAD else "pass" if "pass" in results else "none"), "fail" in seen["dmarc"]


def auth_result(msg):
    """pass / fail / none, as the database stores it."""
    try:
        return sender_checks(msg)[0]
    except Exception:
        return "none"


def to_ts(date_header, fallback=None):
    try:
        if date_header:
            return int(parsedate_to_datetime(str(date_header)).timestamp())
    except Exception:
        pass
    return fallback


DELIVERY_HEADERS = ("X-Original-To", "X-Envelope-To", "Envelope-To", "X-Forwarded-To", "Delivered-To", "X-Delivered-To")


def rcpts_of(msg, limit=14):
    """Every address this message was sent to, as one string: 'alias@x.com *bob@y.com ...'.
    The envelope headers (X-Original-To, Delivered-To ...) come first and carry a '*': they say where the
    mail really arrived, which is what tells an alias apart from the main address. To/Cc follow."""
    out, seen = [], set()

    def add(value, star):
        for _n, a in getaddresses([text(value)]):
            a = a.strip().lower()
            if "@" in a and len(a) < 120 and a not in seen and len(out) < limit:
                seen.add(a)
                out.append(("*" if star else "") + a)
    for name in DELIVERY_HEADERS[:4]:
        for v in msg.get_all(name) or []:
            add(v, True)
    for name in ("To", "Cc", "Bcc"):
        for v in msg.get_all(name) or []:
            add(v, False)
    for name in DELIVERY_HEADERS[4:]:
        for v in msg.get_all(name) or []:
            add(v, True)
    return " ".join(out)


_ANGLE = re.compile(r"<([^<>\s]+)>")


def thread_key(msg, msgid=""):
    """The conversation a message belongs to: the first id in References (the start of the chain), else In-Reply-To, else its own id.
    Real headers only, so unrelated mail with the same subject (monthly statements, say) is never merged."""
    refs = _ANGLE.findall(text(msg.get("References", ""), 4000))
    reply = _ANGLE.findall(text(msg.get("In-Reply-To", ""), 1000))
    root = refs[0] if refs else reply[0] if reply else (msgid or "")
    return root.strip().lower()[:200]


def summarize(msg, size=0, headers_only=False):
    """Flat dict of everything the sorter needs from one parsed message."""
    name, addr = parseaddr(text(msg.get("From", "")))
    addr = addr.strip().lower()
    domain = addr.rsplit("@", 1)[-1] if "@" in addr else ""
    subject = text(msg.get("Subject", ""), 300)
    precedence = text(msg.get("Precedence", "")).lower()
    list_id = text(msg.get("List-Id", ""), 200)
    unsub = bool(msg.get("List-Unsubscribe"))
    auto = text(msg.get("Auto-Submitted", "")).lower()
    has_attach = has_cal = False
    if headers_only:
        has_attach = size > 3_000_000
    else:
        try:
            for part in msg.walk():
                ctype = part.get_content_type()
                if ctype in ("text/calendar", "application/ics"):
                    has_cal = True
                if part.get_content_disposition() == "attachment" or (
                        part.get_filename() and ctype not in ("text/calendar", "application/ics")):
                    has_attach = True
        except Exception:
            pass
    date_h = msg.get("Date")
    return {
        "from_name": text(name, 120), "from_addr": addr, "from_domain": domain,
        "reg_domain": reg_domain(domain), "group_key": group_key(addr, domain),
        "to_addr": parseaddr(text(msg.get("To", "")))[1].lower(), "rcpts": rcpts_of(msg),
        "subject": subject, "date": text(date_h, 80), "ts": to_ts(date_h),
        "list_id": list_id, "reply_to": parseaddr(text(msg.get("Reply-To", "")))[1].lower(),
        "msgid": text(msg.get("Message-ID", ""), 200).strip("<>"),
        "thread": thread_key(msg, text(msg.get("Message-ID", ""), 200).strip("<>")),
        "has_unsub": int(unsub), "has_attach": int(has_attach), "has_cal": int(has_cal),
        "is_reply": int(bool(msg.get("In-Reply-To") or msg.get("References")) or subject.lower().startswith("re:")),
        "is_bulk": int(bool(list_id) or unsub or precedence in ("bulk", "list", "junk")
                       or bool(msg.get("Feedback-ID")) or bool(msg.get("X-Mailchimp-Id"))),
        "is_auto": int((auto not in ("", "no")) or bool(msg.get("X-Auto-Response-Suppress"))),
        "auth": auth_result(msg),
        "snippet": "" if headers_only else snippet_of(msg),
        "size": size,
    }
