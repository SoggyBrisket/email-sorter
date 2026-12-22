# Live sync with Betterbird (or Thunderbird)

The add-on reads your mail folders in Betterbird and hands new mail to Email Sorter as it arrives, so you do not need to export anything. It works for any account Betterbird has: Gmail, Outlook, Proton (through Proton Bridge, a paid-plan feature), any IMAP account.

It is **signed** between the add-on and the app with a pairing code that is never sent over the connection, it only talks to `127.0.0.1`, and it sends nothing anywhere else. It never deletes or moves mail. It cannot send mail: it opens Betterbird's write window and you press Send there.

## Steps

1. Open Email Sorter, **Settings > Betterbird**. Click **Download email-sorter-betterbird.xpi**. The Windows installer can also show you the file when it finishes (it is in `betterbird_addon\` in the install folder).
2. In Betterbird: **Tools > Add-ons and Themes**, press the gear icon, **Install Add-on From File...**, choose the `.xpi`.
3. The add-on is not signed by Mozilla. If Betterbird refuses it, either open **Settings > General > Config Editor** and set `xpinstall.signatures.required` to `false`, or use **Debug Add-ons > Load Temporary Add-on** and pick `manifest.json` from the unzipped file (that lasts until Betterbird restarts).
4. Back in Email Sorter, copy the **pairing code** on the same Settings > Betterbird page.
5. In Betterbird: **Tools > Add-ons and Themes > Email Sorter sync > Options**. Paste the code and press **Test connection**.
6. Press **Sync now** in Settings > Betterbird (or the *Sync Sorter* toolbar button in Betterbird). With *Create a profile for each Betterbird account that does not have one yet* ticked (Settings > Betterbird), each account gets its own profile automatically.

## What the add-on does when you write

It opens Betterbird's write window for a new message, a reply, reply all or a forward, with what the app hands it (From, To, Cc, Bcc, and from *Reply with help…* also the subject, text and attachments). It gives that window the colours of the app's theme and places it over the app. Other Betterbird windows are not touched, and the colours are not part of the message.

You press Send in that window. The add-on has no permission to send.

This needs **add-on 1.14 or newer**. The app hands an older add-on nothing to open and shows a banner with the download.

## Day to day

- The app shows a banner when Betterbird is not open, with an **Open Betterbird (hidden)** button.
- New mail arrives through Betterbird's own new-mail signal plus a light watcher on the Inbox counts, so it shows up within seconds. **Settings > Betterbird** shows the status line with what the add-on is watching; include that line if you report a problem.
- A message you send to yourself is stored once as Sent and once as Inbox.

## Screenshot

The add-on's options page is inside Betterbird, so there is no screenshot of it in this repository. Contributions of one are welcome (blur your addresses).
