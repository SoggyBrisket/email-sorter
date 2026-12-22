"""Windows only: the real Betterbird with the real add-on and the real app.   python scripts/win_betterbird_check.py <betterbird.exe> [folder for screenshots]

Makes a throw-away Betterbird profile (one local account, one message, no server), pairs the add-on, and asks the app to open the write window for
a new message and for a reply. Checks what Betterbird really has: recipient, sender, text, size, place and colours. Nothing can be sent: there is no server.
"""
import ctypes
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from ctypes import wintypes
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


def main():
    exe, shots = sys.argv[1], Path(sys.argv[2] if len(sys.argv) > 2 else ".")
    shots.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="es-bb-"))
    shutil.copytree(REPO / "app", work / "app", ignore=shutil.ignore_patterns("data", "output", "__pycache__", ".venv", "python"))
    (work / "app" / "config" / "settings.json").write_text(json.dumps({"betterbird": {"token": "real-betterbird-test"}, "security": {"skip_setup": True}}))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Listener)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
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
             "mail.smtpservers": "smtp1", "mail.smtp.defaultserver": "smtp1", "mail.smtpserver.smtp1.hostname": "127.0.0.1", "mail.smtpserver.smtp1.port": 9,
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
            if f.name == "background.js":   # what the shipped add-on ignores as "only cosmetic" is reported here
                text = text.replace("catch (e) { /* only cosmetic */ }", "catch (e) { " + tell.replace("X", '"COSMETIC " + e') + " }")
            z.writestr(f.name, text)
        z.writestr("seed.js", 'messenger.storage.local.set({token:"real-betterbird-test"});'
                   'async function dump(id){for(const t of await messenger.tabs.query({windowId:id})){const d=await messenger.compose.getComposeDetails(t.id),w=await messenger.windows.get(t.windowId),th=await messenger.theme.getCurrent(t.windowId);'
                   + tell.replace("X", 'JSON.stringify({win:w,from:d.identityId,to:d.to,cc:d.cc,subject:d.subject,files:(await messenger.compose.listAttachments(t.id)).map(a=>a.name),body:d.body,theme:th&&th.colors})') + '}}'
                   'messenger.windows.onCreated.addListener(w=>{' + tell.replace("X", '"CREATED "+w.type+" "+w.id') + ';setTimeout(()=>dump(w.id),6000)});'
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
        if st["compose_ready"] and st["identities"]:
            break
    check(st["compose_ready"], f"the add-on runs in Betterbird and is paired (add-on {st.get('addon')})")
    check([i["email"] for i in st["identities"]] == ["me@example.com", "second@example.com"], f"the app knows the addresses Betterbird can send from: {st['identities']}")
    time.sleep(6)
    print("  betterbird:", LOG)
    shot("0-main")
    look = {"dark": False, "colors": {"ground": "#eceff3", "panel": "#ffffff", "panel2": "#f5f7fa", "ink": "#1a2530", "muted": "#5b6b7b", "rule": "#d4dbe3", "accent": "#2457c5", "accent-ink": "#ffffff", "accent-soft": "#dde7fb"},
            "rect": {"left": 60, "top": 40, "width": 880, "height": 600}}
    dark = {"dark": True, "colors": dict(zip(look["colors"], ("#11151b", "#181e26", "#1f2630", "#e4e9ef", "#92a0b0", "#2c3643", "#6d9bff", "#0b1220", "#22324f"))), "rect": {"left": 100, "top": 60, "width": 820, "height": 620}}

    def ask(path, body, name):
        LOG.clear()
        before, t0 = windows(), time.time()
        cid, s = call(path, body)["id"], {}
        early = None
        while time.time() - t0 < 60 and s.get("state") not in ("done", "failed"):
            time.sleep(0.25)
            s = call("reply/status?id=" + cid)
            if early is None and any(t.startswith("Write") and t not in before for t in windows()):
                early = time.time() - t0
                shot(name + "-early")
        check(s.get("state") == "done", f"{name}: {s.get('message')} (window after {early and round(early, 1)} s) {s.get('events')}")
        time.sleep(8)
        shot(name)
        for x in LOG:
            print("  betterbird:", x[:900])
        new = {t: r for t, r in windows().items() if t.startswith("Write") and t not in before}
        print("  window:", new)
        got = [json.loads(x) for x in LOG if x.startswith("{")]
        return next(iter(new.values()), None), got[-1] if got else {}
    r, d = ask("compose", {"from": "second@example.com", "to": "bob@example.org", "body": "", "look": look}, "new-light")
    check(d.get("to") == ["bob@example.org"] and d.get("from") == "id2", f"new message: goes to who you typed, from the address you chose ({d.get('to')}, {d.get('from')})")
    check(r and abs(r[2] - 880) < 30 and abs(r[3] - 600) < 30 and abs(r[0] - 60) < 20 and abs(r[1] - 40) < 20, f"new message: the window has the size and place asked for {r}")
    rows = []
    for _ in range(60):
        pid = [p["id"] for p in call("state")["settings"]["profiles"] if "me@example.com" in p.get("addresses", [])]   # made for this Betterbird account
        rows = call(f"messages?account={pid[0]}&limit=5")["rows"] if pid else []
        if rows:
            break
        time.sleep(1)
    check(bool(rows), "the message in Betterbird was synced into the app" + ("" if rows else f": {call('state')['betterbird']}"))
    if rows:
        r, d = ask("reply", {"id": rows[0]["id"], "kind": "reply", "body": "Yes, gladly.", "look": dark}, "reply-dark")
        check("friend@example.org" in str(d.get("to")) and "Yes, gladly." in str(d.get("body")), f"reply: addressed to the sender, with your text ({d.get('to')})")
        check("have lunch?" in str(d.get("body")), "reply: the original message is quoted")
        check(r and abs(r[2] - 820) < 30 and abs(r[3] - 620) < 30, f"reply: the window has the size asked for {r}")
        check((d.get("theme") or {}).get("toolbar") == "#181e26", "reply: the window has the app's dark colours")
        check("<style" not in str(d.get("body")) and "#181e26" not in str(d.get("body")), "reply: the colours of the window are not part of the message")
        r, d = ask("reply", {"id": rows[0]["id"], "kind": "forward", "to": "bob@example.org", "body": "See below.", "html": "<p>See <b>below</b>.</p>", "look": look,
                             "attachments": [{"name": "note.txt", "type": "text/plain", "b64": "aGVsbG8="}]}, "forward")
        check("bob@example.org" in str(d.get("to")) and "<b>below</b>" in str(d.get("body")) and "note.txt" in str(d.get("files")), f"forward: recipient, text and attachment are there ({d.get('to')}, {d.get('files')})")
    bb.kill()
    app.kill()
    print(f"{len(FAILS)} check(s) FAILED" if FAILS else "Betterbird checks: all good")
    return 1 if FAILS else 0


if __name__ == "__main__":
    if os.name != "nt":
        sys.exit("Windows only")
    sys.exit(main())
