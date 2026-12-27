"""Installs Email Sorter on this computer and makes a desktop shortcut.

    python install.py            install, or update an installed copy from a newer zip (your data and settings are kept)
    python install.py --uninstall   remove the shortcuts (and, if you say yes, the installed folder)

Where it goes: Windows  %LOCALAPPDATA%\\EmailSorter (on the C: drive; no administrator rights needed, and the app can update itself there)
               macOS    ~/Applications/Email Sorter
               Linux    ~/.local/share/email-sorter
Your export folders are never copied or changed.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKIP_DIRS = {".venv", "__pycache__", ".git", ".github", "docs", "installer", "scripts", "build", "dist", "python"}


def target_dir():
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "EmailSorter"
    if sys.platform == "darwin":
        return Path.home() / "Applications" / "Email Sorter"
    return Path.home() / ".local" / "share" / "email-sorter"


def running_here():
    sys.path.insert(0, str(HERE))
    try:
        import window
        return window.running_instance()
    except Exception:
        return None


# Never overwritten when updating an installed copy: your data, reports, backups and your own settings, rules, replies and PIN.
KEEP_DIRS = {"data", "output", "backups"}
KEEP_CONFIG = ("settings.json", "rules_user.json", "replies_user.json", "vault.json")


def kept(rel):
    parts = rel.parts
    if parts and parts[0] in KEEP_DIRS:
        return True
    return len(parts) == 2 and parts[0] == "config" and (parts[1].startswith(KEEP_CONFIG) or parts[1].endswith((".enc", ".bak", ".new")))


def copy_app(dst, update=False):
    n = 0
    for root, dirs, files in os.walk(HERE):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not (update and Path(root) == HERE and d in KEEP_DIRS)]
        rel = Path(root).relative_to(HERE)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in files:
            if f.endswith((".pyc", ".bak")) or f in ("instance.json",):
                continue
            if update and kept(rel / f) and (dst / rel / f).exists():
                continue
            shutil.copy2(Path(root) / f, dst / rel / f)
            n += 1
    return n


def main():
    dst = target_dir()
    if "--uninstall" in sys.argv:
        sys.path.insert(0, str(dst if dst.exists() else HERE))
        try:   # reminders already handed to Windows would still appear after the app is gone
            import toasts
            if toasts.available():
                toasts.sync([])
        except Exception as e:
            print("Reminders could not be taken out of Windows:", e)
        import shortcut
        for p in shortcut.remove():
            print("Removed", p)
        if dst.exists() and input(f"Also delete {dst} (your database and settings are in there)? Type yes: ").strip().lower() == "yes":
            shutil.rmtree(dst, ignore_errors=True)
            print("Deleted", dst)
        return 0
    if sys.version_info < (3, 9):
        print("Email Sorter needs Python 3.9 or newer. Get it from python.org."); return 1
    if HERE.resolve() == dst.resolve():
        print("Already running from the install folder. Making the shortcut only.")
    else:
        if running_here():
            print("Email Sorter is running. Quit it first (the Quit button in the app), then run the installer again."); return 1
        if (dst / "server.py").exists():
            print(f"Updating Email Sorter in {dst} (your data, settings and own rules are kept) ...")
            for old in ("web", "betterbird_addon"):   # old program files go, as with the Windows installer
                shutil.rmtree(dst / old, ignore_errors=True)
            n = copy_app(dst, update=True)
            print(f"Updated {n} files.")
        else:
            print(f"Installing to {dst} ...")
            n = copy_app(dst)
            (dst / "data").mkdir(exist_ok=True)
            (dst / "data" / ".installed").write_text("1")
            print(f"Copied {n} files (your data and settings came with it).")
    print("Setting up the private Python environment (first time only, needs internet)...")
    r = subprocess.call([sys.executable, str(dst / "start.py"), "--setup"], cwd=dst)
    if r != 0:
        print("The package download did not finish. The app still starts; the Claude API step needs it later.")
    sys.path.insert(0, str(dst))
    import shortcut
    try:
        print("Desktop shortcut:", shortcut.create("desktop"))
        print("Start Menu shortcut:", shortcut.create("start"))
    except Exception as e:
        print("Could not make a shortcut:", e)
        print("You can make one later in the app: Settings > App.")
    print(f"\nDone. Open Email Sorter from the desktop shortcut.\nInstalled in: {dst}")
    if "--launch" in sys.argv:
        subprocess.Popen([shortcut._venv_py(True) if os.name == "nt" else sys.executable, str(dst / "app.pyw")], cwd=dst,
                         **({"creationflags": 0x00000008} if os.name == "nt" else {"start_new_session": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
