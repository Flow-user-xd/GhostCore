# Security policy

GhostCore stores proxy logins and works with session cookies, so security reports are taken seriously.

## Reporting a vulnerability

Please **do not open a public issue** for a security problem. Use GitHub's private reporting instead:
**Security → Report a vulnerability** on the repository page. Include what you found, how to reproduce it, and the GhostCore / Windows /
Chromium versions. You should get an answer within a few days; fixes are released as soon as they are verified.

## Scope

In scope: the dashboard server and its API (`server.py`), the local proxy bridge, the private line to the browsers (`cdp_pipe.py`) and the DevTools supervisor, the kill switch (`firewall.py`), secret storage, profiles with a password (`vault.py`), the Chromium
download / install path, and the per-profile extension.

Out of scope: bugs in Chromium itself, malware that already runs as your Windows user (it can use DPAPI and read your profile folders), and
fingerprint *detectability* findings — those are welcome as normal issues (see below).

## Threat model in short

| Threat | Mitigation |
| --- | --- |
| A web page attacks `localhost:3000` (CSRF, DNS rebinding) | Loopback bind, Host / Origin check, Fetch Metadata check, no CORS, `SameSite=Strict` session |
| Another program on the PC calls `localhost:3000` | Every call needs the access token (header) or a session. A session starts with a code that works once, or with the token on the lock page |
| Somebody sits down at the unlocked PC and opens the dashboard | A password (Settings), asked for after every start of GhostCore and after some minutes without use; stored as PBKDF2-SHA-256 with 600,000 rounds; wrong tries have to wait; the icon's menu then shows no names. Proxy passwords, cookies, whole profiles and encrypted backups are given out only after it was typed in within the last five minutes |
| An extension of the everyday browser, its developer tools, or a saved page shows the proxy passwords | The dashboard never gets them, only stand-ins (an HMAC with a key the server keeps); one is sent when the person asks to see it |
| A script that should only start profiles, or the PC it runs from, gives its token away | Tokens with limited rights: an allow-list of five calls, no proxies, cookies or settings, no automation port unless the token has that right; each can be taken back alone; stored as SHA-256 fingerprints only |
| Another program takes the dashboard's port, or the IPv6 side of `localhost`, to receive the login | Exclusive bind on `127.0.0.1` and `::1`; when `::1` is taken the dashboard is opened by address instead |
| The token leaks through the browser (history, cookies sent to other local programs, sync) or the log | It never goes there: one-time codes in the address, signed sessions that cannot be turned back into it, and a filter in front of the log. Tokens from older versions, which were in cookies and links, are replaced once |
| Another program on the PC uses a profile's proxy bridge | Per-launch secret on the bridge (`407` without it), exclusive bind |
| Another program on the PC reads the cookies of an open profile, or drives it, over DevTools | There is no port: GhostCore and the browser talk over a pipe only the two of them have. A port exists only where the person switched on the automation port |
| A web page attaches to a profile's automation port | `--remote-allow-origins` restricted to the dashboard origins |
| Two browsers and one automation port: settings or commands reach the wrong profile | Ports are reserved per launch; process id and the browser's random id are checked before anything is sent |
| A profile goes out from the PC's own address although it is set to use a proxy | Not started without a usable proxy; the bridge has no direct way out; WebRTC policy; the hidden browser for cookie work has no network at all; the kill switch: a rule in the Windows Firewall that allows the browser nothing but this PC, looked at before every start and tried out once after every start of GhostCore |
| The login travels to a proxy unencrypted because the "HTTPS" proxy is a plain one, or because somebody in between makes it look like one | GhostCore says which kind it found. With "Encrypted only" there is no fallback: TLS with a valid certificate for the proxy's name or address, or no connection |
| The link for a new address of a proxy is a secret of its own, and GhostCore opens it | Sealed like a password, never sent to the dashboard, never in the log or in a report. Only `http` and `https`, also after a redirect; opened only when the person presses the button; its answer is shown as text |
| A web page makes this PC look up a name (the address of a call server, WebRTC), so that its own DNS provider shows | The browser of a profile with a proxy gets no answer to any name; the proxy gets the name instead |
| A web page contacts programs on this PC or devices in the network (router, printer, NAS) | Pages from the bridge are marked as pages from the internet, so Chromium applies its own protection; where the proxy itself runs on this PC or in this network, the bridge refuses private addresses unless the person allows them |
| The rule of the kill switch needs administrator rights | Only `netsh.exe` from the Windows folder gets them, for one command, after the person's yes; GhostCore does not run with them |
| Reading private files through the dashboard | Static allow-list; path normalisation; profile-id validation |
| Stolen / synced / committed `profiles.json`, `proxies.json` | User names, passwords and the links for a new address sealed with Windows DPAPI; secret scan pre-commit hook; the files and their backups in `.gitignore`; backup files without passwords, or encrypted (AES-256-GCM, PBKDF2 with 600,000 rounds) |
| The automatic backup lies in a cloud folder or on a lost USB drive | Always encrypted, with a password of its own; the PC keeps only the key made from it, sealed with Windows DPAPI. Folders on other computers (`\\\\server`) are refused, because Windows would send the account's password hash there |
| Somebody else uses this Windows account, or has the disk, and copies the folder of a profile | A password for the profile: while it is closed, its folder is one file, encrypted with AES-256-GCM and a random key that only the password opens (PBKDF2-SHA-256, 600,000 rounds). Every block carries its number and a mark for the last one, so nothing can be changed, moved or cut off unnoticed |
| Encrypting or decrypting is interrupted (crash, power cut, a full disk, a file in use) | One complete copy exists at every moment; the new file is read back and compared before it replaces the old one, and the folder is deleted after that. What was interrupted is done again, also after a new start of GhostCore |
| A deleted profile, or one that somebody meant to be gone, is still there | "Erase for good" removes the browser data, the settings, the counters and the entry in every copy of the list; without it a deleted profile waits 30 days in the recycle bin and is then erased in the same way |
| The one package from outside, or a tool GitHub runs for this repository, is replaced by a harmful version | `requirements.txt` lists the SHA-256 of every file pip may install, and pip refuses any other; the actions in `.github/workflows` are named by commit, not by a label somebody can move, and may only read the repository (the release workflow: only what it needs) |
| A download of GhostCore was changed on its way | A release comes with its SHA-256 and a signed statement of GitHub which commit it was built from |
| Tampered Chromium or Python download | Address built from a checked release tag, SHA-256 check, archive sanity checks, Authenticode check |
| `activity.json` (traffic, last exit addresses, last use) is read by somebody else | No websites, no passwords, a proxy's user name only as a fingerprint; never served by the dashboard; in `.gitignore` and refused by the secret scan; can be emptied on the Settings page |
| A file with a whole profile (`.gcprofile`) falls into other hands | Encrypted in the dashboard with the person's password (AES-256-GCM, PBKDF2-SHA-256 with 600,000 rounds); the password never leaves the page; nothing in the file can be read, not even the profile's name |
| Such a file was changed, shortened, or put together from two | Every piece is sealed with its number, a mark for the last one and the beginning of the file: any of this stops the import, and what was unpacked so far is erased |
| Such a file was made to do harm by somebody who knows its password | Only paths inside a new folder and only files a packed profile can hold are written (no settings of extensions, certificates or cookies database); permissions of websites for files, devices, programs and the network are dropped; limits for size, number and free disk space; automation port, private addresses and a proxy of its own are never switched on. What websites stored cannot be judged: the dashboard says to open files from trusted people only |
| While a profile is checked, another program or a web page gets at the test pages or hands in a false result | They are served on `127.0.0.1` only while the check runs, a handful of fixed files; a result counts only with a key made for this check, and what a page reports is shown as text |
| What a throw-away profile did stays on this PC | Its browser data, its entry in the list, its counters and its place in the backup copies of the list are erased when its browser is closed, however that happened; what a file in use holds up is tried again, and finished by the next start of GhostCore at the latest |
| A mark "erase me" gets into a profile that is not meant for it | Only a clear `true` counts; the editor offers the switch for new profiles only; a restored backup never sets it; "Keep this profile" takes it away |
| A copied report holds a password, an address or a name | Everything GhostCore has stored is replaced as a whole, patterns catch the rest; the person sees the text first; nothing is sent or stored |
| Hostile text in a profile name, proxy field or imported backup | HTML-escaped before it reaches the dashboard, strict CSP; start pages must be http / https; user agents, command lines and `.bat` files are built by the server from cleaned values; extension folders on other computers are refused; a restored backup switches on no automation port and no private addresses by itself |
| Hostile extension archive | Size and file-count limits, safe unpacking |
| Somebody between this PC and the Chrome Web Store sends another extension, or a changed one | The file must carry a valid RSA signature (CRX3) of the key its id is made from; the id must be the one that was asked for |
| An extension may do more than the person thinks, or a newer version more than the one before | What it may do is said in plain words before it is added; a newer version that wants more needs a new yes; nothing is updated by itself. What it is allowed to do it can do: the kill switch keeps one that changes the proxy from showing this PC's address |
| A list of profiles from another program holds something harmful | It is read as a table of texts (CSV, JSON, the XML of an Excel file, with limits for its size); names, proxies, start pages and cookies pass the same checks as typed ones; formulas, macros, fingerprints and passwords of websites are not taken over |
| Lost or half-written `profiles.json` / `proxies.json`; a cut-off request | Atomic writes, rolling and daily backups, automatic recovery; incomplete requests change nothing |
| Command / batch-file injection | No `shell=True`; values placed in `.bat` files and command lines are sanitised and quoted |

The bridge serves exactly one thing as a web server: the extension's check-in (`/ghostcore-ready`), which needs the per-launch secret; everything else on that port is either a proxy request or refused.
The browser's login to the bridge is answered in two ways, by the extension and by the supervisor over DevTools (the supervisor holds the same per-launch secret in memory and gives it only to the bridge's own
address); neither writes it to the log. GhostCore's own environment variables, which can hold the token, are not passed on to the browser.

Known residual risks:

- **Programs running as you.** The dashboard token, the per-launch bridge secret (`proxy_auth.js` in the profile's extension folder) and DPAPI are all readable for your Windows account, so none of them protects
  against code that runs as you: with the token it can use GhostCore itself. The private line only takes away the easy way, a port every program could simply connect to.
- **A profile with an automation port** (off by default), and every profile while GhostCore runs "as administrator", has such a port: any local program can read that profile's cookies while the window is open.
- **The kill switch covers connections, not names.** Windows looks names up in a service of its own. A browser behind a proxy never asks it. A security program that replaces the Windows Firewall can make the rule useless; GhostCore
  tries the rule and says so.
- **A copied report** still says what this PC is (graphics card, screen, Windows build) and shows the last warnings of the log. The masking knows what GhostCore has stored and what addresses, mails and long codes look like, not every
  word you ever typed: read the text before you pass it on.
- **A profile file** is as safe as its password: whoever has both is logged in as you. The stream between GhostCore and the dashboard (`POST /api/profiles/pack`) is not encrypted; it stays on this PC and needs a login like every other call.
- **A throw-away profile** is deleted, not overwritten: somebody who examines the disk may find remains. Files the person downloaded stay in the Downloads folder, and `ghostcore.log` still says that a profile with this name was open.
- **Reading aloud.** GhostCore's extension (permissions `tts` and `ttsEngine`) gets the text a page has read with one of the voices the extension offers, and passes it on to a voice of Windows on this PC. It is neither stored nor sent.
- **Groups and notes** are readable text in `profiles.json` and in a backup without password. The editor says that they are no place for passwords.
- A private address behind a public name (`something.example` that leads to `192.168.1.1`) is not recognised when the proxy runs on this PC, because the proxy looks the name up.
- **The password of the dashboard** locks the dashboard, not the files. Whoever can read or delete files of your Windows account gets past it (the token, `password.json`, the profile folders). Scripts with the token are not asked.
- **A profile with a password** is only encrypted while it is closed. While it is open, and after a crash until GhostCore runs again, its folder and its key (sealed with DPAPI) are readable for your Windows account. The plain files are deleted,
  not overwritten. Whoever has the encrypted file can try passwords on it for as long as they like, so take a long one. Name, note and proxy of the profile are in `profiles.json` as before.
- A proxy password you ask to see travels to the page in clear text, over the loopback connection. So does a new one you type in.
- **The automatic backup** is not a copy of cookies and logins, and it is only as safe as its password: whoever finds the file can try passwords on it for as long as they like.
- An open browser keeps running when GhostCore ends, but loads nothing new until GhostCore is started again: it has no proxy connection, and new tabs wait for their settings.
- The extension-only fallback (`GHOSTCORE_CDP_SUPERVISOR=0`) is easier to detect than the native DevTools layer.
- `GHOSTCORE_ALLOW_LAN=1` offers the login page to your network, and everything travels unencrypted.

## What GitHub's security check still names, and why it stays

`codeql.yml` looks at every push. Looked into on 29 December 2026:

| Place | What it says | Why it stays |
| --- | --- | --- |
| `store.py`, writing a file | a secret is stored in clear text | It is the key of the automatic backup, and it is sealed with Windows DPAPI before it gets there (`secure_store.seal_key`: sealed or not stored). The check does not know that function |
| `stealth_engine.py`, `proxy_auth.js` | a secret is stored in clear text | The browser has to read it: the word its extension gives to the proxy bridge. A new one at every start, good only for this browser, on this PC, while it runs |
| `stand_in.py` | a password is hashed with SHA-256 | Not a way to store a password: a keyed fingerprint (HMAC, with a key only the server has) that the dashboard gets instead of it. Without the key nothing can be tried out |

## Fingerprint-detectability findings

A site being able to tell you are using GhostCore is not a security vulnerability, but it is a bug we want. Please open a normal issue with the
profile, Chromium version and a snippet or check that exposes it — ideally as a failing check for `tests/fp_audit`.
