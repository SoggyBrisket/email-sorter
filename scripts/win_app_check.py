"""Windows only: opens and closes the installed app for real and fails if Windows recorded a crash.

    python scripts/win_app_check.py <installed app folder> [--rounds 4] [--pageheap]

Each round starts the app the way the shortcut does (python\\pythonw.exe app.pyw), waits for its window, closes the window and waits
for the app to stop. In some rounds it is started five times at once and again while it is open and minimized: there must be one app and one window.
Before the rounds the window alone is closed many times from its own page, while the page is still calling it: that is what its X button does. A round fails if the window never came, a process ended with an error code, WebView2 left a crash report, or the
Windows event log has a new crash of one of the app's processes. --pageheap turns on Windows' full page heap for python.exe first (needs administrator rights):
a write or read outside a heap block then stops the process at that instruction, like AddressSanitizer does for code built with it.
"""
import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

NAMES = ("python.exe", "pythonw.exe")
IFEO = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\python.exe"


def pageheap(on):
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, IFEO, 0, winreg.KEY_ALL_ACCESS | winreg.KEY_WOW64_64KEY) as k:
        if on:
            winreg.SetValueEx(k, "GlobalFlag", 0, winreg.REG_DWORD, 0x02000000)   # FLG_HEAP_PAGE_ALLOCS
            winreg.SetValueEx(k, "PageHeapFlags", 0, winreg.REG_DWORD, 3)         # full page heap
        else:
            for v in ("GlobalFlag", "PageHeapFlags"):
                try:
                    winreg.DeleteValue(k, v)
                except OSError:
                    pass


def crashes(since):
    """Application Error / Windows Error Reporting / .NET Runtime entries about the app's processes since a time."""
    ps = ("$s=(Get-Date '1970-01-01Z').ToUniversalTime().AddSeconds(%d).ToLocalTime();"
          "Get-WinEvent -FilterHashtable @{LogName='Application';StartTime=$s} -ErrorAction SilentlyContinue"
          " | Where-Object { $_.ProviderName -in 'Application Error','.NET Runtime','Application Hang','Windows Error Reporting' }"
          " | ForEach-Object { $_.ProviderName + ' ' + $_.Id + ': ' + ($_.Message -replace '\\s+',' ') }" % int(since))
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True).stdout
    return [x for x in out.splitlines() if any(n in x.lower() for n in ("python", "msedgewebview2"))]


def control(app):
    """The check is only worth something if it would notice: crash the bundled Python on purpose, in two ways, and see that it does."""
    py, good = str(app / "python" / "python.exe"), True
    over = "import ctypes; k=ctypes.WinDLL('kernel32'); k.HeapAlloc.restype=ctypes.c_void_p; k.HeapAlloc.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_size_t];" \
           "k.GetProcessHeap.restype=ctypes.c_void_p; p=k.HeapAlloc(k.GetProcessHeap(),0,64); ctypes.memset(p,65,64+32); print('not noticed')"
    # abort() ends a program with 0xC0000409. Windows words that as "The system detected an overrun of a stack-based buffer in this application",
    # although nothing was overrun: it is what any program gets that stops itself after an error it cannot handle.
    fail = "import ctypes; ctypes.CDLL('ucrtbase').abort()"
    for name, code, want in (("a write 32 bytes past a 64 byte block", over, None), ("a program that stops itself with abort()", fail, 0xC0000409)):
        t0 = time.time()
        r = subprocess.run([py, "-c", code], capture_output=True, text=True)
        time.sleep(6)
        ev = crashes(t0 - 1)
        # ctypes turns the access violation of the first case into a Python error; the second one ends the process with its code, which the
        # launcher and the app write to app.log and window.log. (Some machines, GitHub's among them, do not put crashes into the event log.)
        ok = r.returncode & 0xFFFFFFFF == want if want else "access violation" in r.stderr and "not noticed" not in r.stdout
        good &= ok
        print(f"control, {name}: exit {r.returncode & 0xFFFFFFFF:#010x}, {len(ev)} event(s) {ev[0][:230] if ev else ''}: " + ("noticed, ok" if ok else "FAIL not noticed"), flush=True)
    return good


def app_windows():
    u = ctypes.WinDLL("user32")
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u.EnumWindows.argtypes = [proc, wintypes.LPARAM]
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    found = []

    def cb(h, _):
        buf = ctypes.create_unicode_buffer(128)
        u.GetWindowTextW(h, buf, 128)
        if buf.value.startswith("Email Sorter") and u.IsWindowVisible(h):
            found.append((h, buf.value))
        return True
    keep = proc(cb)
    u.EnumWindows(keep, 0)
    return found


def close(hwnd):
    u = ctypes.WinDLL("user32")
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.PostMessageW(hwnd, 0x0010, 0, 0)   # WM_CLOSE


def text(p):
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def one(app, n, stay):
    data = app / "data"
    t0, again = time.time(), []
    a0, w0 = len(text(data / "app.log")), len(text(data / "window.log"))
    p = subprocess.Popen([str(app / "python" / "pythonw.exe"), str(app / "app.pyw")], cwd=app)
    burst = [subprocess.Popen([str(app / "python" / "pythonw.exe"), str(app / "app.pyw")], cwd=app) for _ in range(4)] if n % 2 == 0 else []
    wins = []
    while time.time() - t0 < 120 and (p.poll() is None or burst) and not wins:
        time.sleep(0.25)
        wins = app_windows()
    if burst:   # any of the five may be the one that runs
        time.sleep(6)
        wins, alive = app_windows(), [q for q in (p, *burst) if q.poll() is None]
        if len(alive) != 1:
            again = [f"five starts at once left {len(alive)} running"]
        p = alive[0] if alive else p
    opened = time.time() - t0
    time.sleep(stay)
    if stay >= 4 and wins:   # starting it again shows the window that is there
        ctypes.WinDLL("user32").ShowWindow(ctypes.c_void_p(wins[0][0]), 6)   # minimized
        time.sleep(1)
        more = [subprocess.Popen([str(app / "python" / "pythonw.exe"), str(app / "app.pyw")], cwd=app) for _ in range(3)]
        for q in more:
            try:
                again.append(q.wait(60))
            except subprocess.TimeoutExpired:
                again.append("still running")
        time.sleep(2)
        if [h for h, _ in app_windows()] != [wins[0][0]] or ctypes.WinDLL("user32").IsIconic(ctypes.c_void_p(wins[0][0])):
            again.append(f"windows now: {app_windows()}, minimized: {ctypes.WinDLL('user32').IsIconic(ctypes.c_void_p(wins[0][0]))}")
    for h, _ in app_windows():
        close(h)
    try:
        code = p.wait(120)
    except subprocess.TimeoutExpired:
        code = "still running"
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    time.sleep(4)
    alog, wlog, ev = text(data / "app.log")[a0:], text(data / "window.log")[w0:], crashes(t0 - 1)
    titles = [t for _, t in wins]
    bad = []
    if titles != ["Email Sorter"]:
        bad.append(f"unexpected windows: {titles}")
    if any(x != 0 for x in again):
        bad.append(f"starting it again: {again}")
    if code != 0:
        bad.append(f"launcher ended with {code}")
    if "stopped with code" in alog or "Fatal" in alog or "Traceback" in alog:
        bad.append("app.log reports a problem")
    if "ended with code" in wlog or "atal" in wlog or "Traceback" in wlog:
        bad.append("window.log reports a problem")
    if ev:
        bad.append("Windows recorded a crash")
    dumps = list((data / "webview").rglob("Crashpad/reports/*"))
    if dumps:
        bad.append(f"the browser part of the window crashed ({len(dumps)} report(s))")
    print(f"round {n}: window after {opened:.1f} s, stayed {stay} s, exit {code}: " + ("FAIL " + "; ".join(bad) if bad else "ok"), flush=True)
    if bad:
        print("--- app.log\n" + alog[-3000:] + "\n--- window.log\n" + wlog[-6000:] + "\n--- event log\n" + "\n".join(ev), flush=True)
    return not bad


PAGE = """<title>Email Sorter</title><script>let d = 0; function go() { if (d++) return; %s }
if (window.pywebview && window.pywebview.api) setTimeout(go, 300); else addEventListener('pywebviewready', () => setTimeout(go, 300));</script>"""
WAYS = {"its X": "pywebview.api.close()", "its X twice": "pywebview.api.close(); pywebview.api.close()",
        "minimize and X": "pywebview.api.minimize(); pywebview.api.close()", "maximize and X": "pywebview.api.toggle_maximize(); pywebview.api.close()"}


def closing(app, times):
    """The window ended with a crash in 4 of 10 of these before 2026.12.21.11 (its .NET part was taken down while a call was still inside it)."""
    import http.server
    import threading
    js = [""]

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write((PAGE % js[0]).encode())

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    (app / "data").mkdir(exist_ok=True)
    good = True
    for name, js[0] in WAYS.items():
        codes = []
        for _ in range(times):
            p = subprocess.Popen([str(app / "python" / "python.exe"), str(app / "appwindow.py"), f"http://127.0.0.1:{srv.server_port}/"], cwd=app, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
            try:
                codes.append(f"{p.wait(60) & 0xFFFFFFFF:#010x}")
            except subprocess.TimeoutExpired:
                codes.append("still open")
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        bad = [c for c in codes if c != "0x00000000"]
        good &= not bad
        print(f"window closed with {name}, {times} times: " + ("ok" if not bad else f"FAIL {bad}"), flush=True)
    srv.shutdown()
    return good


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("app")
    ap.add_argument("--rounds", type=int, default=4)
    ap.add_argument("--pageheap", action="store_true")
    a = ap.parse_args()
    app = Path(a.app).resolve()
    cfg = app / "config" / "settings.json"
    if not cfg.exists():
        cfg.write_text(json.dumps({"security": {"skip_setup": True}}))
    if a.pageheap:
        pageheap(True)
    try:
        ok = [control(app)] if a.pageheap else []
        ok.append(closing(app, 5 if a.pageheap else 15))
        ok += [one(app, i + 1, (0, 1, 4, 10)[i % 4]) for i in range(a.rounds)]
    finally:
        if a.pageheap:
            pageheap(False)
    print(f"{sum(ok)} of {len(ok)} checks clean" + (" with full page heap" if a.pageheap else ""))
    return 0 if all(ok) else 1


if __name__ == "__main__":
    if os.name != "nt":
        sys.exit("Windows only")
    sys.exit(main())
