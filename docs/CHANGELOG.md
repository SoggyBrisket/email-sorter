# Changelog

Versions are calendar style: year.month.day.build. This repository starts at this version; earlier development history is not included.

## 2026.12.21.6
- **Sending safety (add-on 1.11.0, install it).** Add-on 1.9 and older treated a new message as a reply to "the message with no id", which Betterbird matched to an arbitrary email, so a test to yourself could go to a stranger. Now:
  - the app hands an add-on older than 1.11 nothing to open or send, and shows a banner with the download;
  - the add-on only uses a message whose Message-ID and sender match the app exactly;
  - before Send now, Betterbird's own To, Cc and Bcc must be exactly the people shown in the confirmation, the sender address must exist in Betterbird and the window must have finished loading; otherwise nothing is sent and the window stays open;
  - each request is handled once, also across a Betterbird restart.
- **Crashes.** If the app's own window crashes, the app keeps running and opens the browser window instead of stopping. An unexpected stop shows a message and is written to `data/app.log`, with crash details from Python. Windows calls now declare their exact types (64-bit window and monitor handles were being cut in half).
- **Side bar** with Urgent and the categories, a top bar for folders and tools, and Settings > Menu to move, hide or tuck items under More and to hide single categories.
- **Fake Betterbird** (test edition) in its own window, running the real add-on.
- **Test edition is a separate download** (its own pre-release, "Test edition <version>"), so it is not mixed up with the normal installer.
- **App icon.** A new icon (envelope with sorted category tabs) for the window, taskbar, shortcuts, installer and the Betterbird add-on. The app's own window now shows it instead of the Python icon, and is grouped in the taskbar as Email Sorter.
- Removed unused code and styles; the guides describe the current app only. CI runs Ubuntu and Windows on each push; macOS on demand.
