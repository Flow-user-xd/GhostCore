# Security policy

GhostCore stores proxy logins and works with session cookies, so security reports are taken seriously.

## Reporting a vulnerability

Please **do not open a public issue** for a security problem. Use GitHub's private reporting instead:
**Security → Report a vulnerability** on the repository page. Include what you found, how to reproduce it, and the GhostCore / Windows /
Chromium versions. You should get an answer within a few days; fixes are released as soon as they are verified.

## Scope

In scope: the dashboard server and its API (`server.py`), the local proxy bridge, the DevTools supervisor, secret storage, the Chromium
download / install path, and the per-profile extension.

Out of scope: bugs in Chromium itself, malware that already runs as your Windows user (it can use DPAPI and read your profile folders), and
fingerprint *detectability* findings — those are welcome as normal issues (see below).

## Threat model in short

| Threat | Mitigation |
| --- | --- |
| A web page attacks `localhost:3000` (CSRF, DNS rebinding) | Loopback bind, Host / Origin check, Fetch Metadata check, no CORS |
| Another program on the PC calls `localhost:3000` or uses a profile's proxy bridge | Dashboard access token (`HttpOnly` cookie / header); per-launch secret on the bridge (`407` without it) |
| A web page attaches to a profile's DevTools port | `--remote-allow-origins` restricted to the dashboard origins |
| Reading private files through the dashboard | Static allow-list; path normalisation; profile-id validation |
| Stolen / synced / committed `profiles.json`, `proxies.json` | Passwords sealed with Windows DPAPI; secret scan pre-commit hook; both files in `.gitignore` |
| Tampered Chromium or Python download | URL allow-list, SHA-256 check, archive sanity checks, Authenticode check |
| Hostile text in a profile name, proxy field or imported backup | Everything is HTML-escaped before it reaches the dashboard; strict CSP |
| Lost or half-written `profiles.json` / `proxies.json` | Atomic writes, rolling backups, automatic recovery |
| Command / batch-file injection | No `shell=True`; values placed in `.bat` files are sanitised |

The bridge serves exactly one thing as a web server: the extension's check-in (`/ghostcore-ready`), which needs the per-launch secret;
everything else on that port is either a proxy request or refused. The browser's login to the bridge is answered in two ways, by the
extension and by the supervisor over DevTools (the supervisor holds the same per-launch secret in memory and gives it only to the bridge's own
address); neither writes it to the log.

Known residual risks: the dashboard token, the per-launch bridge secret (`proxy_auth.js` in the profile's extension folder) and DPAPI
all live in files your Windows account can read, so none of them protect against code running as you; the local bridge dies with GhostCore; the extension-only fallback (no
`websockets`) is easier to detect than the native DevTools layer; `GHOSTCORE_ALLOW_LAN=1` exposes the API to your network.

## Fingerprint-detectability findings

A site being able to tell you are using GhostCore is not a security vulnerability, but it is a bug we want. Please open a normal issue with the
profile, Chromium version and a snippet or check that exposes it — ideally as a failing check for `tests/fp_audit`.
