"""Updates from GitHub, with the Windows installer.

Settings > Update asks GitHub (only when you press the button) for the newest release of this repository. On Windows, in a copy
installed with Setup.exe, "Download and install" fetches that release's Setup.exe, checks it against the release's SHA256SUMS.txt,
starts it and closes the app; the installer waits for the app to close, updates it and opens it again. Your data, settings,
PIN and own rules are kept by the installer. Elsewhere the app only tells you a newer version exists and links to it.

The test edition follows the test releases (tag test-v<version>), the normal edition the normal ones, so the two never mix.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = "SoggyBrisket/email-sorter"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
API = f"https://api.github.com/repos/{REPO}/releases"
MAX_SETUP = 300_000_000
_SPLIT = re.compile(r"[.\-]")


def version(root=ROOT):
    try:
        return (root / "VERSION").read_text().strip()
    except OSError:
        return "unknown"


def test_edition(root=ROOT):
    return (root / "testlab.py").exists()


def installed_with_setup(root=ROOT):
    """Setup.exe puts its own Python in the app folder; only such a copy can be updated by running the next Setup.exe."""
    return os.name == "nt" and (root / "python" / "python.exe").exists()


def vkey(v):
    """'2026.12.21.7' -> (2026, 12, 21, 7). Anything that is not a number counts as 0, so a strange tag never looks newest."""
    out = []
    for p in _SPLIT.split(str(v or "").lstrip("v")):
        out.append(int(p) if p.isdigit() else 0)
    return tuple(out + [0] * (4 - len(out)))[:4]


def _get(url, limit=2_000_000, timeout=20):
    if not url.startswith("https://"):
        raise ValueError("Only https downloads are used.")
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "email-sorter-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The download is larger than expected.")
    return data


def _releases():
    try:
        return json.loads(_get(API + "?per_page=30"))
    except Exception as e:
        raise ConnectionError(f"Could not reach GitHub ({e.__class__.__name__}). Check your internet connection, or look at {RELEASES_PAGE} yourself.") from e


def pick(releases, test, have):
    """The newest release for this edition that is newer than `have`, with its Setup.exe and checksum file, or None."""
    best = None
    for r in releases:
        if r.get("draft"):
            continue
        tag = str(r.get("tag_name") or "")
        if test != tag.startswith("test-v") or not (tag.startswith("v") or tag.startswith("test-v")):
            continue
        v = tag[len("test-v"):] if test else tag[1:]
        if vkey(v) <= vkey(have) or (best and vkey(v) <= vkey(best["version"])):
            continue
        want = f"EmailSorter-Setup-{v}{'-Test' if test else ''}.exe"
        assets = {a.get("name"): a for a in r.get("assets") or []}
        setup, sums = assets.get(want), assets.get("SHA256SUMS.txt")
        best = {"version": v, "tag": tag, "page": r.get("html_url") or RELEASES_PAGE, "notes": str(r.get("body") or "")[:4000],
                "setup": setup and {"name": want, "url": setup.get("browser_download_url"), "size": setup.get("size") or 0},
                "sums": sums and sums.get("browser_download_url")}
    return best


def check():
    have = version()
    found = pick(_releases(), test_edition(), have)
    return {"have": have, "test": test_edition(), "newer": found, "can_install": bool(found and found["setup"] and found["sums"] and installed_with_setup()),
            "page": RELEASES_PAGE}


def download_and_run(expect_version):
    """Download the newer Setup.exe, check it, start it. The caller closes the app right after; the installer waits for that."""
    if not installed_with_setup():
        raise ValueError("This copy was not installed with Setup.exe, so it cannot update itself. Download the new version from GitHub.")
    found = pick(_releases(), test_edition(), version())
    if not found or found["version"] != expect_version or not found["setup"] or not found["sums"]:
        raise ValueError("That update is no longer offered. Press Check for updates again.")
    sums = _get(found["sums"], 200_000).decode("utf-8", "replace")
    want = None
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == found["setup"]["name"]:
            want = parts[0].lower()
    if not want or not re.fullmatch(r"[0-9a-f]{64}", want):
        raise ValueError("The release has no checksum for its installer, so it was not used.")
    data = _get(found["setup"]["url"], MAX_SETUP, timeout=120)
    if hashlib.sha256(data).hexdigest() != want:
        raise ValueError("The downloaded installer does not match the release's checksum, so it was not used.")
    d = Path(tempfile.gettempdir()) / "EmailSorter-update"
    d.mkdir(parents=True, exist_ok=True)
    exe = d / found["setup"]["name"]
    exe.write_bytes(data)
    # /SILENT: only a progress window. /UPDATE=1: the installer waits for this app to close, then opens it again when done.
    subprocess.Popen([str(exe), "/SILENT", "/SP-", "/NOCANCEL", "/UPDATE=1"], close_fds=True,
                     creationflags=(0x00000008 | 0x00000200) if os.name == "nt" else 0,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"version": found["version"], "installer": str(exe)}
