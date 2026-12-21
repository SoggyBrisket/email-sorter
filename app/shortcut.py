"""Desktop / Start Menu shortcuts that open the app with no terminal window."""
import os
import subprocess
import sys
from pathlib import Path

import common

ROOT = Path(__file__).resolve().parent
NAME = "Email Sorter"
CREATE_NO_WINDOW = 0x08000000


def _venv_py(windowed):
    if os.name == "nt" and (ROOT / "python" / "python.exe").exists():   # installed with Setup.exe: Python ships inside the app folder
        return str(ROOT / "python" / ("pythonw.exe" if windowed else "python.exe"))
    if os.name == "nt":
        p = ROOT / ".venv" / "Scripts" / ("pythonw.exe" if windowed else "python.exe")
    else:
        p = ROOT / ".venv" / "bin" / "python"
    if p.exists():
        return str(p)
    exe = Path(sys.executable)
    if os.name == "nt" and windowed:
        w = exe.with_name("pythonw.exe")
        if w.exists():
            return str(w)
    return str(exe)


def _ps(script, env):
    r = subprocess.run([common.system_exe("powershell.exe"), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                       capture_output=True, text=True, timeout=30, env=dict(os.environ, **env), creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "PowerShell failed").strip()[:300])
    return r.stdout.strip()


def _win_link(lnk):
    script = ("$w=New-Object -ComObject WScript.Shell;$s=$w.CreateShortcut($env:ES_LNK);$s.TargetPath=$env:ES_TARGET;"
              "$s.Arguments=$env:ES_ARGS;$s.WorkingDirectory=$env:ES_DIR;$s.Description='Email Sorter';"
              "if(Test-Path $env:ES_ICON){$s.IconLocation=$env:ES_ICON};$s.Save()")
    _ps(script, {"ES_LNK": str(lnk), "ES_TARGET": _venv_py(True), "ES_ARGS": f'"{ROOT / "app.pyw"}"', "ES_DIR": str(ROOT),
                 "ES_ICON": str(ROOT / "web" / "icon.ico")})


def _folder(special):
    return Path(_ps(f"[Environment]::GetFolderPath('{special}')", {}))


def create(kind="desktop"):
    """Returns the path of the shortcut made. kind: desktop | start"""
    if os.name == "nt":
        base = _folder("Desktop") if kind == "desktop" else _folder("Programs")
        lnk = base / f"{NAME}.lnk"
        _win_link(lnk)
        return str(lnk)
    py, app = _venv_py(False), ROOT / "app.pyw"
    if sys.platform == "darwin":
        base = Path.home() / "Desktop" if kind == "desktop" else Path.home() / "Applications"
        base.mkdir(parents=True, exist_ok=True)
        target = base / f"{NAME}.app"
        cmd = f'do shell script "cd \\"{ROOT}\\" && \\"{py}\\" \\"{app}\\" > /dev/null 2>&1 &"'
        r = subprocess.run(["/usr/bin/osacompile", "-o", str(target), "-e", cmd], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip()[:300] or "osacompile failed")
        return str(target)
    base = Path.home() / "Desktop" if kind == "desktop" else Path.home() / ".local" / "share" / "applications"
    base.mkdir(parents=True, exist_ok=True)
    f = base / "email-sorter.desktop"
    f.write_text(f"[Desktop Entry]\nType=Application\nName={NAME}\nExec=\"{py}\" \"{app}\"\nPath={ROOT}\nTerminal=false\n"
                 f"Icon={ROOT / 'web' / 'icon.png'}\nCategories=Office;Email;\n")
    f.chmod(0o755)
    return str(f)


def remove():
    out = []
    try:
        if os.name == "nt":
            paths = [_folder("Desktop") / f"{NAME}.lnk", _folder("Programs") / f"{NAME}.lnk"]
        else:
            paths = [Path.home() / "Desktop" / "email-sorter.desktop", Path.home() / ".local/share/applications/email-sorter.desktop",
                     Path.home() / "Desktop" / f"{NAME}.app"]
        for p in paths:
            if p.is_file():
                p.unlink()
                out.append(str(p))
    except Exception:
        pass
    return out
