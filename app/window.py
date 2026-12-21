"""Opens the app in its own window instead of a browser tab.

It uses the "app mode" every Chromium-based browser has (Edge, Chrome, Chromium, Brave, Vivaldi): a plain window with no
tabs and no address bar, its own icon in the taskbar, and a separate profile folder so it never mixes with your browsing.
Nothing is installed. If none of those browsers is found, or you turn it off in Settings > General, your normal browser
opens a tab as before. Closing the window does not stop the app (the Betterbird sync keeps working); starting the app
again just opens a new window on the copy that is already running.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from common import ROOT, load_settings, open_local

INSTANCE = ROOT / "data" / "instance.json"
PROFILE = ROOT / "data" / "window"

WIN_PATHS = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe",
             r"Vivaldi\Application\vivaldi.exe", r"Chromium\Application\chrome.exe"]
MAC_APPS = ["Microsoft Edge", "Google Chrome", "Brave Browser", "Chromium", "Vivaldi"]
LINUX_NAMES = ["microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "vivaldi"]


def find_browser():
    if os.name == "nt":
        for base in filter(None, (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"), os.environ.get("LOCALAPPDATA"))):
            for rel in WIN_PATHS:
                p = Path(base) / rel
                if p.is_file():
                    return str(p)
        return None
    if sys.platform == "darwin":
        for app in MAC_APPS:
            for root in ("/Applications", str(Path.home() / "Applications")):
                p = Path(root) / f"{app}.app" / "Contents" / "MacOS" / app
                if p.is_file():
                    return str(p)
        return None
    for n in LINUX_NAMES:
        p = shutil.which(n)
        if p:
            return p
    return None


def screen_size():
    """Usable screen size in logical pixels (Windows); None elsewhere."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        import winapi
        rect = wintypes.RECT()
        winapi.user32().SystemParametersInfoW(48, 0, ctypes.byref(rect), 0)   # SPI_GETWORKAREA
        return rect.right - rect.left, rect.bottom - rect.top
    except Exception:
        return None


def command(url, exe):
    cmd = [exe, f"--app={url}", f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check", "--disable-features=Translate"]
    if not (PROFILE / "Local State").exists():   # first time only: after that the browser remembers where you put and sized the window
        sz = screen_size()
        if sz:
            w, h = int(min(max(sz[0] * 0.85, 1000), 1700)), int(min(max(sz[1] * 0.88, 680), 1050))
            cmd += [f"--window-size={w},{h}", f"--window-position={max(0, (sz[0] - w) // 2)},{max(0, (sz[1] - h) // 2)}"]
        else:
            cmd.append("--window-size=1320,880")
    return cmd


def _address(url):
    """The address to open. Callers may pass a function that makes a fresh one, because the sign-in key in it works only once."""
    return url() if callable(url) else url


NATIVE = {"failed": False}
ON_CLOSED = None   # set by the server: called when the native window is closed by the user


def native_wanted():
    """Own frameless window: Windows only, needs the optional pywebview package, can be switched off in Settings > App."""
    if os.name != "nt" or NATIVE["failed"] or importlib.util.find_spec("webview") is None:
        return False
    try:
        return load_settings().get("window", {}).get("engine", "auto") == "auto"
    except Exception:
        return True


def _open_native(url):
    log = open(ROOT / "data" / "window.log", "a", encoding="utf-8", errors="replace")
    proc = subprocess.Popen([sys.executable, str(ROOT / "appwindow.py"), _address(url)], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                            creationflags=0x08000000)

    def watch():
        code = proc.wait()
        if code != 0:
            # It did not start (no WebView2, old Windows...) or it crashed. Either way this is not you closing the window:
            # keep the app running and open the browser window instead for the rest of this run.
            NATIVE["failed"] = True
            try:
                log.write(time.strftime("%Y-%m-%d %H:%M:%S ") + f"the window stopped with code {code & 0xFFFFFFFF:#010x}; opening the browser window instead\n")
                log.flush()
            except (OSError, ValueError):
                pass
            _open_chromium(url)
        elif ON_CLOSED:
            try:
                ON_CLOSED()
            except Exception:
                pass
    threading.Thread(target=watch, daemon=True, name="native-window").start()


def _open_chromium(url):
    url = _address(url)
    exe = find_browser()
    if exe:
        try:
            PROFILE.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(command(url, exe), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             **({"creationflags": 0x00000008} if os.name == "nt" else {"start_new_session": True}))
            return "window"
        except OSError:
            pass
    webbrowser.open(url)
    return "tab"


def open_window(url):
    """Own window if possible, else a browser tab. Returns which one was used."""
    try:
        want = load_settings().get("window", {}).get("app_mode", True)
    except Exception:
        want = True
    if not want:
        webbrowser.open(_address(url))
        return "tab"
    if native_wanted():
        try:
            (ROOT / "data").mkdir(parents=True, exist_ok=True)
            _open_native(url)
            return "window"
        except OSError:
            pass
    return _open_chromium(url)


LAB_PROFILE = ROOT / "data" / "window-lab"


def open_lab(url):
    """The test lab's fake Betterbird: always its own second window (separate from the app's window), so both can be seen at once."""
    try:
        want = load_settings().get("window", {}).get("app_mode", True)
    except Exception:
        want = True
    exe = find_browser() if want else None
    if exe:
        try:
            LAB_PROFILE.mkdir(parents=True, exist_ok=True)
            cmd = [exe, f"--app={url}", f"--user-data-dir={LAB_PROFILE}", "--no-first-run", "--no-default-browser-check", "--disable-features=Translate"]
            if not (LAB_PROFILE / "Local State").exists():
                cmd.append("--window-size=1180,780")
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             **({"creationflags": 0x00000008} if os.name == "nt" else {"start_new_session": True}))
            return "window"
        except OSError:
            pass
    webbrowser.open(url)
    return "tab"


def write_instance(port, url):
    try:
        INSTANCE.parent.mkdir(parents=True, exist_ok=True)
        INSTANCE.unlink(missing_ok=True)
        # it holds this run's sign-in link, so it is private from the moment it exists
        with os.fdopen(os.open(INSTANCE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(json.dumps({"port": port, "url": url, "pid": os.getpid()}))
    except OSError:
        pass


def clear_instance():
    try:
        d = json.loads(INSTANCE.read_text())
        if d.get("pid") == os.getpid():
            INSTANCE.unlink()
    except (OSError, ValueError):
        pass


def running_instance():
    """The copy of the app that is already running, if any: {port, url}."""
    try:
        d = json.loads(INSTANCE.read_text())
        with open_local(f"http://127.0.0.1:{int(d['port'])}/api/ingest/hello", 1.5) as r:
            if json.loads(r.read()).get("app") == "email-sorter":
                return d
    except Exception:
        pass
    return None


def one_time_url(inst):
    """The address for a new window on the copy that is already running, with a key that works once (see auth/window-key in server.py)."""
    base = f"http://127.0.0.1:{int(inst['port'])}/"
    try:
        key = parse_qs(urlparse(inst["url"]).query)["k"][0]
        req = urllib.request.Request(base + "api/auth/window-key", b"{}", {"Content-Type": "application/json", "X-Requested-With": "sorter", "X-Launch-Key": key})   # noqa: S310 (127.0.0.1)
        with open_local(req, 5) as r:
            return base + "?k=" + quote(json.loads(r.read())["key"])
    except Exception:
        return base   # a PIN is set: the window asks for it


def close_own():
    """Close the app's own window(s) when the app stops."""
    if os.name != "nt":
        return
    try:
        import winapi
        winapi.close_app_windows(sys.executable)
    except Exception:
        pass
