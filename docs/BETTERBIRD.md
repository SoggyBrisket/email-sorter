# Live sync with Betterbird (or Thunderbird)

The add-on reads your mail folders in Betterbird and hands new mail to Email Sorter as it arrives, so you do not need to export anything. It works for any account Betterbird has: Gmail, Outlook, Proton (through Proton Bridge, a paid-plan feature), any IMAP account.

The connection is **encrypted (HTTPS) and signed** with a pairing code that only the two of them know, it only talks to `127.0.0.1`, and it sends nothing anywhere else. By default it only reads your mailbox: it does not move, mark or delete anything there. You can allow some changes yourself, see "Changes in your mailbox" below. It sends only the emails you write in the app, each one after you confirmed it there.

## Steps

1. Open Email Sorter, **Settings > Betterbird**. Click **Download email-sorter-betterbird.xpi**. The Windows installer can also show you the file when it finishes (it is in `betterbird_addon\` in the install folder).
2. In Betterbird: **Tools > Add-ons and Themes**, press the gear icon, **Install Add-on From File...**, choose the `.xpi`.
3. The add-on is not signed by Mozilla. If Betterbird refuses it, either open **Settings > General > Config Editor** and set `xpinstall.signatures.required` to `false`, or use **Debug Add-ons > Load Temporary Add-on** and pick `manifest.json` from the unzipped file (that lasts until Betterbird restarts).
4. The add-on opens its page in Betterbird. Press **Link with Email Sorter** there. (No page? Press the *Sync Sorter* toolbar button.)
5. Email Sorter asks whether to link Betterbird. If it shows the same number as the page, press **Yes, link**. You can also copy the **pairing code** from Settings > Betterbird and paste it on that page.
6. Press **Sync now** in Settings > Betterbird (or the *Sync Sorter* toolbar button in Betterbird). With *Create a profile for each Betterbird account that does not have one yet* ticked (Settings > Betterbird), each account gets its own profile automatically.

## Sending

When you press Send in the app and confirm, the add-on gives the finished email to Betterbird's own mail sender, which uses your account and puts the copy in Sent. No window opens. Details are in the user guide under "Sending".

This needs **add-on 1.15 or newer**. When you install it, Betterbird says that it has **full, unrestricted access**. It shows that for every add-on that uses something internal, and sending without a window is internal (`send_api.js`, one function). Restart Betterbird after installing.

## HTTPS and the certificate

Needs **add-on 1.17 or newer**, and the app that comes with it. Install both; the pairing code stays the same. With only one of them new, nothing syncs and both sides say which one to update. They never fall back to plain HTTP.

The app makes its own certificate at each start. The add-on accepts that one by itself ("Trust Email Sorter's own certificate without asking" in its options; off means you are asked each time the app starts). Other certificates, such as your mail server's, are checked by Betterbird as always. The code is one short file, `link_api.js`. More in the user guide under "Betterbird sync".

## Changes in your mailbox (off by default)

**Settings > Betterbird > Changes in your mailbox** lets the app mark as read, archive, move and delete email in Betterbird, so in your real mailbox, when you press the button for it. It shows what that means first. Details are in the user guide under "Changes in your mailbox".

- This needs **add-on 1.16 or newer**. Restart Betterbird after installing it.
- While it is off, the app tells the add-on nothing about changes, so nothing can be moved or marked.
- The add-on asks Betterbird for permission to move and mark messages, and not for the one to delete them. "Delete" is a move to Trash.
- Archive is Betterbird's own Archive. Where it goes is set in Betterbird: Account Settings > Copies & Folders > Message Archives.
- The code is one short file, `changes.js`.

## Not connecting?

- **Settings > Betterbird** in the app and the add-on's page in Betterbird both say whether they are linked, and if not, why. The *Sync Sorter* button opens that page when something is wrong.
- Installing a new add-on over the old one keeps the link. **Removing** the old add-on first deletes its pairing code: link again.
- The page is also under **Add-ons and Themes > Extensions**, behind the wrench next to *Email Sorter sync*. If the wrench is grey, close Betterbird completely and open it again.

## Day to day

- The app shows a banner when Betterbird is not open, with an **Open Betterbird (hidden)** button.
- New mail arrives through Betterbird's own new-mail signal plus a light watcher on the Inbox counts, so it shows up within seconds. **Settings > Betterbird** shows the status line with what the add-on is watching; include that line if you report a problem.
- A message you send to yourself is stored once as Sent and once as Inbox.

## Screenshot

The add-on's options page is inside Betterbird, so there is no screenshot of it in this repository. Contributions of one are welcome (blur your addresses).
