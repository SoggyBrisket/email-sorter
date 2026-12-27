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
        for name in ("challenge", "session", "link-ask", "link-done", "wait", "push"):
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

    # linking with a click (addonask.py)
    import addonask
    a, a2 = "a" * 64, "b" * 64
    promise = lambda x: hashlib.sha256(f"link|{x}".encode()).hexdigest()
    check("no HTTPS" in error(addonask.ask, promise(a), None) and "bad" in error(addonask.ask, "x", fp), "one-click link: not without HTTPS, and only with a proper promise")
    q = addonask.ask(promise(a), fp)
    check(addonask.pending() is None and "ended" in error(addonask.answer, q["id"], True), "one-click link: you are asked only once there are digits to compare")
    check(not addonask.show(q["id"], a2, fp)["ok"] and not addonask.show(q["id"], a, "cd" * 32)["ok"], "one-click link: another number than the promised one, or another certificate, is refused")
    check(addonask.show(q["id"], a, fp)["ok"] and addonask.pending()["digits"] == addonask.digits(a, q["sn"], fp) != addonask.digits(a, q["sn"], "cd" * 32), "one-click link: the digits depend on the certificate (a program in between shows others)")
    check("Too many" in error(addonask.ask, promise(a2), fp), "one-click link: an open question is not replaced")
    check(addonask.done(q["id"], a, fp) == {"state": "wait"}, "one-click link: no code before your answer")
    addonask.answer(q["id"], True)
    check(addonask.done(q["id"], a2, fp) == addonask.done(q["id"], a, "cd" * 32) == {"state": "gone"} and addonask.done(q["id"], a, fp) == {"state": "yes", "code": code}, "one-click link: after your yes only the one that asked gets the code")
    q = addonask.ask(promise(a2), fp)
    addonask.show(q["id"], a2, fp)
    addonask.answer(q["id"], False)
    check(addonask.done(q["id"], a2, fp) == {"state": "no"} and "Too many" in error(addonask.ask, promise(a), fp) and "ended" in error(addonask.answer, q["id"], True), "one-click link: after a no there is no code, no second answer and no new question for a while")
    addonask._quiet["until"] = 0.0
    q = addonask.ask(promise(a), fp)
    addonask.show(q["id"], a, fp)
    addonask.ASK["t0"] -= addonask.LIFE + 1
    check(addonask.pending() is None and "ended" in error(addonask.answer, q["id"], True) and addonask.done(q["id"], a, fp) == {"state": "gone"}, "one-click link: a question ends by itself")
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


def style_filter():
    """Styles in a mail must not load anything, however the address is written, and must not break out of the style sheet."""
    import html
    import mailview
    import outgoing
    web = "https://t.example/x.png"
    loads = {
        "image-set": f'background:image-set("{web}" 1x)', "vendor image-set": f'background:-webkit-image-set("{web}" 1x)', "mixed case": f'background:ImAgE-SeT("{web}" 1x)',
        "escape": rf"background:u\72l({web})", "long escape": rf"background:\000075\000072\00006C({web})", "escaped letter": rf"background:u\rl({web})", "mixed case escape": rf"background:U\52 L({web})",
        "double escape": rf"background:u\5c 72l({web})", "triple escape": rf"background:u\5c 5c 72l({web})", "twenty escapes": "background:u\\" + "5c " * 20 + f"72l({web})", "escaped backslash": rf"background:u\\72l({web})",
        "comment": f"background:u/**/rl({web})", "comment in a comment": f"background:u/*/**/rl({web})", "comment and escape": rf"background:u/**/\72 l({web})",
        "nested": f"background:uurl(x)rl({web})", "nested in image-set": f'background:image-set(image-set("{web}" 1x) 1x)', "control character": f"background:u\x01rl({web})",
        "never closed": f"background:url({web}", "quoted": f"background:url('{web}')", "semicolon in it": f"background:url({web};color:red)", "src": f'background:src("{web}")', "image": f'background:image("{web}")',
        "cross-fade": f'background:cross-fade("{web}", red)', "vendor cross-fade": f"background:-webkit-cross-fade(url({web}), red)", "element": "background:-moz-element(#x)", "variable": f'--a:image-set("{web}" 1x);background:var(--a)',
        "expression": "width:expression(alert(1))", "behavior": "behavior:url(x.htc)", "binding": "-moz-binding:url(x)", "old filter": f"filter:progid:DXImageTransform.Microsoft.AlphaImageLoader(src='{web}')",
    }

    def plain(css):   # as a careless mail program may read it: no comments, escapes undone again and again
        for _ in range(30):
            css = re.sub(r"\\([0-9a-fA-F]{1,6})\s?|\\(.)", lambda m: chr(int(m[1], 16)) if m[1] else m[2], re.sub(r"/\*.*?\*/", "", css, flags=re.S))
        return css.lower()
    danger = re.compile(r"t\.example|(url|src|image|image-set|cross-fade|element|expression)\s*\(|@import|@font-face|(?<!scroll-)behavior\s*:|-moz-binding")
    for how, css in loads.items():
        attr = f'<p style="color:red;{html.escape(css)}">x</p>'
        got = {"reader": mailview.sanitize_html(attr)[0], "reader with pictures on": mailview.sanitize_html(attr, allow_remote=True)[0], "reply": outgoing.clean(attr)[0], "write window": outgoing.clean(attr, hold=True)[0],
               "style sheet": mailview.sanitize_html(f"<style>p{{color:red;{css}}} b{{color:blue}}</style>")[0]}
        bad = [k for k, v in got.items() if danger.search(plain(html.unescape(v))) or "color:red" not in v]
        check(not bad, f"styles: {how}: nothing to load is left, the colour before it stays" + (f" (not in: {', '.join(bad)})" if bad else ""))
    sheet = lambda css: mailview.sanitize_html(f"<style>{css}</style>")[0]
    for how, css in {"import": f'@import "{web}";', "import with an escape": rf'@\69mport "{web}";', "import after <!--": f'<!-- @import "{web}";', "import, mixed case": f"@IMPORT '{web}' screen;",
                     "font": f'@font-face{{font-family:x;src:url({web})}}', "import in a media block": f'@media screen{{@import "{web}";}}'}.items():
        out = sheet(css + " b{color:blue}")
        check(not danger.search(plain(out)) and "color:blue" in out, f"styles: {how} is taken out, the rule after it stays")
    for how, css in {"address in the tag": "a{}</stylurl(x)e><form action=x><input>", "import in the tag": "a{}</sty@import;le><form action=x>", "comment in the tag": "a{}</sty/**/le><form action=x>",
                     "expression in the tag": "a{}</styexpression(le><form action=x>", "in a text": 'a{content:"</stylurl(x)e><form action=x>"}'}.items():
        out = sheet(css)
        check("<form" not in out and out.count("<") == 2 and out.startswith("<style>") and out.endswith("</style>"), f"styles: {how}: a style sheet cannot turn into other tags")
    check(mailview.sanitize_html("<style>a{color:red}")[0].count("</style>") <= 1 and "<b>" not in mailview.sanitize_html("<style>a{color:red}<b>x")[0], "styles: a style sheet that is never closed cannot either")
    keep = ("color:#1a2b3c;font:bold 14px/1.5 'Segoe UI',Arial,sans-serif;border:1px solid rgb(1,2,3)", "border-collapse:collapse;mso-table-lspace:0pt;width:100%!important;width:99px\\9",
            "background:linear-gradient(90deg,#fff 0%,rgba(0,0,0,.5) 100%);margin:0 auto;scroll-behavior:smooth", 'font-family:"\\5FAE\\8F6F\\96C5\\9ED1",sans-serif;background-image:none;width:calc(100% - 2px)')
    for css in keep:
        got = html.unescape(mailview.sanitize_html(f'<td style="{html.escape(css)}">x</td>')[0]), html.unescape(outgoing.clean(f'<table><tr><td style="{html.escape(css)}">x</td></tr></table>')[0])
        check(all(f'style="{css}"' in g for g in got), f"styles: stays as it is: {css[:50]}")
    normal = ('body,td>p{color:#333;font-family:Arial}\n@media only screen and (max-width:600px){.w{width:100%!important}.sm\\:w-1\\/2{width:50%}}\n'
              'a[href^="x;{y}"]:not(.b):hover{color:red}\nq:before{content:"\\201C"}\n.x{color:red')
    check(sheet(normal) == f"<style>{normal}</style>", "styles: a normal style sheet stays as it is")
    for font in ("@font-face{font-family:'X Y';font-weight:400;src:local('x'),url(https://t.example/a.woff2) format('woff2')}", "@font-face{font-weight:400;/*;*/src:url(x);font-style:normal}"):
        check([sheet(font + r) for r in (".b{color:red}", "\n.b{color:red}")] == [f"<style>{r}</style>" for r in (".b{color:red}", "\n.b{color:red}")]
              and sheet("@media screen{" + font + ".b{color:red}}.c{margin:0}") == "<style>@media screen{.b{color:red}}.c{margin:0}</style>", "styles: a web font goes as a whole, and the rule after it still works")
    check("a{color:red}" in sheet("<!-- a{color:red} -->"), "styles: the old <!-- --> around a style sheet does not cost the first rule")
    check(sheet("a{color:red;background:url(data:image/png;base64,AA==) no-repeat;margin:0}") == "<style>a{color:red;margin:0}</style>", "styles: only the declaration with the picture goes")
    for what, piece in {"rules": "a{color:red;margin:0}", "backslashes": "\\", "escapes": "\\5c ", "quotes": '"', "comments": "/**/", "open comments": "/*", "brackets": "(", "braces": "{", "addresses": "url(x);", "open addresses": "url(",
                        "tags": "<", "comment marks": "<!--", "spaces": "url ", "ends": "}"}.items():
        css = piece * (1_000_000 // len(piece))
        t = took(lambda c=css: mailview.sanitize_html(f"<style>{c}</style>"))
        check(t < 5, f"styles: 1 MB of {what} is read in {t:.1f} s")


def picture_flood():
    """One picture that a mail shows thousands of times must not fill the memory."""
    import mailview
    import outgoing
    import replies

    def mail(markup, pics, text=""):
        out = b"From: a@example.com\r\nTo: b@example.com\r\nSubject: x\r\nContent-Type: multipart/related; boundary=q\r\n\r\n"
        if text:
            out += b"--q\r\nContent-Type: text/plain\r\n\r\n" + text.encode() + b"\r\n"
        out += b"--q\r\nContent-Type: text/html\r\n\r\n" + markup.encode() + b"\r\n"
        for cid, data in pics.items():
            out += f"--q\r\nContent-Type: image/png\r\nContent-ID: <{cid}>\r\nContent-Transfer-Encoding: base64\r\n\r\n".encode() + base64.encodebytes(data) + b"\r\n"
        return out + b"--q--\r\n"
    row = {"from_addr": "a@example.com", "from_name": "", "folder": "inbox", "ts": 0, "subject": "x"}
    quote = lambda raw: outgoing.begin(row, raw, "reply", ["b@example.com"])["quote"]
    data_of = lambda page: [len(x) for x in re.findall(r'src="(data:image/png[^"]*)"', page)]
    flood = mail("<p>first</p>" + '<img src="cid:a">' * 300 + "<p>last</p>", {"a": os.urandom(1_400_000)})
    page = mailview.render_message(flood)["body_html"]
    check(0 < sum(data_of(page)) <= 30_000_000 and len(page) < 31_000_000 and page.count("<img") == 300 and "last" in page, f"pictures: 1.9 MB of mail with 300 references: {len(page) / 1e6:.0f} MB in the reader, the text is all there")
    q = quote(flood)
    check(len(q) < 31_000_000 and "last" in q, f"pictures: the same mail in a reply: {len(q) / 1e6:.0f} MB")
    check(page.startswith("<p") and "pictures are left out" in page[:300], "pictures: the reader says that pictures are missing")
    del page, q
    seen, real = [], mailview.render_message
    mailview.render_message = lambda *a, **k: seen.append(real(*a, **k)) or seen[-1]
    try:
        text = replies._plain_text(flood)
    finally:
        mailview.render_message = real
    check("first" in text and "last" in text and all(len(v["body_html"]) < 100_000 for v in seen), "pictures: the text for a drafted answer is made without any picture")
    tiny = mail('<img src="cid:a">' * 50_000, {"a": b"x" * 3000})
    page = mailview.render_message(tiny)["body_html"]
    check(sum(data_of(page)) <= 30_000_000 and len(page) < 40_000_000, "pictures: many references to a small picture have a limit too")
    pics = {f"p{i}": os.urandom(20_000) for i in range(40)}
    page = "".join(f'<td><img src="cid:{c}"></td>' for c in pics)
    letter = mail(f"<table><tr>{page}</tr></table>" + '<img src="cid:p0">' * 9, pics)
    for where, got in {"reader": mailview.render_message(letter)["body_html"], "reply": quote(letter)}.items():
        have = re.findall(r'src="data:image/png;base64,([^"]*)"', got)
        check([base64.b64decode(x) for x in have] == [*pics.values(), *[pics["p0"]] * 9], f"pictures: a newsletter with 40 pictures and a logo used 10 times is complete in the {where}")
    spacer = mailview.render_message(mail('<img src="cid:a">' * 400, {"a": b"x" * 60}))["body_html"]
    check(len(data_of(spacer)) == 400 and "left out" not in spacer, "pictures: a tiny spacer used 400 times is still complete")
    for what, big in {"links": "<a>" * 6_000_000, "quotes": '"' * 15_000_000, "addresses": "http://a " * 1_500_000}.items():
        for kind in ("html", "plain"):
            page = mailview.render_message(f"From: a@example.com\r\nContent-Type: text/{kind}\r\n\r\n".encode() + big.encode())["body_html"]
            check(1_000_000 < len(page) < 61_000_000, f"pictures: {len(big) / 1e6:.0f} MB of {what} as {kind} text: the page stays at {len(page) / 1e6:.0f} MB")


def sieve_commands(block):
    """The commands in a Sieve script, read the way a mail server reads it: comments and the inside of strings do not count."""
    text = re.sub(r'"(?:\\.|[^"\\])*"', '""', "\n".join(re.sub(r"^#.*", "", ln) for ln in re.split(r"[\r\n\x0b\x0c\x1c-\x1e\x85\u2028\u2029]", block)), flags=re.S)
    return re.findall(r"\b(require|if|elsif|else|fileinto|discard|redirect|stop|keep|reject|set|addflag)\b", text)


def filter_names():
    """Category and rule names can come from an AI that read a stranger's mail. They must stay names in the filters you paste."""
    import ai_classify
    import common
    import parse_folder
    import parse_proton
    import report
    import sorting
    breaks = ("\n", "\r", "\r\n", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x00", "\x85", "\u2028", "\u2029")
    bad = [f"News{b}discard;{b}#" for b in breaks] + ['Ne"ws\\', 'News";}\ndiscard;\n#', "News\n```\ndiscard;\n```sieve", "`News`", "```", "\n\n", "News\\\n"]
    any_break = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")
    check(not any(any_break.search(ai_classify.clean(n, "x")) for n in bad) and ai_classify.clean("\n", "Needs Review") == "Needs Review", "filters: a name from the AI has no line breaks")
    check(ai_classify.clean("Café & Söhne 東京", "x") == "Café & Söhne 東京", "filters: an ordinary name is kept as it is")
    want = ["require", "if", "fileinto"]
    blocks = ["\n".join(report.sieve_block(n, report.sieve_tests(["example.com"], ["a@example.com"], [n], [n]), report.safe_name("{category}-{subcategory}", n, n))) for n in bad]
    check(all(sieve_commands(b[len("```sieve\n"):-len("\n```\n")]) == want for b in blocks), "filters: whatever the name, a block files mail and does nothing else")
    check(report.safe_name("{category}-{subcategory}", "News", "Tech") == "News-Tech" and report.sieve_str("a  b") == '"a  b"', "filters: ordinary names and folders are unchanged")

    keep, rules = common.load_settings(), sorting.user_rules()
    conn = common.connect(check=False)
    try:   # names as an older version stored them, straight in the database and in the rules file
        profiles = [{"id": k, "name": f"Box\n```\n{k}", "kind": k, "source": "", "addresses": ["me@example.net"]} for k in ("proton", "gmail", "imap")]
        common.save_settings({"profiles": profiles})
        sorting.save_user_rules([{"id": f"r{i}", "name": n, "category": n, "subcategory": n, "match": {"subject_contains": [f"s{i}", n]}} for i, n in enumerate(bad)])
        for pid in ("proton", "gmail", "imap"):
            for i, n in enumerate(bad):
                for j in range(6):
                    raw = f"From: x@shop{i}.example.com\r\nTo: alias{i}@example.net\r\nSubject: s\r\n\r\nx".encode()
                    row = parse_folder.row_from(raw, f"{pid}:n{i}-{j}", pid, "x", None, len(raw), "x.eml", "inbox")
                    conn.execute(parse_proton.INSERT, row)
                conn.execute("UPDATE emails SET category=?, subcategory=?, source='ai', confidence=0.9, alias=? WHERE uid LIKE ?", (n, n, f"alias{i}@example.net", f"{pid}:n{i}-%"))
        conn.commit()
        report._run(["proton", "gmail", "imap"])
        out = {f.name: f.read_bytes().decode().replace(os.linesep, "\n") for f in common.output_dir().iterdir() if f.suffix in (".md", ".xml")}
        found = 0
        for name in ("FILTERS-proton.md", "ALIASES-proton.md"):
            lines = out[name].split("\n")
            fences = [i for i, ln in enumerate(lines) if ln.startswith("```")]
            pairs = list(zip(fences[::2], fences[1::2]))
            ok = len(fences) % 2 == 0 and all(lines[a] == "```sieve" and lines[b] == "```" for a, b in pairs)
            check(ok and pairs and all(sieve_commands("\n".join(lines[a + 1:b])) == want for a, b in pairs), f"filters: every block in {name} holds one if and one fileinto, also for names stored by an older version")
            outside = [ln for i, ln in enumerate(lines) if not any(a <= i <= b for a, b in pairs)]
            check(not any(ln.strip().startswith(("discard", "#discard")) for ln in outside), f"filters: no name starts a line of its own in {name}")
            found += len(pairs)
        check(found >= 2 * len(bad), "filters: rules, senders and aliases all got their block")
        check(not any(any_break.search(re.sub(r"[\n\t]" if n.endswith(".xml") else r"\n", "", t)) or re.search(r"^(discard|```$)", t, re.M) for n, t in out.items() if not n.startswith(("FILTERS-proton", "ALIASES-proton"))), "filters: the other reports keep each name on its line too")
        import xml.etree.ElementTree as ET
        xml = out["gmail-filters-gmail.xml"]
        check(not error(ET.fromstring, xml) and len(ET.fromstring(xml).findall("{http://www.w3.org/2005/Atom}entry")) >= len(bad), "filters: the Gmail file can still be read")
    finally:
        conn.execute("DELETE FROM emails WHERE uid LIKE '%:n%'")
        conn.commit()
        conn.close()
        common.save_settings({"profiles": keep["profiles"]})
        sorting.save_user_rules(rules)


def sorting_ai():
    """The AI sort step asks for the same permission as replies before mail data goes to another computer."""
    import ai_classify
    import common
    import parse_folder
    import parse_proton
    seen = []

    class Ollama(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(self.rfile.read(int(self.headers["Content-Length"])))
            data = json.dumps({"response": '[{"id": 0, "category": "Test", "subcategory": "Ok", "confidence": 1}]'}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), Ollama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    keep, asked = common.load_settings(), common.open_ollama
    env = {k: os.environ.pop(k) for k in list(os.environ) if "proxy" in k.lower()}
    remote, local = f"http://127.0.0.2:{srv.server_port}", f"http://127.0.0.1:{srv.server_port}"

    def to_server(req, timeout):   # 127.0.0.2 counts as not local. macOS does not answer there, so the request is led to the test server
        req.full_url = req.full_url.replace("127.0.0.2", "127.0.0.1")
        return asked(req, timeout)
    ai_classify.open_ollama = to_server
    conn = common.connect(check=False)

    def use(url, allow):
        common.save_settings({"ai": {"provider": "ollama", "ollama_url": url}, "reply": {"allow_remote_model": allow}})
        seen.clear()
        return common.load_settings()["ai"]
    try:
        raw = b"From: x@unknown.example.com\r\nSubject: private words\r\n\r\nx"
        conn.execute(parse_proton.INSERT, parse_folder.row_from(raw, "sortai:1", "sortai", "x", None, len(raw), "x.eml", "inbox"))
        conn.commit()
        cfg = use(remote, False)
        said = error(ai_classify.ask_ollama, cfg, "private words")
        check(not seen and "not local" in said and "Settings > Writing mail" in said, "AI sort: an address on another computer is refused, and nothing is sent")
        check("not local" in error(ai_classify.run, "sortai") and not seen, "AI sort: the whole step stops with that message")
        t = ai_classify.test_connection()
        check(not t["ok"] and "Settings > Writing mail" in t["message"] and not seen, "AI sort: the connection test is refused too")
        ask = ai_classify.make_asker(use(remote, True), lambda m: None)
        check(ai_classify.test_connection()["ok"] and len(seen) == 1, "AI sort: it works once you allow it")
        use(remote, False)
        check("not local" in error(ask, "private words") and not seen, "AI sort: switching it off also stops a job that is running")
        use(local, False)
        conn.execute("UPDATE emails SET category=NULL, ai_checked=0 WHERE account='sortai'")
        conn.commit()
        ai_classify.run("sortai")
        check(len(seen) == 1 and b"private words" in seen[0] and conn.execute("SELECT category FROM emails WHERE uid='sortai:1'").fetchone()[0] == "Test", "AI sort: an address on this computer works as before")
    finally:
        ai_classify.open_ollama = asked
        os.environ.update(env)
        conn.execute("DELETE FROM emails WHERE account='sortai'")
        conn.commit()
        conn.close()
        common.save_settings({"ai": {k: keep["ai"][k] for k in ("provider", "ollama_url")}, "reply": {"allow_remote_model": keep["reply"]["allow_remote_model"]}})
        srv.shutdown()


def sieve_hits(block, mail):
    """Would this Sieve block move the mail? Reads the few commands the app writes, the way RFC 5228 describes them."""
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|:?\w+|[\[\](){},;]', "\n".join(ln for ln in block.split("\n") if not ln.startswith(("#", "```"))), flags=re.S)
    pos = tokens.index("if") + 1

    def take():
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def strings():
        first = take()
        if first != "[":
            return [re.sub(r"\\(.)", r"\1", first[1:-1])]
        out = []
        while tokens[pos] != "]":
            if tokens[pos] == ",":
                take()
            out += strings()
        take()
        return out

    def low(s):   # Sieve ignores case for A to Z only
        return re.sub("[A-Z]", lambda m: m[0].lower(), s)

    def glob(pattern):
        return "".join({"*": ".*", "?": "."}.get(p, re.escape(p[-1])) for p in re.findall(r"\\.|.", pattern, re.S))

    def test():
        what = take()
        if what == "not":
            return not test()
        if what in ("allof", "anyof"):
            take()
            results = [test()]
            while take() == ",":
                results.append(test())
            return (all if what == "allof" else any)(results)
        tags = []
        while tokens[pos].startswith(":"):
            tags.append(take())
        header, words = strings()[0], [low(w) for w in strings()]
        value = low({"from": mail["from"], "subject": mail["subject"], "list-id": mail["list_id"]}[header])
        if what == "address" and ":domain" in tags:
            value = value.rpartition("@")[2]
        if ":contains" in tags:
            return any(w in value for w in words)
        if ":matches" in tags:
            return any(re.fullmatch(glob(w), value, re.S) for w in words)
        return value in words
    return test()


def gmail_hits(query, mail):
    """Would this Gmail search find the mail? Gmail compares whole words and passes over punctuation."""
    def words(s):
        return " " + " ".join(re.findall(r"\w+", s.lower())) + " "

    def part(field, inner):
        return any(words(term) in words(mail[field]) for term in inner.split(" OR "))
    rest, ok = query, True
    for m in re.finditer(r'(-?)(from|subject):\(((?:"[^"]*"|[^()"])*)\)|(-?)\((list:[^()]*)\)', query):
        minus = m[1] or m[4]
        hit = part(m[2], m[3]) if m[2] else part("list_id", m[5].replace("list:", ""))
        ok = ok and hit != bool(minus)
        rest = rest.replace(m[0], "", 1)
    assert not rest.strip(), f"not understood: {rest}"
    return ok


def own_rule_filters():
    """A filter made from one of your own rules has to catch the same mail as the rule does in the app. If that can't be written, there is no filter but a note."""
    import common
    import engine
    import report
    import sorting
    senders = ("a@shop.example.com", "a@mail.shop.example.com", "xa@shop.example.com", "a@notshop.example.com", "a@other.example.com", "news@other.example.com", "a.newsroom@other.example.com")
    subjects = ("Your invoice 12", "INVOICES for May", "invoice refund", "Refund", "Hello", 'A "big" sale', "Für dich", "FÜR DICH", "für dich", "50% off", "")
    mails = [{"from": f, "subject": s, "list_id": n} for f in senders for s in subjects for n in ("", "Deals <deals.example.com>")]
    shop, inv = {"domain_is": ["shop.example.com"]}, {"subject_contains": ["invoice"]}
    # name: (rule, has a Proton filter, has a Gmail filter)
    cases = {
        "one-domain": ({"match": shop}, 1, 1),
        "one-subject": ({"match": inv}, 1, 1),
        "domain-and-subject": ({"match": {**shop, **inv}}, 1, 1),
        "all-four": ({"match": {**shop, **inv, "from_contains": ["a@shop.example.com"], "list_id_contains": ["deals.example.com"]}}, 1, 1),
        "several-values": ({"match": {"domain_is": ["shop.example.com", "other.example.com"], "subject_contains": ["invoice", "refund"]}}, 1, 1),
        "whole-address": ({"match": {"from_contains": ["a@shop.example.com"], **inv}}, 1, 1),
        "part-of-address": ({"match": {"from_contains": ["news"]}}, 1, 0),
        "part-of-address-and-subject": ({"match": {"from_contains": ["news"], **inv}}, 1, 0),
        "address-from-at": ({"match": {"from_contains": ["@shop.example.com"]}}, 1, 0),
        "not-the-refunds": ({"match": shop, "exclude": {"subject_contains": ["refund"]}}, 1, 0),
        "not-one-address": ({"match": {"domain_is": ["other.example.com"]}, "exclude": {"from_contains": ["news@other.example.com"]}}, 1, 1),
        "not-one-domain": ({"match": inv, "exclude": shop}, 1, 1),
        "not-both-together": ({"match": {"domain_is": ["example.com"]}, "exclude": {**shop, **inv}}, 1, 0),
        "plain-text-values": ({"match": {"domain_is": "shop.example.com", "subject_contains": "invoice"}}, 1, 1),
        "capitals": ({"match": {"domain_is": ["Shop.Example.COM"], "subject_contains": ["INVOICE"]}}, 1, 1),
        "accents": ({"match": {"subject_contains": ["für"]}}, 1, 1),
        "not-accents": ({"match": {"domain_is": ["example.com"]}, "exclude": {"subject_contains": ["für"]}}, 0, 0),
        "quotes": ({"match": {"subject_contains": ['"big"']}}, 1, 1),
        "star-domain": ({"match": {"domain_is": ["*"], **inv}}, 1, 0),
        "star-subject": ({"match": {"subject_contains": ["*"]}}, 1, 0),
        "text-that-ends-the-search": ({"match": {"from_contains": ["x@example.net) OR (a@other.example.com"]}}, 1, 0),
        "body-too": ({"match": {**shop, "body_contains": ["hello"]}}, 0, 0),
        "not-body": ({"match": shop, "exclude": {"body_contains": ["hello"]}}, 0, 0),
        "not-body-and-subject": ({"match": shop, "exclude": {**inv, "has_attachment": True}}, 0, 0),
        "empty-value": ({"match": {**shop, "subject_contains": [""]}}, 0, 0),
        "line-break": ({"match": {"subject_contains": ["your\ninvoice"]}}, 0, 0),
        "no-conditions": ({"match": {}, "exclude": inv}, 0, 0),
    }
    keep, rules = common.load_settings(), sorting.user_rules()
    try:
        common.save_settings({"profiles": [{"id": f"my-{k}", "name": k, "kind": k, "source": "", "addresses": ["me@example.net"]} for k in ("proton", "gmail")]})
        sorting.save_user_rules([{"id": n, "name": n, "category": "Cat", "subcategory": n, **r} for n, (r, _, _) in cases.items()]
                                + [{"id": "kind-only", "name": "kind-only", "category": "Cat", "subcategory": "k", "match": shop, "accounts": ["proton", "gmail"]},
                                   {"id": "elsewhere", "name": "elsewhere", "category": "Cat", "subcategory": "e", "match": {"has_attachment": True}, "accounts": ["another"]},
                                   {"id": "off", "name": "off", "category": "Cat", "subcategory": "o", "match": {"has_attachment": True}, "enabled": False}])
        report._run(["my-proton", "my-gmail"])
        out = {k: (common.output_dir() / f"FILTERS-my-{k}.md").read_text(encoding="utf-8") for k in ("proton", "gmail")}
    finally:
        common.save_settings({"profiles": keep["profiles"]})
        sorting.save_user_rules(rules)

    def row(m):
        return engine.prepare({"id": 1, "account": "my", "from_addr": m["from"], "from_name": "", "from_domain": m["from"].rpartition("@")[2], "subject": m["subject"], "snippet": "", "list_id": m["list_id"],
                               "labels": "", "folder": "inbox", "auth": "none", **dict.fromkeys(engine.FLAG_KEYS.values(), 0)})
    prepared = [(m, row(m)) for m in mails]
    for k, box in enumerate(("proton", "gmail")):
        found = dict(re.findall(r"^### (\S+)\n\n```sieve\n(.*?)\n```$" if box == "proton" else r"^### (\S+)\n+From your own rules\.\n\nSearch: `+ ?(.*?) ?`+$", out[box], flags=re.S | re.M))
        for n, (raw, *has) in cases.items():
            noted = re.search(rf"^- \*\*{n}\*\*: ", out[box], re.M)
            if not has[k]:
                check(n not in found and noted, f"rule filters: {box}, {n}: no filter, and a note says so")
                continue
            if n not in found:
                check(False, f"rule filters: {box}, {n}: there is a filter")
                continue
            rule, hits = engine.Rule(raw, "user"), sieve_hits if box == "proton" else gmail_hits
            more = [m for m, e in prepared if hits(found[n], m) and not rule.hits(e)]
            less = [m for m, e in prepared if not hits(found[n], m) and rule.hits(e) and not (box == "gmail" and ("INVOICES" in m["subject"] or m["from"].startswith("xa@")))]   # Gmail finds whole words only
            check(not more and not less and not noted, f"rule filters: {box}, {n}: the same mail as in the app" + (f" ({len(more)} too many, {len(less)} missed)" if more or less else ""))
        check("kind-only" in found, f"rule filters: {box}, a rule for all {box} accounts has its filter")
        check(not re.search("elsewhere|\\boff\\b", out[box]), f"rule filters: {box}, rules for another profile and rules that are off are not mentioned")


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


STORE = r'''
import atexit, base64, errno, json, os, sys
sys.path.insert(0, os.getcwd())
import common, ingest, security, vault
vault.KDF["n"] = 2 ** 10   # quick, for tests only
ingest.signin.offer = lambda mails: None
atexit.register(lambda: vault.unlocked() and security.lock())   # leaves no working copy behind
PIN, MAILS = "correct horse", 4


def raw(i):
    return f"From: Dana <dana@example.com>\r\nTo: me@example.com\r\nMessage-ID: <m{i}@example.com>\r\nSubject: secret {i}\r\n\r\nbody {i}\r\n".encode()


def push(*ids):
    return ingest.push("p", [{"id": f"m{i}@example.com", "raw": base64.b64encode(raw(i)).decode(), "folder_type": "inbox"} for i in ids])


def fill():
    common.save_settings({"theme": "slate", "profiles": [{"id": "p", "name": "P", "kind": "imap", "source": "", "addresses": ["me@example.com"]}]})
    common.write_output("r.md", "my report")
    push(*range(MAILS))


def counts():
    conn = common.connect()
    try:
        return conn.execute("SELECT COUNT(*) FROM emails").fetchone()[0]
    finally:
        conn.close()


def look(mails=MAILS):
    """'' when everything can be read, else what is wrong."""
    import server
    try:
        if vault.enabled() and not vault.unlocked():
            security.unlock(PIN)
        conn = common.connect()
        rows = conn.execute("SELECT account, src, off, len, subject FROM emails").fetchall()
        conn.close()
        if len(rows) != mails:
            return f"{len(rows)} mails instead of {mails}"
        for r in rows:
            if not server.read_raw(r).endswith(b"body " + r["subject"].split()[1].encode() + b"\r\n"):
                return "another mail"
        if common.load_settings()["theme"] != "slate":
            return "the settings are gone"
        if common.read_output("r.md") != "my report":
            return "the report is gone"
        left = [p.name for d in ("data", "config", "output") for p in (common.ROOT / d).rglob("*") if p.is_file()
                and (p.name.endswith((".eml", "r.md")) or p.name in ("settings.json", "sorter.db") if vault.enabled() else ".enc" in p.name)]
        return "left behind: " + ", ".join(left) if left else ""
    except Exception as e:
        return f"{type(e).__name__}: {e}"


def stop_at(n, kill, note=lambda s: None):
    """The n-th time something is written, moved or destroyed, the disk is full (or the process ends)."""
    seen = {"n": 0}

    def hook(mod, name, half=False):
        real = getattr(mod, name)

        def run(*a, **k):
            seen["n"] += 1
            if seen["n"] == n:
                if half:
                    a[1].write(b"half")
                if kill:
                    os._exit(77)
                raise OSError(errno.ENOSPC, "disk full")
            return real(*a, **k)
        setattr(mod, name, run)
        return lambda: setattr(mod, name, real)
    undo = [hook(os, "replace"), hook(vault, "encrypt_stream", True), hook(vault, "decrypt_stream", True), hook(vault, "remove_vault_file") if hasattr(vault, "remove_vault_file") else hook(vault, "retire")]
    if kill:
        undo.append(hook(vault, "shred"))
    return seen, lambda: [u() for u in undo]
'''


class Store:
    """A copy of the app in which one piece of code after another runs, each in its own process, as after a restart."""

    def __init__(self, folder):
        self.app = folder
        shutil.copytree(REPO / "app", folder, ignore=SKIP)
        (folder / "store.py").write_text(STORE)

    def run(self, code):
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, '.')\nfrom store import *\n" + code], cwd=self.app, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.splitlines()[-1] if r.returncode == 0 and r.stdout else r.stderr.strip()[-300:]

    def reset(self, saved=None):
        for d in ("data", "config", "output"):
            shutil.rmtree(self.app / d, ignore_errors=True)
            if ((saved or REPO / "app") / d).exists() and (saved or d == "config"):
                shutil.copytree((saved or REPO / "app") / d, self.app / d)

    def save(self, to):
        for d in ("data", "config", "output"):
            shutil.copytree(self.app / d, to / d)
        return to


def storage(work):
    import glob
    before = set(glob.glob("/dev/shm/emailsorter-*"))
    s = Store(work / "store")
    s.run("fill()")
    plain = s.save(work / "plain")
    code, out = s.run("security.enable(PIN); security.lock(); print(look())")
    check(out == "", "PIN: after setting it every mail, setting and report can be read, and nothing plain is left " + out)
    locked = s.save(work / "locked")

    # a disk that is full, one step later each time
    for what, start, do in (("saving and locking", locked, "security.unlock(PIN); common.kv_set('x', 1); H; common.save_settings({'x': 1}); security.checkpoint(True); common.save_settings({'x': 2}); security.lock()"),
                            ("setting the PIN", plain, "H; security.enable(PIN)"), ("removing the PIN", locked, "security.unlock(PIN); H; security.disable(PIN)")):
        for kill in (False, True):
            wrong, n = [], 0
            while n < 200:
                n += 1
                s.reset(start)
                steps = [f"try: {x.strip()}\nexcept Exception: pass" for x in do.split(";")]
                code, out = s.run("\n".join(steps).replace("H", f"seen, undo = stop_at({n}, {kill})") + "\nundo()\nprint(seen['n'])\n"
                                  + ("" if kill else "if vault.unlocked(): security.lock()\n"))
                if code == 0 and out.isdigit() and int(out) < n:
                    break
                r = s.run("print(look())")[1]
                if r:
                    wrong.append(f"step {n}: {r}")
                if kill:
                    n += 4   # a few places are enough here
            check(not wrong and n > 5, f"storage: {what} {'killed' if kill else 'with a full disk'} at any step loses nothing ({n} steps) " + "; ".join(wrong[:3]))

    s.reset(locked)
    out = s.run("security.unlock(PIN); push(8); pass\n"
                "def full(*a, **k): raise OSError(28, 'No space left on device')\nvault.encrypt_file = full\n"
                "import auth\nauth.new_session(); ingest.ISESSIONS['x'] = {}\n"
                "try: auth.lock_now()\nexcept Exception: pass\n"
                "print(not vault.unlocked() and not security.STATE['dir'] and not auth.SESSIONS and not ingest.ISESSIONS)")[1]
    check(out == "True", "locking: also when the last save fails it is locked, and nobody is signed in " + out)
    out = s.run("print(getattr(security, 'lost', lambda: '')()); security.unlock(PIN)")[1]
    check("are lost" in out and s.run("print(security.lost() if hasattr(security, 'lost') else 'x')")[1] == "", "locking: the PIN screen can say that changes were lost, also after a restart, until the next unlock " + out)
    s.run("security.unlock(PIN)\ndef full(*a, **k): raise OSError(28, 'No space left on device')\nvault.encrypt_file = full; common.kv_set('y', 1); security.lock()")
    out = s.run("import server\nclass Req:\n    _port = lambda s: 1\n    _session_ok = lambda s: False\nprint(server.auth_route('GET', 'auth/status', {}, Req()).get('lost'))")[1]
    check("are lost" in out and "st.lost" in (s.app / "web" / "app.js").read_text(encoding="utf-8"), "locking: and it does say so " + out)
    code, out = s.run("import server, time\nsecurity.unlock(PIN); push(8)\ndef full(*a, **k): raise OSError(28, 'No space left on device')\n"
                      "vault.encrypt_file = full; server.shutdown(75); time.sleep(20); print('still running')")
    check(code == 75 and not list((s.app / "data").glob("run.json")), "quitting: the app ends cleanly when the last save fails " + out)
    out = s.run("security.unlock(PIN); security.checkpoint(True); security.checkpoint(True); security.lock(); print(look())")[1]
    check(out == "", "locking: what was saved before is all there " + out)

    prev = "(common.ROOT / 'data' / 'sorter.db.enc.prev')"
    for what, code in (("missing", "security.BLOB.unlink(missing_ok=True)"), ("damaged", "security.BLOB.write_bytes(security.BLOB.read_bytes()[:-9] + b'123456789')")):
        s.reset(locked)
        s.run(f"import shutil; security.unlock(PIN); security.checkpoint(True); security.lock(); {code}")
        out = s.run(f"r = look(); security.checkpoint(True); print(r or ('' if vault.opens({prev}, 'db') else 'the good .prev was replaced')); security.lock()")[1]
        check(out == "", f"storage: with sorter.db.enc {what} the copy before it is used, and stays until there is a new good one " + out)
        out = s.run(f"{code}; {prev}.unlink(missing_ok=True); print(look())")[1]
        check("is missing or damaged" in out, f"storage: with both copies {what} or gone the app says so and does not start empty")
    s.reset(locked)
    out = s.run("security.unlock(PIN); [p.unlink() for p in security.Path(security.STATE['dir']).iterdir()]\ntry: counts()\nexcept Exception as e: print(type(e).__name__)\n"
                "try: security.checkpoint(True)\nexcept OSError: pass\nsecurity.lock(); print('deleted by another program' in security.lost(), look())")[1]
    check(out.strip() == "True", "storage: when the open copy is deleted by another program, no empty one takes its place " + out)
    s.reset()
    out = s.run("fill(); security.enable(PIN); security.lock(); (common.CONFIG_DIR / 'settings.json.enc').write_bytes(b'x'); security.unlock(PIN)\n"
                "try: print(common.load_settings()['theme'])\nexcept Exception as e: print(type(e).__name__)")[1]
    check(out == "Corrupt", "storage: damaged settings without a .bak are an error, not the defaults")
    s.reset()
    out = s.run("vault.create(PIN); vault.lock(); security.unlock(PIN); push; print(counts()); security.lock()")[1]
    check(out == "0" and s.run("security.unlock(PIN); print(counts())")[1] == "0", "storage: a new vault without a database still opens " + out)

    s.reset(plain)
    busy = "def busy(*a, **k): raise PermissionError(13, 'Permission denied')\nreal, got = vault.write_file, []\n"
    out = s.run(busy + "vault.write_file = busy\ntry: security.enable(PIN)\nexcept RuntimeError as e: got.append('nothing is lost' in str(e))\nvault.write_file = real; print(*got, vault.enabled(), counts())")[1]
    check(out.split() == ["True", "False", "4"], "PIN: a file in use while setting it is said in words, not taken for a wrong PIN " + out)
    s.reset(locked)
    out = s.run(busy + "security.unlock(PIN); vault.write_file = busy\ntry: security.disable(PIN)\nexcept RuntimeError as e: got.append('nothing is lost' in str(e))\n"
                "vault.write_file = real\ntry: security.disable('wrong pin here')\nexcept Exception as e: got.append(type(e).__name__)\nprint(*got, look())")[1]
    check(out.split() == ["True", "BadPin"], "PIN: nor while removing it, and a wrong PIN is still called that " + out)
    s.reset(plain)
    out = s.run("import threading\nts = [threading.Thread(target=lambda i=i: [common.save_settings({'x': {f'{i}-{n}': 1}}) for n in range(15)]) for i in range(4)]\n"
                "[t.start() for t in ts]; [t.join() for t in ts]; print(len(common.load_settings()['x']))")[1]
    check(out == "60", "settings: saved from several places at once, every change is kept " + out)

    # mail that arrives while the PIN is removed
    s.reset(locked)
    out = s.run("import threading, time\nsecurity.unlock(PIN); got = []\nt = threading.Thread(target=lambda: got.append(push(9)))\n"
                "at = [0]\nreal = vault.decrypt_stream\ndef slow(*a):\n    if not at[0]: at[0] = 1; t.start(); time.sleep(.5)\n    return real(*a)\n"
                "vault.decrypt_stream = slow; security.disable(PIN); vault.decrypt_stream = real; t.join(20); print(got and got[0]['new'], look(5))")[1]
    check(out.strip() == "1", "PIN: a mail pushed while the PIN is removed is there afterwards and can be read " + out)
    s.reset(locked)
    out = s.run("import threading, time\nsecurity.unlock(PIN); got = []\nreal = security.store_eml\n"
                "def slow(*a): time.sleep(.5); return real(*a)\nsecurity.store_eml = slow\n"
                "t = threading.Thread(target=lambda: got.append(push(9))); t.start(); time.sleep(.1); security.disable(PIN); t.join(20); print(got and got[0]['new'], look(5))")[1]
    check(out.strip() == "1", "PIN: the same for a mail that was just being stored " + out)

    # a damaged mail file: one that the list uses stops the change, a stray one from an older version does not
    s.reset(locked)
    out = s.run("security.unlock(PIN); (common.ingest_dir('p') / 'stray.eml.enc').write_bytes(b'x'); security.disable(PIN)\n"
                "print(vault.enabled(), (common.ingest_dir('p') / 'stray.eml.enc').exists()); (common.ingest_dir('p') / 'stray.eml.enc').unlink()")[1]
    check(out == "False True" and s.run("print(look())")[1] == "", "PIN: a stray file that nobody can open does not keep you from removing the PIN, and is left alone " + out)
    s.reset(locked)
    out = s.run("security.unlock(PIN); next(common.ingest_dir('p').glob('*.enc')).write_bytes(b'x')\ntry: security.disable(PIN)\nexcept RuntimeError as e: print('is damaged' in str(e), vault.enabled(), vault.unlocked(), len(list(common.ingest_dir('p').glob('*.eml'))))")[1]
    check(out == "True True True 0", "PIN: with a damaged mail that is in the list the PIN stays, and no plain copies do " + out)

    # stored paths written another way
    for what, code in (("the app's folder was moved", "conn.execute(\"UPDATE emails SET src=replace(src, ?, '/old/place/app')\", (str(common.ROOT),))"),
                       ("Windows slashes", "conn.execute(\"UPDATE emails SET src='C:\\\\App\\\\Data\\\\Ingest\\\\p\\\\' || replace(replace(src, ?, ''), '/', '')\", (str(common.ingest_dir('p')),))")):
        s.reset(plain)
        out = s.run(f"conn = common.connect(); {code}; conn.commit(); conn.close(); security.enable(PIN); print(look())")[1]
        check(out == "", f"PIN: mail is still found when {what} " + out)
        out = s.run("security.unlock(PIN); security.disable(PIN); print(look())")[1]
        check(out == "", f"PIN: and after removing the PIN again ({what}) " + out)
    if os.name == "posix":
        s.reset(plain)
        out = s.run("os.symlink(common.ROOT, common.ROOT.parent / 'alias'); conn = common.connect(); conn.execute('UPDATE emails SET src=replace(src, ?, ?)', (str(common.ROOT), str(common.ROOT.parent / 'alias'))); "
                    "conn.commit(); conn.close(); security.enable(PIN); print(look())")[1]
        check(out == "", "PIN: mail is still found when its path goes through a link " + out)
    s.reset(plain)
    out = s.run("n = []; real = vault.encrypt_file\ndef enc(a, b, p, **k): n.append(p); return real(a, b, p, **k)\n"
                "push(*range(10, 60)); vault.encrypt_file = enc; security.enable(PIN); print(n.count('db'), look(54))")[1]
    check(re.match(r"[1-6]\b *$", out), "PIN: setting it does not save the whole database once for every mail " + out)

    s.reset(locked)
    out = s.run("security.unlock(PIN); push(9); security.lock()\nreal = os.replace\ndef no(*a): raise OSError(28, 'full')\nos.replace = no\ntry: vault.change_pin(PIN, 'battery staple')\nexcept OSError: pass\nos.replace = real; print(look(5))")[1]
    check(out == "", "PIN: a change that cannot be written leaves the old one working " + out)
    s.run("os.chmod(vault.VAULT_FILE, 0o644); vault.change_pin(PIN, 'battery staple')")
    check(os.name != "posix" or (s.app / "config" / "vault.json").stat().st_mode & 0o777 == 0o600, "PIN: after a change its file is private")

    # backup copies of the database
    s.reset(locked)
    watch = ("import tools, tempfile, pathlib, builtins\nsecurity.unlock(PIN)\nplaces, wiped = [], []\nreal, shred = tempfile.mkdtemp, vault.shred\n"
             "def mk(*a, **k): d = real(*a, **k); places.append(d); return d\n"
             "def sh(p): wiped.append(os.path.basename(str(p))); return shred(p)\ntempfile.mkdtemp, vault.shred = mk, sh\n"
             "ok = lambda f: bool(places) and {os.path.dirname(p) for p in places} == {security._base_dir()} and f in wiped and not any(map(os.path.exists, places))\n")
    out = s.run(watch + "b, _ = tools.make_backup('full', 'a long passphrase'); print(ok('sorter.db'))")[1]
    check(out == "True", "backup: with a PIN the copy is made next to the working copy and overwritten " + out)
    out = s.run(watch + "def no(*a, **k): raise OSError(28, 'full')\nz, tools.zipfile.ZipFile.write = tools.zipfile.ZipFile.write, no\ntry: tools.make_backup('full', 'a long passphrase')\nexcept OSError: pass\nprint(ok('sorter.db'))")[1]
    check(out == "True", "backup: also when it fails " + out)
    out = s.run(watch + "b, _ = tools.make_backup('full', 'a long passphrase'); del wiped[:], places[:]\nr = tools.restore_backup(b, 'a long passphrase', True); print(r['emails'], ok('in.db'), look())")[1]
    check(out.strip() == "4 True", "backup: the same when one is restored, and everything is back " + out)
    out = s.run(watch + "import agenda\ndef no(*a): raise OSError(28, 'full')\nagenda.restore = no\nb, _ = tools.make_backup('full', 'a long passphrase'); del wiped[:], places[:]\n"
                "try: tools.restore_backup(b, 'a long passphrase', True)\nexcept OSError: pass\nprint(ok('in.db'), look())")[1]
    check(out.strip() == "True", "backup: and when restoring fails half way " + out)
    out = s.run("import tools; security.unlock(PIN); real = tools.sqlite3.connect; seen = []\n"
                "d, f = tools._db_copy('full'); print(open(f, 'rb').read(20)[18]); tools._drop_dir(d)")[1]
    check(out == "1", "backup: SQLite writes no second copy (-wal) that it would delete without overwriting " + out)
    if hasattr(os, "statvfs"):
        out = s.run("import tempfile\nprint(getattr(security, '_base_dir')(1 << 60) == tempfile.gettempdir())")[1]
        check(out == "True", "backup: without enough memory-backed storage the normal temporary folder is used")
    s.reset(plain)
    out = s.run("import tools; b, _ = tools.make_backup('full', 'a long passphrase'); print(tools.restore_backup(b, 'a long passphrase', True)['emails'], look())")[1]
    check(out.strip() == "4", "backup: making and restoring one without a PIN still works " + out)
    for d in set(glob.glob("/dev/shm/emailsorter-*")) - before:   # killed between making the folder and writing anything into it
        try:
            os.rmdir(d)
        except OSError:
            pass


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


def release_checks(repo):
    if not (repo / ".github").exists():
        return

    def jobs(name):
        """{job name: its lines} without comments, empty lines and permissions."""
        text = (repo / ".github/workflows" / name).read_text(encoding="utf-8").split("\njobs:\n")[1]
        out, key = {}, ""
        for x in text.splitlines():
            if re.match(r"  [\w-]+:$", x):
                key = x.strip()[:-1]
                out[key] = []
            elif x.strip() and not x.strip().startswith("#"):
                out[key].append(x)
        return out

    def steps(lines):
        return lines[lines.index("    steps:"):] if "    steps:" in lines else []

    ci, rel = jobs("ci.yml"), jobs("release.yml")
    needs = re.findall(r"[\w-]+", next(x.split(":", 1)[1] for x in rel["publish"] if x.startswith("    needs:")))
    for j, lines in ci.items():
        check(j in rel and steps(rel[j]) == steps(lines), f"release: the job '{j}' has the same steps as in CI")
        check([x for x in lines if x.startswith("        python:")] == [x for x in rel.get(j, []) if x.startswith("        python:")], f"release: '{j}' uses the same Python versions as in CI")
        check(j in needs, f"release: publishing waits for '{j}'")
    check(not any("continue-on-error" in x or x.startswith("    if:") for j in ci for x in rel.get(j, [])), "release: no check can be skipped or fail unnoticed")
    check(not any(re.search(r":\s*write\b|write-all", x) for j in rel if j != "publish" for x in rel[j]), "release: only the publishing job may write")


def main():
    work = Path(tempfile.mkdtemp(prefix="es-sec-"))
    for n in ("web", "app"):
        shutil.copytree(REPO / "app", work / n, ignore=SKIP)
    try:
        web_server(work / "web")
        for m in ("server", "common", "auth", "vault", "security", "ingest", "addonask", "addonlink", "deps", "updater", "tools", "replies", "jobs", "links", "agenda", "invites", "toasts", "signin", "changes", "sorting", "engine", "aliases", "services", "threads",
                  "appctl", "mailparse", "mailview", "report", "ai_classify"):
            sys.modules.pop(m, None)
        sys.path.insert(0, str(work / "app"))
        os.chdir(work / "app")
        import common
        assert str(common.ROOT).startswith(str((work / "app").resolve())), common.ROOT
        pin_guesses()
        betterbird_link()
        hostile_mail()
        style_filter()
        picture_flood()
        filter_names()
        own_rule_filters()
        local_ai()
        sorting_ai()
        updates(work)
        backups()
        storage(work)
        supply_chain()
        release_checks(REPO)
    finally:
        os.chdir(REPO)
        shutil.rmtree(work, ignore_errors=True)
    print(f"\n{len(FAILS)} security check(s) FAILED" if FAILS else "\nsecurity checks: all good")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
