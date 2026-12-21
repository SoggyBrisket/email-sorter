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
    check(raises(lambda: server.recipients_of({"to": many}, True), "At most"), "recipients: more than 20 is refused")
    check(raises(lambda: server.recipients_of({"to": ""}, True), "at least one"), "recipients: sending needs one")
    check(server.recipients_of({"to": ""}, False) == ([], [], []), "recipients: opening a window does not")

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

    # ----- the send gate -----
    check(raises(lambda: server.check_may_send({"allow_send": False}), "turned off"), "send gate: refused while sending is off in the app")
    check(not raises(lambda: server.check_may_send({"allow_send": True, "max_sends_per_10min": 10})), "send gate: open when sending is on")

    # ----- only an add-on that checks recipients is handed anything to open or send (add-on 1.9 sent a new message to the wrong person) -----
    import ingest
    import time as _t
    ingest.STATE["last_seen"] = _t.time()
    ingest.STATE["caps_at"] = 0
    ingest.wait_ping(0, "1.9.1", None, None)   # an old add-on: no capabilities
    check(raises(lambda: ingest.request_compose("", "new", "hi", "", True, ["me@x.test"], {}, allowed=["me@x.test"]), "too old"),
          "compose: refused while only an old add-on is connected")
    ingest.wait_ping(0, "1.11.0", None, ["compose-v4"])
    check(raises(lambda: ingest.request_compose("", "new", "hi", "", True, ["me@x.test"], {}, allowed=[]), "no recipient"),
          "compose: a send without the confirmed recipients is refused")
    check(raises(lambda: ingest.request_compose("", "reply", "hi", "", False, [], {}, allowed=["a@x.test"]), "message-id"),
          "compose: a reply without a message id is refused")
    cid = ingest.request_compose("", "new", "hi", "", True, ["Me@X.test"], {}, allowed=["Me@X.test"])
    check(ingest.ping(False)["compose"] == [], "compose: an add-on without the capability is never handed the request")
    got = ingest.wait_ping(0, "1.11.0", None, ["compose-v4"])["compose"]
    check(len(got) == 1 and got[0]["id"] == cid and got[0]["allowed"] == ["me@x.test"] and got[0]["kind"] == "new", "compose: the new add-on gets it with the confirmed recipients")
    check(server.reply_all_of("a@x.test *me@x.test b@y.test me2@x.test", ["me2@x.test"]) == ["a@x.test", "b@y.test"], "reply all: your own addresses are left out")
    # Send now waits for you: the add-on reports Betterbird's message, you answer once, and the add-on gets your answer
    check(raises(lambda: ingest.compose_decide(cid, "send"), "no longer waiting"), "review: no answer before Betterbird's message is shown")
    ingest.compose_review(cid, {"from": "me@x.test", "to": ["Me <me@x.test>"], "subject": "hi", "html": "<p>hi <script>x()</script><img src=http://t.test/p.gif></p>", "fp": "abc", "problems": [], "blocked": False})
    st = ingest.compose_status(cid)
    check(st["state"] == "review" and "script" not in st["preview"]["html"] and "img" not in st["preview"]["html"], "review: Betterbird's message is shown, cleaned (no scripts, no remote images)")
    check(ingest.wait_ping(0, "1.12.0", None, ["compose-v4"])["decisions"] == [], "review: nothing goes to the add-on before you answer")
    ingest.compose_decide(cid, "send")
    check(raises(lambda: ingest.compose_decide(cid, "send"), "already"), "review: you answer once")
    dec = ingest.wait_ping(0, "1.12.0", None, ["compose-v4"])["decisions"]
    check(dec == [{"id": cid, "decision": "send", "fp": "abc"}], "review: the add-on gets your answer with what you saw")
    cid2 = ingest.request_compose("", "new", "hi", "", True, ["me@x.test"], {}, allowed=["me@x.test"])
    ingest.wait_ping(0, "1.12.0", None, ["compose-v4"])
    ingest.compose_review(cid2, {"to": ["x@evil.test"], "problems": ["It would also go to x@evil.test"], "blocked": True, "fp": "z"})
    check(raises(lambda: ingest.compose_decide(cid2, "send"), "did not pass"), "review: a message that failed the checks cannot be sent")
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
          rel("v2026.12.21.9", ["EmailSorter-Setup-2026.12.21.9.exe", "SHA256SUMS.txt"]),
          rel("v2026.12.21.10", ["EmailSorter-Setup-2026.12.21.10.exe", "SHA256SUMS.txt"]),
          rel("v2026.12.21.01", []), rel("v2026.12.20.5", ["EmailSorter-Setup-2026.12.20.5.exe", "SHA256SUMS.txt"])]
    p = updater.pick(rs, False, "2026.12.21.7")
    check(p and p["version"] == "2026.12.21.10" and p["setup"]["name"] == "EmailSorter-Setup-2026.12.21.10.exe", "update: the newest normal release is offered (10 is newer than 9)")
    check(updater.pick(rs, True, "2026.12.21.7")["setup"]["name"].endswith("-Test.exe"), "update: the test edition only follows test releases")
    check(updater.pick(rs, False, "2026.12.21.10") is None, "update: nothing is offered when you have the newest")
    good = b"installer bytes"
    sums = (hashlib.sha256(good).hexdigest() + "  EmailSorter-Setup-2026.12.21.10.exe\n").encode()
    calls = {"setup": good}
    updater._releases = lambda: rs
    updater.installed_with_setup = lambda root=None: True
    updater.test_edition = lambda root=None: False
    updater._get = lambda url, limit=0, timeout=0: sums if url.endswith("SHA256SUMS.txt") else calls["setup"]
    started = []
    class Setup:
        returncode = None

        def poll(self):
            return self.returncode
    updater.subprocess.Popen = lambda *a, **k: started.append(a[0]) or Setup()
    updater.time.sleep = lambda s: None
    calls["setup"] = b"tampered"
    check(raises(lambda: updater.download_and_run("2026.12.21.10"), "does not match") and not started, "update: an installer that does not match the checksum is never started")
    calls["setup"] = good
    check(raises(lambda: updater.download_and_run("2026.12.21.9"), "no longer offered") and not started, "update: only the version you were shown is installed")
    r = updater.download_and_run("2026.12.21.10")
    check(started and "/UPDATE=1" in started[0] and r["version"] == "2026.12.21.10", "update: a matching installer is started in update mode")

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
