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
_CSS_BAD = re.compile(r"url\s*\([^)]*(?:\)|$)|@import[^;]*;?|expression\s*\(|behavior\s*:|-moz-binding[^;]*", re.I)


def clean_css(css):
    return _CSS_BAD.sub("", css)


class _Cleaner(HTMLParser):
    def __init__(self, allow_remote, cid_map, keep_address=False):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.in_style = [], 0, False
        self.allow_remote, self.cid_map, self.blocked, self.keep_address = allow_remote, cid_map or {}, 0, keep_address

    def handle_starttag(self, tag, attrs):
        if tag in DROP_CONTENT:
            if tag not in VOID:
                self.skip += 1
            return
        if self.skip or tag not in SAFE_TAGS or tag in ("html", "body"):
            return
        if tag == "style":
            self.in_style = True
            self.out.append("<style>")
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
                    parts.append(f' src="{self.cid_map[v[4:].strip("<>")]}"')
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
        self.out.append(f"<{tag}{''.join(parts)}>")

    def handle_endtag(self, tag):
        if tag in DROP_CONTENT:
            if tag not in VOID and self.skip:
                self.skip -= 1
            return
        if self.skip or tag not in SAFE_TAGS or tag in VOID or tag in ("html", "body"):
            return
        if tag == "style":
            self.in_style = False
        self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if self.skip:
            return
        self.out.append(clean_css(data) if self.in_style else html.escape(data))


def sanitize_html(markup, allow_remote=False, cid_map=None, keep_address=False):
    """keep_address: a blocked picture keeps its address in data-remote (not loaded), so a reply can quote it as it was."""
    c = _Cleaner(allow_remote, cid_map, keep_address)
    try:
        c.feed(markup)
        c.close()
    except Exception:
        pass
    return "".join(c.out), c.blocked


_URL = re.compile(r"(https?://[^\s<>\"']+)")


def text_to_html(plain):
    esc = html.escape(plain)
    esc = _URL.sub(r'<a href="\1" target="_blank" rel="noopener noreferrer">\1</a>', esc)
    return f'<pre style="white-space:pre-wrap;font-family:inherit;margin:0">{esc}</pre>'


def render_message(raw, allow_remote=False, keep_address=False):
    """Parse raw bytes into everything the reader pane needs."""
    msg = parse_bytes(raw)
    plain, markup, attachments, cids = "", "", [], {}
    for idx, part in enumerate(msg.walk()):
        if part.is_multipart():
            continue
        ctype, disp = part.get_content_type(), part.get_content_disposition()
        fname = part.get_filename()
        cid = (part.get("Content-ID") or "").strip("<> \r\n")
        if ctype.startswith("image/") and cid and len(cids) < 40:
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
