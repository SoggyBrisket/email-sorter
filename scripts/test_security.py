"""Security checks: each one is a hole that was found and closed, or a promise the app makes.   python scripts/test_security.py

Runs a real copy of the app in a temporary folder on a free port. Needs the "cryptography" package. No real mail, nothing leaves this computer.
"""
import base64
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import socket
import stat
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKIP = shutil.ignore_patterns(".venv", "python", "data", "output", "backups", "__pycache__")
FAILS = []


def check(cond, msg):
    print(("ok    " if cond else "FAIL  ") + msg, flush=True)
    if not cond:
        FAILS.append(msg)


def error(fn, *a, **k):
    try:
        fn(*a, **k)
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    return ""


def took(fn):
    t = time.time()
    fn()
    return time.time() - t


class App:
    """The app running for real, spoken to over plain sockets so that malformed requests can be sent too."""

    def __init__(self, folder):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        env = dict(os.environ, SORTER_PORT=str(self.port), SORTER_NO_BROWSER="1")
        code = f"import sys; sys.path.insert(0, {str(folder)!r}); import server; server.main(open_browser=False)"
        self.p = subprocess.Popen([sys.executable, "-u", "-c", code], cwd=folder, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.key = None
        while not self.key:
            line = self.p.stdout.readline()
            if not line:
                raise SystemExit("the app did not start")
            m = re.search(r"\?k=([\w-]+)", line)
            self.key = m and m.group(1)
        self.out = []
        threading.Thread(target=lambda: self.out.extend(self.p.stdout), daemon=True).start()

    def tls(self, s):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE   # what the add-on does about the certificate is tested in test_addon_link.js
        return ctx.wrap_socket(s)

    def cert(self):
        with self.tls(socket.create_connection(("127.0.0.1", self.port))) as s:
            return s.getpeercert(True)

    def raw(self, data, wait=2.0, tls=False):
        s = socket.create_connection(("127.0.0.1", self.port))
        with self.tls(s) if tls else s as s:
            s.settimeout(wait)
            got = b""
            try:
                s.sendall(data)
            except ConnectionError:
                pass
            try:
                while True:
                    d = s.recv(65536)
                    if not d:
                        break
                    got += d
            except (socket.timeout, ConnectionError):
                pass
            return got

    def head(self, method, path, length, **h):
        lines = {"Host": f"127.0.0.1:{self.port}", **({"Content-Length": str(length)} if length is not None else {}), **{k.replace("_", "-"): v for k, v in h.items()}}
        return (f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in lines.items()) + "\r\n").encode()

    def ask(self, method, path, body=b"", wait=20, **h):
        r = self.raw(self.head(method, path, len(body), Connection="close", **h) + body, wait)
        top, _, rest = r.partition(b"\r\n\r\n")
        return int(top.split(b" ")[1]) if top else 0, top.decode("latin-1"), rest

    def close(self):
        self.p.kill()
        self.p.wait()


def web_server(app):
    a = App(app)
    try:
        inner = a.head("POST", "/api/ingest/session", 2, X_Requested_With="sorter") + b"{}"
        for path in ("/api/quit", "/", "/index.html"):
            r = a.raw(a.head("POST", path, len(inner), Origin="https://evil.example", Sec_Fetch_Site="cross-site", Content_Type="text/plain") + inner)
            check(r.count(b"HTTP/1.1 ") == 1 and b"onnection: close" in r, f"web: a request hidden in the body of a refused one ({path}) is never run")
        r = a.raw(a.head("GET", "/", len(inner)) + inner)
        check(r.count(b"HTTP/1.1 ") == 1, "web: the body of a GET is never taken for a second request")
        r = a.raw(a.head("POST", "/api/auth/unlock", None, Transfer_Encoding="chunked", X_Requested_With="sorter") + b"0\r\n\r\n" + inner)
        check(r.startswith(b"HTTP/1.1 400") and r.count(b"HTTP/1.1 ") == 1, "web: chunked requests (which the app does not read) end the connection")
        check(a.ask("GET", "/api/app/alive?closing=1", Sec_Fetch_Site="cross-site")[0] == 403, "web: another site cannot tell the app that its window closed")
        check(a.ask("GET", "/api/app/alive", Sec_Fetch_Site="same-origin")[0] == 200, "web: the app's own window still can")
        check(a.raw(b"GET /api/state HTTP/1.1\r\nHost: evil.example\r\n\r\n", 1).startswith(b"HTTP/1.1 403"), "web: a foreign host name is refused (DNS rebinding)")
        r = a.raw(a.head("POST", "/api/backup/restore", 300_000_000, X_Requested_With="sorter"), 3)
        check(r.startswith(b"HTTP/1.1 401"), "web: a large upload from someone who is not signed in is refused before it is read")
        r = a.raw(a.head("POST", "/api/ingest/push", 70_000_000, X_Sorter_Sid="nope"), 3, tls=True)
        check(r.startswith(b"HTTP/1.1 401"), "web: the same for a Betterbird push without a session")
        for name in ("challenge", "session", "wait", "push"):
            check(a.raw(a.head("POST", "/api/ingest/" + name, 2) + b"{}", 3).startswith(b"HTTP/1.1 426"), f"https: the add-on's calls are refused without it ({name})")
        certs = {a.cert() for _ in range(2)}
        b = App(app)
        try:
            check(len(certs) == 1 and b.cert() not in certs, "https: one certificate per run, another one for each start")
        finally:
            b.p.kill()
        for path in ("/", "/api/state", "/api/auth/launch", "/api/app/alive"):
            check(a.raw(a.head("GET", path, None), 3, tls=True).startswith(b"HTTP/1.1 404"), f"https: only the add-on's calls are there ({path})")
        check(not [f for f in app.rglob("*") if f.is_file() and (f.suffix in (".pem", ".key") or b"PRIVATE KEY" in f.read_bytes() and f.suffix not in (".py", ".pyc"))], "https: the private key is not in the app's folder")
        with socket.create_connection(("127.0.0.1", a.port)) as s:
            s.sendall(b"\x16\x03\x01\x00\x05hello")
            check(a.ask("GET", "/")[0] == 200, "https: a broken start of a connection does no harm")
        check(a.raw(a.head("POST", "/api/ingest/challenge", 5_000_000), 3, tls=True).startswith(b"HTTP/1.1 413"), "web: the open pairing calls take small requests only")
        for name in ("\\\\evil\\share\\x", "..\\server.py", "../server.py", "C:\\Windows\\win.ini", "x/..%2f..%2fserver.py", "app.js:$DATA"):
            check(a.raw(f"GET /{name} HTTP/1.1\r\nHost: 127.0.0.1:{a.port}\r\nConnection: close\r\n\r\n".encode(), 3).startswith(b"HTTP/1.1 404"), f"web: /{name} is not a page")
        check(a.ask("GET", "/")[0] == 200 and a.ask("GET", "/view_mail.js")[0] == 200, "web: the real pages load")
        check(a.ask("GET", "/api/state")[0] == 401, "web: nothing is shown without signing in")
        J = {"X_Requested_With": "sorter", "Content_Type": "application/json"}
        check(a.ask("POST", "/api/auth/launch", b"[1]", **J)[0] == 400, "web: a body that is not an object is refused")
        check(a.ask("POST", "/api/auth/launch", b"[" * 90000, **J)[0] == 400, "web: absurdly nested JSON is refused, not a crash")
        # starting the app a second time
        check(a.ask("POST", "/api/auth/show-window", b"{}", X_Launch_Key="wrong", **J)[0] == 401 and a.ask("POST", "/api/auth/show-window", b"{}", **J)[0] == 401, "sign-in: only a start of the app itself can ask for the window")
        check(a.ask("POST", "/api/auth/window-key", b"{}", X_Launch_Key=a.key, **J)[0] in (401, 404), "sign-in: nobody can ask for a key any more")
        code, top, _ = a.ask("POST", "/api/auth/launch", b"{}", X_Launch_Key=a.key, **J)
        cookie = re.search(r"Set-Cookie: ([^;]+)", top).group(1)
        check("HttpOnly" in top and "SameSite=Strict" in top, "sign-in: the cookie is out of reach for scripts and other sites")
        S = dict(J, Cookie=cookie)
        # a name that does not fit in a header
        sys.path.insert(0, str(app))
        import server
        d = server.disposition("Rechnung ä 請求書\r\nX-Evil: 1.pdf")
        check(d.isascii() and "\r" not in d and "\n" not in d and "UTF-8''Rechnung%20" in d, "download: any attachment name fits in the header")
        check(not re.search(r'filename="[^"]*[\\/]', server.disposition("..\\..\\a/b.pdf")), "download: no folder in the name")
        if os.name == "posix":
            check(all(stat.S_IMODE((app / d).stat().st_mode) == 0o700 for d in ("data", "config")), "files: other users of this computer cannot look into the data and config folders")
        # PIN
        check(a.ask("POST", "/api/auth/setup", b'{"pin": "correct horse"}', wait=60, **S)[0] == 200, "PIN: can be set")
        code, top, _ = a.ask("POST", "/api/auth/unlock", b'{"pin": "correct horse"}', wait=60, **J)
        c1 = re.search(r"Set-Cookie: ([^;]+)", top).group(1)
        code, top, _ = a.ask("POST", "/api/auth/change", b'{"old": "correct horse", "new": "battery staple"}', wait=60, **dict(J, Cookie=c1))
        c2 = re.search(r"Set-Cookie: ([^;]+)", top).group(1)
        check(code == 200 and a.ask("GET", "/api/state", Cookie=c1)[0] == 401 and a.ask("GET", "/api/state", Cookie=c2)[0] == 200, "PIN: changing it signs out everyone who used the old one")
        check(a.ask("POST", "/api/auth/launch", b"{}", X_Launch_Key=a.key, **J)[0] in (400, 401), "PIN: with a PIN set there is no way in with a key")
        h = subprocess.run([sys.executable, str(app / "healthcheck.py")], cwd=app, capture_output=True, text=True)
        check(h.returncode == 0, "update: the installer's check passes on a copy that is locked with a PIN " + h.stdout.strip()[-100:])
        check(a.p.poll() is None and not any("Traceback" in x for x in a.out), "web: no errors in the log after all this")
    finally:
        a.close()


def pin_guesses():
    import auth
    import common
    import security
    common.connect(check=False).close()
    security.enable("the right one")
    security.lock()
    out = []

    def guess(i):
        out.append(error(auth.try_pin, f"wrong {i}"))
    ts = [threading.Thread(target=guess, args=(i,)) for i in range(16)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    n = sum("Wrong PIN" in x for x in out)
    check(n == 4 and sum("Too many" in x for x in out) == 12, f"PIN: of 16 guesses at once only {n} are looked at, the rest have to wait")
    auth.FAIL.update(n=0, until=0)
    auth.try_pin("the right one")
    security.disable("the right one")
    common.clear_caches()


def betterbird_link():
    import common
    import ingest
    code = common.betterbird_token()
    n, fp = "n" * 16, "ab" * 32

    def pair(seen, fp_app=fp):   # seen: the certificate the add-on is shown; fp_app: the one the app uses on its end
        c = ingest.challenge(n, fp_app)
        return c, lambda at=fp_app: ingest.open_session(n, c["sn"], ingest._mac(code, f"cli2|{n}|{c['sn']}|{seen}"), at)["sid"]
    check(pair(fp)[0]["proof"] != pair("cd" * 32, "cd" * 32)[0]["proof"], "link: the app's proof covers its certificate")
    check("does not match" in error(pair("cd" * 32)[1]), "link: the add-on's proof for another certificate is refused (a program in between)")
    check("does not match" in error(pair(fp)[1], "cd" * 32), "link: a pairing started on one certificate cannot be finished on another")
    check("no HTTPS" in error(ingest.challenge, n, None) and "does not match" in error(pair(fp)[1], None), "link: no pairing without HTTPS")
    ingest.FAILS.update(n=0, until=0.0)
    sid = pair(fp)[1]()
    key = ingest.ISESSIONS[sid]["key"]
    body = b"{}"

    def req(seq, k=key, b=body):
        return {"X-Sorter-Sid": sid, "X-Sorter-Seq": str(seq), "X-Sorter-Sig": ingest._mac(k, f"{seq}|POST|/p|{hashlib.sha256(b).hexdigest()}")}
    check(ingest.verify_request(req(1), "POST", "/p", body) == (key, 1), "link: a signed request is accepted")
    check(not ingest.verify_request(req(1), "POST", "/p", body), "link: the same request again is refused")
    check(not ingest.verify_request(req(2), "POST", "/p", b"{ }") and not ingest.verify_request(req(2, "x"), "POST", "/p", body), "link: a changed body or a wrong key is refused")
    check(not ingest.verify_request(dict(req(3), **{"X-Sorter-Sig": "ü"}), "POST", "/p", body), "link: a strange signature is refused, not an error")
    s = ingest.sign_response(key, 5, 200, b"x")
    check(len({s, ingest.sign_response(key, 6, 200, b"x"), ingest.sign_response(key, 5, 404, b"x"), ingest.sign_response(key, 5, 200, b"y")}) == 4, "link: an answer's signature covers the request, the status and the text")
    ingest.wait_ping(0, "1.14.0", None, ["compose-v5"], [{"email": "a@b.co"}])
    check("cannot send yet" in error(ingest.request_send, b"x", "<i>", "a@b.co", ["c@d.co"], [], []), "link: an older add-on is given nothing to send")
    addon = REPO / "app" / "betterbird_addon"
    man = json.loads((addon / "manifest.json").read_text())
    api, schema = (addon / "send_api.js").read_text(), json.loads((addon / "send_schema.json").read_text())
    check("<all_urls>" not in man["permissions"] and "compose" not in man["permissions"] and [p for p in man["permissions"] if "://" in p] == ["https://127.0.0.1/*"], "add-on: it can talk to this computer only, over HTTPS")
    check([f["name"] for f in schema[0]["functions"]] == ["sendFinished"] and list(man["experiment_apis"]) == ["sorterSend", "sorterLink"] and not any(x in api for x in ("fetch(", "XMLHttpRequest", "eval(", "nsIProcess", "loadSubScript", "Services.prefs", "getPassword")),
          "add-on: its sending part has one function and does nothing but send")
    api, schema = (addon / "link_api.js").read_text(), json.loads((addon / "link_schema.json").read_text())
    code_only = re.sub(r"/\*.*?\*/|//[^\n\"`]*$", "", api, flags=re.S | re.M)
    check([f["name"] for f in schema[0]["functions"]] == ["look", "accept", "forget"] and not any(x in api for x in ("fetch(", "XMLHttpRequest", "eval(", "nsIProcess", "loadSubScript", "Services.prefs", "getPassword", "setDisableAllSecurityChecks"))
          and code_only.count('ValidityOverride("127.0.0.1", port') == 2 == code_only.count("ValidityOverride(") and "cert, true)" in code_only and set(re.findall(r"://([^:/]+)", code_only)) == {"127.0.0.1"},
          "add-on: its certificate part covers 127.0.0.1 only, and only until Betterbird closes")
    ingest.OUT.clear()


def hostile_mail():
    import mailparse
    import mailview
    import outgoing
    import report
    for what, fn in {"unclosed <script>": lambda: mailparse.strip_html("<script>" * 500000), "a million <": lambda: mailparse.strip_html("<" * 4000000),
                     "script closed as style": lambda: mailparse.strip_html("<style>" * 250000 + "</script>" * 250000),
                     "unclosed url(": lambda: mailview.clean_css("url(" * 1000000), "100,000 recipients": lambda: mailparse.summarize(mailparse.parse_bytes(b"To: " + b"a@b.co," * 100000 + b"\r\n\r\nx")),
                     "deep editor text": lambda: outgoing.text_of(outgoing.clean("<div>a" * 200000)[0]), "deep quotes": lambda: outgoing.text_of(outgoing.clean("<blockquote>" * 100000 + "x")[0])}.items():
        t = took(fn)
        check(t < 5, f"mail: {what} is read in {t:.1f} s")
    check(mailparse.strip_html("a<script>x<b></script>b <i>c</i> &lt;d> 1 < 2") == "a b c <d> 1 < 2", "mail: normal HTML still becomes text")
    nested = b"From: a@b.co\r\nContent-Type: multipart/mixed; boundary=b0\r\n\r\n" + b"".join(b"--b%d\r\nContent-Type: multipart/mixed; boundary=b%d\r\n\r\n" % (i, i + 1) for i in range(20000))
    check("RecursionError" in error(lambda: mailview.render_message(nested)), "mail: thousands of parts inside parts end in an error, not a crash")
    import parse_worker
    check(parse_worker.folder_batch(("p", [("x", "x", "p:x", None, None, nested), ("y", "y", "p:y", None, None, b"From: a@b.co\r\nSubject: fine\r\n\r\nx")]))[1]["subject"] == "fine", "mail: one such message does not stop the import")
    raw = (b'From: a@b.co\r\nContent-Type: multipart/related; boundary=q\r\n\r\n--q\r\nContent-Type: text/html\r\n\r\n<img src="cid:z"><script>1</script>'
           b'<a href="javascript:x">l</a><meta http-equiv="refresh" content="0"><form action="http://x"><b>f</b></form><p onclick="x">t</p><img src="http://t.example/p.gif">\r\n'
           b'--q\r\nContent-Type: image/x"onerror="alert(1)\r\nContent-ID: <z>\r\n\r\nAA\r\n--q--')
    v = mailview.render_message(raw)["body_html"]
    check(not re.search(r"onerror|onclick|<script|javascript:|<meta|<form|t\.example", v), "viewer: no script, form, redirect, tracking picture or smuggled attribute gets through")
    check("url(" not in mailview.clean_css("background:url(http://t.example/x"), "viewer: a picture address that is never closed is removed too")
    good, bad = ("shop.example.com", "amazon.co.uk", "me@gmail.com", "o'brien@x.ie"), ("com", "*", "co.uk", "", "a@b.co) or (", "x@*", "*@b.co", "b..co", "a b.co")
    check(all(map(mailparse.safe_sender, good)) and not any(map(mailparse.safe_sender, bad)), "filters: a made-up sender such as x@com cannot become a filter that catches everyone's mail")
    check(report.sieve_str('a"\\') == '"a\\"\\\\"', "filters: quotes are escaped")
    import common
    check(common.ingest_dir("..").parent == common.ROOT / "data" / "ingest" and common.ingest_dir("..").name != "..", "files: a profile id cannot point outside its folder")


def local_ai():
    import common
    import replies
    seen = []

    class Proxy(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(self.path)
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(502)
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    keep = {k: v for k, v in os.environ.items() if "proxy" in k.lower()}
    for k in keep:
        os.environ.pop(k)
    os.environ["http_proxy"] = f"http://127.0.0.1:{srv.server_port}"
    try:
        common.save_settings({"ai": {"ollama_url": "http://127.0.0.1:9"}})
        error(replies.ollama_chat, "s", "private mail")
        check(not seen, "local AI: the text of a mail is not sent through the system's proxy")
        common.save_settings({"ai": {"ollama_url": "file:///etc"}, "reply": {"allow_remote_model": True}})
        check("http" in error(replies.ollama_chat, "s", "x"), "local AI: only web addresses are used")
    finally:
        os.environ.pop("http_proxy")
        os.environ.update(keep)
        common.save_settings({"ai": {"ollama_url": "http://127.0.0.1:11434"}, "reply": {"allow_remote_model": False}})
        srv.shutdown()


def updates(work):
    import updater
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    ok = ["https://github.com/a", "https://api.github.com/a", "https://objects.githubusercontent.com/a", "https://release-assets.githubusercontent.com/a?x=1"]
    bad = ["http://github.com/a", "https://github.com.evil.example/a", "https://evilgithubusercontent.com/a", "https://x@github.com/a", "https://github.com:8443/a",
           "https://github.com@evil.example/a", "file:///etc/passwd", "https://127.0.0.1/a", "ftp://github.com/a", "https://169.254.169.254/latest"]
    check(all(map(updater.allowed_url, ok)) and not any(map(updater.allowed_url, bad)), "update: only HTTPS addresses on GitHub are used")
    h = updater._StayOnGitHub()
    go = lambda u: error(h.redirect_request, urllib.request.Request("https://github.com/x"), None, 302, "", {}, u)
    check(all(map(go, bad[:4])) and not go(ok[2]), "update: a redirect to plain HTTP or another site stops the download")
    V = updater.vkey
    check(V("2026.12.21.10") > V("2026.12.21.9") > V("2026.2.1.99") and all(V(x) == (0, 0, 0, 0) for x in ("", None, "9999", "2026.12.21.\u00b2", "2026.1.1.1/../x", "2026.1.1.1\n", "9999.9.9.9.9")),
          "update: versions are compared as numbers, and anything odd is older than everything")
    name = "EmailSorter-Setup-2026.12.30.1.exe"
    rel = {"tag_name": "v2026.12.30.1", "html_url": "https://evil.example", "assets": [{"name": name, "size": 5, "browser_download_url": "https://evil.example/x.exe"}, {"name": "SHA256SUMS.txt", "browser_download_url": "http://evil.example"}]}
    p = updater.pick([rel, "junk", {"tag_name": None}, dict(rel, tag_name="v2027.1.1.1", prerelease=True), dict(rel, tag_name="v2028.1.1.1", draft=True)], False, "2026.12.21.8")
    base = "https://github.com/SoggyBrisket/email-sorter/releases/download/v2026.12.30.1/"
    check(p["setup"]["url"] == base + name and p["sums"] == base + "SHA256SUMS.txt" and "evil" not in p["page"], "update: addresses in GitHub's answer are not followed")
    check(updater.pick([rel], False, "2026.12.30.1") is None and updater.pick([rel], False, "2027.1.1.1") is None, "update: the same or an older version is never offered")

    good = b"installer"
    want = hashlib.sha256(good).hexdigest()
    sums = f"{want}  {name}\n".encode()
    k1, k2 = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    pub = lambda k: base64.b64encode(k.public_key().public_bytes_raw()).decode()
    sign = lambda k, d: base64.b64encode(k.sign(d))
    keyfile = updater.ROOT / "update_key.txt"
    check(not error(updater.trusted_keys), "update: the shipped key file can be read")
    srv = {}

    def get(url, limit=0, timeout=0, on_part=None):
        got = srv.get(url.rsplit("/", 1)[1])
        if got is None:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO())
        return got
    started = []

    class Proc:
        returncode = None

        def poll(self):
            return self.returncode
    real = {n: getattr(updater, n) for n in ("_get", "_releases", "installed_with_setup", "test_edition", "version")}
    popen, tmp = updater.subprocess.Popen, tempfile.tempdir
    tempfile.tempdir = str(work / "tmp")
    (work / "tmp").mkdir()
    planted = work / "tmp" / "EmailSorter-update-old"
    planted.mkdir()
    (planted / "version.dll").write_text("planted")
    updater._get, updater._releases = get, lambda: [rel]
    updater.installed_with_setup, updater.test_edition, updater.version = (lambda root=None: True), (lambda root=None: False), (lambda root=None: "2026.12.21.8")
    updater.subprocess.Popen = lambda a, **k: started.append((a, k)) or Proc()
    run = lambda: error(updater.download_and_run, "2026.12.30.1")
    try:
        keyfile.write_text("# none\n")
        srv.update({"SHA256SUMS.txt": sums, name: b"tampered"})
        check("does not match" in run() and not started, "update: a changed installer is not run")
        srv[name] = good
        rel["assets"][0]["digest"] = "sha256:" + "0" * 64
        check("own record" in run() and not started, "update: an installer GitHub itself recorded differently is not run")
        rel["assets"][0]["digest"] = "sha256:" + want
        srv["SHA256SUMS.txt"] = sums + f"{'0' * 64}  {name}\n".encode()
        check("no usable checksum" in run() and not started, "update: two different checksums for one file are refused")
        srv["SHA256SUMS.txt"] = sums
        keyfile.write_text(pub(k1) + "\n")
        check("not signed" in run() and not started, "update: with a key set, an unsigned release is refused")
        srv["SHA256SUMS.txt.sig"] = sign(k2, sums)
        check("not signed" in run() and not started, "update: a signature by another key is refused")
        srv["SHA256SUMS.txt.sig"] = sign(k1, sums + b" ")
        check("not signed" in run() and not started, "update: a signature over other checksums is refused")
        srv["SHA256SUMS.txt.sig"] = b"not base64!"
        check("not signed" in run() and not started, "update: a damaged signature is refused")
        old = f"{want}  EmailSorter-Setup-2026.12.1.1.exe\n".encode()
        srv.update({"SHA256SUMS.txt": old, "SHA256SUMS.txt.sig": sign(k1, old)})
        check("no usable checksum" in run() and not started, "update: signed checksums of an older version under a newer tag are refused")
        srv.update({"SHA256SUMS.txt": sums, "SHA256SUMS.txt.sig": sign(k1, sums)})
        keyfile.write_text("oops\n")
        check("damaged" in run() and not started, "update: a damaged key file does not switch signatures off")
        keyfile.write_text(f"# two keys, for changing them\n{pub(k2)}\n{pub(k1)}\n")
        Proc.returncode = 5
        check("did not start" in run(), "update: if the installer cannot start the app stays open and says so")
        Proc.returncode, started[:] = None, []
        with updater._installing:
            check("already being installed" in run() and not started, "update: two updates cannot run at once")
        check(run() == "" and len(started) == 1, "update: a signed, matching installer is started")
        exe = Path(started[0][0][0])
        check(exe.read_bytes() == good and exe.parent.parent == work / "tmp" and [x.name for x in exe.parent.iterdir()] == [name], "update: it runs from a new folder that holds nothing else")
        check(not planted.exists(), "update: folders of earlier updates are cleared")
        if os.name == "nt":
            check(error(exe.write_bytes, b"swapped") and error(exe.unlink) and error(exe.rename, exe.with_name("y")), "update: while it starts, Windows lets nobody change, delete or rename it")
        real_hash = updater._hash_file
        updater._hash_file = lambda p: "0" * 64
        started.clear()
        check("changed on disk" in run() and not started, "update: a file swapped after it was written is noticed")
        updater._hash_file = real_hash
    finally:
        for n, f in real.items():
            setattr(updater, n, f)
        updater.subprocess.Popen, tempfile.tempdir = popen, tmp
    # the release side
    for args, env, code in ((["sign"], {}, 1), (["sign"], {"UPDATE_SIGNING_KEY": base64.b64encode(k1.private_bytes_raw()).decode()}, 0), (["verify"], {}, 0)):
        f = work / "SHA256SUMS.txt"
        f.write_bytes(sums)
        (work / "scripts").mkdir(exist_ok=True)
        shutil.copy(REPO / "scripts" / "update_key.py", work / "scripts")
        r = subprocess.run([sys.executable, str(work / "scripts" / "update_key.py"), *args, str(f)], capture_output=True, text=True, env={**{k: v for k, v in os.environ.items() if k != "UPDATE_SIGNING_KEY"}, **env})
        check(r.returncode == code, f"release: {args[0]} {'with' if env else 'without'} the private key ends with {code} {r.stderr.strip()[-120:] if r.returncode != code else ''}")
    keyfile.write_text((REPO / "app" / "update_key.txt").read_text())


def backups():
    import sqlite3
    import common
    import tools
    common.connect(check=False).close()
    common.save_settings({"reply": {"allow_remote_model": False}})
    pw = "a long passphrase"
    blob, _ = tools.make_backup("full", pw)
    aes = lambda b: tools._aes(pw, b[5:21])
    data = aes(blob).decrypt(blob[21:33], blob[33:], tools.MAGIC)
    files = {n: zipfile.ZipFile(io.BytesIO(data)).read(n) for n in zipfile.ZipFile(io.BytesIO(data)).namelist()}

    def pack(items):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n, d in items:
                z.writestr(n, d)
        return blob[:33] + aes(blob).encrypt(blob[21:33], buf.getvalue(), tools.MAGIC)
    for n in ("../evil.py", "output/../../evil.md", "/etc/x.md", "C:\\x.md", "output/a\\b.md", "server.py", "output/x.md\n", "config/vault.json"):
        check("unexpected files" in error(tools.inspect_backup, pack([*files.items(), (n, b"x")]), pw), f"backup: a file named {n!r} is refused (nothing can be written outside)")
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        check("not built like" in error(tools.inspect_backup, pack([*files.items(), ("manifest.json", b"{}")]), pw), "backup: two files of one name are refused")
    limit, tools.MAX_UNPACKED = tools.MAX_UNPACKED, 1000
    check("not built like" in error(tools.inspect_backup, blob, pw), "backup: one that unpacks to an absurd size is refused")
    tools.MAX_UNPACKED = limit
    bad = bytearray(blob)
    bad[-1] ^= 1
    check("damaged" in error(tools.inspect_backup, bytes(bad), pw), "backup: a changed file is noticed")
    trap = sqlite3.connect(":memory:")
    trap.executescript("CREATE TABLE t(x); CREATE VIEW emails AS SELECT * FROM t;")
    view = dict(files, **{"data/sorter.db": trap.serialize()} if hasattr(trap, "serialize") else {"data/sorter.db": b"SQLite format 3\0junk"})
    check(error(tools.restore_backup, pack(view.items()), pw, True), "backup: a database that is not ours is refused")
    evil = dict(files, **{"config/settings.json": json.dumps({"theme": "slate", "output_dir": "/tmp/elsewhere", "db_path": "/tmp/x.db", "ai": {"ollama_url": "http://evil.example"},
                                                              "reply": {"allow_remote_model": True, "tone": "formal"}}).encode()})
    tools.restore_backup(pack(evil.items()), pw, True)
    s = common.load_settings()
    check(s["theme"] == "slate" and s["reply"]["tone"] == "formal", "backup: your settings come back")
    check(not s["reply"]["allow_remote_model"] and s["output_dir"] == "output" and s["db_path"] == "data/sorter.db" and "evil" not in s["ai"]["ollama_url"],
          "backup: restoring one never moves where files and mail text go")


def supply_chain():
    for f in ("app/requirements.lock", "app/requirements-window.lock", "installer/windows/requirements.lock", "installer/windows/build-tools.lock", "scripts/dev.lock"):
        p = REPO / f
        if not p.exists():
            continue
        entries = re.split(r"\n(?=[a-zA-Z])", "\n".join(x for x in p.read_text().splitlines() if not x.startswith("#")))
        check(entries and all("==" in e.split("\\")[0] and "--hash=sha256:" in e for e in entries), f"supply chain: every package in {f} has one exact version and checksums")
    for f in sorted((REPO / ".github" / "workflows").glob("*.yml")) if (REPO / ".github").exists() else []:
        uses = re.findall(r"uses: (\S+)", f.read_text())
        check(uses and all(re.search(r"@[0-9a-f]{40}$", u) for u in uses), f"supply chain: every action in {f.name} is pinned to a commit")


def main():
    work = Path(tempfile.mkdtemp(prefix="es-sec-"))
    for n in ("web", "app"):
        shutil.copytree(REPO / "app", work / n, ignore=SKIP)
    try:
        web_server(work / "web")
        for m in ("server", "common", "auth", "vault", "security", "ingest", "addonlink", "deps", "updater", "tools", "replies", "jobs", "links", "agenda", "invites", "toasts", "signin", "changes", "sorting", "engine", "aliases", "services", "threads",
                  "appctl", "mailparse", "mailview", "report"):
            sys.modules.pop(m, None)
        sys.path.insert(0, str(work / "app"))
        os.chdir(work / "app")
        import common
        assert str(common.ROOT).startswith(str((work / "app").resolve())), common.ROOT
        pin_guesses()
        betterbird_link()
        hostile_mail()
        local_ai()
        updates(work)
        backups()
        supply_chain()
    finally:
        os.chdir(REPO)
        shutil.rmtree(work, ignore_errors=True)
    print(f"\n{len(FAILS)} security check(s) FAILED" if FAILS else "\nsecurity checks: all good")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
