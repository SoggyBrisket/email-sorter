"""Run by the Windows installer after it copied a new version: can this copy start?   python healthcheck.py <version>

It loads everything the app loads at start (its modules, the database engine, encryption, HTTPS, the window component) without opening
a window or touching your data. Exit code 0 = fine. Anything else makes the installer put the previous version back.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def main():
    have = (ROOT / "VERSION").read_text().strip()
    if len(sys.argv) > 1 and sys.argv[1] != have:
        print(f"version is {have}, expected {sys.argv[1]}")
        return 3
    import json
    import sqlite3
    import ssl
    sqlite3.connect(":memory:").execute("SELECT 1").fetchone()
    ssl.create_default_context()
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    AESGCM(bytes(32)).encrypt(bytes(12), b"x", None)
    import server
    import start   # noqa: F401 (the launcher)
    for name in ("rules_common.json", "risk.json", "themes.json"):   # never your own files: with a PIN they are locked now, and that is fine
        json.loads((ROOT / "config" / name).read_text(encoding="utf-8"))
    if not (server.WEB / "index.html").is_file():
        return 4
    if sys.platform == "win32":
        if (ROOT / "python" / "python.exe").exists():   # Setup.exe brings the window component; elsewhere it is optional
            import webview   # noqa: F401
        import winapi
        winapi.user32()
    server.addon_package()
    print("ok", have)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(type(e).__name__, e)
        sys.exit(1)
