"""Installs the packages in requirements.txt if they are missing.

Used by the launcher (start.py) and again right before the AI step, so the
app works even if it was started some other way.
"""
import importlib
import importlib.util
import re
import subprocess
import sys
import threading

from common import ROOT


def required_packages():
    names = []
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            names.append(re.split(r"[<>=!~\[; ]", line, maxsplit=1)[0])
    return names


def missing_packages():
    return [n for n in required_packages() if importlib.util.find_spec(n.replace("-", "_")) is None]


_lock = threading.Lock()   # two parts of the app may ask at once; pip must run once


def ensure_requirements(log=print):
    with _lock:
        _ensure(log)


def _ensure(log):
    missing = missing_packages()
    if not missing:
        return
    log(f"Downloading required package(s): {', '.join(missing)}. This only happens once.")
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--timeout", "15", "--require-hashes", "-r", str(ROOT / "requirements.lock")],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-3:]
        raise RuntimeError(
            "Could not download " + ", ".join(missing) + ". Check your internet connection and try again. "
            + " ".join(tail)
        )
    importlib.invalidate_caches()
    log("Download finished.")
