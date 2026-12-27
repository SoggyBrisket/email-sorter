# Security

Email Sorter handles private mail, so please report security problems privately and not in a public issue.

**How:** use GitHub's *Security > Report a vulnerability* on this repository (private advisory). If that is not available, open an issue that says only that you have a security report, without details, and a maintainer will contact you.

**Worth reporting:** anything that lets a web page or another program on the computer read mail from the local server without the launch key or PIN, weaknesses in the PIN encryption or the Betterbird pairing, the viewer running scripts or loading remote content when it should not, path escapes from the export folders, the updater running an installer that does not match the release checksum or signature, anything that lets another program pose as the app to the Betterbird add-on.

**Design in brief:** the server binds to `127.0.0.1`; a one-time launch key or the PIN is required; every request needs `X-Requested-With`; messages render in a sandboxed frame with scripts off and remote images blocked; PIN data is AES-256-GCM with a scrypt-derived key; the Betterbird link is HTTPS with a certificate made at each start (its key is only in memory) whose fingerprint is part of the pairing proof, and uses signed, non-replayable requests, and the add-on uses no answer that is not signed by the app; updates come only from this repository's releases over HTTPS, are checked against the release checksums (and an Ed25519 signature once a key is set in `app/update_key.txt`), and roll back if the new version cannot start; all build and run-time packages are pinned with checksums. Known limits are listed at the end of [docs/USER-GUIDE.md](../docs/USER-GUIDE.md).

Supported version: the latest release.
