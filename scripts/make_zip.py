"""Builds the two zips of a release.

    python scripts/make_zip.py [output folder] [--edition standard|test|both]        (default: dist/, both)

The test edition keeps the files listed in app/test_files.txt (the test lab: fake Betterbird, demo data). The standard edition leaves
them out. Test zips carry "-test" in their names.

  email_sorter-<version>.zip          the download: README, LICENSE, Install/Start files, docs and app/  (unzip, then Install.*)
  email_sorter-<version>-update.zip   only the app files, for Settings > Update inside an installed copy (works from any version)

Both leave out dev folders, runtime data and caches, and always carry an empty rules_user.json.
"""
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
APP = REPO / "app"
SKIP_DIRS = {".git", ".github", "build", "dist", ".venv", "python", "data", "output", "backups", "__pycache__", "installer", "scripts"}
SKIP_FILES = {".gitignore", ".gitattributes", "settings.json", "vault.json", ".shipped.json", "instance.json"}
SKIP_SUFFIX = (".pyc", ".bak", ".enc", ".new", ".zip", ".xpi", ".exe", ".tmp")
EMPTY_RULES = '{"_help": "Your rules. They run first and override everything else. Edit in the app or here.", "rules": []}\n'
EXEC = {".sh", ".command"}


def test_only():
    lines = (APP / "test_files.txt").read_text().splitlines()
    return {("app/" + x.strip()) for x in lines if x.strip() and not x.startswith("#")} | {"app/test_files.txt"}


def wanted(rel, standard=False):
    if standard and rel.as_posix() in test_only():
        return False
    parts = rel.parts
    if any(p in SKIP_DIRS for p in parts[:-1]):
        return False
    name = parts[-1]
    if name in SKIP_FILES or name.endswith(SKIP_SUFFIX) or name.startswith("replies_user.json"):
        return False
    return not (rel.parts[:2] == ("app", "export") and name != ".gitkeep")


def build(out, base, top, only, standard=False):
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(base.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(REPO)
            if not wanted(rel, standard) or (only and only not in rel.parts[:1]):
                continue
            arc = f"{top}/{f.relative_to(base).as_posix()}"
            if rel.as_posix().endswith("config/rules_user.json"):
                z.writestr(arc, EMPTY_RULES)
            else:
                info = zipfile.ZipInfo.from_file(f, arc)
                info.compress_type = zipfile.ZIP_DEFLATED
                if f.suffix in EXEC:
                    info.external_attr = 0o755 << 16
                z.writestr(info, f.read_bytes())
            n += 1
    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None
    return n


def main():
    args = [x for x in sys.argv[1:]]
    edition = "both"
    if "--edition" in args:
        i = args.index("--edition")
        edition = args[i + 1]
        del args[i:i + 2]
    version = (APP / "VERSION").read_text().strip()
    outdir = Path(args[0]) if args else REPO / "dist"
    outdir.mkdir(parents=True, exist_ok=True)
    for ed in ("standard", "test"):
        if edition not in (ed, "both"):
            continue
        tag = "" if ed == "standard" else "-test"
        full = outdir / f"email_sorter-{version}{tag}.zip"
        upd = outdir / f"email_sorter-{version}{tag}-update.zip"
        print(full, build(full, REPO, "email_sorter", None, ed == "standard"), "files")
        print(upd, build(upd, APP, "email_sorter", "app", ed == "standard"), "files")


if __name__ == "__main__":
    main()
