"""One copy at a time: starts the app several times at once and checks there is one app and one window (Linux and macOS; Windows: win_app_check.py).

A stand-in for the browser notes each window it is asked to open and keeps a page connected, like the real one.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FAILS = []


def check(cond, msg):
    print(("ok    " if cond else "FAIL  ") + msg, flush=True)
    if not cond:
        FAILS.append(msg)


def main():
    work = Path(tempfile.mkdtemp(prefix="es-single-"))
    app, bin_ = work / "app", work / "bin"
    shutil.copytree(REPO / "app", app, ignore=shutil.ignore_patterns("data", "output", "__pycache__", ".venv", "python"))
    (app / "config" / "settings.json").write_text(json.dumps({"security": {"skip_setup": True}}))
    bin_.mkdir()
    (bin_ / "microsoft-edge").write_text(f'#!/bin/sh\necho "$1" >> "{work}/windows"\n')
    (bin_ / "microsoft-edge").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SORTER")}
    env["PATH"] = f"{bin_}:{env['PATH']}"

    def start():
        return subprocess.Popen([sys.executable, "-u", "server.py"], cwd=app, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    windows = lambda: (work / "windows").read_text().split() if (work / "windows").exists() else []
    procs = []
    try:
        procs = [start() for _ in range(6)]
        end = time.time() + 60
        while time.time() < end and (sum(p.poll() is None for p in procs) > 1 or not windows()):
            time.sleep(0.2)
        alive = [p for p in procs if p.poll() is None]
        rest = [p for p in procs if p not in alive]
        check(len(alive) == 1, f"six starts at once leave one app running ({len(alive)})")
        check(all(p.returncode == 0 and "already running" in p.stdout.read() for p in rest), "the other starts say so and end without an error")
        time.sleep(1)
        check(len(windows()) == 1, f"and one window ({len(windows())})")
        check(all(re.search(r"\?k=[\w-]{20,}$", w) for w in windows()), "the window gets its own one-time key")
        inst = json.loads((app / "data" / "instance.json").read_text())
        check(all(inst["url"].split("k=")[1] not in w for w in windows()), "the reusable key is never on a command line")
        # killed the hard way: nothing is left behind that stops the next start
        alive[0].send_signal(signal.SIGKILL)
        alive[0].wait()
        p = start()
        procs.append(p)
        end = time.time() + 30
        while time.time() < end and len(windows()) < 2:
            time.sleep(0.2)
        check(p.poll() is None and len(windows()) == 2, "after a crash the app starts again as usual")
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
        shutil.rmtree(work, ignore_errors=True)
    print(f"{len(FAILS)} check(s) FAILED" if FAILS else "single copy checks: all good")
    return 1 if FAILS else 0


if __name__ == "__main__":
    if os.name == "nt":
        sys.exit("Windows: use win_app_check.py")
    sys.exit(main())
