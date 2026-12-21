# Installing Email Sorter

Three ways, from easiest to most hands-on. All of them keep your mail exports read-only and put nothing system-wide.

| | Windows installer | Python installer | Run from the folder |
|---|---|---|---|
| Needs Python | No (it brings its own) | Yes, 3.9 or newer | Yes, 3.9 or newer |
| OS | Windows 10/11 | Windows, macOS, Linux | Windows, macOS, Linux |
| Shortcut, no terminal | Yes | Yes | No |
| Native window | Yes (WebView2) | Windows only | Browser app window |
| Where it goes | `%LOCALAPPDATA%\EmailSorter` | Windows `%LOCALAPPDATA%\EmailSorter`, macOS `~/Applications/Email Sorter`, Linux `~/.local/share/email-sorter` | where you unzipped it |

## 1. Windows installer (recommended)

1. Download `EmailSorter-Setup-<version>.exe` from the [latest release](../../../releases/latest).
2. Double-click it. If Windows shows **Windows protected your PC**, press **More info**, then **Run anyway**. (The installer is not code-signed. Each release also lists a SHA-256 checksum in `SHA256SUMS.txt` so you can verify the download: `certutil -hashfile EmailSorter-Setup-<version>.exe SHA256`.)
3. Read the privacy note and the license, press **Next**.
4. Keep the folder (it is in your own user folder, so no administrator password is asked) and choose whether to make a desktop shortcut.
5. Press **Install**, then **Finish** with *Open Email Sorter* ticked.

The first screen offers a PIN. A PIN encrypts everything the app stores (see the README). You can choose **Not now** and turn it on later in **Settings > Security**.

![First screen: PIN offer](screenshots/01-pin-offer.png)

Then add your mailbox in **Profiles**:

![Profiles](screenshots/02-profiles.png)

Press **Quick run** on a profile and watch the steps:

![Import and sort](screenshots/03-profile-open.png)

**Updating.** Run the newer `Setup.exe`. It closes nothing by force: if the app is open it asks you to quit it first. Your `data` folder, settings, PIN and your own rules are kept; the built-in rule files are copied to `backups\config-before-setup-<time>\` before they are replaced, so a file you edited by hand is never lost. Or from inside the app: **Settings > Update > Check for updates**. It asks GitHub for the newest release (only when you press the button), downloads its Setup.exe, checks it against the release's `SHA256SUMS.txt`, closes the app and runs the installer, which opens the app again when it is done. The test edition follows the test releases.

**Uninstalling.** Windows **Settings > Apps > Email Sorter > Uninstall**. First it offers to **save a copy of your data** (database, settings, rules, reports, backups) into a folder you pick; the copy goes in a new dated folder with a short read-me, and the fake demo mail is left out. Then it asks whether to delete your data too (default **No**, and it asks twice). Your mail export folders are never inside the install folder and are never touched.

## 2. Python installer (any OS)

Use this on macOS and Linux, or on Windows if you do not want the bundled Python.

1. Install Python 3.9 or newer from [python.org](https://www.python.org/downloads/) (Windows: tick **Add Python to PATH**). On Debian/Ubuntu also `sudo apt install python3-venv`.
2. Download and unzip `email_sorter-<version>.zip` from the release (or `git clone` this repository).
3. Run the installer:
   - **Windows:** double-click `Install.bat`
   - **macOS:** double-click `Install.command` (first time: right-click, **Open**)
   - **Linux:** `./Install.sh`
4. It copies the app to your user folder, builds a private Python environment there (internet needed once, to download `cryptography` and `anthropic`; on Windows also `pywebview`), makes a desktop and menu launcher and opens the app.

To remove the launchers: `./Install.sh --uninstall` (Windows: `python app\install.py --uninstall`). It asks before deleting the installed folder.

## 3. Run from the folder (no install)

Unzip, then double-click `Start.bat` (Windows) or `Start.command` (macOS), or run `./Start.sh` (Linux). A terminal window stays open while the app runs; closing it stops the app. The packages go into a private `.venv` folder inside `app`.

## Where your data lives

Inside the install folder: `data/` (database, log), `output/` (reports and filter files), `config/` (settings, your rules), `backups/`. Back up with **Tools > Backup** (encrypted file you choose the passphrase for).

![Tools](screenshots/08-tools.png)

## Optional: local AI and Betterbird

- Local AI replies and the AI sort step: install [Ollama](https://ollama.com/), then **Settings > AI** and **Settings > Writing mail**.
- Live sync of new mail: [BETTERBIRD.md](BETTERBIRD.md).

## Troubleshooting

| Problem | What to try |
|---|---|
| Nothing opens after clicking the shortcut | Open `data\app.log` in the install folder. **Settings > App > Show the console window** shows messages live. |
| "Email Sorter is still running" during setup | Press **Quit** (top right of the app), or end `pythonw.exe` in Task Manager, then press **Retry**. |
| Window has the browser look instead of its own title bar | The native component (WebView2) was not available. **Settings > App > Window style** can switch. It still works. |
| macOS says the app is from an unidentified developer | Right-click `Install.command` > **Open** once. |
| Linux: `venv` or `ensurepip` error | `sudo apt install python3-venv` |
| "Could not download" during Python install | The install needs internet once. Everything except the Claude API step works without the packages. |
| Forgot the PIN | There is no recovery by design. See the PIN section of the [user guide](USER-GUIDE.md). Your exports are untouched, so import again. |
