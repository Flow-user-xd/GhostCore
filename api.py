"""The API of the dashboard and of scripts: one function per address (GET_ROUTES, POST_ROUTES, RAW_ROUTES at the end).  README.md, "API", describes them."""
import datetime
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

import activity as activity_mod
import api_input
import app_settings
import auto_backup
import cdp_client
import check_run
import cookie_ops
import dashboard_lock
import engine_updates
import erasing
import extension_library
import host_info
import import_table
import launcher_bat
import moving
import places
import profile_move
import proxy_tests
import sealed_file
import secure_store
import sessions
import setup_portable_chromium as setup
import shield
import stealth_engine
import timetable
import tray_icon
import vault
import window_layout
from errors import ApiError

logger = logging.getLogger('GhostCore')
app = None                     # server.py, what all parts share: it puts itself here when it is loaded


def _shown(info):
    """What an open profile's entry says for the dashboard and for scripts: its DevTools port, when it has one."""
    return f"Port {info['port']}" if info.get('port') else 'Active'


def with_status(profiles):
    for p in profiles:
        info = app.running_processes.get(p.get('id'))
        p['status'] = 'running' if info else 'starting' if p.get('id') in app._launching else 'stopped'
        if info:
            p['pid'] = _shown(info)
        else:
            p.pop('pid', None)
        if app.vaults.has(str(p.get('id'))):
            p['locked'] = True
        else:
            p.pop('locked', None)
    return profiles


def _proxy_fails(info):
    """Did the last connection of this open browser fail because of its proxy (and not because of the website)?"""
    bridge = info.get('bridge')
    last = bridge.diagnostics().get('lastError') if bridge is not None and hasattr(bridge, 'diagnostics') else None
    return bool(last) and last['kind'] != 'target'


def notes_for(info):
    """What the person should know about an open browser: an address that is new or shared, protection that is missing, a proxy that stopped working."""
    notes = list(info.get('warnings') or []) + [n for n in [app.shared_exit_warning(info)] if n] + list(info.get('notes') or [])
    state, reason = stealth_engine.supervisor_status(app.way_to(info))
    if state == 'failed':
        notes.append(f"The browser's own time zone, language and location settings are not covered in this window: {reason}.")
    bridge = info.get('bridge')
    if bridge is not None and hasattr(bridge, 'diagnostics'):
        diag = bridge.diagnostics()
        if diag.get('lastError') and diag['lastError']['kind'] != 'target':
            notes.append(f"Proxy problem: {diag['lastError']['text']}.")
        if diag.get('notice'):
            notes.append(diag['notice'])
    return notes


def api_version(req, data):
    major_v, full_v = stealth_engine.get_installed_chromium_version()
    return {"major": major_v, "full": full_v, "icon": tray_icon._icon['tray'] is not None, "build": app.BUILD}


def api_host(req, data):
    try:
        wait = min(20.0, max(0.0, float(req.query.get('wait', '0'))))
    except ValueError:
        wait = 0.0
    return {"host": app._host(wait=wait), "pending": bool(host_info.pending())}


def api_host_refresh(req, data):
    return {"host": app._with_family(host_info.refresh(app.CHROME_EXEC)), "pending": False}


def api_profiles(req, data):
    app.sweep_closed_browsers()
    return {"profiles": with_status(app.load_profiles()), "chromePath": app.CHROME_EXEC, "profilesDir": app.PROFILES_BASE_DIR,
            "chromeAvailable": app.CHROME_EXEC is not None, "revision": app._revision['n'], "lan": app.ALLOW_LAN, "binned": len(erasing.binned_ids()),
            "hasPassword": app.dash_lock.is_set()}


def api_profiles_active(req, data):
    """Asked every few seconds by an open dashboard."""
    proxy_tests._dashboard['last_seen'] = time.time()
    idle = str(req.headers.get('X-GhostCore-Idle') or '')
    if idle.isdigit() and not req.is_script():
        app.dash_lock.used(int(idle[:9]))
    app.sweep_closed_browsers()
    running = list(app.running_processes.items())
    recent = time.time() - 600
    return {"activePids": {pid: _shown(info) for pid, info in running},
            "launching": sorted(app._launching), "encrypting": sorted(erasing._encrypting), "errors": {pid: e for pid, e in list(app.launch_errors.items()) if e['at'] > recent},
            "warnings": {pid: {'text': text, 'at': int(info['started_at'])} for pid, info in running if info['started_at'] > recent
                         for text in [' '.join(list(info.get('warnings') or []) + [app.shared_exit_warning(info)]).strip()] if text},
            "engineLook": int(engine_updates._engine_news['at']), "notes": {pid: notes for pid, info in running for notes in [notes_for(info)] if notes}, "revision": app._revision['n'],
            "proxyTrouble": [pid for pid, info in running if _proxy_fails(info)],
            "newer": app.newer_in_folder(), "locksIn": app.dash_lock.locks_in(), "noBackup": app.backups.reminder()}


def api_profiles_diagnostics(req, data):
    """Is the extension that answers the local proxy bridge's login alive?  (No credentials are included.)"""
    out = {}
    for pid, info in list(app.running_processes.items()):
        if app._process_entry_dead(info):
            continue
        bridge, hint = info.get('bridge'), ''
        diag = bridge.diagnostics() if bridge is not None and hasattr(bridge, 'diagnostics') else None
        if diag and diag.get('authEnabled'):
            age = time.time() - float(info.get('started_at') or time.time())
            if not diag.get('loginHandlerReady') and age > 8:
                hint = ("Neither the GhostCore extension nor the DevTools login handler has reported in. Without one of them the "
                        "browser cannot answer the bridge login and shows a 'proxy requires a username and password' box. "
                        "Check chrome://extensions in that profile; workaround: start GhostCore with GHOSTCORE_BRIDGE_AUTH=0.")
            elif not diag.get('extensionReady') and age > 8:
                hint = ("Pages load (the browser logs in over DevTools) but the GhostCore extension has not reported in, so its "
                        "page-level protections may not be active. Check chrome://extensions in that profile.")
            elif diag.get('challenged') and not diag.get('authenticated') and age > 8:
                hint = ("The browser did not answer the bridge login. "
                        "Workaround: start GhostCore with GHOSTCORE_BRIDGE_AUTH=0 and tell us what Chromium version you use.")
        out[pid] = {"port": info.get('port'), "bridge": diag, "hint": hint, "supervisor": stealth_engine.supervisor_status(app.way_to(info))[0], "notes": notes_for(info)}
    return {"profiles": out}


def api_profiles_save(req, data):
    profiles = api_input._checked_profiles(api_input._records(data, 'profiles'))
    if data.get('baseRevision') is not None and data['baseRevision'] != app._revision['n']:
        raise ApiError(409, 'The profiles were changed somewhere else in the meantime, so nothing was saved.', revision=app._revision['n'])
    app.save_profiles(profiles)
    app.activity.keep_only([p['id'] for p in profiles] + sorted(erasing.binned_ids()))
    return {"success": True, "profiles": with_status(profiles), "revision": app._revision['n'], "binned": len(erasing.binned_ids())}


def api_profiles_update(req, data):
    if 'upsert' not in data and 'remove' not in data:
        raise ApiError(400, 'The request names no profile, so nothing was saved.')
    upsert = api_input._checked_profiles(api_input._records(data, 'upsert')) if 'upsert' in data else []
    profiles = app.update_profiles(upsert, api_input._ids(data, 'remove'), 'end' if data.get('position') == 'end' else 'start')
    return {"success": True, "profiles": with_status(profiles), "revision": app._revision['n']}


def api_profiles_delete(req, data):
    ids = api_input._ids(data)
    if not ids:
        raise ApiError(400, 'The request names no profile, so nothing was deleted.')
    return erasing.delete_profiles(ids, data.get('erase') is True)


def api_bin(req, data):
    """What lies in the recycle bin, how big it is and when it is erased."""
    out, listed, deadline = [], erasing._profile_ids(), time.time() + 8
    for e in erasing._bin_entries():
        p = e['profile']
        folder = app.get_profile_user_data_dir(p['id'])
        if p['id'] not in listed:
            out.append({'id': p['id'], 'name': str(p.get('name') or p['id']), 'group': str(p.get('group') or ''), 'deletedAt': e['deletedAt'], 'erasedAt': e['deletedAt'] + erasing.BIN_DAYS * 86400,
                        'megabytes': round((erasing._folder_size(folder, deadline) if folder and os.path.isdir(folder) else app.vaults.all().get(p['id'], 0)) / 1048576, 1)})
    return {"profiles": out, "days": erasing.BIN_DAYS}


def api_bin_restore(req, data):
    """{"ids": [...]}: back into the list, with everything they had."""
    back = erasing.bring_back(api_input._ids(data))
    if not back:
        raise ApiError(404, 'This is not in the recycle bin any more.')
    return {"success": True, "restored": [p['id'] for p in back], "profiles": with_status(app.load_profiles()), "revision": app._revision['n'], "binned": len(erasing.binned_ids())}


def api_bin_erase(req, data):
    """{"ids": [...]}: for good."""
    ids = api_input._ids(data)
    if not ids:
        raise ApiError(400, 'The request names no profile, so nothing was erased.')
    problems = erasing.erase_from_bin(ids)
    return {"success": not problems, "notErased": problems, "binned": len(erasing.binned_ids())}


def api_profile_password(req, data):
    """{"id", "new"}: give a profile a password.  {"id", "old", "new"}: another one.  {"id", "old"}: none any more, and its data lies open again."""
    pid, old, new = data.get('id'), data.get('old'), data.get('new')
    if not api_input.is_valid_profile_id(pid) or not _known_profile(pid):
        raise ApiError(404, 'This profile does not exist any more.')
    if new is not None and (not isinstance(new, str) or len(new) < vault.SHORTEST or len(new) > 200):
        raise ApiError(400, f'Take at least {vault.SHORTEST} characters: whoever has the disk can try as many passwords as they like.')
    if erasing.is_throw_away(pid):
        raise ApiError(409, 'A throw-away profile is erased when it is closed, so there is nothing to encrypt.')
    if not sealed_file.available():
        raise ApiError(500, 'This PC has nothing GhostCore could encrypt with.')
    with app.profile_lock(pid):
        try:
            if not app.vaults.has(pid):
                if new is None:
                    raise ApiError(409, 'This profile has no password.')
                app.vaults.set(pid, new)
            elif not (app.vaults.change(pid, old, new) if new is not None and isinstance(old, str) else isinstance(old, str) and app.vaults.remove(pid, app.get_profile_user_data_dir(pid), old)):
                raise ApiError(423, 'That is not the password of this profile.', ask='password', wrong=True)
        except (vault.VaultError, sealed_file.SealError, OSError) as e:
            logger.warning(f"[Password] '{pid}': {e}")
            raise ApiError(500, f'That did not work, and nothing was changed: {getattr(e, "strerror", None) or e}')
        erasing.encrypt_again(pid)
    app._changed()
    logger.info(f"[Password] '{pid}' {'has a password now' if new is not None else 'has no password any more'}.")
    return {"success": True, "locked": new is not None, "revision": app._revision['n']}


def api_leftovers(req, data):
    return {"folders": erasing.leftover_folders(), "profilesDir": app.PROFILES_BASE_DIR}


def api_leftovers_erase(req, data):
    wanted = data.get('folders')
    if not isinstance(wanted, list) or not wanted:
        raise ApiError(400, 'The request names no folder, so nothing was deleted.')
    unused, problems, erased = {f['folder'] for f in erasing.leftover_folders()}, [], []
    for name in wanted:
        try:
            if name not in unused:
                raise ValueError('it belongs to a profile or is no browser folder')
            if name.endswith('.vault'):
                app.vaults.forget(name[:-6])
            else:
                erasing.erase_browser_data(os.path.join(app.PROFILES_BASE_DIR, name))
            erased.append(name)
        except (OSError, ValueError) as e:
            problems.append({'folder': str(name)[:200], 'error': str(getattr(e, 'strerror', None) or e)})
    return {"success": not problems, "erased": erased, "notErased": problems}


def _launch_answer(profile_id, port, **more):
    """For scripts: `port` and `wsEndpoint` are null when the profile runs without an automation port."""
    return {"success": True, "pid": f"Port {port}" if port else "Active", "port": port, "wsEndpoint": f"http://127.0.0.1:{port}" if port else None,
            "userDataDir": app.get_profile_user_data_dir(profile_id), **more}


NO_AUTOMATION = ('This profile is open without an automation port, so other programs cannot connect to it. Stop it, then start it with "automation": true, '
                 'or switch the automation port on in the profile.')


def api_launch(req, data):
    """`accept`: what the person says yes to, one name or a list: 'country' (it comes out in another country than last time, see the setting askCountryChange),
    'killswitch' (the kill switch is wanted, but does not work right now).
    `automation`: true opens a DevTools port for this start, for Playwright, Puppeteer and the like (a profile can also have it switched on for good).
    `front`: somebody has just clicked and waits for the window: it is laid over the others (the dashboard says so; a script leaves the person's windows alone).
    `password`: of a profile that has one (423 without it, or with a wrong one)."""
    profile_id, accept = data.get('id'), app.accepted(data.get('accept'))
    profile = next((p for p in app.load_profiles() if p.get('id') == profile_id), None)
    if not profile or not api_input.is_valid_profile_id(profile_id):
        logger.error(f"Launch requested for a profile that does not exist: {str(profile_id)[:80]!r}")
        raise ApiError(404, 'This profile does not exist any more.')
    if not app.get_chrome_executable():
        logger.error("No browser engine found.")
        raise ApiError(500, 'Chromium browser core is not installed. Please install one of the latest 3 versions.', notInstalled=True)
    if engine_updates.chromium_install_state.get('status') in engine_updates.ENGINE_BUSY:
        raise ApiError(409, 'The browser engine is being installed. Start the profile when that is finished.')
    host_info.start_background(app.CHROME_EXEC)              # does nothing unless the engine, Windows or the main screen changed since the last look
    app._repair_profiles([profile], app._host(wait=15.0))        # the first read of this PC may still be running: wait for it
    valid, err_msg = app.validate_launch_inputs(profile)
    if not valid:
        logger.warning(f"[Launch] '{profile.get('name')}' was not started: {err_msg}")
        raise ApiError(400, err_msg)
    automation = data.get('automation') is True or profile.get('automationPort') is True

    with app._profile_locks_guard:
        if profile_id in app._launching:
            return _launch_answer(profile_id, app._launching[profile_id], alreadyLaunching=True)
        app._launching[profile_id] = None                      # taken: a second click cannot get past this
    port = None
    try:
        existing = app.running_processes.get(profile_id)
        if existing and app._process_entry_dead(existing):
            app._forget_process(profile_id)
            existing = None
        if profile_id in erasing._doomed and not existing:
            raise ApiError(409, 'This was a throw-away profile: its browser is closed, and it is being erased.')
        existing = existing or app.adopt_running(profile)
        if existing:
            with app._profile_locks_guard:
                app._launching.pop(profile_id, None)
            hint = {"hint": NO_AUTOMATION} if data.get('automation') is True and not existing['port'] else {}
            return _launch_answer(profile_id, existing['port'], alreadyRunning=True, **hint)
        key = erasing.key_for_launch(profile_id, data.get('password'))
        app.launch_errors.pop(profile_id, None)
        if automation:
            port = cdp_client.reserve_port(in_use={i.get('port') for i in list(app.running_processes.values())})
        app._launching[profile_id] = port
        logger.info(f"Launching Chrome Profile: '{profile.get('name')}' (id={profile_id})...")
        threading.Thread(target=app._launch_in_background, args=(profile, port, accept, data.get('front') is True, key), daemon=True).start()
    except Exception as e:
        if port:
            cdp_client.release_port(port)
        with app._profile_locks_guard:
            app._launching.pop(profile_id, None)
        if isinstance(e, cdp_client.CdpError):
            raise ApiError(500, str(e))
        raise
    return _launch_answer(profile_id, port)


def api_stop(req, data):
    profile_id = data.get('id')
    if not api_input.is_valid_profile_id(profile_id):
        raise ApiError(400, 'Invalid profile id.')
    return {"success": True, "outcome": app.stop_profile(profile_id)}


def api_check(req, data):
    """The check that runs, or the last one."""
    return {k: v for k, v in check_run._check.items() if k != 'claims'}


def api_check_start(req, data):
    profile_id = data.get('id')
    profile = next((p for p in app.load_profiles() if p.get('id') == profile_id), None)
    if not profile or not api_input.is_valid_profile_id(profile_id):
        raise ApiError(404, 'This profile does not exist any more.')
    if not app.get_chrome_executable():
        raise ApiError(409, 'There is no browser engine yet. Install one first (three dots at the top right).')
    if engine_updates.chromium_install_state.get('status') in engine_updates.ENGINE_BUSY:
        raise ApiError(409, 'The browser engine is being installed. Check the profile when that is finished.')
    app._repair_profiles([profile], app._host(wait=15.0))             # (as at a start)
    valid, problem = app.validate_launch_inputs(profile)
    if not valid:
        raise ApiError(400, problem)
    check_run.start_check(profile)
    return api_check(req, data)


def api_check_stop(req, data):
    check_run._check_stop.set()
    return {"success": True}


def api_report(req, data):
    return {"text": check_run.report_text()}


_pack_problem = {'text': ''}


def api_pack(req, data):
    """{"id": ..., "close": true}: one whole profile as a stream.  The dashboard encrypts it while it arrives.  `close`: its browser may be closed for this."""
    pid = data.get('id')
    profile = next((p for p in app.load_profiles() if p.get('id') == pid), None)
    if profile is None or not api_input.is_valid_profile_id(pid):
        raise ApiError(404, 'This profile does not exist any more.')
    if profile.get('throwAway') is True:
        raise ApiError(409, 'This is a throw-away profile. Choose "Keep this profile" first, then it can be moved.')
    sessions.needs_password_again(req)
    _pack_problem['text'] = ''
    with app.profile_lock(pid):                                 # nobody starts it meanwhile
        about, blocks = moving.pack_profile(profile, data.get('close') is True)
        try:
            req.send_stream(blocks)
        except (profile_move.MoveError, OSError) as e:      # too late for an answer: the stream breaks off, and the dashboard asks why
            if not isinstance(e, ConnectionError):
                logger.warning(f"[Move] '{pid}' could not be packed: {e}")
                _pack_problem['text'] = str(e) if isinstance(e, profile_move.MoveError) else f'A file could not be read ({e.strerror or e}).'


def api_pack_problem(req, data):
    return {"problem": _pack_problem['text']}


def api_unpack_start(req, data):
    if not app.get_chrome_executable():
        raise ApiError(409, 'Install the browser engine first: it has to put the cookies in.', notInstalled=True)
    if engine_updates.chromium_install_state.get('status') in engine_updates.ENGINE_BUSY:
        raise ApiError(409, 'The browser engine is being installed. Try again when that is finished.')
    moving._drop_incoming()
    ticket = secrets.token_urlsafe(16)
    with moving._incoming_lock:
        if len(moving._incoming) >= 3:
            raise ApiError(409, 'Other profiles are being brought in right now. Wait until they are done.')
        moving._incoming[ticket] = {'unpack': profile_move.Unpack(os.path.join(app.PROFILES_BASE_DIR, f'_incoming_{uuid.uuid4().hex[:12]}')), 'at': time.time(), 'n': 0, 'lock': threading.Lock()}
    return {"success": True, "ticket": ticket}


def _incoming_one(ticket):
    with moving._incoming_lock:
        one = moving._incoming.get(str(ticket))
    if one is None:
        raise ApiError(404, 'This was stopped, or it took too long. Start again.')
    one['at'] = time.time()
    return one


def api_import_read(req, body):
    """A list of profiles from another program (the body is the file itself): its columns, its rows, and what each column probably is.  Nothing is stored."""
    try:
        return dict(import_table.read(body), success=True)
    except import_table.TableError as e:
        raise ApiError(400, str(e))


def api_unpack_part(req, body):
    """The next piece of the decrypted stream (?ticket=...&n=0, 1, 2 ...; the body is the piece itself).  Says what is in the file as soon as that is known."""
    ticket = req.query.get('ticket', '')
    one = _incoming_one(ticket)
    unpack = one['unpack']
    try:
        with one['lock']:
            if req.query.get('n') != str(one['n']):
                raise profile_move.MoveError('A piece of the file got lost on the way. Start again.')
            one['n'] += 1
            unpack.feed(body)
        about = unpack.about
        if about and setup.version_key(about['engine'])[:1] > setup.version_key(stealth_engine.get_installed_chromium_version()[1])[:1]:
            raise profile_move.MoveError(f"This profile was used with Chromium {about['engine']}, and an older engine cannot read its files. Update the browser engine on this PC first.")
    except (profile_move.MoveError, OSError) as e:
        moving._drop_incoming(ticket)
        raise ApiError(400, str(e) if isinstance(e, profile_move.MoveError) else f'The files could not be written ({e.strerror or e}).')
    shown = about and {'name': str(about['profile'].get('name') or about['profile']['id'])[:120], 'created': about['created'], 'cookies': about['cookies'], 'bytes': about['bytes'],
                       'extensions': [e['name'] for e in about['extensions']], 'here': any(p.get('id') == about['profile']['id'] for p in app.load_profiles())}
    return {"success": True, "about": shown, "complete": unpack.complete}


def api_unpack_finish(req, data):
    """{"ticket": ..., "extensions": true or false}"""
    one = _incoming_one(data.get('ticket'))
    unpack = one['unpack']
    try:
        if not unpack.complete:
            raise ApiError(400, 'The file ends too early: it was not copied completely.')
        record, cookies, changes = moving.take_in_profile(unpack, data.get('extensions') is True)
    except (cookie_ops.CookieError, cdp_client.CdpError, OSError) as e:
        raise ApiError(500, f'The profile was not brought in: {getattr(e, "strerror", None) or e}')
    finally:
        moving._drop_incoming(data.get('ticket'))
    return {"success": True, "id": record['id'], "name": record['name'], "cookies": {'count': cookies['count'], 'failed': cookies['failed']}, "changes": changes,
            "extensions": len(record['customExtensions']), "profiles": with_status(app.load_profiles()), "revision": app._revision['n']}


def api_unpack_stop(req, data):
    moving._drop_incoming(str(data.get('ticket')))
    return {"success": True}


def _known_profile(pid):
    if not api_input.is_valid_profile_id(pid) or not any(p.get('id') == pid for p in app.load_profiles()):
        raise ApiError(404, 'This profile is not in the list any more.')
    return pid


def _asked_sites(value):
    if not isinstance(value, list) or any(not isinstance(s, str) or not s or len(s) > 255 for s in value):
        raise ApiError(400, 'The list of websites is damaged.')
    return {s.lower() for s in value}


def _cookie_work(what, call, *args):
    try:
        return call(*args)
    except (cookie_ops.CookieError, cdp_client.CdpError) as e:
        raise ApiError(409, str(e))
    except OSError as e:
        logger.warning(f'[Cookies] {what} failed: {e}')
        raise ApiError(500, f'The cookies could not be read ({e.strerror or e}).')


def api_windows(req, data):
    """{"ids": [...], "how": "front", "tile", "cascade" or "minimize", "screen": 0}: moves the windows of these open profiles."""
    ids, how, screen = api_input._ids(data), data.get('how'), data.get('screen', 0)
    if how not in window_layout.HOW or type(screen) is not int:
        raise ApiError(400, 'Choose how the windows are to lie.')
    if not window_layout.AVAILABLE:
        raise ApiError(501, 'Windows can only be moved on Windows.')
    pids = [info['pid'] for info in (app.running_processes.get(pid) for pid in ids) if info and info.get('pid')]
    try:
        moved = window_layout.arrange(pids, how, screen)
    except OSError as e:
        raise ApiError(500, f'The windows could not be moved ({e.strerror or e}).')
    if not moved:
        raise ApiError(409, 'No window was found. If the profile has just been started, wait a moment.')
    return {"success": True, "windows": moved}


def api_screens(req, data):
    return {"screens": window_layout.screens(), "possible": window_layout.AVAILABLE}


def api_cookies_sites(req, data):
    """?id=: which websites have cookies in this profile, and how many.  No names and no values of cookies."""
    sites = _cookie_work('reading', app.websites_with_cookies, _known_profile(req.query.get('id', '')))
    return {"success": True, "sites": sites, "total": sum(s['count'] for s in sites)}


def api_cookies_delete(req, data):
    """{"id": ..., "sites": ["example.com", ...]}: deletes the cookies of these websites and no others."""
    pid, sites = _known_profile(data.get('id')), _asked_sites(data.get('sites'))
    if not sites:
        raise ApiError(400, 'No website was chosen, so nothing was deleted.')
    deleted, left = _cookie_work('deleting', app._with_stored_cookies, pid, lambda conn: cookie_ops.delete_websites(conn, sites), (0, []))
    app._set_cookie_count(pid, len(left))
    return {"success": True, "deleted": deleted, "sites": cookie_ops.websites(left), "total": len(left)}


def api_cookies_export(req, data):
    """?id=...&sites=a.example,b.example (without `sites`: all of them)"""
    sessions.needs_password_again(req)
    profile_id, sites = req.query.get('id', ''), _asked_sites([s for s in req.query.get('sites', '').split(',') if s])
    prof_name = next((p.get('name', '') for p in app.load_profiles() if p.get('id') == profile_id), '')
    result = {"success": True, "cookies": [], "profileName": prof_name, "profileId": profile_id}
    try:
        result['cookies'] = app.export_profile_cookies(profile_id, sites)
    except (cookie_ops.CookieError, cdp_client.CdpError) as e:
        result.update(success=False, error=str(e))
    except Exception as e:
        logger.warning(f"[Cookies] export failed: {e}")
        result.update(success=False, error=f"Export failed: {e}")
    return result


def api_cookies_import(req, data):
    try:
        result = app.import_profile_cookies(data.get('id'), data.get('cookies'), data.get('mode'))
        return {"success": True, "count": result['count'], "failed": result['failed'], "errors": result['errors'],
                "persistedSession": result['persistedSession'], "removed": result['removed'], "total": result['total'], "sites": result['sites']}
    except (cookie_ops.CookieError, cdp_client.CdpError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        logger.warning(f"[Cookies] import failed: {e}")
        return {"success": False, "error": f"Import failed: {e}"}


def api_cookies_clear(req, data):
    success, err = app.clear_profile_cookies(data.get('id'))
    return {"success": True} if success else {"success": False, "error": err}


def api_proxies(req, data):
    return {"proxies": app.load_proxies(), "revision": app._revision['n']}


def api_proxies_health(req, data):
    return {"health": proxy_tests.proxy_health_cache, "checking": proxy_tests._checking.is_set(), "everySeconds": proxy_tests.PROXY_CHECK_SECONDS}


def api_proxies_save(req, data):
    proxies = api_input._checked_proxies(api_input._records(data, 'proxies'))
    app.save_proxies(proxies)
    return {"success": True, "proxies": proxies, "revision": app._revision['n']}


def api_proxies_update(req, data):
    if 'upsert' not in data and 'remove' not in data:
        raise ApiError(400, 'The request names no proxy, so nothing was saved.')
    upsert = api_input._checked_proxies(api_input._records(data, 'upsert')) if 'upsert' in data else []
    remove = data.get('remove') or []
    if not isinstance(remove, list):
        raise ApiError(400, 'The request is not valid, so nothing was saved.')
    with app._proxies_store.lock:
        merged = app.merge_records(app.load_proxies(), upsert, {str(i) for i in remove}, 'end' if data.get('position') == 'end' else 'start')
        app.save_proxies(merged)
    return {"success": True, "proxies": merged, "revision": app._revision['n']}


def api_proxies_add(req, data):
    """{"proxies": [...]}: new ones go to the end of the list.  One that is there already (same address, port and user name) is not added again: it takes over a new password and
    type.  `guessed`: nobody said the type of this one, so it does not change a known one.  Label, group and the like only fill what is empty."""
    key = lambda px: (str(px.get('ip') or '').strip().lower(), str(px.get('port') or '').strip(), str(px.get('username') or ''))
    extras = ('label', 'group', 'rotateUrl', 'tlsOnly')
    found = api_input._checked_proxies([{k: px.get(k) for k in ('type', 'ip', 'port', 'username', 'password', 'guessed') + extras} for px in api_input._records(data, 'proxies')])
    with app._proxies_store.lock:
        pool = app.load_proxies()
        known, count = {key(px): px for px in reversed(pool)}, {'fresh': 0, 'same': 0, 'updated': 0}
        changed = set()
        for px in found:
            old, password, kind, guessed = known.get(key(px)), str(px['password'] or ''), str(px['type'] or 'SOCKS5').upper(), px.pop('guessed') is True
            if old is None:
                known[key(px)] = dict(px, type=kind, username=str(px['username'] or ''), password=password, location='', latency=0)
                pool.append(known[key(px)])
                count['fresh'] += 1
                changed.add(px['id'])
                continue
            count['same'] += 1
            news = {k: v for k, v in (('password', password), ('type', '' if guessed else kind)) if v and v != old.get(k)}
            news.update({k: px[k] for k in extras if px.get(k) and not old.get(k)})
            if news:
                old.update(news)
                api_input._only_real_https(old)
                changed.add(old.get('id'))
        count['updated'] = len(changed) - count['fresh']
        if changed:
            app.save_proxies(pool)
    return {"success": True, "proxies": pool, "revision": app._revision['n'], **count}


def _proxy_line(px):
    """One line that says everything, as src/data/proxyLine.js reads it: type, login (also with : and @ in it), address."""
    code = lambda text: urllib.parse.quote(text, safe="!*'()")
    px = app.without_foreign_login(px)
    user, password, host = str(px.get('username') or ''), str(px.get('password') or ''), str(px.get('ip') or '')
    login = f"{code(user)}{':' + code(password) if password else ''}@" if user or password else ''
    return f"{str(px.get('type') or 'SOCKS5').lower()}://{login}{f'[{host}]' if ':' in host else host}:{px.get('port')}"


def api_proxies_export(req, data):
    """{"ids": [...]}: these proxies with their logins, one per line."""
    wanted = data.get('ids')
    if not isinstance(wanted, list) or not wanted:
        raise ApiError(400, 'The request names no proxy.')
    sessions.needs_password_again(req)
    lines = [_proxy_line(px) for px in app.load_proxies() if px.get('id') in wanted]
    return {"text": '\r\n'.join(lines + ['']), "count": len(lines)}


def api_proxy_password(req, data):
    """{"password": a stand-in}: the password itself, for somebody who wants to see it."""
    password = data.get('password')
    if not isinstance(password, str) or not password:
        raise ApiError(400, 'There is no password.')
    if secure_store.is_protected(password):
        raise ApiError(409, 'This password was encrypted by another Windows user and cannot be read here. Type it in again.')
    sessions.needs_password_again(req)
    return {"plain": password}


def api_proxy_new_address(req, data):
    """{"id": ...}: opens the seller's link for this proxy, and answers when it comes out at another address (or after a good minute)."""
    px = next((x for x in app.load_proxies() if x.get('id') == data.get('id')), None)
    if px is None:
        raise ApiError(404, 'This proxy is not in the list any more.')
    if not px.get('rotateUrl'):
        raise ApiError(409, 'There is no link for a new address at this proxy. Choose "Edit" and paste the one your seller gave you.')
    if secure_store.is_protected(px['rotateUrl']) or app.has_foreign_login(px):
        raise ApiError(409, app.FOREIGN_LOGIN)
    if px['id'] in proxy_tests._rotating:
        raise ApiError(409, 'This proxy is getting a new address right now.')
    proxy_tests._rotating.add(px['id'])
    try:
        return dict(proxy_tests.new_address(px), success=True)
    finally:
        proxy_tests._rotating.discard(px['id'])


def api_proxy_test(req, data):
    res = proxy_tests.test_single_proxy(data)
    proxy_tests._remember_test_results([res])
    if data.get('id'):
        proxy_tests._health_of(data, res)
    return dict(res, success=res['status'] == 'online')


def api_proxies_test_all(req, data):
    proxies = api_input._records(data, 'proxies')
    return {"success": True, "results": proxy_tests.test_all_proxies_concurrent(proxies)}


def backup_content(with_passwords):
    """What goes into a backup file: the settings of all profiles but the throw-away ones, the proxies and the templates.  Cookies and logins stay in the browser folders."""
    def plain(record):
        record = {k: dict(v) if k == 'proxy' and isinstance(v, dict) else v for k, v in record.items() if k not in ('status', 'pid')}
        for part in (record, record.get('proxy')):
            for key in ('password', 'username', 'rotateUrl'):
                if isinstance(part, dict) and key in part and (secure_store.is_protected(part[key]) or (key != 'username' and not with_passwords)):
                    part[key] = ''
        return record
    created = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    return {'ghostcoreBackup': 2, 'created': created, 'passwords': with_passwords, 'profiles': [plain(p) for p in app.load_profiles() if p.get('throwAway') is not True],
            'proxies': [plain(px) for px in app.load_proxies()], 'templates': api_input.load_templates(), 'timetable': [{k: v for k, v in e.items() if k != 'next'} for e in app.times.all()]}


def api_auto_backup(req, data):
    return dict(app.backups.state(), suggestions=auto_backup.suggestions())


def api_auto_backup_set(req, data):
    """{"folder": ..., "filePassword": ...}: the first backup is made at once.  Without a password the one that is set stays."""
    sessions.needs_password_again(req)
    folder, password = data.get('folder'), data.get('filePassword') or ''
    if not isinstance(folder, str) or not isinstance(password, str):
        raise ApiError(400, 'The request is not valid, so nothing was changed.')
    try:
        app.backups.set_up(folder, password)
    except (auto_backup.BackupError, sealed_file.SealError) as e:
        raise ApiError(400, str(e))
    return dict(app.backups.state(), success=True)


def api_auto_backup_now(req, data):
    try:
        app.backups.run()
    except auto_backup.BackupError as e:
        raise ApiError(409, str(e))
    return dict(app.backups.state(), success=True)


def api_auto_backup_off(req, data):
    app.backups.switch_off()
    return dict(app.backups.state(), success=True)


def api_backup(req, data):
    """{"filePassword": ...}: the text for a backup file, with the proxy passwords in it and encrypted.  Without a password for the file: readable, and without theirs."""
    password = data.get('filePassword') or ''
    if not isinstance(password, str) or 0 < len(password) < 8:
        raise ApiError(400, 'Use at least 8 characters for the password of the file.')
    content = backup_content(bool(password))
    if password:
        sessions.needs_password_again(req)
        try:
            salt = sealed_file.new_salt()
            content = sealed_file.seal(content, sealed_file.key_of(password, salt), salt)
        except (sealed_file.SealError, OSError) as e:
            raise ApiError(500, f'The file could not be encrypted, so nothing was saved. {e}')
    return {"file": json.dumps(content, indent=2, ensure_ascii=False)}


def api_backup_open(req, data):
    """{"file": an encrypted backup, "filePassword": ...}: what is in it."""
    try:
        return {"content": sealed_file.unseal(data.get('file'), str(data.get('filePassword') or ''))}
    except (sealed_file.SealError, OSError) as e:
        raise ApiError(400, str(e))


def api_templates(req, data):
    return {"templates": api_input.load_templates()}


def _store_templates(templates):
    app._templates_store.write(templates)
    app._changed()                                             # (another window of the dashboard then looks again)
    return {"success": True, "templates": templates, "revision": app._revision['n']}


def api_templates_save(req, data):
    """{"template": {...}}: a new one, or the new version of the one with this id."""
    if not isinstance(data.get('template'), dict):
        raise ApiError(400, 'The request holds no template, so nothing was saved.')
    new = api_input._checked_template(data['template'])
    with app._templates_store.lock:
        known = api_input.load_templates()
        if any(t['id'] != new['id'] and t['name'].casefold() == new['name'].casefold() for t in known):
            raise ApiError(409, f'There is already a template called "{new["name"]}". Choose another name.')
        changed = [new if t['id'] == new['id'] else t for t in known]
        if new not in changed:
            if len(known) >= api_input.TEMPLATES_LIMIT:
                raise ApiError(400, f'{api_input.TEMPLATES_LIMIT} templates are the most GhostCore keeps. Delete one first.')
            changed.append(new)
        return dict(_store_templates(changed), id=new['id'])


def api_templates_delete(req, data):
    """{"id": ...}.  Profiles that were made from it stay as they are."""
    with app._templates_store.lock:
        return _store_templates([t for t in api_input.load_templates() if t['id'] != data.get('id')])


def api_timetable(req, data):
    return {"entries": app.times.all()}


def api_timetable_save(req, data):
    """{"entry": {...}}: a new one, or the new version of the one with this id."""
    if not isinstance(data.get('entry'), dict):
        raise ApiError(400, 'The request holds no entry, so nothing was saved.')
    try:
        entry_id = app.times.save(data['entry'])
    except timetable.TimetableError as e:
        raise ApiError(400, str(e))
    return {"success": True, "id": entry_id, "entries": app.times.all()}


def api_timetable_delete(req, data):
    app.times.remove(data.get('id'))
    return {"success": True, "entries": app.times.all()}


def _from_library(call, *args):
    try:
        return call(*args)
    except extension_library.LibraryError as e:
        raise ApiError(400, str(e))


def api_extensions(req, data):
    return {"extensions": app.library.all()}


def api_extensions_look(req, data):
    """{"where": a link to the Chrome Web Store, an id, or a folder, .crx or .zip on this PC}: what it is and what it may do.  Nothing is added yet; the `ticket` is for that."""
    return dict(_from_library(app.library.look, data.get('where')), success=True)


def api_extensions_newer(req, data):
    """{"id": ...}: `found` is what the Web Store has now, with a ticket, or nothing when that is here already."""
    return {"success": True, "found": _from_library(app.library.look_for_newer, data.get('id'))}


def api_extensions_add(req, data):
    """{"ticket": ...}: what was looked at goes into the library, in the place of an older version of it.  The profiles get it at their next start."""
    ext_id = _from_library(app.library.add, data.get('ticket'))
    logger.info(f'[Extensions] "{ext_id}" is in the library now.')
    app._changed()
    return {"success": True, "id": ext_id, "extensions": app.library.all(), "revision": app._revision['n']}


def api_extensions_forget(req, data):
    app.library.forget(data.get('ticket'))
    return {"success": True}


def api_extensions_remove(req, data):
    """{"id": ...}: out of the library, and out of every profile and template."""
    ref = f"{extension_library.MARK}{data.get('id')}"
    _from_library(app.library.remove, data.get('id'))
    without = lambda one, key: dict(one, **{key: [e for e in one[key] if e != ref]})
    with app._profiles_lock:
        having = [without(p, 'customExtensions') for p in app.load_profiles() if ref in (p.get('customExtensions') or [])]
        if having:
            app.update_profiles(having)
    with app._templates_store.lock:
        templates = api_input.load_templates()
        if any(ref in t['extensions'] for t in templates):
            app._templates_store.write([without(t, 'extensions') for t in templates])
    logger.info(f"[Extensions] \"{data.get('id')}\" was taken out of the library and out of {len(having)} profiles.")
    app._changed()
    return {"success": True, "extensions": app.library.all(), "profiles": with_status(app.load_profiles()), "templates": api_input.load_templates(), "revision": app._revision['n']}


def _keys_of_proxies():
    """{id in the pool: its key in the counters}"""
    return {px['id']: activity_mod.proxy_key(px) for px in app.load_proxies() if isinstance(px, dict) and px.get('id')}


_used_before = {}               # profile id -> when its folder was written the last time (for profiles that were used before GhostCore kept a record)


def _last_used():
    """{profile id: when it was used the last time}; now for an open one, nothing for one that was never opened."""
    used, now, since = app.activity.all_used(), int(time.time()), app.activity.since()
    for pid in app._profile_names():
        if pid not in used:
            if pid not in _used_before:
                try:
                    _used_before[pid] = int(os.path.getmtime(os.path.join(app.get_profile_user_data_dir(pid), 'Local State')))     # the browser writes it while it runs
                except (OSError, ValueError):
                    _used_before[pid] = 0
            if 0 < _used_before[pid] < since:                     # (later: the hidden browser that reads and sets cookies wrote it)
                used[pid] = _used_before[pid]
    used.update({pid: now for pid in list(app.running_processes)})
    return used


def api_activity(req, data):
    """Traffic of every profile and saved proxy (bytes: [from the proxy, to the proxy]), where each profile came out at its last start, and when it was used the last time."""
    proxies, total = app.activity.all_traffic('proxies'), {'month': [0, 0], 'total': [0, 0], 'since': 0}
    for one in proxies.values():
        for span in ('month', 'total'):
            total[span] = [a + b for a, b in zip(total[span], one[span])]
        total['since'] = min(one['since'], total['since'] or one['since'])
    return {"traffic": {"profiles": app.activity.all_traffic('profiles'), "proxies": {pid: proxies[key] for pid, key in _keys_of_proxies().items() if key in proxies}, "all": total},
            "exits": app.activity.all_exits(), "used": _last_used()}


def api_activity_reset(req, data):
    """Set traffic counters to zero: {"profiles": [ids]}, {"proxies": [ids]} or {"all": true}.  {"exits": true} forgets the addresses."""
    if data.get('exits') is True:
        app.activity.forget_exits()
        return api_activity(req, data)
    if data.get('all') is True:
        app.activity.reset(everything=True)
        return api_activity(req, data)
    profiles, wanted = api_input._ids(data, 'profiles'), data.get('proxies') or []
    if not isinstance(wanted, list) or not (profiles or wanted):
        raise ApiError(400, 'The request names no profile and no proxy, so nothing was set to zero.')
    keys = _keys_of_proxies()
    app.activity.reset(profiles, [keys[str(i)] for i in wanted if str(i) in keys])
    return api_activity(req, data)


def _switches():
    return {k: v for k, v in app.settings.all().items() if k in app_settings.CHANGEABLE}


def api_settings(req, data):
    return {"settings": _switches()}


def api_settings_change(req, data):
    wrong = [k for k in data if k not in app_settings.CHANGEABLE]
    if wrong:
        raise ApiError(400, f'There is no setting "{str(wrong[0])[:40]}", so nothing was changed.')
    try:
        app.settings.change(data)
    except ValueError as e:
        raise ApiError(400, str(e))
    return {"success": True, "settings": _switches()}


def _unlock_with(req, ticket):
    req.extra_headers.append(('Set-Cookie', f'{sessions.UNLOCK_COOKIE}={ticket}; Path=/; HttpOnly; SameSite=Strict'))          # (gone when the browser is closed)


def api_lock_password(req, data):
    """{"old": ..., "new": ...}: sets, changes or (new: "") removes the password.  Every other browser is locked then."""
    was_set = app.dash_lock.is_set()
    try:
        _unlock_with(req, app.dash_lock.change(data.get('old'), data.get('new')))
    except dashboard_lock.LockError as e:
        raise ApiError(400, str(e))
    logger.info(f"[Lock] The dashboard {'has a password now' if not was_set else 'has another password now' if app.dash_lock.is_set() else 'has no password any more'}.")
    return {"success": True, "hasPassword": app.dash_lock.is_set()}


def api_lock_confirm(req, data):
    """{"entered": ...}: the password once more, before something secret is given out."""
    try:
        _unlock_with(req, app.dash_lock.enter(data.get('entered')))
    except dashboard_lock.LockError as e:
        raise ApiError(400, str(e))
    return {"success": True}


def api_lock_sure(req, data):
    """Would something secret be given out right now?"""
    sessions.needs_password_again(req)
    return {"success": True}


def lock_now():
    if app.dash_lock.is_set():
        app.dash_lock.lock()
        logger.info('[Lock] The dashboard is locked.')


def api_lock_now(req, data):
    if not app.dash_lock.is_set():
        raise ApiError(409, 'The dashboard has no password, so it cannot be locked. Set one on the Settings page.')
    lock_now()
    return {"success": True}


def api_scripts(req, data):
    return {"tokens": app.scripts.all()}


def api_scripts_add(req, data):
    """{"name": ..., "right": "run" or "drive"}: a token with limited rights.  Its text is in this answer and nowhere else."""
    sessions.needs_password_again(req)
    name = api_input._plain_text(data.get('name'), 60)
    try:
        token = app.scripts.add(name, data.get('right'))
    except ValueError as e:
        raise ApiError(400, str(e))
    logger.info(f'[Scripts] There is a new token for scripts: "{name}" ({data["right"]}).')
    return {"success": True, "token": token, "tokens": app.scripts.all()}


def api_scripts_remove(req, data):
    """{"id": ...}: from now on this token opens nothing."""
    if not app.scripts.remove(data.get('id')):
        raise ApiError(404, 'There is no such token any more.')
    logger.info('[Scripts] A token for scripts was taken back.')
    return {"success": True, "tokens": app.scripts.all()}


# What a script with such a token may ask, and what it gets
def limited_profiles(req, data):
    return {"profiles": [{k: p.get(k, '') for k in ('id', 'name', 'group', 'status')} for p in with_status(app.load_profiles())], "revision": app._revision['n']}


def limited_active(req, data):
    app.sweep_closed_browsers()
    return {"activePids": {pid: _shown(info) if req.limited == 'drive' else 'Active' for pid, info in list(app.running_processes.items())}, "launching": sorted(app._launching),
            "errors": {pid: {k: e[k] for k in ('text', 'at', 'ask') if k in e} for pid, e in list(app.launch_errors.items()) if e['at'] > time.time() - 600}, "revision": app._revision['n']}


def limited_launch(req, data):
    """No `accept`: a yes to another country, or to a start without the kill switch, comes from the person."""
    if data.get('automation') is True and req.limited != 'drive':
        raise ApiError(403, 'This token may start and stop profiles, but not open an automation port. Make one for that on the Settings page.')
    answer = api_launch(req, {'id': data.get('id'), 'automation': data.get('automation') is True, 'password': data.get('password')})
    return {k: v for k, v in answer.items() if k in ('success', 'alreadyRunning', 'alreadyLaunching', 'hint') or (req.limited == 'drive' and k in ('port', 'wsEndpoint'))}


LIMITED_ROUTES = {'GET': {'/api/version': api_version, '/api/profiles': limited_profiles, '/api/profiles/active': limited_active},
                  'POST': {'/api/profiles/launch': limited_launch, '/api/profiles/stop': api_stop}}


def api_resolve_geo(req, data):
    return places.resolve_ip_geolocation(req.query.get('ip', '').strip())


def _profile_from_query(req):
    prof = next((p for p in app.load_profiles() if p.get('id') == req.query.get('id', '')), None)
    if not prof or not api_input.is_valid_profile_id(prof.get('id')):
        raise ApiError(404, 'This profile does not exist any more.')
    if prof.get('throwAway') is True:
        raise ApiError(409, 'A throw-away profile is started from GhostCore, which erases it afterwards. Started from a file, its data would stay. Choose "Keep this profile" first.')
    if app.vaults.has(prof['id']):
        raise ApiError(409, 'This profile has a password. Only GhostCore can open it and encrypt it afterwards.')
    return prof


def api_prepare_cli(req, data):
    prof = _profile_from_query(req)
    made = launcher_bat.build_launcher(prof)
    path = os.path.join(made['userDataDir'], 'launch.bat')
    with open(path, 'w', encoding='utf-8', newline='') as f:         # newline='': the text has its Windows line ends already
        f.write(made['bat'])
    made.pop('bat')
    return dict(made, success=True, launcherPath=path)


def api_download_launcher(req, data):
    prof = _profile_from_query(req)
    body = launcher_bat.build_launcher(prof)['bat'].encode('utf-8')
    plain = re.sub(r'[^A-Za-z0-9._-]+', '_', str(prof.get('name') or '')).strip('_')[:60] or 'profile'
    full = urllib.parse.quote(f"launch_{launcher_bat._one_line(prof.get('name'))[:60] or 'profile'}.bat", safe='')
    req.send_response(200)
    req.send_header('Content-Type', 'application/x-bat')
    req.send_header('Content-Length', str(len(body)))
    req.send_header('Content-Disposition', f"attachment; filename=\"launch_{plain}.bat\"; filename*=UTF-8''{full}")
    req.end_headers()
    req.wfile.write(body)


def api_chromium_versions(req, data):
    if req.query.get('query'):
        versions = setup.search_all_specific_versions(req.query['query'][:40])
    elif req.query.get('series'):
        versions = setup.fetch_series_releases(req.query['series'][:10])
    else:
        versions = setup.fetch_latest_releases(3)
    current = app.get_chrome_executable()
    return {"versions": versions, "availableSeries": setup.get_all_available_series(), "listFrom": setup.release_source(), "previousEngine": setup.has_previous_engine(), "chromeAvailable": current is not None, "chromePath": current,
            "installState": engine_updates.chromium_install_state}


def api_chromium_status(req, data):
    current = app.get_chrome_executable()
    return {"chromeAvailable": current is not None, "chromePath": current, "installState": engine_updates.chromium_install_state}


def api_engine_news(req, data):
    return engine_updates.engine_news()


def api_engine_look(req, data):
    engine_updates.look_for_engine(now=True)
    return engine_updates.engine_news()


def api_engine_later(req, data):
    """Not now: the notice about this version stays away for three days."""
    app.settings.change({'engineLater': str(data.get('version') or ''), 'engineLaterUntil': int(time.time()) + engine_updates.ENGINE_LATER_SECONDS})
    return engine_updates.engine_news()


def api_kill_switch(req, data):
    return shield.kill_switch()


def api_kill_switch_change(req, data):
    """{"on": true | false}: Windows asks the person for administrator rights; the answer to this request does not wait for that (see `busy`)."""
    if not isinstance(data.get('on'), bool):
        raise ApiError(400, 'The request does not say whether the kill switch is to be on, so nothing was changed.')
    shield.switch_kill_switch(data['on'])
    return shield.kill_switch()


def api_kill_switch_test(req, data):
    if not shield.kill_switch()['on']:
        raise ApiError(409, 'The kill switch is off, so there is nothing to test.')
    shield._in_the_background('testing', shield._test_kill_switch)
    return shield.kill_switch()


def api_engine_rollback(req, data):
    return engine_updates.roll_back_engine()


def api_install_chromium(req, data):
    engine_updates.start_engine_install(data.get('version'))
    return {"success": True, "message": "Chromium download started"}


def api_restart(req, data):
    """Start the GhostCore that lies in the folder now.  It takes the place of this one (hand_over) and opens no page of its own: the one that asked goes on."""
    if tray_icon._icon['tray'] is None:
        raise ApiError(409, 'GhostCore runs in a window of its own. Close that window, then start it again with start.bat.')
    if app.running_processes or app._launching:
        raise ApiError(409, 'A profile is open. Stop it first: a new GhostCore only takes over when none is open.')
    if check_run.checking() or engine_updates.chromium_install_state.get('status') in engine_updates.ENGINE_BUSY or moving._incoming:
        raise ApiError(409, 'GhostCore is busy right now (a check, a browser engine or a profile from another PC). Try again when that is finished.')
    logger.info('[GhostCore] Starts again, because the dashboard asked for it.')
    start_in_tray = os.path.join(app.BASE_DIR, 'tools', 'start_in_tray.py')
    subprocess.Popen([sys.executable, start_in_tray, '--no-browser'], cwd=app.BASE_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     **({'creationflags': subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == 'win32' else {'start_new_session': True}))
    return {"success": True}


def _token_only(req):
    if not sessions._token_matches(req.headers.get('X-GhostCore-Token')):
        raise ApiError(403, 'Only GhostCore itself may ask this.')


def api_login_code(req, data):
    _token_only(req)
    return {"app": "GhostCore", "build": app.BUILD, "running": len(app.running_processes) + len(app._launching), "code": sessions.new_login_code()}


def api_quit(req, data):
    """Used by a newer GhostCore that takes over: ends this server (open browsers stay open)."""
    _token_only(req)
    logger.info('[GhostCore] A newer GhostCore takes over; this one ends.')
    tray_icon.end_program(False)
    return {"success": True}


def api_exit(req, data):
    """{"close": true}: ends GhostCore and closes the open browsers.  Without `close` they stay open, but load nothing new until GhostCore runs again."""
    threading.Thread(target=lambda: (time.sleep(0.5), tray_icon.end_program(data.get('close') is True)), daemon=True).start()          # (the answer goes out first)
    return {"success": True}


def api_logout(req, data):
    req.extra_headers.append(('Set-Cookie', f'{sessions.SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'))
    return {"success": True}


GET_ROUTES = {
    '/api/version': api_version,
    '/api/host': api_host,
    '/api/profiles': api_profiles,
    '/api/profiles/active': api_profiles_active,
    '/api/profiles/diagnostics': api_profiles_diagnostics,
    '/api/profiles/check': api_check,
    '/api/profiles/bin': api_bin,
    '/api/profiles/leftovers': api_leftovers,
    '/api/profiles/pack/problem': api_pack_problem,
    '/api/profiles/cookies/export': api_cookies_export,
    '/api/profiles/cookies/sites': api_cookies_sites,
    '/api/system/screens': api_screens,
    '/api/profile/prepare-cli': api_prepare_cli,
    '/api/profile/download-launcher': api_download_launcher,
    '/api/profile/resolve-proxy-geo': api_resolve_geo,
    '/api/proxies': api_proxies,
    '/api/proxies/health': api_proxies_health,
    '/api/templates': api_templates,
    '/api/extensions': api_extensions,
    '/api/timetable': api_timetable,
    '/api/auto-backup': api_auto_backup,
    '/api/system/chromium-versions': api_chromium_versions,
    '/api/system/chromium-status': api_chromium_status,
    '/api/system/engine-news': api_engine_news,
    '/api/system/kill-switch': api_kill_switch,
    '/api/system/report': api_report,
    '/api/settings': api_settings,
    '/api/scripts': api_scripts,
    '/api/activity': api_activity,
}
POST_ROUTES = {
    '/api/host/refresh': api_host_refresh,
    '/api/profiles/save': api_profiles_save,
    '/api/profiles/update': api_profiles_update,
    '/api/profiles/delete': api_profiles_delete,
    '/api/profiles/bin/restore': api_bin_restore,
    '/api/profiles/bin/erase': api_bin_erase,
    '/api/profiles/leftovers/erase': api_leftovers_erase,
    '/api/profiles/password': api_profile_password,
    '/api/profiles/launch': api_launch,
    '/api/profiles/stop': api_stop,
    '/api/profiles/windows': api_windows,
    '/api/profiles/check': api_check_start,
    '/api/profiles/check/stop': api_check_stop,
    '/api/profiles/pack': api_pack,
    '/api/profiles/unpack/start': api_unpack_start,
    '/api/profiles/unpack/finish': api_unpack_finish,
    '/api/profiles/unpack/stop': api_unpack_stop,
    '/api/profiles/cookies/import': api_cookies_import,
    '/api/profiles/cookies/clear': api_cookies_clear,
    '/api/profiles/cookies/delete': api_cookies_delete,
    '/api/proxies/save': api_proxies_save,
    '/api/proxies/update': api_proxies_update,
    '/api/proxies/add': api_proxies_add,
    '/api/proxies/export': api_proxies_export,
    '/api/proxies/test-all': api_proxies_test_all,
    '/api/proxy/password': api_proxy_password,
    '/api/proxy/new-address': api_proxy_new_address,
    '/api/proxy/test': api_proxy_test,
    '/api/backup': api_backup,
    '/api/auto-backup': api_auto_backup_set,
    '/api/auto-backup/now': api_auto_backup_now,
    '/api/auto-backup/off': api_auto_backup_off,
    '/api/backup/open': api_backup_open,
    '/api/templates/save': api_templates_save,
    '/api/templates/delete': api_templates_delete,
    '/api/timetable/save': api_timetable_save,
    '/api/timetable/delete': api_timetable_delete,
    '/api/extensions/look': api_extensions_look,
    '/api/extensions/newer': api_extensions_newer,
    '/api/extensions/add': api_extensions_add,
    '/api/extensions/forget': api_extensions_forget,
    '/api/extensions/remove': api_extensions_remove,
    '/api/system/install-chromium': api_install_chromium,
    '/api/system/engine-rollback': api_engine_rollback,
    '/api/system/engine-look': api_engine_look,
    '/api/system/engine-later': api_engine_later,
    '/api/system/kill-switch': api_kill_switch_change,
    '/api/system/kill-switch/test': api_kill_switch_test,
    '/api/settings': api_settings_change,
    '/api/scripts/add': api_scripts_add,
    '/api/scripts/remove': api_scripts_remove,
    '/api/lock/password': api_lock_password,
    '/api/lock/confirm': api_lock_confirm,
    '/api/lock/sure': api_lock_sure,
    '/api/lock/now': api_lock_now,
    '/api/activity/reset': api_activity_reset,
    '/api/system/quit': api_quit,
    '/api/system/exit': api_exit,
    '/api/system/restart': api_restart,
    '/api/session/login-code': api_login_code,
    '/api/session/logout': api_logout,
}
RAW_ROUTES = {                       # the body is not JSON but the thing itself
    '/api/profiles/unpack/part': api_unpack_part,
    '/api/import/read': api_import_read,
}
