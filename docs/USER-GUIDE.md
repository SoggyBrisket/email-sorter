# Email Sorter: user guide

The front page is the [README](../README.md); [INSTALL.md](INSTALL.md) has the step-by-step install. The sections near the end ("Version ...") are the change history up to 2026.12.19.19.

Sorts a Proton or Gmail export into categories and subcategories, flags urgent mail, and writes the filters you
paste into Proton (Sieve) or import into Gmail (XML). Everything runs on your computer in a browser tab.
Your export folders are only ever read. Nothing in them is changed.

## Start it from the unpacked folder

- Windows: double-click `Start.bat`
- Mac: double-click `Start.command` (first time: right-click, Open)
- Linux: `./Start.sh`

You need Python 3.9 or newer. The first run makes a private environment in `.venv` and downloads what the app needs.
A browser tab opens at `http://127.0.0.1:<port>/?k=...`. The app only listens on your own computer. The `?k=` part is a
one-time key printed in the start window; it changes every run, and without it (or the PIN) the page shows no data. If you close
the tab, use the address printed in the window again.

## How to use it

1. Open **Import and profiles** (under **More** in the top bar): one profile per mailbox (Proton, any number of Gmail accounts, Outlook, Betterbird). Add a profile, press
   Choose and pick its export folder (Proton: the Export Tool folder with `.eml` and `.metadata.json` files. Gmail: the Takeout
   folder or an `.mbox` file. Outlook / other: a folder of `.eml` or `.mbox` files). The profile picker at the left of the top bar shows one profile or all.
2. Press **Quick run**. It imports, sorts with rules (no AI) and writes the reports.
3. Look at the categories with counts (the side bar on the left). Click one to read that mail in **Mail**. From now on the app opens on your inbox.
4. In **Mail**, press **Make rule…** on any message. The dialog shows how many emails the rule would catch, and re-sorts
   straight away when you save. Your rules always win, and mail you moved by hand stays where you put it.
5. **Urgent** (top of the side bar) lists urgent mail from every category: account closures, sign-in alerts, bills due, fraud, expiring things,
   legal notices and more. Mark items handled as you go.
6. Only then, if there is mail left over, press **Run AI** (step 3). Use Settings > AI to pick the Claude API or a local Ollama model.
7. **Reports** has the filter files. Proton: paste each Sieve block into Settings > Filters > Add filter > Add Sieve filter,
   after creating the folders listed. Gmail: import `gmail-filters.xml` in Settings > Filters and Blocked Addresses.

## Where things are

The app opens on **Mail**. The top bar holds the folders and tools, and the side bar on the left holds **Urgent** and your sorting **Categories**. What sits in the bar, what is tucked under **More** and what is hidden is up to you (Settings > Menu, below); the bar also moves the last items under More by itself when the window is narrow:

| Where | What it does |
|---|---|
| Profile picker (left end of the bar) | one mailbox or all of them; a mailbox's aliases are listed under it |
| **New message** | write a new email (see "Writing mail" below) |
| Inbox, Archive, Sent, Drafts, Spam, Trash, All mail | the folders. Drafts are the messages you started in this app |
| Side bar: Urgent | urgent mail filtered by level, type, account, date; "Data breach notices" groups breach disclosures by company (what data the notice says was exposed, handled/open) |
| Not sorted, Linked to another profile | mail no rule matched; mail that links two profiles |
| Side bar: Categories | your sorted mail by category with counts, always visible on the left. Click a name to read that mail; click the arrow beside it to see its subcategories (they start closed). **Choose...** opens Settings > Menu to pick which ones show. In a narrow window the side bar folds into **More** |
| Addresses | the main address and its aliases (only when a profile has more than one) |
| Import and profiles, Rules, Reports, Links, Tools | **Import and profiles** (choose each export, run each step with progress), **Rules** (yours, the built-in ones with hit counts, senders nothing matched, a tester), **Reports** (the markdown files with copy and download), **Links**, **Tools** |
| More | the items you tucked away (by default Archive, Spam, Trash, All mail, Not sorted, Linked, Addresses, Import and profiles, Links) |
| Settings (the gear, always there) | General, **Menu**, Writing mail, Betterbird, AI, Security, App, Performance, Themes, Config files, Update. Nothing was removed, only moved out of the way |
| Search box (top) | searches all mail |

### Choosing what the menu shows (Settings > Menu)

Every item has a choice: **Shown in the bar**, **Under More** or **Hidden**, and the ▲ ▼ buttons move it up or down (the order here is the order in the bar). The change shows at once. The profile picker, New message, More and Settings are always there, and hidden items are only hidden from the menu: nothing is deleted, and you can show them again here. **Urgent** and **Categories** can be shown in the side bar or hidden (hide both and the side bar goes away). Under *Categories in the side bar* you can also untick single categories and sub-categories: they leave the list only; their mail stays sorted and is still found by search, All mail and Reports. **Back to the standard menu** undoes all of it.

## Tools (cleaning up, backups, checks)
- **Digest**: what is new since you last pressed "Mark as seen": new emails, urgent ones, open bills, new categories. Turn on automatic import in Settings > Performance and it stays current while the app is open (it never runs the AI step and never sends anything).
- **Bulk clean**: your noisiest senders. *Remove from app* only hides their emails inside this app (nothing is deleted from your mailbox or export; Restore brings them back, and a re-import does not resurrect them). *Unsubscribe* only shows the sender's own unsubscribe link or address; you open it yourself. Both ask "Are you sure?" with a tick box first. Filters are never applied outside the app.
- **Duplicates & attachments**: reports only.
- **Backup**: an encrypted `.esbk` file (your own passphrase). Two kinds: *with rules and filters* (index with sorting results, your rules, settings, reply templates, generated reports/filters) or *raw database only* (no categories, no rules, no filters). The pairing code and PIN are never included. Restoring saves a safety copy first.
- **Self-check**: tests the database, export folders, Betterbird add-on, instant pickup, Send now and Ollama.

When you move one email to another category in Mail, the app offers a rule for that sender and says how many other emails it would affect. Nothing is saved until you confirm.

Sending shows a timeline (queued, received by the add-on, compose window opened, recipients checked, sent) so any delay can be placed. The add-on keeps a request open to the app, so it is told at once.

**Own window.** The app opens in its own window (Edge, Chrome, Chromium, Brave or Vivaldi in "app mode": no tabs or address bar, its own taskbar icon, a separate profile folder under `data/window`). Switch it off in Settings > App to get a browser tab. Closing the window does not stop the app; start it again and it opens a new window on the copy that is running (`data/instance.json`). Numbers and lists redraw by themselves: the app holds one request open (`api/events`) and answers it when mail arrives, a sync or job finishes, or anything is edited.

**Subject and formatting.** The writing window has a Subject field and a small editor (bold, italic, underline, lists, quote, link). The app cleans the HTML down to those tags (no images, styles or scripts) and makes a plain-text version for plain-text compose windows and for the Send now confirmation.

**New mail.** Several signals, because Betterbird's own new-mail event is unreliable: the add-on listens for that event on every folder, reacts when a folder's message count changes, when mail is moved or copied (filters) and when you send something, and it reads the Inbox counts every 6 seconds (a tiny local call). Each signal starts a quick check that sends only mail the app does not have yet. Safety net: it also checks on your schedule (Settings > Betterbird, every 1 minute by default, 0 = never), looking only at recent mail, so it is light. A full check runs when Betterbird starts and every 6 hours. Mail appears only after Betterbird itself has downloaded it, so keep Betterbird's own check interval short. A message you send to yourself is stored once as Sent and once as Inbox. The app sorts only the new messages; the slow whole-mailbox refresh (aliases, services, reports, links) runs at most every 10 minutes.

## Betterbird sync (also works with Thunderbird)

Settings > Betterbird has the add-on download, the pairing code and the steps. The add-on runs inside Betterbird, reads mail
(it never changes anything there) and sends it to this app on 127.0.0.1. It syncs when you press its toolbar button, when
you press Sync now in the app, when the app starts, when new mail arrives, and on a schedule. Each Betterbird account becomes
a profile, matched by its email address. Only new mail is sent each time. Pushed mail is kept under `data/ingest/` (encrypted when a PIN is set).

**Writing and replying (add-on 1.13 or newer).** New message, Reply, Reply all and Forward ask the add-on to open a compose window in Betterbird, with your text (above the quoted message for a reply) and the address the mail arrived at (the alias) chosen as the sender when Betterbird has an identity for it. The app holds no mail passwords: with **Open in Betterbird** you check it and press Send there, and the sent copy comes back on the next sync. At most 20 recipients and 10 sends per 10 minutes (changeable); every send is listed in Settings > Writing mail. AI-written text is never sent by itself. If the add-on is not connected, "Use my default mail app" opens a mailto: link instead.

**Send now: you confirm Betterbird's own message.** Turn it on in Settings > Writing mail AND tick "Let the app send replies without opening a window" in the add-on's options (both are off by default). Press **Send now** and:
1. the add-on builds the message in a Betterbird compose window and minimizes it, without sending;
2. it reads the message back from that window (From, To, Cc, Bcc, subject, the text including the quoted original, attachments) and the app shows exactly that in **Send this?**;
3. **Send** sends it. **Cancel** closes it in Betterbird and nothing is sent (your message stays open in the app to edit). **Check it in Betterbird** brings the Betterbird window back for you. Closing the question counts as Cancel; with no answer for 10 minutes it is not sent and stays in Betterbird.

**Checks.** The app never offers Send (it shows **Not sent** with the reasons) unless:
- the add-on is 1.13 or newer (the app hands older add-ons nothing to open or send, and shows a banner with the download);
- for a reply or forward, Betterbird found the message with exactly the same Message-ID and the same sender as in the app (so the mailbox must also be added to Betterbird);
- Betterbird's own To, Cc and Bcc are exactly the people you chose in the app (for a reply: the sender, or Reply-To, plus anyone you added; for reply all: also the other people on the message);
- the compose window has finished loading, and your text and every attachment were added.
If the sender address you chose has no identity in Betterbird, the question says so and shows the address Betterbird would really use. When you press Send, the add-on checks once more that the message in Betterbird is still exactly what you saw; if it was changed, it is not sent. Each request and each answer is handled once, even if Betterbird restarts in between (a message prepared before a restart is not sent).

**Pairing.** The pairing code never travels. The add-on and the app each prove they know it (the add-on checks the app first, so
it never sends mail to something else listening on the port), then every request is signed with a session key and a rising counter,
so it cannot be changed or replayed. The app refuses the add-on while it is locked, and slows down repeated wrong codes. The traffic
stays on 127.0.0.1 and is signed, not encrypted. Press "New code" to cut off a copy of the old one; re-enter it in the add-on.

## Aliases (several addresses, one inbox)

Proton lets many addresses (the main one, aliases, a custom domain, SimpleLogin/Pass aliases) deliver to one mailbox, and Gmail has "+tag" addresses. The app works out which address each email was sent to and lists them nested under the main address:

- **Import and profiles > Aliases card**: the main address, then each alias with its mail count, last mail, the categories and senders it mostly gets, a note, and an Open button. "Add alias" and "Not an alias" fix anything it got wrong; "Make main address" changes what the others are nested under.
- **Mail**: an "Addresses" list (under More, or in the bar if you move it there), and the profile picker lists the aliases under their profile. Messages show which alias they arrived at.
- **Reports**: `ALIASES-<profile>.md` lists the aliases, the ones that serve a single sender, the ones quiet for over a year, and (for Proton) a Sieve filter per busy alias that files its mail by recipient.

How it decides: sent mail uses the From address; received mail uses the envelope headers (`X-Original-To`, `Delivered-To`...), then To and Cc. An address counts as yours if you listed it, it is named in an envelope header, it is on your own domain, it is a +tag form of one of yours, or it was the only recipient of 3+ received emails. Older imported mail is re-read (headers only) the next time you run the rules. Mailing-list mail and BCC copies with no envelope header cannot always be traced and are shown as "could not be tied to an address".

## Linked accounts (services)

Import and profiles has an "Accounts linked to this email" card: the online services that have an account on this mailbox, found from the mail itself (nothing is sent anywhere).

- **Evidence:** "Signed up" (welcome / confirm your email / account created mail), "Account mail" (password resets, sign-in alerts, receipts, terms updates: an account probably exists) or "Provider alert" (known only from a Google/Facebook/GitHub alert). Each row has an "Open email" button for the proof, the address (alias) it was used with, and the date of the first mail.
- **Signs in with:** from the service's own mail ("signed in with Google", "Continue with Google", an Apple Hide My Email relay address) and from provider alerts such as Google's "Spotify was granted access to your Google Account" or GitHub's "OAuth application authorized". An alert in one profile is matched by service name to services found in the others, so a Spotify account in your Proton profile can show "Google, likely Gmail". These name matches are marked "likely".
- It runs with Run rules and after each Betterbird sync, or press Scan. Report: `ACCOUNTS-<profile>.md`.
- Limits: needs the signup mail to still be in the mailbox; old accounts whose signup mail was deleted are only found through later mail. A Google alert does not say how the service signs you in later, only that it was given access.

## Linked profiles

If an address that belongs to one profile appears in another profile's mail (as sender, recipient, in the subject or at the
start of the body), the two are linked and the message that shows it is recorded. This is how you can see where a service was
moved from email 1 to email 2. Addresses come from the profile (add old ones by hand) and from the address most mail was sent to.
"Linked to another profile" (under More) lists those messages. Press Refresh links after changing addresses.

## PIN and encryption

Settings > Security (or the offer on first start) sets a PIN. Then the database, settings, your rules, the reports and mail
from Betterbird are stored encrypted (AES-256-GCM from the `cryptography` package; the key comes from the PIN with scrypt, and
a random master key is wrapped by it, so changing the PIN is instant). The app asks for the PIN on start, locks after
15 idle minutes (changeable), when you press Lock, and when you quit. Wrong PINs make the next try wait longer.

- While unlocked, a working copy of the database lives in RAM (`/dev/shm` on Linux) or a private temp folder and is wiped on lock.
  It is saved back (encrypted) every two minutes after a change, after jobs, on lock and on quit.
- There is **no recovery**. Forgot the PIN: delete `data/` and `config/vault.json`, remove the `.enc` files in `config/`
  and `output/`, and import again. Your exports are untouched.
- A short PIN can be guessed offline by someone who copies the encrypted files. Use 10+ characters if that matters to you.
- Not encrypted: your export folders, the built-in rules, themes and the Claude API key if you set it in the environment.
- Overwriting deleted files is best effort on SSDs.

## Writing mail (new messages, drafts, signatures, attachments)

**New message** (left of the top bar) opens one window for a new email, a reply, reply to all and a forward.

- **To, Cc, Bcc** take addresses as chips. As you type, people you have heard from or written to are suggested (from your own mail, never from the internet). Several at once can be pasted. An address that is not valid turns red and blocks sending. At most 20 recipients.
- **From** lists your addresses for the profile (the main one and its aliases). With several profiles, choose the profile first.
- **Signature** sits under the text and is added to what is sent. Set a default and one per profile in Settings > Writing mail; the box in the window can be changed for just that message.
- **Attachments**: press *Attach files* or drop files on the window. Up to 10 files, 15 MB each, 20 MB together. They go to Betterbird through the add-on and are sent from there.
- **Drafts** are saved in this app only (nothing appears in Betterbird or on your mail server). A draft is saved when you press *Save draft*, and about every 20 seconds while you type (not while files are attached; press *Save draft* for those). Closing a window with unsaved changes asks whether to save. *Discard* asks first and also deletes the saved draft. A draft is removed once its message was sent. Find drafts under **Drafts** in the top bar.
- **Open in Betterbird** puts the message in a compose window there for you to check and send. **Send now** sends it straight away, only when both switches are on (Settings > Writing mail in the app, and the add-on option) and only after a confirmation that shows From, To, Cc, Bcc, subject, attachments and the text. Nothing is ever sent automatically. A sent email cannot be recalled.
- The app cannot star, mark read, move or delete mail in Betterbird or your mailbox. It only reads, and writes new messages through Betterbird.

**Conversations.** The mail list shows each conversation once, with the number of messages in it (turn it off with the *Conversations* box above the list). Messages are grouped only by the real `References` / `In-Reply-To` headers, so two statements with the same subject are never merged. Opening a message shows the whole conversation, including your own replies from Sent, as a strip above the text; click one to read it. Mail imported before conversations existed gets them filled in quietly in the background.

## Writing replies (ready-made and local AI)

In the reply window: pick a **ready-made reply** (19 built in: thanks, acknowledge, decline, scheduling, support, cancel a subscription, delete my data, stop emailing me... with the sender's first name, subject and your name filled in), or press **Write with local AI** to have a draft written from the email plus what you want to say, in the tone you pick. **Polish / Shorter / More formal / Friendlier** rework the text you typed. The AI is Ollama on this computer (Settings > AI for the address, Settings > Writing mail for the model); the email is not sent anywhere else, and the app refuses a non-local Ollama address unless you allow it. The email text is treated as untrusted, and the AI only returns text for you to edit. Your own ready-made replies are in Settings > Writing mail; they are kept in `config/replies_user.json` (encrypted with a PIN) and never replaced by an update. Small models make mistakes, so read the draft before you use it.

## Updating

**Windows (installed with Setup.exe):** Settings > Update > **Check for updates** asks GitHub for the newest release of this app (only when you press it; nothing about you is sent). If there is one, **Download and install** downloads its `EmailSorter-Setup-<version>.exe`, checks it against the release's `SHA256SUMS.txt`, closes the app and starts the installer. The installer waits for the app to close, updates it (your data, settings, PIN and own rules are kept; built-in rule files you edited are copied to `backups\config-before-setup-<time>\`) and opens the app again. You can also run a newer Setup.exe yourself. The test edition follows the test releases. The installer moves the old version aside first and checks that the new one can start; if it cannot, the old version is put back. If an update was cut off (power loss), run Setup again: it repairs the installation. An older installer refuses to replace a newer version unless you say so.

**macOS / Linux / zip installs:** Check for updates tells you when a newer version exists and links to it. Unzip the new `email_sorter-<version>.zip` and run its Install again: it updates the installed copy and keeps your data, reports, backups, settings, your own rules and replies and the PIN.

## Speed

Settings > Performance: the first import of a mailbox uses every core, later imports use half (both adjustable; the job message shows how many cores it used).

Imports use every CPU core (worker processes parse mail, one process writes the database). Profiles run their own jobs at the
same time. 20,000 messages: Proton import about 13 s and Gmail about 16 s on 2 cores (was 35 s and 38 s on one core).

## Where things live

- `config/rules_common.json`, `rules_proton.json`, `rules_gmail.json`: built-in rules (add `rules_outlook.json` or `rules_imap.json` for those kinds). `rules_user.json`: yours.
- `config/risk.json`: what counts as urgent. `config/themes.json`: colours. `config/settings.json`: settings (`.enc` when a PIN is set, as are `rules_user.json`, the `output/` reports and `data/sorter.db`).
- `data/sorter.db`: what the app learned about your mail (a copy of headers and short previews, not the originals).
- `output/`: the reports, one set per profile (`FILTERS-<profile>.md`, `gmail-filters-<profile>.xml`).
- `betterbird_addon/`: the add-on source (the app serves it zipped as an .xpi).
- `output/` is rewritten on each run. Edits made in the app keep a `.bak` of the previous file.
- `app/tests/run_cases.py`: checks the rules against `app/tests/cases.json` (run `python app/tests/run_cases.py` after editing rules).

## Privacy

Steps 1, 2 and 4 are plain Python and never touch the network. The AI step with the Claude API sends sender addresses,
a few subjects and a short preview per sender group. Choose Ollama in Settings > AI to keep it fully offline.
Messages are shown in a sandboxed frame with scripts off and remote images blocked.

## Known limits

- The Betterbird add-on and the app were tested against each other with a simulated Betterbird, not a real one. Check the first sync.
- Outlook `.pst` files are not read. Use Betterbird to sync the account, or export to `.eml`.
- The add-on's pairing code is stored by Betterbird in its profile folder, unencrypted. Anyone who can read your Betterbird profile can read your mail anyway.
- Rules written for one Gmail profile stay separate from another unless you pick "All profiles" in the rule dialog.
- The rules were tuned on made-up examples. Check **Rules > Unsorted senders** on your real mail and add rules.
- The Proton `.metadata.json` layout and label ids were written from documentation and not checked against a real export.
  The Proton tab lists the field names it found so you can verify.
- Gmail filters from Takeout mail use sender and subject only. Takeout does not include Gmail's own categories as labels on every message.


## Window and startup
- **Install (Windows).** The installer (`EmailSorter-Setup-<version>.exe`) or `Install.bat` puts the app in `%LOCALAPPDATA%\EmailSorter` (no administrator rights needed; the app can still update itself there), builds its private Python environment and makes desktop and Start menu shortcuts. Your export folders are never copied or changed. macOS and Linux get an equivalent launcher, untested.
- **No terminal.** The shortcut runs `app.pyw` with no console window; messages go to `data/app.log`. Settings > App > "Show the console window" brings the console back (next start). If the app stops unexpectedly, a message box says so and the log has the details; a crash inside Python's own C parts is written there too.
- **Closing the window stops the app** (only when the app opened its own window; a browser tab never stops it). A running import may finish first, up to 2 minutes. Settings > App can turn this off. If the window itself crashes, the app keeps running and opens the browser window instead (noted in `data/window.log`).
- **Own window with its own title bar (Windows).** With the optional `pywebview` component (`requirements-window.txt`) the app opens in a frameless window (`appwindow.py`, using the WebView2 that ships with Windows 10/11) with its own minimize / maximize / close buttons; drag the bar to move it, double-click to maximize, drag the edges to resize. Without it, the browser app window is used. Settings > App > "Window style" switches between them.
- **Size.** The first window is sized from your screen's work area and then remembers its size. The page scales with the window; Settings > App > "Interface size" fixes it at 80%–150%. Narrow windows fold the layout instead of squashing it. Scroll bars are hidden; scrolling still works with the wheel, trackpad, touch and keyboard.
- **Betterbird not open.** A banner offers "Open Betterbird (hidden)". Windows hides its window once Betterbird has finished starting (it has no start-hidden switch), macOS uses `open -g -j`. "Show its window" brings it back. Name, path, hidden/minimized/normal, auto-open at startup and the banner are in Settings > App, which also makes the shortcuts again.
