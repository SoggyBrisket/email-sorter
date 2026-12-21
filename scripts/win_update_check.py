"""Windows only: checks the installer's update, rollback and downgrade protection for real.

    python scripts/win_update_check.py <Setup.exe> <stage folder of that build> [--from <older Setup.exe>]

Installs (over the older version if one is given), then builds two throw-away installers from the same files with Inno Setup: one whose
app cannot start (the old version has to come back, with its data) and one with an older version number (has to be refused).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
APP = Path(os.environ.get("LOCALAPPDATA", "")) / "EmailSorter"
QUIET = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
FAILS = []


def check(cond, msg):
    print(("ok    " if cond else "FAIL  ") + msg, flush=True)
    if not cond:
        FAILS.append(msg)


def setup(exe, *extra):
    log = Path(tempfile.gettempdir()) / "es-setup.log"
    code = subprocess.run([str(exe), *QUIET, f"/LOG={log}", *extra], timeout=600).returncode
    return code, log.read_text(encoding="utf-8-sig", errors="replace") if log.exists() else ""


def version():
    return (APP / "VERSION").read_text().strip() if (APP / "VERSION").exists() else "none"


def healthy():
    return subprocess.run([str(APP / "python" / "python.exe"), str(APP / "healthcheck.py"), version()], cwd=APP, capture_output=True).returncode == 0


def stop_app():
    for n in ("pythonw.exe", "python.exe"):
        subprocess.run(["powershell", "-NoProfile", "-Command", f"Get-Process {n[:-4]} -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -like '{APP}\\*' }} | Stop-Process -Force"])
    time.sleep(2)


def build(stage, ver, out):
    iscc = shutil.which("iscc") or r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    subprocess.run([iscc, "/Qp", f"/DAppVersion={ver}", f"/DSourceDir={stage}", f"/DOutputDir={out}", "/DEdition=standard",
                    str(REPO / "installer" / "windows" / "EmailSorter.iss")], check=True, stdout=subprocess.DEVNULL)
    return out / f"EmailSorter-Setup-{ver}.exe"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("setup")
    ap.add_argument("stage")
    ap.add_argument("--from", dest="older")
    a = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="es-upd-"))
    new = (Path(a.stage) / "VERSION").read_text().strip()
    if a.older:
        setup(Path(a.older).resolve())
        print("installed first:", version())
        (APP / "python" / "Lib" / "site-packages" / "left_over.py").write_text("old = 1\n")
    (APP / "data").mkdir(parents=True, exist_ok=True)
    (APP / "data" / "mine.txt").write_text("my mail")
    (APP / "config").mkdir(exist_ok=True)
    (APP / "config" / "rules_user.json").write_text('{"rules": [], "mine": 1}')
    mine = lambda: (APP / "data" / "mine.txt").read_text() == "my mail" and "mine" in (APP / "config" / "rules_user.json").read_text()

    code, log = setup(Path(a.setup).resolve())
    check(code == 0 and version() == new and healthy(), f"installs {new} and it passes its own check (exit {code})")
    check(mine(), "your data and own rules are kept")
    check(not (APP / "previous").exists() and not (APP / "failed-update").exists(), "nothing is left lying around")
    check(not (APP / "python" / "Lib" / "site-packages" / "left_over.py").exists(), "no files of the older version's packages stay behind")

    # the app is open
    def start():
        (APP / "data" / "instance.json").unlink(missing_ok=True)
        subprocess.Popen([str(APP / "python" / "pythonw.exe"), str(APP / "app.pyw")], cwd=APP)
        for _ in range(120):
            if (APP / "data" / "instance.json").exists():
                break
            time.sleep(0.5)
        time.sleep(4)
        return json.loads((APP / "data" / "instance.json").read_text())
    start()
    stamp = (APP / "server.py").stat().st_mtime_ns
    code, log = setup(Path(a.setup).resolve())
    alive = lambda: "pythonw.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq pythonw.exe", "/NH"], capture_output=True, text=True).stdout
    check(code != 0 and alive() and (APP / "server.py").stat().st_mtime_ns == stamp and not (APP / "previous").exists(), f"with the app open, Setup changes nothing and does not close it by force (exit {code})")
    # started by the updater: it waits, the app quits by itself, then the update goes on and the app comes back
    p = subprocess.Popen([str(Path(a.setup).resolve()), *QUIET, "/UPDATE=1"])
    time.sleep(8)
    waited = p.poll() is None and alive() and not (APP / "previous").exists()
    inst = json.loads((APP / "data" / "instance.json").read_text())
    base, key = inst["url"].split("?k=")
    head = {"X-Requested-With": "sorter", "Content-Type": "application/json", "X-Launch-Key": key}
    with urllib.request.urlopen(urllib.request.Request(base + "api/auth/launch", b"{}", head)) as r:
        head["Cookie"] = r.headers["Set-Cookie"].split(";")[0]
    urllib.request.urlopen(urllib.request.Request(base + "api/quit", b"{}", head)).read()
    code = p.wait(300)
    time.sleep(8)
    check(waited and code == 0 and version() == new and healthy() and mine() and alive(), f"the updater's Setup waits for the app to quit, updates it and opens it again (waited: {waited}, exit {code})")
    stop_app()

    broken = work / "broken"
    shutil.copytree(a.stage, broken)
    (broken / "VERSION").write_text("2099.1.1.1")
    (broken / "server.py").write_text("raise RuntimeError('this build cannot start')\n")
    (broken / "only_in_broken.py").write_text("x = 1\n")
    code, log = setup(build(broken, "2099.1.1.1", work), "/UPDATE=1")
    time.sleep(3)
    check("Health check failed" in log, "a version that cannot start is noticed")
    check(version() == new and healthy(), f"the version from before is back and works ({version()})")
    check(not (APP / "only_in_broken.py").exists() and not (APP / "previous").exists() and not (APP / "failed-update").exists(), "nothing of the broken version is left")
    check(mine(), "your data and own rules survive the rollback")
    running = subprocess.run(["tasklist", "/FI", "IMAGENAME eq pythonw.exe", "/NH"], capture_output=True, text=True).stdout
    check("pythonw.exe" in running, "the app is opened again after the rollback")
    stop_app()

    old = work / "old"
    shutil.copytree(a.stage, old)
    (old / "VERSION").write_text("2026.1.1.1")
    exe = build(old, "2026.1.1.1", work)
    for extra, what in ((["/UPDATE=1"], "started by the updater"), ([], "started silently by hand")):
        code, log = setup(exe, *extra)
        check(code != 0 and version() == new, f"an older version is refused, {what} (exit {code}, still {version()})")

    # power loss in the middle of an update: the old version is aside, the new one half copied
    prev = APP / "previous"
    (prev / "config").mkdir(parents=True)
    for n in ("python", "web", "betterbird_addon", "tests"):
        if (APP / n).exists():
            (APP / n).rename(prev / n)
    for f in list(APP.iterdir()):
        if f.is_file() and not f.name.startswith("unins"):
            f.rename(prev / f.name)
    (prev / "complete").write_text(new)
    (APP / "server.py").write_text("half copied")
    code, log = setup(Path(a.setup).resolve())
    check(code == 0 and version() == new and healthy() and mine() and not prev.exists(), "an update that was cut off is repaired by running Setup again")
    shutil.rmtree(work, ignore_errors=True)
    print(f"{len(FAILS)} check(s) FAILED" if FAILS else "installer checks: all good")
    return 1 if FAILS else 0


if __name__ == "__main__":
    if os.name != "nt":
        sys.exit("Windows only")
    sys.exit(main())
