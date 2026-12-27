"""Takes the screenshots in docs/screenshots/ from the built-in FAKE demo mailbox (never real mail).

    pip install playwright && playwright install chromium     (once; only for making screenshots)
    python scripts/screenshots.py [output folder]

It copies the app to a temporary folder, starts it there on a spare port, creates the demo data, runs the quick sort and
saves the pictures. Your own data folder is not touched.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
APP = REPO / "app"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "docs" / "screenshots"
SKIP = shutil.ignore_patterns(".git", ".github", "build", "dist", ".venv", "python", "data", "output", "backups", "__pycache__", "docs", "installer", "scripts")
PORT = int(os.environ.get("SHOT_PORT", "8791"))
W, H = 1360, 820

JS_API = """async ([path, body]) => { const r = await fetch('/api/' + path, {method: body == null ? 'GET' : 'POST',
  headers: {'X-Requested-With': 'sorter', 'Content-Type': 'application/json'}, body: body == null ? undefined : JSON.stringify(body)});
  return await r.json(); }"""


def main():
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="es-shots-"))
    app = work / "app"
    shutil.copytree(APP, app, ignore=SKIP)
    rules = app / "config" / "rules_user.json"
    rules.write_text('{"rules": []}')
    env = dict(os.environ, SORTER_PORT=str(PORT), PYTHONIOENCODING="utf-8", SORTER_NO_BROWSER="1")
    srv = subprocess.Popen([sys.executable, "-c", "import server; server.main(open_browser=False)"], cwd=app, env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    url = None
    for line in srv.stdout:
        m = re.search(r"(http://127\.0\.0\.1:\d+/\?k=\S+)", line)
        if m:
            url = m.group(1)
            break
    if not url:
        raise SystemExit("the app did not start")
    exe = os.environ.get("CHROME_PATH")
    try:
        with sync_playwright() as pw:
            args = ["--no-sandbox"] if os.environ.get("NO_SANDBOX") else []     # only needed when running as root (a container)
            b = pw.chromium.launch(executable_path=exe, args=args) if exe else pw.chromium.launch(args=args)
            page = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
            page.goto(url)
            page.wait_for_timeout(800)
            skip = page.get_by_text("Not now", exact=False)
            if skip.count():
                page.screenshot(path=str(OUT / "01-pin-offer.png"))
                skip.first.click()
                page.wait_for_timeout(500)
            api = lambda path, body=None: page.evaluate(JS_API, [path, body])
            print("demo", str(api("demo", {}))[:120])
            api("settings", {"betterbird": {"banner": False}})   # no "Betterbird is not open" strip in the pictures
            st = api("state")
            if "settings" not in st:
                raise SystemExit("state failed: " + str(st)[:200])
            for p in st["settings"]["profiles"]:
                for _ in range(120):   # one profile at a time: wait until the previous job is over
                    if not api("state").get("running_all") and not api("state").get("running"):
                        break
                    page.wait_for_timeout(500)
                r = api("run", {"account": p["id"], "step": "quick"})
                print("run", p["id"], r)
            for _ in range(240):   # up to two minutes
                st = api("state")
                if not st.get("running_all") and not st.get("running"):
                    break
                page.wait_for_timeout(500)
            page.wait_for_timeout(800)
            page.reload()
            page.wait_for_timeout(1200)

            def nav(label):
                """Click a menu item in the top bar; items that live under More or Advanced are found there."""
                if label == "Settings":
                    page.locator("#nav .nav-settings").click(timeout=8000)
                    return
                if label == "Urgent":
                    page.locator("#side .side-urgent").click(timeout=8000)
                    return
                pat = re.compile("^" + re.escape(label))
                btn = page.locator("#nav .nav-btn:not(.nav-more)", has_text=pat)
                if btn.count():
                    btn.first.click(timeout=8000)
                    return
                page.locator("#nav .nav-adv").click(timeout=8000)
                page.wait_for_timeout(200)
                item = page.locator(".adv-item", has_text=pat)
                if not item.count():
                    page.locator("#nav .nav-more").click(timeout=8000)
                    page.wait_for_timeout(200)
                    item = page.locator(".pop .pop-item", has_text=pat)
                item.first.click(timeout=8000)

            def shot(name, tab, action=None, wait=700):
                try:
                    nav(tab)
                except Exception:
                    page.screenshot(path="/tmp/fail.png"); raise
                page.wait_for_timeout(wait)
                if action:
                    action()
                    page.wait_for_timeout(900)
                page.screenshot(path=str(OUT / name))
                print("saved", name)

            def click(text, **kw):
                return lambda: page.get_by_role("button", name=text, **kw).first.click()

            def compose_new():
                page.locator(".nav-compose").click()
                page.wait_for_timeout(1200)
                page.keyboard.type("alice@example.org, bob@example.org,")
                page.get_by_role("link", name="Cc", exact=True).click()
                page.keyboard.type("carol@example.org,")
                page.locator(".modal input[aria-label=Subject]").fill("Lunch on Friday?")
                page.frame_locator("iframe.w-ed").locator("body").click()
                page.keyboard.type("Hi both, are you free for lunch on ")
                page.keyboard.press("Control+b")
                page.keyboard.type("Friday")
                page.keyboard.press("Control+b")
                page.keyboard.type("? I was thinking noon at the usual place:")
                page.keyboard.press("Enter")
                page.get_by_label("Bulleted list").click()
                page.keyboard.type("their new menu is attached")
                page.keyboard.press("Enter")
                page.keyboard.type("I can book a table for four")
                sample = Path(work) / "menu.pdf"
                sample.write_bytes(b"%PDF-1.4 demo file, not a real document\n")
                page.locator(".w-tools input[type=file]").set_input_files(str(sample))
                page.wait_for_timeout(500)

            shot("02-profiles.png", "Import and profiles")
            shot("02b-advanced.png", "Advanced")
            shot("03-profile-open.png", "Import and profiles", action=lambda: page.get_by_role("button", name="Open", exact=True).first.click(), wait=500)
            page.select_option("#nav select", index=1)      # the first profile (Proton): its demo mail has real conversations
            page.wait_for_timeout(800)
            shot("04-mail.png", "Inbox", action=lambda: page.locator(".msg-row", has=page.locator(".tcount")).first.click(), wait=1200)
            shot("04b-compose.png", "Inbox", action=compose_new, wait=600)
            page.locator(".modal.write .w-tools button", has_text="Discard").click()
            page.locator(".back:last-child button", has_text=re.compile("^Discard$")).click()
            page.wait_for_timeout(300)
            shot("05-rules.png", "Rules", action=click("Built-in rules"))
            shot("06-risk.png", "Urgent", action=lambda: page.locator(".risk-row").first.click(), wait=1000)
            shot("07-links.png", "Links")
            shot("08-tools.png", "Tools")
            shot("09-reports.png", "Reports", wait=1000)
            shot("10-settings.png", "Settings")
            shot("10b-settings-menu.png", "Settings", action=click("Menu", exact=True))
            nav("Inbox")
            page.wait_for_timeout(500)
            page.locator("#side .side-caret[aria-label^=Open]").first.click()
            page.wait_for_timeout(300)
            page.screenshot(path=str(OUT / "04c-categories.png"))
            print("saved 04c-categories.png")

            # the fake Betterbird: its own window (a second browser window here), signed in with a one-time link only this session can make
            if (APP / "testlab.py").exists():
                api("settings", {"betterbird": {"auto_create_profiles": True}})
                link = api("testlab/window", {})["url"]
                ctx2 = b.new_context(viewport={"width": 1180, "height": 780}, device_scale_factor=1)
                lab = ctx2.new_page()
                lab.goto(link)
                lab.wait_for_timeout(5000)
                lab.locator("#bb-list tr.mrow").nth(2).click()
                lab.wait_for_timeout(900)
                lab.locator("#bb-preview .acts button", has_text="Reply").click()
                lab.wait_for_timeout(1200)
                lab.screenshot(path=str(OUT / "11-fake-betterbird.png"))
                print("saved 11-fake-betterbird.png")
                ctx2.close()
            b.close()
    finally:
        srv.terminate()
        try:
            srv.wait(5)
        except Exception:
            srv.kill()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
