# Before you upload, and how to make the .exe

## A. Before the first upload

**Fill in your details (5 minutes)**
- [x] GitHub name `SoggyBrisket` is filled in (license, installer, developer notes). The docs assume the repository is named `email-sorter`; if you pick another name, change it in `docs/DEVELOPING.md` and `installer/windows/EmailSorter.iss`.
- [x] **License text:** `LICENSE` holds the official, unmodified AGPL-3.0 text. `python scripts/fetch_license.py --check` confirms it, and CI and the release build run the same check.
- [x] Licensing model: AGPL-3.0-only, with commercial licenses sold by you (`docs/COMMERCIAL-LICENSE.md`) and a contributor agreement (`docs/CLA.md`). Both documents are plain-language and not lawyer-reviewed; have a lawyer look before you sign the first commercial deal.
- [ ] Later: add your licensing contact to `docs/COMMERCIAL-LICENSE.md` (it currently says one will be added).

**Check nothing personal is in the folder**
- [ ] `app/config/settings.json`, `vault.json`, `app/data/`, `app/output/`, `app/backups/` must not exist (the `.gitignore` also blocks them).
- [ ] Search the folder for your own addresses and names (`grep -ri "yourname"` or your editor's search).
- [ ] Look at every picture in `docs/screenshots/`: all are from the fake demo mailbox. Keep it that way.

**Create the repository and push**
- [ ] On github.com: New repository named `email-sorter`, public, with no README, license or .gitignore (they already exist; GitHub will detect the AGPL-3.0 from `LICENSE`).
- [ ] In the unzipped `email-sorter` folder:
  ```
  git init -b main
  git add .
  git commit -m "First release"
  git remote add origin https://github.com/SoggyBrisket/email-sorter.git
  git push -u origin main
  ```
- [ ] Repository page: add a description and topics (`email`, `proton-mail`, `gmail`, `thunderbird`, `privacy`, `python`).
- [ ] Settings > Code security: turn on private vulnerability reporting (the SECURITY file points to it).
- [ ] Actions tab: confirm the **CI** run is green on Linux, Windows and macOS. Fix anything red first.

**Test what I could not test (needs your Windows PC)**
- [ ] Build the installer (section B) and install it on a clean Windows 10/11 machine or VM: shortcut, no terminal window, window opens, resize and the title bar buttons work.
- [ ] Upgrade test: install the same `.exe` over an older install and check your data, PIN and rules are still there.
- [ ] Uninstall test: answer No (data stays), then run it again and answer Yes twice (data goes). Export folders must be untouched.
- [ ] Betterbird: install the add-on from the `.xpi`, pair it, check new mail appears within seconds, test reply.
- [ ] Open items from before: "Open Betterbird hidden", the zero-rule-hits report, the new-mail timing status line.

**Nice to have**
- [ ] Take screenshots of the installer wizard and the Betterbird add-on options (blur real addresses), save them in `docs/screenshots/`, add them to `docs/INSTALL.md` and `docs/BETTERBIRD.md`.
- [ ] Add a `CODE_OF_CONDUCT.md` if you expect outside contributors (GitHub offers a template).
- [ ] Later: code-sign the installer to remove the SmartScreen warning (needs a certificate you buy).

## B. How to make the .exe

The installer is built from `installer/windows/build.ps1` and `EmailSorter.iss`. It bundles Python 3.14 and every package, so the person who installs it needs nothing else. Two ways to build it.

### Option 1: let GitHub build it (easiest, nothing to install)

1. Push the repository (section A).
2. Check that `app/VERSION` is the version you want, for example `2026.12.20.1`.
3. Tag and push the tag. The tag must be `v` plus the version exactly:
   ```
   git tag v2026.12.20.1
   git push origin v2026.12.20.1
   ```
4. Open the repository's **Actions** tab, then the **Release** run. It takes about 5 to 10 minutes.
5. When it finishes, the **Releases** page has two releases: **Email Sorter 2026.12.20.1** (marked Latest: `EmailSorter-Setup-2026.12.20.1.exe`, the two zips, the Betterbird add-on and `SHA256SUMS.txt`) and, separately, **Test edition 2026.12.20.1** (marked Pre-release, tag `test-v2026.12.20.1`: the `-Test` installer, the `-test` zips, the add-on and its own `SHA256SUMS.txt`).

To try a build without publishing: Actions > Release > **Run workflow**. The files appear as downloadable artifacts on that run.

### Option 2: build on your own Windows PC

You need: Windows 10/11, internet, [Python 3.14](https://www.python.org/downloads/) (tick *Add Python to PATH*), and [Inno Setup 6](https://jrsoftware.org/isdl.php).

1. Open PowerShell in the repository folder (the one that has `app` and `installer`).
2. Run:
   ```
   powershell -ExecutionPolicy Bypass -File installer\windows\build.ps1
   ```
3. It stages the app, downloads the Python 3.14 embeddable package, installs the packages into it, runs the rule tests and an import check with that bundled Python, builds the Betterbird add-on file, then calls Inno Setup.
4. The result is `dist\EmailSorter-Setup-<version>.exe`.

### If the build fails

| Message | Cause and fix |
|---|---|
| `Inno Setup 6 not found` | Install Inno Setup 6, then run again. |
| `pip install failed` | No internet, or a package has no Windows wheel for Python 3.14. Read the line above the error. |
| `the bundled Python cannot import its packages` | Open `build\stage\python\python312._pth`: it must list `..` and `Lib\site-packages` and `import site`. |
| `rule tests failed` | Run `python app/tests/run_cases.py` and fix the cases it names. |
| Inno compile error in `[Code]` | The message gives a line number in `EmailSorter.iss`. Send it to me and I will fix it. I could not compile the script here. |
| Tag does not match VERSION (GitHub) | Delete the tag (`git tag -d v... && git push origin :refs/tags/v...`), fix `app/VERSION` or the tag, push again. |

### After the build

- [ ] Check the checksum on the downloaded file: `certutil -hashfile EmailSorter-Setup-<version>.exe SHA256` and compare with `SHA256SUMS.txt`.
- [ ] Run the tests in the "needs your Windows PC" list above.
- [ ] Edit the release notes on GitHub: say that the installer is unsigned (SmartScreen: More info > Run anyway).

### Signing updates (do this once; strongly recommended)

Without it, the app's updater trusts whatever is in your GitHub releases. Someone who gets into your GitHub account, or a leaked token, could then put a harmful installer in front of everyone who presses **Download and install**. With a signing key the app only runs installers whose checksums were signed with your private key.

1. On your PC, in the repository folder (the installed app's own Python has what is needed):
   `%LOCALAPPDATA%\EmailSorter\python\python.exe scripts\update_key.py new %USERPROFILE%\Documents\email-sorter-signing-key.txt`
   It writes the private key into that file and adds the public key to `app/update_key.txt`.
2. GitHub > the repository > Settings > Secrets and variables > Actions > New repository secret: name `UPDATE_SIGNING_KEY`, value = the text of the private key file.
3. Keep a copy of the private key file offline (a USB stick, a password manager). Never commit it, never send it to anyone.
4. Commit `app/update_key.txt` with your next version. From that version on, installed apps refuse unsigned releases, and the Release workflow stops if the secret is missing.

If you lose the key, people have to install one version by hand. To change it, release one version signed with the old key whose `update_key.txt` lists both.

**Also on GitHub:** Settings > General > Releases > turn on release immutability (published files can then no longer be swapped), and use two-factor sign-in with a passkey.

### Releasing again later

Change `app/VERSION`, add a line to `docs/CHANGELOG.md`, commit, tag `v<version>`, push the tag.
