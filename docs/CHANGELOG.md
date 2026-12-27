# Changelog

Versions are calendar style: year.month.day.build. This repository starts at this version; earlier development history is not included.

## 2026.12.27.5
**Install add-on 1.19.0 in Betterbird too** and restart Betterbird (Settings > Betterbird > Save the add-on to Downloads). Add-on 1.17.0 and 1.18.0 keep working, but only the new one has the changes below.
- **Fixed: the add-on could stop connecting without saying so.** Removing the old add-on before installing the new one deletes its pairing code. It then did nothing and showed nothing. Now it opens its page in Betterbird and says that it is not linked.
- **Linking is one click.** Press **Link with Email Sorter** in the add-on and **Yes, link** in the app when both show the same number. Pasting the pairing code still works. The code is still what lets the add-on in; it is just filled in for you.
- **You can see the link on both sides.** Settings > Betterbird and the add-on's page say whether they are linked, and why not. The Sync Sorter button in Betterbird opens that page when something is wrong.
- **Back within seconds after the app restarts,** for example after an update. It could take half a minute.
- With two copies of the app running, the add-on finds the one it is linked with.

## 2026.12.27.4
This version makes the app safer and sturdier. Everybody should install it. **Install add-on 1.18.0 in Betterbird too** and restart Betterbird (Settings > Betterbird > Save the add-on to Downloads). Add-on 1.17.0 keeps working, but only the new one notices different emails that share an ID. The pairing code stays the same.
- **Saving is safer.** The last good copy of the database and the settings stays until the new one is completely on the disk. If the last save before locking fails, for example because the disk is full, the app still locks, and the PIN screen says that the latest changes were lost.
- **Setting, changing and removing the PIN can be interrupted** (a crash, a power cut, a full disk) without losing mail or settings. The next start or unlock finishes the change or undoes it.
- **Backups with a PIN** keep their working copy in the same private place as the app and overwrite it afterwards.
- **Emails on screen and in replies:** stricter cleaning of styles, and a limit on how much room pictures inside an email can take. A line at the top says when something is left out. Some newsletters lose a background colour that came together with a picture.
- **Filters.** Names always stay on one line. **Filters from your own rules with two or more conditions moved too much mail in Proton. If you pasted one, replace it with the new one from Reports.** Exceptions are now part of the filters too, and a rule that a filter cannot follow is listed with the reason.
- **AI sort with Ollama on another computer** now needs the same switch as replies: Settings > Writing mail. If you had it on for replies, it now covers sorting too.
- **Sender checks** count only what your own mail server found. A few forwarded sign-in emails may now show "A sender check failed".
- **The window for sign-in codes** has a session of its own that opens only what that window needs.
- **Different emails with the same ID are each listed.** Before, only the first one was. Copies of one email are still listed once. The first full sync may fetch a few emails again to compare them.
- Settings changed in several places at the same moment are all kept.
- Releases: the same tests as for every change have to pass before a release is published.

## 2026.12.27.2
**Install add-on 1.17.0 in Betterbird and restart Betterbird** (Settings > Betterbird > Save the add-on to Downloads). No mail syncs or is sent with an older one. The pairing code stays the same.
- **HTTPS between Betterbird and the app.** The add-on's connection is now encrypted, always. The app makes a new certificate at each start and never saves its key; the pairing proves that the certificate is the app's. An older add-on, or an older app with the new add-on, gets a clear message and never plain HTTP.
- **No question about the certificate.** "Trust Email Sorter's own certificate without asking" is in the add-on's options, on by default. It covers only the app's own certificate on 127.0.0.1. Every other warning in Betterbird stays.
- **Fixed: Reply and Reply all could go to the wrong people.** The app works out which addresses are your aliases, and sometimes takes somebody else's for yours. A reply to that person then started with your own address in To, and Reply all could leave people out. Replies now rely only on addresses that are certainly yours: listed on a profile, added by you, or ones Betterbird can send from. The guesses are still used for sorting and the alias list.
- If one of your own aliases now appears in a Reply all, add it once with **Add alias** (Import and profiles > Aliases).
- A reply to a contact form that writes in your name goes to the visitor (its Reply-To), not to you.
- **Fixed: mail to several people showed "To ?" or "(no recipient)".** The message and the Sent list now show all of them, also for mail you already have. The Sent list includes Cc.
- **An Advanced tab, and a shorter bar.** The bar now has the everyday things: Inbox, Sent, Drafts, Calendar, and the other folders under More. Import and profiles, Rules, Reports, Links, Tools, Not sorted, Linked to another profile and Addresses are together under **Advanced**, each with a line on what it is for.
- Import and profiles stays in the bar until the first mail is imported.
- **A menu you arranged yourself stays as it was.** Settings > Menu can put any item under Advanced, and has a button that moves all of the deeper features there in one go.
- **Meeting invitations.** An email with an invitation shows what, when and where, and can be accepted, answered with maybe or declined. The answer goes through the write window and "Send this?". A button adds the meeting to the calendar; later changes and cancellations are recognised and are one click too. Nothing is added, changed or answered by itself. Tested with made-up invitations only.
- Test lab: the fake Betterbird can receive an invitation, a change to it and its cancellation.
- **Changes in your mailbox, off by default.** Switch it on in Settings > Betterbird and the app can mark as read, archive, move to a folder and delete email in your real mailbox, through Betterbird. It says first what that means and what Undo cannot bring back. Delete is always a move to Trash and asks first. Undo is offered after each change and in Tools > Mailbox changes. While it is off, the app only reads your mailbox, as before.
- **Sign-in codes and links pop up.** When a one-time code, a "confirm your account" link or a "yes, sign me in" link arrives, a small window shows it over whatever you are doing: press Copy for the code, or open the link. It leaves the keyboard with the program you are typing in.
- Only unread mail that your mail server received in the last 30 minutes counts, less when the mail says its code ends sooner. Old mail in a first or late sync opens nothing.
- It always shows the sender's real address and the site the link goes to, and warns about signs of a fake. Nothing opens without your click. Settings > App has the switch and an example.

## 2026.12.26.1
The add-on is unchanged (1.15.0).
- **Fixed: the freeze when you click through emails quickly.** The app opens the last one you clicked and skips the ones in between. An older email can no longer replace the one you selected. This covers Mail, Urgent and Data breach notices.
- **Calendar.** Events and reminders in the app, with repeats, a month and a list. Reminders are Windows notifications and come up even when the app is closed; ones missed because the computer was off are shown when you open the app. Everything stays on your computer. The user guide lists what happens when (Calendar and reminders).

## 2026.12.21.13
The add-on is unchanged (1.15.0).
- **A sub account stays selected.** Choose one of a mailbox's addresses in the account list and it now stays chosen for everything in Mail: folders, categories, search, Urgent and Drafts, also after a restart. The side bar lists only the categories and counts of that address. Choose the mailbox itself, or press the × on the address above the list, to see all of it again.
- New message starts with that address in From when Betterbird can send from it.
- The totals at the top of Urgent are for the selected account, not for all of them.

## 2026.12.21.12
**Install add-on 1.15.0 in Betterbird and restart Betterbird** (Settings > Betterbird > Save the add-on to Downloads). Sending does not work with an older one. Betterbird will say the add-on has full access; the user guide explains why under "Sending".
- **You write and send in the app.** New message, Reply, Reply all and Forward open the app's own write window with the tools you know from Betterbird: styles, fonts, colours, lists, alignment, links, pictures, tables, emoji, HTML, contacts, spelling, priority, receipts and plain text.
- **No Betterbird window opens any more.** After "Send this?" the app builds the finished email and the add-on hands it to Betterbird's own mail sender. It goes out through your account and lands in Sent.
- **Sent once or not at all**, only within a minute of your click, with the server's reason if it is refused. Your text is kept as a draft until it was sent.
- Reply to your own sent mail goes to the people you wrote to; Reply-To is respected; nobody is listed twice.

## 2026.12.21.11
The add-on is unchanged (1.14.0).
- **Fixed: a crash when the app's window closes.** If the page was still talking to the window at that moment (which happens with its own X button, minimize, maximize, and when an update closes the app), the window's process could crash with a Windows error box. In a stress test the old version crashed in 101 of 240 closes, this one in none.
- **One copy at a time.** Starting the app again, even many times at once, brings its window to the front instead of opening more windows. Starting it several times quickly could even run two copies on the same data.
- **Update button.** It greys out after one press and shows the download's progress, also when you leave Settings and come back. Pressing it again does nothing. If an update fails, it says why and you can try again.
- A window that crashes while you close it no longer opens a browser window in its place. A second Setup.exe says that one is already running.

## 2026.12.21.10
**Install add-on 1.14.0 in Betterbird too** (Settings > Betterbird > Save the add-on to Downloads). Writing does not work with an older one.
- **You write and send in Betterbird's own write window.** New message asks who from and who to, then opens it. Reply, Reply all and Forward open it straight away. It gets the colours of the app's theme and opens over the app, sized to it.
- **Fixed: Forward could do nothing**, and then hold up every later Reply, when the mail had arrived at an address Betterbird has no sender for. Found by testing with the real Betterbird, which now also happens on every change.
- **From lists the addresses Betterbird can really send from**, as reported by the add-on.
- **Removed: Send now.** The app and the add-on can no longer send mail at all: the "Send this?" question, both switches for it and the add-on's permission to send are gone.
- **Reply with help...** has the ready-made replies, the AI on this computer and drafts. *Continue in Betterbird* moves the text to the write window; the draft is kept until it has arrived there.

## 2026.12.21.9
Security release. **Install add-on 1.13.0 in Betterbird too** (Settings > Betterbird > Save the add-on to Downloads).
- **Betterbird link (add-on 1.13.0).** The app's answers are now signed and the add-on checks every one. Before, a program that took over the app's port after it closed could be handed your mail, or have mail sent if sending was on.
- **Web server.** A refused request can no longer hide a second one in its body; cross-site requests are refused for reads too; uploads are refused before they are read if you are not signed in; wrong PINs are checked one at a time; changing the PIN signs out other windows; sign-in keys on a command line work once.
- **Updates.** Only HTTPS addresses on GitHub are used, redirects included; release files are taken from this repository's own address; support for signed releases (docs/RELEASE-CHECKLIST.md); the installer is held open and checked again before it starts. Setup moves the old version aside, checks the new one and puts the old one back if it cannot start; it refuses to go back to an older version by accident, and no longer leaves old package files behind.
- **Hostile mail.** Messages built to take minutes or hours to read are read in under a second; a made-up sender such as `x@com` can no longer become a filter that catches everyone's mail.
- **Privacy.** Text for the local AI is never sent through a system proxy. On macOS and Linux other users of the computer cannot look into the data folders.
- **Backups.** Restoring one never turns sending on or changes where files are written.
- **Bundled programs.** Python 3.14.11 (3.12 no longer gets Windows builds with fixes), and every package pinned by checksum.
- Attachments whose name is not in Latin letters can be downloaded. The last question before sending says so when a message is too long to show whole, and a text too long to hand over is refused instead of being cut.

## 2026.12.21.8
- **Updates from GitHub.** Settings > Update > Check for updates asks GitHub for the newest release (only when you press it). On Windows, Download and install fetches the new Setup.exe, checks it against the release's checksum, closes the app and runs the installer, which opens the app again when done. The test edition follows the test releases. Updating from an update zip is gone: Windows updates with the installer, macOS / Linux by running Install from the new zip (it now updates an installed copy and keeps your data, settings and own rules). Releases no longer carry `-update.zip` files.
- **Getting the Betterbird add-on works in the app's own window.** "Save the add-on to Downloads" writes `email-sorter-betterbird-<version>.xpi` into your Downloads folder and shows it. Other downloads (attachments, reports, backups) work in that window too now.
- **Clearer add-on message.** It names the add-on version Betterbird is running and the one this app needs, says to restart Betterbird after installing it, and tells you when the app is the older one instead.

## 2026.12.21.7
- **Send now shows Betterbird's own message as the last question (add-on 1.12.0, install it).** Betterbird builds the message in a minimized compose window without sending; the app shows exactly what is in that window (From, To, Cc, Bcc, subject, the text with the quoted original, attachments) in **Send this?**. Send sends it, Cancel closes it in Betterbird, "Check it in Betterbird" brings the window back. If the message changes in Betterbird after you saw it, it is not sent.
- A sender address with no identity in Betterbird no longer stops Send now: the question says so and shows the address Betterbird would really use.
- When a check fails, **Not sent** lists the reasons, instead of a compose window just appearing in Betterbird.

## 2026.12.21.6
- **Sending safety (add-on 1.11.0, install it).** Add-on 1.9 and older treated a new message as a reply to "the message with no id", which Betterbird matched to an arbitrary email, so a test to yourself could go to a stranger. Now:
  - the app hands an add-on older than 1.11 (now 1.12) nothing to open or send, and shows a banner with the download;
  - the add-on only uses a message whose Message-ID and sender match the app exactly;
  - before Send now, Betterbird's own To, Cc and Bcc must be exactly the people shown in the confirmation, the sender address must exist in Betterbird and the window must have finished loading; otherwise nothing is sent and the window stays open;
  - each request is handled once, also across a Betterbird restart.
- **Crashes.** If the app's own window crashes, the app keeps running and opens the browser window instead of stopping. An unexpected stop shows a message and is written to `data/app.log`, with crash details from Python. Windows calls now declare their exact types (64-bit window and monitor handles were being cut in half).
- **Side bar** with Urgent and the categories, a top bar for folders and tools, and Settings > Menu to move, hide or tuck items under More and to hide single categories.
- **Fake Betterbird** (test edition) in its own window, running the real add-on.
- **Test edition is a separate download** (its own pre-release, "Test edition <version>"), so it is not mixed up with the normal installer.
- **App icon.** A new icon (envelope with sorted category tabs) for the window, taskbar, shortcuts, installer and the Betterbird add-on. The app's own window now shows it instead of the Python icon, and is grouped in the taskbar as Email Sorter.
- Removed unused code and styles; the guides describe the current app only. CI runs Ubuntu and Windows on each push; macOS on demand.
