"""Update the installed app from a newer zip, keeping your data.

What is never touched: data/, output/, backups/, .venv/, python/ (the Python shipped by Setup.exe), your settings, your own rules and replies, the PIN file and any
encrypted/backup copy of them. Everything else (code, web files, the add-on, built-in rules and themes) is replaced.
Before anything is written the zip is checked (safe paths, no links, size limits, every .py file compiles), and the old files
are saved to backups/before-update-<time>.zip. If writing fails halfway the old files are put back.

A built-in config file you edited yourself is kept; the new version is saved beside it as <name>.new so nothing is lost.
Restoring an older version is the same thing: choose the backup zip.
"""
import hashlib
import io
import json
import os
import posixpath
import stat
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAX_FILES, MAX_BYTES = 3000, 80_000_000
PROTECT_DIRS = {"data", "output", "backups", ".venv", "python", "__pycache__", ".git"}
PROTECT_CONFIG = ("settings.json", "rules_user.json", "replies_user.json", "vault.json")
SHIPPED = "config/.shipped.json"   # hashes of the config files as shipped, to tell your edits from the app's own


def protected(rel):
    parts = rel.split("/")
    if parts[0] in PROTECT_DIRS or "__pycache__" in parts or rel.endswith((".pyc", ".tmp")):
        return True
    if parts[0] == "config" and len(parts) == 2:
        n = parts[1]
        return n.startswith(PROTECT_CONFIG) or n.endswith((".enc", ".bak", ".new")) or n == ".shipped.json"
    return False


def sha(data):
    return hashlib.sha256(data).hexdigest()


def version(root=ROOT):
    try:
        return (Path(root) / "VERSION").read_text(encoding="utf-8").strip()[:40] or "unknown"
    except OSError:
        return "unknown"


def installed_files(root=ROOT):
    out = {}
    root = Path(root)
    for dirpath, dirs, files in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root).replace("\\", "/")
        dirs[:] = [d for d in dirs if not protected((rel_dir + "/" + d if rel_dir != "." else d) + "/x")]
        for f in files:
            rel = f if rel_dir == "." else rel_dir + "/" + f
            if not protected(rel):
                out[rel] = root / rel
    return out


def _shipped(root):
    try:
        return json.loads((Path(root) / SHIPPED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def record_shipped(root=ROOT):
    """First start of a version: remember what each built-in config file looked like, so later edits are noticed."""
    root = Path(root)
    cur = _shipped(root)
    changed = False
    for rel, path in installed_files(root).items():
        if rel.startswith("config/") and rel not in cur:
            cur[rel] = sha(path.read_bytes())
            changed = True
    if changed:
        (root / SHIPPED).write_text(json.dumps(cur, indent=1), encoding="utf-8")


def read_zip(data):
    """Validate a zip and return (ZipFile, prefix, {relative path: ZipInfo}). Raises ValueError with a plain message."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("This is not a zip file.")
    infos = [i for i in zf.infolist() if not i.is_dir()]
    if not infos:
        raise ValueError("The zip is empty.")
    if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_BYTES:
        raise ValueError("The zip is too large to be this app.")
    names = []
    for i in infos:
        n = i.filename.replace("\\", "/")
        if n.startswith("/") or ":" in n.split("/")[0] or ".." in n.split("/") or "\x00" in n:
            raise ValueError(f"Unsafe path in the zip: {n[:80]}")
        if stat.S_ISLNK(i.external_attr >> 16):
            raise ValueError(f"The zip contains a link ({n[:80]}), which is not allowed.")
        names.append(n)
    roots = [n for n in names if posixpath.basename(n) == "server.py" and posixpath.dirname(n).count("/") <= 0]
    if not roots:
        raise ValueError("This zip does not look like Email Sorter (no server.py).")
    prefix = min((posixpath.dirname(n) for n in roots), key=len)
    prefix = prefix + "/" if prefix else ""
    files = {}
    for i, n in zip(infos, names):
        if n.startswith(prefix):
            rel = n[len(prefix):]
            if rel and not protected(rel):
                files[rel] = i
    for need in ("common.py", "web/index.html", "start.py"):
        if need not in files:
            raise ValueError(f"This zip is missing {need}, so it is not a complete Email Sorter.")
    return zf, prefix, files


def inspect(data, root=ROOT):
    zf, prefix, files = read_zip(data)
    problems, new, changed, same = [], [], [], 0
    cur = installed_files(root)
    shipped = _shipped(root)
    conflicts = []
    for rel, info in sorted(files.items()):
        blob = zf.read(info)
        if rel.endswith(".py"):
            try:
                compile(blob, rel, "exec")
            except SyntaxError as exc:
                problems.append(f"{rel} line {exc.lineno}: {exc.msg}")
        if rel not in cur:
            new.append(rel)
            continue
        have = sha(Path(cur[rel]).read_bytes())
        if have == sha(blob):
            same += 1
        else:
            changed.append(rel)
            if rel.startswith("config/") and rel in shipped and have != shipped[rel]:
                conflicts.append(rel)
    removed = sorted(r for r in cur if r not in files)
    reqs = "requirements.txt" in files and ("requirements.txt" not in cur or sha(Path(cur["requirements.txt"]).read_bytes()) != sha(zf.read(files["requirements.txt"])))
    vnew = ""
    if "VERSION" in files:
        vnew = zf.read(files["VERSION"]).decode("utf-8", "replace").strip()[:40]
    return {"ok": not problems, "problems": problems[:20], "version_old": version(root), "version_new": vnew or "unknown",
            "new": new, "changed": changed, "removed": removed, "same": same, "conflicts": conflicts, "requirements_changed": reqs,
            "sha256": sha(data), "size": len(data)}


def _backup(root, paths):
    bdir = Path(root) / "backups"
    bdir.mkdir(exist_ok=True)
    out = bdir / f"before-update-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, p in paths.items():
            z.write(p, rel)
    old = sorted(bdir.glob("before-update-*.zip"))
    for f in old[:-5]:
        f.unlink(missing_ok=True)
    return out


def apply(data, root=ROOT):
    """Install the zip. Returns a summary; raises on failure after putting the old files back."""
    info = inspect(data, root)
    if not info["ok"]:
        raise ValueError("The zip has a Python file with an error, so it was not installed: " + "; ".join(info["problems"][:3]))
    zf, prefix, files = read_zip(data)
    root = Path(root)
    cur = installed_files(root)
    backup = _backup(root, cur)
    shipped = _shipped(root)
    written = []
    try:
        for rel, zi in files.items():
            blob = zf.read(zi)
            target = root / rel
            if rel in info["conflicts"]:
                target = root / (rel + ".new")
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".part")
            tmp.write_bytes(blob)
            mode = (zi.external_attr >> 16) & 0o777
            if mode & 0o111 or (target.exists() and os.access(target, os.X_OK)):
                os.chmod(tmp, 0o755)
            os.replace(tmp, target)
            written.append(target)
            if rel.startswith("config/") and rel not in info["conflicts"]:
                shipped[rel] = sha(blob)
        for rel in info["removed"]:
            (root / rel).unlink(missing_ok=True)
        (root / SHIPPED).write_text(json.dumps(shipped, indent=1), encoding="utf-8")
    except Exception:
        with zipfile.ZipFile(backup) as z:   # put everything back
            for name in z.namelist():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes(z.read(name))
        for w in written:
            if w.name.endswith(".new"):
                w.unlink(missing_ok=True)
        raise
    return dict(info, backup=str(backup.relative_to(root)))
