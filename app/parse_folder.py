"""Import a folder of .eml files and/or .mbox files (Outlook, Betterbird/Thunderbird exports, anything else).

Folder names like Inbox, Sent, Junk, Deleted Items or Drafts decide the folder. The same folder is where
mail pushed by the Betterbird add-on is kept, so it is never imported twice. The source is only ever read.
"""
import hashlib
import json
import os
import re

import samemail
from common import connect, set_job, should_stop, source_of
from mailparse import parse_bytes, summarize
from parse_gmail import iter_mbox
from parse_proton import INSERT

BIG = 4_000_000
FOLDER_WORDS = (("spam", "spam"), ("junk", "spam"), ("trash", "trash"), ("deleted", "trash"), ("bin", "trash"), ("sent", "sent"),
                ("draft", "drafts"), ("archive", "archive"), ("inbox", "inbox"))


def folder_from_path(rel):
    parts = re.split(r"[\\/]", rel.lower())[:-1] + [os.path.splitext(os.path.basename(rel).lower())[0]]
    for part in reversed(parts):
        for word, folder in FOLDER_WORDS:
            if re.search(r"\b" + word, part):
                return folder
    return "archive" if len(parts) > 1 else "inbox"


def find_files(root):
    if os.path.isfile(root):
        yield root, os.path.basename(root)
        return
    for dirpath, _d, files in os.walk(root):
        for f in sorted(files):
            if f.lower().endswith((".eml", ".mbox")):
                full = os.path.join(dirpath, f)
                yield full, os.path.relpath(full, root)


def row_from(raw, uid, pid, src, off, length, rel, folder=None):
    big = len(raw) > BIG
    row = summarize(parse_bytes(raw, headers_only=True) if big else parse_bytes(raw), size=len(raw), headers_only=big)
    folder = folder or folder_from_path(rel)
    row.update(uid=uid, account=pid, src=src, off=off, len=length, folder=folder, labels=json.dumps([os.path.dirname(rel) or "Inbox"]),
               unread=0, starred=0, extra=None)
    return row


def run(job_key=None, pid="imap"):
    job_key = job_key or f"{pid}:import"
    root = source_of(pid)
    if not root or not os.path.exists(root):
        raise FileNotFoundError("Choose a folder of .eml or .mbox files first (or sync from Betterbird).")
    files = list(find_files(root))
    conn = connect()
    known = {r[0] for r in conn.execute("SELECT uid FROM emails WHERE account=?", (pid,))}
    set_job(job_key, total=len(files), done=0, message=f"{len(files):,} files to look at")
    new = errors = 0
    import pool
    from parse_worker import folder_batch
    emls = [(p, r, f"{pid}:{r}", None, None, None) for p, r in files if p.lower().endswith(".eml") and f"{pid}:{r}" not in known]
    mboxes = [(p, r) for p, r in files if not p.lower().endswith(".eml")]
    seen = 0
    first = not known
    for rows in pool.map_batches(folder_batch, ((pid, b) for b in pool.chunked(emls, 100)), len(emls), lambda: should_stop(job_key), first):
        for row in rows:
            if row is None:
                errors += 1
            else:
                conn.execute(INSERT, row)
                new += 1
        seen += len(rows)
        conn.commit()
        set_job(job_key, done=min(seen, len(files)), message=f"{seen:,} of {len(emls):,} .eml files, {new:,} new messages")
    paths, cache = {p for p, _r in mboxes}, {}
    for i, (path, rel) in enumerate(mboxes, 1):
        if should_stop(job_key):
            break
        try:
            for off, length, raw in iter_mbox(path):
                msgid = str(parse_bytes(raw, headers_only=True).get("Message-ID", "") or "").strip("<> ")
                uid = f"{pid}:" + hashlib.sha1((msgid or f"{path}|{off}").encode("utf-8", "replace")).hexdigest()[:20]
                row = None
                if uid in known and msgid and not conn.execute("SELECT 1 FROM emails WHERE uid=? AND src=? AND off=? AND len=?", (uid, path, off, length)).fetchone():
                    row = dict(row_from(raw, uid, pid, path, off, length, rel), msgid=msgid)
                    row["uid"] = uid = samemail.place(conn, uid, row, paths, cache)   # another email can carry the same ID
                if uid in known:
                    continue
                conn.execute(INSERT, row or row_from(raw, uid, pid, path, off, length, rel))
                known.add(uid)
                new += 1
        except Exception:
            errors += 1
        conn.commit()
        set_job(job_key, message=f"{new:,} new messages, mailbox {i} of {len(mboxes)}")
    conn.commit()
    conn.close()
    set_job(job_key, done=len(files), message=f"{new:,} new messages ({errors} unreadable)")
