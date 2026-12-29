# Mismatch probe

Does a profile contradict itself, or the real machine's browser, anywhere a website can look?

```
python tests\mismatch_probe\run_probe.py                 (Windows; uses browser_core\chrome.exe; five windows open one after the other, about a minute and a half)
python tests\mismatch_probe\run_probe.py --json report.json
python tests/mismatch_probe/run_probe.py --chromium /path/to/chrome     (any Chromium, for CI)
python tests\mismatch_probe\run_probe.py --webrtc Chrome            (judge a profile whose WebRTC mode is "Public IP only", stored as Chrome; also Engine, Disabled; add --stun to ask Google's public STUN server once)
python tests\mismatch_probe\webrtc_flags.py                          (which WebRTC policy switch does this engine honour? see below)
```

1. `check_page/probe.js` is served by a local web server and run like a website would: no automation attached, results posted back.
   It reads the same signals from the main page, same-origin / sandboxed / `srcdoc` / blob iframes, a popup, a dedicated worker
   (blob and `data:` URL), a shared worker, a service worker and a page behind a link that opens a new tab, plus canvas, audio, WebGL, WebGPU, text metrics, geometry and headers.
2. It is run twice: in an untouched browser (**native**) and in a GhostCore profile started the normal way (**ghost**: Berlin, `de-DE`,
   claimed NVIDIA RTX 4070, throw-away home folder). Before the profile run the PC is read once through the real browser (`host_info`),
   exactly as a normal start does, so the profile is held to this PC's threads, memory, screen and Windows build.
3. `check_rules.py` judges the two reports. Each check is something that must be true for a convincing profile; `INFO` lines are measurements that
   are expected to look different by design (tiny canvas reads, small flat WebGL areas, codecs).

Besides the signal checks it verifies: `platformVersion` equals the untouched browser's (shape only on a non-Windows host), the media-device
list is the real one, `Sec-CH-Device-Memory` equals `navigator.deviceMemory`, and the host reading equals what the untouched browser reports.
The profile's claimed 8 threads / 16 GB are capped by the PC (a 4-thread PC gives 4), so the expected values come from the native report.

`python tests\mismatch_probe\run_probe.py --beyond` runs the profile with the "allow choices this PC cannot really have" switch (24 threads, 32 GB) and
reports what a website could catch: the claim must be the same in every context, the `Sec-CH-Device-Memory` header (real RAM) then differs from
`navigator.deviceMemory` and parallel workers run fewer at a time than the claimed threads; both are INFO lines, everything else must still PASS.
`python tests\mismatch_probe\run_probe.py --no-noise` runs a profile with "This PC's own, without noise": canvas, WebGL and sound then have to be exactly those of the untouched browser.
Every run also prints a parallel-worker measurement (`parallel workers`, INFO) next to the claimed thread count.

Service worker timing (fix 19): the page registers `/sw.js` and times register -> active -> first answer (`serviceStart` in the report). A profile's service worker must answer a
first start within 3 s (an untouched browser needs 0.2 - 1.4 s; the official CreepJS gives up after 4 s) and be a `ServiceWorkerGlobalScope`. Before fix 19 it answered after about 8 s because
the DevTools supervisor configured the held worker before resuming it, which the probe could not see (it waited for `ready` without a limit). Each probe run uses a fresh profile, so every
start is a first start; a worker that existed already is reported as INFO only.

New tabs: at the end the page clicks an ordinary link with `target="_blank"`. The page behind it must answer about as fast as in the untouched browser (at most 3 s more), and its first script must
already see the profile. Until 27 Dec 2026 such a tab stayed empty for 50 s in Chromium 158: it has no renderer before the supervisor lets it go, and the supervisor waited for its answers first.
(The run opens popups without a click, so it allows popups in the two throw-away browsers.)

Second start: a second throw-away profile, with a small proxy that runs inside the probe, is started twice. Both times the extension has to report in, and the first page and a tab opened by a script
have to load within 3 s. Until 27 Dec 2026 the browser went on using the extension's service worker of the first start, which had that start's password for the proxy bridge: from the second start on the
first page came three seconds late and tabs opened by a script did not load.

Leaks: the last window is a profile with a small fake proxy of `tests/leak_audit` (`--quick`). It reports, as `leaks: ...`, what reached the proxy (names, never looked up by this PC; WebSocket, IPv6, the call server a page names) and that a
website got no contact with a program on this PC or a private address. On a PC with the kill switch switched on everything has to pass as well: the fake proxy is on this PC.

Half-transparent canvas pixels: a canvas keeps colours multiplied by their transparency, and somebody has to divide them again. In Chromium 158 on Windows the processor does it for blocks of less than 64 x 64
pixels and for a canvas that was read twice, the graphics card for the rest. Where the result is close to a half they may go different ways: a Radeon cuts it to a 16-bit number first, so 127.6 becomes 127. So "parts",
"toDataURL", "written back" and the numbers inside a PNG file may differ from a whole read in the untouched browser too (63 bytes in one line of text on that card). The profile must not differ in more places than that
browser, nor in more that rounding does not explain (`strange` in the report: more than one step, or further than an eighth from a half).

What stays exact: known pixels (flat colours, rectangles, pictures, pixels the page wrote) and known sounds (silence, samples the page wrote) must come back unchanged, while text and curves differ from the
untouched browser. Replaced functions must look native from every side (`nativeText`): in `toString`, from another frame, and in the error messages in which the engine prints a function.

Exit code 0 = every check passed. On a machine with a real GPU this is the run that shows whether the claimed GPU, WebGPU strings, fonts
and scrollbars hold up there; a failure on Windows is a real finding, please keep `report.json`.

The page, the judge and the code that opens the two browsers belong to the program (`check_page/`, `check_rules.py`, `profile_check.py`): the button "Check this profile" in the dashboard uses them with a profile of yours.
`check_rules.evaluate(native, ghost, expected)` returns `(status, name, detail)` tuples, `judge()` the same with the group of each check.

`webrtc_flags.py` is a measurement, not a test: it starts the UNTOUCHED engine (no GhostCore) as it comes, once for each value of `--webrtc-ip-handling-policy`, with the older
`--force-webrtc-ip-handling-policy` and with the stored `webrtc.ip_handling_policy` preference, and prints how many ICE candidates of which kind a page would get (never an address),
with and without Google's public STUN server (`--no-stun` skips the one request to it). Its last lines say what the policy `default` shows of this PC's LAN address (an ordinary Chrome shows an mDNS name; the portable engine is built without mDNS and shows the raw address) and whether the profile mode "Public IP only" (`default_public_interface_only`) works on that engine.
The probe's `--webrtc` option tells `check_rules.py` which mode the profile was started in: `Engine` (default) wants what the untouched engine does, `Chrome` ("Public IP only") wants no raw local address in a host candidate and, with `--stun`, a public (server-reflexive) candidate, `Disabled` wants WebRTC gone: the constructors AND every `RTC*` / `webkitRTC*` global name, in the page, in every frame and in workers (fix 17; a name left behind with the value `undefined` tells a page that WebRTC was switched off). In the other modes one check wants every context to hold the same WebRTC names as the untouched browser's.
