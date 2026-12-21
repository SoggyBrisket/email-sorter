"""Parse mail on all CPU cores. Falls back to one core when there are few messages or a pool cannot start."""
import multiprocessing
import os
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

MIN_ITEMS = 400


def cores():
    """Cores this program may use (respects CPU limits such as containers and taskset)."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return max(1, os.cpu_count() or 1)


def workers(first=False):
    """How many worker processes to use. The first import of a mailbox uses every core (the whole job is waiting on it);
    later imports use half so the computer stays responsive. Both numbers can be set in Settings > Performance (0 = automatic)."""
    from common import load_settings
    cfg = load_settings().get("performance", {})
    try:
        want = int(cfg.get("first_import_workers" if first else "workers") or 0)
    except (TypeError, ValueError):
        want = 0
    n = cores()
    if want <= 0:
        want = n if first else max(1, n // 2)
    return max(1, min(want, n, 32))


def map_batches(fn, batches, total_hint=0, stop=lambda: False, first=False):
    """Yield fn(batch) for each batch, in order, using worker processes. `batches` may be a generator.
    fn must be a module-level function and its arguments and results must be picklable."""
    n = workers(first)
    if n < 2 or total_hint < MIN_ITEMS:
        for b in batches:
            if stop():
                return
            yield fn(b)
        return
    try:
        ex = ProcessPoolExecutor(max_workers=n, mp_context=multiprocessing.get_context("spawn"))
    except Exception:
        for b in batches:
            if stop():
                return
            yield fn(b)
        return
    pending = deque()
    broken = False
    try:
        it = iter(batches)
        exhausted = False
        while True:
            while not exhausted and not broken and len(pending) < n * 3 and not stop():
                try:
                    b = next(it)
                except StopIteration:
                    exhausted = True
                    break
                pending.append((b, ex.submit(fn, b)))
            if broken and not exhausted and not pending:
                try:
                    pending.append((next(it), None))
                except StopIteration:
                    exhausted = True
            if not pending:
                return
            b, fut = pending.popleft()
            try:
                if fut is None:
                    raise BrokenProcessPool()
                res = fut.result()
            except BrokenProcessPool:
                broken = True   # workers could not start (for example a script without a main guard): do the work here
                res = fn(b)
            yield res
            if stop():
                return
    finally:
        ex.shutdown(wait=False, cancel_futures=True)


def chunked(iterable, size):
    buf = []
    for x in iterable:
        buf.append(x)
        if len(buf) >= size:
            yield buf
            buf = []
    if buf:
        yield buf
