"""Starts Email Sorter with no terminal window. The desktop shortcut runs this with pythonw.

Output goes to data/app.log. Turn on "Show the console window" in Settings > App to see it live instead.
If the app cannot start, a message box shows what went wrong (Windows).
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
LOG = ROOT / "data" / "app.log"
RESTART_CODE = 75


def box(text):
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text, "Email Sorter", 0x10)
        else:
            sys.stderr.write(text + "\n")
    except Exception:
        pass


def tail(n=12):
    try:
        return "\n".join(LOG.read_text(errors="replace").splitlines()[-n:])
    except OSError:
        return ""


def want_console():
    try:
        return bool(json.loads((ROOT / "data" / "launcher.json").read_text()).get("show_console"))
    except Exception:
        return False


def main():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        if LOG.exists() and LOG.stat().st_size > 2_000_000:
            LOG.write_text("")
    except OSError:
        pass
    logf = open(LOG, "a", encoding="utf-8", errors="replace", buffering=1)
    if sys.stdout is None or sys.stderr is None:   # pythonw has no console
        sys.stdout = sys.stderr = logf
    try:
        import start
        py = start.make_environment()
        start.install_requirements(py)
        start.install_window_component(py)
    except SystemExit as e:
        box(str(e)); return
    except Exception as e:
        box(f"Email Sorter could not set itself up:\n{e}\n\n{tail()}"); return
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    while True:
        console = want_console()
        started = time.time()
        if os.name == "nt":
            flags = 0x00000010 if console else 0x08000000   # CREATE_NEW_CONSOLE / CREATE_NO_WINDOW
        else:
            flags = 0
        out = {} if console else {"stdout": logf, "stderr": subprocess.STDOUT}
        logf.write(f"\n--- start {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
        p = subprocess.Popen([str(py), "-u", str(ROOT / "server.py")], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                             creationflags=flags, **out)
        code = p.wait()
        if code == RESTART_CODE:
            continue
        if code not in (0, None):
            logf.write(f"--- stopped with code {code & 0xFFFFFFFF:#010x} at {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
            if time.time() - started < 30:
                box(f"Email Sorter stopped right after starting (code {code}).\n\n{tail()}\n\nThe full log is {LOG}")
            else:
                box(f"Email Sorter stopped unexpectedly (code {code & 0xFFFFFFFF:#010x}). Your mail and settings are safe; start it again from the shortcut.\n\n"
                    f"The last lines of the log:\n{tail()}\n\nThe full log is {LOG}")
        return


if __name__ == "__main__":
    main()
