"""Conversation keys for mail that was imported before threads existed.

New mail gets its key while it is read (mailparse.thread_key). Older rows have thread = NULL; this fills them in from the
message headers, a little at a time in the background, so the app stays usable. Rows whose file cannot be read right now
(export folder moved, app locked) are left alone and tried again next time.
"""
import os
import threading
import time

import common
import mailparse

_RUN = {"on": False}
_LOCK = threading.Lock()


def _head(row):
    """The first bytes of the stored message (headers are all that is needed), or None."""
    src = row["src"]
    if not src or not os.path.exists(src):
        return None
    if src.endswith(".enc"):
        import security
        return security.load_file(src)
    with open(src, "rb") as f:
        if row["off"] is not None:
            f.seek(row["off"])
        return f.read(min(row["len"] or 65536, 65536) if row["off"] is not None else 65536)


def backfill_some(limit=400, skip=()):
    """Fill in up to `limit` rows. Returns (rows done, rows that could not be read)."""
    conn = common.connect(check=False)
    try:
        marks = ",".join("?" * len(skip))
        rows = conn.execute("SELECT id, src, off, len, msgid FROM emails WHERE thread IS NULL" + (f" AND id NOT IN ({marks})" if skip else "") + " LIMIT ?",
                            (*skip, limit)).fetchall()
        done, failed, out = 0, [], []
        for r in rows:
            try:
                raw = _head(r)
            except Exception:
                raw = None
            if raw is None:
                failed.append(r["id"])
                continue
            msg = mailparse.parse_bytes(raw, headers_only=True)
            out.append((mailparse.thread_key(msg, (r["msgid"] or "").strip("<>")), r["id"]))
            done += 1
        conn.executemany("UPDATE emails SET thread=? WHERE id=?", out)
        conn.commit()
        return done, failed
    finally:
        conn.close()


def _loop():
    skip = set()
    try:
        while True:
            done, failed = backfill_some(400, tuple(skip)[:500])
            skip.update(failed)
            if done:
                common.bump()
                common.notify()
            if not done and not failed or len(skip) > 500:
                break
            if not done:
                break
            time.sleep(0.05)   # leave room for the window and imports
    except Exception:
        pass
    finally:
        _RUN["on"] = False


def kick():
    """Start the background fill if it is not already running. Safe to call as often as you like."""
    with _LOCK:
        if _RUN["on"]:
            return
        _RUN["on"] = True
    threading.Thread(target=_loop, daemon=True, name="threads-backfill").start()


def pending():
    conn = common.connect(check=False)
    try:
        return conn.execute("SELECT COUNT(*) FROM emails WHERE thread IS NULL").fetchone()[0]
    finally:
        conn.close()
