"""Writing mail: what a reply or forward starts with, cleaning what the editor hands over, and building the finished email.

The app builds the whole message here, byte for byte. The add-on gives exactly these bytes to Betterbird's own mail sender (see ingest.py),
so what you confirm in the app is what is sent. Nothing in this file sends anything.
"""
import base64
import email.utils
import html as H
import json
import re
import time
import uuid
from email import policy
from email.charset import QP, Charset
from email.encoders import encode_base64
from email.generator import BytesGenerator
from email.header import Header
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html.parser import HTMLParser
from io import BytesIO

import mailview

MAX_HTML = 2_000_000            # formatted text without its pictures
MAX_MESSAGE = 20_000_000        # the finished email. Betterbird stops to ask about larger ones, and many mail servers refuse them
MAX_INLINE = 40                 # pictures inside the text
IMAGE = re.compile(r"data:image/(png|jpe?g|gif|webp|bmp);base64,([A-Za-z0-9+/=\s]+)\Z", re.I)
_UTF8 = Charset("utf-8")
_UTF8.body_encoding = QP


class TooLarge(ValueError):
    pass


class _Out(HTMLParser):
    """Rebuilds the editor's HTML from a list of allowed tags and attributes: no scripts, forms, frames or style sheets.

    hold=True: for the editor. Pictures from the internet are held back (their address stays in data-remote), so opening a reply does not load them.
    hold=False: for sending. Held pictures get their address back; pictures in the text become parts of the email (self.images)."""
    TAGS = mailview.SAFE_TAGS - {"style", "html", "body"}
    ATTRS = mailview.GLOBAL_ATTRS - {"class"}
    DROP = mailview.DROP_CONTENT | {"style"}

    def __init__(self, hold):
        super().__init__(convert_charrefs=True)
        self.hold, self.out, self.open, self.skip, self.images = hold, [], [], [], []

    def _img(self, attrs):
        d = {(k or "").lower(): (v or "") for k, v in attrs}
        src, held = d.get("src", "").strip(), d.get("data-remote", "").strip()
        web = lambda u: bool(re.match(r"https?://[^\s\"'<>]+\Z", u, re.I)) and len(u) < 4000
        if web(held) or web(src):
            url = H.escape(held if web(held) else src, quote=True)
            return f' src="{mailview.PIXEL}" data-remote="{url}"' if self.hold else f' src="{url}"'
        m = IMAGE.match(src)
        if not m or src == mailview.PIXEL:
            return ""
        if self.hold:
            return f' src="{H.escape(src, quote=True)}"'
        try:
            data = base64.b64decode(m[2], validate=False)
        except ValueError:
            return ""
        if not data or len(self.images) >= MAX_INLINE:
            return ""
        cid = f"img{len(self.images) + 1}.{uuid.uuid4().hex[:12]}@email-sorter"
        kind = m[1].lower().replace("jpg", "jpeg")
        self.images.append({"cid": cid, "type": "image/" + kind, "name": f"image{len(self.images) + 1}.{'jpg' if kind == 'jpeg' else kind}", "data": data})
        return f' src="cid:{cid}"'

    def handle_starttag(self, tag, attrs):
        if tag in self.DROP:
            if tag not in mailview.VOID and tag != "embed":
                self.skip.append(tag)
            return
        if self.skip or tag not in self.TAGS:
            return
        parts = [self._img(attrs)] if tag == "img" else []
        if parts == [""]:
            return   # a picture with nothing to show
        for k, v in attrs:
            k, v = (k or "").lower(), v or ""
            if k == "style":
                css = mailview.clean_css(v).strip()
                if css:
                    parts.append(f' style="{H.escape(css, quote=True)}"')
            elif k == "href" and tag == "a":
                if re.match(r"\s*(https?:|mailto:|tel:)", v, re.I):
                    parts.append(f' href="{H.escape(v.strip(), quote=True)}"')
            elif k == "type" and tag == "blockquote" and v == "cite":
                parts.append(' type="cite"')
            elif k in ("data-orig", "data-sig") and self.hold:
                parts.append(f' {k}="1"')
            elif k in self.ATTRS or (k == "alt" and tag == "img"):
                parts.append(f' {k}="{H.escape(v, quote=True)}"')
        self.out.append(f"<{tag}{''.join(parts)}>")
        if tag not in mailview.VOID:
            self.open.append(tag)

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
            return
        if tag not in self.TAGS or tag in mailview.VOID or tag not in self.open[-200:]:
            return
        while self.open:
            t = self.open.pop()
            self.out.append(f"</{t}>")
            if t == tag:
                break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(H.escape(data, quote=False))

    def done(self):
        self.out.extend(f"</{t}>" for t in reversed(self.open))
        self.open = []
        return "".join(self.out)


def clean(markup, hold=False):
    """-> (safe html, pictures). Raises TooLarge instead of cutting anything off."""
    markup = str(markup or "")
    if len(re.sub(r"data:image/[a-z]+;base64,[A-Za-z0-9+/=]+", "", markup)) > MAX_HTML:
        raise TooLarge("This text is too long to send as one email. Shorten it, or attach it as a file.")
    c = _Out(hold)
    c.feed(markup)
    c.close()
    return c.done(), c.images


class _Text(HTMLParser):
    """The plain-text twin of the message, for mail programs that do not show formatting."""
    BLOCK = {"div", "table", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "ul", "ol", "li", "blockquote", "p", "dl", "dt", "dd", "center"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self.cur, self.depth, self.pre, self.lists, self.links, self.skip = [], [], 0, 0, [], [], 0

    def _nl(self, blank=False):
        line = "".join(self.cur).rstrip()
        self.cur = []
        if line:
            self.lines.append((self.depth, line))
        if blank and self.lines and self.lines[-1][1]:
            self.lines.append((self.depth, ""))

    def handle_starttag(self, tag, attrs):
        if tag in mailview.DROP_CONTENT or tag == "style":
            self.skip += 1
            return
        if self.skip:
            return
        if tag == "br":
            line = "".join(self.cur).rstrip()
            self.cur = []
            self.lines.append((self.depth, line))
        elif tag == "hr":
            self._nl()
            self.lines.append((self.depth, "-" * 40))
        elif tag in ("td", "th"):
            if "".join(self.cur).strip():
                self.cur.append("\t")
        elif tag == "img":
            alt = dict(attrs).get("alt") or ""
            if alt.strip():
                self.cur.append(f"[{alt.strip()}]")
        elif tag == "a":
            self.links.append((dict(attrs).get("href") or "", len(self.cur)))
        if tag in self.BLOCK:
            self._nl()
            if tag == "blockquote":
                self.depth += 1
            elif tag == "pre":
                self.pre += 1
            elif tag in ("ul", "ol"):
                self.lists.append([tag, 0])
            elif tag == "li" and self.lists:
                self.lists[-1][1] += 1
                self.cur.append("  " * (len(self.lists) - 1) + ("- " if self.lists[-1][0] == "ul" else f"{self.lists[-1][1]}. "))

    def handle_endtag(self, tag):
        if tag in mailview.DROP_CONTENT or tag == "style":
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag == "a" and self.links:
            href, at = self.links.pop()
            shown = "".join(self.cur[at:]).strip()
            if shown and re.match(r"https?:", href, re.I) and href.rstrip("/") != shown.rstrip("/"):
                self.cur.append(f" <{href}>")
        if tag in self.BLOCK:
            self._nl(blank=tag == "p")
            if tag == "blockquote":
                self.depth = max(0, self.depth - 1)
            elif tag == "pre":
                self.pre = max(0, self.pre - 1)
            elif tag in ("ul", "ol") and self.lists:
                self.lists.pop()

    def handle_data(self, data):
        if self.skip:
            return
        data = data.replace("\u00a0", " ")
        if self.pre:
            first, *more = data.split("\n")
            self.cur.append(first)
            for x in more:
                self.lines.append((self.depth, "".join(self.cur).rstrip()))
                self.cur = [x]
            return
        data = re.sub(r"\s+", " ", data)
        if data == " " and not "".join(self.cur[-1:]).strip():
            return
        self.cur.append(data if self.cur else data.lstrip())


def text_of(markup):
    t = _Text()
    t.feed(markup)
    t.close()
    t._nl()
    out = "\n".join((">" * d + " " + x if d else x).rstrip() for d, x in t.lines)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


# ---------- what a reply or forward starts with ----------

def people(value):
    """A To or Cc header -> [{addr, name}]"""
    out = []
    for name, addr in email.utils.getaddresses([str(value or "")]):
        addr = addr.strip()
        if "@" in addr and addr.lower() not in [p["addr"].lower() for p in out]:
            out.append({"addr": addr, "name": " ".join(name.split())[:100]})
    return out


def _decoded(msg, name):
    from email.header import decode_header, make_header
    raw = msg.get_all(name) or []
    out = []
    for v in raw:
        try:
            out.append(str(make_header(decode_header(str(v)))))
        except Exception:
            out.append(str(v))
    return ", ".join(out)


def _people_of(msg, name):
    """Addresses are split before the names are decoded, so a comma inside an encoded name cannot invent a recipient."""
    from email.header import decode_header, make_header
    out = []
    for p in people(", ".join(str(v).replace("\r", "").replace("\n", " ") for v in msg.get_all(name) or [])):
        try:
            p["name"] = " ".join(str(make_header(decode_header(p["name"]))).split())[:100]
        except Exception:
            pass
        out.append(p)
    return out


def begin(row, raw, kind, mine):
    """Everything the write window needs for a reply, reply to all or forward. `mine` = the addresses that are certainly yours
    (server.own_addresses). A guess in there would send answers to the wrong people."""
    from aliases import SENT, mailbox
    from mailparse import DELIVERY_HEADERS, parse_bytes
    msg = parse_bytes(raw)
    mine = {mailbox(a) for a in mine}
    own = lambda p: mailbox(p["addr"]) in mine
    sender, to, cc = _people_of(msg, "From"), _people_of(msg, "To"), _people_of(msg, "Cc")
    if not sender and row["from_addr"]:
        sender = [{"addr": row["from_addr"], "name": row["from_name"] or ""}]
    out_to, out_cc = [], []
    if kind in ("reply", "replyAll"):
        from_me = bool(sender) and own(sender[0])
        sent = row["folder"] in SENT and not any(msg.get(h) for h in DELIVERY_HEADERS)   # those lines are only on mail that was delivered to you
        others = [p for p in to if not own(p)]
        answer_to = [p for p in _people_of(msg, "Reply-To") if not own(p)]
        # Answering your own sent mail goes to the people you wrote to. An unknown sender in Sent is an alias you have not listed,
        # unless the mail went only to you: then somebody else's mail was put in that folder.
        if from_me:
            to_them = sent or (not answer_to and (bool(others) or not to))   # not sent: a contact form in your name, or a mail to yourself
        else:
            to_them = sent and bool(others)
        out_to = to if to_them else (answer_to or sender)
        if kind == "replyAll":
            have = {p["addr"].lower() for p in out_to}
            out_to = out_to + [p for p in to if not own(p) and p["addr"].lower() not in have]
            have = {p["addr"].lower() for p in out_to}
            out_cc = [p for p in cc if not own(p) and p["addr"].lower() not in have]
    view = mailview.render_message(raw, keep_address=True)
    body, _ = clean(view["body_html"], hold=True)
    when = time.strftime("%a, %d %b %Y %H:%M", time.localtime(row["ts"])) if row["ts"] else ""
    who = H.escape((sender[0]["name"] or sender[0]["addr"]) if sender else "someone")
    subject = re.sub(r"\s+", " ", row["subject"] or "").strip()
    if kind == "forward":
        show = lambda ps: H.escape(", ".join(f"{p['name']} <{p['addr']}>" if p["name"] else p["addr"] for p in ps))
        head = [("Subject", H.escape(subject)), ("Date", H.escape(when)), ("From", show(sender)), ("To", show(to)), ("Cc", show(cc))]
        quote = ('<div data-orig="1"><p>-------- Forwarded Message --------</p><table cellpadding="0" cellspacing="0" border="0">'
                 + "".join(f'<tr><th align="right" valign="top" nowrap="nowrap">{k}:&nbsp;</th><td>{v}</td></tr>' for k, v in head if v) + f"</table><br>{body}</div>")
    else:
        quote = f'<div data-orig="1"><p>{f"On {when}, " if when else ""}{who} wrote:</p><blockquote type="cite">{body}</blockquote></div>'
    bare = re.sub(r"^((re|fwd?|aw|wg|sv|vs):\s*)+", "", subject, flags=re.I)
    return {"to": out_to, "cc": out_cc, "subject": ("Fwd: " if kind == "forward" else "Re: ") + bare, "quote": quote,
            "files": [{"index": a["index"], "name": a["name"], "type": a["type"], "size": a["size"]} for a in view["attachments"]] if kind == "forward" else []}


def thread_headers(raw, msgid):
    """In-Reply-To and References for an answer, so mail programs keep the conversation together."""
    from mailparse import parse_bytes
    mid = f"<{str(msgid or '').strip('<> ')}>"
    if not re.fullmatch(r"<[^<>\s]{3,900}>", mid):
        return "", ""
    msg = parse_bytes(raw)
    ids = re.findall(r"<[^<>\s]{3,900}>", " ".join(str(v) for v in (msg.get_all("References") or msg.get_all("In-Reply-To") or [])))
    ids = [i for i in ids if i != mid]
    if len(ids) > 12:
        ids = ids[:1] + ids[-11:]
    return mid, " ".join([*ids, mid])


# ---------- the finished email ----------

def _one_line(v):
    return " ".join(str(v or "").split())


def _header(text, name):
    text = _one_line(text)
    return text if text.isascii() else Header(text, "utf-8", header_name=name).encode()


def _addr(p):
    name = _one_line(p.get("name"))
    if not name:
        return p["addr"]
    return email.utils.formataddr((name, p["addr"])) if name.isascii() else f"{Header(name, 'utf-8').encode()} <{p['addr']}>"


def _part(f, inline=False):
    main, _, sub = (f["type"] if re.fullmatch(r"[\w.+-]+/[\w.+-]+", f["type"] or "") else "application/octet-stream").partition("/")
    if main in ("multipart", "message"):
        main, sub = "application", "octet-stream"   # an attached email stays one file
    name = f["name"] if f["name"].isascii() else ("utf-8", "", f["name"])
    p = MIMEBase(main, sub)
    p.add_header("Content-Disposition", "inline" if inline else "attachment", filename=name)
    if inline:
        p.add_header("Content-ID", f"<{f['cid']}>")
    p.set_payload(f["data"])
    encode_base64(p)
    return p


def build(sender, to, cc, bcc, subject, markup, files=(), reply_to="", plain=False, priority="", receipt=False, in_reply_to="", references="", answer=b""):
    """-> {"raw": bytes, "id": Message-ID, "text": plain text}. sender = {addr, name}; to, cc, bcc = lists of those.
    answer = the answer to a meeting invitation (invites.py), which calendar programs read from a part of its own."""
    safe, images = clean(markup)
    text = text_of(safe)
    body = MIMEText(text + "\n", "plain", _UTF8)
    page = None
    if not plain:
        page = MIMEText('<!DOCTYPE html>\n<html><head><meta http-equiv="Content-Type" content="text/html; charset=UTF-8"></head><body>\n' + safe + "\n</body></html>\n", "html", _UTF8)
        if images:
            rel = MIMEMultipart("related")
            rel.attach(page)
            for i in images:
                rel.attach(_part(i, inline=True))
            page = rel
    if page or answer:
        both = MIMEMultipart("alternative")
        both.attach(body)
        if page:
            both.attach(page)
        if answer:
            part = MIMEBase("text", "calendar", charset="UTF-8", method="REPLY")
            part.set_payload(answer)
            encode_base64(part)
            both.attach(part)
        body = both
    msg = body
    if files:
        msg = MIMEMultipart("mixed")
        msg.attach(body)
        for f in files:
            msg.attach(_part(f))
    mid = f"<{uuid.uuid4()}@{sender['addr'].rpartition('@')[2]}>"
    each = lambda ps: ",\n ".join(map(_addr, ps))       # one address per line
    head = [("Message-ID", mid), ("Date", email.utils.formatdate(localtime=True)), ("From", _addr(sender)), ("To", each(to) or ("" if cc else "undisclosed-recipients:;")), ("Cc", each(cc)),
            ("Bcc", each(bcc)),   # Betterbird keeps this line in your Sent copy only; it takes it out of what it sends
            ("Reply-To", reply_to), ("Subject", _header(subject, "Subject")), ("In-Reply-To", in_reply_to), ("References", references.replace(" ", "\n "))]
    if priority in ("highest", "high", "low", "lowest"):
        n, word = {"highest": (1, "Highest"), "high": (2, "High"), "low": (4, "Low"), "lowest": (5, "Lowest")}[priority]
        head += [("X-Priority", f"{n} ({word})"), ("Importance", "High" if n < 3 else "Low")]
    if receipt:
        head.append(("Disposition-Notification-To", _addr(sender)))
    # The top lines are written here and not by Python, which starts long ones with an empty line that some servers do not like.
    top = ""
    for k, v in head:
        if v:
            if "\n" in v.replace("\n ", "") or "\r" in v or not v.isascii():
                raise ValueError(f"The {k} line cannot be used.")
            top += f"{k}: {v}\n"
    buf = BytesIO()
    BytesGenerator(buf, mangle_from_=False, policy=policy.compat32.clone(linesep="\r\n", max_line_length=78)).flatten(msg)
    raw = top.replace("\n", "\r\n").encode("ascii") + buf.getvalue()
    if len(raw) > MAX_MESSAGE:
        raise TooLarge(f"This email is {len(raw) / 1e6:.0f} MB with its attachments. The most that can be sent is {MAX_MESSAGE // 1_000_000} MB (attachments grow by a third on the way). "
                       "Remove something, or share a link to the file instead.")
    return {"raw": raw, "id": mid, "text": text}


def options_of(b):
    """The options of a draft, as stored."""
    o = {"reply_to": _one_line(b.get("reply_to"))[:200], "plain": bool(b.get("plain")), "receipt": bool(b.get("receipt")), "dsn": bool(b.get("dsn")),
         "priority": b.get("priority") if b.get("priority") in ("highest", "high", "low", "lowest") else "",
         "answer": b.get("answer") if b.get("answer") in ("accepted", "tentative", "declined") else ""}   # to the invitation in the email being answered
    return json.dumps(o)
