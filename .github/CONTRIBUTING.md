# Contributing

Thank you for helping. The quickest useful contributions are **rules**: senders and subjects the built-in rules miss.

1. Fork and clone, then `python app/start.py` (see [docs/DEVELOPING.md](../docs/DEVELOPING.md)).
2. Rules live in `app/config/rules_common.json`, `rules_proton.json`, `rules_gmail.json`. Add a case for each change to `app/tests/cases.json` and run `python app/tests/run_cases.py`.
3. For code changes keep to the standard library where possible, and keep the safety rules: exports read-only, nothing applied outside the app, a confirmation before anything is removed, unsubscribed or sent.
4. Open a pull request with the template filled in.

**Never** include real email, addresses, mail screenshots or exports in issues, pull requests or tests. Use the demo data (`app/demo.py`) or invent examples at `example.com`.

The project is under the AGPL-3.0, and the owner also offers commercial licenses. By contributing you agree to the [contributor agreement](../docs/CLA.md): you keep your copyright and give the owner a free, perpetual license to use and relicense your contribution, including commercially.
