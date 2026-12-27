"""Are two emails with the same Message-ID the same email? The sender chooses that ID, so it alone proves nothing.

Compared is what you would see: sender, reply address, subject, date, texts and attachments. What servers add or rewrite on the way (Received,
labels, line ends, transfer encoding, a [SPAM] mark in the subject) does not count, so copies in several folders stay one email.
"""
import hashlib
import re
from email.utils import parseaddr

from mailparse import parse_bytes, to_ts

DATE_SLACK = 600   # seconds: some servers write the Date of the Sent copy a moment later
MAX_BYTES, MAX_PARTS = 4_000_000, 1000   # above this an email is compared as it is, without taking it apart: a stranger's email must not cost minutes
_SPACE = re.compile(r"\s+")   # becomes one space and never nothing: "< !--" shows what "<!--" hides
_CHARSET = re.compile(r"us-ascii|ascii|utf-?8|utf-?16(?:le|be)?|latin-?1|iso-8859-\d+|(?:windows-|cp)125\d|koi8-[ru]|gb2312|gbk|gb18030|big5|shift_jis|iso-2022-jp|euc-(?:jp|kr)")   # others can be very slow to read
_HEAD = re.compile(rb"^(from|reply-to|subject|date)[ \t]*:(.*(?:\n[ \t].*)*)", re.I | re.M)
_FROM = re.compile(rb"^>+(?=From )", re.M)   # mailbox files put ">" before a line that starts with "From "
_MARK = re.compile(r"^\s*(?:\[|\*+)\s*(?:suspected\s+)?(?:spam|junk|bulk|external|ext)\s*(?:\]|\*+)[\s:]*", re.I)
_REPLY = re.compile(r"(?:re|aw|sv|vs|antw)*")


def _plain(value):
    return _SPACE.sub(" ", _MARK.sub("", str(value))).replace('"', "").strip().casefold()


def _body(part):
    raw = part.get_payload(decode=True) or b""
    if part.get_content_maintype() != "text":
        return raw
    raw, charset = _FROM.sub(b"", raw), part.get_content_charset() or "ascii"
    try:
        if not _CHARSET.fullmatch(charset.lower()):
            raise LookupError
        return _SPACE.sub(" ", raw.decode(charset)).strip().encode("utf-8", "surrogatepass")
    except (LookupError, ValueError):   # unknown or wrong character set: the bytes themselves, so that nothing hides behind a "?"
        return charset.encode("utf-8", "replace") + b" ".join(raw.split())


def _rough(raw):
    """content() of an email that is too large to take apart, or that cannot be read as mail: its own bytes, whatever they are."""
    head, _, body = raw.replace(b"\r\n", b"\n").partition(b"\n\n")
    h, ts = hashlib.sha256(b"rough"), None
    for m in _HEAD.finditer(head):
        name, value = m[1].lower(), b" ".join(m[2].split())
        if name == b"date":
            ts = to_ts(value.decode("latin-1")) if ts is None else ts
        else:
            value = _plain(value.decode("latin-1")).encode()
            h.update(name + b":%d:" % len(value) + value)
    h.update(b"\n".join(line.rstrip() for line in _FROM.sub(b"", body).rstrip().split(b"\n")))
    return h.hexdigest(), ts


def content(raw):
    """(digest of what the email shows, its date)"""
    if len(raw) > MAX_BYTES or raw.count(b"\n--") > MAX_PARTS:
        return _rough(raw)
    h = hashlib.sha256()

    def add(kind, value):
        value = value if isinstance(value, bytes) else value.encode("utf-8", "surrogatepass")
        h.update(f"{kind}:{len(value)}:".encode())   # with its length, so that text cannot move from one field to the next unseen
        h.update(value)
    ts = None
    try:
        msg = parse_bytes(raw)
        ts = to_ts(msg.get("Date"))
        for part in msg.walk():
            for name in ("From", "Reply-To", "Subject"):   # also of an email attached to this one
                for value in part.get_all(name) or []:
                    add(name, _plain(value))
            add("type", part.get_content_type())
            if part.is_multipart():   # of "alternative" parts one is shown, of "mixed" ones all
                add("parts", str(len(part.get_payload())))
                continue
            add("file", _SPACE.sub(" ", str(part.get_filename() or "")))
            add("body", _body(part))
            if part.defects:   # damaged encoding: programs differ in what they make of it
                add("raw", _SPACE.sub(" ", str(part.get_payload())))
    except (Exception, RecursionError):
        return _rough(raw)
    return h.hexdigest(), ts


def _near(a, b):
    return a is None or b is None or abs(a - b) <= DATE_SLACK


def alike(a, b):
    return a[0] == b[0] and _near(a[1], b[1])


def other_id(msgid, what):
    """Name for a further email with an ID that is taken. The "v" keeps it apart from every name made of an ID alone (those are hexadecimal),
    so no sender can choose an ID that takes this place."""
    return "v" + hashlib.sha256(f"{msgid}\n{what[0]}\n{what[1]}".encode("utf-8", "replace")).hexdigest()[:39]


OWN = ("sent", "drafts")   # only you put mail there


def own_copy(stored, sender, folder):
    """A copy in Sent or Drafts, or an older save of your own draft (Gmail shows those in All Mail). Not in the Inbox or in Junk: there a stranger may have
    written it."""
    return folder in OWN or (stored["folder"] == "drafts" and folder not in ("inbox", "junk", "spam") and bool(sender) and sender == stored["from_addr"])


def _letters(value):
    return "".join(c for c in _MARK.sub("", str(value or "")).casefold() if c.isalnum())


def fits(row, sender, ts, subject):
    """Does a line of the list (sender, date, subject) go with this row of the database? Betterbird leaves out the "Re:" of a subject."""
    a, b = _letters(row["subject"]), _letters(subject)
    if b and a.endswith(b) and _REPLY.fullmatch(a[:-len(b)]):
        a = b
    return parseaddr(str(sender or ""))[1].strip().lower() == (row["from_addr"] or "") and _near(row["ts"], ts) and a[:150] == b[:150]


# ---------- mailbox files (.mbox) ----------

def _message_id(raw):
    return str(parse_bytes(raw, headers_only=True).get("Message-ID", "") or "").strip("<> ")


def _read(path, off, length):
    """One message of a mailbox file, or None when the file changed and something else is at that place now."""
    try:
        with open(path, "rb") as f:
            f.seek(off)
            raw, after = f.read(length), f.read(5)
        return raw if len(raw) == length and after in (b"", b"From ") else None
    except (OSError, TypeError, ValueError):
        return None


def place(conn, uid, row, files, cache):
    """uid is taken. The uid for this message: the same one when it is a copy of the email that has it, else one of its own.
    row: the message as it would be stored. files: the mailbox files of this import; no other path from the database is opened.
    cache: a dict for the caller to keep during one import."""
    here = (row["src"], row["off"], row["len"])
    old = conn.execute("SELECT * FROM emails WHERE uid=?", (uid,)).fetchone()
    if not old or (old["src"], old["off"], old["len"]) == here:
        return uid
    if own_copy(old, row["from_addr"], row["folder"]):
        return uid
    raw = _read(*here)
    if raw is None:
        return uid
    if cache.get("uid") != uid:   # remembered for the last one only: a file can hold very many mails with one ID
        was = _read(old["src"], old["off"], old["len"]) if old["src"] in files else None
        if was is not None and _message_id(was) != row["msgid"]:
            was = None
        cache.clear()
        cache.update(uid=uid, sha=hashlib.sha256(was).digest() if was is not None else None, content=content(was) if was is not None else None)
    if cache["sha"] == hashlib.sha256(raw).digest():
        return uid
    what = content(raw)
    if cache["content"]:
        if alike(cache["content"], what):
            return uid
    elif fits(old, row["from_addr"], row["ts"], row["subject"]):   # the file it came from is gone, so this one stands for it from here on
        cache.update(sha=hashlib.sha256(raw).digest(), content=what)
        return uid
    return f"{row['account']}:{other_id(row['msgid'], what)}"
