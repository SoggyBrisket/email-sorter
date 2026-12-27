"""Turning a stored message into something safe to show in the web viewer.

HTML is rebuilt from a whitelist (no scripts, forms, frames or remote content
unless the person allows images) and is shown inside a sandboxed iframe.
"""
import base64
import html
import re
from html.parser import HTMLParser

from mailparse import _decode, parse_bytes

SAFE_TAGS = {
    "a", "abbr", "b", "blockquote", "br", "caption", "center", "code", "col", "colgroup", "dd", "div",
    "dl", "dt", "em", "font", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i", "img", "li", "ol", "p",
    "pre", "s", "small", "span", "strike", "strong", "sub", "sup", "table", "tbody", "td", "tfoot",
    "th", "thead", "tr", "u", "ul", "body", "html", "style",
}
DROP_CONTENT = {"script", "iframe", "object", "embed", "svg", "math", "form", "head", "title", "noscript", "template"}
VOID = {"br", "hr", "img", "col"}
GLOBAL_ATTRS = {"style", "class", "dir", "lang", "title", "align", "valign", "bgcolor", "width", "height",
                "border", "cellpadding", "cellspacing", "colspan", "rowspan", "color", "face", "size", "nowrap"}
PIXEL = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=="
MAX_PICTURES = 30_000_000       # picture data put into one page: a picture inside the email is copied to every place that shows it
MAX_REPEATS = 50                # copies of one picture. Small ones (spacers) only count towards the total
SMALL_PICTURE = 10_000
MAX_PAGE = 60_000_000           # the finished HTML, pictures included
MAX_PLAIN = 5_000_000           # a plain-text email: links take up to ten times their room in HTML
# What a style may not hold: functions that can load something, old ways to run code, and rules that fetch other styles or fonts.
_CSS_BAD = re.compile(r"(?:url|src|image|image-set|cross-fade|element|expression)\s*\(|(?<!scroll-)(?<!transition-)behavior\s*:|-moz-binding|alphaimageloader"
                      r"|@(?:-\w+-)?(?:import|namespace|document|font-face|color-profile)|/\*|<", re.I)
_CSS_TOKEN = re.compile(r"""(/\*[\s\S]*?(?:\*/|\Z))|"(?:[^"\\\n\r\f]|\\[\s\S])*"?|'(?:[^'\\\n\r\f]|\\[\s\S])*'?|\\[\s\S]?|[^"'/\\(){};]+|[\s\S]""")
_CSS_ESCAPE = re.compile(r"\\(?:([0-9a-f]{1,6})(?:\r\n|[ \t\r\n\f])?|([\s\S]))", re.I)
_CSS_CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")
_GAP = "\x00 "   # stands for a comment; the text itself holds no \x00
_CSS_MARKS = re.compile(r"\s*(?:(?:<!--|-->)\s*)+")   # old mail puts these around a style sheet


def _unescape(m):
    if m[1]:
        n = int(m[1], 16)
        return chr(n) if 0 < n < 0xD800 or 0xDFFF < n < 0x110000 else "\ufffd"
    return "" if m[2] in "\r\n\f" else m[2]


def _css_bad(css):
    """Also looks behind escapes (u\\72l is url), and behind escaped escapes for mail programs that undo them more than once."""
    for _ in range(4):
        if _CSS_BAD.search(css):
            return True
        plain = _CSS_ESCAPE.sub(_unescape, css) if "\\" in css else css
        if plain == css:
            return False
        css = plain
    return True   # nobody needs this many layers


def clean_css(css):
    """Leaves out every declaration or rule that could load something, and all comments. The rest stays as it was written."""
    css = _CSS_CONTROL.sub("", css)
    out, cur, comment, paren, skip = [], [], False, 0, 0   # skip: how many { deep we are inside a rule that is left out

    def take(end):
        """The piece before `end` goes to the result, if it is harmless."""
        nonlocal comment
        text = "".join(" " if t == _GAP else t for t in cur) if comment else "".join(cur)
        # With a comment in the middle, programs disagree on whether it splits the word, so both readings must be harmless.
        bad = comment and _css_bad("".join(t for t in cur if t != _GAP))
        cur.clear()
        comment = False
        marks = _CSS_MARKS.match(text)
        if marks:
            text = text[marks.end():]
        if bad or _css_bad(text):
            return False
        out.append(text + end)
        return True

    for m in _CSS_TOKEN.finditer(css):
        t = m[0]
        if m[1]:
            comment = True
            cur.append(_GAP)
        elif t == "{":
            paren = 0
            if skip:
                skip += 1
            elif not take("{"):
                skip = 1
        elif t == "}":
            paren = 0
            if skip:
                skip -= 1
                cur.clear()
                comment = False
            elif not take("}"):
                out.append("}")
        elif t == ";" and not paren:   # inside brackets it belongs to the value, as in url(data:image/png;base64,...)
            if skip:   # part of a rule that is left out
                cur.clear()
                comment = False
            else:
                take(";")
        else:
            paren = paren + 1 if t == "(" else max(0, paren - 1) if t == ")" else paren
            cur.append(t)
    if not skip:
        take("")
    css = "".join(out)
    return "" if _css_bad(css) else css


class TooLong(Exception):
    pass


def _note(text):
    return f'<p style="color:#555;background:#fff;font:13px sans-serif">[{text}]</p>'


class _Cleaner(HTMLParser):
    def __init__(self, allow_remote, cid_map, keep_address=False):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.style = [], 0, None   # style: the pieces of the style sheet we are in
        self.size, self.pictures, self.copies, self.left_out, self.full = 0, 0, {}, 0, False
        self.allow_remote, self.cid_map, self.blocked, self.keep_address = allow_remote, cid_map or {}, 0, keep_address

    def add(self, piece):
        if self.size + len(piece) > MAX_PAGE:
            self.full = True
            raise TooLong   # ends the reading; what came before is shown
        self.size += len(piece)
        self.out.append(piece)

    def picture(self, cid):
        """The data of a picture inside the email, or a blank one when it was copied too often."""
        data, n = self.cid_map[cid], self.copies.get(cid, 0)
        if self.pictures + len(data) > MAX_PICTURES or (n >= MAX_REPEATS and len(data) > SMALL_PICTURE):
            self.left_out += 1
            return PIXEL
        self.pictures += len(data)
        self.copies[cid] = n + 1
        return data

    def handle_starttag(self, tag, attrs):
        if tag in DROP_CONTENT:
            if tag not in VOID:
                self.skip += 1
            return
        if self.skip or tag not in SAFE_TAGS or tag in ("html", "body"):
            return
        if tag == "style":
            self.style = []
            return
        parts = []
        for k, v in attrs:
            k, v = (k or "").lower(), v or ""
            if k.startswith("on"):
                continue
            if k == "style":
                parts.append(f' style="{html.escape(clean_css(v), quote=True)}"')
            elif k == "href" and tag == "a":
                if re.match(r"\s*(https?:|mailto:|tel:)", v, re.I):
                    parts.append(f' href="{html.escape(v.strip(), quote=True)}"')
            elif k == "src" and tag == "img":
                v = v.strip()
                if v.lower().startswith("data:image/"):
                    parts.append(f' src="{html.escape(v, quote=True)}"')
                elif v.lower().startswith("cid:") and v[4:].strip("<>") in self.cid_map:
                    parts.append(f' src="{self.picture(v[4:].strip("<>"))}"')
                elif re.match(r"https?:", v, re.I):
                    if self.allow_remote:
                        parts.append(f' src="{html.escape(v, quote=True)}"')
                    else:
                        self.blocked += 1
                        parts.append(f' src="{PIXEL}"' + (f' data-remote="{html.escape(v, quote=True)}"' if self.keep_address else ""))
            elif k in GLOBAL_ATTRS or (k == "alt" and tag == "img"):
                parts.append(f' {k}="{html.escape(v, quote=True)}"')
        if tag == "a":
            parts.append(' target="_blank" rel="noopener noreferrer"')
        self.add(f"<{tag}{''.join(parts)}>")

    def handle_endtag(self, tag):
        if tag in DROP_CONTENT:
            if tag not in VOID and self.skip:
                self.skip -= 1
            return
        if self.skip or tag not in SAFE_TAGS or tag in VOID or tag in ("html", "body"):
            return
        if tag == "style":
            self.end_style()
            return
        self.add(f"</{tag}>")

    def handle_data(self, data):
        if self.skip:
            return
        if self.style is not None:
            self.style.append(data)   # it can come in pieces, and only the whole can be checked
        else:
            text, room = html.escape(data), MAX_PAGE - self.size
            if len(text) > room:
                self.out.append(html.escape(data[:room // 6]))   # show what fits; one letter takes up to six in HTML
            self.add(text)

    def end_style(self):
        if self.style is not None:
            css, self.style = clean_css("".join(self.style)), None
            self.add(f"<style>{css}</style>")


def sanitize_html(markup, allow_remote=False, cid_map=None, keep_address=False):
    """keep_address: a blocked picture keeps its address in data-remote (not loaded), so a reply can quote it as it was."""
    c = _Cleaner(allow_remote, cid_map, keep_address)
    try:
        c.feed(markup)
        c.close()
        c.end_style()   # one that is never closed
    except Exception:
        pass
    if c.left_out:
        c.out.insert(0, _note("Some pictures are left out, because this email shows them too often or they are too large together."))
    if c.full:
        c.out.insert(0, _note("This email is too long to show. The end is missing here."))
    return "".join(c.out), c.blocked


_URL = re.compile(r"(https?://[^\s<>\"']+)")


def text_to_html(plain):
    note = _note("This email is too long to show. The end is missing here.") if len(plain) > MAX_PLAIN else ""
    esc = html.escape(plain[:MAX_PLAIN])
    esc = _URL.sub(r'<a href="\1" target="_blank" rel="noopener noreferrer">\1</a>', esc)
    return note + f'<pre style="white-space:pre-wrap;font-family:inherit;margin:0">{esc}</pre>'


def render_message(raw, allow_remote=False, keep_address=False, pictures=True):
    """Parse raw bytes into everything the reader pane needs. pictures=False: only the text is wanted, so the pictures inside the email stay out."""
    msg = parse_bytes(raw)
    plain, markup, attachments, cids = "", "", [], {}
    for idx, part in enumerate(msg.walk()):
        if part.is_multipart():
            continue
        ctype, disp = part.get_content_type(), part.get_content_disposition()
        fname = part.get_filename()
        cid = (part.get("Content-ID") or "").strip("<> \r\n")
        if pictures and ctype.startswith("image/") and cid and len(cids) < 40:
            data = part.get_payload(decode=True) or b""
            if len(data) < 1_500_000:
                kind = ctype if re.fullmatch(r"image/[a-z0-9.+-]{1,40}", ctype) else "image/png"
                cids[cid] = f"data:{kind};base64,{base64.b64encode(data).decode()}"
        if disp == "attachment" or (fname and not (ctype in ("text/plain", "text/html") and disp != "attachment")):
            data = part.get_payload(decode=True) or b""
            attachments.append({"index": idx, "name": fname or f"attachment-{idx}", "type": ctype, "size": len(data)})
        elif ctype == "text/plain" and not plain:
            plain = _decode(part)
        elif ctype == "text/html" and not markup:
            markup = _decode(part)
    blocked = 0
    if markup:
        body, blocked = sanitize_html(markup, allow_remote, cids, keep_address)
    else:
        body = text_to_html(plain)
    wanted = ("From", "To", "Cc", "Reply-To", "Date", "Subject", "Message-ID", "Return-Path", "List-Id",
              "List-Unsubscribe", "Authentication-Results", "Received-SPF", "X-Gmail-Labels", "X-Pm-Spamscore",
              "X-Pm-Origin", "X-Spam-Status")
    headers = [(h, " ".join(str(msg[h]).split())[:400]) for h in wanted if msg.get(h)]
    return {"body_html": body, "text": plain, "blocked_images": blocked, "attachments": attachments,
            "headers": headers, "has_html": bool(markup)}


def attachment_bytes(raw, index):
    msg = parse_bytes(raw)
    for idx, part in enumerate(msg.walk()):
        if idx == index and not part.is_multipart():
            return part.get_filename() or f"attachment-{idx}", part.get_payload(decode=True) or b""
    return None, None


def frame_document(body, allow_remote=False):
    """Complete HTML document for the sandboxed iframe, with a locked-down CSP."""
    img = "img-src data: https: http:" if allow_remote else "img-src data:"
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; {img}">'
        '<base target="_blank"><style>body{font:14px/1.5 system-ui,sans-serif;color:#1b2733;background:#fff;'
        'margin:14px;overflow-wrap:anywhere}img{max-width:100%;height:auto}table{max-width:100%}'
        f'a{{color:#2457c5}}</style></head><body>{body}</body></html>')
