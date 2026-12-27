"""The window for sign-in codes and links: what it finds, what it leaves alone, what it warns about.   python scripts/test_signin.py

Every mail here is made up (example.* names, invented codes). Works on a copy of the app in a temporary folder; no window opens.
"""
import base64
import http.client
import shutil
import sys
import tempfile
import threading
import time
from email.utils import formatdate
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
FAILS = []


def check(cond, msg):
    print(("ok    " if cond else "FAIL  ") + msg, flush=True)
    if not cond:
        FAILS.append(msg)


# (subject, plain text, the code or "")
CODES = [
    ("Your verification code", "Hi,\n\nYour verification code is\n\n482913\n\nIt expires in 10 minutes.", "482913"),
    ("482913 is your Example code", "Enter it in the app.", "482913"),
    ("Sign in to Example", "Enter this code to sign in:\n123 456\nThis code expires in 5 minutes. Call 1-800-555-0100 for help.", "123 456"),
    ("Your one-time PIN", "Use the one-time PIN 7391 to finish. Ref 88213344.", "7391"),
    ("Example confirmation code: BCD-FGH", "Your confirmation code is below\nBCD-FGH", "BCD-FGH"),
    ("G-204817 is your Example verification code", "", "G-204817"),
    ("Your login code", "Your login code: K7M2QX\n(c) 2026 Example Inc, 100 Main Street, Springfield 94105", "K7M2QX"),
    ("Your code", "Security code\n4\n8\n2\n9\n1\n3\nDo not share it.", "482913"),
    ("Ihr Sicherheitscode", "Ihr Sicherheitscode lautet 557201.", "557201"),
    ("Votre code de vérification", "Votre code de vérification : 918273", "918273"),
    ("Tu código de verificación", "Tu código de verificación es 662190", "662190"),
    ("Your 2026 security code", "Your security code is 2026", ""),
    ("Weekend sale", "Use your discount code SAVE2024 at checkout. 20% off.", ""),
    ("Save today", "Your one-time code SAVE20X gets you 20% off at checkout", ""),
    ("Your order 48291334", "Order number 48291334 has shipped. Zip code 94105.", ""),
    ("Booking confirmed", "Your reservation at the hotel. Confirmation code: HMX4K29Q. Check-in 14:00.", ""),
    ("Your receipt", "Total 42.10. Visa ending in 4242. Authorization code 048213.", ""),
    ("Lunch?", "Are you free at 1230? My number is 555 0100.", ""),
    ("Turn on two-step verification", "Protect your account with a security code. Read 5 tips. Copyright 2026.", ""),
    ("Fix the error code", "We saw error code 50213 in the source code.", ""),
]
A = '<p>%s</p><table><tr><td><a href="%s">%s</a></td></tr></table><p><a href="https://shop.example.com/unsubscribe">Unsubscribe</a></p>'
# (subject, html, kind, site) or kind "" for no window
LINKS = [
    ("Confirm your email address", A % ("Thanks for signing up. Please confirm your email address.", "https://shop.example.com/verify?t=abc", "Confirm email"), "confirm", "shop.example.com"),
    ("Activate your account", A % ("Click the button to activate your account.", "https://shop.example.com/a/1", "<img alt='Activate account' src='x'>"), "confirm", "shop.example.com"),
    ("Welcome", A % ("To verify your email address, click", "https://shop.example.com/a/1", "here"), "confirm", "shop.example.com"),
    ("Your sign-in link", A % ("Here is your magic link. It expires in 15 minutes.", "https://shop.example.com/magic/1", "Sign in to Example"), "signin", "shop.example.com"),
    ("New device", A % ("Someone wants to sign in from a new device. Approve this sign-in?", "https://shop.example.com/ok", "Yes, it's me"), "signin", "shop.example.com"),
    ("Authorize new device", A % ("Authorize this device to sign in.", "https://shop.example.com/ok", "Authorize device"), "signin", "shop.example.com"),
    ("Your statement is ready", A % ("Your statement is ready. Log in to view it.", "https://shop.example.com/login", "Log in"), "", ""),
    ("Confirm your order", A % ("Please confirm your order of 3 items.", "https://shop.example.com/verify", "Confirm order"), "", ""),
    ("Reset your password", A % ("Click to reset your password. If you did not request this, ignore it.", "https://shop.example.com/reset", "Reset password"), "", ""),
    ("New sign-in to your account", A % ("We noticed a new sign-in on a new device. If this was not you, secure your account.", "https://shop.example.com/s", "Secure your account"), "", ""),
    ("Our weekly news", A % ("Read about how to verify claims online.", "https://shop.example.com/n", "Continue reading"), "", ""),
]


def mail(subject, body, sender="Example <no-reply@example.com>", age=20, extra=(), html=False, date_age=None, mid="m1"):
    now = time.time()
    head = [f"Received: from mx.example.com by mail.example.net; {formatdate(now - age)}", f"Received: from a by b; {formatdate(now - age - 5)}", *extra, f"From: {sender}", "To: you@example.net",
            f"Subject: {subject}", f"Date: {formatdate(now - (age if date_age is None else date_age))}", f"Message-ID: <{mid}@example.com>", "MIME-Version: 1.0",
            f"Content-Type: text/{'html' if html else 'plain'}; charset=utf-8"]
    return ("\r\n".join(head) + "\r\n\r\n" + body).encode("utf-8")


def window_key():
    """What the key in the window's address opens, and how long. Needs `import http.client`, `threading` and `from types import SimpleNamespace`."""
    import auth
    import common
    import server
    import signin
    import vault
    import window
    common.connect().close()
    srv = server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def ask(method, path, cookie="", **h):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.request(method, "/api/" + path, None if method == "GET" else "{}", {"X-Requested-With": "sorter", "Content-Type": "application/json", "Cookie": cookie, **h})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status, (r.getheader("Set-Cookie") or "").split(";")[0]

    def launch(key):
        return ask("POST", "auth/launch", **{"X-Launch-Key": key})

    class Proc:
        code = None

        def poll(self):
            return self.code

        def terminate(self):
            self.code = 1
    opened = []

    def fake(url, failed):
        opened.append((url.partition("?k=")[2], Proc()))
        return opened[-1][1], False

    def new_window():
        signin.close()   # the one before
        signin.WIN["again"] = time.time()   # no second try by itself
        time.sleep(0.7)
        signin.sample()
        return opened[-1]

    def refused(sid):
        return [p for p in ("state", "messages", "message?id=1", "settings", "contacts") if ask("GET", p, sid)[0] not in (401, 403)] + \
            [p for p in ("send", "signin/example", "settings", "testlab/window", "auth/lock", "auth/skip", "auth/autolock") if ask("POST", p, sid)[0] not in (401, 403)]

    kept, window.open_signin = window.open_signin, fake
    signin.STATE["base"] = "http://127.0.0.1:1"
    main = f"{auth.cookie_name(port)}={auth.new_session()}"
    try:
        key, proc = new_window()
        code, sid = launch(key)
        check(code == 200 and ask("GET", "signin/cards", sid)[0] == 200, "key: the window gets its codes")
        check(refused(sid) == [], f"key: it opens nothing else {refused(sid)}")
        value = sid.partition("=")[2]
        check(ask("GET", "state", f"{auth.cookie_name(port)}={value}")[0] == 401, "key: also not under the name of the app's own cookie")
        check(ask("GET", "state", main + "; " + sid)[0] == 200 and sid.partition("=")[0] != main.partition("=")[0], "key: as a tab in your browser it leaves the app's own session there alone")
        check(launch(key)[0] == 401, "key: a used one is refused")
        check(ask("POST", "signin/dismiss", sid)[0] == 200 and not signin.cards(), "key: the window can dismiss a code")
        time.sleep(3)   # a window that was open for longer than 3 seconds
        proc.code = 0
        time.sleep(1.2)
        check(ask("GET", "signin/cards", sid)[0] == 401, "key: its session ends with the window")
        key, proc = new_window()
        proc.code = 1
        time.sleep(1.2)
        check(launch(key)[0] == 401, "key: refused once the window is gone")
        key, proc = new_window()
        proc.code = 0   # at once: a browser that was already running shows it
        time.sleep(1.2)
        code, sid = launch(key)
        check(code == 200 and ask("GET", "signin/cards", sid)[0] == 200, "key: works when a browser that is already running takes the window over")
        signin.close()
        check(ask("GET", "signin/cards", sid)[0] == 401, "key: and that one ends when the app closes the window")

        key, proc = new_window()
        real, auth.time = auth.time, SimpleNamespace(time=lambda: time.time() + 31, sleep=time.sleep)
        try:
            check(launch(key)[0] == 401, "key: refused after 30 seconds")
        finally:
            auth.time = real

        key, proc = new_window()
        signin.close()
        check(launch(key)[0] == 401, "key: refused after the app closed the window")

        code, sid = launch(auth.new_extra_key())
        check(code == 200 and ask("GET", "state", sid)[0] == 200, "key: the app's own window and the test lab still get in")

        try:
            vault.create("a long test pin")
        except RuntimeError as e:
            print("skip  with a PIN:", e)
            return
        main = f"{auth.cookie_name(port)}={auth.new_session()}"
        key, proc = new_window()
        code, sid = launch(key)
        check(code == 200 and ask("GET", "signin/cards", sid)[0] == 200 and refused(sid) == [], "key, with a PIN: the window gets its codes and nothing else")
        unused, other = auth.new_extra_key(), auth.new_extra_key()
        auth.lock_now()
        check(ask("GET", "signin/cards", sid)[0] == 423 and launch(unused)[0] == 400, "key, with a PIN: nothing while it is locked")
        auth.try_pin("a long test pin")
        check(ask("GET", "signin/cards", sid)[0] == 401 and launch(other)[0] in (400, 401), "key, with a PIN: what was made before locking stays refused after the next unlock")
    finally:
        window.open_signin = kept
        signin.close()
        signin.STATE["base"] = ""
        srv.shutdown()
        vault.VAULT_FILE.unlink(missing_ok=True)


def main():
    work = Path(tempfile.mkdtemp(prefix="sorter-signin-"))
    app = work / "app"
    shutil.copytree(REPO / "app", app, ignore=shutil.ignore_patterns(".venv", "python", "data", "output", "backups", "__pycache__", "settings.json", "vault.json"))
    sys.path.insert(0, str(app))
    import auth
    import common
    import ingest
    import signin
    import window
    from parse_folder import row_from

    brands = signin._brand_check()

    def look(raw):
        return signin.look(raw, row_from(raw, "p:x", "p", "x", None, None, "x", folder="inbox"), brands)

    for subject, body, want in CODES:
        got = (look(mail(subject, body)) or {}).get("code", "")
        check(got == want, f"code: {subject!r}: {want or 'none'}" + ("" if got == want else f", got {got!r}"))
    check([signin.to_copy(x) for x in ("123 456", "G-204817", "BCD-FGH", "7391")] == ["123456", "204817", "BCD-FGH", "7391"], "code: what is copied is what you type")
    for subject, body, kind, site in LINKS:
        c = look(mail(subject, body, html=True)) or {}
        got = (c.get("kind", ""), c.get("site", ""))
        check(got == (kind, site) and not c.get("warn"), f"link: {subject!r}: {kind or 'none'}" + ("" if got == (kind, site) else f", got {c}"))
    c = look(mail("Confirm your email", "Please confirm your email address by opening this link:\nhttps://shop.example.com/verify/abc?x=1\n\nBye"))
    check(c and c["url"] == "https://shop.example.com/verify/abc?x=1", "link: found in a mail that is only text")
    check(look(mail("Re: Your verification code", "> Your verification code is 482913")) is None, "a reply that quotes a code opens nothing")

    # ----- fakes -----
    V = "Please verify your account."
    link = lambda href, words="Verify account", **k: look(mail("Verify your account", A % (V, href, words), html=True, **k))
    c = link("https://evil.example/v", "https://shop.example.com/verify")
    check(c and c["danger"] and c["site"] == "evil.example" and "shop.example.com" in c["warn"][0], "fake: a link that says one site and opens another is called out")
    c = link("https://shop.example.org/v")
    check(c and not c["danger"] and "not the sender's own site" in c["note"], "a link to another site than the sender's says so")
    for href in ("https://shop.example.com@evil.example/", "https://evil.example\\@shop.example.com/", "https://shop.example.com%2eevil.example/", "https:///evil.example/", "https://ex ample.com/", "javascript:alert(1)"):
        c = link(href)
        check(not c or (c["url"] == "" and c["danger"]), f"fake: not offered: {href}")
    check(link("http://192.0.2.7/v")["danger"] and link("https://xn--80ak6aa92e.example/")["danger"], "fake: bare numbers and look-alike letters")
    c = link("https://ex\u0430mple.com/v")
    check(c["site"].startswith("xn--") and c["site"] in c["url"] and c["danger"], "fake: the site is shown and opened in the same, plain form")
    check(link("https://example.com/v", sender='"PayPal" <x@example.com>')["danger"], "fake: a well-known name on another address")
    check(link("https://example.com/v", sender='"help@bank.example" <x@example.com>')["danger"], "fake: a name that shows another address")
    check(link("https://example.com/v", extra=("Authentication-Results: mx.example.net; spf=pass; dmarc=fail",))["danger"], "fake: the mail server's sender check failed")
    check(link("https://example.com/v", extra=("Authentication-Results: mx.example.net; spf=softfail; dmarc=pass",))["warn"] == [], "a forwarded mail that passes DMARC is not called fake")
    warns = lambda *h: (lambda c: (c["danger"], c["warn"]))(link("https://example.com/v", extra=["Authentication-Results: " + x for x in h]))
    SOFT = (False, ["A sender check failed, so the address may be made up."])
    check(warns("mx.example.net; spf=fail", "mx.evil.example; dmarc=pass") == SOFT, "fake: a sender check that the sender wrote does not take the warning away")
    check(warns("mx.example.net; spf=fail (dmarc=pass)") == SOFT, "fake: nor does one inside a comment")
    check(warns("mx.example.net; dmarc=pass", "mx.evil.example; dmarc=fail") == (False, []), "a failed check in a header of another server is no warning")
    check(warns("mx.example.net; spf=pass", "mx.example.net; dmarc=fail")[0], "fake: a mail server that writes one header per check")
    check(warns("mx.example.net; spf=softfail", "mx.evil.example; dmarc=pass") == SOFT, "fake: dmarc=pass counts only from the server that saw the softfail")

    # ----- how old -----
    code = lambda **k: look(mail("Your code", "Your security code is 482913. " + k.pop("ends", ""), **k))
    check(code(age=29 * 60) and not code(age=31 * 60), "age: nothing opens for mail that arrived more than 30 minutes ago")
    check(code(age=60, date_age=86400) and not code(age=86400, date_age=0), "age: what counts is when your mail server got it, not the date the sender wrote")
    check(code(age=8 * 60, ends="It expires in 10 minutes.") and not code(age=11 * 60, ends="It expires in 10 minutes."), "age: a mail that says 10 minutes counts for 10 minutes")
    check(not code(age=6 * 60, ends="This code is valid for five minutes."), "age: also when the number is a word")
    check(code(age=29 * 60, ends="It expires in 24 hours."), "age: a longer time in the mail does not make it more than 30")
    c = code(age=300, ends="Valid for 15 minutes")
    check(abs(c["until"] - (time.time() + 600)) < 5, "age: the card goes away when the code ends")

    # ----- mail coming in from the add-on -----
    common.save_settings({"profiles": [{"id": "p", "name": "P", "kind": "imap", "source": "", "addresses": ["you@example.net"]}]})
    n = [0]

    def push(raw, wait=0.6, **k):
        n[0] += 1
        ingest.push("p", [{"id": f"n{n[0]}@example.com", "raw": base64.b64encode(raw).decode(), "folder_type": k.get("folder", "inbox"), "read": k.get("read", False)}])
        time.sleep(wait)
        return [c["code"] for c in signin.cards()]
    body = "Your security code is %s"
    check(push(mail("Your code", body % 111222)) == ["111222"], "sync: a new code gives a card")
    check(push(mail("Your code", body % 333444)) == ["333444"], "sync: a newer code of the same sender replaces the older one")
    check(push(mail("Your code", body % 555666, age=3600)) == ["333444"], "sync: an old mail that comes in late gives none")
    check(push(mail("Your code", body % 555666, sender="b@example.org"), read=True) == ["333444"], "sync: a mail you have read gives none")
    check(push(mail("Your code", body % 555666, sender="b@example.org"), folder="junk") == ["333444"], "sync: spam gives none")
    common.save_settings({"signin": {"window": False}})
    check(push(mail("Your code", body % 555666, sender="b@example.org")) == ["333444"], "sync: none when it is switched off")
    common.save_settings({"signin": {"window": True}})
    check(push(mail("Your code", body % 555666, sender="b@example.org")) == ["555666", "333444"], "sync: codes from two senders are both kept")
    signin.CARDS[0]["until"] = time.time() - 1
    check([c["code"] for c in signin.cards()] == ["333444"], "sync: a card is dropped when its time is over")
    r = signin.listing()
    check(r["cards"][0]["addr"] == "no-reply@example.com" and r["theme"], "the window gets the sender's address and the colours")
    check("signin/cards" in auth.NO_ACTIVITY, "an open window does not keep the app from locking itself")

    # ----- the window: one at a time, gone when the app locks, nothing kept on disk -----
    class Proc:
        def __init__(self):
            self.code = None

        def poll(self):
            return self.code

        def terminate(self):
            self.code = 1
    opened = []

    def fake(url, failed):
        opened.append((url, failed, Proc()))
        return opened[-1][2], True
    window.open_signin = fake
    signin.STATE["base"] = "http://127.0.0.1:1"
    signin.add([look(mail("Your code", body % 777888))])
    signin.add([look(mail("Your code", body % 777999))])
    check(len(opened) == 1 and "?k=" in opened[0][0], "window: a second code goes into the window that is open")
    signin.listing()
    opened[0][2].code = 0   # closed by the person
    time.sleep(1.2)
    check(len(opened) == 1 and not signin.cards(), "window: what you closed stays closed")
    signin.add([look(mail("Your code", body % 121212))])
    opened[1][2].code = 1   # it could not start
    time.sleep(1.2)
    check(len(opened) == 3 and opened[2][1], "window: when the own window cannot start, a browser window is used")
    signin.close()
    check(not signin.cards() and opened[2][2].code == 1, "window: locking the app takes it away and forgets the codes")
    import vault
    try:
        vault.create("a long test pin")
        vault.lock()
        signin.add([dict(look(mail("Your code", body % 343434)))])
        check(not signin.CARDS and len(opened) == 3, "window: nothing while the app is locked")
    except RuntimeError as e:
        print("skip  locked app:", e)
    vault.VAULT_FILE.unlink(missing_ok=True)
    disk = b"".join(p.read_bytes() for p in (app / "data").rglob("*") if p.is_file() and p.suffix not in (".eml", ".enc") and "sorter.db" not in p.name)
    check(b"333444" not in disk, "nothing about it is written to disk besides the mail itself")

    x = look(mail("Your code", "<!--[if mso]><p>Your code is 111222</p><![endif]--><!--[if !mso]><!--><p>Your verification code is 555666</p><!--<![endif]--><!-- your code is 999000", html=True))
    check(x and x["code"] == "555666", "what a mail hides in comments is not taken for the code")

    # ----- hostile mail must not hold anything up -----
    t = time.time()
    for bad in ("<a href='https://x.example/'>" * 60000, "<" * 300000, "your " * 60000 + "code", "1 " * 150000, "confirm " * 40000, "<!--" * 70000, "valid 1" * 40000, "A-" * 150000,
                "your code " + "12345 " * 50000, "https://" * 40000, "click " * 50000, "@." * 150000):
        t1 = time.time()
        look(mail("Verify your account code", bad, html=True))
        look(mail("Verify your account code", bad, sender='"' + "a." * 4000 + '" <x@example.com>'))
        if time.time() - t1 > 3:
            check(False, f"hostile: {bad[:20]!r} took {time.time() - t1:.1f} s")
    check(time.time() - t < 20, f"hostile mail is read in time ({time.time() - t:.1f} s for 24)")

    window_key()
    shutil.rmtree(work, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} check(s) failed")
        sys.exit(1)
    print("\nsign-in window checks: all good")


if __name__ == "__main__":
    main()
