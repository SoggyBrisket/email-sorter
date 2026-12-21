# Third-party software

Email Sorter itself is licensed under the GNU AGPL-3.0 (see `LICENSE` in the main folder; commercial licenses: `COMMERCIAL-LICENSE.md`). The packages below are compatible with it. It uses the Python standard library for almost everything.
These packages are downloaded or bundled only where noted; each keeps its own license.

| Package | Used for | License | Where |
|---|---|---|---|
| [cryptography](https://github.com/pyca/cryptography) | PIN encryption (AES-256-GCM, scrypt) | Apache-2.0 or BSD-3-Clause | all installs |
| [anthropic](https://github.com/anthropics/anthropic-sdk-python) | optional Claude API step | MIT | all installs |
| [pywebview](https://github.com/r0x0r/pywebview) | optional frameless native window | BSD-3-Clause | Windows only |
| [pythonnet](https://github.com/pythonnet/pythonnet) (pywebview dependency) | talking to WebView2 | MIT | Windows only |
| [Python](https://www.python.org/) embeddable package | runs the app inside `EmailSorter-Setup.exe` | PSF License | Windows installer only |
| [Inno Setup](https://jrsoftware.org/isinfo.php) | builds the Windows installer (not shipped inside it) | Inno Setup License | build time |

The Windows installer also relies on Microsoft Edge WebView2, which ships with Windows 10/11, for the native window.
