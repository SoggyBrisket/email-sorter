"""Opens the app in its own window instead of a browser tab.

It uses the "app mode" every Chromium-based browser has (Edge, Chrome, Chromium, Brave, Vivaldi): a plain window with no
tabs and no address bar, its own icon in the taskbar, and a separate profile folder so it never mixes with your browsing.
Nothing is installed. If none of those browsers is found, or you turn it off in Settings > General, your normal browser
opens a tab as before.

One copy at a time: the launcher and the app each hold a lock file for as long as they run. Starting the app again finds the lock taken, asks
the running copy to show itself, and ends. The running copy brings its window to the front, or opens one if it has none.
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
from urllib.parse import parse_qs, urlparse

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


NATIVE = {"failed": False, "proc": None}
ON_CLOSED = None   # set by the server: called when the native window is closed by the user


def native_wanted():
    """Own frameless window: Windows only, needs the optional pywebview package, can be switched off in Settings > App."""
    if os.name != "nt" or NATIVE["failed"] or importlib.util.find_spec("webview") is None:
        return False
    try:
        return load_settings().get("window", {}).get("engine", "auto") == "auto"
    except Exception:
        return True


def _was_closing():
    """True if the page said goodbye a moment ago: then you closed the window, however its process ended."""
    import appctl
    return time.time() - appctl.ALIVE["closing"] < 15


def _open_native(url):
    log = open(ROOT / "data" / "window.log", "a", encoding="utf-8", errors="replace")
    proc = subprocess.Popen([sys.executable, str(ROOT / "appwindow.py"), _address(url)], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                            creationflags=0x08000000)
    NATIVE["proc"] = proc

    def watch():
        code = proc.wait()
        if code != 0:
            log.write(time.strftime("%Y-%m-%d %H:%M:%S ") + f"the window ended with code {code & 0xFFFFFFFF:#010x}\n")
            log.flush()
        if code != 0 and not _was_closing():
            # It did not start (no WebView2, old Windows...) or it crashed. Either way this is not you closing the window:
            # keep the app running and open the browser window instead for the rest of this run.
            NATIVE["failed"], NATIVE["proc"] = True, None
            WINDOW["opened"] = time.time()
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


SIGNIN_PROFILE = ROOT / "data" / "window-signin"


def open_signin(url, native_failed=False):
    """The small window with a sign-in code (signin.py): (its process, is it the app's own kind). A browser tab, the last resort, has no process."""
    if os.name == "nt" and not native_failed and importlib.util.find_spec("webview") is not None:
        try:
            with open(ROOT / "data" / "window.log", "a", encoding="utf-8", errors="replace") as log:
                return subprocess.Popen([sys.executable, str(ROOT / "signwindow.py"), url], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=0x08000000), True
        except OSError:
            pass
    exe = find_browser()
    if exe:
        try:
            SIGNIN_PROFILE.mkdir(parents=True, exist_ok=True)
            cmd = [exe, f"--app={url}", f"--user-data-dir={SIGNIN_PROFILE}", "--no-first-run", "--no-default-browser-check", "--disable-features=Translate", "--window-size=420,420"]
            sz = screen_size()
            if sz:
                cmd.append(f"--window-position={max(0, sz[0] - 436)},{max(0, sz[1] - 436)}")
            return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL), False
        except OSError:
            pass
    webbrowser.open(url)
    return None, False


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


_held = {}


def hold(name):
    """Take the lock `name` until this process ends (however it ends: the system lets go of it). False if another copy has it."""
    if name in _held:
        return True
    try:
        (ROOT / "data").mkdir(parents=True, exist_ok=True)
        f = open(ROOT / "data" / f"{name}.lock", "a+b")
    except OSError:
        return True   # no lock possible here (a read-only folder): that is for the app itself to report
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _held[name] = f
    return True


def release(name):
    f = _held.pop(name, None)
    if f:
        f.close()


def first_copy(name, wait):
    """True: this is the only copy, go on and start. False: another copy is running and shows its window now. None: another copy has the lock, but does not answer."""
    end = time.time() + wait
    while True:
        if hold(name):   # free, or the other copy was just closing
            return True
        if ask_to_show():
            return False
        if time.time() > end:
            return None
        time.sleep(0.3)


def ask_to_show():
    """Ask the running copy to show its window. The key is in a file only you can read (see write_instance)."""
    inst = running_instance()
    if not inst:
        return False
    try:
        if os.name == "nt":
            import winapi
            winapi.allow_foreground()
        key = parse_qs(urlparse(inst["url"]).query)["k"][0]
        req = urllib.request.Request(f"http://127.0.0.1:{int(inst['port'])}/api/auth/show-window", b"{}",   # noqa: S310 (127.0.0.1)
                                     {"Content-Type": "application/json", "X-Requested-With": "sorter", "X-Launch-Key": key})
        with open_local(req, 25) as r:
            return bool(json.loads(r.read()).get("ok"))
    except Exception:
        return False


# ---- the one window of this copy ----
WINDOW = {"url": None, "opened": 0.0}   # url: set by the server; makes a fresh address for a window
_showing = threading.Lock()


def _browser_window_open():
    import appctl
    return appctl.ALIVE["open"] > 0


def focus_own():
    """Bring this copy's window to the front. False if it has none (or on a system where it cannot be done)."""
    if os.name != "nt":
        return False
    try:
        import winapi
        try:
            pid = int((ROOT / "data" / "window.pid").read_text())
        except (OSError, ValueError):
            pid = 0
        visible = winapi.user32().IsWindowVisible
        found = winapi.windows_of(lambda h, p: p == pid and visible(h) and winapi.title(h).startswith("Email Sorter"))
        if not found and _browser_window_open():   # the Edge / Chrome window that is used when the own one cannot start
            found = winapi.windows_of(lambda h, p: visible(h) and winapi.class_name(h) == "Chrome_WidgetWin_1" and winapi.title(h) == "Email Sorter")
        if found:
            winapi.to_front(found[0])
        return bool(found)
    except Exception:
        return False


def show():
    """Show this copy's window: bring it to the front if there is one, else open one. Never makes a second one."""
    with _showing:
        if focus_own():
            return "front"
        end = time.time() + 20
        while NATIVE["proc"] and NATIVE["proc"].poll() is None and time.time() < end:   # it is on its way
            if focus_own():
                return "front"
            time.sleep(0.2)
        if NATIVE["proc"] and NATIVE["proc"].poll() is None:
            return "opening"
        import appctl
        if not NATIVE["proc"] and time.time() - WINDOW["opened"] < 10 and appctl.ALIVE["closing"] < WINDOW["opened"]:
            return "opening"   # a browser window takes a moment to come up
        WINDOW["opened"] = time.time()
        return open_window(WINDOW["url"])


def close_own():
    """Close the app's own window(s) when the app stops."""
    if os.name != "nt":
        return
    try:
        import winapi
        winapi.close_app_windows(sys.executable)
    except Exception:
        pass
