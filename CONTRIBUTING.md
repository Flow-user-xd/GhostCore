# Contributing to GhostCore

Thanks for helping! The project is small on purpose: Python standard library + `websockets` on the server, plain JavaScript in the
dashboard, no build step.

## Set up

```bash
git clone https://github.com/Flow-user-xd/GhostCore.git
cd GhostCore
pip install -r requirements.txt
python tools/install_git_hooks.py          # secret scan before every commit
python -m unittest discover -s tests -v    # fast checks, no browser needed
```

For the fingerprint audit you also need Playwright's Chromium:

```bash
pip install playwright && python -m playwright install chromium
python tests/fp_audit/run.py
```

## What makes a good contribution

* **A detection you can reproduce.** Add a check to `tests/fp_audit/audit.js` / `run.py` that fails today, then fix it. Explain *how a site
  would notice* in the pull-request description.
* **Fewer traces, not more hooks.** Prefer making the browser report the right value natively (see `cdp_supervisor.py`) over patching a
  JavaScript API. Every new hook must keep the function name, length, descriptor flags, `toString`, brand check and stack trace of the original
  (use `makeNative` in `ghostcore_extension/inject.js`; `normalizeApi()` restores the rest) and must also be mirrored in workers if the page
  hook is observable there (`_WORKER_SHIM` in `stealth_engine.py`).
* **Security first for anything that touches the API.** New endpoints need input validation and must go through `_guard()`.
* Windows is the supported platform: keep paths, line endings (`.bat` and `server.py` use CRLF) and process handling Windows-friendly.

## Never commit

`profiles.json`, `proxies.json`, `*.bak`, cookie exports, or logs. They contain proxy logins and sessions. The pre-commit hook
(`tools/secret_scan.py`) blocks them; `.gitignore` lists them.

## Pull requests

Small, focused changes with a short explanation of the problem and how you verified the fix (test output is perfect).
