"""Unit checks for the mail-client parts that need no browser and no Betterbird: conversation keys, address and attachment
validation, the send gate, and filling in conversation keys for mail imported before they existed.

    python scripts/test_units.py

It works on a temporary copy of the app, so your own data is never touched.
"""
import base64
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKIP = shutil.ignore_patterns(".git", ".github", "build", "dist", ".venv", "python", "data", "output", "backups", "__pycache__", "docs", "installer", "scripts")
FAILS = []


def check(cond, msg):
    print(("ok    " if cond else "FAIL  ") + msg)
    if not cond:
        FAILS.append(msg)


def raises(fn, text=None):
    try:
        fn()
    except Exception as e:   # ApiError carries the message in args[0]
        return text is None or text.lower() in str(e).lower()
    return False


def main():
    work = Path(tempfile.mkdtemp(prefix="es-units-"))
    app = work / "app"
    shutil.copytree(REPO / "app", app, ignore=SKIP)
    (app / "config" / "rules_user.json").write_text('{"rules": []}')
    sys.path.insert(0, str(app))
    os.chdir(app)
    import common
    import mailparse
    import server
    import threads

    # ----- conversation keys -----
    def key(headers, msgid=""):
        raw = ("".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\nbody").encode()
        return mailparse.thread_key(mailparse.parse_bytes(raw, headers_only=True), msgid)
    check(key({"Subject": "x"}, "Own@Id.test") == "own@id.test", "a message on its own is its own conversation")
    check(key({"In-Reply-To": "<Root@Id.test>"}, "me@x") == "root@id.test", "a reply belongs to the message it answers")
    check(key({"References": "<root@id.test> <mid@id.test>", "In-Reply-To": "<mid@id.test>"}, "me@x") == "root@id.test", "the first id in References starts the conversation")
    check(key({"Subject": "Statement", "From": "bank@x.test"}, "a@x") != key({"Subject": "Statement", "From": "bank@x.test"}, "b@x"), "same subject without real headers is never merged")
    check(key({"Subject": "x"}, "") == "", "no ids at all gives an empty key (listed alone)")

    # ----- addresses -----
    ao = server.addresses_of
    check(ao("a@x.com, Bob <b@y.org>, A@X.COM", "To") == ["a@x.com", "b@y.org"], "addresses: names dropped, case folded, duplicates removed")
    check(ao(["a@x.com", "c@z.net"], "To") == ["a@x.com", "c@z.net"], "addresses: a list works too")
    check(ao("", "To") == [] and ao(None, "To") == [], "addresses: empty is fine")
    check(raises(lambda: ao("nobody", "To"), "not a valid address"), "addresses: text that is not an address is refused")
    check(raises(lambda: ao("a@b", "Cc"), "Cc"), "addresses: no dot after the @ is refused, and the field is named")
    check(raises(lambda: ao("a@x.com, bad address", "Bcc")), "addresses: one bad entry refuses the whole field")
    many = ", ".join(f"u{i}@x.com" for i in range(21))
    check(raises(lambda: server.recipients_of({"to": many}), "At most"), "recipients: more than 20 is refused")
    check(server.recipients_of({"to": ""}) == ([], [], []), "recipients: none is fine, you can type them in Betterbird")

    # ----- attachments -----
    def f(name="a.txt", data=b"hello", typ="text/plain"):
        return {"name": name, "type": typ, "b64": base64.b64encode(data).decode()}
    out = server.files_of({"attachments": [f("../evil:name?.txt"), f("b.bin", b"\x00\x01", "bogus type")]})
    check(out[0]["name"] == "evil_name_.txt" and out[0]["data"] == b"hello", "attachments: unsafe characters and folders are removed from the name")
    check(out[1]["type"] == "application/octet-stream", "attachments: an invalid type becomes octet-stream")
    check(server.files_of({}) == [], "attachments: none is fine")
    check(raises(lambda: server.files_of({"attachments": [f() for _ in range(11)]}), "at most"), "attachments: more than 10 files is refused")
    check(raises(lambda: server.files_of({"attachments": [{"name": "x", "b64": "!!!"}]}), "could not be read"), "attachments: broken base64 is refused")
    big = base64.b64encode(b"\0" * 15_000_001).decode()
    check(raises(lambda: server.files_of({"attachments": [{"name": "big", "type": "a/b", "b64": big}]}), "larger"), "attachments: a file over 15 MB is refused")
    mid = base64.b64encode(b"\0" * 9_000_000).decode()
    check(raises(lambda: server.files_of({"attachments": [{"name": f"m{i}", "type": "a/b", "b64": mid} for i in range(3)]}), "together"), "attachments: more than 20 MB together is refused")

    # ----- only a current add-on is handed anything to open (add-on 1.9 sent a new message to the wrong person) -----
    import ingest
    import time as _t
    ingest.STATE["last_seen"] = _t.time()
    ingest.STATE["caps_at"] = 0
    ingest.wait_ping(0, "1.13.0", None, ["compose-v4"])   # an older add-on, which could still send
    check(raises(lambda: ingest.request_compose("", "new", "hi", to=["me@x.test"]), "too old"), "compose: refused while only an old add-on is connected")
    V5 = ["compose-v5"]
    ingest.wait_ping(0, "1.14.0", None, V5, [{"email": "Me@X.test", "name": " Me  Too "}, {"email": "me@x.test"}, {"email": "no address"}, "junk", {"email": 'a"<b@x.test'}])
    check(ingest.identities() == [{"email": "me@x.test", "name": "Me Too"}], "compose: the addresses Betterbird can send from are kept, cleaned")
    check(raises(lambda: ingest.request_compose("", "reply", "hi"), "message-id"), "compose: a reply without a message id is refused")
    look = {"dark": 1, "colors": {k: "#A1b2c3" for k in ingest.LOOK_COLORS}, "rect": {"left": -5, "top": 0, "width": 900, "height": 600}}
    cid = ingest.request_compose("", "new", "hi", to=["Me@X.test"], look=look)
    check(ingest.ping(False)["compose"] == [], "compose: an add-on without the capability is never handed the request")
    got = ingest.wait_ping(0, "1.14.0", None, V5)["compose"]
    check(len(got) == 1 and got[0]["id"] == cid and got[0]["to"] == ["Me@X.test"] and got[0]["kind"] == "new" and "send" not in got[0], "compose: the current add-on gets it, and it holds no order to send")
    check(got[0]["look"] == {"colors": {k: "#a1b2c3" for k in ingest.LOOK_COLORS}, "dark": True, "rect": look["rect"]}, "look: colours and place reach the add-on")
    cl = ingest.clean_look
    check(cl({"colors": dict(look["colors"], ink="red;}")}) == {} and cl({"rect": {"left": 0, "top": 0, "width": 9e9, "height": 1}}) == {} and cl("x") == {} and cl({"rect": {"left": "a"}}) == {}, "look: anything that is not a colour or a sensible size is dropped")
    ingest.compose_done(cid, True, "Opened in Betterbird. Press Send there.")
    check(ingest.compose_status(cid)["state"] == "done", "compose: the add-on's answer ends the request")
    check(server.reply_all_of("a@x.test *me@x.test b@y.test me2@x.test", ["me2@x.test"]) == ["a@x.test", "b@y.test"], "reply all: your own addresses are left out")
    check(not hasattr(server, "check_may_send") and "allow_send" not in common.DEFAULT_SETTINGS["reply"], "sending: the app has no way to send")
    ingest.COMPOSE.clear()

    # ----- one-time links for extra windows (the fake Betterbird) -----
    import auth
    k1 = auth.new_extra_key()
    check(not auth.check_extra("nope") and not auth.check_extra(""), "extra link: a wrong or empty key is refused")
    check(auth.check_extra(k1), "extra link: a key made by a signed-in session works once")
    check(not auth.check_extra(k1), "extra link: the same key a second time is refused")
    k2 = auth.new_extra_key(ttl=-1)
    check(not auth.check_extra(k2), "extra link: an expired key is refused")
    check(not auth.check_launch(auth.new_extra_key()), "extra link: it is not the app's own launch key")

    # ----- the menu setting -----
    check(common.DEFAULT_SETTINGS["menu"] == {"placement": {}, "order": [], "hidden_cats": []}, "menu: nothing is customised by default")

    # ----- conversation keys for mail imported before they existed -----
    conn = common.connect(check=False)
    mails = work / "mails"
    mails.mkdir()
    rows = [("root@t.test", "Message-ID: <root@t.test>\r\nSubject: Hi\r\n\r\nx"),
            ("r1@t.test", "Message-ID: <r1@t.test>\r\nIn-Reply-To: <root@t.test>\r\nReferences: <root@t.test>\r\nSubject: Re: Hi\r\n\r\ny"),
            ("alone@t.test", "Message-ID: <alone@t.test>\r\nSubject: Other\r\n\r\nz")]
    for i, (mid, text) in enumerate(rows):
        p = mails / f"{i}.eml"
        p.write_bytes(text.encode())
        conn.execute("INSERT INTO emails(uid, account, src, msgid, folder, ts) VALUES (?,?,?,?,?,?)", (f"u{i}", "demo", str(p), mid, "inbox", 1000 + i))
    conn.execute("INSERT INTO emails(uid, account, src, msgid, folder, ts) VALUES ('gone', 'demo', ?, 'gone@t.test', 'inbox', 1)", (str(mails / "missing.eml"),))
    conn.commit()
    done, failed = threads.backfill_some(100)
    got = {r["msgid"]: r["thread"] for r in conn.execute("SELECT msgid, thread FROM emails")}
    check(done == 3 and len(failed) == 1, f"backfill: reads what it can ({done} done, {len(failed)} unreadable)")
    check(got["root@t.test"] == got["r1@t.test"] == "root@t.test" and got["alone@t.test"] == "alone@t.test", "backfill: a reply joins its conversation")
    check(got["gone@t.test"] is None, "backfill: an unreadable file is left for next time")
    done2, failed2 = threads.backfill_some(100, tuple(failed))
    check(done2 == 0 and not failed2, "backfill: nothing is redone")
    conn.close()

    # ----- updates from GitHub: the right release for each edition, and only an installer that matches its checksum -----
    import hashlib
    import updater
    rel = lambda tag, names, pre=False: {"tag_name": tag, "prerelease": pre, "html_url": "u", "body": "", "assets": [{"name": n, "browser_download_url": "https://x/" + n, "size": 5} for n in names]}
    rs = [rel("test-v2026.12.22.1", ["EmailSorter-Setup-2026.12.22.1-Test.exe", "SHA256SUMS.txt"], True),
          rel("v2099.1.1.9", ["EmailSorter-Setup-2099.1.1.9.exe", "SHA256SUMS.txt"]),
          rel("v2099.1.1.10", ["EmailSorter-Setup-2099.1.1.10.exe", "SHA256SUMS.txt"]),
          rel("v2026.12.21.01", []), rel("v2026.12.20.5", ["EmailSorter-Setup-2026.12.20.5.exe", "SHA256SUMS.txt"])]
    p = updater.pick(rs, False, "2026.12.21.7")
    check(p and p["version"] == "2099.1.1.10" and p["setup"]["name"] == "EmailSorter-Setup-2099.1.1.10.exe", "update: the newest normal release is offered (10 is newer than 9)")
    check(updater.pick(rs, True, "2026.12.21.7")["setup"]["name"].endswith("-Test.exe"), "update: the test edition only follows test releases")
    check(updater.pick(rs, False, "2099.1.1.10") is None, "update: nothing is offered when you have the newest")
    good = b"installer bytes"
    sums = (hashlib.sha256(good).hexdigest() + "  EmailSorter-Setup-2099.1.1.10.exe\n").encode()
    calls = {"setup": good}
    updater._releases = lambda: rs
    updater.installed_with_setup = lambda root=None: True
    updater.test_edition = lambda root=None: False
    updater._get = lambda url, limit=0, timeout=0, on_part=None: sums if url.endswith("SHA256SUMS.txt") else calls["setup"]
    started = []
    class Setup:
        returncode = None

        def poll(self):
            return self.returncode
    updater.subprocess.Popen = lambda *a, **k: started.append(a[0]) or Setup()
    import threading
    import time
    real_sleep = time.sleep
    updater.time.sleep = lambda s: None
    calls["setup"] = b"tampered"
    check(raises(lambda: updater.download_and_run("2099.1.1.10"), "does not match") and not started, "update: an installer that does not match the checksum is never started")
    calls["setup"] = good
    check(raises(lambda: updater.download_and_run("2099.1.1.9"), "no longer offered") and not started, "update: only the version you were shown is installed")
    # the page: one press, then progress until it is done or failed
    closed, slow = [], threading.Event()
    real_get = updater._get
    def slow_get(url, limit=0, timeout=0, on_part=None):
        if on_part:
            on_part(3)
            slow.wait(5)
        return real_get(url)
    updater._get = slow_get
    updater.start("2099.1.1.10", lambda: closed.append(1))
    for _ in range(500):
        if updater.progress()["state"] == "downloading" and updater.progress()["done"]:
            break
        real_sleep(0.01)
    p = updater.start("2099.1.1.10", lambda: closed.append(2))
    check(p["state"] == "downloading" and p["done"] == 3 and p["total"] == 5 and not started, "update: a second press starts nothing, it shows how far the first one is")
    slow.set()
    for _ in range(500):
        if closed:
            break
        real_sleep(0.01)
    check(closed == [1] and len(started) == 1 and updater.progress()["state"] == "closing", "update: one installer is started, then the app closes once")
    updater._progress.update(state="idle")
    calls["setup"] = b"tampered"
    updater.start("2099.1.1.10", lambda: closed.append(3))
    for _ in range(500):
        if updater.progress()["state"] == "failed":
            break
        real_sleep(0.01)
    check(updater.progress()["state"] == "failed" and "does not match" in updater.progress()["error"] and closed == [1], "update: a failure is shown, the app stays open and you can try again")
    calls["setup"], updater._get = good, real_get
    started.clear()
    r = updater.download_and_run("2099.1.1.10")
    check(started and "/UPDATE=1" in started[0] and r["version"] == "2099.1.1.10", "update: a matching installer is started in update mode")

    # ----- installing a newer zip over an installed copy keeps your data and own rules -----
    import install
    dst = work / "installed"
    install.copy_app(dst)
    (dst / "config" / "rules_user.json").write_text('{"rules": [{"mine": 1}]}')
    (dst / "data").mkdir(exist_ok=True)
    (dst / "data" / "sorter.db").write_text("my mail")
    (dst / "config" / "settings.json").write_text("{}")
    install.copy_app(dst, update=True)
    check("mine" in (dst / "config" / "rules_user.json").read_text() and (dst / "data" / "sorter.db").read_text() == "my mail", "zip update: your rules and data are kept")
    check((dst / "server.py").exists() and (dst / "VERSION").read_text() == (app / "VERSION").read_text(), "zip update: the program files are replaced")

    shutil.rmtree(work, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} check(s) failed")
        sys.exit(1)
    print("\nunit checks: all good")


if __name__ == "__main__":
    main()
