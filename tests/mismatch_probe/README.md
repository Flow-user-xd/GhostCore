# Mismatch probe

Does a profile contradict itself, or the real machine's browser, anywhere a website can look?

```
python tests\mismatch_probe\run_probe.py                 (Windows; uses browser_core\chrome.exe; two windows open for ~15 s each)
python tests\mismatch_probe\run_probe.py --json report.json
python tests/mismatch_probe/run_probe.py --chromium /path/to/chrome     (any Chromium, for CI)
python tests\mismatch_probe\run_probe.py --webrtc Chrome            (judge a profile whose WebRTC mode is "Public IP only", stored as Chrome; also Engine, Disabled; add --stun to ask Google's public STUN server once)
python tests\mismatch_probe\webrtc_flags.py                          (which WebRTC policy switch does this engine honour? see below)
```

1. `probe.js` is served by a local web server and run like a website would: no automation attached, results posted back.
   It reads the same signals from the main page, same-origin / sandboxed / `srcdoc` / blob iframes, a popup, a dedicated worker
   (blob and `data:` URL), a shared worker and a service worker, plus canvas, audio, WebGL, WebGPU, text metrics, geometry and headers.
2. It is run twice: in an untouched browser (**native**) and in a GhostCore profile started the normal way (**ghost**: Berlin, `de-DE`,
   claimed NVIDIA RTX 4070, throw-away home folder). Before the profile run the PC is read once through the real browser (`host_info`),
   exactly as a normal start does, so the profile is held to this PC's threads, memory, screen and Windows build.
3. `check.py` judges the two reports. Each check is something that must be true for a convincing profile; `INFO` lines are measurements that
   are expected to look different by design (tiny canvas reads, small flat WebGL areas, codecs).

Besides the signal checks it verifies: `platformVersion` equals the untouched browser's (shape only on a non-Windows host), the media-device
list is the real one, `Sec-CH-Device-Memory` equals `navigator.deviceMemory`, and the host reading equals what the untouched browser reports.
The profile's claimed 8 threads / 16 GB are capped by the PC (a 4-thread PC gives 4), so the expected values come from the native report.

`python tests\mismatch_probe\run_probe.py --beyond` runs the profile with the "allow choices this PC cannot really have" switch (24 threads, 32 GB) and
reports what a website could catch: the claim must be the same in every context, the `Sec-CH-Device-Memory` header (real RAM) then differs from
`navigator.deviceMemory` and parallel workers run fewer at a time than the claimed threads; both are INFO lines, everything else must still PASS.
Every run also prints a parallel-worker measurement (`parallel workers`, INFO) next to the claimed thread count.

Service worker timing (fix 19): the page registers `/sw.js` and times register -> active -> first answer (`serviceStart` in the report). A profile's service worker must answer a
first start within 3 s (an untouched browser needs 0.2 - 1.4 s; the official CreepJS gives up after 4 s) and be a `ServiceWorkerGlobalScope`. Before fix 19 it answered after about 8 s because
the DevTools supervisor configured the held worker before resuming it, which the probe could not see (it waited for `ready` without a limit). Each probe run uses a fresh profile, so every
start is a first start; a worker that existed already is reported as INFO only.

Exit code 0 = every check passed. On a machine with a real GPU this is the run that shows whether the claimed GPU, WebGPU strings, fonts
and scrollbars hold up there; a failure on Windows is a real finding, please keep `report.json`.

`check.py` can also be used on its own: `check.evaluate(native, ghost, expected)` returns `(status, name, detail)` tuples.

`webrtc_flags.py` is a measurement, not a test: it starts the UNTOUCHED engine (no GhostCore) as it comes, once for each value of `--webrtc-ip-handling-policy`, with the older
`--force-webrtc-ip-handling-policy` and with the stored `webrtc.ip_handling_policy` preference, and prints how many ICE candidates of which kind a page would get (never an address),
with and without Google's public STUN server (`--no-stun` skips the one request to it). Its last lines say what the policy `default` shows of this PC's LAN address (an ordinary Chrome shows an mDNS name; the portable engine is built without mDNS and shows the raw address) and whether the profile mode "Public IP only" (`default_public_interface_only`) works on that engine.
The probe's `--webrtc` option tells `check.py` which mode the profile was started in: `Engine` (default) wants what the untouched engine does, `Chrome` ("Public IP only") wants no raw local address in a host candidate and, with `--stun`, a public (server-reflexive) candidate, `Disabled` wants WebRTC gone: the constructors AND every `RTC*` / `webkitRTC*` global name, in the page, in every frame and in workers (fix 17; a name left behind with the value `undefined` tells a page that WebRTC was switched off). In the other modes one check wants every context to hold the same WebRTC names as the untouched browser's.
