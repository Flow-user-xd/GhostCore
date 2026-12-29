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

- **Profiles.** Each profile is its own Chromium user-data folder with its own fingerprint, hardware preset, screen, language, time zone, proxy, cookies and local
  storage. Quick-random, bulk create (1 to 50), clone, start page.
- **Recycle bin.** A deleted profile stays there for 30 days with everything it had, cookies and logins included. "Undo" right after deleting, or later the three dots at the top. "Erase it for good now" in the question skips the bin.
- **Groups, notes, "last used".** Put profiles into groups, write a note to each, search in both, show one group alone, and sort the list by name, group or last use.
- **Throw-away profiles** (the three dots at the top). For one visit: such a profile opens at once, as a PC of its own, and is erased with everything in it when its browser is closed. See [Throw-away profiles](#throw-away-profiles).
- **Templates** (the three dots at the top, or "Make a template of it" at a profile). What a group of new profiles has in common, typed once: kind of machine, proxy, start page, languages, extensions, group and more. "New profile",
  "Create many" and "Throw-away profile" can start from one. See [Templates](#templates).
- **Fingerprint control.** User agent and Client Hints, CPU cores, device memory, screen, languages, time zone and locale, WebGL / WebGPU names, canvas and audio noise,
  battery, location, the voices for reading aloud, and a WebRTC mode (engine default / public IP only: WebRTC works through the public address and no local address is shown / off: the whole WebRTC
  API is removed, names included). A proxied profile never lets WebRTC go around the proxy.
- **Proxy pool.** HTTP, HTTPS, SOCKS5 and SOCKS4. Paste them in any common notation (`ip:port:user:pass`, `user:pass@host:port`, `socks5://...`, IPv6 in brackets). A test logs in,
  opens a connection through the proxy, finds the real type and shows the address websites see, and whose it is: a hosting company, an internet provider, a company ... Many websites are stricter with addresses of hosting
  companies. When a proxy does not work the dashboard says why (wrong login, expired plan, not reachable ...).
  All proxies run through a local bridge, so the browser never gets the login. See [Proxies](#proxies).
- **Traffic counter.** What goes through each profile and each proxy is counted, per month and in all (many proxies are paid by the gigabyte). The browser cache is kept between starts, which saves
  traffic; a switch in the profile empties it at every start instead.
- **Leave out what costs traffic** (in the profile): pictures, video, advertising. The browser does not even ask for them. A website can notice it, and many captchas need their pictures, so nothing is left out unless you say so.
- **Address watch.** GhostCore remembers where each profile came out the last time and says so when the country or a formerly steady address is another one, when an address of an internet provider has become one of a hosting
  company, or when two profiles come out at the same address. If you want, a start in another country waits for your yes (Settings).
- **Kill switch** (Settings). A rule in the Windows Firewall that lets GhostCore's browser talk to this PC only: a profile with a proxy reaches the internet through GhostCore and its proxy or not at
  all, and Windows itself sees to that. GhostCore tries it out, and says so when the rule is missing or has no effect. Profiles without a proxy keep working.
- **No open door on this PC.** GhostCore talks to its browsers over a private line, so other programs cannot read the cookies of an open profile through a DevTools port. A profile that Playwright or
  Puppeteer is to drive gets an "automation port" on request. Websites in a profile cannot get at programs on this PC or devices in your network.
- **Check this profile** (the three dots at a profile, or its summary). GhostCore opens the profile once and compares it with an ordinary browser on this PC: about 140 checks (150 with a proxy) in plain words, what is
  wrong first, with what to do about it. The profile starts in an empty folder, so its cookies, logins and tabs are not touched, and no website is opened.
- **Copy a report** for whoever helps you: versions, this PC, the last check, the last warnings. Proxy logins, addresses, names and codes are taken out, and you see the text before you copy it.
- **Cookies.** Which websites have some in a profile, and how many; export or delete those of single websites; import (JSON or cookies.txt) that adds, replaces the ones of the same websites, or replaces all. The browser itself does it; a
  stopped profile is read by a hidden browser that has no way to the network.
- **Extensions** (the three dots at the top). Added once, for as many profiles as you like: by the address of its page in the Chrome Web Store, or from a folder, `.crx` or `.zip`. You see in plain words what it may do before it is added. See
  [Extensions](#extensions).
- **Timetable** (the three dots at the top). Opens profiles by the clock, also a whole group, and closes them again. A start that was missed because the PC was off is made up for until its end.
- **Profiles from a list** (the three dots at the top). CSV, Excel or JSON, also as AdsPower and GoLogin export them: names, groups, notes, proxies, start pages and cookies. Fingerprints are not taken over: each profile becomes a PC of its own
  that fits this one.
- **Windows.** "Show window" at an open profile, and "Arrange the open windows...": side by side, one behind the other, or into the taskbar, on the screen you choose.
- **Light or dark, English or Hindi**, and keys: `Ctrl+K` finds a profile or a command, `?` shows the others (Settings, "Look, language and keys"). In Hindi some longer messages stay English, and so does the advice after a check.
- **Backup and restore** of profiles and proxies: without proxy passwords, or with them and encrypted with a password you choose. A restore adds what is missing, sets known profiles
  back, or replaces everything; nothing happens before you have chosen. Besides that, GhostCore keeps one copy a day of both lists for two weeks in `backups/`.
- **Automatic backup** (Settings). An encrypted copy of all settings in a folder you choose, on a USB drive, another disk or in OneDrive, whenever something changed. See [Backups and the recycle bin](#backups-and-the-recycle-bin).
- **Password for the dashboard** (Settings), with a lock that closes by itself when nobody uses it. See [Password and lock](#password-and-lock).
- **Password for a profile** (the three dots at it): cookies, logins and history are encrypted while it is closed. See [A password for one profile](#a-password-for-one-profile).
- **Take a whole profile to another PC** (the three dots at a profile): one file with its settings, proxy login, cookies, website data, history, bookmarks and extensions, encrypted with a password you choose. On the other PC:
  the three dots at the top, "Bring in a profile from another PC". See [Moving a profile](#moving-a-profile-to-another-pc).
- **No window of its own.** GhostCore runs with an icon beside the clock: a click opens the dashboard, a right-click shows the open profiles, starts one of the last used, or ends GhostCore.
- **Command line export** of a profile (.bat file, Command Prompt, PowerShell), with a note on what is missing when a profile is started that way.
- **Location and language.** With a proxy, both follow the proxy's exit address at every launch ("Match to the proxy automatically"). Switch that off to type your own coordinates and
  languages; the time zone keeps following the proxy. A profile with a proxy and no known position answers "location unavailable", never this PC's real position. Websites still have to ask.
- **Access for scripts** (Settings). A token of its own for every script, with limited rights, to be taken back one by one. See [Scripts that drive a profile](#scripts-that-drive-a-profile-playwright-puppeteer).
- **Browser engine** install, change and *go back to the one before* from the dashboard, and a notice when there is a newer one, with a button that installs it.

## How the protection is layered

| Layer | What it does | Why it matters |
| --- | --- | --- |
| **1. Native DevTools layer** (`cdp_supervisor.py`) | Keeps one DevTools connection per running profile, over a private line without an open port (`cdp_pipe.py`), and sets user agent + Client Hints, languages, time zone, locale, location, CPU cores and screen **natively** in every tab, cross-process iframe and worker *before its first script runs*. It only ever talks to the browser it was started for (process id and the browser's own random id are checked). | Values come from the browser itself, so `Date`, `Intl`, CSS media queries, workers and HTTP headers agree and there is no JavaScript patch to detect. It never calls `Runtime.enable`. |
| **2. Extension layer** (`ghostcore_extension/`) | What DevTools cannot set: canvas and audio noise, WebGL / WebGPU names, battery state, device memory, WebRTC mode, available screen area, voices for reading aloud. The replaced functions look native because the engine itself prints them that way (see `METHOD` in `inject.js`), in `toString`, in other frames and in error messages; names, lengths, flags, own keys and errors are compared with an untouched browser by a test. Wherever the browser already reports the right value natively, **no function is replaced at all**. | Fewer replaced functions means fewer traces. Workers run the same lines as pages, so the two cannot drift apart. |
| **3. Network layer** (`proxy_bridge.py`) | One local bridge per profile that speaks to the real proxy. It logs in there, needs a login itself, and never connects to a website directly: when the proxy fails, the request fails. Names are looked up by the proxy only, never by this PC. The kill switch (`firewall.py`) puts a rule of Windows on top. | The IP, `Accept-Language`, time zone and WebRTC story is consistent, and nothing goes out from your own address. |

With `GHOSTCORE_CDP_SUPERVISOR=0` only layer 2 runs. That is a **weaker fallback**: `Date` strings and workers loaded from a URL then show the machine's real time zone / hardware. The same goes for a
profile with an automation port when the package `websockets` is missing (`start.bat` installs it). The dashboard shows a note at the profile when this is the case.

Incognito windows are switched off inside profiles: the browser loads no extension into them, so pages there would see this PC's own graphics card and canvas.

## Quick start (Windows)

```bat
git clone https://github.com/Flow-user-xd/GhostCore.git
cd GhostCore
start.bat
```

`start.bat` looks for Python 3.10 or newer (and offers to install it), installs the one package in `requirements.txt` when it is missing, offers to install the portable Ungoogled
Chromium (you pick a version; the download is checked against its published SHA-256) and starts the server. **The dashboard then opens in your browser by itself, already logged in.**

GhostCore has no window of its own: the black one closes by itself after a few seconds, and an icon stays beside the clock (Windows often hides new icons behind the small arrow there; drag it out to see it all the time). To end
GhostCore, right-click the icon and choose Exit, or use the button on the Settings page. If profiles are open, you are asked whether their browsers are to be closed as well. `start.bat --window` keeps everything in the black window,
as it was before: useful when something does not work. Closing that window ends GhostCore.

Start it normally, not with "Run as administrator": then the browser cannot be given a private line, and GhostCore tells you so at the profile.

The address it opens contains a code that works once. Your browser gets a session of its own, which ends after a week without use. If it is over, just start GhostCore again:
a second start does not disturb the running one, it only opens the dashboard. (Or paste the text of the file `ghostcore.token` into the page that says GhostCore is locked.)

**After an update** (`git pull`, or files copied over the old ones) the running GhostCore is still the old one. The dashboard notices that and has a "Start again" button.

Manual start:

```bash
pip install -r requirements.txt
python setup_portable_chromium.py --interactive
python server.py
```

## Measured results and honest limits

`tests/fp_audit/run.py` starts a real Chromium the same way GhostCore does, opens a page that behaves like a fingerprinting script, and checks **68 things** (the list grows whenever a
new leak is found): configured values appear everywhere; main page, same-origin / `about:blank` / `srcdoc` / sandboxed iframes, dedicated, blob, shared and service workers all agree; time
zone and locale are consistent in `Date`, `Intl` and `toLocaleString`; HTTP headers match `navigator`; canvas and audio output is stable between runs; flat-colour canvases are untouched.
`tests/test_native_look.py` does the part that matters most for anti-detection: **every function and getter of about 30 interfaces is compared with an untouched Chromium** (name, length,
property flags, own keys, `toString` from the page and from another frame, error messages, error stacks, brand checks), on secure and on plain http pages.

```bash
pip install playwright websockets && python -m playwright install chromium
python tests/fp_audit/run.py                    # both bundled profiles, exit code 1 on any failure
python tests/fp_audit/run.py --no-cdp           # see what the extension-only fallback leaks
```

Last measured (Chromium 158, Linux, software GL): **0 failures on the bundled Windows/Asia-Kolkata profile and on the Windows/America-New_York profile.** The audit is a regression
test for *the tampering traces we know how to look for*; passing it is necessary, not sufficient.

What GhostCore **cannot** do (and what it does not claim):

- **It is not a patched browser core.** Commercial anti-detect browsers modify Chromium in C++ and ship databases of real device
  fingerprints. GhostCore uses DevTools overrides plus an injected extension on stock Ungoogled Chromium. That is simpler, auditable and
  free, but a sophisticated detector can find traces that a C++ patch would not leave. No parity with Multilogin / AdsPower is claimed.
- **Windows only, and most of the machine is real.** GhostCore changes what can be changed natively (user agent and client hints, time zone,
  language, screen) and adds seeded noise only where noise is safe (canvas, audio, WebGL readback). Everything else is the *real* machine's, in
  every context: GPU limits, extension lists and shader precision, installed fonts and text metrics, scrollbar width, media codecs
  and DRM. Two consequences: **all profiles on one PC share the same fonts** (a site can tell they run on similar hardware, even though the
  canvas / audio / user-agent differ), and a claimed GPU that differs a lot from your real one (an RTX 4090 on a laptop with Intel graphics)
  can be exposed through WebGL limits or WebGPU limits. Random profiles therefore keep to cards of the same family as your real one (see [Hardware choices](#hardware-choices-in-the-profile-editor)).
  Profiles saved by older versions with a macOS / Linux / mobile claim are converted to Windows 11 when they load (logged once).
  Hiding some of the fonts in each profile was tried and left out. It would leave more of a trace than it takes away: a page can load a font of the PC by another way (`local()`) and would find it there, and the hidden ones would stand in
  `document.fonts` of every page.
- **The keyboard is the real one.** A website can ask which letter is on which key (`navigator.keyboard.getLayoutMap()`). In a German profile on a PC with an English keyboard it gets the English one. GhostCore leaves that as it is: every key you
  press says the same (`event.code` and `event.key`), and a different answer would contradict your typing.
- **Voices for reading aloud are listed as Chrome lists them, but spoken by this PC.** An ordinary Chrome on Windows offers websites the voices Windows came with and after them 19 network voices of Google. The portable engine has only
  the first part, and that part is your PC's: "Microsoft David - English (United States)" in a profile that is German in every other way. GhostCore's extension adds Chrome's 19, and, where this PC's voices do not fit the profile's
  language, the ones Windows has for that language instead of yours. Pages get the browser's own voice objects, not things made by a script. When a page reads a text aloud with one of the added voices, a voice of this PC speaks it, and
  nothing is sent to Google. So the text may have the wrong accent, and a page that follows such a voice step by step sees the text end at once, before it is heard. Profiles in English keep American voices in every country: they are
  common wherever English is spoken. In a language Windows has no voice for, a profile shows the English ones, as such a Windows does.
- **Canvas / audio noise is deterministic per profile, and you can switch it off.** That stops linking profiles by hash, but a site that compares a canvas against a server-side reference render can still notice
  noise. The noise is as small as it can be: the last bit of some pixels on soft edges (text, curves), decided only by the pixel's position. So the same pixel is changed the same way by
  `getImageData` (any part), `toDataURL`, `toBlob`, `drawImage` onto another canvas, WebGL `readPixels` (also into a buffer of the graphics card), in frames and in workers, and reading, writing back and reading again gives the
  same picture. Everything a site can know beforehand stays exact: flat colours, rectangles, QR codes, photos, pixels the page wrote itself, silent audio. Half-transparent pixels that a graphics card and the processor would
  round differently are left alone, so it does not matter which of the two a page gets its answer from.
  Two rare ways to read pixels are not covered and give this PC's own picture: `VideoFrame.copyTo`, where nothing tells a drawn picture from one whose pixels the page knows, and WebGPU, where a program on the graphics card can calculate
  whatever it likes and read it back.
- **A tab opened by another program with an address already in it** (possible only in a profile with an automation port) is not held back by Chromium. GhostCore configures it within a few milliseconds; in our test 40 of 40 such tabs had the
  profile's values in their first script, and 33 of 36 when 12 were opened at the same moment on a small machine. Tabs the user opens and links or pop-ups inside the profile are held until they are configured.
- **A service worker may live longer than in an ordinary Chrome.** Workers of every kind are held until they have their settings, so even the first line of their script sees the profile (the audit checks this). The settings last as long as
  GhostCore stays connected to the worker, and the browser never stops a service worker somebody is connected to; an ordinary Chrome stops it half a minute after its last job. So it keeps running as long as a page of its website is open.
  When the last one is closed, GhostCore lets go of it, and the browser stops it as usual.
- **Calls (WebRTC) in a profile with a proxy use TCP.** Chromium cannot send UDP through a SOCKS5 proxy (its own documentation says so), so a call goes through the server of the website, or does not connect. A detour through a relay inside
  GhostCore would work with proxies that carry UDP (many do not), but every website that asks would see a relay no ordinary Chrome has. So GhostCore leaves it at that.
- **IP quality, behaviour, TLS / HTTP2 fingerprints and account history are outside the browser's control.** Residential vs. data-centre proxies
  and human-like behaviour decide a lot. The TLS fingerprint is real Chromium's (good), but it belongs to the Chromium *build* you installed; GhostCore
  keeps the user-agent major version in sync with it.
- **Not tested against commercial bot-management products.** Public test pages (CreepJS, BrowserScan, Pixelscan, …) are a convenience
  (`test_fingerprint.bat`), not proof; their scores change and some are themselves heuristic.

### Check a profile on your own PC

The audits run on a test machine with test profiles. **"Check this profile"** (the three dots at a profile) does it with *your* profile on *your* PC, where the real graphics card, fonts and scrollbars are:

1. This PC's own browser engine, with nothing of GhostCore in it, opens a test page that reads what fingerprint scripts read. Its answers are kept for ten minutes.
2. The profile opens the same page, started like always, but in an empty folder and without your own extensions.
3. A profile with a proxy talks to a stand-in inside GhostCore instead of its proxy. The stand-in is every website at once; it sees what would have reached the proxy, while the browser's own log and Windows' list of
   connections show whether anything went another way. Your real proxy is only asked where it comes out, as at every start.
4. The answers are compared, in nine groups. What is wrong is looked at a second time, because a busy PC is not the profile's fault. A list "Chosen by you" names what a website can notice because the profile is set up that way
   (no proxy, WebRTC off, more threads than the PC has, a typed language that is unusual for the proxy's country ...).

It takes about half a minute (twice as long when something is wrong, because it looks again), and browser windows open and close by themselves meanwhile. They may open behind other windows, that does no harm. All pages come from this PC. The check cannot tell how a website judges the address of a proxy, or what you do there.

### The mismatch probe

`tests/mismatch_probe/run_probe.py` is the same comparison for the command line, with a profile of its own, and asks a different question from the audit above: *does the profile contradict itself, or the real
machine's browser, anywhere a website can look?* It opens one page in an untouched browser and in a GhostCore profile (Berlin, German, claimed
RTX 4070) and judges about 160 things: identity in iframes, popups, new tabs, workers, shared and service workers; `Sec-CH-UA` header versus
`navigator.userAgentData`, order of the request headers; canvas, audio and WebGL read back consistently while still differing from the real machine; known pixels staying exact; GPU limits, text metrics,
scrollbars and fonts staying real; WebGL and WebGPU naming the same GPU; how fast a new tab and a service worker start; whether the second start of a profile is as good as the first; and, with a small proxy of its own, what of a profile reaches that proxy and that nothing gets around it or touches this PC. **Run it on your Windows PC — only there do the real GPU, fonts and
scrollbars exist:**

```bash
python tests\mismatch_probe\run_probe.py                 # uses browser_core\chrome.exe; five windows open one after the other, about a minute and a half in all
python tests\mismatch_probe\run_probe.py --json report.json
python tests\mismatch_probe\run_probe.py --webrtc Chrome --stun   # judge a profile whose WebRTC mode is "Public IP only" (stored as Chrome; also: Engine, Disabled); --stun asks Google's public STUN server once
python tests\mismatch_probe\webrtc_flags.py             # which WebRTC policy switch does this engine honour? (asks Google's public STUN server once; --no-stun skips it)
```

A failure on Windows is a real finding: please open an issue with the lines marked `FAIL`.

Found a leak? Please open an issue with the profile, Chromium version and the check that exposes it — that is exactly what the audit is for.

## Security and privacy model

GhostCore holds proxy logins and session cookies, so the dashboard is hardened on purpose:

- **This PC only.** Listens on `127.0.0.1` and `::1`, on a port no other program can share. `GHOSTCORE_ALLOW_LAN=1` opts in to the network: every visitor still has to log in, but
  everything, also the login, then travels unencrypted (not recommended).
- **Login.** Every API call and every file needs one. `ghostcore.token` is the master key: scripts send it as `X-GhostCore-Token`. The browser never gets it: GhostCore opens the
  dashboard with a code that works once and for ten minutes, and the browser receives a signed session (`HttpOnly`, `SameSite=Strict`) that ends after a week without use and cannot be
  turned back into the token. Neither the token nor a code is ever written to the log. **Keep `ghostcore.token` private; it is in `.gitignore`.** Delete it to end all sessions.
- **Proxy passwords stay in the server.** The dashboard runs in your everyday browser, beside its extensions. It gets a stand-in for every proxy password (`stand_in.py`), which is good for saving and testing but is no password. "Show" in
  the editor, an export and an encrypted backup are the only ways one leaves GhostCore, and with a password for the dashboard it asks again first. (Moving a whole profile is the exception: the page encrypts that file itself, logins included.)
- **Scripts get only what they need.** `ghostcore.token` opens everything. A token made under Settings, "Access for scripts", sees names and starts and stops profiles, and only if you allow it gets an automation port. It never sees proxies,
  cookies or settings. `script_tokens.json` holds fingerprints of these tokens, not the tokens.
- **Cross-site protection.** Requests with a foreign `Host` / `Origin`, or that the browser labels `Sec-Fetch-Site: cross-site`, are refused (blocks DNS rebinding and malicious web
  pages poking `localhost:3000`). No CORS headers are ever sent.
- **Nothing is lost by a bad request.** Every request is checked completely before anything is stored; one that arrives empty, cut off or in the wrong shape changes nothing. The dashboard sends
  only the profiles that changed, so two open tabs do not overwrite each other.
- **Safe storage.** `profiles.json` / `proxies.json` are written atomically with three rolling backups plus one copy a day for two weeks, and are restored automatically if damaged or missing.
  A file another program holds for a moment is waited for, never replaced by an older state.
- **Proxy or nothing.** A profile that is set to use a proxy is not started when the address is missing or the bridge cannot be prepared, instead of going out from your own address. The bridge
  refuses callers without a per-launch secret (`407`), so other local programs cannot borrow your proxies. `GHOSTCORE_BRIDGE_AUTH=0` disables that login. A web page can name a server for calls (WebRTC); that name, too,
  goes to the proxy and is never looked up by this PC.
- **No open DevTools port.** GhostCore talks to each browser over a pipe that belongs to the two of them (`cdp_pipe.py`). The browser keeps its end open when GhostCore ends, and the next GhostCore gets the line back.
  Only a profile whose *automation port* is switched on (or a start with `"automation": true`) has a port; web pages cannot attach to it (`--remote-allow-origins`, override with `GHOSTCORE_CDP_ORIGINS`), but every
  program on this PC can.
- **Kill switch.** One outgoing block rule in the Windows Firewall for `browser_core\chrome.exe`: every address except this PC itself. Windows asks for administrator rights each time it is switched; GhostCore itself never runs
  with them. The rule is looked at before every start of a profile with a proxy and tried out with a real connection once after each start of GhostCore. Profiles without a proxy start from a copy, `chrome_direct.exe`. Names are
  looked up by a Windows service, which the rule does not cover, but a browser behind a proxy never asks it. If you delete or move GhostCore, switch it off first; a forgotten rule ("GhostCore kill switch") only names a program that
  is not there any more.
- **Websites and this PC.** Chromium asks before a website may contact programs on your PC or devices in your network. Behind a local proxy bridge it takes every page for a local one and does not ask; GhostCore corrects that. When the
  proxy itself runs on this PC or in your network (Tor, a VPN client, an SSH tunnel), addresses like `192.168.x.x` and `localhost` are refused, unless you allow them in the profile. That goes by the address as it is written: a
  name that leads to a private address is looked up by the proxy, where GhostCore cannot see it.
- **Strict CSP and security headers**; no inline scripts, no third-party requests — fonts are bundled (SIL OFL, see `assets/fonts`). Only the dashboard's own files are served (allow-list).
- **Input validation**: profile ids, request sizes, start pages (http / https only), command lines and `.bat` files (no `shell=True` anywhere), extension archives (size limits), and extension folders on
  other computers (refused: Windows would send your account's password hash there).
- **Secrets at rest.** The password, the user name and the link for a new address of every proxy are sealed with **Windows DPAPI** (bound to your Windows account) and verified by a round trip before they replace the plain text; anything that cannot be
  sealed stays readable rather than being lost. (Not so the keys GhostCore keeps for itself, for the automatic backup and for an open profile with a password: sealed, or not stored.) This protects files at rest — backups, cloud-sync folders, copied folders, accidental commits. It does **not** protect against malware already running as you.
  A list that comes from another PC or another Windows account cannot be opened: GhostCore says so and asks for the login again, instead of sending something senseless to the proxy.
- **Extensions.** One from the Chrome Web Store is only used when it is signed with the key that belongs to its id. What it may do is shown before it is added, and again when a newer version wants more. It can still do all of that: an
  extension that may read all websites can read your logins. One with the right to change the proxy could send a profile around its proxy; the kill switch prevents that.
- **Supply chain.** The Chromium download comes from an address GhostCore builds itself from a checked release tag, must match its published SHA-256 (or `GHOSTCORE_CHROMIUM_SHA256`), and is unpacked
  beside the old engine, which stays available. The Python installer `start.bat` downloads is only started when its digital signature is valid.
- **Checks and reports.** A check of a profile serves its test pages on `127.0.0.1` while it runs, takes a result only with a key made for that check, never gives the stand-in your proxy's login, and removes its temporary folders. Its
  result is kept in memory only. "Copy a report" sends nothing: it puts the text on your screen, with every stored name, address, login and code replaced by a word in `[ ]` (`report.py`).
- **What is remembered.** `activity.json` holds the traffic counters, the last exit address and country of every profile, and when it was used the last time: no websites, no passwords, and only a fingerprint of a proxy's user name.
  The Settings page can empty the counters and the addresses. Groups and notes are stored as readable text in `profiles.json`: they are no place for passwords.
- **A profile with a password.** `vault.py` encrypts the browser's folder when the profile is closed: AES-256-GCM with a random key, which is locked with the password (PBKDF2-SHA-256, 600,000 rounds). While the profile is open the key lies beside
  it, sealed for your Windows account, so that GhostCore can encrypt it again after a crash.
- **A profile in a file.** The file of "Take to another PC" is encrypted in the dashboard, piece by piece (AES-256-GCM, key from your password with PBKDF2-SHA-256, 600,000 rounds); the password never leaves the page. A piece that was
  changed, left out, swapped or cut off is noticed. On the way in, only files that such a profile can hold are written, below a new folder; an automation port or access to private addresses is never switched on by a file. The content
  itself is a whole browser, so open only files from people you trust fully.
- **No telemetry.** Network calls GhostCore itself makes: GitHub's public list of Chromium releases (when you open the engine window and, while a dashboard is open, at most twice a day: the switch
  "Tell me when there is a newer browser engine" or `GHOSTCORE_ENGINE_CHECK=0` ends that); the Chrome Web Store, when you add an extension from there or look for a newer version of one; an HTTPS IP-geolocation lookup, at launch and in a proxy test asked *through the proxy itself* (the exit address), when a
  profile is saved about the proxy's own address (`GHOSTCORE_GEO_LOOKUP=0` disables every lookup; you then set time zone / locale by hand); and, while a dashboard is open, a check of your saved proxies every
  five minutes (`GHOSTCORE_PROXY_CHECK_SECONDS=0` disables it). Browser-level background traffic (sync, breakpad, domain reliability, pings) is switched off for profiles.

See [SECURITY.md](SECURITY.md) to report a vulnerability.

### Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `GHOSTCORE_PORT` | `3000` | Dashboard port. |
| `GHOSTCORE_ALLOW_LAN` | off | `1` listens on all interfaces. Only on a trusted network. |
| `GHOSTCORE_ALLOWED_HOSTS` | — | Comma-separated extra `host:port` names the dashboard may be opened under (for example behind your own HTTPS proxy). |
| `GHOSTCORE_API_TOKEN` | generated | Use this dashboard token instead of the one in `ghostcore.token` (at least 16 characters). |
| `GHOSTCORE_GEO_LOOKUP` | on | `0` disables IP-geolocation lookups for proxies. |
| `GHOSTCORE_GEO_URL` | built-in | Use this URL for the exit-IP lookup (it must answer in the ipwho.is or ipinfo.io format). |
| `GHOSTCORE_PROXY_CHECK_SECONDS` | `300` | Pause between two checks of the saved proxies while a dashboard is open (at least 60; `0` = never). |
| `GHOSTCORE_ENGINE_CHECK` | on | `0` never asks GitHub by itself whether there is a newer engine, whatever the Settings page says. |
| `GHOSTCORE_EXTENSION_STORE_URL` | Chrome Web Store | Fetch extensions from here instead (`{id}` and `{version}` are filled in). The signature has to be right all the same. |
| `GHOSTCORE_CDP_SUPERVISOR` | on | `0` disables the native DevTools layer (weaker fallback). |
| `GHOSTCORE_CDP_ORIGINS` | dashboard origins | Comma-separated origins allowed to use a profile's automation port. |
| `GHOSTCORE_CDP_TRACE` | off | `1` prints which DevTools targets the supervisor configured (debugging). |
| `GHOSTCORE_ACCEPT_LANG_PREF` | on | `0` sends the languages through DevTools instead of the browser's own language setting (changes the place of the `Accept-Language` header). |
| `GHOSTCORE_BRIDGE_AUTH` | on | `0` lets any local program use a profile's proxy bridge (not recommended). |
| `GHOSTCORE_BRIDGE_READY_WAIT` | `10` | Seconds the bridge holds a login-less request while the extension starts (`0` = refuse at once). |
| `GHOSTCORE_BRIDGE_DEVTOOLS_GRACE` | `3` | Seconds it goes on waiting for the extension once the DevTools login is ready. |
| `GHOSTCORE_CHROMIUM_PATH` | — | Use this Chromium executable instead of `browser_core/chrome.exe`. |
| `GHOSTCORE_CHROMIUM_SHA256` | — | Expected SHA-256 for a Chromium zip that has no published digest. |
| `GHOSTCORE_HOST_SNAPSHOT` | on | `0` skips the one browser run that reads this PC (threads, memory, screen, Windows build); values then come from the OS. |
| `GHOSTCORE_HOST_SNAPSHOT_FILE` | `host_snapshot.json` | Where that reading is cached (it is redone when Chromium, Windows or the main screen changed). |
| `GHOSTCORE_HOST_LIMITS` | on | `0` lets a profile claim more threads / memory / screen than this PC has (a website can then see the difference). |

### The API

The dashboard talks to `server.py` over a small JSON API; scripts can use it too, with the text of `ghostcore.token` in the header `X-GhostCore-Token`. Every answer is JSON; an error is
`{"success": false, "error": "<a sentence>"}` with status 400, 404, 409, 423, 500 or 503.

```bat
set /p TOKEN=<ghostcore.token
curl -H "X-GhostCore-Token: %TOKEN%" http://127.0.0.1:3000/api/profiles/active
curl -H "X-GhostCore-Token: %TOKEN%" -d "{\"id\": \"prof-1\"}" http://127.0.0.1:3000/api/profiles/launch
```

| Call | What it does |
| --- | --- |
| `GET /api/profiles` | All profiles with their state, the engine's path, the revision number, how many lie in the recycle bin (`binned`). |
| `GET /api/profiles/active` | What is running or starting (`"Active"`, or `"Port 9222"` with an automation port), why the last start failed (`ask`: it waits for a yes, `"country"` or `"killswitch"`; send `accept` back as it is), notes about a new or shared address, missing protection or proxy problems; `newer` (an update lies in the folder), `locksIn` (seconds until the dashboard locks itself), `noBackup` (why the automatic backup has not worked for days). |
| `POST /api/profiles/launch` `{id, accept, automation, front}` | Starts a profile in the background. `front: true` lays its window over the others when it is there (the dashboard asks for that). `automation: true` opens a DevTools port for this start and answers with its address (`wsEndpoint`) for Puppeteer / Playwright; without it `port` and `wsEndpoint` are `null`. `accept: ["country"]` is the yes. |
| `POST /api/profiles/stop` `{id}` | Asks the browser to close (cookies are written), ends it after 10 s. |
| `POST /api/profiles/password` `{id, old, new}` | A password for one profile: without `old` it gets its first one, with both another one, without `new` none any more. A launch of such a profile needs `password` too; without it, or with a wrong one, the answer is 423 with `ask: "password"`. `encrypting` in `GET /api/profiles/active` names the ones that are being encrypted after closing. |
| `POST /api/profiles/update` `{upsert, remove}` | Changes some profiles and leaves the others as they are. A profile with `throwAway: true` is erased when its browser is closed. |
| `POST /api/profiles/save` `{profiles, baseRevision}` | Replaces the whole list; refused (409) when somebody else changed it since `baseRevision`. Profiles that are missing in the new list go into the recycle bin. |
| `POST /api/profiles/delete` `{ids, erase}` | Closes profiles and puts them into the recycle bin; `erase: true` erases them for good, with what their browsers stored. |
| `GET /api/profiles/bin`, `POST /api/profiles/bin/restore` `{ids}`, `POST /api/profiles/bin/erase` `{ids}` | The recycle bin: what is in it, back into the list, or gone for good. |
| `POST /api/profiles/pack` `{id, close}` | One whole profile as a stream, **not encrypted**: cookies, website data, proxy login. The dashboard encrypts it. `close: true` closes an open browser first (409 otherwise). |
| `POST /api/profiles/unpack/start`, `.../part?ticket=&n=` (the piece as `application/octet-stream`), `.../finish` `{ticket, extensions}`, `.../stop` `{ticket}` | Brings such a stream in as a new profile. The answer to the first pieces says what is in it, `finish` what had to change on this PC. |
| `POST /api/profiles/check` `{id}`, `GET /api/profiles/check`, `POST /api/profiles/check/stop` | Checks one profile in the background; `state` is `none`, `running` (with `steps`), `done` (with `result`: groups, what is wrong, advice), `failed` (with `error`) or `stopped`. One at a time (409). |
| `GET /api/profiles/leftovers`, `POST /api/profiles/leftovers/erase` `{folders}` | Browser folders no profile uses any more. |
| `GET /api/profiles/cookies/export?id=&sites=`, `POST .../import` `{id, cookies, mode}`, `POST .../clear` `{id}` | Cookies of one profile. `sites`: only of these websites (`a.example,b.example`). `mode`: `merge` (as before), `sites` (the older ones of the websites in the file go) or `all`. |
| `GET /api/profiles/cookies/sites?id=`, `POST /api/profiles/cookies/delete` `{id, sites}` | Which websites have cookies in a profile, and how many; delete those of some websites. |
| `POST /api/profiles/windows` `{ids, how, screen}`, `GET /api/system/screens` | The windows of open profiles: `front`, `tile`, `cascade` or `minimize` (only on Windows). |
| `GET /api/profiles/diagnostics` | Whether the extension, the DevTools layer and the proxy bridge of each open browser are at work. |
| `GET /api/profile/prepare-cli?id=`, `GET /api/profile/download-launcher?id=` | The command line and the `.bat` file of a profile. |
| `GET /api/profile/resolve-proxy-geo?ip=` | Place, time zone and languages for an address. |
| `GET /api/templates`, `POST /api/templates/save` `{template}`, `POST /api/templates/delete` `{id}` | What new profiles can start from. The profiles themselves are made by the dashboard. |
| `GET /api/extensions`, `POST /api/extensions/look` `{where}`, `.../add` `{ticket}`, `.../forget` `{ticket}`, `.../newer` `{id}`, `.../remove` `{id}` | The extension library. `look` fetches or reads one and says what it may do; `add` takes it in. A profile names it in `customExtensions` as `lib:<id>`. |
| `GET /api/timetable`, `POST /api/timetable/save` `{entry}`, `POST /api/timetable/delete` `{id}` | The timetable: `profiles` or `group`, `days` (0 is Monday), `start`, `stop`, `spread` (minutes), `on`. |
| `POST /api/import/read` (the file as `application/octet-stream`) | A list from another program as columns and rows, with a guess what each column is. Nothing is stored. |
| `GET /api/proxies`, `POST /api/proxies/update` `{upsert, remove}`, `POST /api/proxies/save` `{proxies}` | The proxy pool. |
| `POST /api/proxies/add` `{proxies}` | Adds new ones; one that is there already (same address, port and user name) takes over the new password and type. Answers with `fresh`, `same` and `updated`. |
| `POST /api/proxies/export` `{ids}`, `POST /api/proxy/password` `{password}` | The lines with logins; the password behind one stand-in. |
| `POST /api/proxy/new-address` `{id}` | Opens the link for a new address that was saved with this proxy of the pool, waits until the proxy comes out somewhere else (at most a minute) and says where. |
| `POST /api/backup` `{filePassword}`, `POST /api/backup/open` `{file, filePassword}` | The text for a backup file (encrypted when it has a password); what is in an encrypted one. |
| `GET /api/auto-backup`, `POST /api/auto-backup` `{folder, filePassword}`, `.../now`, `.../off` | The automatic backup. |
| `POST /api/proxy/test` `{type, ip, port, username, password}`, `POST /api/proxies/test-all` `{proxies}` | Does it work, what is it really, where does it come out, and whose address is that (`network`, `networkKind`: `hosting`, `isp`, `business`, `education`, `government` or nothing). |
| `GET /api/proxies/health` | Results of the background check. |
| `GET /api/activity` | Traffic of profiles and proxies in bytes (`[from the proxy, to the proxy]`, this month and in all), the last address of every profile and whose it is, and when it was used the last time. |
| `POST /api/activity/reset` `{profiles}`, `{proxies}`, `{all: true}` or `{exits: true}` | Sets counters to zero, or forgets the addresses. |
| `GET /api/settings`, `POST /api/settings` `{engineCheck, warnExitChange, askCountryChange, warnSharedExit, strictGpu, lockMinutes}` | The settings; send only the ones to change. |
| `POST /api/lock/password` `{old, new}`, `POST /api/lock/now`, `POST /api/lock/confirm` `{entered}` | Sets, changes or removes (`new: ""`) the password of the dashboard; locks it; types it in once more before something secret is given out (an answer 403 with `ask: "password"` wants that). |
| `GET /api/system/kill-switch`, `POST /api/system/kill-switch` `{on}`, `POST /api/system/kill-switch/test` | Is the rule there, does it work; switch it (Windows asks the person at the PC, `busy` says so meanwhile); try it now. |
| `GET /api/system/chromium-versions`, `GET /api/system/chromium-status`, `POST /api/system/install-chromium` `{version}`, `POST /api/system/engine-rollback` | The browser engine. |
| `GET /api/system/engine-news`, `POST /api/system/engine-look`, `POST /api/system/engine-later` `{version}` | Is there a newer engine; look now; not before three days have passed. |
| `GET /api/system/report` | The text of "Copy a report". |
| `GET /api/scripts`, `POST /api/scripts/add` `{name, right}`, `POST /api/scripts/remove` `{id}` | The tokens for scripts: `right` is `run` or `drive`; the answer to `add` holds the token, which is shown only this once. |
| `GET /api/version`, `GET /api/host`, `POST /api/host/refresh` | The engine's version and which build of GhostCore answers; what this PC really is. |
| `POST /api/session/logout` | Ends the session of this browser. |
| `POST /api/system/exit` `{close}`, `POST /api/system/restart` | Ends GhostCore; `close: true` closes the open browsers first. Starts it again, for example after an update (only without open profiles, and only when it runs with its icon). |

A proxy has `id`, `type`, `ip`, `port`, `username`, `password` and, if you like, `label`, `group`, `tlsOnly` (type `HTTPS`: encrypted or not at all) and `rotateUrl` (the link for a new address).

**A token with limited rights** (Settings, "Access for scripts") starts with `gcs_` and is sent in the same header. It can use `GET /api/version`, `GET /api/profiles` (id, name, group), `GET /api/profiles/active`, `POST /api/profiles/launch` and
`POST /api/profiles/stop`, nothing else. With the right `run` a launch never opens an automation port; with `drive` it does when the script asks for one, and the script can then read the cookies of the browser it started.

A script that sends the text of `ghostcore.token` gets proxy passwords as they are stored. The dashboard, which has a session instead of the token, gets a stand-in for each (`gckept:...`); every call takes a stand-in where a password belongs.

### Scripts that drive a profile (Playwright, Puppeteer)

A profile has no DevTools port unless you ask for one. Send `"automation": true` with the launch call, or tick **Automation port** in the profile (Basics) if it is always driven by a script. While such a window is open, every
program on this PC can use that port and read the profile's cookies.

`ghostcore_client.py` is a small client for Python, without any package. Copy it next to your script:

```python
from ghostcore_client import GhostCore
from playwright.sync_api import sync_playwright

with GhostCore().opened('Shop Berlin') as shop, sync_playwright() as pw:             # by name or id; closed again at the end
    page = pw.chromium.connect_over_cdp(shop.address).contexts[0].new_page()        # contexts[0] is the profile itself, with its cookies and its proxy
    page.goto('https://example.com')
```

It finds the token in the GhostCore folder; elsewhere give it one: `GhostCore(token='gcs_...')`, or the variable `GHOSTCORE_TOKEN`. A token with the right "Start, stop and control" from the Settings page is enough. `start()`, `stop()`, `profiles()`
and `find()` do the single steps, `call()` everything else in the table above. What goes wrong comes as a `GhostCoreError` with a sentence.

Whole examples: `examples/playwright_example.py`, and for Node `examples/puppeteer_example.js`, which needs no client. The tests run both.

## Hardware choices in the profile editor

The Edit Profile dialog offers one graphics-card list (79 real Windows GPUs) and 169 whole machines. The thread, RAM, screen and Windows lists show what that card class is
sold with **and** what this PC can really claim; what is not possible is greyed out with the reason. A rare pairing (an RTX 4090 with 12 threads)
stays selectable with a warning. A profile never claims more threads than this PC has, another memory size than its own, or a smaller screen,
because a website can measure each (parallel workers, the `Sec-CH-Device-Memory` header, a maximised window).

**The graphics card.** A profile gives the card another *name*. Its limits, its functions, the way it rounds colours and every picture it draws stay those of the real card. Cards of one family (the same maker and generation, as Chrome
itself names them in WebGPU) are alike in all of that, and only their speed differs. So random profiles ("Quick random", "Create many", "New fingerprint", "Randomize", a new profile in the editor) only get cards of the family of the
card in this PC; the Settings page says which one that is and how many machines of it fit, and has the switch for it. When the list has fewer than three such machines for a PC, other cards of the same maker are used too. In the editor the
related cards stand first, every other card can still be chosen, and a line below says what a website could notice. "Check this profile" names a card of another family among the things "chosen by you".

**Canvas and sound.** Websites draw a hidden picture, or play a sound nobody hears, to recognise a PC by its last bits. *This profile's own* (the rule) changes a few of those bits, always the same ones for a profile, so no two profiles look
alike; a page that searches closely can find that something was changed. *This PC's own, without noise* changes nothing, so there is nothing to find, but every profile set like this and your ordinary browser then show websites the same
picture. Take it for a website that turns noise away, and for as few profiles as possible. "Check this profile" follows the choice.

If you want such a claim anyway, tick **Allow choices this PC cannot really have** in that profile's editor (off by default, per profile). The
dialog then lists what a website could catch for the open profile. Nothing it does affects your PC; it only changes what that profile tells websites.
The Windows version and scale stay the PC's own. `python tests/mismatch_probe/run_probe.py --beyond` measures what is detectable on your PC.

## Proxies

**One place for a proxy.** On the Proxies page each one can have a label and a group, and "Edit" changes everything about it; the list sorts by name, state, speed or group and shows one group alone. When you change a proxy that profiles use, GhostCore asks
whether they are to use the changed one too.

**A new address.** Sellers of mobile and residential proxies often give you a link that makes the proxy take another address. Save it with the proxy ("Edit", *Link for a new address*). "New address" on the Proxies page, or "New address of
its proxy" at a profile, opens the link and waits until the proxy really comes out somewhere else, then says where. The link is a secret like a password: it is stored sealed and not shown again. It is opened from this PC, not through the proxy, and only when you
press the button. It may also belong to a modem in your own network.

**When a proxy does not answer**, the profile says so in the list, and "Use another proxy..." offers the working ones that no profile uses: the ones of the same country first, because an account that suddenly appears in another country looks stolen.

**Encrypted only.** Many proxies that are sold as "HTTPS" are plain HTTP ones, and your login then travels to them unencrypted; GhostCore says so. Tick this box, and it uses the proxy encrypted or not at all: no fallback to plain HTTP, and
the proxy's certificate must be valid and carry its name or address.

**Leaving things out to save traffic.** In a profile or a template you can leave out *pictures*, *video* and *advertising*. The rules are carried out by the browser itself, so what is left out costs nothing. It is not invisible: a page can see
that its pictures did not arrive, and "Check this profile" lists it under "chosen by you". Captchas with pictures do not work without pictures.

## Password and lock

Without a password the dashboard opens for whoever sits at this PC and starts `start.bat`. Settings, **Password and lock**, "Set a password..." changes that:

- GhostCore asks for it when it was started, and when nobody has used the dashboard for some minutes (5 to 60, or never). A minute before, the page says so; moving the mouse is enough to stay. What you have typed into an open window and
  not saved is lost when it locks.
- "Lock now" is in the dashboard on the left and in the menu of the icon. While it is locked, that menu shows no names and starts nothing.
- Open profiles run on, and so do scripts: whoever has the text of `ghostcore.token` needs no password.
- Before a proxy password, cookies, a whole profile or an encrypted backup leaves GhostCore, it asks again, unless you typed the password in the last five minutes.
- After three wrong tries the next one has to wait, up to a minute.

**What it is for:** somebody who sits down at your unlocked PC and clicks. It does not encrypt anything, so it does not stop somebody who can open your folders: the browser data of the profiles lies on the disk as before.

**Forgotten?** End GhostCore (right-click its icon, Exit), delete the file `password.json` in the GhostCore folder and start it again. Nothing else is lost.

### A password for one profile

This one does encrypt. The three dots at a profile, **"Set a password..."**: everything its browser stored (cookies, logins, history, open tabs) is then one encrypted file whenever the profile is closed, and GhostCore asks for the password
when you open it. Several profiles with the same password are opened together with one question.

- **Forgotten means lost.** GhostCore does not know the password and has no way around it. A backup of the settings does not hold the data of the profile either.
- **While it is open** its data lies on the disk as with any browser. When you close it, encrypting takes about a second for every 60 MB. If the PC goes off in between, the next start of GhostCore encrypts what was left open, without asking.
- At every moment one complete copy is there: the encrypted file is only replaced after the new one was read back and compared, and the folder is only deleted after that.
- What the browser can load again (the cache) is thrown away at closing, so pages load like the first time after opening.
- What needs its data while it is closed says so: cookies, "Take to another PC", the `.bat` file. The timetable cannot open it. Its settings (name, note, proxy) are not encrypted.
- The files that were there before are deleted, not overwritten; somebody who examines the disk may find remains. Against a stolen laptop, switch on BitLocker or Windows' device encryption as well.

## Backups and the recycle bin

| | Where | What is in it | How long |
| --- | --- | --- | --- |
| Recycle bin | `recycle_bin.json`, and the browser data stays where it was | one deleted profile with everything: settings, cookies, logins | 30 days, or until you erase it for good |
| Daily copies | `backups/`, on the same disk | the lists of profiles, proxies and templates; proxy passwords sealed for your Windows account | the newest 14 |
| "Back up all profiles..." | a file you keep yourself | profiles, proxies, templates; proxy passwords only when you encrypt it | as long as you keep it |
| Automatic backup | a folder you choose, below it `GhostCore backups` | the same, always encrypted, proxy passwords included | one file a day, the newest 14 |
| "Take to another PC" | a file you keep yourself | one whole profile with cookies and logins, encrypted | as long as you keep it |

**The automatic backup** (Settings) writes when something has changed, at most once an hour; changes of one day go into the same file. Every file is read back and opened before it counts. Choose a USB drive, another disk, or a folder that OneDrive,
Google Drive or Dropbox keeps in step; a network folder needs a drive letter. Two PCs can use the same folder. If the drive is not there, GhostCore tries again every hour, and after three days it says so on every page.
Write its password down somewhere else than on this PC: GhostCore keeps only the key made from it, sealed for your Windows account, so after a broken disk the files open with the password and with nothing else.
"Restore from a backup file..." (the three dots at the top) reads them, also on another PC. Cookies and logins are not in them; for those, use "Take to another PC".

## Throw-away profiles

"Throw-away profile..." (the three dots at the top) asks for a start page and a proxy, makes a random PC and opens it. When its browser is closed, by you, by GhostCore or by a crash, GhostCore erases it: cookies, logins, history, cache, the
entry in the list with its name and note, its traffic counters, and its place in the backup copies of the list. If GhostCore or the PC goes off in the middle, the next start of GhostCore finishes the job. While a file is still in
use, it tries again every half minute and says so at the profile.

- **To keep it after all:** the three dots at the profile, "Keep this profile", before you close its browser. In the editor a new profile can be made a throw-away one with the switch "Throw-away: good for one visit"; an existing ordinary
  profile cannot, so nothing you worked with is erased by a wrong click.
- **What stays:** files you downloaded (they are in your Downloads folder), and lines in `ghostcore.log` that a profile with this name was open. Erased means deleted: somebody who examines the disk with special tools may find
  remains. Websites, your proxy's seller and your internet provider know what they saw.
- A throw-away profile is left out of backup files, cannot be packed for another PC, and cannot be started from a `.bat` file, because then nobody would erase it.

## Extensions

"Extensions..." (the three dots at the top) keeps each extension once, for as many profiles as you like: tick them in the editor of a profile, select profiles in the list and choose "Extensions...", or put them into a template.

- **From the Chrome Web Store:** paste the address of its page. GhostCore fetches the file, checks its signature, and gives it the same id as in an ordinary Chrome.
- **From this PC:** the path of a folder, a `.crx` or a `.zip`. A folder can also be used where it lies, for an extension you are writing yourself.
- **Newer versions:** the browser of a profile does not look for them. "Newer version?" does, for one or for all. One that wants to do more than before asks you first. The profiles get it at their next start and keep what it has stored.
- **What fits a profile:** leave out extensions that change the fingerprint (user agent, canvas, WebRTC ...). GhostCore does that, and two of them contradict each other. Websites can recognise some extensions, so a rare one in all profiles
  connects them. An extension with the right to change the proxy (VPN extensions, for example) can replace the proxy of the profile; the window says so.
- Extensions made for old browsers (Manifest V2) do not work in current versions of Chromium, and are refused.

## Templates

A template holds what you would type again for every new profile: the kind of machine (gaming, office ...), "a free proxy", if you like one of a certain country, start page, languages, WebRTC mode, group, extensions, whether the cache is kept, and
whether the profiles are throw-away ones. Every profile made from it still becomes a PC of its own, with its own graphics card, screen, canvas and audio noise. A template never holds a machine, a cookie or a login.

- Make one under "Templates..." (the three dots at the top), or out of a profile: its three dots, "Make a template of it".
- Use it from there, in the editor of a new profile ("Start from a template"), in "Create many" and for a throw-away profile.
- "A free proxy" means a working one of the Proxies page that no profile uses yet. When there are not enough, GhostCore says so and makes nothing that would go out from your own address by accident.
- Changing or deleting a template does not change the profiles made from it. Templates are part of the backup file. If a template has languages of its own, its profiles do not follow the language of their proxy any more.

## Moving a profile to another PC

1. On the old PC: the three dots at the profile, **Take to another PC**. Leave its browser open if some website logs you out when the browser closes: GhostCore reads the cookies first and then closes it. Choose a password
   (10 characters or more). You get a file like `Shop Berlin 2026-12-28.gcprofile`.
2. On the new PC, with GhostCore and the browser engine installed: the three dots at the top, **Bring in a profile from another PC**, choose the file, type the password. GhostCore shows what is in it before anything is added.
3. From then on use the profile only there. Two PCs with the same cookies look like a stolen login.

In the file: settings, proxy login, group and note, cookies, local storage, databases, service workers, history, bookmarks, site permissions, form entries, and its extensions with their data. Not in it, because it is tied to one PC or
one Windows account: passwords that are saved in the browser itself, open tabs, certificates you added, the browser's own settings for its start page and search engine, and what a website was allowed to do with files, devices (USB,
Bluetooth ...) or the network of that PC. Caches are left out too.

The new PC is another machine. Where the profile claims more than that PC has (threads, memory, a screen), GhostCore corrects it and tells you. The canvas and audio noise stays the same, but the real graphics card and fonts below it are
the new PC's. Some websites, Google among them, tie a login to one PC and ask you to log in again.

## Tests

```bash
python -m unittest discover -s tests        # everything below that needs a browser is skipped when there is none
python secure_store.py                      # on Windows: real DPAPI round-trip self-test
python tests/fp_audit/run.py                # fingerprint audit in a real Chromium
python tests/leak_audit/run.py --chromium PATH          # name lookups, IPv6, WebRTC, direct connections, contact with this PC, version sync (--quick: 20 seconds)
python tests\mismatch_probe\run_probe.py    # on your Windows PC: the profile against the untouched browser
python tests/dashboard_buttons_check.py --chromium PATH # and profile_editor_check, webrtc_editor_check, location_editor_check, chromium_modal_check, dashboard_safety_check, settings_and_traffic_check, check_window_check,
                                            # groups_and_notes_check, move_profile_check, templates_and_visits_check, safekeeping_check, proxy_pool_check,
                                            # extensions_check, cookies_check, import_list_check, timetable_check, look_and_keys_check, profile_password_check:
                                            # the real dashboard, clicked through in a real browser (they need Playwright)
```

What the unit tests cover, by file name: storage and secrets (`test_store`, `test_secure_store`, `test_stand_in`), the recycle bin (`test_recycle_bin`), the password of the dashboard (`test_dashboard_lock`), profiles with a password (`test_vault`, also with real browsers), the automatic backup (`test_auto_backup`), an update while GhostCore runs (`test_newer`), groups, notes and last use (`test_groups_and_use`), a whole profile in one file (`test_profile_move`, which also moves a real one), throw-away profiles (`test_throw_away`), templates (`test_templates`), the icon beside the clock and the start without a window (`test_tray`), the server and its login (`test_server_api`, `test_server_security`), starting, stopping and restarting (`test_launch_and_restart`),
the private line (`test_private_line`), the supervisor (`test_supervisor_*`, `test_cdp_auth`), the kill switch (`test_kill_switch`), what websites may reach on this PC (`test_local_addresses`), the check of a profile and the report (`test_profile_check`, which also opens real browsers, `test_check_proxy`, `test_probe_*`, `test_report`), proxies (`test_proxy_bridge`, `test_bridge_upstreams`, `test_proxy_line`, `test_proxy_extras`, `test_geo_exit`, `test_whose_address`), what a profile leaves out (`test_data_saver`), tokens for scripts (`test_script_access`), the client for scripts and both examples (`test_client`), voices (`test_voices`), cookies (`test_cookie_ops`, `test_cookie_websites`), extensions (`test_extension_library`), lists of other programs (`test_import_table`, `test_import_row`), the timetable (`test_timetable`), windows (`test_window_layout`), traffic, addresses and settings (`test_activity`, `test_traffic_count`, `test_round_one`), the engine installer (`test_engine_install`), the page script (`test_canvas_*`,
`test_noise_seeds`, `test_native_look`, `test_battery`, `test_webrtc_modes`, ...), the extension as a whole (`test_real_extension`), the machines (`test_profile_rules*`, `test_hardware_pool`, `test_capture`), the browser engine (`test_engine_install`), the Hindi texts (`test_hindi`), slips in the code and names between the parts of the server (`test_style`), and the start files (`test_start_files`, which really runs `start.bat --check` on Windows).

**What GitHub does by itself** (`.github/workflows`): every push runs the unit tests on Windows and Linux with the oldest, a middle and the newest Python, the style check, the secret scan and the fingerprint audit (`tests.yml`). Once a week the audits run against the newest Chromium, and the newest engine for Windows is installed and tried (`weekly.yml`): when a new browser breaks something, a mail says so before you meet it. `codeql.yml` is GitHub's own search for security mistakes. A tag such as `v1.0.0` makes a release (`release.yml`): one .zip, its SHA-256, and GitHub's signed statement that it was built from this repository (`gh attestation verify FILE --repo Flow-user-xd/GhostCore`).

**A real PC for the list of machines.** Open `tools/capture.html` in the normal Chrome of a Windows PC you have in front of you, press "Capture this machine" and "Download JSON". Look up the CPU's name and the memory in its Task
Manager, and run `python tools/capture_to_preset.py capture.json --cpu "Core i7-13700H" --ram 16 --add`. The machine is checked against the same rules as every other one, goes into `machines.py`, and the dashboard's list is written
anew. Without `--add` it only shows what it would do. With a graphics card GhostCore does not know yet it says what to add where. The capture holds nothing personal, but it does describe that PC.

Other tools: `tools/build_catalog.py` (writes `src/data/deviceCatalog.js` from `profile_rules.py` and `machines.py`; `--check` for CI), `tools/pin_requirements.py` (another version of the one package GhostCore needs, with the checksums
of its files), `tools/retire_dead_files.py`.

`tools/secret_scan.py` runs as a git pre-commit hook (`python tools/install_git_hooks.py`, once per copy of the repository) and refuses commits that contain `profiles.json`, `proxies.json`,
their backups, logs, or text that looks like a proxy login, an access token or a private key. It looks at what is staged, not at what the file holds by now.

## Project layout

```
start.bat              finds Python, installs what is missing, starts the server without a window (--window: in this window; --check: goes through the steps without starting anything)
switch_engine.bat      another browser version; setup_portable_chromium.py --rollback goes back to the one before
test_fingerprint.bat   opens a profile on public test pages, the same way the dashboard does

server.py              the program itself: what is open, the lists and settings, starting / stopping / taking over browsers.  Its parts, one job each:
  web.py               which requests are answered at all, the dashboard's files, the way from a request to its function
  api.py               one function per address of the API; api_input.py looks at what comes in, errors.py is the answer when something cannot be done
  sessions.py          the access token, login codes that work once, sessions
  places.py            where an address is: country, time zone, languages
  proxy_tests.py       testing proxies, and a new address through the seller's link
  moving.py            a whole profile into a file and out of it
  erasing.py           recycle bin, folders nobody knows, throw-away profiles, encrypting profiles with a password when they are closed
  launcher_bat.py      the .bat file that starts one profile without GhostCore
  shield.py            the kill switch: its switch and its test
  check_run.py         carries out the check of a profile; the report
  engine_updates.py    installing an engine, going back, looking for a newer one
  tray_icon.py         the menu of the icon beside the clock, the timetable's starts, the end of the program
stealth_engine.py      starts one profile: extension settings, browser settings, command line, bridge, supervisor
cdp_pipe.py            the private line to a browser: starts it, sends and receives, gives the line to the next GhostCore
cdp_supervisor.py      persistent DevTools connection: opens the first window, native settings for every tab, frame and worker
cdp_client.py          small DevTools client: one question at a time, automation ports, "is this really our browser", graceful close
firewall.py            the kill switch: reads, sets and tries the rule in the Windows Firewall
proxy_bridge.py        local proxy bridge (HTTP, HTTPS, SOCKS4a, SOCKS5; login, error reasons, traffic)
geo_lookup.py          place, time zone and languages of a proxy's exit address, asked through the proxy; the proxy test
profile_check.py       "Check this profile": opens this PC's own browser and the profile on the test page, and compares
check_rules.py         what the answers mean: about 150 checks in groups, with advice (also used by the mismatch probe)
check_proxy.py         the stand-in for the proxy in a check, a listener that plays a program of this PC, the list of a browser's connections (also used by the leak audit)
check_page/            the test page (probe.js, sw.js, tab.html) and the page of a website out there (outside.html)
report.py              "Copy a report": collects, and takes out everything secret
cookie_ops.py          cookie import / export / clear through the browser, also for single websites
extension_library.py   extensions for many profiles: the Chrome Web Store, signatures, what one may do (extension_library/)
import_table.py        lists of profiles from other programs: CSV, Excel, JSON, AdsPower
timetable.py           opening and closing profiles by the clock (timetable.json)
window_layout.py       where the windows of open profiles go on the screen
profile_move.py        one whole profile as a stream, and back: what travels, and the checks on the way in
tray.py                the icon beside the clock (Win32 calls through ctypes, no extra package)
activity.py            traffic of every profile and proxy, where each profile came out the last time and when it was used (activity.json)
app_settings.py        the switches of the Settings page (settings.json)
store.py               JSON storage: atomic writes, backups, recovery
secure_store.py        DPAPI sealing of stored proxy logins
stand_in.py            what the dashboard gets instead of a proxy password
sealed_file.py         encrypted backup files: AES-256-GCM through Windows (CNG) or OpenSSL
vault.py               profiles with a password: what their browser stored as one encrypted file while they are closed
auto_backup.py         the automatic backup: when, where, and is it really good (auto_backup.json)
dashboard_lock.py      the password of the dashboard and when it locks itself (password.json)
script_access.py       tokens for scripts, with limited rights (script_tokens.json)
data_saver.py          what a profile leaves out to save traffic: the rules for pictures, video and advertising
host_info.py           reads what this PC really is (threads, memory, screen, Windows build), once, through the real browser
machines.py            machines captured from real PCs (tools/capture_to_preset.py writes it)
profile_rules.py       which machines a profile may claim: GPUs, threads, memory, screens, presets; what fits this PC, and which cards are related to its own
gpu_strings.py         WebGL vendor / renderer strings in the shape a real Chrome reports; WebGPU names
voices.py              the voices for reading aloud: which ones a profile shows, and which of them its extension has to offer
client_hints.py        the Sec-CH-UA brand list exactly as Chromium builds it (one function, used by headers and JavaScript)
os_support.py          converts saved macOS / Linux / mobile profiles to Windows (GhostCore is Windows-only)
setup_portable_chromium.py   downloads, checks, installs and rolls back the browser engine

ghostcore_extension/   the extension each profile gets a copy of: inject.js (page script; a marked part also runs in workers),
                       background.js (login to the bridge, words typed into the address bar, reading aloud), popup (what this profile claims)
index.html, app.js, index.css, boot.js, matrix_bg.js, rabbit.js, src/data/   the dashboard: plain JavaScript, no build step (hindi.js: its texts in Hindi)
                       (src/data/proxyLine.js reads proxy lines, importRow.js a row of another program's list; profileRules.js and deviceCatalog.js mirror profile_rules.py)
ghostcore_client.py    a client for your own scripts; examples/ uses it with Playwright, and shows Puppeteer
tests/, tools/         see above
```

Files GhostCore writes next to itself (all in `.gitignore`): `profiles.json`, `proxies.json`, `templates.json` with their `.bak` files and `backups/`, `recycle_bin.json`, `activity.json`, `settings.json`, `auto_backup.json`, `password.json`, `script_tokens.json`, `timetable.json`, `extension_library/`, `ghostcore.token`, `ghostcore.log`, `ghostcore_start.log`, `host_snapshot.json`,
`browser_core/` (with the kill switch on also `chrome_direct.exe` in it), `browser_core_previous/`. The browser data of the profiles (cookies, logins, history) lies in `GhostCoreProfiles` in your user folder.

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
