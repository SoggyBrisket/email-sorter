# Live sync with Betterbird (or Thunderbird)

The add-on reads your mail folders in Betterbird and hands new mail to Email Sorter as it arrives, so you do not need to export anything. It works for any account Betterbird has: Gmail, Outlook, Proton (through Proton Bridge, a paid-plan feature), any IMAP account.

It is **signed** between the add-on and the app with a pairing code that is never sent over the connection, it only talks to `127.0.0.1`, and it sends nothing anywhere else. It never deletes or moves mail. Sending (new messages, Reply, Send now) needs two switches: **Settings > Writing mail > Show "Send now"** in the app **and** the *allow send* option in the add-on.

## Steps

1. Open Email Sorter, **Settings > Betterbird**. Click **Download email-sorter-betterbird.xpi**. The Windows installer can also show you the file when it finishes (it is in `betterbird_addon\` in the install folder).
2. In Betterbird: **Tools > Add-ons and Themes**, press the gear icon, **Install Add-on From File...**, choose the `.xpi`.
3. The add-on is not signed by Mozilla. If Betterbird refuses it, either open **Settings > General > Config Editor** and set `xpinstall.signatures.required` to `false`, or use **Debug Add-ons > Load Temporary Add-on** and pick `manifest.json` from the unzipped file (that lasts until Betterbird restarts).
4. Back in Email Sorter, copy the **pairing code** on the same Settings > Betterbird page.
5. In Betterbird: **Tools > Add-ons and Themes > Email Sorter sync > Options**. Paste the code and press **Test connection**.
6. Press **Sync now** in Settings > Betterbird (or the *Sync Sorter* toolbar button in Betterbird). With *Create a profile for each Betterbird account that does not have one yet* ticked (Settings > Betterbird), each account gets its own profile automatically.

## What the add-on does for the compose window

It opens a new message, a reply, reply all or a forward with To, Cc, Bcc, subject, text and attachments the app hands it. Attachments are fetched from the app over the same signed connection, one at a time.

Writing and sending from the app needs **add-on 1.12 or newer**. The app hands an older add-on nothing to open or send and shows a banner with the download: older add-ons could turn a new message into a reply to some other email in your mailbox.

For **Send now** the add-on builds the message in a Betterbird compose window, minimizes it, checks it (the exact message was found; Betterbird's To, Cc and Bcc are exactly the people you chose) and sends Betterbird's own copy back to the app. The app shows it as the last question, **Send this?**. Only your Send there sends it, and only if the message in Betterbird has not changed since. Cancel closes it in Betterbird. See "Send now" in the user guide.

## Day to day

- The app shows a banner when Betterbird is not open, with an **Open Betterbird (hidden)** button.
- New mail arrives through Betterbird's own new-mail signal plus a light watcher on the Inbox counts, so it shows up within seconds. **Settings > Betterbird** shows the status line with what the add-on is watching; include that line if you report a problem.
- A message you send to yourself is stored once as Sent and once as Inbox.

## Screenshot

The add-on's options page is inside Betterbird, so there is no screenshot of it in this repository. Contributions of one are welcome (blur your addresses).
