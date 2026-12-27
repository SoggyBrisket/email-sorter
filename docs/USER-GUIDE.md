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

1. Open **Import and profiles** (in the top bar until your first mail is imported, after that under **Advanced**): one profile per mailbox (Proton, any number of Gmail accounts, Outlook, Betterbird). Add a profile, press
   Choose and pick its export folder (Proton: the Export Tool folder with `.eml` and `.metadata.json` files. Gmail: the Takeout
   folder or an `.mbox` file. Outlook / other: a folder of `.eml` or `.mbox` files). The profile picker at the left of the top bar shows one profile or all.
2. Press **Quick run**. It imports, sorts with rules (no AI) and writes the reports.
3. Look at the categories with counts (the side bar on the left). Click one to read that mail in **Mail**. From now on the app opens on your inbox.
4. In **Mail**, press **Make rule…** on any message. The dialog shows how many emails the rule would catch, and re-sorts
   straight away when you save. Your rules always win, and mail you moved by hand stays where you put it.
5. **Urgent** (top of the side bar) lists urgent mail from every category: account closures, sign-in alerts, bills due, fraud, expiring things,
   legal notices and more. Mark items handled as you go.
6. Only then, if there is mail left over, press **Run AI** (step 3). Use Settings > AI to pick the Claude API or a local Ollama model.
7. **Reports** (under **Advanced**) has the filter files. Proton: paste each Sieve block into Settings > Filters > Add filter > Add Sieve filter,
   after creating the folders listed. Gmail: import `gmail-filters.xml` in Settings > Filters and Blocked Addresses.
   Rules that a filter cannot follow exactly are listed there with the reason. Filters you pasted earlier do not change by themselves.

## Where things are

The app opens on **Mail**. The top bar holds the everyday things, the **Advanced** tab holds the deeper features, and the side bar on the left holds **Urgent** and your sorting **Categories**. What sits in the bar, what is tucked under **More**, what is under **Advanced** and what is hidden is up to you (Settings > Menu, below); the bar also moves the last items under More by itself when the window is narrow:

| Where | What it does |
|---|---|
| Profile picker (left end of the bar) | one mailbox or all of them; a mailbox's aliases are listed under it |
| **New message** | write a new email (see "Writing mail" below) |
| Inbox, Archive, Sent, Drafts, Spam, Trash, All mail | the folders. Drafts are the messages you started in this app |
| Side bar: Urgent | urgent mail filtered by level, type, account, date; "Data breach notices" groups breach disclosures by company (what data the notice says was exposed, handled/open) |
| Side bar: Categories | your sorted mail by category with counts, always visible on the left. Click a name to read that mail; click the arrow beside it to see its subcategories (they start closed). **Choose...** opens Settings > Menu to pick which ones show. In a narrow window the side bar folds into **More** |
| Calendar | your events and reminders (see "Calendar and reminders" below) |
| Advanced | the deeper features, each with a line on what it is for: **Import and profiles** (choose each export, run each step with progress), **Rules** (yours, the built-in ones with hit counts, senders nothing matched, a tester), **Reports** (the markdown files with copy and download), **Links**, **Tools**, **Not sorted** (mail no rule matched), **Linked to another profile** (mail that links two profiles) and **Addresses** (the main address and its aliases, only when a profile has more than one) |
| More | the items you tucked away (by default Archive, Spam, Trash and All mail) |
| Settings (the gear, always there) | General, **Menu**, Writing mail, Betterbird, AI, Security, App, Performance, Themes, Config files, Update. Nothing was removed, only moved out of the way |
| Search box (top) | searches all mail |

### Choosing what the menu shows (Settings > Menu)

Every item has a choice: **Shown in the bar**, **Under More**, **Under Advanced** or **Hidden**, and the ▲ ▼ buttons move it up or down (the order here is the order in the bar). The change shows at once. The profile picker, New message and Settings are always there, More and Advanced while something is in them, and hidden items are only hidden from the menu: nothing is deleted, and you can show them again here. **Urgent** and **Categories** can be shown in the side bar or hidden (hide both and the side bar goes away). Under *Categories in the side bar* you can also untick single categories and sub-categories: they leave the list only; their mail stays sorted and is still found by search, All mail and Reports. **Back to the standard menu** undoes all of it. A menu you arranged before the Advanced tab existed is left as it was: press **Move them under Advanced** on this page if you want the shorter bar too; it moves only the deeper features and keeps your order and hidden items.

## Calendar and reminders

**Calendar** in the top bar shows a month (or a **List** of the next three months). **New event** and **New reminder** add an entry; double-click a day to add an event on it, click an entry to change or delete it. An event has a start and an end or is all day; a reminder is one moment that you can tick off. Both can repeat (daily, weekdays, weekly, monthly, yearly; the 31st means the last day of shorter months). Changes to a repeating entry apply to all its dates; Delete offers only this date or every date. It is a calendar of this app only: nothing is synced with Google, Proton or Outlook, and nothing leaves your computer.

When a reminder appears:

| | |
|---|---|
| The app is open | a Windows notification, and a card in the app that stays until you press Done, Dismiss or Snooze |
| The app is closed | the Windows notification. Email Sorter hands reminders to Windows ahead of time, so it does not have to run |
| The computer is off or asleep at that moment | Windows shows it if the computer is back within 5 minutes and drops it after that. The app shows it the next time you open it |
| The app is locked with a PIN, or closed with a PIN set | the notification only says "You have a reminder", because its words would otherwise leave the encrypted store |
| Windows' Do not disturb is on, or notifications are off | Windows decides: it may only go to the notification centre, or nowhere. The calendar page says so when notifications are off |
| macOS and Linux | only the card in the app, while it is open |

**Show a test notification** (in the calendar, under the chosen day) shows one now. Snooze and Dismiss on the Windows notification are Windows' own: the card in the app stays until you deal with it there too, and clicking the notification does not open the app. Windows holds up to 60 dates of each repeating entry and 500 in all, topped up while the app is open; so a daily reminder keeps coming for two months if you never open the app. Entries are part of a backup *with rules and filters*; restoring one adds the entries you no longer have and leaves the others as they are.

### Meeting invitations in emails

An email with a meeting invitation (from Google Calendar, Outlook, Apple Calendar and others) shows a box above its text: what, when in your local time, where, who organizes it and how it repeats. Opening it changes nothing. You decide:

- **Accept, Maybe, Decline** open the write window with a ready answer to the organizer. You can add a few words; it goes out only after Send and "Send this?", like any email. The organizer's calendar reads the answer from it.
- **Add to calendar** puts the meeting into the app's calendar, with a reminder 10 minutes before (none for whole days). The box under the buttons, ticked at first, does this too once an Accept or Maybe was sent.
- **A change or a cancellation** comes as another email. Open it and press **Change my calendar** or **Remove from calendar**. Your reminder and your own notes are kept. If you open the older email, it says that there is a later one.
- **Repeating meetings** are added as one entry, with changed or cancelled dates in their place. You can edit the title, notes and reminder; when it is belongs to the organizer. One without an end gets its dates for the next three years.
- A calendar file (`.ics`) with, for example, a flight can be added but not answered.

What it does not do: if a time zone or a way of repeating cannot be worked out, the box says so and does not offer to add it, rather than put it at a wrong time. A change to "this and all later dates" is one of those. The answer does not go into Betterbird's own calendar, and nothing is synced with Google, Outlook or Apple. This was built and tested with made-up invitations and with sample calendar files, not yet with real ones from each service.

## Tools (cleaning up, backups, checks)
- **Digest**: what is new since you last pressed "Mark as seen": new emails, urgent ones, open bills, new categories. Turn on automatic import in Settings > Performance and it stays current while the app is open (it never runs the AI step and never sends anything).
- **Bulk clean**: your noisiest senders. *Remove from app* only hides their emails inside this app (nothing is deleted from your mailbox or export; Restore brings them back, and a re-import does not resurrect them). *Unsubscribe* only shows the sender's own unsubscribe link or address; you open it yourself. Both ask "Are you sure?" with a tick box first. Filters are never applied outside the app. With changes in your mailbox switched on there is also *Delete in mailbox* (see "Changes in your mailbox").
- **Mailbox changes** (only when that is switched on): what was changed in your real mailbox, with Undo.
- **Duplicates & attachments**: reports only.
- **Backup**: an encrypted `.esbk` file (your own passphrase). Two kinds: *with rules and filters* (index with sorting results, your rules, settings, reply templates, generated reports/filters) or *raw database only* (no categories, no rules, no filters). The pairing code and PIN are never included. Restoring saves a safety copy first. With a PIN set, the working copy is made in the same private place as the open database and overwritten afterwards.
- **Self-check**: tests the database, export folders, Betterbird add-on, instant pickup and Ollama.

When you move one email to another category in Mail, the app offers a rule for that sender and says how many other emails it would affect. Nothing is saved until you confirm.

**Own window.** The app opens in its own window (Edge, Chrome, Chromium, Brave or Vivaldi in "app mode": no tabs or address bar, its own taskbar icon, a separate profile folder under `data/window`). Switch it off in Settings > App to get a browser tab. There is only ever one copy: if you start the app again while it is open, its window comes to the front (on macOS and Linux a new window opens on the same copy). Numbers and lists redraw by themselves: the app holds one request open (`api/events`) and answers it when mail arrives, a sync or job finishes, or anything is edited.

**New mail.** Several signals, because Betterbird's own new-mail event is unreliable: the add-on listens for that event on every folder, reacts when a folder's message count changes, when mail is moved or copied (filters) and when you send something, and it reads the Inbox counts every 6 seconds (a tiny local call). Each signal starts a quick check that sends only mail the app does not have yet. Safety net: it also checks on your schedule (Settings > Betterbird, every 1 minute by default, 0 = never), looking only at recent mail, so it is light. A full check runs when Betterbird starts and every 6 hours. Mail appears only after Betterbird itself has downloaded it, so keep Betterbird's own check interval short. A message you send to yourself is stored once as Sent and once as Inbox. The app sorts only the new messages; the slow whole-mailbox refresh (aliases, services, reports, links) runs at most every 10 minutes.

## Sign-in codes and links

When a mail with a one-time code, a link that confirms a sign-up, or a link that lets you in ("Yes, it's me", "Authorize this device", a sign-in link) arrives, a small window comes up at the bottom right, over other programs. **Copy** puts the code on the clipboard; the button opens the link in your normal browser. It does not take the keyboard from the program you are typing in. Settings > App > *Sign-in codes and links* switches it off or shows an example.

- **How fast:** as fast as new mail reaches the app, plus about a second or two for the window. That is usually seconds after Betterbird has the mail, and longer when Betterbird is minimized. Betterbird has to fetch the mail first, so let it check often.
- **What has to be running:** this app and Betterbird, both may be minimized or hidden. If either one is closed, nothing pops up. Closing the app's window stops the app unless you turn that off in Settings > App.
- **Never for old mail:** only unread mail that your mail server received in the last 30 minutes. If the mail says the code ends sooner ("expires in 10 minutes"), that counts. The window drops a code when its time is over.
- **With a PIN:** a locked app takes in no mail, so nothing pops up until you unlock it; locking also closes the window and forgets the codes. If you want codes while you work elsewhere, raise the idle minutes in Settings > Security. Codes shown here are not written to disk by the window.
- **Fakes:** the window shows the sender's real address and the site the link really goes to. It warns when the mail server's sender check failed, when a known company's name comes with another address, when the text of a link names another site, and when an address is built to mislead; opening such a link takes two clicks, or is not offered at all. No warning does not mean the mail is genuine. If you did not ask for a code, leave it alone and never give it to anyone.
- **Not shown:** mail in Spam, password reset links, and replies that quote a code. Links are recognised in English; codes also in German, French, Spanish, Italian, Portuguese and Dutch. An unusual mail can be missed; it is in your Inbox as always.

## Betterbird sync (also works with Thunderbird)

Settings > Betterbird has the add-on download, the pairing code and the steps. The add-on runs inside Betterbird, reads mail
(it changes nothing there unless you allow it, see "Changes in your mailbox" below) and sends it to this app on 127.0.0.1. It syncs when you press its toolbar button, when
you press Sync now in the app, when the app starts, when new mail arrives, and on a schedule. Each Betterbird account becomes
a profile, matched by its email address. Only new mail is sent each time. Different emails that carry the same Message-ID are each listed (add-on 1.18 or newer); copies of one email are listed once. Pushed mail is kept under `data/ingest/` (encrypted when a PIN is set).

**Sending (add-on 1.15 or newer).** You write in the app (see "Writing mail" below). When you press **Send** and confirm, the app builds the finished email and the add-on gives it to Betterbird's own mail sender. Betterbird sends it through the account you chose, with its login, and puts the copy in Sent. No Betterbird window opens; Betterbird only has to be running (hidden is fine).

- **Only you send.** Every email needs Send and a yes in "Send this?", which lists who it is from, who gets it, the subject and the attachments. What the list shows is what is sent.
- **Once or not at all.** The add-on checks that the message arrived whole and asks the app one last time before it sends; the app says yes once, and only within a minute of your click. If Betterbird is closed in between, it is not sent later by surprise.
- **If something goes wrong** the window stays open with the reason (from your mail server, if it gave one) and your text is kept as a draft. If Betterbird does not answer, the app says it is not sure; look in Sent before you send it again.
- **From** lists the addresses Betterbird can send from. To send from an alias, add it in Betterbird: Account Settings > Manage Identities.
- At most 50 recipients per email, 20 MB per email (about 14.5 MB of attachments) and 30 emails in 10 minutes.
- **Why Betterbird warns about full access when you install the add-on:** its normal add-on tools can only send by opening a write window. Sending without one needs Betterbird's internal mail sender, and Betterbird shows the same general warning for every add-on that uses something internal. That part is one short file (`betterbird_addon/send_api.js`) with one function. The add-on still talks to this computer only.

**Changes in your mailbox (off by default; add-on 1.16 or newer).** Normally the app only reads your mailbox. In Settings > Betterbird you can let it change email there too. It first says what that means, and you tick that you understand. After that:

| Where | What it does in your real mailbox |
|---|---|
| Reading pane: **Mark as read / unread** | the same mark in Betterbird, on your phone and on the web |
| **Archive** | Betterbird's own Archive, to the folder set in Betterbird (Account Settings > Copies & Folders) |
| **Move to folder...** | to a folder of that account that you pick |
| **Delete...** | moves the email to Trash, after "Are you sure?" |
| Tools > Bulk clean: **Delete in mailbox...** (with one mailbox selected) | moves up to 500 emails of a sender to Trash, after "Are you sure?" and a tick box |

- **Undo** is offered at the bottom of the window as soon as a change is made, and later in **Tools > Mailbox changes**, also after a restart.
- **What Undo cannot bring back:** email that is no longer in Trash (mail services empty it by themselves, Gmail after 30 days), and email that was moved again since, by you, a filter or another device. The app then leaves it where it is and says so.
- **Never for good.** The app cannot delete an email permanently. Empty Trash in Betterbird if you want that.
- **Betterbird has to be open.** If it is closed, or does not pick the change up within a minute, nothing is changed and nothing is saved up for later.
- **Interrupted halfway** (Betterbird closed or crashed, connection lost): the app does not try again by itself. When Betterbird is back it looks where those emails are, corrects its own list and shows the outcome in Tools > Mailbox changes. Emails that were moved can still be undone.
- **Mail from an export** has no live mailbox, so it has none of these buttons. Export folders are only read, always.
- **Only your presses count.** Rules, sorting, categories, "Move..." (to a category) and "Remove from app" never change your mailbox.
- The other way round there is no such link: what you move or mark in Betterbird itself does not change emails the app already has.
- Switching it off takes the buttons away again and stops anything that has not started. Undo needs it on.

**Linking.** The add-on opens a page in Betterbird when it is not linked (the *Sync Sorter* button opens it too). Press **Link with Email Sorter** there. The app asks whether to link Betterbird: say yes if both show the same number, and no if you did not press the button yourself. The app then gives the add-on its pairing code, once, over the encrypted connection. A program that puts itself in between shows another number. You can also copy the code from Settings > Betterbird and paste it on that page.

**Pairing code.** After linking the code does not travel. The add-on and the app each prove they know it (the add-on checks the app first, so
it never sends mail to something else listening on the port), then every request is signed with a session key and a rising counter,
so it cannot be changed or replayed. The app refuses the add-on while it is locked, and slows down repeated wrong codes. Press "New code" to cut off a copy of the old one, then link again.

**HTTPS (add-on 1.17 or newer).** The connection between the add-on and the app is always encrypted, and stays on this computer (127.0.0.1).

- **The certificate.** The app makes its own, new at each start. Its private key is only in the app's memory: it is never saved, so it is in no backup. No authority vouches for such a certificate, so the pairing does: both sides include its fingerprint in what they prove with the pairing code. A program that puts itself in between with a certificate of its own is found out before it gets any mail.
- **"Trust Email Sorter's own certificate without asking"** (add-on options, on). On: no question appears. The add-on lets Betterbird accept that one certificate, on 127.0.0.1 and the app's port, until Betterbird closes. Off: the add-on's options open and ask each time the app has started; the fingerprint to compare is in the app under Settings > Betterbird.
- **Betterbird's other warnings stay.** The switch does nothing for any other certificate. If Betterbird warns about 127.0.0.1 with port 1143 or 1025, that is normally Proton Mail Bridge, not this app.
- **Different versions.** There is no way back to plain HTTP. An older add-on is turned away and the app says to install the new one. A new add-on with an older app sends nothing and says to update the app. The pairing code stays valid either way, and mail that arrived meanwhile is synced afterwards.
- The app's own window still uses plain HTTP inside this computer: a browser would show a warning about the certificate, and that traffic needs the sign-in as before.

## Aliases (several addresses, one inbox)

Proton lets many addresses (the main one, aliases, a custom domain, SimpleLogin/Pass aliases) deliver to one mailbox, and Gmail has "+tag" addresses. The app works out which address each email was sent to and lists them nested under the main address:

- **Import and profiles > Aliases card**: the main address, then each alias with its mail count, last mail, the categories and senders it mostly gets, a note, and an Open button. "Add alias" and "Not an alias" fix anything it got wrong; "Make main address" changes what the others are nested under.
- **Mail**: the account list at the top left has the aliases under their profile (there is also an "Addresses" list under Advanced). The one you choose stays chosen for folders, categories, search, Urgent and Drafts, and the side bar shows only its categories and counts. The × on the address above the list goes back to the whole mailbox. Rules, Reports and Tools always work on the whole mailbox. Messages show which alias they arrived at.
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
"Linked to another profile" (under Advanced) lists those messages. Press Refresh links after changing addresses.

## PIN and encryption

Settings > Security (or the offer on first start) sets a PIN. Then the database, settings, your rules, the reports and mail
from Betterbird are stored encrypted (AES-256-GCM from the `cryptography` package; the key comes from the PIN with scrypt, and
a random master key is wrapped by it, so changing the PIN is instant). The app asks for the PIN on start, locks after
15 idle minutes (changeable), when you press Lock, and when you quit. Wrong PINs make the next try wait longer.

- While unlocked, a working copy of the database lives in RAM (`/dev/shm` on Linux) or a private temp folder and is wiped on lock.
  It is saved back (encrypted) every two minutes after a change, after jobs, on lock and on quit. The copy before it is kept until the new one is complete.
- If the last save before locking or quitting fails (a full disk, for example), the app still locks. The PIN screen then says that changes since the save before it are lost.
- Setting, changing or removing the PIN may be interrupted: the next unlock or start finishes it or undoes it. Setting and removing it need free disk space
  for a second copy of the database, and removing it also for all mail from Betterbird.
- If both encrypted copies of the database are gone or damaged, the app says so and does not start empty. Restore a backup, or put the files back.
- There is **no recovery**. Forgot the PIN: delete `data/` and `config/vault.json`, remove the `.enc` files in `config/`
  and `output/`, and import again. Your exports are untouched.
- A short PIN can be guessed offline by someone who copies the encrypted files. Use 10+ characters if that matters to you.
- Not encrypted: your export folders, the built-in rules, themes and the Claude API key if you set it in the environment.
- Overwriting deleted files is best effort on SSDs.

## Writing mail

**New message**, **Reply**, **Reply all** and **Forward** open the app's own write window.

- **To, Cc, Bcc, Reply-To** take addresses as chips. As you type, people you have heard from or written to are suggested (from your own mail, never from the internet); **Contacts** shows them as a list. An address that is not valid turns red and blocks sending.
- **Formatting:** paragraph styles, fonts, sizes, text colour and highlight, bold, italic, underline, strikethrough, lists, indents, alignment, links, pictures (also by pasting or dropping them into the text; click one to resize it), tables, lines, emoji, special characters and your own HTML. Undo with Ctrl+Z.
- **Options:** priority, read receipt, delivery notice, plain text only. **Spelling** switches the red underlines.
- **Attachments:** press *Attach* or drop files on the window. Forwarding includes the original's attachments; remove the ones you do not want.
- **Who a reply goes to:** the sender (or their Reply-To), and for *Reply all* the others too. A reply to mail you sent goes to the people you wrote to. The app leaves an address out as "you" only when it is certain: it is listed on a profile, you added it with **Add alias**, or Betterbird can send from it. Aliases it only worked out from your mail do not count, so *Reply all* can include one of your own; add it as an alias to stop that.
- **Replies** quote the original. Its pictures from the internet stay blocked while you write (a dashed box). Very large pictures inside it, or ones it repeats very often, may be left out; a line in the quote says so, and you can delete that line.
- **Signature:** set a default and one per profile in Settings > Writing mail. It changes with From unless you edited it. The signature set in Betterbird is not used here.
- **Drafts** are saved in this app only: with *Save* (Ctrl+S), and about every 15 seconds while you type (not while files are attached). A draft is removed once its message was sent. Find drafts under **Drafts** in the top bar.
- **Keys:** Ctrl+Enter sends (after the question), Ctrl+S saves, Ctrl+K adds a link, Ctrl+Shift+V pastes without formatting.
- Not here: encryption and signing (OpenPGP, S/MIME), sending later and newsgroups. Write those emails in Betterbird itself.
- The app cannot star mail or set the "replied" mark in Betterbird, so a message you answered here does not get Betterbird's "replied" arrow.

**Conversations.** The mail list shows each conversation once, with the number of messages in it (turn it off with the *Conversations* box above the list). Messages are grouped only by the real `References` / `In-Reply-To` headers, so two statements with the same subject are never merged. Opening a message shows the whole conversation, including your own replies from Sent, as a strip above the text; click one to read it. Mail imported before conversations existed gets them filled in quietly in the background.

## Writing replies (ready-made and local AI)

Press **Help me write** in a reply. Pick a **ready-made reply** (19 built in: thanks, acknowledge, decline, scheduling, support, cancel a subscription, delete my data, stop emailing me... with the sender's first name, subject and your name filled in), or press **Write with local AI** to have a draft written from the email plus what you want to say, in the tone you pick. **Polish / Shorter / More formal / Friendlier** rework the text you typed. The AI is Ollama on this computer (Settings > AI for the address, Settings > Writing mail for the model); the email is not sent anywhere else, and the app refuses a non-local Ollama address unless you allow it. That switch (Settings > Writing mail) covers the AI sort step as well. The email text is treated as untrusted, and the AI only returns text for you to edit. Your own ready-made replies are in Settings > Writing mail; they are kept in `config/replies_user.json` (encrypted with a PIN) and never replaced by an update. Small models make mistakes, so read the draft before you use it.

## Updating

**Windows (installed with Setup.exe):** Settings > Update > **Check for updates** asks GitHub for the newest release of this app (only when you press it; nothing about you is sent). If there is one, **Download and install** (it greys out and shows how far it is) downloads its `EmailSorter-Setup-<version>.exe`, checks it against the release's `SHA256SUMS.txt`, closes the app and starts the installer. The installer waits for the app to close, updates it (your data, settings, PIN and own rules are kept; built-in rule files you edited are copied to `backups\config-before-setup-<time>\`) and opens the app again. You can also run a newer Setup.exe yourself. The test edition follows the test releases. The installer moves the old version aside first and checks that the new one can start; if it cannot, the old version is put back. If an update was cut off (power loss), run Setup again: it repairs the installation. An older installer refuses to replace a newer version unless you say so.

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
a few subjects and a short preview per sender group. Choose Ollama on this computer in Settings > AI to keep it fully offline. With Ollama on another computer the same data goes there, so the app
refuses that until you allow it in Settings > Writing mail (one switch, for sorting and for replies).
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
