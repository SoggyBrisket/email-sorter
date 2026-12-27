"""HTTPS for the Betterbird add-on.

The app makes a new key and a certificate for itself at every start. The key lives in this process only: it is never saved, so it cannot end up in a
backup, an update or a repository, and it ends with the app. No authority signs such a certificate, so on its own it proves nothing. What proves
it is the pairing (ingest.py): both sides mix the certificate's fingerprint into what they prove with the pairing code, so a program that
puts itself in between with a certificate of its own is found out before any mail is sent.

The same port speaks plain HTTP to the app's own window and HTTPS to the add-on (server.Server looks at the first byte).
"""
import datetime
import ipaddress
import os
import secrets
import ssl
import tempfile
import threading

NAME = "Email Sorter on this computer"   # the add-on looks for this name (link_api.js)
_lock = threading.Lock()
_made = {"ctx": None, "fp": "", "error": ""}


def _make():
    import deps
    deps.ensure_requirements(lambda m: None)
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, NAME)])
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=2)).not_valid_after(now + datetime.timedelta(days=800))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True).sign(key, hashes.SHA256()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    # Python takes a key only from a file. It is written encrypted with a password that exists only here, and removed at once.
    password = secrets.token_bytes(32).hex().encode()
    fd, path = tempfile.mkstemp(prefix="es-", suffix=".pem")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM)
                    + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.BestAvailableEncryption(password)))
        ctx.load_cert_chain(path, password=password)
    finally:
        os.unlink(path)
    return ctx, cert.fingerprint(hashes.SHA256()).hex()


def context():
    """The TLS settings with this run's certificate, or None when they could not be made (then the add-on cannot connect; it never falls back)."""
    with _lock:
        if not _made["ctx"]:
            try:
                _made["ctx"], _made["fp"] = _make()
                _made["error"] = ""
            except Exception as e:
                _made["error"] = f"{type(e).__name__}: {e}"[:300]
                print("HTTPS for the add-on could not be set up:", _made["error"], flush=True)
        return _made["ctx"]


def prepare():
    threading.Thread(target=context, daemon=True, name="https").start()


def fingerprint():
    return _made["fp"]


def info():
    return {"fp": _made["fp"], "error": _made["error"]}
