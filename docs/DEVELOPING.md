# Developing and releasing

Python 3.9+ standard library for almost everything. `cryptography` (PIN), `anthropic` (optional Claude step) and, on Windows, `pywebview` (native window) are named in `requirements*.txt`; the exact versions with checksums that are really installed are in the `.lock` files next to them (each says at the top how it was made). Update a lock on purpose, read what changed, and run the tests.

## Run it

```
git clone https://github.com/SoggyBrisket/email-sorter.git
cd email-sorter
python app/start.py        # makes app/.venv, installs requirements, opens the app
# or, without the launcher:
cd app && SORTER_PORT=8765 python -c "import server; server.main(open_browser=False)"
```

The address with `?k=...` that it prints works for that run only. API calls need the header `X-Requested-With: sorter`.

## Two editions

Every release has a **standard** and a **test** edition built from the same code. The test edition also contains the files listed in `app/test_files.txt` (the Test lab). The standard build leaves them out: `scripts/make_zip.py` and `installer/windows/build.ps1 -Edition standard|test` both read that list, and the app shows the lab only when `testlab.py` is present. The test installer has its own name, install folder (`%LOCALAPPDATA%\EmailSorterTest`), id and taskbar id, so it can sit next to the normal one. The Release workflow publishes it as a separate pre-release (tag `test-v<version>`), so it is never mixed up with the normal download.

Test edition, **Tools > Test lab**:
- **Fake Betterbird.** A second program in its own window (`web/testlab.html`, `testlab_ui.js`, `testlab.css`), opened by the app with **Open the fake Betterbird window** (or the banner button when no real Betterbird is installed). It looks like a mail client (folders, message list, reading pane, Write / Reply / Forward windows, the add-on button with its badge, a status bar) plus a **test panel** (new mail arrives, close and reopen, sync, pairing, the add-on log). It signs in with a one-time link that only a signed-in app session can make (`auth.new_extra_key`, route `POST testlab/window`; it works with a PIN set) and opens as a separate Chromium app window with its own profile (`window.open_lab`), so it never counts as the app's own window (no heartbeat, no zoom: `NO_ALIVE` in `app.js`). Only one can be open (`navigator.locks`). Inside it, `web/testlab_worker.js` is a Web Worker that provides a fake `messenger` API over a made-up mailbox (`app/testlab.py`) and then loads the real `betterbird_addon/sign.js` and `background.js` unchanged; it also reports compose tabs to the page, which shows them as Write windows. Use it to try the first sync, new mail by event, closing and reopening Betterbird, and replies (a "sent" reply only lands in a fake Sent folder). Its two accounts end in `@lab.example`; **Remove fake Betterbird mail** deletes their profiles and mail.
- **Fake mail folders.** About 16,000 fake Proton emails and about 11,000 across two Gmail accounts, spread across categories like a real inbox (code in `app/demo.py`), written to `data/demo`.

`python scripts/test_security.py` runs the app for real on a free port and checks the web server, the PIN, the updater, hostile mail, backups and the pinned dependencies; `scripts/win_betterbird_check.py` (Windows) sends from the app through the real Betterbird to a small mail server in the script (CI does this too); `python scripts/test_single.py` (Linux, macOS) starts the app six times at once and checks one copy and one window remain; `node scripts/test_addon_link.js` checks that a program which takes over the app's port, or sits in between with its own certificate, gets nothing from the add-on (needs `openssl`). On Windows, `scripts/win_update_check.py` (install, update, rollback, downgrade) and `scripts/win_app_check.py` (open and close the app, start it many times at once, close the window while its page is busy, look for crashes, optionally with full page heap) run in the **Windows app** workflow. `ruff check app scripts` uses `ruff.toml`.

`python scripts/test_signin.py` checks the window for sign-in codes and links (`app/signin.py`): what it finds, what it calls fake and how old a mail may be; add a made-up mail there when one is missed or shown by mistake. `scripts/win_signin_check.py` opens the real window on Windows (**Windows app** workflow).

`python scripts/test_units.py` checks conversation keys, address and attachment validation, the finished email, the hand-over to the add-on and the background fill-in of old mail (no browser needed); `scripts/test_invites.py`, which it runs, has the checks for meeting invitations. `python scripts/test_lab.py` (needs Node 18+) builds both editions, checks the standard one has no test files and refuses the lab, then runs the fake Betterbird end to end against a real app. `node scripts/test_addon.js` checks how the add-on sends against a pretend Betterbird: once or not at all, whole, to exactly the people it says. `node scripts/test_changes.js` checks how it changes the mailbox: only what was asked, never deleting, and only looking after an interruption. `node scripts/test_addon_ids.js` checks that it names different emails with one Message-ID each, and copies once. `node scripts/test_open_mail.js` checks that clicking through mail quickly opens the last one clicked. `node scripts/test_menu.js` checks the standard menu and that an update leaves a menu the user arranged alone. CI runs all of them.

## Tests

```
python app/tests/run_cases.py    # every sender/subject case in tests/cases.json against the rules
python -m compileall -q app
node --check app/web/app.js      # and the other .js files
```

Add a case to `app/tests/cases.json` for every rule you add or change. CI runs all of this on Linux, Windows and macOS (`.github/workflows/ci.yml`).

## Rules of the house

- Export folders are read-only. Nothing is applied to a mailbox from outside the app.
- A mailbox is only changed when the person switched that on (`betterbird.mailbox_changes`, off by default, only through its notice) and pressed the button for that change. All of it goes through `changes.py` and `betterbird_addon/changes.js`. Nothing deletes for good, the add-on never gets the `messagesDelete` permission, and every change can be undone.
- Anything that deletes, hides, unsubscribes or sends asks "Are you sure?" first. Marking as read, archiving and moving in the mailbox act at once, because the notice was accepted and Undo is offered.
- The add-on and the app talk over HTTPS only, and nothing falls back to HTTP. The certificate (`addonlink.py`) is made at each start and its key is never saved. `betterbird_addon/link_api.js` accepts that one certificate, on 127.0.0.1 only, until Betterbird closes; it must never touch checks for anything else. The one exception is the test lab: a page in a browser cannot accept the certificate, so the test edition lets a signed-in window use the add-on calls over HTTP.
- No real mail, addresses or screenshots of real mail in the repository, issues or tests.
- Do not read and write the same file in one expression (a truncated file followed).

## Build the Windows installer

On Windows with [Inno Setup 6](https://jrsoftware.org/isdl.php) (`choco install innosetup`) and Python:

```
powershell -ExecutionPolicy Bypass -File installer\windows\build.ps1
```

It stages the app, downloads the python.org *embeddable* Python 3.14, installs the packages into it (exact versions and checksums from `installer/windows/requirements.lock`), runs the rule tests with the bundled Python, builds the Betterbird `.xpi`, and compiles `installer\windows\EmailSorter.iss` into `dist\EmailSorter-Setup-<version>.exe`.

How the bundled Python is picked up: `app/start.py` and `app/shortcut.py` use `<app>\python\python.exe` when it exists and skip the private `.venv` and pip. `app/updater.py` never touches `python\`.

**Installer status.** The scripts were written and checked for consistency, but a real Windows build has to be run once by you (the first CI run is that test). Things to look at on the first build: the Inno Setup compile, the "imports ok" line of the smoke test, a fresh install on a clean Windows VM, an upgrade over an older install, and the uninstall prompts.

## Build the other packages

```
python scripts/make_zip.py dist                          # email_sorter-<version>.zip and -test.zip (macOS / Linux / no installer)
cd app && python -c "import server; open('../dist/email-sorter-betterbird.xpi','wb').write(server.addon_package())"
python scripts/screenshots.py                            # needs: pip install playwright && playwright install chromium
```
## Make a release

The full checklist, including how to build the `.exe`, is in [RELEASE-CHECKLIST.md](RELEASE-CHECKLIST.md). In short:

1. Change `app/VERSION` (calendar style, four numbers: `2026.12.20.1`) and add a line to `docs/CHANGELOG.md`.
2. Commit, then `git tag v2026.12.20.1 && git push --tags`. The **Release** workflow checks the tag equals `v` + `app/VERSION`, runs the same checks as CI (a new step in `ci.yml` has to be added to `release.yml` too), builds the installer, the two zips and the add-on, writes `SHA256SUMS.txt` and creates the GitHub release.

Optional later: code-sign `Setup.exe` (removes the SmartScreen warning) by adding a signing step after the build.
