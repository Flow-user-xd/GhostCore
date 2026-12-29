"""A whole profile into a file (.gcprofile) and out of it again.  The file itself: profile_move.py."""
import logging
import os
import secrets
import shutil
import threading
import time

import api_input
import cdp_client
import cookie_ops
import erasing
import profile_move
import profile_rules
import stealth_engine
from errors import ApiError

logger = logging.getLogger('GhostCore')
app = None                     # server.py, what all parts share: it puts itself here when it is loaded


_incoming = {}                     # ticket -> {'unpack', 'at', 'n'}: profiles that are being brought in; the dashboard sends the decrypted stream piece by piece
_incoming_lock = threading.Lock()
INCOMING_SECONDS = 1200            # one that nobody goes on with is dropped
# What a profile from outside may bring with it.  Its extensions come as folders of their own; an open door (automation port, private addresses) stays closed until the person opens it here.
_MOVED_KEYS = {'id', 'name', 'group', 'notes', 'tags', 'os', 'browser', 'useragent', 'resolution', 'hardware', 'proxy', 'storage', 'startUrl', 'keepCache', 'fingerprintSeed', 'canvasSeed',
               'acceptLanguage', 'locale', 'timezone', 'lat', 'lng', 'saver'}


def pack_profile(profile, close_it):
    """(what is in it, the stream) for one profile.  The caller holds its lock until the stream is read to the end.  `close_it`: an open browser may be closed for this; it hands
    out its cookies first, because many logins end with the browser."""
    pid = profile['id']
    folder = app.get_profile_user_data_dir(pid)
    app.sweep_closed_browsers()
    is_open = lambda: pid in app.running_processes or cdp_client.find_running_browser(folder)
    if app.vaults.has(pid) and not is_open():
        raise ApiError(409, 'This profile has a password, and its data is encrypted while it is closed. Launch it first, then it can be packed.')
    if pid in app._launching or (is_open() and not close_it):
        raise ApiError(409, 'The browser of this profile is open, so its files change all the time. Stop it first.', open=True)
    try:
        cookies = app.export_profile_cookies(pid)
    except (cookie_ops.CookieError, cdp_client.CdpError) as e:
        raise ApiError(409, f'The cookies could not be read, so nothing was packed. {e}')
    if is_open():
        app.stop_profile(pid)
        if is_open():
            raise ApiError(409, 'The browser of this profile could not be closed, so nothing was packed.', open=True)
    record = {k: v for k, v in profile.items() if k in _MOVED_KEYS}
    if isinstance(record.get('proxy'), dict):
        record['proxy'] = app.without_foreign_login(record['proxy'])
    own, _notes = stealth_engine.usable_extensions(profile.get('customExtensions'), folder)
    extensions = [profile_move.own_extension(f) for f in own] + profile_move.installed_extensions(folder)
    files = profile_move.files_of(folder)
    about = {'profile': record, 'engine': stealth_engine.get_installed_chromium_version()[1], 'created': int(time.time()), 'cookies': len(cookies), 'bytes': sum(size for _r, _p, size in files),
             'extensions': [{'name': e['name'], 'id': e['id']} for e in extensions]}
    logger.info(f"[Move] '{pid}' is packed: {len(files)} files, {about['bytes'] // 1048576} MB, {len(cookies)} cookies, {len(extensions)} extensions.")
    return about, profile_move.pack(about, cookies, files, extensions)


def _drop_incoming(ticket=None):
    """Forget one, or all that nobody goes on with."""
    with _incoming_lock:
        gone = [_incoming.pop(t) for t in list(_incoming) if t == ticket or time.time() - _incoming[t]['at'] > INCOMING_SECONDS]
    for one in gone:
        one['unpack'].close()


def _machine_of(profile):
    hw, res = profile.get('hardware') or {}, profile.get('resolution') or {}
    card = profile_rules.gpu_spec(hw.get('webGlVendor'), hw.get('webGlRenderer'))
    return {'graphics card': card.name if card else str(hw.get('webGlRenderer'))[:80], 'CPU threads': hw.get('cpuCores'), 'memory': f"{hw.get('memoryGb')} GB",
            'screen': f"{res.get('width')} x {res.get('height')}", 'system': profile.get('os')}


def _place_for(record):
    """The folder for a profile that is brought in.  It keeps its id when that is free here; another id must not change its canvas and audio noise."""
    ids, old = {p.get('id') for p in app.load_profiles()} | erasing.binned_ids(), record.get('id')
    seed = record.get('fingerprintSeed') or record.get('canvasSeed') or old
    for new in (old, f'prof-{int(time.time() * 1000)}-{secrets.token_hex(3)}'):
        if api_input.is_valid_profile_id(new) and new not in ids:
            folder = stealth_engine.resolve_user_data_dir(app.PROFILES_BASE_DIR, new, record.get('name'))
            if not os.path.exists(folder):
                if new != old:
                    record.update(id=new, fingerprintSeed=str(seed)[:200])
                return folder
    raise ApiError(409, 'There is no free place for this profile. Try again.')


def take_in_profile(unpack, with_extensions):
    """The unpacked files become a profile of this GhostCore.  Either all of it is there afterwards, or nothing."""
    record = {k: v for k, v in unpack.about['profile'].items() if k in _MOVED_KEYS}
    if isinstance(record.get('proxy'), dict):
        record['proxy'].pop('privateNetwork', None)
    folder = _place_for(record)
    api_input._checked_profiles([record])
    known, stored = unpack.about['extensions'], os.path.join(unpack.folder, profile_move.EXTENSIONS_FOLDER)
    if not with_extensions:
        shutil.rmtree(profile_move.long_path(stored), ignore_errors=True)
    os.makedirs(os.path.join(unpack.folder, 'Default'), exist_ok=True)
    for attempt in range(12):
        try:
            os.rename(unpack.folder, folder)
            break
        except OSError:
            if attempt == 11:
                raise
            time.sleep(0.5)                                             # a virus scanner looks at the new files
    try:
        stealth_engine.remember_folder_owner(folder, record['id'])
        record['customExtensions'] = []
        for n, e in enumerate(known if with_extensions else []):
            place = os.path.join(folder, profile_move.extension_place(known, n))
            if os.path.isfile(os.path.join(place, 'manifest.json')):
                record['customExtensions'].append(place)
                if e['id'] and e['id'] not in profile_move.extension_ids(place):
                    profile_move.rename_data(folder, e['id'], profile_move.extension_ids(place)[0])
        before = _machine_of(record)
        app.update_profiles([record])
        after = _machine_of(record)
        cookies = app.import_profile_cookies(record['id'], unpack.cookies)
    except Exception:
        app.update_profiles(remove=[record['id']], for_good=[record['id']])
        shutil.rmtree(profile_move.long_path(folder), ignore_errors=True)
        raise
    logger.info(f"[Move] '{record['id']}' was brought in: {unpack.files} files, {cookies['count']} cookies ({cookies['failed']} refused), {len(record['customExtensions'])} extensions.")
    return record, cookies, [f'{what}: {before[what]} \u2192 {after[what]}' for what in before if before[what] != after[what]]
