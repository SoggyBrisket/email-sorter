"""Windows only: the real Betterbird with the real add-on and the real app.   python scripts/win_betterbird_check.py <betterbird.exe> [folder for screenshots]

Makes a throw-away Betterbird profile (one account, one message) whose outgoing server is a small one in this script, pairs the add-on and sends from the
app: a new message with Cc, Bcc, a picture and attachments, a reply, a forward, and one the server refuses. Checks what arrived at the server, who it was
for, the copy in Sent, and that no window opened in Betterbird. Then it deletes, archives and marks an email there, and undoes that. Nothing leaves this computer.
"""
import base64
import ctypes
import email
import http.server
import json
import os
import re
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from ctypes import wintypes
from email import policy
from email.utils import formatdate
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FAILS, LOG = [], []


def check(cond, msg):
    print(("ok    " if cond else "FAIL  ") + msg, flush=True)
    if not cond:
        FAILS.append(msg)


def windows():
    """{title: (left, top, width, height)} of visible windows"""
    u, out = ctypes.WinDLL("user32"), {}
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u.GetWindowTextW.argtypes, u.IsWindowVisible.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], [wintypes.HWND]
    u.GetWindowRect.argtypes, u.EnumWindows.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)], [proc, wintypes.LPARAM]

    def cb(h, _):
        b, r = ctypes.create_unicode_buffer(300), wintypes.RECT()
        u.GetWindowTextW(h, b, 300)
        if b.value and u.IsWindowVisible(h):
            u.GetWindowRect(h, ctypes.byref(r))
            out[b.value] = (r.left, r.top, r.right - r.left, r.bottom - r.top)
        return True
    keep = proc(cb)
    u.EnumWindows(keep, 0)
    return out


class Listener(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        LOG.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


MAILS = []   # what the server got: {from, to: [...], data}


class Smtp(socketserver.StreamRequestHandler):
    """Just enough of a mail server. It refuses recipients at refused.example."""
    def say(self, line):
        self.wfile.write(line.encode() + b"\r\n")

    def handle(self):
        self.say("220 test ESMTP")
        mail = {"from": "", "to": [], "opts": []}
        while True:
            line = self.rfile.readline().decode("latin1").strip()
            cmd = line.upper()
            if not line or cmd == "QUIT":
                self.say("221 bye")
                return
            if cmd.startswith("EHLO"):
                self.say("250-test")
                self.say("250-DSN")
                self.say("250 8BITMIME")
            elif cmd.startswith("MAIL FROM:"):
                mail = {"from": re.search(r"<(.*?)>", line)[1], "to": [], "opts": [line]}
                self.say("250 ok")
            elif cmd.startswith("RCPT TO:"):
                a = re.search(r"<(.*?)>", line)[1]
                if a.endswith("@refused.example"):
                    self.say("550 5.1.1 no such mailbox here")
                    continue
                mail["to"].append(a)
                mail["opts"].append(line)
                self.say("250 ok")
            elif cmd == "DATA":
                self.say("354 go on")
                out = []
                while (x := self.rfile.readline()) != b".\r\n":
                    out.append(x[1:] if x.startswith(b".") else x)
                MAILS.append(dict(mail, data=b"".join(out)))
                self.say("250 taken")
            else:
                self.say("250 ok")


def main():
    exe, shots = sys.argv[1], Path(sys.argv[2] if len(sys.argv) > 2 else ".")
    shots.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="es-bb-"))
    shutil.copytree(REPO / "app", work / "app", ignore=shutil.ignore_patterns("data", "output", "__pycache__", ".venv", "python"))
    (work / "app" / "config" / "settings.json").write_text(json.dumps({"betterbird": {"token": "real-betterbird-test"}, "security": {"skip_setup": True}}))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Listener)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    smtp = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Smtp)
    threading.Thread(target=smtp.serve_forever, daemon=True).start()
    app = subprocess.Popen([sys.executable, "-u", "-c", "import server; server.main(open_browser=False)"], cwd=work / "app", stdout=subprocess.PIPE, text=True,
                           env=dict(os.environ, SORTER_NO_BROWSER="1"))
    m = None
    while not m:
        m = re.search(r"(http://\S+/)\?k=([\w-]+)", app.stdout.readline())
    base, head = m[1], {"X-Requested-With": "sorter", "Content-Type": "application/json", "X-Launch-Key": m[2]}

    def call(path, body=None):
        r = urllib.request.urlopen(urllib.request.Request(base + "api/" + path, None if body is None else json.dumps(body).encode(), head), timeout=30)
        if r.headers.get("Set-Cookie"):
            head["Cookie"] = r.headers["Set-Cookie"].split(";")[0]
        return json.loads(r.read())
    call("auth/launch", {})

    prof = work / "profile"
    (prof / "extensions").mkdir(parents=True)
    mail = prof / "Mail" / "Local Folders"
    mail.mkdir(parents=True)
    (mail / "Inbox").write_bytes(b"")
    message = ("From: Friend <friend@example.org>\r\nTo: me@example.com\r\nSubject: Lunch on Friday\r\n"
               f"Date: {formatdate()}\r\nMessage-ID: <lunch-1@example.org>\r\nContent-Type: text/plain\r\n\r\nShall we have lunch?\r\n")
    prefs = {"mail.accountmanager.accounts": "account1", "mail.accountmanager.localfoldersserver": "server1", "mail.accountmanager.defaultaccount": "account1", "mail.account.account1.server": "server1",
             "mail.account.account1.identities": "id1,id2", "mail.server.server1.type": "none", "mail.server.server1.hostname": "Local Folders", "mail.server.server1.name": "Test account", "mail.server.server1.userName": "nobody",
             "mail.server.server1.directory": str(mail), "mail.server.server1.directory-rel": "[ProfD]Mail/Local Folders",
             "mail.identity.id1.useremail": "me@example.com", "mail.identity.id1.fullName": "Me", "mail.identity.id1.valid": True, "mail.identity.id1.smtpServer": "smtp1",
             "mail.identity.id2.useremail": "second@example.com", "mail.identity.id2.fullName": "Second", "mail.identity.id2.valid": True, "mail.identity.id2.smtpServer": "smtp1",
             "mail.smtpservers": "smtp1", "mail.smtp.defaultserver": "smtp1", "mail.smtpserver.smtp1.hostname": "127.0.0.1", "mail.smtpserver.smtp1.port": smtp.server_address[1],
             "mail.smtpserver.smtp1.authMethod": 1, "mail.smtpserver.smtp1.try_ssl": 0, "mail.identity.id1.fcc": True, "mail.identity.id1.fcc_folder": "mailbox://nobody@Local%20Folders/Sent",
             "mail.identity.id2.fcc": True, "mail.identity.id2.fcc_folder": "mailbox://nobody@Local%20Folders/Sent",
             "xpinstall.signatures.required": False, "extensions.autoDisableScopes": 0, "extensions.enabledScopes": 15, "app.update.auto": False, "app.update.enabled": False, "mail.shell.checkDefaultClient": False,
             "mail.provider.suppress_dialog_on_startup": True, "mailnews.start_page.enabled": False, "mail.rights.version": 1, "datareporting.policy.dataSubmissionEnabled": False,
             "mailnews.start_page_override.mstone": "ignore", "mail.spotlight.firstRunDone": True, "app.donation.eoy.version.viewed": 999,
             "extensions.activeThemeID": "thunderbird-compact-dark@mozilla.org"}   # Betterbird itself dark, to see that the window still follows the app
    (prof / "user.js").write_text("".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items()))
    tell = f'fetch("http://127.0.0.1:{srv.server_port}/",{{method:"POST",body:String(X)}})'
    with zipfile.ZipFile(prof / "extensions" / "email-sorter-sync@localhost.xpi", "w") as z:
        for f in (REPO / "app" / "betterbird_addon").iterdir():
            text = f.read_text(encoding="utf-8")
            if f.name == "manifest.json":
                man = json.loads(text)
                man["background"]["scripts"].insert(0, "seed.js")
                man["permissions"].append("messagesImport")   # only here: puts the test message in the Inbox the way Betterbird does it
                text = json.dumps(man)
            z.writestr(f.name, text)
        z.writestr("seed.js", 'messenger.storage.local.set({token:"real-betterbird-test"});'
                   'messenger.windows.onCreated.addListener(w=>{' + tell.replace("X", '"CREATED "+w.type') + '});'
                   'setTimeout(async()=>{try{const a=(await messenger.accounts.list(true))[0],f=a.folders.find(x=>x.type==="inbox");await messenger.messages.import(new File([' + json.dumps(message)
                   + '],"lunch.eml",{type:"message/rfc822"}),f,{read:false});' + tell.replace("X", '"IMPORTED"') + '}catch(e){' + tell.replace("X", '"IMPORT FAILED "+e') + '}},4000);')
    bb = subprocess.Popen([exe, "-no-remote", "-profile", str(prof)])

    def shot(name):
        try:
            from PIL import ImageGrab
            ImageGrab.grab().convert("RGB").save(shots / (name + ".jpg"), quality=45)
        except Exception as e:
            print("no screenshot:", e)
    st = {}
    for _ in range(90):
        time.sleep(1)
        st = call("state")["betterbird"]
        if st["send_ready"] and st["identities"]:
            break
    check(st["send_ready"], f"the add-on runs in Betterbird and is paired (add-on {st.get('addon')})")
    try:
        urllib.request.urlopen(urllib.request.Request(base + "api/ingest/wait", b"{}", {"Content-Type": "application/json"}), timeout=30)
        plain = 200
    except urllib.error.HTTPError as e:
        plain = e.code
    check(plain == 426 and st["https"]["fp"] and not st["no_https"], f"over HTTPS, with the certificate the app made; without HTTPS the app refuses ({plain})")
    check([i["email"] for i in st["identities"]] == ["me@example.com", "second@example.com"], f"the app knows the addresses Betterbird can send from: {st['identities']}")
    time.sleep(6)
    print("  betterbird:", LOG)
    shot("0-main")
    LOG.clear()
    before = set(windows())
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="

    def send(name, **body):
        n, t0, s = len(MAILS), time.time(), {}
        cid = call("send", dict(body, confirmed=True))["id"]
        while time.time() - t0 < 60 and s.get("state") not in ("done", "failed", "unknown"):
            time.sleep(0.25)
            s = call("send/status?id=" + cid)
        print(f"  {name}: {s} after {time.time() - t0:.1f} s", flush=True)
        shot(name)
        got = MAILS[n:]
        return s, got[0] if len(got) == 1 else {"from": "", "to": [], "data": b"", "opts": [], "count": len(got)}
    s, m = send("new", kind="new", **{"from": "second@example.com"}, to=[{"addr": "bob@example.org", "name": "Bob, Jr"}], cc=[{"addr": "carol@example.org", "name": "Zoë"}],
                bcc=[{"addr": "secret@example.org", "name": "Very Secret"}, {"addr": "secret2@example.org"}], subject="Grüße from the app", dsn=True, priority="high", receipt=True,
                html=f'<p>Hello <b style="color:#c00000">Bob</b></p><img src="data:image/png;base64,{png}">', attachments=[{"name": "résumé.txt", "type": "text/plain", "b64": base64.b64encode(b"x" * 200000).decode()}])
    msg = email.message_from_bytes(m["data"], policy=policy.default)
    check(s.get("state") == "done", f"new message: Betterbird says it was sent ({s})")
    check(m["from"] == "second@example.com" and sorted(m["to"]) == ["bob@example.org", "carol@example.org", "secret2@example.org", "secret@example.org"], f"new message: from the address you chose, to exactly those people ({m['from']}, {m['to']})")
    check(b"ecret" not in m["data"].split(b"\r\n\r\n")[0] and msg["Bcc"] is None, "new message: Bcc recipients are nowhere in what the others get")
    check(msg["Subject"] == "Grüße from the app" and str(msg["To"]) == '"Bob, Jr" <bob@example.org>' and "Zoë" in str(msg["Cc"]) and str(msg["From"]) == "Second <second@example.com>", f"new message: subject and names ({msg['Subject']}, {msg['To']}, {msg['Cc']})")
    page = msg.get_body(("html",))
    check(page and "color:#c00000" in page.get_content() and "cid:" in page.get_content() and "Hello Bob" in msg.get_body(("plain",)).get_content(), "new message: formatting, picture and a plain-text version")
    files = [(p.get_filename(), len(p.get_payload(decode=True))) for p in msg.walk() if p.get_content_disposition() == "attachment"]
    check(files == [("résumé.txt", 200000)], f"new message: the attachment is whole ({files})")
    check(msg["X-Priority"] == "2 (High)" and msg["Disposition-Notification-To"] and any("NOTIFY" in o for o in m["opts"]), f"new message: priority, read receipt and delivery notice ({m['opts'][-1:]})")
    rows, sent = [], ""
    for _ in range(80):
        pid = [p["id"] for p in call("state")["settings"]["profiles"] if "me@example.com" in p.get("addresses", [])]   # made for this Betterbird account
        rows = call(f"messages?account={pid[0]}&limit=9")["rows"] if pid else []
        sent = (mail / "Sent").read_text(errors="replace") if (mail / "Sent").exists() else ""
        if any("Lunch" in r["subject"] for r in rows) and "from the app" in str([r["subject"] for r in call(f"messages?account={pid[0]}&folder=sent&limit=9")["rows"]]):
            break
        time.sleep(1)
    check("\nBcc: Very Secret <secret@example.org>," in sent.replace("\r", ""), "new message: the copy in Sent has the Bcc line")
    check(bool(rows), "mail in Betterbird is synced into the app" + ("" if rows else f": {call('state')['betterbird']}"))
    check("from the app" in str([r["subject"] for r in call(f"messages?account={pid[0]}&folder=sent&limit=9")["rows"]]), "the sent copy comes back into the app")
    lunch = next((r["id"] for r in rows if "Lunch" in r["subject"]), 0)
    if lunch:
        w = call(f"write/start?kind=reply&id={lunch}")
        check(w["from"] == "me@example.com" and [p["addr"] for p in w["to"]] == ["friend@example.org"] and "Shall we have lunch?" in w["quote"], "reply: starts with the right people and the original quoted")
        s, m = send("reply", kind="reply", ref_id=lunch, **{"from": w["from"]}, to=w["to"], cc=[], bcc=[], subject=w["subject"], html="<p>Yes, gladly.</p>" + w["quote"])
        msg = email.message_from_bytes(m["data"], policy=policy.default)
        check(s.get("state") == "done" and m["to"] == ["friend@example.org"] and msg["In-Reply-To"] == "<lunch-1@example.org>" and msg["Subject"] == "Re: Lunch on Friday", f"reply: sent to the sender, in the same conversation ({m['to']}, {msg['In-Reply-To']})")
        check("> Shall we have lunch?" in msg.get_body(("plain",)).get_content(), "reply: with the original quoted")
        w = call(f"write/start?kind=forward&id={lunch}")
        s, m = send("forward", kind="forward", ref_id=lunch, **{"from": w["from"]}, to=[{"addr": "bob@example.org"}], subject=w["subject"], html="<p>See below.</p>" + w["quote"])
        check(s.get("state") == "done" and m["to"] == ["bob@example.org"] and b"Forwarded Message" in m["data"], "forward: sent with the original")
    check(not any(x.startswith("CREATED") for x in LOG) and set(windows()) <= before, f"no window opened in Betterbird ({[x for x in LOG if x.startswith('CREATED')]}, {set(windows()) - before})")
    s, m = send("refused", kind="new", **{"from": "me@example.com"}, to=[{"addr": "nobody@refused.example"}], subject="No", html="x")
    check(s.get("state") == "failed" and "could not send" in s.get("message", "") and not m["data"], f"a message the server refuses is reported as not sent ({s})")

    # ----- changes in the mailbox -----
    def change(path, **body):
        cid, t0, s = call(path, body)["id"], time.time(), {}
        while time.time() - t0 < 60 and s.get("state") not in ("done", "partly", "failed", "unknown"):
            time.sleep(0.25)
            s = call("mailbox/status?id=" + cid)
        print(f"  {path} {body}: {s['state']} {s['message']} after {time.time() - t0:.1f} s", flush=True)
        return s
    if lunch:
        where = lambda: next(r["folder"] for r in call(f"messages?account={pid[0]}&all=1&limit=50")["rows"] if r["id"] == lunch)
        kept = lambda name: "Subject: Lunch on Friday" in ((mail / name).read_text(errors="replace") if (mail / name).exists() else "")
        check(call("mailbox")["on"] is False and not kept("Trash"), "changes in the mailbox are off by default")
        call("mailbox/option", {"on": True, "confirmed": True})
        s = change("mailbox/change", action="trash", ids=[lunch], confirmed=True)
        check(s["state"] == "done" and where() == "trash" and kept("Trash"), "delete moves the email to Betterbird's Trash")
        s = change("mailbox/undo", id=s["id"])
        check(s["state"] == "done" and s["changed"] == 1 and where() == "inbox", "undo brings it back")
        s = change("mailbox/change", action="archive", ids=[lunch])
        check(s["state"] == "done" and where() == "archive", "archive")
        s = change("mailbox/undo", id=s["id"])
        check(s["state"] == "done" and s["changed"] == 1 and where() == "inbox", "undo of archive")
        s = change("mailbox/change", action="read", ids=[lunch])
        check(s["state"] == "done" and s["changed"] == 1, "mark as read")
    bb.kill()
    app.kill()
    print(f"{len(FAILS)} check(s) FAILED" if FAILS else "Betterbird checks: all good")
    return 1 if FAILS else 0


if __name__ == "__main__":
    if os.name != "nt":
        sys.exit("Windows only")
    sys.exit(main())
