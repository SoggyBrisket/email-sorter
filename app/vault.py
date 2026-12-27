"""PIN vault: the only place that does cryptography.

  * The PIN is stretched with scrypt (a standard memory-hard key derivation in Python's hashlib).
  * A random 256-bit master key encrypts everything. The PIN only protects (wraps) that key, so changing the PIN
    does not re-encrypt your data.
  * Data is encrypted with AES-256-GCM from the `cryptography` package, in 1 MiB chunks using the STREAM layout
    (counter plus last-chunk flag in the nonce), so reordering, truncating or editing a file is detected.
    Each file gets its own key, and its role ("db", "settings", ...) is bound in as authenticated data, so a file cannot be
    swapped for another one.
  * The master key lives only in memory while the app is unlocked.

If the PIN is forgotten the data cannot be recovered. That is by design. The app only stores things it learned from
your exports, so delete data/ and config/vault.json and import again.
"""
import base64
import errno
import hashlib
import hmac
import io
import json
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VAULT_FILE = ROOT / "config" / "vault.json"
OFF = VAULT_FILE.with_name("vault.off.bak")   # the PIN was removed, but its encrypted files are not all deleted yet (see security.finish_off). *.bak never gets into git or a release
MAGIC = b"ESV2"
CHUNK = 1 << 20
KDF = {"n": 2 ** 17, "r": 8, "p": 1}
MIN_PIN = 6

_lock = threading.RLock()
_mk = None  # bytearray while unlocked


class Locked(Exception):
    """The vault is locked, or no PIN has been entered yet."""


class BadPin(Exception):
    pass


class Corrupt(Exception):
    """An encrypted file failed its integrity check (wrong key, damaged, or tampered with)."""


def _aes():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        return AESGCM
    except ImportError:
        try:
            import deps
            deps.ensure_requirements(lambda m: None)
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            return AESGCM
        except Exception as exc:
            raise RuntimeError("The 'cryptography' package is needed for the PIN. It could not be downloaded "
                               "(no internet?). Start the app with Start.bat / Start.command / Start.sh once while online.") from exc


def available():
    try:
        _aes()
        return True
    except RuntimeError:
        return False


def b64(b):
    return base64.b64encode(b).decode()


def unb64(s):
    return base64.b64decode(s)


# ---------- state ----------

def enabled():
    return VAULT_FILE.exists()


def unlocked():
    return _mk is not None


def key():
    with _lock:
        if _mk is None:
            raise Locked("Locked")
        return bytes(_mk)


def require():
    if enabled() and not unlocked():
        raise Locked("Locked")


def _kek(pin, salt, params):
    return hashlib.scrypt(pin.encode("utf-8"), salt=salt, n=params["n"], r=params["r"], p=params["p"], dklen=32, maxmem=2 ** 28 + 2 ** 26)


def _wrap(mk, pin):
    salt, nonce = os.urandom(16), os.urandom(12)
    ct = _aes()(_kek(pin, salt, KDF)).encrypt(nonce, mk, b"mk|v1")
    return {"v": 1, "kdf": "scrypt", **KDF, "salt": b64(salt), "wrapped": b64(nonce + ct)}


def _unwrap(doc, pin):
    params = {k: int(doc[k]) for k in ("n", "r", "p")}
    raw = unb64(doc["wrapped"])
    try:
        return _aes()(_kek(pin, unb64(doc["salt"]), params)).decrypt(raw[:12], raw[12:], b"mk|v1")
    except Exception:
        raise BadPin("Wrong PIN")


def check_pin_rules(pin):
    if not isinstance(pin, str) or len(pin) < MIN_PIN:
        raise ValueError(f"Use at least {MIN_PIN} characters.")


def create(pin):
    """Make a new vault with a fresh master key and unlock it."""
    global _mk
    check_pin_rules(pin)
    with _lock:
        mk = os.urandom(32)
        doc = _wrap(mk, pin)
        VAULT_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = VAULT_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, indent=1))
        os.replace(tmp, VAULT_FILE)
        try:
            os.chmod(VAULT_FILE, 0o600)
        except OSError:
            pass
        _mk = bytearray(mk)


def unlock(pin):
    global _mk
    doc = json.loads(VAULT_FILE.read_text())
    mk = _unwrap(doc, pin)
    with _lock:
        _mk = bytearray(mk)


def verify_pin(pin):
    _unwrap(json.loads(VAULT_FILE.read_text()), pin)


def lock():
    global _mk
    with _lock:
        if _mk is not None:
            for i in range(len(_mk)):
                _mk[i] = 0
        _mk = None


def change_pin(old, new):
    check_pin_rules(new)
    doc = json.loads(VAULT_FILE.read_text())
    mk = _unwrap(doc, old)
    tmp = VAULT_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_wrap(mk, new), indent=1))
    os.replace(tmp, VAULT_FILE)


def remove_vault_file():
    lock()
    try:
        VAULT_FILE.unlink()
    except FileNotFoundError:
        pass


def retire():
    """The PIN is off from here on. The wrapped key is only put aside: it is deleted after the last encrypted file (security.finish_off)."""
    os.replace(VAULT_FILE, OFF)
    sync_dir(VAULT_FILE.parent)
    lock()


# ---------- writing files so that a full disk, a crash or a power cut never leaves half of one ----------

def sync_dir(folder):
    """Make renames in this folder survive a power cut (Windows has no such call and does not need it)."""
    if os.name != "posix":
        return
    try:
        fd = os.open(str(folder), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _replace(dst, fill, keep=None, mode=None):
    """fill(file) writes the new content under a temporary name. Only when all of it is on the disk does it take the place of dst.
    keep: where the version before goes (.prev or .bak). If the last step fails, that is the good copy."""
    dst = Path(dst)
    tmp = dst.with_name(dst.name + ".tmp")
    try:
        with open(tmp, "wb") as f:
            if mode is not None:
                try:
                    os.chmod(tmp, mode)
                except OSError:
                    pass
            fill(f)
            f.flush()
            os.fsync(f.fileno())
            size = f.tell()
        if os.path.getsize(tmp) != size:
            raise OSError(f"{dst.name} was not written completely")
        if keep and dst.exists():
            os.replace(dst, keep)
        os.replace(tmp, dst)
    except BaseException:
        shred(tmp)
        raise
    sync_dir(dst.parent)


def write_file(dst, data, keep=None, mode=None):
    _replace(dst, lambda f: f.write(data), keep, mode)


# ---------- encryption ----------

def _file_key(salt):
    return hmac.new(key(), b"file|" + salt, "sha256").digest()


def _nonce(prefix, counter, last):
    return prefix + counter.to_bytes(4, "big") + (b"\x01" if last else b"\x00")


def encrypt_stream(fin, fout, purpose):
    salt, prefix = os.urandom(16), os.urandom(7)
    header = MAGIC + salt + prefix
    aes = _aes()(_file_key(salt))
    aad = header + purpose.encode()
    fout.write(header)
    buf, counter = fin.read(CHUNK), 0
    while True:
        nxt = fin.read(CHUNK)
        last = not nxt
        ct = aes.encrypt(_nonce(prefix, counter, last), buf, aad)
        fout.write(len(ct).to_bytes(4, "big") + ct)
        if last:
            return
        buf, counter = nxt, counter + 1


def decrypt_stream(fin, fout, purpose):
    header = fin.read(27)
    if len(header) != 27 or header[:4] != MAGIC:
        raise Corrupt("Not an encrypted file from this app")
    salt, prefix = header[4:20], header[20:27]
    aes = _aes()(_file_key(salt))
    aad = header + purpose.encode()
    counter = 0
    size = fin.read(4)
    while size:
        if len(size) != 4:
            raise Corrupt("File is cut short")
        ct = fin.read(int.from_bytes(size, "big"))
        nxt = fin.read(4)
        try:
            fout.write(aes.decrypt(_nonce(prefix, counter, not nxt), ct, aad))
        except Exception:
            raise Corrupt("Integrity check failed (wrong PIN, damaged file, or it was changed)")
        size, counter = nxt, counter + 1
    if counter == 0:
        raise Corrupt("File is empty")


def encrypt_bytes(data, purpose):
    out = io.BytesIO()
    encrypt_stream(io.BytesIO(data), out, purpose)
    return out.getvalue()


def decrypt_bytes(blob, purpose):
    out = io.BytesIO()
    decrypt_stream(io.BytesIO(blob), out, purpose)
    return out.getvalue()


def encrypt_file(src, dst, purpose, keep=None):
    """Encrypt src into dst (written to a temp name first, then moved into place). keep: see _replace."""
    with open(src, "rb") as fi:
        _replace(dst, lambda fo: encrypt_stream(fi, fo, purpose), keep)


def decrypt_file(src, dst, purpose):
    with open(src, "rb") as fi:
        _replace(dst, lambda fo: decrypt_stream(fi, fo, purpose))


def damaged(exc):
    """Missing, damaged, or on a bad spot of the disk (EIO, on Windows ERROR_CRC). A file that another program only holds for a moment, or a
    full disk, is not that: an older copy must not take its place then."""
    return isinstance(exc, (Corrupt, FileNotFoundError)) or getattr(exc, "errno", None) == errno.EIO or getattr(exc, "winerror", None) == 23


def opens(path, purpose):
    """Is this an encrypted file that the current key opens, undamaged from start to end?"""
    try:
        with open(path, "rb") as fi, open(os.devnull, "wb") as fo:
            decrypt_stream(fi, fo, purpose)
        return True
    except (OSError, Corrupt) as exc:
        if damaged(exc):
            return False
        raise


def shred(path):
    """Overwrite a file with zeros, then delete it. Best effort: SSDs and journaling file systems may keep old copies."""
    path = str(path)
    try:
        size = os.path.getsize(path)
        with open(path, "r+b") as f:
            left = size
            while left > 0:
                n = min(left, 1 << 20)
                f.write(b"\x00" * n)
                left -= n
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        pass
    try:
        os.remove(path)
    except OSError:
        pass
