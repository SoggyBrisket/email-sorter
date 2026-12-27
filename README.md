# Email Sorter

**Sort a Proton or Gmail mailbox on your own computer, find the urgent mail, and get ready-to-paste filters. Nothing leaves your machine unless you choose it.**

Email Sorter reads an export of your mail (Proton Export Tool, Google Takeout, or `.eml` / `.mbox` files) or syncs live from [Betterbird](https://www.betterbird.eu/) / Thunderbird through a small add-on, sorts it into categories and subcategories with rules (and, only if you want, a local or cloud AI for what the rules miss), and writes the Proton Sieve filters or Gmail filter file that would keep your inbox sorted from now on.

![The mail window with a conversation open](docs/screenshots/04-mail.png)

All screenshots use the built-in **fake demo mailbox**. No real mail is shown anywhere in this repository.

## What it does

- **Sorts** mail into categories (Finance / Banking, Shopping, Accounts, Marketing, ...) with counts, using a big rule set you can edit. Your own rules always win, and mail you move by hand stays where you put it.
- **Urgent:** urgent mail from every category: account closures, sign-in alerts, bills due, fraud, expiring things, legal notices, and a grouped list of data-breach notices.
- **Filters:** writes Proton Sieve blocks and a Gmail `filters.xml`. **Nothing is applied for you**; you paste or import them yourself.
- **A small email client:** opens on your inbox with a top bar for everyday mail (folders, Calendar), an **Advanced** tab for the deeper features (import, rules, reports, tools) and a side bar for Urgent and your sorting categories (you choose what is in the bar, under **More**, under **Advanced**, or hidden in Settings > Menu), conversations, search, "Make rule..." and remote images blocked. A full write window for new messages, replies and forwards (formatting, pictures, tables, attachments, signatures, contacts, drafts, ready-made replies and a local reply AI). Emails go out through your Betterbird accounts without opening a Betterbird window, each one only after you confirmed it (add-on 1.15 or newer). The app never changes or deletes anything in your mailbox.
- **Calendar:** events and reminders kept on your computer, with Windows notifications that also come when the app is closed.
- **Many mailboxes:** several Gmail accounts, Proton with aliases nested under the main address, Outlook/other via Betterbird. Shows which online accounts are tied to an address, and which mail was moved from one address to another.
- **Betterbird add-on:** new mail is pushed to the app as it arrives (over HTTPS, signed, paired by a code).
- **Tools:** daily digest, bulk clean (hide noisy senders inside the app, show unsubscribe links), duplicates and attachments report, encrypted backup and restore, self-check.
- **Private by design:** listens on `127.0.0.1` only, optional PIN with AES-256-GCM encryption of everything it stores, export folders are read-only.

<table>
<tr>
<td><img src="docs/screenshots/04b-compose.png" alt="New message"><br><sub>The write window: formatting, contacts, attachments, signature</sub></td>
<td><img src="docs/screenshots/06-risk.png" alt="Urgent mail"><br><sub>Urgent: urgent mail from every category</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/03-profile-open.png" alt="Import and sort steps"><br><sub>Import and profiles: import, sort, optional AI step, reports</sub></td>
<td><img src="docs/screenshots/08-tools.png" alt="Tools"><br><sub>Tools: digest, bulk clean, backup, self-check</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/04c-categories.png" alt="Side bar with Urgent and the categories"><br><sub>Side bar: Urgent and the categories; the arrow opens the sub-categories</sub></td>
<td><img src="docs/screenshots/10b-settings-menu.png" alt="Settings, Menu"><br><sub>Settings > Menu: in the bar, under More, under Advanced or hidden, and the order</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/02b-advanced.png" alt="The Advanced tab"><br><sub>Advanced: the deeper features in one place</sub></td>
<td><img src="docs/screenshots/11-fake-betterbird.png" alt="The fake Betterbird window"><br><sub>Test edition: the fake Betterbird in its own window, running the real add-on</sub></td>
</tr>
</table>

## Install

Pick one. Full steps with troubleshooting are in **[docs/INSTALL.md](docs/INSTALL.md)**.

| You have | Do this |
|---|---|
| **Windows 10 / 11** (recommended) | Download `EmailSorter-Setup-<version>.exe` from [Releases](../../releases/latest) and run it. No Python needed, no administrator rights. It makes a desktop shortcut. |
| **Want to test without real mail** | The **test edition** is a separate download: in Releases, pick **Test edition <version>** (marked *Pre-release*) and download `EmailSorter-Setup-<version>-Test.exe`. It is the same app plus a Test lab (fake Betterbird and fake mail). It installs in its own folder next to the normal one and never touches its data. Do not use it for real mail. |
| **macOS or Linux** | Download `email_sorter-<version>.zip` from Releases, unzip, then run `./Install.sh` (macOS: double-click `Install.command`). Needs Python 3.9+. |
| **Any OS, just try it** | Unzip and run `Start.bat` / `Start.command` / `./Start.sh`. Nothing is installed; it makes a private `.venv` in the `app` folder. |
| **Developer** | `git clone`, then `python app/start.py`. See [docs/DEVELOPING.md](docs/DEVELOPING.md). |

Windows may show a blue "Windows protected your PC" (SmartScreen) page, because the installer is not code-signed. Press **More info > Run anyway**, or build the installer yourself from this repo (see DEVELOPING.md) so you know exactly what is in it.

## First run in five steps

1. Open **Email Sorter** from the desktop shortcut. Choose *Not now* or set a PIN when it offers one.
2. **Import and profiles > Add profile...** (The app opens there the first time. Once mail is imported it is under **Advanced**; Settings > Menu can move it into the bar.) Pick the kind (Proton, Gmail, ...) and the export folder. Press **Choose...** The folder is only read.
3. Press **Quick run**. It imports, sorts with rules and writes the reports (no AI, no network).
4. Look at the categories, open **Mail**, press **Make rule...** on any message to teach it.
5. Open **Urgent** for urgent mail and **Advanced > Reports** for your filter files.

Want to look around first? Use the **test edition** (see the table above): its **Tools > Test lab** makes fake mail and opens a **fake Betterbird in its own window**, next to the app: folders, a message list, a reading pane, Write / Reply / Forward windows and the real add-on, so you can try everything on a virtual machine with no real email.

More detail: **[docs/USER-GUIDE.md](docs/USER-GUIDE.md)**. Live sync from Betterbird: **[docs/BETTERBIRD.md](docs/BETTERBIRD.md)**.

## Privacy and safety

- Everything runs locally. The rule sorter never touches the network.
- The optional **Claude API** step sends sender addresses, a few subjects and short previews to Anthropic. It is off until you pick it. **Ollama** keeps the AI step on your computer.
- Your mailbox is only read, unless you switch on **changes in your mailbox** (Settings > Betterbird, off by default). Then the app can mark as read, archive, move and delete email through Betterbird when you press the button for it, with Undo. Delete means "move to Trash": nothing is ever deleted for good.
- Nothing is filtered outside the app and no mail is sent without you pressing Send and confirming who gets it.
- Every removal and every unsubscribe asks "Are you sure?".
- Security issues: see [SECURITY.md](.github/SECURITY.md).

## Project layout

```
README.md, LICENSE
Install.bat / Install.command / Install.sh   install with Python (Windows / macOS / Linux)
Start.bat / Start.command / Start.sh         run without installing
app/                                         the program
    server.py, engine.py, sorting.py, ...      Python standard library + SQLite
    web/                                       the interface (plain HTML, CSS, JavaScript)
    config/                                    built-in rules, risk patterns, themes
    betterbird_addon/                          the Betterbird / Thunderbird add-on
    tests/                                     rule regression cases
docs/                                        install guide, user guide, developer notes, screenshots
installer/windows/                           Inno Setup script and build script for Setup.exe
scripts/                                     release zips and screenshot tools
.github/                                     CI, release workflow, contributing, security policy
```

## Contributing

Issues and pull requests are welcome (contributions come with the permission in [docs/CLA.md](docs/CLA.md)): [CONTRIBUTING.md](.github/CONTRIBUTING.md). Please never post real mail or screenshots of it.

## License

[GNU AGPL-3.0](LICENSE). Free to use, change and share. If you distribute it, or run a modified copy as a service for others, you must give your users the full source under the same license. Closed-source or commercial use needs a separate license from the author: [docs/COMMERCIAL-LICENSE.md](docs/COMMERCIAL-LICENSE.md). Third-party packages keep their own licenses: [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md).
