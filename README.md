<p align="center">
  <img src="assets/logo.png" alt="GhostCore" width="220">
</p>

<h1 align="center">GhostCore</h1>
<p align="center"><b>A local anti-detect browser studio built on portable Ungoogled Chromium.</b><br>
Separate browser profiles with their own fingerprint, proxy, cookies and storage — managed from a dashboard that never leaves your machine.</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg?style=flat-square"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-blue.svg?style=flat-square">
  <img alt="Platform: Windows first" src="https://img.shields.io/badge/platform-Windows%20(first)-lightgrey.svg?style=flat-square">
  <img alt="Status: beta" src="https://img.shields.io/badge/status-beta-orange.svg?style=flat-square">
</p>

> **Status: beta.** Windows is the only supported platform (profiles are Windows 10/11 desktops and laptops; macOS, Linux and mobile profiles are not offered). The fingerprint layer is measured with an automated audit
> (see [Measured results and honest limits](#measured-results-and-honest-limits)) — it is **not** a drop-in equal of commercial
> products such as Multilogin or AdsPower, and this README says where and why.

---

## What it does

- **Profiles** — each profile is its own Chromium user-data folder with its own fingerprint seed, hardware preset, screen, language,
  time zone, proxy, cookies and local storage. Quick-random, bulk create (1–20) and clone.
- **Fingerprint control** — user agent and Client Hints, platform, CPU cores, device memory, screen, languages, time zone and locale,
  WebGL vendor/renderer, canvas / audio / font-metric noise, WebRTC mode (engine default / public IP only, WebRTC works through the public address and no local address is shown / off: the whole WebRTC API is removed, names included; a proxied profile never lets UDP skip the proxy), plugins, battery, and more.
- **Proxy pool** — HTTP / SOCKS5, protocol auto-detection, latency checks, geo lookup to match time zone and language. SOCKS5 and
  authenticated proxies run through a local bridge so the browser never needs the credentials.
- **Cookie manager** — import / export (JSON or text cookie files) straight into a profile's cookie database.
- **Backup / restore** of profile definitions, **CLI export** of launch commands (CMD, PowerShell, Bash).
- **Location and language** — with a proxy, both follow the proxy's exit address at every launch ("Match to the proxy automatically"). Switch that off to type your own coordinates and languages; the time zone keeps following the proxy.
  A profile with a proxy and no known position answers "location unavailable", never this PC's real position. Websites still have to ask for permission.
- **Self-audit** — `tests/fp_audit` loads a profile in a real Chromium and checks what a website can observe (below).

## How the protection is layered

| Layer | What it does | Why it matters |
| --- | --- | --- |
| **1. Native DevTools layer** (`cdp_supervisor.py`) | Keeps one DevTools connection per running profile and applies user agent + Client Hints, platform, languages / `Accept-Language`, time zone, locale, CPU cores and screen **natively** to every tab, cross-process iframe and every dedicated / shared / service worker *before its first script runs*. | Values come from the browser itself, so `Date`, `Intl`, CSS media queries, workers and HTTP headers all agree. No JavaScript patching to detect. It never calls `Runtime.enable`. |
| **2. Extension layer** (`ghostcore_extension/`) | Canvas, audio, WebGL strings, font metrics, WebRTC, plugins, … Hooks are installed so they look native: same function names, lengths and descriptor flags, `[native code]` strings, original brand checks ("Illegal invocation"), scrubbed stack traces. Wherever the browser already reports the right value natively, **no hook is installed at all**. | Fewer hooks means fewer traces. What remains is mirrored inside workers so page and worker agree. |
| **3. Network layer** (`proxy_bridge.py`) | Per-profile proxy with credentials kept out of the browser command line; headers match the profile. | The IP, `Accept-Language`, time zone and WebRTC story is consistent. |

If `websockets` is not installed (or `GHOSTCORE_CDP_SUPERVISOR=0`), only layer 2 runs. That is a **weaker fallback**: `Date` strings
and workers loaded from a URL then show the machine's real time zone / hardware, and GhostCore logs a warning saying so.
`pip install -r requirements.txt` keeps layer 1 on. (There is no second injector any more.)

## Quick start (Windows)

```bat
git clone https://github.com/Flow-user-xd/GhostCore.git
cd GhostCore
start.bat
```

`start.bat` checks for Python 3 (and offers to install it), installs `requirements.txt`, offers to download a portable
Ungoogled Chromium (you pick one of the latest versions; the download is checked against its published SHA-256), and opens the
dashboard with a private link (`http://localhost:3000/?gc_token=...`, also printed in the window). If you close the tab, use that link
again; the token lives in `ghostcore.token` next to `server.py`.

Manual start:

```bash
pip install -r requirements.txt
python setup_portable_chromium.py --interactive
python server.py
```

## Measured results and honest limits

`tests/fp_audit/run.py` starts a real Chromium the same way GhostCore does, opens a page that behaves like a fingerprinting script, and
checks **about 68 things** (the list grows whenever a new leak is found): configured values appear everywhere; main page, same-origin / `about:blank` / `srcdoc` / sandboxed iframes, dedicated,
blob, shared and service workers all agree; time zone and locale are consistent in `Date`, `Intl` and `toLocaleString`; HTTP headers match
`navigator`; canvas and audio output is stable between runs; flat-colour canvases are untouched; and — the part that matters most for
anti-detection — **every patched API is compared with an untouched Chromium** (function name, length, property descriptor flags, own keys,
`Function.prototype.toString`, error messages, error stack frames, brand checks).

```bash
pip install playwright websockets && python -m playwright install chromium
python tests/fp_audit/run.py                    # both bundled profiles, exit code 1 on any failure
python tests/fp_audit/run.py --no-cdp           # see what the extension-only fallback leaks (10 of the 68 checks fail without layer 1)
```

Last measured (Chromium 153, Linux, software GL): **0 failures on the bundled Windows/Asia-Kolkata profile and on the Windows/America-New_York
profile.** The audit is a regression test for *the tampering traces we know how to look for*; passing it is necessary, not sufficient.

What GhostCore **cannot** do (and what it does not claim):

- **It is not a patched browser core.** Commercial anti-detect browsers modify Chromium in C++ and ship databases of real device
  fingerprints. GhostCore uses DevTools overrides plus an injected extension on stock Ungoogled Chromium. That is simpler, auditable and
  free, but a sophisticated detector can find traces that a C++ patch would not leave. No parity with Multilogin / AdsPower is claimed.
- **Windows only, and most of the machine is real.** GhostCore changes what can be changed natively (user agent and client hints, time zone,
  language, screen) and adds seeded noise only where noise is safe (canvas, audio, WebGL readback). Everything else is the *real* machine's, in
  every context: GPU limits, extension lists and shader precision, installed fonts and text metrics, scrollbar width, speech voices, media codecs
  and DRM. Two consequences: **all profiles on one PC share the same fonts** (a site can tell they run on similar hardware, even though the
  canvas / audio / user-agent differ), and a claimed GPU that differs a lot from your real one (an RTX 4090 on a laptop with Intel graphics)
  can be exposed through WebGL limits or WebGPU limits. Pick a claimed GPU of the same vendor family as your real one when that matters.
  Profiles saved by older versions with a macOS / Linux / mobile claim are converted to Windows 11 when they load (logged once).
- **Canvas / audio noise is deterministic per profile.** That stops cross-profile linking by hash, but a site that compares a canvas against a
  server-side reference render can still notice noise. The noise depends only on a pixel's position, so the same pixel is changed the same
  way by `getImageData` (any region), `toDataURL`, `toBlob`, WebGL `readPixels`, attached or detached canvases, and inside workers. It is skipped
  on flat content (flat fills, QR codes, a cleared WebGL colour) and on reads of fewer than 64 pixels (colour pickers and hit-testing need exact
  values) — so a page that reads a canvas pixel by pixel gets the real values for those reads and can notice that they disagree with a
  whole-canvas read (the probe measures how often).
- **A tab opened by another program with a URL already in it** can run its first script a few milliseconds before the native overrides land
  (the extension covers most fields in that window). In our tests, tabs the user opens and then navigates, and pop-ups opened from a page inside the profile, are configured before their first script.
- **Service workers are not held back by Chromium.** Dedicated and shared workers are paused until GhostCore has configured them, so even their first
  statement sees the profile's values (the audit checks this). Chromium does not reliably pause service workers, so GhostCore sends all their overrides
  in a single burst the moment they appear. In our runs that was always in time, but a heavily loaded machine could let a service worker's first few
  milliseconds run with the real values.
- **IP quality, behaviour, TLS / HTTP2 fingerprints and account history are outside the browser's control.** Residential vs. data-centre proxies
  and human-like behaviour decide a lot. The TLS fingerprint is real Chromium's (good), but it belongs to the Chromium *build* you installed; GhostCore
  keeps the user-agent major version in sync with it.
- **Not tested against commercial bot-management products.** Public test pages (CreepJS, BrowserScan, Pixelscan, …) are a convenience
  (`test_fingerprint.py`), not proof; their scores change and some are themselves heuristic.

### The mismatch probe

`tests/mismatch_probe/run_probe.py` asks a different question from the audit above: *does the profile contradict itself, or the real
machine's browser, anywhere a website can look?* It opens one page in an untouched browser and in a GhostCore profile (Berlin, German, claimed
RTX 4070) and judges about 70 things: identity in iframes, popups, workers, shared and service workers; `Sec-CH-UA` header versus
`navigator.userAgentData`; canvas, audio and WebGL read back consistently while still differing from the real machine; GPU limits, text metrics,
scrollbars and fonts staying real; WebGL and WebGPU naming the same GPU. **Run it on your Windows PC — only there do the real GPU, fonts and
scrollbars exist:**

```bash
python tests\mismatch_probe\run_probe.py                 # uses browser_core\chrome.exe; two windows open for about 15 s each
python tests\mismatch_probe\run_probe.py --json report.json
python tests\mismatch_probe\run_probe.py --webrtc Chrome --stun   # judge a profile whose WebRTC mode is "Public IP only" (stored as Chrome; also: Engine, Disabled); --stun asks Google's public STUN server once
python tests\mismatch_probe\webrtc_flags.py             # which WebRTC policy switch does this engine honour? (asks Google's public STUN server once; --no-stun skips it)
```

Last measured (Chromium 153, Linux, software GL): 73 checks, 0 failures. A failure on Windows is a real finding: send `report.json`.

Found a leak? Please open an issue with the profile, Chromium version and the check that exposes it — that is exactly what the audit is for.

## Security and privacy model

GhostCore holds proxy logins and session cookies, so the dashboard is hardened on purpose:

- **Loopback only.** Listens on `127.0.0.1`. `GHOSTCORE_ALLOW_LAN=1` opts in to other interfaces (not recommended).
- **Access token.** Every API call and every file needs a random token (`ghostcore.token`, or `GHOSTCORE_API_TOKEN`). Opening the private
  link swaps it for an `HttpOnly`, `SameSite=Strict` cookie; scripts send `X-GhostCore-Token`. Other programs on the PC cannot drive your
  profiles through `localhost:3000`. The token is never logged. **Keep `ghostcore.token` private; it is in `.gitignore`.**
- **Proxy bridge login.** The local bridge refuses callers without a per-launch secret (`407`), which the profile's own extension supplies.
  Other local programs cannot borrow your proxies through the bridge port. `GHOSTCORE_BRIDGE_AUTH=0` disables this.
- **Safe storage.** `profiles.json` / `proxies.json` are written atomically with three rolling backups and recovered automatically if damaged.
- **Cross-site protection.** Requests with a foreign `Host` / `Origin`, or that the browser labels `Sec-Fetch-Site: cross-site`, are refused
  (blocks DNS rebinding and malicious web pages poking `localhost:3000`). No CORS headers are ever sent.
- **Strict CSP and security headers**; no inline scripts, no third-party requests — fonts are bundled (SIL OFL, see `assets/fonts`).
- **Only the dashboard's own files are served** (allow-list); `profiles.json`, `proxies.json`, logs and source files never are.
- **Input validation**: profile ids, POST sizes, cookie-database paths, batch-file text (no `shell=True` anywhere).
- **Secrets at rest.** Proxy passwords are sealed with **Windows DPAPI** (bound to your Windows account) and verified by a round-trip before
  they replace the plain text; anything that cannot be sealed stays readable rather than being lost. This protects files at rest — backups,
  cloud-sync folders, copied folders, accidental commits. It does **not** protect against malware already running as you.
- **DevTools port.** The debugging port only accepts connections from the dashboard's own origins (`--remote-allow-origins`), so a web page cannot
  attach to a running profile. Override with `GHOSTCORE_CDP_ORIGINS`.
- **Supply chain.** The Chromium download must come from the expected GitHub release URL, match its published SHA-256 (or
  `GHOSTCORE_CHROMIUM_SHA256`), and pass archive sanity checks; the Python installer's Authenticode signature is verified.
- **No telemetry.** Network calls GhostCore itself makes: GitHub (Chromium releases) and an HTTPS IP-geolocation lookup for the proxy IPs you
  add. At launch it is asked through the proxy itself (the exit address); saving a profile and the proxy preview still look up the entry address directly (`GHOSTCORE_GEO_LOOKUP=0` disables every lookup; you then set time zone / locale by hand). Browser-level background traffic (sync, breakpad, domain
  reliability, pings) is switched off for profiles.

See [SECURITY.md](SECURITY.md) to report a vulnerability.

### Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `GHOSTCORE_PORT` | `3000` | Dashboard port. |
| `GHOSTCORE_ALLOW_LAN` | off | `1` listens on all interfaces. Only on a trusted network. |
| `GHOSTCORE_GEO_LOOKUP` | on | `0` disables IP-geolocation lookups for proxies. |
| `GHOSTCORE_CDP_SUPERVISOR` | on | `0` disables the native DevTools layer (weaker fallback). |
| `GHOSTCORE_CDP_ORIGINS` | dashboard origins | Comma-separated origins allowed to use a profile's DevTools port. |
| `GHOSTCORE_CHROMIUM_SHA256` | — | Expected SHA-256 for a Chromium zip that has no published digest. |
| `GHOSTCORE_CDP_TRACE` | off | `1` prints which DevTools targets the supervisor configured (debugging). |
| `GHOSTCORE_API_TOKEN` | generated | Use this dashboard token instead of the one in `ghostcore.token`. |
| `GHOSTCORE_BRIDGE_AUTH` | on | `0` lets any local program use a profile's proxy bridge (not recommended). |
| `GHOSTCORE_CHROMIUM_PATH` | — | Use this Chromium executable instead of `browser_core/chrome.exe`. |
| `GHOSTCORE_BRIDGE_READY_WAIT` | `10` | Seconds the bridge holds a login-less request while the extension starts (`0` = refuse at once). |
| `GHOSTCORE_GEO_URL` | built-in | Use this URL for the exit-IP lookup (it must answer in the ipwho.is or ipinfo.io format). |
| `GHOSTCORE_HOST_SNAPSHOT` | on | `0` skips the one browser run that reads this PC (threads, memory, screen, Windows build); values then come from the OS. |
| `GHOSTCORE_HOST_SNAPSHOT_FILE` | `host_snapshot.json` | Where that reading is cached (it is redone when Chromium or Windows is updated). |
| `GHOSTCORE_HOST_LIMITS` | on | `0` lets a profile claim more threads / memory / screen than this PC has (a website can then see the difference). |

## Hardware choices in the profile editor

The Edit Profile dialog offers one graphics-card list (39 real Windows GPUs). The thread, RAM, screen and Windows lists show what that card class is
sold with **and** what this PC can really claim; what is not possible is greyed out with the reason. A rare pairing (an RTX 4090 with 12 threads)
stays selectable with a warning. A profile never claims more threads than this PC has, another memory size than its own, or a smaller screen,
because a website can measure each (parallel workers, the `Sec-CH-Device-Memory` header, a maximised window).

If you want such a claim anyway, tick **Allow choices this PC cannot really have** in that profile's editor (off by default, per profile). The
dialog then lists what a website could catch for the open profile. Nothing it does affects your PC; it only changes what that profile tells websites.
The Windows version and scale stay the PC's own. `python tests/mismatch_probe/run_probe.py --beyond` measures what is detectable on your PC.

## Tests

```bash
python -m unittest discover -s tests -v     # secret store, token, storage, cookies, bridge, geo, GPU strings, noise, HTTP security (no browser needed)
python secure_store.py                      # on Windows: real DPAPI round-trip self-test
python tests/fp_audit/run.py                # fingerprint audit in a real Chromium
python tests/location_editor_check.py --chromium PATH   # the location and language part of Edit profile, in the real dashboard
python tests/leak_audit/run.py --chromium PATH   # leak audit: DNS, IPv6, WebRTC, direct connections, version sync (real Chromium)
```

Tools: `tools/capture.html` + `tools/capture_to_preset.py` (turn a real PC into a preset), `tools/build_catalog.py` (regenerates
`src/data/deviceCatalog.js` from `profile_rules.py`; `--check` for CI), `tools/retire_dead_files.py`.

`tools/secret_scan.py` runs as a git pre-commit hook (`python tools/install_git_hooks.py`) and refuses commits that contain `profiles.json`,
`proxies.json` or anything that looks like a proxy login.

## Project layout

```
server.py              dashboard server + REST API (loopback, hardened)
stealth_engine.py      profile launcher, extension generator, native-override settings
cdp_supervisor.py      persistent DevTools supervisor (tabs, iframes, workers)
secure_store.py        DPAPI sealing of stored proxy passwords
store.py               atomic JSON storage with rolling backups and recovery
cdp_client.py          small DevTools client: graceful close, discovery of running browsers
cookie_ops.py          cookie import / export / clear through the browser
proxy_bridge.py        local proxy bridge (SOCKS5 / authenticated HTTP, per-launch secret, extension check-in)
geo_lookup.py          time zone / language from the proxy's exit address, asked through the proxy
gpu_strings.py         WebGL vendor / renderer strings in the shape a real Chrome reports; WebGPU vendor / architecture (Dawn table)
client_hints.py        the Sec-CH-UA brand list exactly as Chromium builds it (one function, used by headers and JavaScript)
os_support.py          converts saved macOS / Linux / mobile profiles to Windows (GhostCore is Windows-only)
ghostcore_extension/   per-profile MV3 extension (inject.js = page-level hooks)
index.html, app.js, …  dashboard UI           tests/   unit tests + fingerprint audit
```

## Responsible use

GhostCore is for QA and cross-browser testing, privacy research, security testing of your own systems, agencies managing client accounts
they are authorised to operate, and anyone who simply does not want to be tracked across the web. **Do not use it for fraud, to evade a
ban imposed for abuse, to harass, or to break the law or a service's terms where those matter to you.** You are responsible for how you use
it. The software is provided as is, without warranty.

## Contributing

Issues and pull requests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md). The most valuable contributions are **new detection
checks for `tests/fp_audit`** (a leak you found, expressed as a failing check) together with the fix.

## License

[MIT](LICENSE). Bundled fonts: SIL Open Font License (`assets/fonts/OFL-LICENSES.txt`). Ungoogled Chromium is downloaded at setup time under its
own licence (BSD-3-Clause and others); `websockets` is BSD-3-Clause.
