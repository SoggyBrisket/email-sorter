"""Windows only: the real window for a sign-in code, on a real desktop.   python scripts/win_signin_check.py [folder for pictures]

A made-up mail goes in the way the add-on hands it over. The window has to come up over the program you are in, at the bottom right, without
taking the keyboard from it; Copy has to put the code on the clipboard; it has to go away when closed and when the app locks. Needs pywebview.
"""
import base64
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

import test_signin as made_up

check = made_up.check


def main():
    shots = Path(sys.argv[1] if len(sys.argv) > 1 else "shots").resolve()
    shots.mkdir(exist_ok=True)
    app = Path(tempfile.mkdtemp(prefix="sorter-signin-")) / "app"
    shutil.copytree(made_up.REPO / "app", app, ignore=shutil.ignore_patterns(".venv", "python", "data", "output", "backups", "__pycache__", "settings.json", "vault.json"))
    sys.path.insert(0, str(app))
    os.chdir(app)
    os.environ["SORTER_PORT"] = "8931"
    import common
    import ingest
    import server
    import signin
    import winapi
    common.save_settings({"security": {"skip_setup": True}, "profiles": [{"id": "p", "name": "P", "kind": "imap", "source": "", "addresses": ["you@example.net"]}]})
    threading.Thread(target=lambda: server.main(open_browser=False), daemon=True).start()
    time.sleep(2)
    signin.STATE["base"] = "http://127.0.0.1:8931"
    u = winapi.user32()
    u.GetForegroundWindow.restype = wintypes.HWND
    u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    u.SetProcessDPIAware()

    ours = subprocess.Popen(["notepad.exe"])   # what you are typing in
    time.sleep(4)
    pads = winapi.windows_of(lambda h, p: u.IsWindowVisible(h) and "notepad" in winapi.title(h).lower())
    if pads:
        winapi.to_front(pads[0])
        time.sleep(1)
    front = u.GetForegroundWindow()
    n = [0]

    def push(raw):
        n[0] += 1
        ingest.push("p", [{"id": f"w{n[0]}@example.com", "raw": base64.b64encode(raw).decode(), "folder_type": "inbox", "read": False}])

    def find():   # on the screen: it waits outside it until its page is drawn
        w = winapi.windows_of(lambda h, p: u.IsWindowVisible(h) and winapi.title(h) == "Sign-in code" and rect(h)[0] > -5000)
        return w[0] if w else None

    def wait(want, seconds):
        end, began, taken = time.time() + seconds, time.time(), 0.0
        while time.time() < end and bool(find()) != want:
            t = time.time()
            time.sleep(0.003)
            if u.GetForegroundWindow() != front:
                taken += time.time() - t
        return time.time() - began, taken

    def picture(name):
        ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;$b=[Windows.Forms.Screen]::PrimaryScreen.Bounds;$i=New-Object Drawing.Bitmap $b.Width,$b.Height;"
              "$g=[Drawing.Graphics]::FromImage($i);$g.CopyFromScreen(0,0,0,0,$i.Size);$i.Save('%s')" % (shots / name))
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True)
        if "--print" in sys.argv:   # to look at one from the log of a run on GitHub
            print(f"PICTURE {name} " + base64.b64encode((shots / name).read_bytes()).decode(), flush=True)

    def rect(h):
        r = wintypes.RECT()
        u.GetWindowRect(h, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    for turn in ("first", "second"):
        push(made_up.mail("Your code", "Your security code is\n482 913\nIt expires in 10 minutes.", age=5))
        took, taken = wait(True, 60)
        h = find()
        check(h, f"{turn} time: the window is there after {took:.1f} s")
        if not h:
            break
        time.sleep(1.5)
        now = u.GetForegroundWindow()
        check(now == front and taken < 0.1, f"{turn} time: the keyboard stays with the other program (it was away for {taken * 1000:.0f} ms; now: {winapi.title(now) if now else now!r})")
        check(u.GetWindowLongW(h, -20) & 0x8, "it is above other windows")
        area = wintypes.RECT()
        u.SystemParametersInfoW(48, 0, ctypes.byref(area), 0)
        l, t, r, b = rect(h)
        check(area.right - 60 < r <= area.right and area.bottom - 60 < b <= area.bottom and 150 < b - t < 500, f"it sits at the bottom right {(l, t, r, b)} of {(area.right, area.bottom)}")
        picture(f"signin-{turn}.png")
        scale = (r - l) / 400
        subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard before"], capture_output=True)
        click(u, l + 350 * scale, t + 154 * scale)
        time.sleep(1.5)
        clip = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"], capture_output=True, text=True).stdout.strip()
        check(clip == "482913", f"Copy puts the code on the clipboard ({clip!r})")
        picture(f"signin-{turn}-copied.png")
        proc = signin.WIN["proc"]
        l, t, r, b = rect(h)
        click(u, r - 20 * scale, t + 19 * scale)
        wait(False, 15)
        try:
            code = proc.wait(15)
        except subprocess.TimeoutExpired:
            code = "still running"
        check(not find() and code == 0 and not signin.cards(), f"the X closes it cleanly (ended with {code})")
        time.sleep(1)
    push(made_up.mail("Verify your account", made_up.A % ("Please verify your account.", "https://login.evil.example/verify", "Verify account"), sender="PayPal <service@evil.example>", html=True))
    wait(True, 30)
    time.sleep(1.5)
    picture("signin-fake.png")
    proc = signin.WIN["proc"]
    signin.close()
    wait(False, 10)
    check(proc and proc.wait(10) is not None and not find(), "it goes away when the app locks or stops")
    check(not signin.WIN["native_failed"], "the app's own window was used all along")
    log = (app / "data" / "window.log").read_text(errors="replace") if (app / "data" / "window.log").exists() else ""
    check("Traceback" not in log and "atal" not in log, "nothing went wrong in the window's log" + ("\n" + log[-3000:] if log else ""))
    ours.terminate()
    print(f"{len(made_up.FAILS)} failed", flush=True)
    os._exit(1 if made_up.FAILS else 0)


def click(u, x, y):
    u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.2)
    u.mouse_event(2, 0, 0, 0, 0)
    time.sleep(0.05)
    u.mouse_event(4, 0, 0, 0, 0)


if __name__ == "__main__":
    if os.name != "nt":
        sys.exit("Windows only")
    main()
