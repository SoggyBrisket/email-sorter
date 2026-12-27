"""Import a Google Takeout Gmail export (.mbox files).

Point the app at the Takeout folder (or one .mbox file). Takeout labels live in
each message's X-Gmail-Labels header, which is used for folders and rules.
The same message in two .mbox files is stored once with its labels merged. Another message with the same Message-ID gets its own entry.
The export is only ever read.
"""
import csv
import hashlib
import json
import os
import re

import samemail
from common import connect, set_job, should_stop, source_of
from parse_proton import INSERT

_FROM_LINE = re.compile(rb"From \S+")
BIG = 4_000_000


def find_mboxes(path):
    if os.path.isfile(path):
        return [path]
    found = []
    for dirpath, _d, files in os.walk(path):
        found += [os.path.join(dirpath, f) for f in sorted(files) if f.lower().endswith(".mbox")]
    return found


def iter_mbox(path):
    """Yield (offset, length, raw) for each message. Offsets let the viewer
    re-read a single message later without parsing the whole file."""
    with open(path, "rb") as f:
        start, buf, prev_blank, pos = None, [], True, 0
        for line in f:
            if (prev_blank or start is None) and line.startswith(b"From ") and _FROM_LINE.match(line):
                if start is not None:
                    yield start, pos - start, b"".join(buf)
                start, buf = pos + len(line), []
            elif start is not None:
                buf.append(line)
            prev_blank = not line.strip()
            pos += len(line)
        if start is not None:
            yield start, pos - start, b"".join(buf)


def parse_labels(value):
    value = (value or "").strip()
    if not value:
        return []
    try:
        return [x.strip() for x in next(csv.reader([value], skipinitialspace=True)) if x.strip()]
    except Exception:
        return [x.strip() for x in value.split(",") if x.strip()]


def folder_from(labels):
    low = {x.lower() for x in labels}
    for name, folder in (("spam", "spam"), ("trash", "trash"), ("drafts", "drafts")):
        if name in low:
            return folder
    if "sent" in low and "inbox" not in low:
        return "sent"
    return "inbox" if "inbox" in low else "archive"


def make_uid(msgid, src, off, pid="gmail"):
    key = msgid or f"{src}|{off}"
    return f"{pid}:" + hashlib.sha1(key.encode("utf-8", "replace")).hexdigest()[:20]


def run(job_key=None, pid="gmail"):
    job_key = job_key or f"{pid}:import"
    root = source_of(pid)
    if not root or not os.path.exists(root):
        raise FileNotFoundError("Choose your Gmail Takeout folder (or an .mbox file) first.")
    files = find_mboxes(root)
    if not files:
        raise FileNotFoundError("No .mbox files found there. In the Takeout download, look in the Mail folder.")
    total_bytes = sum(os.path.getsize(f) for f in files)
    conn = connect()
    known = {r[0]: r[1] for r in conn.execute("SELECT uid, labels FROM emails WHERE account=?", (pid,))}
    done_bytes = count = new = merged = errors = 0
    set_job(job_key, total=total_bytes, done=0, message=f"{len(files)} mailbox file(s), {total_bytes / 1e6:,.0f} MB")
    stopped = False
    first = not known
    paths, cache = set(files), {}
    import pool
    from parse_worker import gmail_batch
    for path in files:
        base = done_bytes
        size = os.path.getsize(path)

        def batches():
            for chunk in pool.chunked(iter_mbox(path), 60):
                yield (pid, path, chunk)

        for out in pool.map_batches(gmail_batch, batches(), size // 4000, lambda: should_stop(job_key), first):
            for uid, labels, row in out:
                count += 1
                if uid is None:
                    errors += 1
                    continue
                if uid in known and row["msgid"]:
                    row["uid"] = uid = samemail.place(conn, uid, row, paths, cache)
                if uid in known:
                    old = json.loads(known[uid] or "[]")
                    union = old + [x for x in labels if x not in old]
                    if union != old:
                        conn.execute("UPDATE emails SET labels=? WHERE uid=?", (json.dumps(union), uid))
                        known[uid] = json.dumps(union)
                        merged += 1
                    continue
                conn.execute(INSERT, row)
                known[uid] = row["labels"]
                new += 1
            conn.commit()
            last = out[-1][2] if out and out[-1][2] else None
            set_job(job_key, done=base + (last["off"] if last else 0), message=f"{count:,} messages read, {new:,} new ({os.path.basename(path)})")
            if should_stop(job_key):
                stopped = True
                break
        done_bytes += size
        if stopped:
            break
    conn.commit()
    conn.close()
    set_job(job_key, done=total_bytes if not stopped else done_bytes,
            message=f"{new:,} new messages, {merged:,} label updates, {errors} unreadable")
