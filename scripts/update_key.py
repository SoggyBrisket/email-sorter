"""The key pair that signs releases, so the app's updater runs only installers you released.

    python scripts/update_key.py new <private key file>   make a pair: the private key goes into that file, the public one into app/update_key.txt
    python scripts/update_key.py sign <SHA256SUMS.txt>    used by the Release workflow: writes <file>.sig with the key in UPDATE_SIGNING_KEY
    python scripts/update_key.py verify <SHA256SUMS.txt>  checks <file>.sig against app/update_key.txt

Keep the private key out of the repository folder. Its text goes into the GitHub secret UPDATE_SIGNING_KEY and a safe backup, nowhere else.
Needs the "cryptography" package; the installed app's own Python has it:  %LOCALAPPDATA%\\EmailSorter\\python\\python.exe scripts\\update_key.py ...
"""
import base64
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PUBLIC = REPO / "app" / "update_key.txt"
sys.path.insert(0, str(REPO / "app"))


def main(args):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    import updater
    if len(args) != 2 or args[0] not in ("new", "sign", "verify"):
        sys.exit(__doc__)
    cmd, path = args[0], Path(args[1]).resolve()
    if cmd == "new":
        if REPO in path.parents:
            sys.exit("Choose a place outside the repository folder, so the private key is never committed by accident.")
        if updater.trusted_keys():
            sys.exit("app/update_key.txt already has a key. To change it, release one version signed with the old key that lists both.")
        key = Ed25519PrivateKey.generate()
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(base64.b64encode(key.private_bytes_raw()).decode() + "\n")
        with open(PUBLIC, "a", encoding="utf-8", newline="\n") as f:
            f.write(base64.b64encode(key.public_key().public_bytes_raw()).decode() + "\n")
        print(f"Private key: {path}\nPublic key added to {PUBLIC}. Commit that file.\n"
              "Now put the text of the private key file into the repository secret UPDATE_SIGNING_KEY and keep a backup of it offline.")
        return 0
    sig = path.with_name(path.name + ".sig")
    keys = updater.trusted_keys()
    if cmd == "sign":
        secret = os.environ.get("UPDATE_SIGNING_KEY", "").strip()
        if not keys and not secret:
            print("No update key is set up yet: this release is not signed.")
            return 0
        if not secret:
            sys.exit("app/update_key.txt has a key, but the secret UPDATE_SIGNING_KEY is missing. Installed apps would refuse this release.")
        if not keys:
            sys.exit("The secret UPDATE_SIGNING_KEY is set, but app/update_key.txt has no key. Commit the public key first.")
        key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(secret, validate=True))
        sig.write_text(base64.b64encode(key.sign(path.read_bytes())).decode() + "\n")
    updater.check_signature(path.read_bytes(), sig.read_bytes(), keys)
    print(f"{path.name}: signature is valid")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
