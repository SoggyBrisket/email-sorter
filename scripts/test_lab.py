"""Checks the two editions and the test lab. Needs Node 18+.   python scripts/test_lab.py

1. The standard zips leave out the test files; the test zips have them.
2. The standard app starts and answers "test edition only" for the lab.
3. In the test edition the fake Betterbird runs the real add-on against a real app: first sync, new mail by event,
   catch-up after a restart, a reply into the fake Sent folder, and clean-up.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PORT_STD, PORT_TEST = 8871, 8872


def extract(zipfile_path, dest):
    with zipfile.ZipFile(zipfile_path) as z:
        z.extractall(dest)
    return Path(dest) / "email_sorter"


def start(app, port):
    env = dict(os.environ, SORTER_PORT=str(port))
    p = subprocess.Popen([sys.executable, "-c", "import server; server.main(open_browser=False)"], cwd=app, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    key = None
    for _ in range(100):
        line = p.stdout.readline()
        if "?k=" in line:
            key = line.split("?k=")[1].split()[0]
            break
    if not key:
        p.kill()
        raise SystemExit("the app did not start")
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/auth/launch", json.dumps({"key": key}).encode(),
                                 {"Content-Type": "application/json", "X-Requested-With": "sorter", "Origin": f"http://127.0.0.1:{port}"})
    with urllib.request.urlopen(req) as r:
        cookie = r.headers["Set-Cookie"].split(";")[0]
    return p, cookie


def get(port, cookie, path):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/{path}", headers={"Cookie": cookie})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main():
    work = Path(tempfile.mkdtemp(prefix="labtest-"))
    bad = []
    zips = work / "zips"
    subprocess.check_call([sys.executable, str(REPO / "scripts" / "make_zip.py"), str(zips)], stdout=subprocess.DEVNULL)
    ver = (REPO / "app" / "VERSION").read_text().strip()
    std = extract(zips / f"email_sorter-{ver}.zip", work / "std") / "app"
    tst = extract(zips / f"email_sorter-{ver}-test.zip", work / "tst") / "app"
    names = [x.strip() for x in (REPO / "app" / "test_files.txt").read_text().splitlines() if x.strip() and not x.startswith("#")]
    for n in names:
        if (std / n).exists():
            bad.append(f"standard zip still has {n}")
        if not (tst / n).exists():
            bad.append(f"test zip is missing {n}")
    print("zips:", "ok" if not bad else bad)
    # standard edition: starts, lab refused
    p, cookie = start(std, PORT_STD)
    try:
        code, body = get(PORT_STD, cookie, "testlab/config")
        if code != 404:
            bad.append(f"standard edition answered the test lab with {code}")
        code, body = get(PORT_STD, cookie, "state")
        if body.get("app", {}).get("edition") != "standard":
            bad.append("standard edition does not report itself as standard")
    finally:
        p.kill()
    # test edition: the fake Betterbird end to end
    p, cookie = start(tst, PORT_TEST)
    try:
        code, body = get(PORT_TEST, cookie, "state")
        if body.get("app", {}).get("edition") != "test":
            bad.append("test edition does not report itself as test")
        # plain settings; the fake Betterbird only records what it is told to send
        cfg = tst / "config" / "settings.json"
        cfg.write_text(json.dumps({}))
        node = ["node", str(REPO / "scripts" / "lab_e2e.js"), f"http://127.0.0.1:{PORT_TEST}", cookie, str(tst / "web" / "testlab_worker.js"), str(tst / "betterbird_addon")]
        a = subprocess.run(node + ["a"], capture_output=True, text=True, timeout=120)
        print(a.stdout, a.stderr[-600:])
        # Betterbird is closed now; 4 messages arrive; then it is opened again (a new process = a fresh add-on)
        req = urllib.request.Request(f"http://127.0.0.1:{PORT_TEST}/api/testlab/new", json.dumps({"count": 4, "silent": True}).encode(),
                                     {"Content-Type": "application/json", "X-Requested-With": "sorter", "Origin": f"http://127.0.0.1:{PORT_TEST}", "Cookie": cookie})
        urllib.request.urlopen(req).read()
        b = subprocess.run(node + ["b"], capture_output=True, text=True, timeout=120)
        print(b.stdout, b.stderr[-600:])
        if a.returncode or b.returncode:
            bad.append("the fake Betterbird run failed")
        # every list and page the app reads answers (a slip in one of them once broke it without any other test noticing)
        acct = urllib.parse.quote(get(PORT_TEST, cookie, "state")[1]["settings"]["profiles"][0]["id"])
        for path in ("state", "messages", "risk", "risk/breaches", "labels", "senders", "fs", "themes", "reports", "rules", "coverage", "config/files", "contacts?q=te&", "write/start?kind=new&", "send/status", "drafts",
                     "reply/user-templates", "tools/senders", "tools/removed", "tools/duplicates", "tools/attachments", "tools/digest", "tools/selfcheck", "aliases", "services", "links", "calendar?from=2026-01-01&to=2026-01-31&"):
            code, body = get(PORT_TEST, cookie, path + ("" if "?" in path else "?") + "account=" + acct)
            if code != 200:
                bad.append(f"GET {path} answers {code}: {body.get('error')}")
    finally:
        p.kill()
        shutil.rmtree(work, ignore_errors=True)
    print("FAILED: " + "; ".join(bad) if bad else "editions and test lab: all good")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
