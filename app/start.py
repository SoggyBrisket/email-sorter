"""Launcher. Double-click Start.bat (Windows), Start.command (Mac) or run Start.sh (Linux).

First run: makes a private Python environment in .venv/ next to the app and
downloads what the app needs into it, so nothing is installed system-wide.
Later runs skip straight to opening the app.
"""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
REQS = ROOT / "requirements.lock"   # exact versions with checksums (requirements.txt only names what is wanted)
STAMP = VENV / ".requirements.sha"
RESTART_CODE = 75   # the app exits with this after installing an update


def venv_python(windowed=False):
    if os.name == "nt":
        return VENV / "Scripts" / ("pythonw.exe" if windowed else "python.exe")
    return VENV / "bin" / "python"


def bundled_python(windowed=False):
    """The Python that the Windows installer ships inside the app folder (python/), or None. It already holds every package."""
    if os.name != "nt":
        return None
    p = ROOT / "python" / ("pythonw.exe" if windowed else "python.exe")
    return p if p.exists() else None


def make_environment():
    """Return the python to use: the bundled one (Windows installer), else the private one if it can be made, else this one."""
    if bundled_python():
        return bundled_python()
    if venv_python().exists():
        return venv_python()
    print("Setting up a private environment (first run only)...")
    try:
        import venv   # not in the Windows embeddable Python, so only loaded when needed
        venv.create(VENV, with_pip=True)
        return venv_python()
    except Exception as exc:
        shutil.rmtree(VENV, ignore_errors=True)
        print(f"Could not create a private environment ({exc}). Using the system Python instead.")
        return Path(sys.executable)


def install_requirements(py):
    if bundled_python():
        return   # the installer already put the packages in python/Lib/site-packages
    digest = hashlib.sha256(REQS.read_bytes()).hexdigest()
    in_venv = VENV in py.parents
    if in_venv and STAMP.exists() and STAMP.read_text() == digest:
        return
    print("Downloading what the app needs (first run only)...")
    result = subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check",
                             "--timeout", "15", "--require-hashes", "-r", str(REQS)])
    if result.returncode == 0:
        if in_venv:
            STAMP.write_text(digest)
    else:
        print("\nThe download did not finish (no internet?). The app will still open. "
              "Everything except the Claude API step works without it; that step will try again when you use it.\n")


def install_window_component(py, force=False):
    """Optional native-window package. Its own pip call, so a failure here can never stop the main install."""
    opt = ROOT / "requirements-window.lock"
    if os.name != "nt" or not opt.exists() or bundled_python():
        return
    digest = hashlib.sha256(opt.read_bytes()).hexdigest()
    stamp = VENV / ".window.sha"
    if not force and VENV in py.parents and stamp.exists() and stamp.read_text().startswith(digest):
        return
    print("Adding the native window component (optional)...")
    r = subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "--timeout", "15", "--retries", "1", "--require-hashes", "-r", str(opt)],
                       capture_output=True, text=True)
    ok = r.returncode == 0
    print("Native window component: " + ("installed." if ok else "not available here; the browser app window is used instead."))
    if VENV in py.parents:
        stamp.write_text(digest + (" ok" if ok else " failed"))


def main():
    if sys.version_info < (3, 9):
        sys.exit("Email Sorter needs Python 3.9 or newer. Get it from python.org.")
    py = make_environment()
    if "--setup" in sys.argv:   # used by the installer: build the private environment, then stop
        install_requirements(py)
        install_window_component(py)
        return
    if "--window-component" in sys.argv:   # Settings > App: try the optional native window package again
        install_window_component(py, force=True)
        return
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    while True:
        install_requirements(py)   # again after an update: the new version may need other packages
        install_window_component(py)
        print("Starting Email Sorter. The app window will open. Close this console window to stop it.")
        code = subprocess.call([str(py), str(ROOT / "server.py")], cwd=ROOT, env=env)
        if code != RESTART_CODE:
            sys.exit(code)
        print("\nRestarting with the updated version...\n")


if __name__ == "__main__":
    main()
