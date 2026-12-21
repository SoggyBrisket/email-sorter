#!/bin/bash
# Optional installer for macOS and Linux (Windows users: use the Setup.exe from Releases, or Install.bat).
#   ./Install.sh              install to your user folder and add a launcher
#   ./Install.sh --uninstall  remove the launchers (asks before deleting your data)
# It only needs Python 3.9+. No administrator rights, nothing is installed system-wide.
cd "$(dirname "$0")/app" || exit 1

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "Email Sorter needs Python 3.9 or newer."
  case "$(uname -s)" in
    Darwin) echo "Get it from https://www.python.org/downloads/ or run: brew install python" ;;
    *)      echo "Debian/Ubuntu: sudo apt install python3 python3-venv    Fedora: sudo dnf install python3" ;;
  esac
  exit 1
fi
if ! "$PY" -c 'import venv, ensurepip' 2>/dev/null; then
  echo "Python is missing its venv module (the app keeps its packages in a private folder)."
  echo "Debian/Ubuntu: sudo apt install python3-venv"
  exit 1
fi
if [ "$1" = "--uninstall" ]; then exec "$PY" install.py --uninstall; fi
exec "$PY" install.py --launch
