# Contributing to GhostCore

Thanks for helping! The project is small on purpose: Python standard library + `websockets` on the server, plain JavaScript in the
dashboard, no build step.

## Set up

```bash
git clone https://github.com/Flow-user-xd/GhostCore.git
cd GhostCore
pip install -r requirements.txt
python tools/install_git_hooks.py          # secret scan before every commit
python -m unittest discover -s tests       # about 4 minutes; what needs a browser is skipped when there is none
```

For the browser tests and the fingerprint audit you also need Playwright and a Chromium (set `GHOSTCORE_TEST_CHROMIUM` to its path):

```bash
pip install playwright && python -m playwright install chromium
python tests/fp_audit/run.py
```

On a Windows PC, `python tests\mismatch_probe\run_probe.py` compares a profile with the untouched browser: run it before and after a change to the page script or the supervisor. Its checks are those of the button "Check this profile" (`check_rules.py`): a new one there needs a group, a name that is true when it passes, and advice when the person can do something about it. `python tests/leak_audit/run.py --chromium PATH` is the
one to run after a change to the bridge or the launch switches: it looks at a profile from the side of the proxy, and at the end at browsers that do leak, to be sure it would notice.

## What makes a good contribution

* **A detection you can reproduce.** Add a check to `tests/fp_audit/audit.js` / `run.py` that fails today, then fix it. Explain *how a site
  would notice* in the pull-request description.
* **Fewer traces, not more hooks.** Prefer making the browser report the right value natively (see `cdp_supervisor.py`) over patching a
  JavaScript API. A replaced function must be indistinguishable from the original: add its literal to `METHOD` or `GETTER` in `ghostcore_extension/inject.js` (the comment there says why each needs its own) and
  replace it with `hook` / `hookGetter` / `fixedGetter`, which keep name, length, flags, own keys, brand check and error stack. `tests/test_native_look.py` compares the result with an untouched browser.
  What a worker has as well belongs between the "shared with workers" marks, so both run the same lines.
* **Send DevTools settings in one burst that ends with the go-ahead** (`_configure_page` in `cdp_supervisor.py`). A held page may have no renderer yet; waiting for its answer means waiting for the time-out.
* **Never open a tab with its address already in it** (`Target.createTarget` with a url). The browser does not hold such a tab, so the page can be quicker than its settings, and its first request cannot log in to the bridge.
  Open it empty, wait for its settings, then navigate: `open_tab` and `_open` in `cdp_supervisor.py` do that.
* **Every way to a browser is `where`**: its private line (`cdp_pipe.PipeLine`) or the number of its automation port. Code that takes only a port does not work for an ordinary profile. A helper browser of your own belongs on a private
  line with `keep=False`, so it ends with the program that started it.
* **An extension's service worker is stored by the browser** with every file it reads, under its file name and the extension's version. `_renew_version` in `stealth_engine.py` gives both a new name at every start;
  without it the worker lives on with the files of the first start. Test things that concern the extension with a second and a third start of the same profile.
* **Never call a function the browser has for extensions (`chrome....`) from outside in an extension's service worker before its own script has run**: that hangs the worker, and with it the login to the proxy. Let the script set a
  variable and read that (`voicesAreThere`).
* **A voice of the extension may only announce the events in `voices.py`** (`_EVENTS`). With any other word in the manifest the browser refuses the whole extension, page protection included. The names of the Windows voices are copied from
  real PCs, oddities included; please send a dump with a new one.
* **Tests must not lean on `TZ`.** Linux browsers take the time zone from that variable, Windows browsers do not, so it can hide a missing override.
* **Security first for anything that touches the API.** New calls go into `GET_ROUTES` / `POST_ROUTES`, check their input before they change anything, and raise `ApiError` with a sentence for the person.
* **What stays behind when a profile is taken to another PC** is listed at the top of `profile_move.py`, and the same lists are applied on the way in, because a file can come from anybody. When Chromium gets a new file or permission that
  only means something on one PC (keys, devices, folders, the network), it belongs there.
* **A text of the dashboard has a Hindi one** in `src/data/hindi.js`, when it is a button, a heading, a label or a short sentence. Change both; `tests/test_hindi.py` names an entry whose English text is gone. What a person typed (names, groups,
  notes) stands inside `translate="no"`, so it is never looked up there.
* **`pip install ruff`, then `ruff check .`** before a pull request; `tests/test_style.py` does the same when ruff is there. The JavaScript is checked on GitHub (`tools/eslint.config.mjs`).
* **`server.py` and its parts** (`server.PARTS`: `api.py`, `web.py`, `places.py` ...). What several of them need (the lists, the open browsers, the settings) stands in `server.py`; a part reaches it as `app.name`, and
  another part as `part.name`. Never `from places import ...`: the name is looked up when it is used, so a test can replace it (`patched(...)` in `tests/server_harness.py` finds the file it lives in).
  `tests/test_style.py` tells you when such a name does not exist.
* **GhostCore usually has no window** (`tools/start_in_tray.py`): nobody sees what is printed. What the person has to know belongs in the dashboard, at the profile, or in a message of the icon (`_icon` in `tray_icon.py`).
  `start.bat --window` shows everything while you work on it.
* Windows is the supported platform: keep paths and process handling Windows-friendly. `.bat` files must have Windows line endings (`.gitattributes` takes care of it). A batch file is read by position while it runs: whatever follows a
  command that can take long (`server.py`) belongs into the same pair of brackets, because an update may replace the file meanwhile.

## Never commit

`profiles.json`, `proxies.json`, `templates.json`, `recycle_bin.json`, `activity.json`, `settings.json`, `auto_backup.json`, `password.json`, `backups/`, `*.bak`, `*.gcprofile`, `ghostcore.token`, cookie exports, or logs. They contain proxy logins, sessions and addresses. The pre-commit hook
(`tools/secret_scan.py`) blocks them; `.gitignore` lists them. In examples and tests use addresses reserved for examples (`203.0.113.x`, `198.51.100.x`, `example.com`): the scan lets those pass.

## Pull requests

Small, focused changes with a short explanation of the problem and how you verified the fix (test output is perfect).
