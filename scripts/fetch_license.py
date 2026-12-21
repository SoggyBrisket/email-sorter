"""Puts the official, unmodified GNU AGPL-3.0 text into LICENSE.

    python scripts/fetch_license.py            download it from gnu.org (needs internet) and write LICENSE
    python scripts/fetch_license.py --check    only verify that LICENSE is the full AGPL-3.0 text (used by CI and the release build)

The text is not retyped or edited anywhere: it is saved exactly as the Free Software Foundation publishes it.
"""
import sys
import urllib.request
from pathlib import Path

LICENSE = Path(__file__).resolve().parent.parent / "LICENSE"
SOURCES = [
    "https://www.gnu.org/licenses/agpl-3.0.txt",
    "https://raw.githubusercontent.com/spdx/license-list-data/main/text/AGPL-3.0-only.txt",
]
MARKERS = [
    "GNU AFFERO GENERAL PUBLIC LICENSE",
    "Version 3, 19 November 2007",
    "13. Remote Network Interaction; Use with the GNU General Public License.",
    "END OF TERMS AND CONDITIONS",
    "How to Apply These Terms to Your New Programs",
]


def looks_right(text):
    lines = text.count("\n")
    return all(m in text for m in MARKERS) and 600 <= lines <= 720


def main():
    if "--check" in sys.argv:
        if LICENSE.exists() and looks_right(LICENSE.read_text(encoding="utf-8", errors="replace")):
            print("LICENSE is the full AGPL-3.0 text.")
            return 0
        print("LICENSE is not the full AGPL-3.0 text yet. Run: python scripts/fetch_license.py", file=sys.stderr)
        return 1
    for url in SOURCES:
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                data = r.read()
        except Exception as exc:
            print(f"could not read {url}: {exc}")
            continue
        text = data.decode("utf-8", errors="replace")
        if not looks_right(text):
            print(f"{url} did not look like the AGPL-3.0 text, skipped")
            continue
        LICENSE.write_bytes(data)
        print(f"LICENSE written from {url} ({text.count(chr(10))} lines).")
        return 0
    print("Could not get the license text. Download https://www.gnu.org/licenses/agpl-3.0.txt and save it as LICENSE.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
