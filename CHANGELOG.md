# Changelog

## Wave 5, after round 6 - what a real PC and GitHub's security check showed (29 Dec 2026)

The evening after round 6: a report from the user's PC, where all 148 checks (without a proxy) and all 162 (with one, kill switch on) had passed, and the first run of the security check.

### Fixed

- **A new service worker started 2 seconds late** in every profile, since part 4 of round 6. An ordinary browser needs about 0.02 seconds, and so does a profile again. The browser reports such a worker twice and starts it when both reports are answered; GhostCore
  waited with the second answer for a result that only comes after the start. All checks passed, because a start was only called late above 3 seconds. The check compares with the ordinary browser of the same PC now, and fails at one second more.
- **The user name of a proxy could stay readable on the disk.** Round 6 began to seal user names as passwords have always been. A list from before, with its password sealed and its user name not, was meant to be brought up to date at the next start.
  Instead GhostCore took its own work for a mistake, left the file as it was, and wrote "Could not seal proxies.json" into the log. The password was sealed all the time. The older copies (`.bak.1`, `.bak.2`, `backups/`) are brought up to date now too.
- **A key is sealed or not stored.** If Windows' own encryption failed at that very moment, the key of the automatic backup, or of an open profile with a password, was written readable. Now it is tried once more, and then the person is told.
- Said explicitly, though Python did it already: TLS 1.2 is the least for a proxy that is spoken to encrypted.

### GitHub's security check

- It found six places. Three are changed (the TLS version, a fingerprint kept in memory, an address on a test page). Three stay, with the reasons in SECURITY.md.

### Tests

- `test_supervisor_service_worker`: its stand-in for the browser was content with one answer, the real one waits for both. `test_secure_store`: half sealed files, all copies of all lists, keys that cannot be sealed. `test_probe_service_worker_check`: a wait of
  two seconds fails. All of them fail with the version before.

## Wave 5, round 6, part 6 - scripts, GitHub, order in the code, Hindi (29 Dec 2026)

Nos. 45, 48, 47, 19, 28, 18 and the rest of 43 of the improvement list. Only no. 49 (one .exe) is left, on purpose.

### New

- **Hindi** (43): Settings, "Look, language and keys". Menus, buttons, headings, labels, the table, the editor, cookies, proxies, the settings with their explanations, and the most frequent messages: about 430 texts. Rarer and longer messages stay English, and so does the advice after a check. Names, groups and notes
  are never touched, and nothing Hindi is stored: what is saved is the same in both languages. `Ctrl+K` finds commands by their Hindi names too.
- **A client for scripts** (45): `ghostcore_client.py`, one file without any package. `with GhostCore().opened('Shop 1') as profile:` starts a profile, gives Playwright or Puppeteer its address, and closes it at the end. Two complete examples in `examples/`.
- **A real PC for the list of machines** (18): `tools/capture_to_preset.py capture.json --cpu "..." --ram 16 --add`. It checks the machine against the same rules as every other one and writes the dashboard's list anew. Real captures are what is still
  missing: they have to come from real PCs.
- **`setup_portable_chromium.py`** has `--help`, `--status` (what is installed, is there a newer one) and `--version newest`.

### Changed

- **`server.py` had 4,431 lines and has 1,185** (47). It keeps what is shared: the lists, the open browsers, starting and stopping. Fourteen files with one job each took the rest (README, "Project layout"). Nothing behaves differently; the tests of the
  server are the same ones as before.
- **The one package is pinned** (28): `requirements.txt` names one exact version with the SHA-256 of every file, and pip refuses anything else. A version that is installed already and fits is still fine, so `start.bat` needs no internet.
- **On GitHub** (19, 28): Python 3.14 is tested as well; the fingerprint audit counts now (it was only for information); a style check; once a week a run against the newest browsers; a security check of the code; releases with checksum and a signed
  statement of origin. All actions in current versions, named by commit.

### Fixed

- `setup_portable_chromium.py --help` downloaded 200 MB and installed an engine: it did not know the word and did what it does without one. An unknown option is refused now.
- `tools/capture_to_preset.py` printed the screen of a scaled display ("125 %") in the wrong size: it looked for the scale in the wrong place.
- About twenty small slips the style checks found (48): values nobody used, imports nobody needed.

### Tests

- New: `test_client` (with real browsers, Playwright and Puppeteer), `test_style` (ruff, every script can be read, every name one part of the server takes from another exists), `test_capture`, `test_hindi`; the command line of the engine script in
  `test_engine_install`; `look_and_keys_check` clicks through the dashboard in Hindi, looks for English left behind, saves a profile, and compares what was stored.

## Wave 5, round 6, part 5 - a password for single profiles (29 Dec 2026)

No. 21 of the improvement list. No. 36 was looked into and left out.

### New

- **A password for a profile** (the three dots at it). Everything its browser stored is encrypted while it is closed: for a PC that others use too, and for a laptop that gets lost. Opening asks for the password; several profiles with the same
  one need one question. Closing takes about a second for every 60 MB. After a crash or a power cut the next start of GhostCore encrypts what was left open. A forgotten password cannot be replaced: then the data of the profile is lost.
- For scripts: `POST /api/profiles/password`, and `password` in the launch call.

### Left out, with the reason

- **UDP through SOCKS5, for calls (36).** Chromium cannot do that. The way around it, a relay inside GhostCore, would show websites a relay address no ordinary Chrome has, and many proxies do not carry UDP.

### Tests

- New: `test_vault` (every step interrupted, every kind of damage, real browsers, GhostCore killed while such a profile is open), also run on Windows Python with Windows' own encryption, and `profile_password_check` in a real dashboard.

## Wave 5, round 6, part 4 - looking like an ordinary browser (29 Dec 2026)

No. 13, 14, 16 and 17 of the improvement list. No. 12 and 15 were looked into and left out, see below.

### New

- **Canvas and sound, for each profile**: its own noise (as before), or this PC's own picture and sound without any (editor, step Hardware). Without noise a website finds nothing changed, but profiles set like this look alike to it.
- **Memory:** the service workers of websites you have closed no longer stay until the profile is closed. After a visit to eight such websites, 5 page processes were left in our test instead of 13.
- **The noise also covers WebGL 2 pictures that are read into a buffer of the graphics card.** They were this PC's own there, so a page could compare both ways of reading.

### Fixed

- **A service worker showed this PC's time zone** once the tab it was first used in had been closed. Now the settings are given to it again.
- **The first lines of a service worker** read this PC's own core count in most starts of the browser when the worker was installed already. The settings now always come first.
- **A page could wait for ever** after its tab had crashed, when the website has a service worker: it was held at its next start and nobody let it go.
- **Pages without https** (`http://`) go through a proxy like those of a Chrome without one: the connection stays open for the next request, and the header lines stand where Chrome writes them. Until now every request asked to close the connection.
  A website that did not follow that got the next request as it was meant for GhostCore, with the login of GhostCore's own bridge in it. That login is good for nothing outside this PC, but it names GhostCore.

### Left out, with the reason

- **Keyboard layout (12).** Every key you press tells a website which keyboard you have. Another answer to the question for the layout would contradict that.
- **Fonts for each profile (15).** Measured: a font hidden with the means a browser has is still found by another way, and the hidden ones are listed in every page. That is a clearer sign than the same fonts in all profiles of a PC.
- Two rare ways to read pixels stay as they are, see the README ("Measured results and honest limits").

### Tests

- New: `test_supervisor_workers` (a real browser: started again, tab closed, process gone, website closed), `test_canvas_choice`; `test_proxy_bridge` compares every byte a website gets with and without a proxy, with a real browser too.
  `test_supervisor_service_worker` and `test_canvas_rules` have new parts, the check of a profile has four more questions, and the audit now insists on the first line of a service worker.

## Wave 5, round 6, part 3 - extensions, cookies, windows, lists, timetable, dark look (29 Dec 2026)

No. 25, 38, 39, 40, 41, 43 and 46 of the improvement list.

### New

- **Extensions once for many profiles**, by the address of the page in the Chrome Web Store, or from a folder, `.crx` or `.zip`. Before one is added you read what it may do; whatever is serious (all websites, cookies, the proxy, other extensions)
  is marked. The signature of a file from the store is checked, and the extension keeps the id it has there. "Newer version?" asks the store; a version that wants more than before needs your yes.
- **Cookies per website.** The window shows which websites have cookies and how many. Export or delete those of the ones you tick. An import adds, replaces the cookies of the websites in the file, or replaces everything; the older ones only
  go when the new ones are in.
- **"Show window"** at every open profile, and **"Arrange the open windows..."**: side by side, one behind the other, forward, or into the taskbar.
- **Profiles from a list**: CSV, Excel, JSON, and the files of AdsPower. Each column shows an example and what it is taken for, and you can change that. A row whose proxy cannot be used makes no profile, so nothing goes out from your own address
  by mistake.
- **Timetable**: opens and closes profiles by the clock, single ones or a whole group, on the days you choose, if you like some minutes later each day.
- **Dark look**, or as Windows is set (Settings, "Look and keys").
- **Keys**: `Ctrl+K` finds profiles and commands; `/`, `N`, `T`, `A`, `L`, `W`, `1` to `3` and `?` work when you are not typing. None of them stops or deletes anything.

### Fixed

- The count in the cookie window was the one of the last import. Now it is what is really there.
- The copy of the browser for profiles without a proxy (kill switch) is compared anew each time. Python remembers such a comparison by size and date, and a file that changed twice within one tick of the clock counted as the same. Found by the test
  run on GitHub.
- Some small texts had too little contrast (light green, orange and grey). They are a little darker.

### Tests

- New: `test_extension_library` (signed files, changed ones, a store that sends something else, a real browser with the same extension in two profiles), `test_cookie_websites` (a real browser), `test_import_table`, `test_import_row`,
  `test_timetable`, `test_window_layout` (real windows on Windows); in a real dashboard `extensions_check`, `cookies_check`, `import_list_check`, `timetable_check`, and `look_and_keys_check`, which measures the contrast of every text on every page
  in both looks.

## Wave 5, round 6, parts 1 and 2 - safekeeping, proxies, scripts (29 Dec 2026)

Round 6 takes the rest of the improvement list, without the single .exe, in six parts. In these two: no. 20, 22, 23, 27, 29, 32, 33, 34, 35, 42, 50 and 51.

### New

- **Recycle bin.** A deleted profile waits there for 30 days with everything it had, cookies and logins included. "Undo" appears right after deleting; later the three dots at the top, "Recycle bin...". "Erase for good" takes a profile out of
  the backup copies of the list too.
- **A password for the dashboard**, and a lock (Settings, "Password and lock"). Asked for after a start of GhostCore and when nobody has used the dashboard for a while. Before a proxy password, cookies, a whole profile or an encrypted backup
  is given out, it is asked for again. Open profiles and scripts run on.
- **Automatic backup** (Settings). An encrypted copy of all settings in a folder you choose, whenever something changed: one file a day, the newest 14. Every file is read back and opened before it counts.
- **Proxy passwords stay in GhostCore.** The dashboard runs in your everyday browser, beside its extensions, and does not get them any more: it shows "Saved, not shown", and "Show" fetches the one you ask for.
- **"A newer GhostCore is in the folder"**: after an update the dashboard says that the running one is older, with a button that starts it again.
- **Proxies: label, group, sorting, "Edit".** A change can be passed on to the profiles that use the proxy.
- **New address.** Save the link your seller gave you for this with the proxy; one click opens it and waits until the proxy comes out somewhere else.
- **"Use another proxy..."** at a profile whose proxy does not answer: working ones no profile uses, the same country first.
- **Encrypted only** for proxies of the type HTTPS: with TLS and a valid certificate, or not at all.
- **Leave out pictures, video, advertising** in a profile or a template, to save paid traffic. The browser itself does it. Off by default, because a website can notice it.
- **Tokens for scripts** with limited rights (Settings, "Access for scripts"): start and stop profiles, with or without an automation port. Each can be taken back alone.

### Different from before

- "Delete" does not ask whether to erase the browser data any more: it goes into the recycle bin, unless you tick "Erase it for good now". For scripts: `POST /api/profiles/delete` and a list saved without a profile put it into the bin;
  `erase: true` erases.
- The user name of a proxy is sealed for your Windows account, as its password was before. A list from another PC therefore asks for the logins again. Take a backup file with a password, or "Take to another PC", to move them.
- Answers to the dashboard's session carry stand-ins (`gckept:...`) instead of proxy passwords. Scripts that send the text of `ghostcore.token` get them as before.
- `Referrer-Policy` is `same-origin` now.

### Fixed

- **The lock page never took the token in a real browser.** It is shown when the dashboard is opened without its icon or `start.bat`. With `Referrer-Policy: no-referrer` a browser sends its form with `Origin: null`, and that was refused as
  foreign. Tests that did not use a browser could not see it.

### Tests

- New: `test_recycle_bin`, `test_dashboard_lock`, `test_auto_backup`, `test_stand_in`, `test_newer`, `test_proxy_extras` (also with a proxy whose certificate is wrong), `test_data_saver` (a real browser that must not ask for a picture),
  `test_script_access`; in a real dashboard `safekeeping_check.py` and `proxy_pool_check.py`.
- The encryption of the backup files was also run on Windows Python with Windows' own library, and files made on one side were opened on the other.

## Wave 5, after round 5 - windows that open in the background (29 Dec 2026)

Found by the user: "Check this profile" ended with "did not finish the test page" every time, while its window lay behind the dashboard.

### Fixed

- **The check works behind other windows.** Windows puts the window of a program nobody works with behind the others. Chromium stops drawing in a window that is completely covered and tells its page that it is hidden; the test page then waited
  for a picture that never came. It does not need a visible window any more, and during a check (only there) a covered window counts as visible.
- **"Launch" shows the window of the profile.** It could open behind the dashboard, with nothing but a blinking button in the taskbar. Now it is laid over the other windows. The keyboard stays where it was, so click into it before you type.
  Scripts are not affected; they can ask for it with `front: true`.
- When a test page does not come to its end, the message says where it stopped, and whether its window was hidden.

### Tests

- A test page that nobody can see comes to its end (real browser); a whole check while another program's window covers the screen, with and without a proxy; two real windows on Windows, of which the lower one is laid on top.

## Wave 5, round 5 - throw-away profiles, templates, whose address it is, Chrome's voices (29 Dec 2026)

No. 11, 26, 31 and 37 of the improvement list.

### New

- **Throw-away profiles.** "Throw-away profile..." (the three dots at the top) makes a random PC and opens it. When its browser is closed, GhostCore erases the profile with everything in it: cookies, logins, history, cache, its entry in the
  list, its counters, and its place in the backup copies of the list. It does not matter who closes it, or whether GhostCore was running at that moment. "Keep this profile" in its menu makes it an ordinary one.
- **Templates for new profiles** (the three dots at the top, "Templates..."). Kind of machine, a free proxy (of a certain country, if you like), start page, languages, WebRTC mode, extensions, group, cache, throw-away: typed once, used in
  the editor, in "Create many" and for throw-away profiles. "Make a template of it..." at a profile takes over what that one has. Every profile still becomes a PC of its own. Templates are part of the backup file.
- **Whose address does a proxy come out at?** A test of a proxy, the Proxies page and the summary of a profile say whether the address belongs to a hosting company, an internet provider, a company, a school or an authority, and its name.
  Websites look that up, and many are stricter with addresses of hosting companies. The address watch says so when an address of an internet provider has become one of a hosting company. "Check this profile" lists a hosting address under
  "Chosen by you". No new request is made for it: the service that is asked for the place says it in the same answer.
- **The voices for reading aloud are those of Chrome.** An ordinary Chrome on Windows offers 19 network voices of Google besides the ones of Windows; the portable engine has only the latter. That told a website that this
  is not Google's own Chrome, and it showed the English voices of this PC in a German profile. GhostCore's extension adds the 19, and the Windows voices of the profile's language where this PC has others. They are the browser's own voice objects; what is read
  with them is spoken by a voice of this PC, and nothing is sent to Google.
- "Check this profile" and the probe look at the voices as well (5 more checks, about 140 in all).
- API: `GET /api/templates`, `POST /api/templates/save`, `POST /api/templates/delete`; `network` and `networkKind` in the answers to proxy tests and in `GET /api/activity`; `throwAway` in a profile.

### Different from before

- The first page of a start waits until the browser has the extension's voices, usually less than a tenth of a second. Without that it could see a shorter list than every later page, on a slow PC always.
- A profile that was to have a proxy never goes without one because nobody looked: where a template asks for a free proxy and none is left, "Create many" and the throw-away window refuse, and the editor asks before it saves.
- The extension has two more permissions, `tts` and `ttsEngine`, both only for reading aloud.

### Tests

- New: `test_throw_away` (with a real browser that is closed, killed, or still open when GhostCore ends), `test_templates`, `test_whose_address`, `test_voices` (names, languages, the registry of Windows, speaking, the look of the two replaced
  functions, the first page of a start whose service worker is late), and `templates_and_visits_check.py` in a real dashboard.
- Also on Windows Python with the Windows engine: throw-away profiles that are closed, stopped, open when GhostCore ends, or have a file that another program still reads; the voices of an English and a German profile, from the first page on.
- A test page that refuses a report reads it to its end first, as the dashboard server does since round 4: a busy Windows took the answer away.
- All 999 unit tests, both audits, the eleven checks of the dashboard and the probe (160 of 160) pass; the unit tests also on Windows Python (the ones that need no browser).

## Wave 5, after round 4 - what a very slow Windows machine showed (28 Dec 2026)

The run of round 4 on GitHub was red on both Windows machines, which took two to three times as long as the hour before. That brought out faults that depend on the moment.

### Fixed

- **A plain HTTP proxy that is sold as "HTTPS" could be taken for a real HTTPS proxy on Windows, and then no page loaded.** GhostCore greets such a proxy with TLS first. Windows calls it "reset" or "aborted" when the proxy hangs up on that,
  as it comes, and only the first was understood. Now every kind of hanging up means: plain HTTP. The dashboard still says that the login travels unencrypted to such a proxy.
- A proxy that cannot be reached when a profile starts is asked later what it speaks. Until now it was taken for what it had been called until the next start of the profile, so one with the wrong name did not work when it came back.
- **A request that GhostCore refuses gets its answer on Windows too.** The connection was closed with the body of the request unread; Windows then resets it, and the answer ("log in first") was sometimes never seen.
- Two starts at the same moment on a slow PC: the second one waits longer for the answer of the first, and never takes it for an older GhostCore.

### Tests

- New tests for all three. All unit tests also ran on a Windows Python whose processor was kept busy by other programs.
- On GitHub a failed test is now named on the page of the run (an annotation), where everybody can read it. The log needs a login.

## Wave 5, round 4 - many profiles, related graphics cards, moving a profile, no black window (28 Dec 2026)

No. 5, 8, 9 and 10 of the improvement list.

### New

- **Groups, notes and "last used".** A profile can be in a group and have a note (in the editor, or "Group and note" in its menu; "Group" for several at once; "Create many" puts all new ones into one). The list can show one group alone, and
  sorts by last use, name or group, with a heading for each group whose box selects it. The search looks into groups and notes. The choice stays for the next time.
- **Random profiles use only graphics cards that are related to the real one.** A profile gives the card another name; its limits, functions and pictures stay those of the real card. Within one family (the same maker and generation) they are
  the same, so that only the speed differs. The switch is on the Settings page, on from the start. In the editor the related cards stand first, and a line says what a website could notice about any other. "Check this profile" lists an
  unrelated card under "Chosen by you".
- 10 more graphics cards and 46 more machines, most of them of AMD's RDNA 2 family (Radeon RX 6000, the graphics inside Ryzen 6000 and 7000): 79 cards and 169 machines now.
- **Take a whole profile to another PC.** One encrypted file with settings, proxy login, cookies, website data, history, bookmarks and extensions with their data. If the browser is open, its cookies are read before it is closed, so logins that
  end with the browser come along. On the other PC GhostCore shows what is in the file before it adds anything, and says what had to change because that PC is another machine.
- **No black window any more.** GhostCore runs without one; its icon beside the clock opens the dashboard, shows and stops open profiles, starts one of the last used, and ends GhostCore. Closing the black window by accident used to cut the
  proxy connection of every open profile. `start.bat --window` brings it back.
- "Exit GhostCore" on the Settings page.
- API: `POST /api/profiles/pack`, `/api/profiles/unpack/start`, `/part`, `/finish`, `/stop`, `/api/system/exit`; `used` in `GET /api/activity`; the setting `strictGpu`.

### Different from before

- A new profile in the editor starts as another random machine every time. It used to be the same one, so profiles made by hand had the same hardware unless somebody changed it.
- A machine of the list fits this PC when it is *also* sold with this PC's memory, not only when the list names exactly that size. On a PC with 12 threads and 32 GB nothing used to fit, and random profiles were cut to size from far bigger
  machines.
- The Radeon RX 570 and 580 are called "Radeon RX 580 Series" now, without "AMD" in front, as their drivers do. Profiles with the old name get the right one.
- A fresh installation no longer puts its two first profiles into groups.
- The plain backup file says that your notes can be read in it.
- Cookies that are exported and imported again keep whether they came from an https page, their port and their priority.
- News in the list appear although a drop-down list has the focus; only an open one is waited for.
- Erasing what a browser stored also removes files whose path is longer than 260 characters. Websites with long names make such files, and Windows did not find them under their ordinary path.
- Tests that are run in the GhostCore folder no longer write into `activity.json` (traffic, addresses, last use): only a GhostCore that really runs does.
- An older GhostCore that is still open with profiles is not a successful start any more: the window that `start.bat` opened stays and says what to do. Two starts at the same moment no longer end in an error message.

### Tests

- The first run on GitHub's Windows machines since wave 4 had two red tests out of 757, both faults of the tests: one gave Node a script of 35,000 characters on the command line (Windows takes 32,766), the other looked at the traffic
  counter before anything had been counted.
- New: `test_groups_and_use`, `test_card_family` (server and dashboard have to choose the same cards on seven kinds of PC), `test_profile_move` (a real profile moves between two installations with cookies, local storage, a database and an
  extension; forged files cannot leave their folder, fill the disk or bring in what no profile holds), `test_tray`; `groups_and_notes_check.py` and `move_profile_check.py` in a real dashboard. `profile_editor_check.py` knows the families.
- All 923 unit tests, both audits, the ten checks of the dashboard and the probe (157 of 157) pass; the unit tests also on Windows Python (826 of them, the others need a browser).
- Also run on Windows Python (3.12 and 3.14) with the Windows engine: a profile was packed on one Windows and brought into a second one, and the icon, its menu, the start without a window, a second start and the end.

## Wave 5, after round 3 - what the first checks on a real PC found (28 Dec 2026)

"Check this profile" on a PC with an AMD Radeon: everything fine but four canvas checks. A canvas keeps half-transparent colours multiplied by their transparency, and somebody has to divide them again for a page. In Chromium 158 on Windows
that is the processor for small blocks and for a canvas that was read twice, and the graphics card for the rest. A Radeon cuts the result to a 16-bit number before it rounds, so 127.6 is 127 there and 128 for the processor. GhostCore only knew that
exact halves can come out differently, so a few of the pixels it changes were read one step off (2 bytes on a small canvas, 48 on a large one).

### Fixed

- **`getImageData` and a decoded `toDataURL` differed in a few half-transparent pixels on a real graphics card.** A changed pixel never gets a colour and a transparency any more that a card and the processor could divide differently (all of the
  6,600 pairs are known, not only the exact halves).
- **`toDataURL` of a canvas with half-transparent pixels wrote the whole picture into its copy**, and on a card not every colour came back as it was. Only the changed pixels are drawn into the copy now. The numbers inside the PNG file are the ones
  `getImageData` gives, wherever they are in the untouched browser.
- A picture that was read, written back and read again could change in a few pixels where several half-transparent colours meet. The noise is now decided by pixels alone that it never changes itself.
- In see-through text about one changed pixel in fifteen had a colour that the renderer would not have made with its transparency. Now it is none in the tests: where the pixels around do not tell the colour for certain, a pixel is left
  alone.

### Different from before

- "Check this profile" and the mismatch probe know how a card may round, compare with the untouched browser instead of with zero, and look at one picture more: many see-through colours, and the numbers inside the files of `toDataURL` and `toBlob`.
- The test pages that GhostCore shows its own browser windows are on a port that no other program on Windows can share.

### Tests

- New: `test_it_makes_no_difference_who_divides` sends 400 pictures through a processor, a Radeon and cards that lean to either side, and the browser tests of the canvas play a Radeon as well. With the page script of round 3 both fail the way
  that PC did.
- All 851 unit tests, both audits, the eight checks of the dashboard and the probe (157 of 157) pass; the canvas tests and the probe also in a Chromium whose canvases are on a graphics card (one made of software), with both of its drawing
  libraries. The new rule was tried on the Radeon of that PC, too, and afterwards the whole check passed there: 139 of 139 in 32 seconds.
- The files of the project go through the secret scan in the tests. An invented login in a test of round 3 would have stopped the commit.

## Wave 5, round 3 - check a profile, copy a report (28 Dec 2026)

No. 3 and no. 44 of the improvement list.

### New

- **"Check this profile"** (the three dots at a profile, or its summary). GhostCore opens the profile once and compares it with this PC's own browser: about 130 checks, 145 for a profile with a proxy, in nine groups and plain words. What is
  wrong stands first, with what to do about it; "Chosen by you" names what a website can notice because the profile is set up that way. It takes about half a minute. The profile starts in an empty folder: its cookies, logins and tabs are not
  touched, and it may be open meanwhile. No website is opened. What is wrong is looked at a second time before it is called wrong.
- A profile **with a proxy** talks to a stand-in inside GhostCore during the check. It sees what would have reached the proxy, while the browser's own log and Windows' list of connections show whether anything went another way. The real
  proxy is asked where it comes out, as at every start.
- **"Copy a report"** (in the window of a check, and on the Settings page): versions, this PC, the settings, the last check and the last warnings, for whoever helps you. Proxy logins, addresses, names of profiles, codes, the name of the
  Windows user are replaced by words in `[ ]`. The text is shown first; nothing is sent.
- API: `POST` and `GET /api/profiles/check`, `POST /api/profiles/check/stop`, `GET /api/system/report`.

### Different from before

- The page, the judge and the code of the mismatch probe belong to the program now (`check_page/`, `check_rules.py`, `profile_check.py`); the parts of the leak audit that play a proxy are in `check_proxy.py`. `run_probe.py` and
  `leak_audit/run.py` are called as before. The probe no longer needs a home folder of its own.
- New checks in both: the position a website gets, dates and numbers in the profile's first language, and on Windows, too, a look at the connections of the browser while it runs (it was there on Linux only).
- "Not claiming a touch device" was wrong on PCs with a touch screen. Mouse and touch are compared with the untouched browser instead.
- A part of the system that never answers (a sound driver that hangs, for example) no longer holds up the whole test page.
- The browser engine is not replaced while a profile is checked.
- Tests that are run in the GhostCore folder no longer write into `ghostcore.log`: only a GhostCore that really runs does.

### Tests

- New: `test_profile_check` (its last part opens real browsers: a profile without and one with a proxy have to pass, nothing may stay behind, and the profile's own proxy must not see a page), `test_check_proxy`, `test_report`,
  `check_window_check.py`. The whole check was also run on Windows Python with the Windows engine: 133 of 133 without a proxy, 144 of 144 with an HTTP and with a SOCKS5 proxy.

## Wave 5, round 2 - no open DevTools port, a kill switch, websites kept away from this PC (28 Dec 2026)

Three points of the improvement list that are about security (no. 4, 1 and 24). Two of the faults below were found while the new parts were tested; both are older than wave 4.

### New

- **No open port.** GhostCore talked to every browser over a DevTools port, and any program on this PC could use that port to read the cookies of an open profile. Now the two talk over a pipe that nobody else has (`cdp_pipe.py`). The window stays
  open when GhostCore ends, and the next GhostCore gets the line back.
- **If you drive profiles with Playwright or Puppeteer:** tick "Automation port" in the profile (Basics), or send `"automation": true` with `POST /api/profiles/launch`. Without that, `port` and `wsEndpoint` in the answer are `null` now. There is an
  example in the README. The exported `.bat` file opens a port only for a profile that has the automation port switched on.
- **Kill switch** (Settings page). A rule in the Windows Firewall that allows GhostCore's browser nothing but this PC itself, so a profile with a proxy reaches the internet through GhostCore's bridge or not at all, whatever a new browser version, an
  extension or a fault might try. Windows asks for administrator rights when it is switched. GhostCore looks at the rule before every start of a profile with a proxy, tries it out with a real connection, and says so when it is missing, has no effect or
  the firewall is switched off. Profiles without a proxy start from a copy of the browser program that the rule does not name.
- **Private addresses.** When the proxy runs on this PC or in your network, websites could use it to reach your router and other devices. Such addresses are refused now, with a page that says why. A switch in the profile (Network) allows them, for example for a
  tunnel to an office.

### Fixed

- **Websites in a profile with a proxy could contact programs on this PC without a question.** Chromium asks before a page from the internet may talk to `127.0.0.1`. All pages of such a profile come from GhostCore's local bridge, so Chromium took them for local pages and did not
  ask. A test page reached a test server on the same PC five times out of five; an ordinary Chromium not once. Now it behaves exactly like the ordinary one.
- **A website could make this PC look up a name** in a profile with a proxy, with the address of a call server (WebRTC, `turn:name?transport=tcp`). The owner of the name then saw your own internet provider's name server. The name goes to the proxy now, and calls
  through such a server still work.
- `test_fingerprint.py` opened its test pages with the address already in the tab, so a page could be quicker than its settings. The tabs open empty now and get their address when they are ready. `--anyway` starts a profile where the dashboard would ask first;
  `--port` is gone.
- Restoring a backup never switches on an automation port or private addresses by itself.

### Different from before

- While GhostCore is closed, open windows load nothing new, also those without a proxy: new tabs wait for their settings. They go on as soon as GhostCore runs again.
- GhostCore "as administrator" cannot use the private line. It opens a port, as before, and says so at the profile. Start it normally.

### Tests

- `tests/leak_audit/run.py` reads the browser's own network log (is this PC asked for a name?), has a program on this PC wait for a website, tries private addresses, and at the end looks at a browser without the two new switches, to be sure it would notice: 60 checks.
  `--quick` is a short form with one window; the mismatch probe runs it, so the probe now also shows what of a profile reaches a proxy on your own PC.
- New: `test_private_line`, `test_kill_switch`, `test_local_addresses`. The start, the restart and the tests of the private line were also run on Windows Python with the Windows engine. The firewall itself can only be seen at work on a real Windows PC: Settings, "Test it now".

## Wave 5, round 1 - traffic counter, address watch, kept cache, engine notice (27 Dec 2026)

The first four points of the improvement list, and two faults that the probe on a real PC and the new tests brought to light.

### New

- **Traffic counter.** Every byte between this PC and a proxy is counted, per profile and per proxy, this month and in all; tests and lookups through a proxy count too. The numbers stand next to each profile and on the
  Proxies page, where each proxy can be set to zero (for a new month of a plan). Compared with what a proxy really received and sent, the count is exact to the byte.
- **Address watch.** At every start GhostCore compares where the profile comes out with the last time and says so when it is another country, or another address of a proxy that used to keep one. A rotating proxy is mentioned
  once, not at every start. Two profiles at one address both say so. If you switch it on, a start in another country waits for your yes ("Start anyway").
- **The browser cache is kept between starts** (at most 256 MB per profile), as in an ordinary Chrome: pages load faster and use less paid traffic. A switch in the profile's Basics empties it at every start, as before.
- **Notice about a newer browser engine**, with one click to update. Open profiles are closed first, after a question; the old engine stays for "go back". It says so when GhostCore was not tested with that series yet.
- **Settings page** for these switches. Two new private files, `activity.json` and `settings.json`, both in `.gitignore` and refused by the secret scan.
- Notes about a profile stand on a line of their own under it, in full.

### Fixed

- **From its second start on, a profile with a proxy was slower than on the first, and automation could not open pages.** The browser stores an extension's service worker at the first start and kept using it, with the bridge
  password of that first start. So the extension never reported in: the first page waited three seconds for it, and a tab opened by a script (Playwright's `newPage`) did not load at all. Its code was the one of the first start as
  well, whatever a newer GhostCore had brought. Every start now gives the extension a new version number and its worker a new file name. This fault is older than wave 4.
- **Canvas on a real graphics card.** A canvas keeps the colour of half-transparent pixels multiplied by their transparency. Turning it back gives an exact half for some pairs of colour and transparency, and there the graphics card and
  the processor go different ways. The noise could create such a pixel, so `getImageData` and a decoded `toDataURL` differed in a few bytes (29 on a Radeon). It now leaves these pixels alone. A test plays the graphics card; the result was
  checked on the real one. A canvas of 16-bit numbers keeps its precision when it is exported.
- The probe compares with what the untouched browser does on the same PC, and starts a profile twice.

## Wave 4 - the whole code read, 100+ faults fixed, security hardened (27 Dec 2026)

Every file was read, the server side a second time after the changes. A fault was first proven with a small script or test, then fixed, then the test was kept. What you notice as a user:

- **Links that open a new tab load at once.** In Chromium 158 a page behind `target="_blank"` stayed empty for up to 50 seconds in every profile (see "DevTools supervisor").
- **The dashboard opens by itself, already unlocked.** Old bookmarks with `?gc_token=...` no longer work, on purpose. Start GhostCore again whenever you need the dashboard; a second start does not disturb the first.
- **Every profile's canvas and audio signature changes once** with this update (the noise works differently now). Incognito windows are switched off inside profiles.
- Problems are said in the dashboard, at the profile or proxy they belong to, instead of only in the log.

### Data that could be lost or end up in the wrong place

- An empty or cut-off save request wrote an empty list over all profiles (or proxies). Requests are now checked completely first; a bad one changes nothing.
- Two tabs (or a tab and a launch) overwrote each other's changes: the dashboard always sent its whole list. It now sends what changed (`/api/profiles/update`, `/api/proxies/update`), and a whole-list save is refused when the list
  was changed elsewhere (`baseRevision`).
- After a damaged `profiles.json` the backup was used once, and the second read showed the two starter profiles. The backup is now written back. A file that antivirus or OneDrive holds for a moment is no longer treated as damaged.
  New: one copy a day of both files, two weeks, in `backups/`.
- Typed text in the editor vanished when any profile started or stopped (the page was redrawn); "Cancel" kept some edits; a rename was lost when the save took long; a failed save said nothing. The editor works on a copy now, and the page and the
  open window are drawn separately.
- In the restore dialog "Cancel" meant "replace everything". It is now a window with three choices and a real Cancel. A backup without passwords does not wipe out the ones stored here.
- Deleting a profile left its browser open and its cookies, logins and history on the disk. It is closed first; erasing the data is a choice; "Left-over browser data" finds folders of profiles deleted earlier. A profile deleted at the moment it
  starts leaves no window behind.
- The `.bat` / command line of a renamed profile opened an empty new profile; names with characters outside Latin-1 made the download fail.

### Going out from the wrong address, or as the wrong profile

- "Proxy on" with an empty address started the browser directly, from the PC's own address. So did a bridge that could not be started. Such a profile is not started any more, and the dashboard says why.
- Exporting cookies of a stopped profile started a hidden browser without a proxy: with "continue where you left off" it loaded the old pages, with their login cookies, from the PC's own address. That browser now has no network at all.
- Profiles started at the same moment got the same DevTools port, so the settings of one (time zone, location, user agent) went into the other. Ports are reserved now, and the supervisor checks process and browser id before it sends anything.
  The same check ends a supervisor whose browser was closed: before, it took over the next browser on that port.
- One failed place lookup turned a proxy into "UTC, en-US, United States" for as long as GhostCore ran, and wrote that into the profile. What was known before is kept now, and a failure is asked again after two minutes.
- After a restart of GhostCore, browsers that were still open had no proxy connection and no overrides. They are taken over with both.
- `test_fingerprint.py` closed the proxy connection and the protection while its test tabs were still loading. It uses the dashboard's own start code now.
- In an incognito window the browser loads no extension: pages there saw the PC's own graphics card and canvas.
- On pages with a strict content policy, frames without scripts showed the PC's real graphics card and core count.

### DevTools supervisor

- **New tabs.** Chromium 158 opens the page behind a link without opener (every `target="_blank"` link) without a renderer; until it is resumed nothing there answers. The supervisor sent its five settings one by one and waited 10 s for each answer
  before it said go. Everything goes out in one burst now, the go-ahead included: 0.02 s, and the first script of the page sees all values. A tab that another program opens with an address in it now has them too.
- A supervisor whose connection broke gave up for good when the browser did not answer within 2 s. It keeps trying while the browser lives.
- It did not work at all on PCs with a system proxy (Windows Settings, VPN clients): Python sends requests to `127.0.0.1` through it. Local connections never use a proxy now.

### Page script (`ghostcore_extension/inject.js`), rewritten: half as many lines, eight times faster per frame

- **Replaced functions could be recognised.** `Function.prototype.toString` was patched to hide them, but Chromium prints the real source of a function in some error messages (`Reflect.construct(String, [], fn)`, `class X extends fn`, `structuredClone(fn)`),
  and the patch itself could be found from another frame. The engine now prints `[native code]` by itself, everywhere, and nothing is patched for that. A test compares every function of about 30 interfaces with an untouched browser.
- **Canvas.** Drawing a canvas onto another one, or through an `ImageBitmap`, gave the PC's own picture, the same in all profiles; so did a canvas whose id contained "captcha". Reading, writing back and reading again gave changing pictures. The noise is now the last bit
  of some pixels on soft edges, decided by position only: the same for every way of reading, in frames and workers, and stable when written back. Flat colours, rectangles, photos and pixels the page wrote are exact.
- Removed, because each could be noticed or broke pages: a fake `navigator.connection` (plain object, other values than the headers), a fake keyboard map, "always visible" tabs (chat sites marked messages as read in the background), hidden entries in the performance
  list (a site's own `config.js` vanished), changed `isPointInPath`, changed silence in the audio analyser.
- "New fingerprint" now also changes audio and battery state.

### Address bar and extension

- `http://` pages under many country endings (`.kr`, `.pt`, `.tr`, `.mx`, `.id`, `.be` ...) were sent to DuckDuckGo instead of being opened, and a page that failed to load was sent there with its complete address. Only typed words are searched now, with Google, as in Chrome.
- The extension asks for three permissions instead of eight; its window shows the profile's real settings instead of guesses.

### Security

- **Login.** The access token was the dashboard's cookie (cookies on `localhost` go to every program that runs a web server on this PC), stood in the address (history, sync) and, for blocked requests, in the log. Now: a code that works once, a signed session of a week,
  a form on the lock page, and a filter in front of the log. Tokens from before are replaced once.
- The server listens on `::1` as well: "localhost" means that address first, and another program there would have received the login. Both ports, and the bridge's, are exclusive on Windows.
- With `GHOSTCORE_ALLOW_LAN=1` the Host / Origin checks were switched off. They stay on.
- The engine installer accepted an address inside the version field. Only version numbers and tags are taken; the address is built here.
- Command lines and `.bat` files: a profile from somebody else's backup could carry commands in its user agent or name, a browser switch in its start page, or the network path of an extension (Windows sends the account's password hash there). All are cleaned or refused.
- Extension archives have size limits; GhostCore's own environment variables are not passed to the browser; requests that stop half-way are ended after 15 s; the server does not tell its Python version.
- Starting GhostCore ended any Python program that used port 3000, or the GhostCore that was already running, with the proxy connections of its open browsers. A running one is now simply opened.
- `tools/secret_scan.py` looked at the file on the disk instead of what was staged, skipped names with accents, `.env` and files without an ending. It also finds `host:port:user:password`, access tokens and private keys now, and the backups.
- The lookup services saw "GhostCore/1.0"; they see an ordinary browser.

### Proxies

- **A test that tests.** A wrong password and a dead proxy were both "online". The test now logs in, opens a connection through the proxy, and shows the real type, the address websites see and the reason when it fails.
- SOCKS4 and HTTPS proxies work (they were offered, but not supported); logins without a password work; passwords may contain `:` and `@`; IPv6 addresses are understood; the export keeps type and login so that it can be imported again.
- The bridge lost the first bytes when a server speaks first, ended a download when the upload side closed, and stayed open after its browser was closed.
- The background check contacted every proxy from this PC every 30 seconds, day and night. Now every 5 minutes, only while a dashboard is open (`GHOSTCORE_PROXY_CHECK_SECONDS`).
- Languages for 71 countries instead of 14.

### Browser engine and start files

- A new engine was unpacked over the old one, also while browsers were open: leftovers of five versions, or a half-replaced engine. It is unpacked beside it, takes its place in one step, and the old one stays: "Go back to the previous engine". Refused while profiles run.
- A version that does not exist installed the newest one instead. The built-in list (used without GitHub) is current and has checksums.
- `start.bat` took the Microsoft Store placeholder for Python, ran `pip` at every start (which needs the internet), and offered a Python version without security updates. The three `.bat` files share `tools/find_python.bat` now, and have Windows line endings.
- `websockets` has an upper bound (`<18`), so a new major version cannot arrive untested.

### Dashboard

- "Run" shows *starting* and then what really happened, with the reason when it fails. Notes appear at profiles whose protection is incomplete.
- "Anonymity Audit (100% PASS)" was a fixed text. It is a summary of what the profile claims now, with what a website could notice.
- Assign a proxy to several profiles at once; a question before anything is deleted or replaced; short messages instead of browser pop-ups; keyboard and screen-reader fixes; background animations stop when nobody looks and respect "reduce motion".

### Tests

- New: `test_server_api`, `test_launch_and_restart`, `test_engine_install`, `test_bridge_upstreams`, `test_proxy_line`, `test_store`, `test_real_extension`, `test_native_look`, `test_canvas_rules`, `test_supervisor_new_tabs`, `test_start_files`, `dashboard_safety_check`.
  Suite: 661 tests with a browser, 0 failed, 5 skipped (535 before); also without a browser on Python 3.10 and 3.12.
- Mismatch probe: 18 new checks (known pixels stay exact, functions look native from every side, a link opens a new tab at once). Fingerprint audit 67 of 67 on both profiles, leak audit 47 of 47.
- To confirm on Windows: start GhostCore once with `start.bat`, then `python tests\mismatch_probe\run_probe.py`.

## Wave 3A, fix 23 - native permissions, a location set in the browser itself, and editor controls that do what they say

- **Editor controls that did nothing (found 24 Dec 2026 by reading the code).** Edit profile stored latitude / longitude, "Auto-Match from Proxy IP", "Session Mode" and (with a proxy) the languages, but no launch ever read them. Now:
  - *Match to the proxy automatically* **on** (default): location and languages come from the proxy's exit address at every launch, as the languages and the time zone already did. The fields are shown but closed.
  - **Off**: the typed coordinates and languages are used exactly. The time zone still follows the proxy. Bad input is refused with a message (one coordinate without the other, out of range, not a language code). `0` is a real coordinate.
  - *Session Mode* is gone: GhostCore cannot make a proxy rotate, the provider decides that through the username or port. A line in the editor says so.
  - The label "Realtek Audio & HD Webcam: Active (Spoofed)" was not true (the real device list is left alone on purpose) and now says so. "Auto-Match Proxy by Device OS/Location" only ever picked the first working proxy and is now called "Use first working proxy".
- **Location.** `Emulation.setGeolocationOverride` through the supervisor (`stealth_engine.geolocation_override`, `cdp_supervisor._page_overrides`): the permission prompt, the `GeolocationPosition` object and frames of other sites stay the browser's own.
  A profile with a proxy and no known position answers "position unavailable", so it can no longer hand out this PC's real position. A direct profile that sets nothing is left alone. The old page script (it answered without asking for permission) never ran and is removed.
- **Notification permission** (bot.incolumitas.com, 8 Dec): the stand-ins for `Permissions.query('notifications')`, `Notification.permission` and `requestPermission` in `inject.js` are removed. A page could tell them apart: the answer came before every
  other permission, the object had six own keys, its native getter threw, and plain http pages got `default` where Chrome says `denied` (measured in Chrome 158).
- **`navigator.globalPrivacyControl`** was missing: an ordinary Chrome 158 has it (false, no `Sec-GPC` header), the portable engine has it compiled in but switched off. New launch switch `--enable-features=GlobalPrivacyControlApi`, also in the .bat launcher and the CLI command.
- A direct profile with typed languages (for example `de-DE,de`) now also gets that locale; before, `Intl` and `Date` kept the PC's language.
- Choosing another proxy in the profile list reset the WebRTC mode and called an unknown proxy "Mumbai, India"; cloning from the editor reset WebRTC, and both ways of cloning dropped the extensions. All fixed.
- No file names a Windows account any more (`app.js`, `tests/chromium_modal_check.py`).
- **GitHub test run.** Both Windows jobs failed: `test_no_backend_leaves_plain_text` assumed there is no DPAPI, which is never true on Windows, and Node's UTF-8 output was read in the Windows code page ("·" became "Â·"), which failed `test_random_machines_match`. The informational fingerprint audit failed because CI machines have fewer cores than its test profiles claim; it now
  switches the per-PC limits off for itself and lists the known service-worker start race as a note.
- Tests: `tests/test_native_permissions_and_location.py`, `tests/test_probe_permission_check.py`, `tests/location_editor_check.py` (real dashboard). Probe: 4 new checks, expected 118 passed, 0 failed. Suite: 535 run, 0 failed, 1 skipped.
- To confirm on Windows: `python tests\mismatch_probe\run_probe.py` (that the engine really switches `globalPrivacyControl` on).

## Wave 3A, fix 22 - the order of the request headers: `accept-language` is back in Chrome's own place

- Found 8 Dec 2026 with https://tls.peet.ws/api/all, once from a profile and once from an untouched browser of the same engine (Chromium 158.0.8127.88): the TLS fingerprint (JA4, PeetPrint) and the HTTP/2 fingerprint (the "Akamai" string)
  were identical, and so were all the request headers except one thing: `accept-language` stood right after `user-agent` in the profile and last in the untouched browser. HTTP header order is part of what bot managers look at (JA4H
  hashes it) and an ordinary Chrome sends one fixed order, so this was the only network-level difference left between a profile and the browser it is built on.
- Cause: the DevTools call that sets the identity (`Emulation.setUserAgentOverride`, `Network.setUserAgentOverride` for workers) carried `acceptLanguage`. When it does, Chrome writes that header at the place of the user agent. Measured in the cloud
  with Chrome for Testing 158 and the real supervisor attached: a page load put it at position 8 of 14, a request the page makes at 6 of 13, a request a worker makes at 4 of 10 (untouched: last, 14 / 13 / 10). Without `acceptLanguage` in the
  call the header stays last. Other ways tried and rejected: `--accept-lang` keeps the place but Chrome appends more languages (`de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7` for a `de-DE,de` request),
  `Emulation.setLocaleOverride` does not touch the header, `Network.setExtraHTTPHeaders` puts it at position 8.
- Change: the profile's language list goes into the browser's OWN language setting before it starts (`intl.accept_languages` in the profile's `Default\Preferences`, what a person sets in chrome://settings/languages), and the DevTools override
  no longer carries `acceptLanguage`. Chrome then builds the header itself, in its own place, in the exact format of an ordinary Chrome (`de-DE,de;q=0.9`), and `navigator.languages` says the same in pages and workers. Measured in the cloud
  with the supervisor attached, for `de-DE`, the default `en-US` and `en-IN,en,hi,en-US`: header last in the page load, in a request of the page and in a worker; header text and `navigator.languages` equal to the profile's list.
  - `stealth_engine.py`: `plain_language_list(accept_language, locale)` (the one place the list is worked out; `build_ua_override_params` gives the same text as before), `apply_accept_languages(prefs, accept_language, locale)` (writes
    `intl.accept_languages`; False when the list holds something that is not a plain language tag, e.g. the unresolved locale `auto`, or when switched off), `build_cdp_settings(..., languages_in_prefs=False)` (True: the override has no
    `acceptLanguage`), and `launch_stealth_profile` writes the setting together with the other Preferences on EVERY launch (a profile whose language changed does not keep the old list) and only then drops `acceptLanguage` from the override.
    `GHOSTCORE_ACCEPT_LANG_PREF=0` switches the whole change off (the override carries the languages again, as in fix 21).
  - `profile_rules.py`: `accept_language_header(languages)` (Chrome's format: first language bare, then `q=0.9`, `0.8` ... never below `0.1`) and `valid_language_list(languages)`.
  - Not changed: `config.js`'s `acceptLanguage` and `navigator.languages` in `inject.js`, the worker shim, the language lists of proxy profiles (`server.py`), the `--lang` switch, `Emulation.setLocaleOverride`, anything outside these.
- Probe (`tests/mismatch_probe/check.py`): 8 new checks - the Accept-Language header is exactly the profile's list in Chrome's own format; the request headers of a page request, a worker request, a second page request and a service-worker request
  come in the untouched browser's order (compared by name; a header only one side sends is not an order difference, the client-hint set has its own check); and the worker, second page and service-worker requests carry the same Accept-Language
  as the first. The echo already listed the headers in the order the server received them (a JSON object keeps its key order; `tests` pin this). Expected on the Windows PC: 114 passed, 0 failed (106 before).
- Tests: `tests/test_header_order.py` (new, 40 tests: the header derivation, the plain list, what goes into the Preferences, which launches leave the override alone - with the real `launch_stealth_profile` and a stubbed browser start - and
  12 real-browser tests: untouched Chromium vs the old way vs the fix, in a page and in a worker, with and without the DevTools supervisor) and `tests/test_probe_header_order_check.py` (new, 10 tests: the judge with made-up reports, and the
  probe server keeps the request order). On the code of fix 21 the new tests fail (errors where the functions do not exist; the old-way tests document the position the header used to take). They skip without Playwright / a Chromium; set
  `GHOSTCORE_TEST_CHROMIUM` to the engine's `chrome.exe` to run them on Windows. Unit suite: 519 tests run, 0 failed, 1 skipped (469 run before).
- Known limits: the DevTools layer is still the one that sets the user agent and the client hints, so a page request carries `user-agent` and `sec-ch-ua*` in the places the untouched browser puts them (verified equal in the cloud, to be
  confirmed by the probe on the PC); a profile whose language list holds a non-standard entry, or a launch with `GHOSTCORE_ACCEPT_LANG_PREF=0`, still gets the old position; whether the Windows engine (ungoogled-chromium) honours the
  Preferences setting exactly like Chrome for Testing is what `run_probe.py` and the real-browser tests show on the PC (a failed check "Accept-Language header is the profile's language list in Chrome's own format" means: set `GHOSTCORE_ACCEPT_LANG_PREF=0` and send the report).
  Header order is one signal among many: IP reputation, behaviour and the page script are outside this change.

## Wave 3A, fix 21 - the battery: the browser's own BatteryManager, and a state that fits the claimed machine

- Found 8 Dec 2026 on BrowserLeaks (JavaScript page) in a profile that claimed an AMD Radeon RX 5500 XT (a desktop card): the profile reported a discharging battery (level 0.92, `dischargingTime` exactly 14400) and a comparison with an
  untouched Chrome 158 showed the object itself was wrong. No scanner flagged it (BrowserScan 90 % with only the known time-zone line, Pixelscan consistent), so this is a realism fix, not a scanner fix.
- What was wrong (`ghostcore_extension/inject.js`, section 10): `navigator.getBattery` was replaced by a function that resolved a plain object.
  1. It was not a BatteryManager: `b instanceof BatteryManager` false, constructor `Object`, 11 own keys (a real one has none; its four getters live on `BatteryManager.prototype`).
  2. Every discharging profile said `dischargingTime` 14400 (4 h), whatever the level; a charging one said `chargingTime` 1200. On Windows Chrome has no charging time (Infinity, or 0 when the battery is full) and the time left is the
     system's estimate (an ordinary Chrome of the user at 19 % printed 49.2 min).
  3. A profile that claims a desktop GPU still had a battery: 49 of the 73 presets that fit the user's PC are desktop-class, so about 2 of 3 random profiles were desktops with a discharging battery. A desktop reports what Chrome prints
     without a battery: level 1, charging, chargingTime 0, dischargingTime Infinity (measured: this is also what an untouched Chrome 158 prints on a machine without a battery).
- Change: `getBattery()` is the browser's own function again and answers the browser's own object. Only the four state getters on `BatteryManager.prototype` (`level`, `charging`, `chargingTime`, `dischargingTime`) are replaced, with
  native-looking getters (`function get level() { [native code] }`, same names, lengths and flags; `normalizeApi` wraps them with the browser's "Illegal invocation" brand check like the Navigator getters). The state follows the machine class:
  - desktop-class claim (or a GPU the catalog does not know): level 1, charging, 0, Infinity;
  - laptop-class claim, one steady state per profile (seeded by the profile id): 35 % on AC and full (the same four values), 20 % on AC and charging (level 12 - 96 %, chargingTime Infinity, dischargingTime Infinity), 45 % on battery
    (level 12 - 96 %, whole percent; chargingTime Infinity; `dischargingTime` = level x 3.5 - 9.0 h x 0.92 - 1.08, whole seconds, different in every profile). The shares are an assumption, not a measurement.
  `stealth_engine.py` gets `machine_class(vendor, renderer)` ('laptop' when the catalog kind of the claimed GPU starts with `laptop`, else 'desktop') and writes it into each profile's `config.js` as `machineClass`; a config without it means no battery.
- Probe (`tests/mismatch_probe/probe.js`, `check.py`): reads the battery in the page and adds 3 checks - "navigator.getBattery() answers the browser's own BatteryManager (same shape as untouched: instanceof, no own keys, native getters)",
  "the battery state is one Chrome on Windows can print", and "a desktop-class GPU claim reports no battery" (a laptop-class claim: "reports a battery state that fits its level") - plus an INFO line with the profile's and the untouched browser's values.
  The probe profile claims an RTX 4070 (desktop), so the Windows run goes from 103 to 106 checks.
- Tests: `tests/test_battery.py` (new, 30 tests: source guards, `machine_class` for every catalog GPU and for unknown or failing lookups, `config.js` carries the class, 15 real-browser tests against an untouched Chromium 158 - instanceof, no own keys,
  native getter text in the page and in a fresh frame, the browser's "Illegal invocation", event-handler properties, same state in a frame, the desktop state, 160 laptop profiles all in states Windows can print with all three states present,
  time left fits the level and does not repeat, a profile keeps its state - and 7 probe-judging tests). On the code of fix 20, 11 of the 18 real-browser and source-guard tests fail. Unit suite 469 passed, 1 skipped (439 before).
- Known limits: the browser still delivers its own battery events (`levelchange`, `chargingchange`, ...) when this PC's real battery changes, which a page that listens for minutes could notice on a desktop-class profile (a real desktop has none);
  the state does not drift over time (a real laptop's level falls while it runs); the shares of the three laptop states are an assumption. Not changed: any other API, the GPU claims, the dashboard.

## Wave 3A, fix 20 - random profiles: 1920x1200 is rare again, and a random profile is never this PC's own machine

- Why (1): the randomizer drew a 1920x1200 screen in 18.7 % of the profiles on a 12-thread / 16 GB / 1080p PC. That is a 16:10 panel: 2.97 % of Windows primary displays in Valve's Steam Hardware Survey of October 2026
  (2.2 - 2.7 % in the months before; gamer-skewed, laptops with 16:10 screens are a little more common outside it). Every hardware class lists 1920x1200 and three laptop presets own it, so it came out about six times too often.
- Change (1): `RARE_PANEL_PICK_WEIGHT` in `profile_rules.py` gets `(1920, 1200): 1` (a normal screen of the class is 20, an ultrawide 1 or 9). The laptop presets that own 1920x1200 still draw it as their own screen.
  Exact odds on that PC, before -> after: 1920x1200 18.7 % -> 4.2 %; 1920x1080 56.1 % -> 66.5 %; 2560x1440 18.6 % -> 21.7 % (Steam: 21.8 %); 3840x2160 2.9 % -> 3.3 %; 3440x1440 2.0 % -> 2.3 %; 2560x1600 1.4 % -> 1.6 %;
  2560x1080 0.5 % -> 0.6 %. Note: most of what 1920x1200 gave up went to 1920x1080, which is now above the survey's 50 % (the presets' own screens carry weight 80); not changed here.
  The editor still offers every screen of the class, and a profile made by hand can have any of them.
- Why (2): a random profile that claims this PC's own graphics card with this PC's own thread count and memory is the machine of the browser the user opens every day. On the user's PC (Ryzen 5 6600H, Radeon 680M, 12 threads,
  16 GB) exactly one of the 74 presets that fit is that machine (`ultra-r5-6600h`); it was drawn 1.3 % of the time (529 of 40000 random profiles).
- Change (2): `profile_rules.py` gets `host_gpu(host)` (the catalog GPU of the real WebGL strings in `host_snapshot.json`, None when unknown) and `is_this_machine(preset, host)` (same GPU, same threads, same memory);
  `pick_preset` draws among the other presets (the whole list only when nothing else fits). `src/data/profileRules.js` has the same two functions (`hostGpu`, `isThisMachine`) and the same rule in `pickPreset`, so the dashboard's
  Randomize / Quick random behave like the server. 0 of 40000 random profiles on the user's host snapshot are that machine now. A profile made by hand can still be it. A PC whose snapshot has no GPU is unchanged.
  `src/data/deviceCatalog.js` is regenerated (`python tools/build_catalog.py`; it carries the new weight).
- Tests: `tests/test_not_this_machine.py` (new, 12 tests: the real strings of the user's PC map to the catalog's 680M, unknown cards and missing GPU data are unknown, exactly one preset is this machine, a pick never returns it
  on that PC but can on a PC without GPU data, 3000 random profiles, the category filter, the "only this machine fits" fallback, a profile made by hand, and the dashboard (node) makes the same choices as the server)
  and `tests/test_panel_odds.py` (2 new tests: exact odds and 30000 drawn profiles for 1920x1200; 2 assertions changed) and `tests/test_hardware_pool.py` (2 assertions: the PC's own machine is now drawn 0 times, was "under 2 %";
  the 4K bound 5 % -> 7 %, because the exact odds are 5.0 % since fix 20 and Steam's own figure is 5.05 %). On the code of fix 19, 17 of the new and changed checks fail. Unit suite 439 passed, 1 skipped.
- Not changed: how a profile launches or looks to a website, the GPU claims themselves (random profiles still claim any GPU that fits the PC's threads, memory and screen), the editor, the probe.

## Wave 3A, fix 19 - a profile's service worker starts at once (it started about 8 s late, so CreepJS fell back to a shared worker)

- Found: the official CreepJS, run in an ordinary Chrome and in profile A on the same PC, showed `ServiceWorkerGlobalScope` in 1.0 - 1.4 s in the ordinary Chrome and `SharedWorkerGlobalScope` in 4.1 s in the profile.
  CreepJS asks a service worker first and gives up after 4 s; a site doing the same sees a Chrome whose service workers do not answer. Everything else in the two runs was identical (time zone, Intl, headless, resistance hashes).
- Cause (reproduced in the cloud with the real CreepJS and Chrome for Testing 158, same version as the engine): Chromium 158 holds a service worker at start ("waiting for the debugger"), like a dedicated or shared worker,
  but a held service worker answers NO DevTools command until it is resumed (it has no JavaScript context yet). `cdp_supervisor.py` configured first and resumed afterwards, so its commands hung; the second session
  Chromium opens on the same service worker (browser-level and page-level auto-attach) waited for them up to its 8 s limit, and only that timeout released the resume. The worker therefore started about 8 s late.
  The old probe could not see it: it waited for `serviceWorker.ready` without a limit before its own 4 s timer began.
- Change (`cdp_supervisor.py`, `_on_attached`): a held SERVICE worker is resumed at once and configured right after (shim first, the same burst as before); the second session on it resumes too instead of waiting.
  Dedicated and shared workers, pages and iframes keep their order (configured while held, resumed last), because they do answer while held. The worker shim still lands in the service worker (claimed GPU, `Win32`):
  the unit tests and the CreepJS run check it.
- Measured (cloud, Chrome for Testing 158, three runs each): CreepJS service worker 4043 ms and `SharedWorkerGlobalScope` before; 180 - 300 ms and `ServiceWorkerGlobalScope` after; an untouched Chrome 212 - 245 ms.
  The real `probe.js`: untouched 15 ms, profile with fix 19 18 ms, profile before fix 19 8031 ms.
- Probe: `probe.js` times register -> active -> first answer of a service worker (`serviceStart`), `sw.js` also says its scope, and `check.py` fails a first start that takes 3 s or more and a worker that is not a
  `ServiceWorkerGlobalScope`; the timings are INFO lines with the untouched browser's next to them. Each probe run uses a fresh profile, so every start is a first start.
- Tests: `tests/test_supervisor_service_worker.py` (new, 10 tests: a held service worker is resumed before anything else is asked of it, the shim is applied and checked afterwards, two sessions on one worker do not wait for
  each other, an unheld worker is not resumed, shared / dedicated / page keep their order; on the supervisor of fix 18 five of them fail) and `tests/test_probe_service_worker_check.py` (new, 8 tests). Unit suite 425 passed, 1 skipped.
- Not changed: one harmless line in the supervisor log stays: a worker that shares the page's process cannot take a second locale override ("Another locale override is already in effect"); the process already has the profile's locale
  (the pre-fix supervisor logs the same for shared workers). Everything else in the profile is untouched.

## Wave 3A, fix 18 - every row of the profile list shows the profile's WebRTC mode (the "#Chrome" tag is gone)

- Why: the list printed the stored tags of a profile (`#Randomized #Chrome`, `#Custom #Chrome`). "Chrome" is on every profile and says nothing, because the System column already names the browser,
  while the one setting that decides whether a profile leaks an address or can take a web call, WebRTC, could only be seen by opening Edit.
- Change: each row now ends its chip line with a blue `WebRTC · Engine default`, `WebRTC · Public IP only` or `WebRTC · Disable WebRTC`, the same words as the WebRTC box in Edit profile, read from the saved value the same way
  the editor reads it (an old "Proxy IP" or no value is "Engine default"). Hovering the chip says what the mode does and, for a profile that uses a proxy, that UDP which would skip the proxy is blocked whatever is chosen.
  The stored "Chrome" tag is no longer printed in the list (the data is not touched; a search for "chrome" still finds every profile through the browser name).
- Search: the search box and "select all" now share one rule (`gcProfileMatches` in `app.js`) that also matches the WebRTC words, so "webrtc", "public ip", "disable" or "engine default" narrow the list. Before, the two copies of the rule had to be kept in step by hand.
- Tests: `tests/test_profile_list_webrtc.py` (new, 6 tests; cuts the list helpers out of `app.js` and runs them in node with the real `profileRules.js`: modes, words equal to the editor's options, tags, hover text, search),
  and `tests/webrtc_editor_check.py` now also looks at the real list (chips and hover text for six profiles, no `#Chrome`, the search words, the chip after saving a changed choice). Unit suite 407 passed, 1 skipped;
  `webrtc_editor_check.py`, `dashboard_buttons_check.py` and `profile_editor_check.py` all held against Chrome for Testing 158 (cloud).
- Unchanged: how profiles launch, the stored data, the editor, the probe.

## Wave 3A, fix 17 - "Disable WebRTC" removes the whole WebRTC API (names included), and the probe checks it in the page, in every frame and in workers

- Why: the Windows run of fix 16 (2026-12-07 16:29) passed `run_probe.py --webrtc Disabled` with 99 / 0, but the check only read `typeof RTCPeerConnection`. Measured here (Chrome 158, the real `inject.js`, page and a fresh iframe):
  fix 16's mode set `RTCPeerConnection` and `webkitRTCPeerConnection` to `undefined`, but `'RTCPeerConnection' in window` stayed true and `RTCSessionDescription`, `RTCIceCandidate`, `RTCDataChannel`, `RTCRtpSender`
  (24 names in a page, 5 in a worker) stayed functions. A browser that really has no WebRTC has none of those names, so a page could tell that WebRTC had been switched off afterwards.
- Change: in mode `Disabled`, `inject.js` section 14 deletes every global whose name starts with `RTC` or `webkitRTC` from the page (found by pattern, so the list follows the browser's own), and the worker shim
  (`stealth_engine.build_worker_shim(..., rtc_off=True)`, used both with the DevTools supervisor and for the extension's fallback copy) does the same in dedicated, shared and service workers. Measured: 0 names in the page, in an iframe
  and in a worker; `Engine` and `Public IP only` keep 24 / 24 / 5, exactly an untouched Chrome. The launch policy `disable_non_proxied_udp` for this mode is unchanged (no candidate can leak through a frame the script missed).
- Probe: the page records how many `RTC*` / `webkitRTC*` names every context holds (page, the five frame kinds, the popup, the four worker kinds) and whether `'RTCPeerConnection' in window`.
  In `--webrtc Disabled` it wants the names gone (not only the values), none left in any context, and the window to miss exactly the untouched browser's WebRTC family and nothing else.
  In the other modes one new check wants every context to hold the same WebRTC names as the untouched browser's. Check counts: default 101, `--webrtc Disabled` 100, `--webrtc Chrome --stun` 102.
- Unchanged: Engine default, Public IP only, proxied launches, the dashboard.

## Wave 3A, fix 16 - the WebRTC mode "Like normal Chrome" becomes "Public IP only": the PC's LAN address is no longer shown (the engine cannot hide it behind an mDNS name)

- Why: the Windows run of fix 15 (2026-12-07 01:05) showed that `--enable-features=WebRtcHideLocalIpsWithMdns` changes nothing on the portable engine (enabled and disabled both gave the raw LAN address in the host candidate),
  and `run_probe.py --webrtc Chrome` failed its new check ("the local address is hidden behind an mDNS name"). Cause: ungoogled-chromium is built with `enable_mdns=false` (its `flags.gn`), so the mDNS name an ordinary Chrome
  shows in place of the LAN address does not exist in this engine and no launch switch brings it back.
- Measured on the Windows engine (`webrtc_flags.py`): `--webrtc-ip-handling-policy=default` gives a host candidate with the raw private address plus the public one; `default_public_interface_only` gives no host candidate
  and, with STUN, the public (server-reflexive) one only. Web calls connect through the public address.
- Change: a direct profile in mode `Chrome` (stored value unchanged, so saved profiles keep working; the dashboard label is now "Public IP only", it was "Like normal Chrome") is started with
  `--webrtc-ip-handling-policy=default_public_interface_only`. Fix 15's `--enable-features` switch is removed again. Engine default, Disable WebRTC and every proxied launch are unchanged.
  The dashboard hint says what the mode does and that a normal Chrome would show a hidden `.local` name there.
- Probe: in `--webrtc Chrome` mode `check.py` now wants "no raw local address in a host candidate" (a hidden or absent host candidate passes); `run_probe.py --stun` (new, off by default) asks Google's public STUN server once
  and then also wants a public (server-reflexive) candidate. Without `--stun` an INFO line says the public address was not looked at. The default mode still has the same 100 checks.
- `webrtc_flags.py`: fix 15's two mDNS runs are dropped (they showed no effect); the verdict now says what `default` shows of the LAN address and whether "Public IP only" works on the engine.
- Tests: 387 passed, 1 skipped. The editor check follows the new label.

## Wave 3A, fix 15 - "Like normal Chrome" no longer shows this PC's LAN address: the mDNS name of an ordinary Chrome is switched on

- Why: the Windows run of fix 14 (`webrtc_flags.py`, 2026-12-07) showed that the portable engine, started with `--webrtc-ip-handling-policy=default`, gathers one host candidate and one public candidate, as an
  ordinary Chrome does, but its host candidate held the raw private (LAN) address of the PC (kind `host/ipv4-private`). An ordinary Chrome puts an mDNS name ("xxxx.local") there, so "Like normal Chrome" differed
  from a real Chrome and handed a page the PC's LAN address. Chrome 158 in the cloud showed the name for the same switch.
- Measured in Chrome 158 (cloud): the Chromium feature `WebRtcHideLocalIpsWithMdns` decides it. With `--disable-features=WebRtcHideLocalIpsWithMdns` the page sees the raw address, with
  `--enable-features=WebRtcHideLocalIpsWithMdns` the name, also next to GhostCore's own `--disable-features=IsolateSandboxedIframes`; a disable wins over an enable. Not measured here: whether the Windows engine honours it
  (it is the engine that shows the raw address; the cloud Chrome cannot tell). `webrtc_flags.py` measures it on the PC.
- Change: a direct profile in mode `Chrome` ("Like normal Chrome") is started with `--webrtc-ip-handling-policy=default --enable-features=WebRtcHideLocalIpsWithMdns`
  (`profile_rules.webrtc_args`, mirrored by `webrtcArgs` in `src/data/profileRules.js`; used by the launch in `stealth_engine.py`, the launcher .bat written by `server.py` and the dashboard's CLI command).
  Engine default, Disable WebRTC and every proxied launch are unchanged (no feature switch). Chrome keeps only the LAST `--enable-features` of a command line: nothing else in GhostCore may pass one (a test checks that).
- `tests/mismatch_probe/webrtc_flags.py`: two more runs, the policy `default` with `--enable-features=` and (control) with `--disable-features=WebRtcHideLocalIpsWithMdns`, and a reading of them: mDNS name / no host
  candidate (also hidden) / still a raw address (then the policy `default_public_interface_only`, public address only, is the way to hide it).
- Probe: `probe.js` records the KIND of every ICE candidate (never the address); `check.py`, in `--webrtc Chrome` mode, fails when a host candidate holds a raw address ("the local address is hidden behind an mDNS name").
  The default mode (`Engine`) still has the same 100 checks.
- Tests: 388 passed, 1 skipped (+16). Real-browser dashboard check extended with the CLI command's feature switch.

## Wave 3A, fix 14 - WebRTC modes: "Engine default", "Like normal Chrome", "Disable WebRTC"; the leak-guard switch is now one Chrome honours

- Why: the fix 13 probe showed the portable engine gathers no WebRTC candidates (profile 0, untouched engine 0), and a scanner that contacts Google's STUN server showed "STUN Supported: No, 0 candidates"
  where the user's ordinary Chrome found its public address. ungoogled-chromium documents the reason: its default "WebRTC IP handling policy" is "Disable Non-Proxied UDP" (switch `--webrtc-ip-handling-policy`).
  Consequence: web calls (Meet, Discord, Zoom in the browser) cannot connect in a profile, and the browser looks hardened where an ordinary Chrome does not.
- Measured here (Chrome 158.0.8127.88, the same build as the portable engine; `tests/mismatch_probe/webrtc_flags.py`): `--webrtc-ip-handling-policy=disable_non_proxied_udp` and `=default_public_interface_only` gather 0 candidates,
  `=default` gathers the host candidate, and a stored `webrtc.ip_handling_policy` preference does the same; **`--force-webrtc-ip-handling-policy`, the switch GhostCore passed to proxied profiles until now, changes nothing in
  Chrome 158** (it exists for embedders such as Qt WebEngine and the content browser tests). The switch beats a stored preference. Proxied profiles were protected only by the engine's own default; on any other Chromium
  (the probe and CI accept one) they were not.
- The setting (stored as `proxy.webrtc`, it applies to a direct profile as well):
  * `Engine` ("Engine default", the default for new profiles): no switch for a direct profile, the engine keeps its own behaviour (today's behaviour of "Proxy IP");
  * `Chrome` ("Like normal Chrome"): a direct profile is started with `--webrtc-ip-handling-policy=default` and behaves like an ordinary Chrome (host candidates, public address through STUN);
  * `Disabled` ("Disable WebRTC"): `RTCPeerConnection` / `webkitRTCPeerConnection` are removed from the page, and the browser also gets `disable_non_proxied_udp` so a frame the page script missed cannot leak either;
  * a profile with a proxy always gets `--webrtc-ip-handling-policy=disable_non_proxied_udp`, whatever the mode: a real Chrome would reveal this PC's own public address through STUN around the proxy.
  Profiles saved before: "Proxy IP" (and a missing or unknown value) means `Engine` (nothing changes for them); it becomes `Engine` in the file on the next save. "Disabled" stays "Disabled".
- One rule, three places: `profile_rules.webrtc_mode / webrtc_policy / webrtc_flag` (the server's launcher .bat and the real launch in `stealth_engine.py`) and the same three functions in `src/data/profileRules.js`
  (the dashboard's CLI command); the config file the page reads carries the canonical mode.
- Removed: the "Proxy IP (Spoofed)" block in `inject.js` section 14 (it never ran, see fix 13); only "Disabled" acts in the page. The dashboard label "WebRTC Leak Guard / Proxy IP (Spoofed)" became "WebRTC" with the three choices and a line that says what each does.
- The probe follows the mode: `run_probe.py --webrtc Engine|Chrome|Disabled` (default Engine, so the 100 checks are unchanged). "Chrome" wants candidates (and says which switch to look at when there are none), "Disabled" wants both
  constructors gone and does not ask to construct one. `probe.js` no longer throws when WebRTC is off.
- New: `tests/mismatch_probe/webrtc_flags.py` starts the UNTOUCHED engine (no GhostCore) as it comes, with each policy value, with the old switch and with the stored preference, and prints how many candidates of which kind a page would
  see (never an address). Its verdict says whether "Like normal Chrome" works on that engine. Run it once on the PC after installing: `python tests\mismatch_probe\webrtc_flags.py` (one request to Google's public STUN server; `--no-stun` skips it).
- Tests: `tests/test_webrtc_modes.py` (22: the rules, JavaScript = Python, the real launch arguments for every mode with and without a proxy, the config file, the launcher .bat written by the real server, inject.js in a real Chrome),
  `tests/test_webrtc_flags_script.py` (10), `tests/test_probe_webrtc_checks.py` (+5, mode-aware), `tests/webrtc_editor_check.py` (real-browser check of the dropdown, saving and the CLI command; run by hand). Full suite 372 passed, 1 skipped.
- Not changed: WebRTC in the `Engine` mode is exactly as before. Whether the Windows engine follows `--webrtc-ip-handling-policy=default` (it is upstream Chromium code and the documented ungoogled setting, so it should) is what the first
  `webrtc_flags.py` run on the PC shows; if it does not, the stored preference works in the same Chrome and GhostCore can write it into the profile instead.

## Wave 3A, fix 13 - the probe compares WebRTC and the `window` names with the untouched engine (diagnostic only, no behaviour change)

- Found by running a scanner (a "Browser Fingerprint Checker", the creepjs.org look-alike) in a profile and in the user's ordinary Chrome (2026-12-06, same Chrome 158, same network):
  identical hashes for 12 collectors (text metrics, math, SVG, CSS, MIME types, service worker, fonts, console errors, HTML element, lies detection ...), the same single "lie"
  ("WebGL vendor mismatch between masked and unmasked", a quirk of that checker: masked and unmasked vendor differ in every Chrome) and the same odd "Languages: en-US, en-US, en"
  line (the checker prepends the primary language). Two real differences: (1) the profile gathered no ICE candidates ("STUN Supported: No", 0 candidates, finished in 0.4 s) where the
  ordinary Chrome found its public address; (2) the profile's `window` had 1240 names against 1236.
- Neither can be blamed on GhostCore or on the engine from the scanner alone, because the ordinary Chrome is a branded build and the profile runs the portable Chromium. The probe runs the untouched
  engine and the profile on the same PC, so it can say which it is. New checks (the probe has 100 checks, 97 + 3):
  * `RTCPeerConnection` can be constructed and still prints [native code];
  * WebRTC gathers ICE candidates when the untouched engine does (host candidates only, no STUN server is contacted; an engine that gathers none is not blamed on the profile);
  * `window` holds the same names as the untouched engine (the failure text lists what was added or is missing).
  One INFO line shows the candidate counts and types of both.
- Finding, not changed here: the "Proxy IP" WebRTC block in `inject.js` (section 14) has never run. It declares `const WebRTCProxy = function ...` and later assigns `WebRTCProxy = makeNative(...)`;
  that throws "TypeError: Assignment to constant variable." inside a try / catch that swallows it, so `window.RTCPeerConnection` stays the browser's own. (Reproduced here by loading the real
  inject.js in Chrome 158 and reading the swallowed error.) Consequences: WebRTC in a profile is the engine's own behaviour; for a proxied launch the leak protection is the launch flag
  `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`, not that block; for a direct launch nothing is changed. The block only removed private-address candidates, which Chrome already hides
  behind .local names. Whether to delete it or to make it work is a product decision (the dashboard calls the mode "Proxy IP (Spoofed)"). Only "Disabled" does something (RTCPeerConnection undefined).
- Not a GhostCore difference: the ordinary Chrome listed 22 speech voices (3 Microsoft + 19 Google remote voices), the profile 3. The portable engine has no Google voices (known limit, unchanged);
  the probe already shows the voices of both browsers.
- Tests: `tests/test_probe_webrtc_checks.py` (8 tests, the judging code with made-up reports: identical reports pass; a profile without candidates fails when the engine has them; both without
  candidates passes; a throwing constructor fails; a non-native constructor fails; an added or missing window name fails; a missing section fails instead of passing).

## Wave 3A, fix 12 - Pixelscan's mandatory "canvas noise" test passes (hard-edged flat colours are no longer noised)

- Found on Pixelscan (2026-12-06): with the engine version fixed (fix 11) the Browser card still turned red and the verdict stayed "inconsistent". Pixelscan's page code
  (`CoreTestsService.canvasNoiseOn2d`, a mandatory test of its browser-integrity card) draws 14 solid colours as 5x5 blocks on a 70x5 canvas, sends the canvas through `toDataURL`,
  loads it as an image, draws that on a second canvas and reads every block back: one pixel that is not the drawn colour fails the test.
- Cause: GhostCore added its canvas noise to every picture with 8 or more different colours (the rule that keeps near-empty canvases exact). That picture has 14 colours and no
  anti-aliasing, so it was noised in every profile and the test failed. The untouched browser passes it.
- Fix (`ghostcore_extension/inject.js` `isRichPixels(d, w)`, copied into the worker shim in `stealth_engine.py` as `rich(d, w)`): a picture is noised only when it has 8 colours AND
  at least 8 pixels that differ from BOTH neighbours on a row or a column (anti-aliased text, curves, gradients - the content whose rendering really differs between machines).
  Flat fills, QR codes, colour blocks and hard-edged stripes stay exactly as drawn. The 2D read paths (getImageData, toDataURL, toBlob, OffscreenCanvas) and WebGL readPixels use the
  same rule, in the page and in workers.
- Still noised: text, gradients, arcs (a text + gradient + arc picture still gives a different hash from the real machine and from other profiles).
- Probe: new check "hard-edged colour blocks come back exact through toDataURL (Pixelscan's canvas noise test)" - it fails on the old rule (68 wrong pixels) and passes now. The
  probe has 97 checks.
- Tests: `tests/test_flat_block_canvas.py` (7 tests): the rule on flat / blocks / checker / stripes (exact) and gradients / discs (noised); the worker copy gives the page's answer on
  12 pictures; the rule is used in every read path; Pixelscan's test step by step in a browser for the plain browser and four profiles (every block exact, two runs identical,
  `toDataURL` still prints as native); a text picture still differs from the real machine and between profiles. `tests/test_noise_seeds.py` follows the new function signature.

## Wave 3A, fix 11 - the installed engine's version is read correctly (every profile claimed "Chrome 256")

- Found on Pixelscan (2026-12-06, right after the engine was updated to Chromium 158.0.8127.88): the card said "Chrome 256.0.0.0 on Windows" and "Your Browser Fingerprint is inconsistent".
- Cause: `stealth_engine._read_pe_product_version` finds the version in `chrome.exe` by searching for the four bytes `BD 04 EF FE` (the signature of a VS_FIXEDFILEINFO block) and took the
  first place where numbers behind them looked like a version. chrome.exe 158 carries the same four bytes in its own code (the constant 0x00010000FEEF04BD of a version-resource check,
  about 1 MB before the real resource); the bytes behind it read as 256.47404.40680.0 (256 is between the accepted 60 and 400, the third number is above 0). chrome.exe 152 had no such
  place, so nothing showed before. Every profile's user agent, brand list, `Sec-CH-UA` headers and the dashboard's engine label follow that value, so all of them said 256.
- Fix: a block only counts when it is preceded by its key `VS_VERSION_INFO` (UTF-16) and its structure version is 0x00010000, as in every real resource. On your chrome.exe it now reads
  158.0.8127.88 (the code constant is skipped).
- Why the probe did not notice: it expects the version it reads with the same function, so a wrong reading was "expected". New probe check: the Chrome version in the profile's user agent
  equals the one of the untouched browser (read from the running browser, not from the file). The probe now has 96 checks.
- Tests: `tests/test_version_detect.py` uses a real resource layout and the 72 real bytes around the code constant; two new tests fail on the old reader (a code constant ahead of
  the real block is skipped; a file with only the code constant gives no version), one documents why the key check exists.

## Wave 3A, fix 10 - CreepJS: a page script can no longer tell which functions GhostCore replaced

- What was tested: CreepJS (open source, github.com/abrahamjuliot/creepjs) run in a real Chrome 158 with and without a profile. The untouched browser has 0 "lies"; a profile had
  212 and CreepJS's "stealth" rating said 40 %. Three causes, all fixed in `ghostcore_extension/inject.js`:
  1. **Cross-realm toString (206 of the 212).** CreepJS makes an empty iframe and takes the browser's own `Function.prototype.toString` from it, then prints every function it
     tests with that one. GhostCore's script runs its own copy in every frame, but a function made in the page is foreign to the copy in the fresh frame, whose `toString` printed the
     wrapper's real source code instead of `function getImageData() { [native code] }`. Every replaced function failed "failed toString". Now each copy recognises the other copies'
     functions by their source text (all copies are the same script) and prints them as native. No Proxy is used (CreepJS catches a Proxy on `Function.prototype.toString`
     through its error-type / stack / recursion tests; that route was tried and rejected).
  2. **Plugins ("invalid mimetype").** The stand-in plugin objects had enumerable `name` / `filename` / `description` / `length` / methods, so `Object.values(plugin)` held strings
     instead of MimeType objects. The browser's own plugin list (Chrome's five PDF viewers, two MIME types) is now left alone; the stand-ins are only used by an engine that reports
     none, and have the shape of real objects (only the numbered MIME entries are enumerable).
  3. **Audio ("sample noise detected").** (a) `AudioBuffer.copyToChannel` wrote the page's own samples and the next `getChannelData` then added noise to them; samples the page wrote
     itself now read back exactly. (b) The noise landed on sample 0..99 of a rendered signal, which is exactly zero in the browser's own output; exact zeros now stay zeros.
- Result in the same CreepJS run: 212 lies -> 4 (stealth rating 40 % -> 20 %). The 4 left (`Screen failed matchMedia`, `Navigator.platform` and `hardwareConcurrency` "does not match
  worker scope", "Windows platform and Linux user agent do not match") and `hasBadWebGL` only appear in the test setup used here, which has no DevTools-level overrides and no
  worker shim; in GhostCore those values are set by the CDP supervisor (screen metrics, user agent, cores) and the worker shim, which this setup cannot run.
- Pixelscan was read the same way (its page code is public, its verdict is computed on its server): all 61 values its bot check collects were collected in an untouched and a patched
  browser; the only differences are the identity values a profile is meant to change (screen, cores, GPU, canvas, audio).
- Probe (`tests/mismatch_probe`): four new checks - a fresh frame prints every replaced function like the untouched browser, every plugin holds MimeType objects and the MIME types equal
  the untouched browser's, the silent start of a rendered audio signal stays zero, samples the page wrote itself read back exactly.
- Tests: new `tests/test_creepjs_tells.py` (16 tests: source guards, cross-realm printing of 14 replaced functions in two profiles, toString errors, plugins (browser's own list and the
  stand-ins), audio; 11 of them fail on the old script). 316 unit tests pass in all.
- Restart the profile windows after installing (the page script changed): close them and open them again from GhostCore. Nothing else has to be restarted.

## Wave 3A, fix 9 - Randomize gives ultrawide screens as rarely as real PCs have them

- What you saw: 3 of 8 quick random profiles in a row had an ultrawide screen (2560x1080, 2560x1080, 3440x1440). On a 12-thread / 16 GB / 1080p PC like yours the
  randomizer gave 2560x1080 in 8.0 % and 3440x1440 in 3.6 % of the draws (11.6 % together); 3 or more ultrawides in 8 profiles happened about once in 18 batches.
- Real figures: Valve's Steam Hardware Survey of August 2026 lists 2560x1080 at 0.67 % and 3440x1440 at 3.12 % of Windows primary displays, and that is an audience of gamers, who
  own more ultrawides than other people. 2560x1080 was about twelve times too common; 3440x1440 was about right for a gamer but too common for an ordinary PC.
- Now: the randomizer draws the screen with weights (`PANEL_PICK_WEIGHT` 20 for a normal screen, `OWN_PANEL_PICK_WEIGHT` 80 for the preset's own screen as before, four times as likely,
  `RARE_PANEL_PICK_WEIGHT` 1 for 2560x1080 and 9 for 3440x1440). On your PC (200 000 draws): 1920x1080 55.9 %, 1920x1200 18.8 %, 2560x1440 18.6 %, 3840x2160 2.9 %,
  3440x1440 2.0 %, 2560x1600 1.4 %, 2560x1080 0.5 %. Ultrawides are 2.4 % together (was 11.6 %); 3 or more in 8 profiles about once in 1 100 batches (was once in 18).
- Unchanged: the editor still offers every screen of the class (a profile made by hand can have any of them) and the hardware rules (a profile never has more threads or memory
  than this PC, every screen is a real panel at this PC's Windows scale).
- The weights live in `profile_rules.py` and reach the dashboard through the generated `src/data/deviceCatalog.js` (`panelPick`); `src/data/profileRules.js` has the same `panelPool`.
- Tests: new `tests/test_panel_odds.py` (8 tests: exact odds on your kind of PC, relative weights, every screen still drawable, hand-made ultrawide still valid, the catalog carries the
  weights, the dashboard's list equals the server's in node; the odds tests fail on the old code). 300 unit tests pass in all.
- Restart GhostCore after installing (Python changed) and press Ctrl+F5 in the GhostCore page (the dashboard files changed). Profiles you already have are not changed.

## Wave 3A, fix 8 - the canvas noise reads the same through every canvas function (BrowserScan "Canvas Tampering")

- What you saw: BrowserScan listed "Canvas Tampering -5 %" for GhostCore profiles. At 14:07 it did not; it appeared after fix 5 had removed the old size exemptions.
- What that line is: three canvas checks of BrowserScan merged into one (read from its own code, 2026-12-05). It draws one 240x60 text picture on a canvas element and on an
  OffscreenCanvas and compares what getImageData, toDataURL, toBlob and convertToBlob give back for it. Pictures that read differently through different functions look
  "artificially modified". An untouched browser passes; GhostCore's noise did not, for two reasons:
  1. The noise changed the colours of semi-transparent pixels (the soft edges of text). A canvas stores pixels premultiplied by their alpha, so such a change is rounded when
     the picture is written back: getImageData returned one value and the picture decoded from toDataURL another (about 300 pixels of that scene).
  2. In the page script `OffscreenCanvas.convertToBlob` got no noise at all (the context type it looked at is only recorded for canvas elements, never for OffscreenCanvas),
     while the same canvas's getImageData had it.
  Before fix 5 the 240x60 size was exempt from noise, which hid both faults (and gave every profile the machine's own canvas hash for that size).
- Now: the noise changes only fully opaque pixels (exact through premultiplied alpha), in the page script and in the worker shim, and every OffscreenCanvas gets it in
  convertToBlob, once (the browser's own getImageData is used inside, the patched one would have added it twice). Checked here with a port of BrowserScan's rules: NATIVE, OSC, CNT and
  CID all pass with the noise on, and getImageData / toDataURL / toBlob / convertToBlob give identical pixels, in the page and in a worker. The pictures are still different in
  every profile and from the machine's own (BrowserScan's 240x60 text, BrowserLeaks' 220x30, the 122x110 geometry scene). Only solid pixels carry the noise now: a drawing made
  entirely of semi-transparent pixels is no longer altered.
- Not changed: "Different time zones -10 %". That line is BrowserScan comparing the name `Asia/Kolkata` (its IP database) with `Asia/Calcutta` (the name Chrome itself reports for
  India); an untouched browser on this PC gets the same line.
- Tests: new `tests/test_canvas_read_paths.py` (9 tests, they fail on the old code); the mismatch probe has 4 new checks (91 in all, the first run with them is on your PC).
  283 earlier unit tests still pass.
- Restart GhostCore after installing (the worker part is Python) and launch your profiles again; the page script reaches a profile at launch.

## Wave 3A, fix 7 — a much wider pool of real hardware for Randomize (so a random profile is rarely a copy of your own PC)

- Why it was narrow: a website can measure how many threads the PC really has (parallel workers) and gets the real RAM size from a request header, so a profile can
  never claim more threads or more memory than the PC. On a 12-thread / 16 GB PC that left only 21 presets and 15 graphics chips, and every draw claimed exactly
  12 threads and 16 GB. Measured over 200,000 draws on this PC (a Ryzen 6000 laptop with a Radeon 680M): the PC's own graphics chip was drawn 4.7 % of the time,
  and a profile identical to the PC in threads, memory, graphics and screen 2.3 %.
- Now: 30 more graphics chips and 53 more machines, all of them things that were sold or are commonly built and that this PC can claim.
  GeForce GTX 1050 Ti / 1060 / 1650 / 1650 SUPER / 1660 / 1660 Ti, RTX 2060 / 2060 SUPER / 2070 / 2070 SUPER, laptop RTX 3050 Ti / 3060; Radeon RX 570 / 580 / 5500 XT /
  5700 XT / 6500 XT / 6600 / 6600 XT / 6650 XT / 6700 XT / 7600; Arc A380 / A580; the integrated graphics of 2018-2021 laptops (UHD 620, UHD 630, Iris Xe of the 11th
  generation, Radeon Vega of Ryzen 4000 and 5000) and the 11th-generation desktop UHD 730. Presets pair them with the CPUs they were really sold with
  (Core i3-8100 ... i5-12400F, Ryzen 3 3100 ... Ryzen 5 7600, Core i5-11400H, Ryzen 5 5600H ...). 4 and 6 threads are now possible (older and budget PCs still run
  Windows 11), next to 8 and 12.
- Every PCI id was checked against the public PCI-ID listing (pci-ids.ucw.cz, version 2026.12.04); the 39 ids that were already there were checked the same way
  and all match. Names that Chrome prints for several chips (for example "AMD Radeon(TM) Graphics": Ryzen 4000, 5000 and 6000 each have another id) are now
  separate rows with their own id; the old id-less shape of the name still means the first row, so existing profiles are not changed. WebGPU vendor / architecture
  are derived from the id as before (all 30 are in Dawn's table). A few names whose exact spelling follows a pattern and was not seen on a real machine are listed in
  `gpu_strings.UNVERIFIED` (RX 570 / 580 "Series", laptop RTX 3050 Ti / 3060, Arc A380 / A580, UHD 620) - worth one capture on a real PC.
- Believability: cards of a budget class are never paired with a screen bigger than 2560x1440 (the 2060 / 2070 / 5700 XT / 6700 XT class up to 3440x1440); a preset's own
  screen is four times as likely as any other screen of its class (1920x1200 and ultrawide monitors were drawn far too often); three more real panels (1920x1200 and 2560x1080 monitors,
  1920x1200 gaming laptops). Threads and RAM of every preset are values its graphics class comes with; the CPU thread counts are checked against a table of the real ones.
- Result on this PC (same 200,000-draw measurement): fitting presets 21 -> 74, graphics chips drawn 15 -> 44, distinct (threads, RAM, graphics, screen) claims 52 -> 208
  (5.4 -> 7.2 bits), thread counts {12} -> {4: 2.7 %, 6: 6.7 %, 8: 12 %, 12: 78 %}, the PC's own chip 4.7 % -> 1.3 %, an exact copy of the PC 2.3 % -> 1.05 %
  (it would be 0.7 % with uniform screens; the realistic screen weighting keeps it a little higher). RAM stays 16 GB: the request header carries the real size.
- Editor on this PC: 64 graphics cards usable (was 34), 74 presets (was 21), 119 of 123 presets with the "beyond this PC" switch on.
- Tests: new `tests/test_hardware_pool.py` (11 tests: ids equal the listing, CPU thread counts, class consistency, screen limits, odds on a 12-thread / 16 GB laptop, draws always
  believable on three hosts); `tests/test_gpu_strings.py` accepts the shared-name ids; the Python / JavaScript parity test (scripted random draws) holds. 283 unit tests pass.
- Restart GhostCore after installing (Python rules), press Ctrl+F5 in the page. Existing profiles are not touched.

## Wave 3A, fix 6 — BrowserLeaks' canvas now differs per profile; "Quick random profile" is a button on the page

- Real cause of "BrowserLeaks gives the same canvas signature in every profile" (fix 5 below only removed a smaller gap and did not change that page): BrowserLeaks
  draws its canvas (220x30) inside a hidden `<iframe sandbox="allow-same-origin">`, through `iframe.contentDocument.createElement('canvas')`. Scripts are forbidden in a
  frame like that, so the script the browser injects into every frame never ran there: the page drew with the browser's own canvas, which has the same signature in every
  profile and in an untouched Chromium. The same hole showed the machine's real GPU (WebGL renderer) and real core count to any page that asked from such a frame.
- Fix (`ghostcore_extension/inject.js`): when a page reaches a same-origin frame that forbids scripts (`contentWindow`, `contentDocument`, `window.frames[i]`, a frame that
  navigated, a frame nested in another frame) the whole script now runs once inside that frame's window, with the profile's settings. Frames that are not sandboxed that way
  got the script from the browser already and are left alone, so nothing is applied twice. The two getters look native (`[native code]`, same name, length and errors).
- Reproduced before changing anything, in a real browser that behaves like the extension (script injected everywhere except into script-less sandboxed frames): the frame's
  canvas was identical for two profiles and for no GhostCore, and the frame reported the real GPU and core count. After: every route into such a frame gives the page's own
  picture, different per profile and different from an untouched browser, with the claimed GPU and core count.
- New unit tests `tests/test_scriptless_frames.py` (fail on the old script, pass now). The mismatch probe judges it too (`scriptlessFrame`: 3 more checks), so it can be
  checked on the real Windows build.
- Limits: a page that provokes an error inside such a frame sees `eval` in the stack of that frame's functions; a frame that is cross-origin or runs scripts is untouched
  by this (the first never exposes the page's realm, the second gets the browser's own injection).
- "Quick random profile" moved out of the "more actions" menu: it is its own button on the Profiles page, left of "New profile" (order now: Quick random profile, New
  profile, Create many, more actions). Backup and Restore stay in the menu. Same element id, so behaviour is unchanged; `tests/dashboard_buttons_check.py` now checks that it
  is visible, on the same row, left of New profile, and adds exactly one profile; `tests/profile_editor_check.py` clicks it directly.
- Correction to fix 5: the 240x60 / 21x120 size exemption it removed was real but is not what BrowserLeaks hit; fix 5 stays (it is harmless and closes a genuine gap).
- Restart GhostCore after installing, then launch the profiles again: the script reaches a page at launch, so profiles already open keep the old behaviour.

## Wave 3A, fix 5 — canvas noise on every canvas size (BrowserLeaks gave the same signature in every profile)

- Cause: the canvas code skipped canvases of exactly 240x60 and 21x120 pixels (an "integrity canvas" exemption inherited from the first version, with no stated
  reason). 240x60 is the size of BrowserLeaks' canvas test, so that page - and any page drawing at that size - got the plain, un-noised hash: the same in every
  profile and the same as an untouched browser. Every other size already carried the per-profile noise.
- Now no size is exempt (page script `ghostcore_extension/inject.js` and the worker shim in `stealth_engine.py`). Reproduced in a real browser: the classic
  BrowserLeaks-style canvas at 240x60 and 21x120 was identical for two profiles and for no GhostCore at all; after the change all five sizes tried differ
  per profile and from an untouched browser. Flat content (< 8 colours), canvases that drew an image, captcha-named canvases and reads under 64 px are still left as drawn.
- New unit tests `tests/test_canvas_sizes.py` (source guard + real-browser check when Playwright and a Chromium are available; fail on the old code, pass now).
- The mismatch probe judges it too (`a 240x60 / 21x120 / 300x60 canvas carries the noise`), so a size gap can no longer pass unnoticed: 84 checks.
- Restart GhostCore after installing (stealth_engine.py is Python), then launch the profiles again: the script reaches a page at launch.

## Wave 3A, fix 4 — deleted profiles stay deleted; Chromium setup pop-up

**Profiles came back after "delete all" and a restart**
- Cause: an empty `profiles.json` (the saved result of deleting every profile) was treated like a fresh install, so on every load the server put the
  two starter profiles (Ryzen 5 6600H, Core i5-12400) back.
- Now the starter profiles are created only when `profiles.json` does not exist yet (a fresh install) or cannot be read at all and has no backup.
  A saved empty list stays empty, also after restarting with start.bat. New test: `tests/test_server_profiles.py::test_b_deleting_every_profile_keeps_the_list_empty`.

**Chromium Browser Core Setup pop-up**
- "Install Selected Version" looked clickable with nothing picked (when an engine is already installed) and then did nothing. It is now greyed out and says
  "Select a Version First" until a release is picked.
- A series or version search with no result showed three old built-in releases as if they were the result. It now says "No versions found".
- While an install runs, the "Show all versions for a series" / "Enter a specific version string" options and their Fetch buttons are locked too.
- If fetching a series or version fails, the Fetch button comes back instead of staying on "Fetching...".
- New real-browser check: `tests/chromium_modal_check.py` (installed engine and first install; every option, button, progress, finished and failed state; nothing is downloaded).

## Wave 3A, UI update — professional light look, simpler screens, logo and branding kept

Same functions, new look. The dashboard moves from the dark neon theme to a light professional one (navy sidebar, white panels, one blue accent).

**Branding stays visible**
- The real emblem (`assets/logo_emblem.png`) sits at the top of the navy sidebar in a dark tile, with the GhostCore wordmark (light cyan-to-blue
  gradient, readable on navy) and "Anti-Detect Studio" under it. The same emblem is in the Edit Profile header.
- The matrix dot background is kept (blue and slate dots at higher opacity so they show on the light page). The white rabbit is kept: it now has
  a dark outline and shadow so it is visible on white, and its Speed badge is light.
- Nothing in `assets/` is touched by this update.

**Profiles page**
- One toolbar: search and count. A selection bar (Run, Stop, Clone, New fingerprint, Delete, Clear selection) appears only while rows are ticked.
- Row: name, copyable profile ID chip and tags | system (OS, browser, screen, threads, RAM) | proxy chooser | status | Launch or Stop, Edit and a
  "more actions" menu (Cookies, Command line, Virtual sandbox view, Clone, Delete profile). Backup, Restore and Quick random moved into the "more actions" menu
  next to New profile and Create many.
- New: **Clone** in the row menu (same code as the bulk Clone). The **Virtual sandbox view** was only reachable from code before; it is in the row menu now.
- Menus close on Escape, on a click elsewhere, on scroll and on resize; the row menu is drawn above the table so it is never cut off.
- On narrow windows the table scrolls sideways and the action buttons stay in view.

**Proxies page**
- Test all proxies, Import .txt, an **Export** menu (all, working only) and a **Clean up** menu (remove proxies that do not work, delete all).
- One "Add proxies" box: paste lines in any supported format; each line is shown as read (type, address, with login or not, or "Cannot read") and the
  button says how many it will add. The one-by-one form is kept under "Add one proxy by hand"; "Fill the form below from the first line" still works.
- Filters are segmented buttons (status, type). New proxies now show "Not tested yet" instead of a made-up "50 ms working"; Test all fills in the real result.

**Edit Profile dialog**: four tabs (1 Basics, 2 Hardware, 3 Network and location, 4 Extensions). The amber "choices this PC cannot really have" switch is the first
control of tab 1. Hidden tabs stay in the page, so nothing typed is lost when you switch and Save stores every tab.
Cookies, CLI, Create many, the browser installer and the sandbox pop-up keep their content with the new colours; the sandbox pop-up has a labelled Close button.

**Checks**: `tests/dashboard_buttons_check.py` now also covers the menus, clone and delete from the row menu, the selection bar, the four tabs, the
Proxies page, and that the logo, wordmark, matrix canvas and rabbit are on the page (24 button sequences + the shell checks pass). `tests/profile_editor_check.py`
shows all tabs together while it drives every field and opens "Quick random" from the menu. Unit tests: 261 passed. Every element id and button class that the old
page had is still there.

## Wave 3A, fix 3 — buttons that stopped reacting, and the switch comes first in the editor

- **Bug (already in the version before wave 3A): after clicking "CLI" on a profile row, no other button reacted until the page was reloaded.**
  The CLI popup used a variable `targetUrl` that was never defined, so drawing it threw. Its state flag stayed set, so every later redraw (Launch,
  Cookies, Edit, Delete ...) threw too, and the page looked frozen. Fixed: the command now ends with the profile's own start page (http(s) or
  about:blank, the same rule as the downloadable launcher). Beyond that, a popup whose drawing code throws is now drawn as nothing, its flag is
  cleared and the reason goes to the browser console, so one bad popup can no longer freeze the dashboard.
- New check `tests/dashboard_buttons_check.py` (real browser, not part of the unit-test run): clicks Launch, Cookies, CLI and Edit, closes each
  popup in every way the page offers, then clicks every button again; nothing may cover a button, every click must do something, the page must
  not throw. 24 sequences pass; the version before this fix fails it (nine "targetUrl is not defined" errors).
- The amber "Allow choices this PC cannot really have" panel is now the first block of the Edit Profile dialog, above the machine preset: it decides
  which presets, cards, thread counts, RAM sizes and screens the lists below offer. The editor check asserts the order.
- The thread list label "12 threads (same as this PC)" was cut off in the narrow dropdown; it now reads "12 threads (this PC)".
- No change to the rules, the engine or the data.

## Wave 3A, fix 2 — more choices in the editor, and an opt-in switch for claims this PC cannot really have

Why: on a 12-thread / 16 GB PC the editor greyed out most cards and presets (screenshot: RTX 4090 / 4080 / 3090, most 12-thread machines).
Part of that was right (a profile must not claim more threads than the PC has) and part was my thresholds being stricter than reality.

**What is greyed now, and why (three tiers)**
1. *Normal*: the machine is believable and this PC can really be it. No warning.
2. *Unusual, still selectable*: the card is real and this PC can claim it, but the pairing is rare (an RTX 4090 desktop with 12 threads or
   16 GB, an RX 7900 XTX with 16 GB). It is marked "uncommon with this card" and the coherence line shows a warning (`soft:threads-rare`,
   `soft:ram-rare`). Defaults, presets and Randomize still prefer the usual pairing.
3. *Beyond this PC*: needs more threads than the PC has, another memory bucket, or a screen smaller than the real one. Greyed out unless the
   profile has the new switch (below).
- Thresholds relaxed: RTX 4090 / 4080 Super / 4080 / 3090 / 3080 Ti and RX 7900 XT / XTX accept 12 threads; Iris Xe accepts 12 (it never had
  16+, that was a catalogue error). Still impossible at 12 threads: Arc (Meteor Lake H, 18), Radeon 780M (16), the laptop RTX 4070 / 4080 / 4090.
- **7 new presets** (three 12-thread Iris Xe ultrabooks, two 12th-gen i5 gaming laptops with an RTX 3050 / 4050, two desktops with an RTX 3060 / 3070):
  **70 presets, 21 fit a 12-thread / 16 GB PC** (was 14 of 63); 34 of the 39 cards are selectable there (was 26).

**New: "Allow choices this PC cannot really have" (per profile, off by default)**
- A checkbox in the Edit Profile dialog (`hardware.beyondPc`). Only a stored `true` counts (`"true"`, `1` and so on are repaired to off).
  With it on, the card, thread, RAM and screen lists come from the machine class alone: 39 of 39 cards and 66 of 70 presets are selectable on a
  12-thread PC (the other four need a laptop panel that does not exist at this PC's 100 % Windows scale; the scale stays real).
- The system stays this PC's own Windows (fonts, scrollbars and emoji are the real ones), and the screen scale stays real.
- The dialog lists, for the open profile, what a website could catch (`host_differences`): *threads* (parallel workers measure the real count),
  *memory* (`navigator.deviceMemory` against the `Sec-CH-Device-Memory` request header, which comes from the real RAM), *screen* (a maximised
  window would be bigger than a smaller claimed screen). The same list is logged when such a profile starts.
- Engine: `claimed_hardware(..., beyond_pc=True)` and `prepare_profile_extension(..., beyond_pc=True)` write the profile's own threads and memory
  into `config.js` and the DevTools settings; every other profile on the same PC is still held to the PC. `GHOSTCORE_HOST_LIMITS=0` still turns
  the limits off for all profiles.
- Not changed by the switch: the GPU strings a site sees come from the claimed card while WebGL / WebGPU limits come from the real GPU (the
  existing documented limit), and nothing the switch does can affect the PC itself.

**Measured (Linux, real Chromium 153)**
- Probe with the switch on (claim 24 threads / 32 GB on a 2-thread / 8 GB container): all contexts (main page, iframes, dedicated / shared / service
  worker) agree on 24 / 32; the header says 8 against JavaScript 32; parallel workers run 1.96 at a time against a claim of 24. 79 checks pass,
  those two measurements are reported as INFO. Without the switch: 80 pass, the claim is capped at the PC's threads.
- 262 unit tests OK (one skipped, Windows-only), the editor check on three simulated PCs (12 / 16, 20 / 32 at 125 %, 8 / 8 Windows 10) with the switch ticked,
  every card and preset applied, saved, reopened, unticked (values snap back inside the PC).
- New: `tests/mismatch_probe/run_probe.py --beyond`, a parallel-worker measurement in `probe.js`, `BeyondPcTests` (engine), `WideChoiceTests`
  (rules), switch cases in the JS parity test and in `tests/profile_editor_check.py`.

**Not verified (needs the real Windows PC):** the dashboard editor on the real PC; a Windows scale other than 100 %; how the real AMD GPU
differs from the claimed NVIDIA card in WebGL / WebGPU limits; a parallel-worker measurement on a real 12-thread CPU under load.

## Wave 3A, fix 1 — a profile is always one believable machine that this PC can claim

Why: the Edit Profile dialog let you pick a vendor, a renderer and a preset independently (for example an NVIDIA vendor with an AMD
renderer), the randomizers could draw combinations no real PC has (an Adreno GPU in a Windows profile, 2 GB of RAM with a 24-thread CPU),
and a profile could claim more threads / memory / screen than the PC it runs on, which a website can measure. The Windows probe run also
showed two more seams: the profile reported a made-up `platformVersion` and a fake list of audio / video devices.

**Profile generation (one rules module, used everywhere)**
- New `profile_rules.py` (Python, authoritative) and `src/data/profileRules.js` (the same rules for the dashboard; a test runs both on the
  same random draws and compares). Every way of making a profile goes through it: the editor, presets, Randomize, quick random, bulk
  generation, clone, defaults, and the server when it loads or saves a profile.
- **One graphics-card choice.** The separate vendor / renderer fields are gone. You pick the GPU once (39 real Windows GPUs, each with its
  real Direct3D renderer string and PCI id); the vendor, the renderer, the WebGPU vendor / architecture are derived from it and cannot disagree.
  Free-text renderers are no longer possible.
- **Only possible options are offered.** Each GPU belongs to a class (laptop iGPU, laptop dGPU, desktop dGPU, desktop iGPU) that fixes
  which thread counts, RAM sizes, screens (with Windows scale factors) and Windows versions it is sold with; the CPU, RAM, resolution and
  OS lists are rebuilt from it. Options that cannot fit are greyed out with the reason ("not possible on this PC: ...").
- **63 machine presets** in three groups (laptops and ultrabooks, gaming and creator laptops, desktops and workstations), each checked
  against the rules by a test. A preset that cannot run on this PC is greyed out.
- **Honest-host limits.** The first start reads this PC through one untouched browser run (`host_info.py`, cached in `host_snapshot.json`
  per Chromium and Windows build): threads, `deviceMemory`, screen, scale, Windows build. A profile never claims more threads than the PC has
  (parallel workers can measure that), its RAM is this PC's own `deviceMemory` bucket (the `Sec-CH-Device-Memory` request header comes from
  the real RAM and cannot be changed), and its screen is never smaller than the real one. Windows scale is the real one: the claimed
  physical panel divided by this PC's scale gives the CSS screen. `GHOSTCORE_HOST_LIMITS=0` turns the limits off, `GHOSTCORE_HOST_SNAPSHOT=0`
  skips the browser run (values come from the OS instead), `GHOSTCORE_HOST_SNAPSHOT_FILE` moves the cache. `GET /api/host` and
  `POST /api/host/refresh` expose it to the dashboard.
- **Existing profiles are repaired, never silently swapped.** A valid GPU is always kept; the rest (threads, RAM, screen, OS) is snapped to
  what that GPU class and this PC allow. Opening a profile that needed repair shows a notice listing each change; the server repairs the
  stored profile at start-up and at launch and logs it once.
- **Randomizers fixed.** No more Adreno / mobile GPUs, no RTX 3080 default, no random CPU or RAM independent of the GPU; threads and memory
  follow the GPU class. `normalize_profile` is idempotent (a test normalizes every result twice).

**Engine and extension**
- `navigator.hardwareConcurrency` is the claimed value (no old 16/8/4/2 clamp); `navigator.deviceMemory` is a Chrome 152+ desktop value
  (2, 4, 8, 16, 32; Chrome rounds to the nearest power of two, ties go down) and equals the real header.
- **`platformVersion` comes from the real browser** (host snapshot) when the profile claims this PC's own OS version (Windows 11 reports
  "19.0.0" here); otherwise Windows 10 is "10.0.0" and an unknown Windows 11 build "15.0.0".
- **Screen: one number for both writers.** The extension's `screen.*` getters used the physical panel size while the DevTools emulation used the
  CSS size, so at a Windows scale above 100 % a page saw two different screens. Both now get the CSS screen (claimed panel divided by this PC's
  real scale; tested with a browser forced to 125 %). `screen.availWidth / availHeight` use this PC's real taskbar when the profile claims its own
  Windows (48 px on Windows 11 here; the fixed 40 px of the old code only matched Windows 10) and the usual taskbar of the claimed system otherwise.
- **No fake media-device list.** `enumerateDevices` is not patched any more; it lists what the real browser lists.

**Probe, tests, tools**
- `tests/mismatch_probe`: expected threads / memory now derive from the real browser, and new checks compare `platformVersion` with the
  untouched browser (shape only on a non-Windows host), `screen.avail*` (Windows hosts), the media-device list, `Sec-CH-Device-Memory` against `navigator.deviceMemory`, and the host
  snapshot against what the untouched browser reports. 80 checks, all PASS on Linux (Chromium 153).
- New tests: `test_engine_config.py` (CSS screen and taskbar in config.js), `test_profile_rules.py`, `test_profile_rules_js_parity.py`, `test_host_info.py`, `test_server_profiles.py`;
  `tests/profile_editor_check.py` drives the real dashboard in Chromium (every GPU card, every preset, Randomize x150, quick random,
  bulk, a broken profile, clone) on three simulated PCs and checks that the controls and the stored profiles stay believable.
- `tools/build_catalog.py` generates `src/data/deviceCatalog.js` from `profile_rules.py` (`--check` fails when it is stale);
  `tools/upgrade_catalog.py` is removed (retired by the installer); `tools/capture_to_preset.py` writes presets in the new format.
- Measured on Linux: 242 unit tests OK (1 skipped, Windows-only), 10 291 subtests; editor check on 3 PCs; probe 80/80 at 100 % and at a forced 125 % scale.

**Not verified (needs the real Windows PC):** the first host-snapshot run on Windows and the Windows 11 `platformVersion` it reads; the
screen / scale arithmetic on a PC with a scale other than 100 %; `--window-size` being read in DIPs there; whether a real AMD GPU shows a
difference the Linux software renderer cannot.
**Known limits:** profiles are limited to this PC (a 12-thread / 16 GB PC fits 14 of the 63 presets; the rest are greyed out, not hidden);
the profile keeps the "Google Chrome" brand, but the portable Chromium has no Widevine DRM module (an untouched Chromium build
has none either), so a site that tests Widevine through `requestMediaKeySystemAccess` can tell this build from real Chrome (not faked on purpose: a
half-faked DRM answer would be a new seam); all profiles on one PC share its fonts and scrollbars.

## Wave 3A — one writer per signal, Windows only, noise keyed to the pixel

Why: a mismatch audit (a probe page run in an untouched browser and in a profile, comparing every context) found places where the
profile contradicted itself or the real browser. The fixes follow one rule: **every signal has one writer** — the browser's own switch or the
real value first, DevTools `Emulation.*` second, an injected patch only where nothing native exists — and a value is never faked in one
context and real in another.

- **Windows only.** macOS, Linux and mobile are gone from the catalog (50 → 40 presets, 9 Apple GPUs removed), the dashboard (OS lists, OS
  handler, randomizer, mobile GPU map), `gpu_strings.py`, the engine and the extension. A profile saved with one of them is converted to
  Windows 11 when it loads (new `os_support.py`: user agent, GPU, group, tags, scale factor; logged once per profile, stored on the next save).
  The reason: fonts, emoji, scrollbars, GPU limits and voices of the real Windows machine show through any other claim.
- **Brand list from Chromium's real algorithm** (`client_hints.py`): the "Not A Brand" entry, its version and the order are derived from the
  major version, as Chromium does. Verified against the real lists of Chrome 120, 124, 126 and an untouched Chromium 153 (the tests also pin 125 and 131 from values I remember
  from real traffic; those two were not captured on this machine).
  Headers (DevTools emulation) and `navigator.userAgentData` (extension, workers) read the same function.
- **The extension no longer rewrites request headers.** Its declarativeNetRequest rules produced a second brand list that disagreed with the
  JavaScript one, and added client-hint headers to worker requests where real Chrome sends none. Rules saved in a profile by older versions are
  removed on the next launch.
- **Canvas noise is keyed to the pixel's position**, not its index in the buffer that was read. The same pixel is changed the same way by
  `getImageData` of any region, `toDataURL`, `toBlob`, `OffscreenCanvas`, WebGL `readPixels` (mapped to top-left coordinates) and inside
  workers (the shim carries an identical function; a test runs both and compares). Attached canvases are covered now (they returned the real,
  machine-wide hash before). Reads of 64+ pixels are covered (it was 16x16); flat content is left exactly as drawn; a canvas that drew an
  image is left as drawn. Reads below 64 pixels stay untouched on purpose (colour pickers and hit-testing canvases read exact values).
- **Audio noise is applied once per buffer.** The old code added it again on every `getChannelData` call and once more in `startRendering`, so the
  same buffer gave different samples on each read. `copyFromChannel` now agrees with `getChannelData` from any offset.
- **WebGL: only the unmasked vendor / renderer strings change.** `MAX_TEXTURE_SIZE`, `MAX_RENDERBUFFER_SIZE`, `MAX_VIEWPORT_DIMS`, the
  extension filter and the shader-precision fake are gone: they were not applied in workers, so a page could compare contexts.
- **WebGPU:** vendor and architecture come from Dawn's own table (`gpu_info.json`) using the PCI id inside the claimed renderer, so WebGL and
  WebGPU name the same GPU (all 27 catalog GPUs map; for example RTX 4070 → `nvidia` / `lovelace`, Arc A770 → `intel` / `gen-12-hp`). `device` and
  `description` are left alone: Chrome returns empty strings for them, the old code filled in the renderer text. In workers the patch is applied
  on the first read of `navigator.gpu` (measured: the worker's WebGPU classes do not exist yet when DevTools runs the shim).
- **Removed because they created seams:** the font-measurement shield (±2 px noise on off-screen elements, the cause of a scrollbar reading of
  17 instead of 15), the `measureText` width offset (an own accessor on `TextMetrics`, not applied in workers), the invented speech-voice
  list, and the `navigator.webdriver` patch (it is already `false`, measured with and without the DevTools port).
- **New: `tests/mismatch_probe`** (see README) and 20 more unit tests: brand list against real Chrome values, OS conversion, WebGPU table, page /
  worker noise parity, block-versus-whole noise, `readPixels` versus 2D canvas, no header rewriting.
- Measured on Linux (Chromium 153, software GL): 185 unit tests OK (1 skipped, Windows-only); fingerprint audit 68/68 on both profiles; leak audit 47/47; probe 73/73.
- **Not verified (needs a Windows PC with a real GPU):** the probe's GPU, WebGPU, font and scrollbar rows against real hardware; the Dawn
  architecture strings against what Chrome prints on Windows (the table is Dawn's, copied from its source, not captured); `platformVersion`
  (the profile claims Windows 10.0.0, Windows 11 reports 13+); codecs, Widevine and `outer` versus `avail` window geometry.
- **Known limits:** all profiles on one PC share its fonts; reads below 64 pixels are not noised (a page comparing tiny reads with a whole
  read can see the difference); the claimed GPU is only as convincing as its distance from the real one.

## Wave 2, fix 2 — DPAPI check no longer permanent after one failure

Seen on a real PC after wave 2: the start-up line said *"Encryption at rest is unavailable"* although `python secure_store.py` printed
`backend: dpapi / round trip: OK` and a sealed proxy password was read fine at launch.

- The DPAPI self-test result used to be remembered for the whole run, so one failed attempt at start-up switched encryption off until the
  next restart. A success is still kept; a failure is now repeated after 2 seconds, and the server tries once more (after a 2 s pause) before it
  warns.
- The warning now names the reason (for example `OSError: DPAPI call failed (error 5)`); no secret is ever part of it.
- Tests: 4 more in `tests/test_secure_store.py`; 165 unit tests.

## Wave 2, fix 1 — the browser logs in to the bridge over DevTools as well

Found on the first Windows run of wave 2: the ready gate worked (the extension checked in 0.67 s after the bridge started) but a profile
launched from the dashboard still showed *"The proxy http://127.0.0.1:… requires a username and password"*, although the proxy login and the
exit-IP lookup through the same proxy had worked.

- **What was wrong.** A login challenge that the extension does not answer opens that box. The extension API is not allowed to see some
  of the browser's own requests (a Linux run showed `clients2.google.com`, `update.googleapis.com` among the requests that were refused and
  never answered), and it cannot answer a request that is already running when it loads. My Linux tests only checked that pages load,
  so a box for such a request could not show up there.
- **Fix.** The supervisor, which already holds a DevTools connection to every tab, now also answers the bridge's login itself
  (`Fetch.authRequired`, only for the bridge's own address, never for another proxy or a website login). Only page loads (documents and
  iframes) are routed through it, a handful per page; images, scripts and the rest are not touched. The extension stays the first way
  in, DevTools the second. A refused login is answered twice at most, then cancelled (no loop, no box).
- **Ready gate.** Held requests still wait for the extension (it can answer requests that started before DevTools attached); if only
  DevTools is up, they wait `GHOSTCORE_BRIDGE_DEVTOOLS_GRACE` more seconds (default 3), then get their challenge.
- **Diagnostics.** `/api/profiles/diagnostics` now says which of the two is ready (`readyVia`, `extensionReady`, `loginHandlerReady`) and
  lists host *names* the bridge refused and never let through (`hostsNeverAnswered`; names only). The console warns separately when
  only the extension is missing (pages load, but its page-level protections may not be active).
- **Saved passwords that cannot be decrypted.** If a sealed (DPAPI) proxy password cannot be decrypted in the running server, the launch
  now logs a warning and uses an empty password instead of sending the sealed text to the proxy as a password.
- **Tests.** `tests/test_cdp_auth.py` (10), new bridge tests (4 more, 42 in the two files), and the leak audit now also runs each upstream
  type with the extension made unable to log in (8 more checks): 47 checks in all. 161 unit tests.

## Wave 2 — fingerprint quality

### The sign-in box on the first page (found and fixed)
- **Cause (reproduced in a real browser).** The browser's very first request after launch could arrive before the per-profile extension
  had installed the listener that answers the local bridge's login. That request was refused and Chromium showed *"The proxy
  http://127.0.0.1:… requires a username and password"*. Navigating a few seconds later worked, which is why it looked random.
- **Fix.** The extension now reports in to the bridge the moment its listener is installed (`GET /ghostcore-ready` with the per-launch
  secret, on 127.0.0.1 which is never proxied). Until then the bridge **holds** a request that has no credentials (up to 10 s,
  `GHOSTCORE_BRIDGE_READY_WAIT`) instead of refusing it. Requests that already carry the secret are never delayed.
- **Diagnostics.** If the extension never reports in, the log says so with the likely causes. `GET /api/profiles/diagnostics` shows, per
  running profile, whether the extension is alive and how many challenges were answered. No secret is included.

### Bridge bugs found by the new leak audit
- Plain `http://` pages through a **SOCKS5** proxy never worked (the SOCKS login was skipped); fixed. HTTPS was not affected.
- **IPv6** literals (`http://[2001:db8::1]/`) were mangled; they are now sent as real IPv6 addresses (SOCKS5) or bracketed (HTTP proxy).
- A host name made only of digits was sent as an IPv4 address; names are now always sent as names (the proxy resolves them, never this PC).
- One client connection can carry only one plain-HTTP request now (`Connection: close`). Before, a second request on the same connection
  could reach the first request's server (SOCKS) or lose the upstream login (HTTP proxy).
- An HTTP upstream's reply is judged by its status code, not by the text "200" appearing somewhere in the status line.
- A failed SOCKS5 handshake no longer leaves its socket open.

### Time zone and language follow the proxy's EXIT address
- GhostCore used to look up the proxy's **entry** address from your PC. For gateway / residential / rotating proxies the exit is somewhere
  else, so the time zone and language disagreed with the IP websites see. At **launch** the lookup is now asked **through the proxy** (a
  short-lived bridge to the same upstream), so it describes the exit address, and the launch no longer sends the proxy's own address to a
  lookup service when that works. It falls back to the old lookup if it fails (logged), is cached for 10 minutes, and runs in the
  background launch so the dashboard does not wait. `GHOSTCORE_GEO_LOOKUP=0` still disables every lookup; `GHOSTCORE_GEO_URL` points it at
  another service (used by tests).
- **Not changed:** saving a profile and the dashboard's proxy preview / proxy test still look up the proxy's *entry* address directly (as
  before) to fill the saved card; with `GHOSTCORE_GEO_LOOKUP=0` none of that happens. The browser uses the exit's values at launch.

### Canvas / audio noise is now unique per profile
- Canvas noise used only a per-channel delta and a stride, so there were just **208** different patterns (two of any 20 profiles shared
  one 62% of the time). A per-profile 32-bit salt now decides, pixel by pixel, whether the ±1 goes up or down, and the starting offset
  varies too: 10,000 of 10,000 sample profiles produced a different canvas result, still at most one level per channel and identical in
  every tab, iframe and worker. Audio noise has about 9 million values instead of 900.

### WebGL strings in the shape a real Chrome reports
- Windows: `ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)` — the PCI device id and the `, D3D11`
  suffix are part of every current Chrome's string and were missing. Laptops that named a desktop card now report `… Laptop GPU`.
  macOS uses the Metal form (`ANGLE (Apple, ANGLE Metal Renderer: Apple M3 Max, Unspecified Version)`), Linux the OpenGL form (a Linux
  user agent with a Direct3D renderer was an instant tell).
- `gpu_strings.py` upgrades older saved profiles automatically at save and launch; `tools/upgrade_catalog.py` rewrote the 50 presets and
  the dropdown. **The PCI ids come from public ID listings, not from captures on your hardware** — `gpu_strings.UNVERIFIED` lists the
  ones I am least sure of. `tools/capture.html` (open it in a real Chrome on a real PC, no network) and `tools/capture_to_preset.py`
  turn a real machine into a preset and confirm or correct an id.

### One engine, not two
- The old one-shot CDP injector (`apply_cdp_stealth`, ~1,300 lines) is gone; `stealth_engine.py` went from 2,299 to about 960 lines.
  If the supervisor cannot run, the log says exactly why and that native time zone / locale / user-agent overrides are not applied.
- `tools/retire_dead_files.py` moves six dead helper scripts (patch scripts, `ultimate_weapon.py`, `cdp_injector.py`, `emoji_log.txt`) into
  `_retired/<date>/` — it never deletes anything.

### Leak audit and tests
- `tests/leak_audit/run.py` launches a real Chromium through the real bridge against a fake HTTP and a fake SOCKS5 upstream and checks, from
  the proxy's side: names reach the proxy as names (no local DNS, including from workers and WebSockets), IPv6, a LAN-address navigation
  goes through the proxy, WebRTC exposes no address, the browser tree opens no direct sockets (Linux), the bridge's own login never reaches
  the upstream, and the first page after launch loads. A negative control with no proxy proves the probes can see a direct connection.
  It also checks that a profile saved with Chrome/130 launches as the installed version (user agent, brands, full version).
- 147 unit tests (was 84): noise seeds, exit geo, GPU strings, bridge ready-gate and protocol edge cases, version detection, tools.
  `tests/fp_audit`: 68 / 68 for both profiles.

### Still true
- Real GPU limits, installed fonts and TLS / HTTP2 fingerprints are those of the machine and the Chromium core.
- The bridge lives inside the GhostCore process; closing GhostCore cuts proxied profiles until they are relaunched.

## Wave 1 — reliability and access control

### Profiles stop cleanly and survive restarts
- **Graceful stop.** *Stop* now asks the browser to close itself (`Browser.close`), so cookies and local storage are flushed to disk
  (a hard kill loses up to ~30 seconds of writes). It waits up to 10 s, then falls back to ending the process tree. The result is
  reported as `graceful`, `forced` or `not-running`.
- **Restart-proof discovery.** After GhostCore itself is restarted or crashes, running profiles are found again. Chromium only writes
  `DevToolsActivePort` when the debugging port is `0`, so GhostCore also keeps `ghostcore_run.json` in each profile folder; a profile
  counts as running only when that port answers *and* the process behind it is the recorded one. Works on Windows (no `SingletonLock`).
- **Idempotent launch.** Pressing *Launch* on a running profile returns `alreadyRunning` instead of starting a second browser on the
  same folder; double clicks return `alreadyLaunching`.
- **No false "stopped".** A browser that was just started is no longer dropped from the running list before it has opened its
  debugging port (45 s grace, and process liveness is checked first).
- **Profile folder rule.** An existing `<id>_*` folder always wins, so renaming a profile no longer opens a new, empty profile.

### Cookies work through the browser
- Import, export and clear now go through DevTools (`Storage.setCookies / getCookies / clearCookies`) instead of editing the cookie
  database by hand (which Chromium discards when it does not match its own encryption and meta table). They work on a running
  profile, and on a stopped one through a short, invisible helper browser on the same folder.
- Accepts JSON (extension export, Playwright, `{"cookies": [...]}`) and Netscape `cookies.txt` (including `#HttpOnly_` lines).
  Reports how many cookies were accepted, which failed and why, and how many session cookies were kept for a year.
- Export returns real values (including `httpOnly`, `sameSite`, expiry); a failed export shows an error instead of saving an empty file.

### Data safety
- `profiles.json` and `proxies.json` are written atomically (temp file, flush, fsync, replace), serialised by a lock, with three rolling
  backups (`.bak`, `.bak.1`, `.bak.2`). A damaged file is set aside as `*.corrupt-<time>` and the newest good backup is used.
- Reading no longer writes; a failed save returns an error instead of silently losing the change.

### Access control
- **Dashboard token.** The API and every file now require a random token (`ghostcore.token`, or `GHOSTCORE_API_TOKEN`). GhostCore opens
  the dashboard with a private link that sets an `HttpOnly`, `SameSite=Strict` cookie; scripts send `X-GhostCore-Token`. Other programs
  running as you, and other users of the PC, can no longer drive your profiles by calling `localhost:3000`. The token is never written to
  the log.
- **Proxy bridge login.** The local bridge now answers `407` unless the caller presents a per-launch secret. The per-profile extension
  answers Chromium's proxy challenge itself (it reads the secret from `proxy_auth.js` inside the extension's service worker, not from a
  page-visible script). Other local programs can no longer use your proxies through the bridge port. The secret never leaves the machine
  and is stripped before anything is forwarded. `GHOSTCORE_BRIDGE_AUTH=0` turns this off.

### Dashboard
- Everything that comes from a profile, a proxy, an imported backup or the server is now HTML-escaped. Before, a profile named
  `<b>x</b>` injected live markup into the table, and a name containing a quote was cut short in the edit dialog (and would be saved back damaged).
- A refused request (401) shows a clear "reopen from start.bat" message.

### Tests
- 84 unit / integration tests (was 25): token, store, cookie conversion, bridge authentication (HTTP and SOCKS5 upstreams),
  header hygiene. `tests/fp_audit` is unchanged at 68 / 68 for both profiles.

### Developer aids
- `GHOSTCORE_CHROMIUM_PATH` overrides the browser executable. The Chromium version lookup is cached (it used to start PowerShell on
  every dashboard refresh).

### Known limits (unchanged)
- Spoofing is done with DevTools and an extension on top of a stock Chromium core: it cannot change TLS / HTTP2 fingerprints, real
  GPU limits or installed fonts.
- The proxy bridge lives inside the GhostCore process: if GhostCore is closed, profiles that use a proxy lose their connection until they
  are relaunched (GhostCore logs a warning when it finds such a profile after a restart).
- The extension is loaded with `--load-extension`, which branded Google Chrome 137+ no longer honours; use the portable Chromium.

## Round 2 — security, anonymisation quality, open-source readiness

### Security
- Dashboard server: loopback bind, Host/Origin allow-list, Fetch-Metadata (`Sec-Fetch-Site`) check, no CORS, static-file allow-list, POST size cap
  (413), profile-id validation, hardened cookie-database path resolution, strict CSP + security headers.
- Dashboard no longer loads Google Fonts: fonts are bundled (`assets/fonts`, SIL OFL) and the inline script moved to `boot.js`.
- Proxy passwords are sealed with Windows DPAPI (`secure_store.py`), migrated automatically at start, verified by round-trip, never lost on failure.
- DevTools port restricted with `--remote-allow-origins` (default: dashboard origins; `GHOSTCORE_CDP_ORIGINS`).
- Supply chain: Chromium zip SHA-256 + URL allow-list + archive checks; Authenticode check of the Python installer.
- Privacy: HTTPS-only IP-geolocation (opt out with `GHOSTCORE_GEO_LOOKUP=0`), geo text sanitised, extra browser privacy flags,
  no `shell=True`, batch-file injection neutralised.
- `GHOSTCORE_PORT` to change the dashboard port.

### Anonymisation quality (measured with `tests/fp_audit`)
- New `cdp_supervisor.py`: a persistent DevTools session applies user agent / Client Hints, platform, languages, time zone, locale, CPU cores
  and screen **natively** to every tab, iframe and dedicated / shared / service worker before its first script (the old one-shot step
  lost its overrides as soon as it disconnected, and could never reach workers). Re-asserts process-wide overrides when a tab closes; handles
  second service-worker instances. Worker overrides are sent as one burst (service workers are not paused by Chromium, so
  latency matters); the audit checks that dedicated / shared / service workers already carry the profile on their first statement.
- Extension hooks now match an untouched Chromium: function names / lengths, descriptor flags, `toString`, brand checks, error stacks;
  the `_isGhostHook` marker property and the no-op stack patch are gone; hooks are skipped where the browser is already correct
  (time zone, locale, UA data, navigator values); parent-to-iframe hooking removed (it left foreign-realm functions inside iframes).
- Canvas: noise skips flat / trivial content; `toBlob` callbacks are no longer wrapped; same noise pattern is applied inside `OffscreenCanvas`
  in workers; WebGL extension list and strings agree between page and workers; `WEBGL_debug_renderer_info` returns the genuine object.
- Fallback (no `websockets`): fixed `getTimezoneOffset` (it silently failed on modern Chrome because of the narrow no-break space in
  `toLocaleString`), no more wrong `Intl...resolvedOptions().locale` for explicitly requested locales, worker shim for blob workers.
- `devicePixelRatio` is no longer forced to 1 on Windows/Linux profiles (it contradicted CSS media queries on scaled displays).
- Linux presets now get Linux (Mesa / NVIDIA OpenGL) WebGL strings instead of Direct3D11 ones.
- `tests/fp_audit`: about 68 automated checks in a real Chromium (see README).

### Open-source readiness
- README rewritten with measured results and explicit limits (no unverified score badges), LICENSE (MIT), SECURITY.md, CONTRIBUTING.md,
  CI workflow, `tools/secret_scan.py` + pre-commit hook installer, `tools/make_clean_repo.py` (publish a fresh, secret-free history).
- 25 unit / integration tests (`python -m unittest discover -s tests -v`).

### Action needed from you
- **Rotate the proxy logins** that were ever stored in `profiles.json` / `proxies.json` / `*.bak` and committed to git.
- Publish with `python tools/make_clean_repo.py` (fresh history), not by pushing the old history.
- Verify on Windows what could only be tested on Linux: DPAPI (`python secure_store.py`), `start.bat`, a real profile launch.
