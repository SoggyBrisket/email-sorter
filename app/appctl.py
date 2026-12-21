"""App-level behavior that is not mail: closing with the window, watching Betterbird, opening it hidden, console visibility.

Nothing here touches your mail or exports. Windows-only parts (hiding/showing Betterbird's window) use ctypes from the standard library.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import common

ROOT = common.ROOT
CREATE_NO_WINDOW = 0x08000000
DETACHED = 0x00000008
LAUNCHER_PREFS = ROOT / "data" / "launcher.json"   # plain file the launcher can read even when settings are PIN-encrypted

# ---------------------------------------------------------------- window alive / quit when it closes
ALIVE = {"t": 0.0, "closing": 0.0, "seen": False, "mode": "", "open": 0}
BB = {"running": None, "hidden_by_us": False, "last_open": 0.0}


def touch(closing=False):
    now = time.time()
    if closing:
        ALIVE["closing"] = now
    else:
        ALIVE.update(t=now, closing=0.0, seen=True)


def event_open(delta):
    ALIVE["open"] = max(0, ALIVE["open"] + delta)
    if delta < 0:
        ALIVE["t"] = time.time()


def _cfg(group, key, default):
    try:
        return common.load_settings().get(group, {}).get(key, default)
    except Exception:
        return default


def start_quit_watcher(quit_fn, jobs_running=lambda: False):
    """Stops the app when its own window is gone. Only used when the app opened a window itself (not a browser tab)."""
    def loop():
        started = last = time.time()
        gone_since = None
        while True:
            time.sleep(1)
            now = time.time()
            if now - last > 30:   # the computer was asleep: give the window time to reconnect
                ALIVE.update(t=now, closing=0.0)
            last = now
            if ALIVE["mode"] != "window" or not _cfg("window", "quit_on_close", True):
                gone_since = None
                continue
            gone = False
            if ALIVE["open"] <= 0:
                if ALIVE["closing"] and now - ALIVE["closing"] > 4:
                    gone = True
                elif ALIVE["seen"] and now - ALIVE["t"] > 45:
                    gone = True
                elif not ALIVE["seen"] and now - started > 120:
                    gone = True
            if not gone:
                gone_since = None
                continue
            gone_since = gone_since or now
            try:
                busy = jobs_running()
            except Exception:
                busy = False
            if busy and now - gone_since < 120:   # let a running import finish, but not forever
                continue
            quit_fn()
            return
    threading.Thread(target=loop, daemon=True, name="quit-on-close").start()


def install_native_component():
    """Settings > App: try the optional native-window package again (runs in the background)."""
    def go():
        try:
            subprocess.run([sys.executable, str(ROOT / "start.py"), "--window-component"], cwd=ROOT, capture_output=True, timeout=300,
                           **({"creationflags": CREATE_NO_WINDOW} if os.name == "nt" else {}))
        except Exception:
            pass
        common.notify()
    threading.Thread(target=go, daemon=True, name="native-install").start()


def write_launcher_prefs():
    """The launcher starts before the app can read (possibly encrypted) settings, so it reads this small plain file."""
    try:
        LAUNCHER_PREFS.parent.mkdir(parents=True, exist_ok=True)
        LAUNCHER_PREFS.write_text(json.dumps({"show_console": bool(_cfg("window", "show_console", False))}))
    except OSError:
        pass


# ---------------------------------------------------------------- Betterbird
def app_name():
    n = str(_cfg("betterbird", "app_name", "betterbird") or "betterbird").strip().lower()
    return "".join(c for c in n if c.isalnum() or c in "-_") or "betterbird"


def find_exe():
    custom = str(_cfg("betterbird", "exe_path", "") or "").strip().strip('"')
    if custom and Path(custom).exists():
        return custom
    name = app_name()
    pretty = name.capitalize()
    if os.name == "nt":
        for base in filter(None, (os.environ.get("LOCALAPPDATA"), os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"))):
            for sub in (f"Programs\\{pretty}", pretty, f"Mozilla {pretty}", f"Programs\\Mozilla {pretty}"):
                p = Path(base) / sub / f"{name}.exe"
                if p.is_file():
                    return str(p)
        return None
    if sys.platform == "darwin":
        for root in ("/Applications", str(Path.home() / "Applications")):
            p = Path(root) / f"{pretty}.app"
            if p.exists():
                return str(p)
        return None
    return shutil.which(name)


def _run(cmd, timeout=8):
    kw = {"creationflags": CREATE_NO_WINDOW} if os.name == "nt" else {}
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw).stdout


def pids():
    """Process ids of the mail program, [] if it is not running."""
    name = app_name()
    try:
        if os.name == "nt":
            out = _run([common.system_exe("tasklist.exe"), "/FI", f"IMAGENAME eq {name}.exe", "/NH", "/FO", "CSV"])
            res = []
            for line in out.splitlines():
                parts = [p.strip('"') for p in line.split('","')]
                if len(parts) > 1 and parts[0].strip('"').lower() == f"{name}.exe" and parts[1].isdigit():
                    res.append(int(parts[1]))
            return res
        out = _run(["pgrep", "-ix", name]) or _run(["pgrep", "-ix", name + "-bin"])
        return [int(x) for x in out.split() if x.isdigit()]
    except Exception:
        return []


def running():
    return bool(pids())


def watch_betterbird():
    """Background check every few seconds. When it changes, the open window redraws (banner on/off)."""
    def loop():
        time.sleep(1.5)
        while True:
            try:
                now = running()
                if now != BB["running"]:
                    BB["running"] = now
                    if not now:
                        BB["hidden_by_us"] = False
                    common.notify()
            except Exception:
                pass
            time.sleep(5)
    threading.Thread(target=loop, daemon=True, name="betterbird-watch").start()


def info():
    running_now = BB["running"]
    if (ROOT / "testlab.py").exists() and not find_exe():
        try:   # test edition on a computer with no Betterbird: the fake one (its add-on talking to the app) counts as Betterbird running
            import ingest
            running_now = time.time() - ingest.STATE["last_seen"] < 90
        except Exception:
            pass
    return {"betterbird": {"running": running_now, "name": app_name(), "found": bool(find_exe()), "exe": find_exe() or "",
                           "banner": bool(_cfg("betterbird", "banner", True)), "hidden_by_us": BB["hidden_by_us"],
                           "hide_mode": _cfg("betterbird", "hide_mode", "hidden"), "can_hide": os.name == "nt" or sys.platform == "darwin"},
            "native": {"available": __import__("importlib.util").util.find_spec("webview") is not None, "windows": os.name == "nt",
                       "engine": _cfg("window", "engine", "auto")},
            "root": str(ROOT), "edition": "test" if (ROOT / "testlab.py").exists() else "standard", "windows": os.name == "nt", "platform": sys.platform,
            "installed": ROOT.name == "EmailSorter" or (ROOT / "data" / ".installed").exists()}


# ---- Windows window control (ctypes; the window class of Betterbird/Thunderbird is "MozillaWindowClass")
def _windows(pid_set, include_hidden):
    import winapi
    u = winapi.user32()
    return winapi.windows_of(lambda hwnd, pid: pid in pid_set and winapi.class_name(hwnd) == "MozillaWindowClass" and u.GetWindowTextLengthW(hwnd) > 0
                             and (include_hidden or u.IsWindowVisible(hwnd)))


def _hide_loop(mode="hidden"):
    """Hide or minimize Betterbird, but only after it has finished starting.

    Betterbird finishes its start-up (accounts, new-mail checks, add-ons) when its window first paints. A window that is hidden or
    minimized the moment it appears never paints, so start-up stalls and the add-on never syncs. So the window starts visible without
    taking focus, we wait until the add-on has called this app (proof that start-up is done), give it a few seconds, then hide it.
    """
    import winapi
    user32 = winapi.user32()
    start = BB["last_open"] or time.time()
    deadline = time.time() + 75
    seen_at = None
    while time.time() < deadline:
        try:
            import ingest
            if ingest.STATE["last_seen"] >= start and seen_at is None:
                seen_at = time.time()
        except Exception:
            pass
        if seen_at and time.time() - seen_at > 4:
            break
        time.sleep(0.5)
    else:
        log("Betterbird: the add-on did not report in within 75 seconds; hiding the window anyway.")
    until = time.time() + 12
    while time.time() < until:   # a second window (update notice, splash) may still appear
        ps = set(pids())
        for hwnd in _windows(ps, False) if ps else []:
            if mode == "hidden":
                user32.ShowWindow(hwnd, 0)   # SW_HIDE
                BB["hidden_by_us"] = True
            elif not user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 7)   # SW_SHOWMINNOACTIVE
        common.notify()
        time.sleep(0.5)


def log(msg):
    try:
        (ROOT / "data").mkdir(exist_ok=True)
        with open(ROOT / "data" / "app.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def open_betterbird(force_mode=None):
    mode = force_mode or _cfg("betterbird", "hide_mode", "hidden")
    if running():
        return {"ok": True, "already": True, "message": f"{app_name().capitalize()} is already running."}
    exe = find_exe()
    if not exe:
        raise FileNotFoundError(f"Could not find {app_name().capitalize()}. Set its location in Settings > App.")
    BB["last_open"] = time.time()
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= 1   # STARTF_USESHOWWINDOW
        si.wShowWindow = 4 if mode in ("hidden", "minimized") else 1   # SW_SHOWNOACTIVE (it must paint once to finish starting) / SW_SHOWNORMAL
        subprocess.Popen([exe], startupinfo=si, creationflags=DETACHED | 0x00000200, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if mode in ("hidden", "minimized"):
            threading.Thread(target=_hide_loop, args=(mode,), daemon=True, name="hide-betterbird").start()
    elif sys.platform == "darwin":
        flags = ["-g", "-j"] if mode == "hidden" else ["-g"] if mode == "minimized" else []
        subprocess.Popen(["/usr/bin/open", *flags, "-a", exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        BB["hidden_by_us"] = mode == "hidden"
    else:
        subprocess.Popen([exe], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True, "message": f"Opening {app_name().capitalize()}" + (" in the background." if mode != "normal" else ".")}


def show_betterbird():
    """Bring Betterbird's window back (also if this app hid it)."""
    if os.name == "nt":
        import winapi
        user32 = winapi.user32()
        ps = set(pids())
        if not ps:
            return open_betterbird("normal")
        wins = _windows(ps, True)
        for hwnd in wins:
            user32.ShowWindow(hwnd, 9)   # SW_RESTORE
        if wins:
            user32.SetForegroundWindow(wins[0])
        BB["hidden_by_us"] = False
        common.notify()
        return {"ok": True, "message": "Betterbird's window is back."}
    exe = find_exe()
    if sys.platform == "darwin" and exe:
        subprocess.Popen(["/usr/bin/open", "-a", exe])
    elif exe:
        subprocess.Popen([exe], start_new_session=True)
    BB["hidden_by_us"] = False
    return {"ok": True, "message": "Asked Betterbird to show its window."}
