# Security

Email Sorter handles private mail, so please report security problems privately and not in a public issue.

**How:** use GitHub's *Security > Report a vulnerability* on this repository (private advisory). If that is not available, open an issue that says only that you have a security report, without details, and a maintainer will contact you.

**Worth reporting:** anything that lets a web page or another program on the computer read mail from the local server without the launch key or PIN, weaknesses in the PIN encryption or the Betterbird pairing, the viewer running scripts or loading remote content when it should not, path escapes from the export folders, the updater running an installer that does not match the release checksum.

**Design in brief:** the server binds to `127.0.0.1`; a one-time launch key or the PIN is required; every request needs `X-Requested-With`; messages render in a sandboxed frame with scripts off and remote images blocked; PIN data is AES-256-GCM with a scrypt-derived key; the Betterbird link uses signed, non-replayable requests. Known limits are listed at the end of [docs/USER-GUIDE.md](../docs/USER-GUIDE.md).

Supported version: the latest release.
