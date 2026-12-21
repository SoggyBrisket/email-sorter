"""Import a Proton Mail Export Tool folder: every .eml plus its .metadata.json.

The export is only ever read. Safe to re-run: files already imported are skipped.
The metadata JSON is kept (trimmed) in the 'extra' column and its field names
are counted so you can see what your export actually contains.
"""
import json
import os
from collections import Counter

from common import connect, kv_set, load_settings, set_job, should_stop, source_of
from mailparse import parse_bytes, reg_domain, summarize

# Proton's built-in label ids (inbox, spam, ...). Anything else is a custom label or folder.
SYSTEM_LABELS = {"0": "Inbox", "1": "Drafts", "2": "Sent", "3": "Trash", "4": "Spam", "5": "All Mail",
                 "6": "Archive", "7": "Sent", "8": "Drafts", "10": "Starred", "12": "Scheduled"}
INSERT_COLS = ("uid account src off len msgid from_name from_addr from_domain reg_domain group_key to_addr subject "
               "date ts list_id reply_to has_unsub has_attach has_cal is_reply is_bulk is_auto auth size folder "
               "labels unread starred snippet extra rcpts thread").split()
INSERT = f"INSERT OR IGNORE INTO emails ({', '.join(INSERT_COLS)}) VALUES ({', '.join(':' + c for c in INSERT_COLS)})"


def getkey(d, *names):
    if not isinstance(d, dict):
        return None
    low = {k.lower(): v for k, v in d.items()}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return None


def payload_of(meta):
    inner = getkey(meta, "Payload")
    return inner if isinstance(inner, dict) else (meta if isinstance(meta, dict) else {})


def folder_from(label_ids):
    ids = {str(x) for x in label_ids}
    for lid, folder in (("4", "spam"), ("3", "trash"), ("7", "sent"), ("2", "sent"), ("8", "drafts"),
                        ("1", "drafts"), ("0", "inbox"), ("6", "archive")):
        if lid in ids:
            return folder
    return "other"


def find_label_names(root):
    """If the export has a labels file (id -> name), use it; otherwise ids stay as they are."""
    names = {}
    try:
        for entry in os.scandir(root):
            if entry.is_file() and entry.name.lower().endswith(".json") and "label" in entry.name.lower():
                with open(entry.path, "rb") as f:
                    data = json.loads(f.read().decode("utf-8", "replace"))
                items = data if isinstance(data, list) else getkey(data, "Labels", "Payload") or []
                for it in items if isinstance(items, list) else []:
                    i, n = getkey(it, "ID"), getkey(it, "Name")
                    if i and n:
                        names[str(i)] = str(n)
    except Exception:
        pass
    return names


def walk_pairs(root):
    """Yield (eml_path, relative_path, metadata_path or None) for every .eml under root."""
    for dirpath, _dirs, files in os.walk(root):
        lower = {f.lower(): f for f in files}
        for f in sorted(files):
            if not f.lower().endswith(".eml"):
                continue
            stem = f[:-4]
            meta = next((lower[c.lower()] for c in (stem + ".metadata.json", stem + ".json") if c.lower() in lower), None)
            full = os.path.join(dirpath, f)
            yield full, os.path.relpath(full, root), (os.path.join(dirpath, meta) if meta else None)


def build_row(path, rel, meta_path, label_names, keys, pid="proton"):
    with open(path, "rb") as f:
        raw = f.read()
    row = summarize(parse_bytes(raw), size=len(raw))
    meta = {}
    if meta_path:
        try:
            with open(meta_path, "rb") as f:
                meta = json.loads(f.read().decode("utf-8", "replace"))
        except Exception:
            meta = {}
    p = payload_of(meta)
    keys.update(p.keys() if isinstance(p, dict) else [])
    labels = [str(x) for x in (getkey(p, "LabelIDs", "LabelIds") or [])]
    sender = getkey(p, "Sender") or {}
    if not row["from_addr"] and isinstance(sender, dict):
        addr = str(getkey(sender, "Address") or "").lower()
        row.update(from_addr=addr, from_name=str(getkey(sender, "Name") or ""), from_domain=addr.rpartition("@")[2])
        row["reg_domain"] = reg_domain(row["from_domain"])
        row["group_key"] = addr if not row["from_domain"] else row["reg_domain"]
    if not row["subject"] and getkey(p, "Subject"):
        row["subject"] = str(getkey(p, "Subject"))[:300]
    if not row["ts"] and isinstance(getkey(p, "Time"), (int, float)):
        row["ts"] = int(getkey(p, "Time"))
    unread = getkey(p, "Unread")
    keep = {k: v for k, v in p.items() if k.lower() not in ("body", "header", "headers", "mimetype") and len(str(v)) < 600}
    row.update(
        uid=f"{pid}:{rel}", account=pid, src=path, off=None, len=None,
        folder=folder_from(labels) if labels else "inbox",
        labels=json.dumps([label_names.get(x) or SYSTEM_LABELS.get(x) or x for x in labels]),
        unread=int(bool(unread)), starred=int("10" in labels),
        extra=json.dumps(keep)[:6000] if keep else None)
    return row


def run(job_key=None, pid="proton"):
    job_key = job_key or f"{pid}:import"
    root = source_of(pid)
    if not root or not os.path.isdir(root):
        raise FileNotFoundError("Choose your Proton export folder first.")
    conn = connect()
    known = {r[0] for r in conn.execute("SELECT uid FROM emails WHERE account=?", (pid,))}
    label_names = find_label_names(root)
    set_job(job_key, total=0, done=0, message="Looking for .eml files")
    todo = [t for t in walk_pairs(root) if f"{pid}:{t[1]}" not in known]
    total, errors, with_meta, keys = len(todo), 0, 0, Counter()
    set_job(job_key, total=total, done=0, message=f"{total:,} new messages to read ({len(known):,} already imported)")
    import pool
    from parse_worker import proton_batch
    i = 0
    batches = ((pid, label_names, b) for b in pool.chunked(todo, 100))
    first = not known
    set_job(job_key, message=f"{total:,} new messages to read, using {pool.workers(first)} of {pool.cores()} cores" + (" (first import)" if first else ""))
    for rows, k in pool.map_batches(proton_batch, batches, total, lambda: should_stop(job_key), first):
        keys.update(k)
        for row, had_meta in rows:
            if row is None:
                errors += 1
                continue
            conn.execute(INSERT, row)
            with_meta += had_meta
        i += len(rows)
        conn.commit()
        set_job(job_key, done=i, message=f"Read {i:,} of {total:,}")
    conn.commit()
    conn.close()
    old = {}
    try:
        from common import kv_get
        old = kv_get(f"{pid}:meta_keys", {}) or {}
    except Exception:
        pass
    for k, v in keys.items():
        old[k] = old.get(k, 0) + v
    kv_set(f"{pid}:meta_keys", old)
    done = i
    set_job(job_key, done=done if should_stop(job_key) else total,
            message=f"Imported {total - errors:,} new messages ({with_meta:,} with metadata JSON, {errors} unreadable)")
