"""Updates from GitHub, with the Windows installer.

Settings > Update asks GitHub (only when you press the button) for the newest release of this repository. On Windows, in a copy
installed with Setup.exe, "Download and install" fetches that release's Setup.exe, checks it, starts it and closes the app; the
installer waits for the app to close, updates it (and puts the old version back if the new one does not start) and opens it again.
Your data, settings, PIN and own rules are kept by the installer. Elsewhere the app only tells you a newer version exists.

What has to be true before anything is run:
  * the release is newer than this copy, and its version is a plain year.month.day.build number;
  * the files come from this repository's own release address. Links in GitHub's answer are not followed; every hop must be HTTPS and
    stay on GitHub;
  * if update_key.txt holds a key: the release's SHA256SUMS.txt carries a valid Ed25519 signature made with it;
  * the installer matches that SHA256SUMS.txt (and the digest GitHub itself recorded, when it gives one). It is checked again after it
    was written to disk, while it is held open so that nothing can swap it before it starts.

The test edition follows the test releases (tag test-v<version>), the normal edition the normal ones, so the two never mix.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
REPO = "SoggyBrisket/email-sorter"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
API = f"https://api.github.com/repos/{REPO}/releases"
MAX_SETUP = 300_000_000
TEMP_PREFIX = "EmailSorter-update-"
_VERSION = re.compile(r"20[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,4}")
_installing = threading.Lock()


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
    """'2026.12.21.7' -> (2026, 12, 21, 7). Anything that is not such a version sorts below every real one."""
    return tuple(int(p) for p in v.split(".")) if _VERSION.fullmatch(str(v or "")) else (0, 0, 0, 0)


# ---------- downloading ----------

def allowed_url(url):
    """HTTPS, on GitHub, on the normal port and without a user name in front."""
    u = urlsplit(url)
    host = (u.hostname or "").lower()
    try:
        port = u.port
    except ValueError:
        return False
    return (u.scheme == "https" and port in (None, 443) and u.username is None and u.password is None
            and (host in ("github.com", "api.github.com") or host.endswith(".githubusercontent.com")))


class _StayOnGitHub(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed_url(newurl):
            raise ValueError("GitHub pointed to an address outside GitHub, so the download was stopped.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get(url, limit=2_000_000, timeout=20, on_part=None):
    if not allowed_url(url):
        raise ValueError("Only HTTPS downloads from GitHub are used.")
    opener = urllib.request.build_opener(_StayOnGitHub(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json" if url.startswith(API) else "*/*", "User-Agent": "email-sorter-updater"})   # noqa: S310 (allowed_url)
    with opener.open(req, timeout=timeout) as r:
        parts, n = [], 0
        while n <= limit:
            part = r.read(min(1 << 18, limit + 1 - n))
            if not part:
                break
            parts.append(part)
            n += len(part)
            if on_part:
                on_part(n)
        whole = r.headers.get("Content-Length")
    if n > limit:
        raise ValueError("The download is larger than expected.")
    if whole and whole.isdigit() and int(whole) != n:
        raise ConnectionError("The download stopped halfway. Check your internet connection and try again.")
    return b"".join(parts)


def _releases():
    try:
        got = json.loads(_get(API + "?per_page=30"))
    except urllib.error.HTTPError as e:
        why = "GitHub is limiting requests from your network right now; try again in an hour" if e.code in (403, 429) else f"GitHub answered with error {e.code}"
        raise ConnectionError(f"{why}. You can also look at {RELEASES_PAGE} yourself.") from e
    except Exception as e:
        raise ConnectionError(f"Could not reach GitHub ({e.__class__.__name__}). Check your internet connection, or look at {RELEASES_PAGE} yourself.") from e
    if not isinstance(got, list):
        raise ConnectionError("GitHub gave an answer the app does not understand. Try again later.")
    return got


def _file(tag, name):
    """The address of a release file, built here and not taken from GitHub's answer."""
    return f"https://github.com/{REPO}/releases/download/{tag}/{name}"


def pick(releases, test, have):
    """The newest release for this edition that is newer than `have`, with its Setup.exe and checksum file, or None."""
    best = None
    for r in releases:
        if not isinstance(r, dict) or r.get("draft") or (r.get("prerelease") and not test):
            continue
        tag, start = str(r.get("tag_name") or ""), "test-v" if test else "v"
        v = tag[len(start):]
        if not tag.startswith(start) or not _VERSION.fullmatch(v):
            continue
        if vkey(v) <= vkey(have) or (best and vkey(v) <= vkey(best["version"])):
            continue
        want = f"EmailSorter-Setup-{v}{'-Test' if test else ''}.exe"
        assets = {a.get("name"): a for a in r.get("assets") or [] if isinstance(a, dict)}
        setup = assets.get(want)
        best = {"version": v, "tag": tag, "page": f"{RELEASES_PAGE}/tag/{tag}", "notes": str(r.get("body") or "")[:4000],
                "setup": setup and {"name": want, "url": _file(tag, want), "size": int(setup.get("size") or 0), "digest": str(setup.get("digest") or "")},
                "sums": _file(tag, "SHA256SUMS.txt") if "SHA256SUMS.txt" in assets else None}
    return best


def check():
    have = version()
    found = pick(_releases(), test_edition(), have)
    return {"have": have, "test": test_edition(), "newer": found, "can_install": bool(found and found["setup"] and found["sums"] and installed_with_setup()),
            "page": RELEASES_PAGE, "signed": bool(trusted_keys())}


# ---------- checking ----------

def trusted_keys(root=ROOT):
    """The public keys in update_key.txt. A line that is not a key is an error: a damaged file must not switch signatures off."""
    try:
        text = (root / "update_key.txt").read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    keys = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            try:
                key = base64.b64decode(line, validate=True)
            except ValueError:
                key = b""
            if len(key) != 32:
                raise ValueError("The app's update key file is damaged, so updates cannot be checked. Install the newest version from GitHub yourself.")
            keys.append(key)
    return keys


def check_signature(data, signature, keys):
    """Raises ValueError unless `signature` (base64) over `data` was made with one of the keys."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        sig = base64.b64decode(signature.strip(), validate=True)
    except ValueError:
        sig = b""
    for key in keys:
        try:
            Ed25519PublicKey.from_public_bytes(key).verify(sig, data)
            return
        except InvalidSignature:
            continue
    raise ValueError("The release is not signed with Email Sorter's update key, so it was not used.")


def checksum_for(sums, name):
    """The SHA-256 of `name` in a SHA256SUMS.txt."""
    found = {parts[0].lower() for parts in (line.split() for line in sums.splitlines()) if len(parts) == 2 and parts[1].lstrip("*") == name}
    if len(found) != 1 or not re.fullmatch(r"[0-9a-f]{64}", next(iter(found))):
        raise ValueError("The release has no usable checksum for its installer, so it was not used.")
    return found.pop()


def _hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for part in iter(lambda: f.read(1 << 20), b""):
            h.update(part)
    return h.hexdigest()


def _clear_old():
    """Installers from earlier updates (ours by name, in your temporary folder)."""
    for d in Path(tempfile.gettempdir()).glob(TEMP_PREFIX + "*"):
        if d.is_dir() and not d.is_symlink():
            shutil.rmtree(d, ignore_errors=True)


def store_checked(data, name, want):
    """Write the installer into a new private folder and return (path, handle). The handle keeps it from being changed or replaced (Windows)."""
    if hashlib.sha256(data).hexdigest() != want:
        raise ValueError("The downloaded installer does not match the release's checksum, so it was not used.")
    _clear_old()
    exe = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX)) / name   # a new folder: no file could be waiting in it for the installer to load
    with open(exe, "xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    hold = None
    if os.name == "nt":
        import winapi
        hold = winapi.hold_for_reading(exe)
    if _hash_file(exe) != want:
        raise ValueError("The installer changed on disk before it could start, so it was not used. Check this computer for malware.")
    return exe, hold


# What the page shows while an update runs: idle, looking, downloading, checking, starting, closing or failed.
_progress = {"state": "idle", "version": "", "done": 0, "total": 0, "error": ""}
_starting = threading.Lock()
_worker = None


def progress():
    return dict(_progress)


def start(expect_version, close_app):
    """Download and install in the background. Asking again while it runs changes nothing: you get the progress of the one that is running."""
    global _worker

    def go():
        try:
            download_and_run(expect_version)
            _progress.update(state="closing")
            time.sleep(1.5)   # the page asks twice a second: let it show that the installer has taken over
            close_app()
        except (ConnectionError, ValueError, OSError) as e:
            _progress.update(state="failed", error=str(e))
        except Exception as e:
            _progress.update(state="failed", error=f"The update did not work ({type(e).__name__}). Nothing was changed.")
    with _starting:
        if (_worker and _worker.is_alive()) or _progress["state"] == "closing":
            return progress()
        if not installed_with_setup():
            raise ValueError("This copy was not installed with Setup.exe, so it cannot update itself. Download the new version from GitHub.")
        _progress.update(state="looking", version=expect_version, done=0, total=0, error="")
        _worker = threading.Thread(target=go, daemon=True, name="update")
        _worker.start()
        return progress()


def download_and_run(expect_version):
    """Download the newer Setup.exe, check it, start it. The caller closes the app right after; the installer waits for that."""
    if not installed_with_setup():
        raise ValueError("This copy was not installed with Setup.exe, so it cannot update itself. Download the new version from GitHub.")
    if not _installing.acquire(blocking=False):
        raise ValueError("An update is already being installed.")
    try:
        found = pick(_releases(), test_edition(), version())
        if not found or found["version"] != expect_version or not found["setup"] or not found["sums"]:
            raise ValueError("That update is no longer offered. Press Check for updates again.")
        raw, keys = _get(found["sums"], 200_000), trusted_keys()
        if keys:
            try:
                sig = _get(found["sums"] + ".sig", 10_000)
            except urllib.error.HTTPError:
                raise ValueError("The release is not signed with Email Sorter's update key, so it was not used.")
            check_signature(raw, sig, keys)
        want = checksum_for(raw.decode("utf-8", "replace"), found["setup"]["name"])
        if found["setup"]["digest"] not in ("", "sha256:" + want):
            raise ValueError("GitHub's own record of the installer does not match the release's checksum, so it was not used.")
        _progress.update(state="downloading", done=0, total=found["setup"]["size"])
        data = _get(found["setup"]["url"], MAX_SETUP, timeout=120, on_part=lambda n: _progress.update(done=n))
        _progress.update(state="checking")
        exe, _hold = store_checked(data, found["setup"]["name"], want)
        _progress.update(state="starting")
        # /SILENT: only a progress window. /UPDATE=1: the installer waits for this app to close, then opens it again when done.
        p = subprocess.Popen([str(exe), "/SILENT", "/SP-", "/NOCANCEL", "/UPDATE=1"], close_fds=True, cwd=str(exe.parent),
                             creationflags=(0x00000008 | 0x00000200) if os.name == "nt" else 0,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.5)
        if p.poll() not in (None, 0):   # stopped by Windows or an antivirus: keep the app open
            raise ValueError(f"The installer did not start (code {p.returncode & 0xFFFFFFFF:#010x}). The app was not changed. You can run {exe} yourself.")
        return {"version": found["version"], "installer": str(exe)}
    except urllib.error.URLError as e:
        raise ConnectionError(f"The download from GitHub did not work ({e}). Nothing was changed.") from e
    finally:
        _installing.release()
