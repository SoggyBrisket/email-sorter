"""Functions that run inside worker processes. They only parse; the main process owns the database."""
import hashlib
import json
from collections import Counter


def proton_batch(args):
    import parse_proton
    pid, label_names, items = args
    out, keys = [], Counter()
    for path, rel, meta_path in items:
        try:
            out.append((parse_proton.build_row(path, rel, meta_path, label_names, keys, pid), bool(meta_path)))
        except Exception:
            out.append((None, False))
    return out, keys


def gmail_batch(args):
    import parse_gmail
    from mailparse import parse_bytes, summarize
    pid, path, items = args
    out = []
    for off, length, raw in items:
        try:
            head = parse_bytes(raw, headers_only=True)
            msgid = str(head.get("Message-ID", "") or "").strip("<> ")
            uid = parse_gmail.make_uid(msgid, path, off, pid)
            labels = parse_gmail.parse_labels(str(head.get("X-Gmail-Labels", "") or ""))
            big = len(raw) > parse_gmail.BIG
            row = summarize(head if big else parse_bytes(raw), size=len(raw), headers_only=big)
            low = {x.lower() for x in labels}
            row.update(uid=uid, account=pid, src=path, off=off, len=length, msgid=msgid,
                       folder=parse_gmail.folder_from(labels), labels=json.dumps(labels), unread=int("unread" in low),
                       starred=int("starred" in low), extra=json.dumps({"thread": str(head.get("X-GM-THRID", "") or "")}))
            out.append((uid, labels, row))
        except Exception:
            out.append((None, None, None))
    return out


def folder_batch(args):
    import parse_folder
    pid, items = args   # items: (path, rel, uid, off, length, raw or None)
    out = []
    for path, rel, uid, off, length, raw in items:
        try:
            if raw is None:
                with open(path, "rb") as f:
                    raw = f.read()
            out.append(parse_folder.row_from(raw, uid, pid, path, off, length, rel))
        except Exception:
            out.append(None)
    return out
