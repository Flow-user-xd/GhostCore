"""GhostCore's local server: the dashboard, its API, and everything that starts and stops browsers.

It listens on this PC only (127.0.0.1 and ::1) unless GHOSTCORE_ALLOW_LAN=1, answers nobody without a login, and never serves a file
that is not part of the dashboard.  README.md has the list of API calls; SECURITY.md says what is protected against what.
"""
import hashlib
import hmac
import http.client
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

import activity as activity_mod
import api
import api_input
import app_settings
import auto_backup
import cdp_client
import check_run
import cookie_ops
import dashboard_lock
import data_saver
import engine_updates
import erasing
import extension_library
import firewall
import geo_lookup
import host_info
import launcher_bat
import moving
import places
import profile_check
import profile_rules
import proxy_tests
import script_access
import secure_store
import sessions
import shield
import stand_in
import stealth_engine
import store as store_mod
import timetable
import tray
import tray_icon
import vault
import web

# The parts of the server.  What they share (the lists, the open browsers, the settings) stands in this file, and each of them reaches it as `app`.  This comes before anything
# else, because some of it is made with their help.
PARTS = (api, api_input, check_run, engine_updates, erasing, launcher_bat, moving, places, proxy_tests, sessions, shield, tray_icon, web)
for _part in PARTS:
    _part.app = sys.modules[__name__]

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------------------------- log
API_TOKEN = ''            # set further down; known here so that nothing can ever write it into the log
_SECRET_IN_TEXT = re.compile(r'(gc_token=|gc_login=|X-GhostCore-Token:\s*)[^&\s"\']+', re.I)


def mask_secrets(text):
    """Access codes never reach the log or the console, whatever the line was about."""
    text = _SECRET_IN_TEXT.sub(r'\1***', str(text))
    return text.replace(API_TOKEN, '***') if API_TOKEN else text


class _MaskSecrets(logging.Filter):
    def filter(self, record):
        message = record.getMessage()
        masked = mask_secrets(message)
        if masked != message:
            record.msg, record.args = masked, ()
        return True


LOG_FILE = os.path.join(BASE_DIR, 'ghostcore.log')
logger = logging.getLogger("GhostCore")
logger.setLevel(logging.INFO)


def _log_to(handler):
    handler.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s'))
    handler.addFilter(_MaskSecrets())
    logger.addHandler(handler)


def log_to_file():
    """ghostcore.log, for a GhostCore that really runs.  Whoever only imports this module (the tests) must not leave a trace in the person's log."""
    if not any(isinstance(h, RotatingFileHandler) for h in logger.handlers):
        _log_to(RotatingFileHandler(LOG_FILE, maxBytes=5*1024*1024, backupCount=3, encoding='utf-8', delay=True))


if not logger.handlers:
    _log_to(logging.StreamHandler(sys.stdout))

# ---------------------------------------------------------------------------------------------- settings
try:
    PORT = int(os.environ.get('GHOSTCORE_PORT', '3000'))
except ValueError:
    PORT = 3000
if not (1024 <= PORT <= 65535):
    PORT = 3000
PROFILES_FILE = os.path.join(BASE_DIR, 'profiles.json')
PROXIES_FILE = os.path.join(BASE_DIR, 'proxies.json')
TEMPLATES_FILE = os.path.join(BASE_DIR, 'templates.json')
BIN_FILE = os.path.join(BASE_DIR, 'recycle_bin.json')
PROFILES_BASE_DIR = stealth_engine.PROFILES_DIR            # one folder per profile: <id>_<name>
settings = app_settings.Settings(os.path.join(BASE_DIR, 'settings.json'), logger)
activity = activity_mod.Activity(None, logger)             # traffic, and where each profile came out the last time.  main() gives it its file: who only imports this module (the tests) leaves the numbers alone


def get_chrome_executable():
    """The browser engine to use: the portable one first, then an installed Chrome / Brave / Chromium / Edge."""
    global CHROME_EXEC
    CHROME_EXEC = next((p for p in stealth_engine.BROWSER_CANDIDATES if os.path.exists(p)), None)
    if CHROME_EXEC:
        stealth_engine.CHROME_EXEC = CHROME_EXEC
    return CHROME_EXEC


CHROME_EXEC = get_chrome_executable()

# ---------------------------------------------------------------------------------------------- open browsers
# profile id -> { id, pid, line (the private line to the browser) or port (its DevTools port: only with the automation port switched on), bridge (ProxyBridge or None),
#                 user_data_dir, name, ws_path, started_at, notes, warnings, exit (the address websites see, if known), engine (the browser program) }
running_processes = {}
launch_errors = {}             # profile id -> { text, at }: why the last start failed, for the dashboard


def way_to(info):
    """How the browser of this entry is reached: its private line or its port; None when it cannot be reached."""
    return info.get('line') or info.get('port')


def is_port_open(port):
    """Check if a local TCP port is currently open and listening."""
    try:
        with socket.create_connection(('127.0.0.1', int(port)), timeout=0.5):
            return True
    except (OSError, ValueError, TypeError):
        return False


STARTUP_GRACE_SECONDS = 45


def _process_entry_dead(info):
    """True when a tracked browser is really gone. A browser that was started moments ago has not opened its
    debugging port yet, so a closed port only counts after a grace period (the process id is the faster signal)."""
    if not isinstance(info, dict):
        return False
    pid = info.get('pid')
    if isinstance(pid, int) and not cdp_client.pid_alive(pid):
        return True
    if info.get('line') is not None:
        return not isinstance(pid, int) and info['line'].closed.is_set()          # (the line ends a moment before the process does)
    port = info.get('port')
    if port and not is_port_open(port):
        return (time.time() - info.get('started_at', 0)) > STARTUP_GRACE_SECONDS
    return False


def count_traffic(bridge, profile_id, proxy):
    """What goes through this proxy connection is added to the counters of the profile and of the proxy."""
    if bridge is not None and hasattr(bridge, 'set_meter'):
        key = activity_mod.proxy_key(proxy)
        bridge.set_meter(lambda down, up: activity.add(profile_id, key, down, up))


geo_lookup.on_traffic = lambda proxy, down, up: activity.add('', activity_mod.proxy_key(proxy), down, up)        # tests and lookups are paid for too


def _forget_process(profile_id):
    """The browser is gone (closed by the person, crashed, stopped): end everything that only existed for it."""
    info = running_processes.pop(profile_id, None)
    if not isinstance(info, dict):
        return
    activity.closed(profile_id)
    stealth_engine.stop_supervisor(way_to(info))
    if info.get('bridge') is not None:
        try:
            info['bridge'].stop()                    # its local port would stay open, with the proxy login behind it, until GhostCore ends
        except Exception as e:
            logger.warning(f"[Stop] The proxy connection could not be closed: {e}")
    if info.get('user_data_dir'):
        cdp_client.remove_runtime_marker(info['user_data_dir'])
    erasing.throw_away(profile_id)
    erasing.encrypt_again(profile_id)


def sweep_closed_browsers():
    for pid, info in list(running_processes.items()):
        if _process_entry_dead(info):
            _forget_process(pid)


# ---------------------------------------------------------------------------------------------- checks
def proxy_address_problem(ip, port):
    """Why this proxy address cannot be used, in words, or '' when it is fine."""
    ip, port = str(ip or '').strip(), str(port or '').strip()
    if not ip:
        return 'The proxy address is missing.'
    if not places._LOOKUP_NAME_RE.match(ip.strip('[]')):
        return f'"{ip[:60]}" is not a proxy address (an IP address or a host name without spaces, slashes or login).'
    if not (port.isdigit() and 1 <= int(port) <= 65535):
        return f'The proxy port "{port[:20]}" is not valid. It must be a number from 1 to 65535.' if port else 'The proxy port is missing.'
    return ''


def validate_launch_inputs(profile_dict):
    """Validates inputs before launching Chrome."""
    res = profile_dict.get('resolution') or {}
    try:
        w = int(res.get('width', 1920))
        h = int(res.get('height', 1080))
        if w < 100 or w > 7680 or h < 100 or h > 4320:
            return False, "Resolution dimensions must be between 100x100 and 7680x4320."
    except (TypeError, ValueError, AttributeError):
        return False, "Resolution width/height must be integers."

    proxy = profile_dict.get('proxy') or {}
    if proxy.get('enabled'):
        # The switch is on, so the person expects a proxy.  An empty address used to start the browser WITHOUT one, from the real address.
        problem = proxy_address_problem(proxy.get('ip'), proxy.get('port'))
        if problem:
            return False, problem + ' This profile is set to use a proxy, so it was not started without one.'
    return True, None


def _default_profiles(host=None):
    """The two profiles a fresh install starts with: a laptop and a desktop that THIS PC can honestly claim to be (built from the
    first fitting machine of each kind in profile_rules.PRESETS, so they follow the same rules as every other profile)."""
    out = []
    fits = profile_rules.fitting_presets(host) or list(profile_rules.PRESETS)
    if settings.get('strictGpu'):
        fits = profile_rules.related_presets(host, fits)[0]
    picks = []
    for cats in (('Laptops & ultrabooks', 'Gaming & creator laptops'), ('Desktops & workstations',)):
        found = next((p for p in fits if p.category in cats), None) or fits[0]
        if found not in picks:
            picks.append(found)
    major = str(stealth_engine.get_installed_chromium_version()[0])
    for i, preset in enumerate(picks, 1):
        hw = profile_rules.profile_from_preset(preset, host)
        gpu = profile_rules.GPU_BY_KEY[preset.gpu]
        out.append({
            "id": "prof-%d" % i,
            "name": profile_rules.preset_name(preset, host),
            "tags": [hw['os'], gpu.short if hasattr(gpu, 'short') and gpu.short else preset.gpu, "Stealth"],
            "status": "stopped",
            "os": hw['os'],
            "browser": "Chrome " + major,
            "useragent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/%s.0.0.0 Safari/537.36" % major,
            "resolution": hw['resolution'],
            "hardware": hw['hardware'],
            "proxy": {"enabled": False, "type": "SOCKS5", "ip": "", "port": "", "location": "Direct Network", "timezone": "", "webrtc": profile_rules.WEBRTC_DEFAULT},
            "storage": {"cookiesCount": 0, "hasSession": False}
        })
    return out


# ---------------------------------------------------------------------------
# Storage: one JsonStore per file (lock, atomic write, rotating backups, recovery).
# ---------------------------------------------------------------------------
_profiles_store = store_mod.get_store(PROFILES_FILE, logger)
_proxies_store = store_mod.get_store(PROXIES_FILE, logger)
_templates_store = store_mod.get_store(TEMPLATES_FILE, logger)
_bin_store = store_mod.get_store(BIN_FILE, logger)
_profiles_lock = _profiles_store.lock
times = timetable.Timetable(os.path.join(BASE_DIR, 'timetable.json'), lambda pid: api_input.is_valid_profile_id(pid), logger)
library = extension_library.Library(os.path.join(BASE_DIR, 'extension_library'), lambda: stealth_engine.get_installed_chromium_version()[1], logger)
stealth_engine.library = library


def _sync_profile_browser_version(data):
    """Keep every profile's UA and browser label in step with the installed Chromium. In memory only:
    reading never rewrites the file (the next normal save stores the update)."""
    try:
        major_v, full_v = stealth_engine.get_installed_chromium_version()
        if not (major_v and full_v):
            return
        for p in data:
            old_ua = p.get('useragent', '')
            if old_ua and 'Chrome/' in old_ua:
                p['useragent'] = re.sub(r'Chrome/\d+\.\d+\.\d+\.\d+', f'Chrome/{major_v}.0.0.0', old_ua)
            if p.get('browser'):
                p['browser'] = f"Chrome {major_v}"
    except Exception as e:
        logger.error(f"Failed to sync profile UAs: {e}")


_windows_converted_logged = set()


def _convert_to_windows(data):
    """GhostCore only supports Windows profiles.  A profile saved by an older version with a macOS / Linux / mobile claim is
    converted in memory (the next save stores it) and the change is logged once per profile."""
    try:
        import os_support
        for p in data:
            reasons = os_support.to_windows(p)
            if reasons and p.get('id') not in _windows_converted_logged:
                _windows_converted_logged.add(p.get('id'))
                logger.warning("[Profiles] '%s' used an unsupported system (%s); GhostCore only supports Windows, so it now runs as Windows 11.",
                               p.get('name', p.get('id')), ', '.join(reasons))
    except Exception as e:
        logger.error(f"Failed to convert non-Windows profiles: {e}")


def _with_family(host):
    """... and to which family its graphics card belongs (['amd', 'rdna-2']): the dashboard cannot work that out by itself."""
    return dict(host, family=list(profile_rules.host_family(host))) if host else host


def _host(wait=0.0):
    """What this PC really is (host_info): threads, memory, screen, scale, Windows version.  Never raises."""
    try:
        return _with_family(host_info.limits(CHROME_EXEC, wait=wait))
    except Exception as e:
        logger.warning(f"[Host] {e}")
        return None


_repaired_logged = set()


def _repair_profiles(data, host=None, log=True):
    """Make every profile claim one believable machine this PC can honestly be (profile_rules.normalize_profile): a real GPU string
    with its vendor derived from it, threads / memory / screen / system that fit the GPU class and this PC, never more threads or
    memory than this PC has.  In memory only: reading never rewrites the file, the next save stores the repair.  Returns the notes
    per profile id."""
    if host is None:
        host = _host()
    out = {}
    for p in data:
        try:
            notes = profile_rules.normalize_profile(p, host)
        except Exception as e:
            logger.error(f"[Profiles] hardware check failed for {p.get('id')}: {e}")
            continue
        if notes:
            out[p.get('id')] = notes
            key = (p.get('id'), tuple(notes))
            if log and key not in _repaired_logged:
                _repaired_logged.add(key)
                logger.info("[Profiles] '%s' repaired: %s", p.get('name'), '; '.join(notes))
    return out


_NO_PROFILES_FILE = object()


def load_profiles():
    # The two starter profiles are for a FRESH install only (no profiles.json, or nothing readable and no backup).  A saved empty list
    # means the person deleted every profile on purpose: it stays empty, also after a restart.
    data = _profiles_store.read(default=_NO_PROFILES_FILE)
    if data is _NO_PROFILES_FILE:
        data = _default_profiles(_host())
    elif not isinstance(data, list):
        data = []
    secure_store.reveal_all(data)
    _convert_to_windows(data)
    _sync_profile_browser_version(data)
    _repair_profiles(data)
    return data


def update_profile_record(profile_id, fn):
    """Read-modify-write one profile under the store lock. Returns False when the profile does not exist."""
    with _profiles_lock:
        profiles = load_profiles()
        target = next((p for p in profiles if p.get('id') == profile_id), None)
        if target is None:
            return False
        fn(target)
        _profiles_store.write(secure_store.protect_all(profiles))
        _changed()
    return True

def prepare_profiles(profiles_data):
    """Everything a profile needs before it is stored: Windows only, one believable machine, the place of its proxy looked up."""
    # Windows only: a profile coming from an older dashboard tab may still carry a macOS / Linux claim
    _convert_to_windows(profiles_data)
    # One believable machine per profile: real GPU string (vendor derived from it), threads / memory / screen / system that fit the
    # GPU class and never exceed this PC.  The dashboard applies the same rules; this is the one that cannot be skipped.
    _repair_profiles(profiles_data, _host(wait=5.0))
    # Location, time zone and languages of profiles with a proxy, looked up side by side (each lookup can take seconds)
    proxied = [p['proxy'] for p in profiles_data if isinstance(p.get('proxy'), dict) and p['proxy'].get('enabled') and p['proxy'].get('ip')]
    places._look_up_locations({str(px.get('ip')).strip() for px in proxied})
    for proxy in proxied:
        places._fill_in_location(proxy)


# Counts up with every change of the profile list or the proxy pool.  An open dashboard compares it at every poll, so a second tab shows the
# change instead of writing its old list over it.
_revision = {'n': int(time.time())}
_revision_lock = threading.Lock()


def _changed():
    with _revision_lock:
        _revision['n'] += 1
        return _revision['n']


def _store_profiles(profiles, before, for_good=()):
    """Write the list (the lock is held).  What leaves it goes into the recycle bin, except `for_good` and throw-away profiles; what is in it is not in the bin any more."""
    ids = {p.get('id') for p in profiles}
    gone = [p for p in before if p.get('id') not in ids and p.get('id') not in for_good and p.get('throwAway') is not True and api_input.is_valid_profile_id(p.get('id'))]
    if gone:
        erasing._change_bin(add=gone)                                # (first: whatever happens now, it is in one of the two)
    _profiles_store.write(secure_store.protect_all(profiles))
    erasing._change_bin(drop=ids | set(for_good))
    _changed()


def save_profiles(profiles_data):
    """Replace the whole list."""
    prepare_profiles(profiles_data)
    with _profiles_lock:
        _store_profiles(profiles_data, load_profiles())


def merge_records(current, upsert, remove=(), position='start'):
    """`current` with the records of `upsert` put in place of the ones with the same id (new ones at the start or the end) and `remove` left out."""
    changed = {r['id']: r for r in upsert}
    known = {r.get('id') for r in current}
    kept = [changed.get(r.get('id'), r) for r in current if r.get('id') not in remove]
    new = [r for r in changed.values() if r['id'] not in known and r['id'] not in remove]
    return new + kept if position == 'start' else kept + new


def update_profiles(upsert=(), remove=(), position='start', for_good=()):
    """Change some profiles and leave every other one exactly as it is stored now (also what another tab saved a second ago).  `for_good`: the ones of `remove` that do not go into the
    recycle bin."""
    prepare_profiles(upsert)
    with _profiles_lock:
        before = load_profiles()
        merged = merge_records(before, upsert, set(remove), position)
        _store_profiles(merged, before, for_good)
    return merged


FOREIGN_LOGIN = 'The saved login of this proxy was encrypted by another Windows user and cannot be read here. Type it in again.'


def has_foreign_login(proxy):
    """Sealed by another Windows user, or on another PC: of no use to anybody here."""
    return any(secure_store.is_protected(proxy.get(k)) for k in ('username', 'password'))


def without_foreign_login(proxy):
    return dict(proxy, username='', password='') if has_foreign_login(proxy) else proxy


def load_proxies():
    data = _proxies_store.read(default=[])
    return secure_store.reveal_all(data) if isinstance(data, list) else []

def save_proxies(proxies_data):
    with _proxies_store.lock:
        _proxies_store.write(secure_store.protect_all(proxies_data))
        _changed()


# Per-profile locks: launch, stop and cookie work on the same profile never overlap.
_profile_locks = {}
_profile_locks_guard = threading.Lock()


def profile_lock(profile_id):
    with _profile_locks_guard:
        lock = _profile_locks.get(profile_id)
        if lock is None:
            lock = _profile_locks[profile_id] = threading.RLock()
        return lock


def get_profile_user_data_dir(profile_id):
    """The folder that belongs to exactly this profile (never a sibling), or None for an invalid id.
    Same rule the launcher uses, so cookie work always lands in the folder the browser will open."""
    if not api_input.is_valid_profile_id(profile_id):
        return None
    name = None
    try:
        prof = next((p for p in load_profiles() if p.get('id') == profile_id), None) or next((e['profile'] for e in erasing.load_bin() if e['profile']['id'] == profile_id), None)
        name = prof.get('name') if prof else None
    except Exception:
        pass
    path = stealth_engine.resolve_user_data_dir(PROFILES_BASE_DIR, profile_id, name)
    base = os.path.realpath(PROFILES_BASE_DIR)
    if os.path.commonpath([os.path.realpath(path), base]) != base:
        return None
    return path


def get_profile_cookies_db(profile_id):
    """Path of the on-disk cookie database (Windows keeps it in Default/Network, some builds in Default).
    Only used for diagnostics: cookie work itself goes through the browser."""
    ud = get_profile_user_data_dir(profile_id)
    if not ud:
        return None
    for rel in (('Default', 'Network', 'Cookies'), ('Default', 'Cookies')):
        candidate = os.path.join(ud, *rel)
        if os.path.exists(candidate):
            return candidate
    return os.path.join(ud, 'Default', 'Network', 'Cookies')


def _open_browser(profile_id):
    """How this profile's open browser is reached (its private line or its port), or None.  Raises when it is closed and has a password: then there is nothing anybody could look into."""
    where = way_to(running_processes.get(profile_id) or {})
    if where and cdp_client.is_there(where):
        return where
    if vaults.has(profile_id):
        raise cookie_ops.CookieError('This profile has a password, and its data is encrypted while it is closed. Launch it first.')
    return None


def _set_cookie_count(profile_id, count):
    if count is None:
        return
    def apply(p):
        p.setdefault('storage', {})['cookiesCount'] = int(count)
    try:
        update_profile_record(profile_id, apply)
    except Exception as e:
        logger.warning(f"[Cookies] could not store the cookie count: {e}")


def import_profile_cookies(profile_id, cookie_input, mode='merge'):
    """Import cookies through the browser (mode: see cookie_ops.import_cookies). Returns {'count', 'failed', 'errors', 'persistedSession', 'removed', 'total'}.
    Raises cookie_ops.CookieError / cdp_client.CdpError with a message fit for the user."""
    ud = get_profile_user_data_dir(profile_id)
    if not ud:
        raise cookie_ops.CookieError('Invalid profile id.')
    if not any(p.get('id') == profile_id for p in load_profiles()):
        raise cookie_ops.CookieError('Unknown profile. Save the profile first, then import cookies.')
    parsed = cookie_ops.parse_cookie_input(cookie_input)
    if not parsed:
        return {'count': 0, 'failed': 0, 'errors': [], 'persistedSession': 0, 'removed': 0, 'total': None, 'sites': None}
    with profile_lock(profile_id):
        with cookie_ops.cookie_session(ud, _open_browser(profile_id), get_chrome_executable(), log=logger.info) as conn:
            result = cookie_ops.import_cookies(conn, parsed, mode if mode in cookie_ops.MODES else 'merge')
    _set_cookie_count(profile_id, result.get('total'))
    return result


def _with_stored_cookies(profile_id, work, never):
    """work(connection to the browser of this profile); `never` for a profile that was never opened: there is nothing, so no browser is needed."""
    ud = get_profile_user_data_dir(profile_id)
    if not ud:
        raise cookie_ops.CookieError('Invalid profile id.')
    with profile_lock(profile_id):
        where = _open_browser(profile_id)
        if where is None and not os.path.isdir(os.path.join(ud, 'Default')):
            return never
        with cookie_ops.cookie_session(ud, where, get_chrome_executable(), log=logger.info) as conn:
            return work(conn)


def export_profile_cookies(profile_id, sites=None):
    return _with_stored_cookies(profile_id, lambda conn: cookie_ops.export_cookies(conn, sites), [])


def websites_with_cookies(profile_id):
    sites = cookie_ops.websites(_with_stored_cookies(profile_id, cookie_ops.all_cookies, []))
    _count_if_other(profile_id, sum(s['count'] for s in sites))
    return sites


def _count_if_other(profile_id, count):
    """(Looking at the cookies must not store the list of profiles, and wake up every open dashboard, each time.)"""
    if any(p.get('id') == profile_id and (p.get('storage') or {}).get('cookiesCount') != count for p in load_profiles()):
        _set_cookie_count(profile_id, count)


def clear_profile_cookies(profile_id):
    try:
        ud = get_profile_user_data_dir(profile_id)
        if not ud:
            return False, 'Invalid profile id.'
        if not any(p.get('id') == profile_id for p in load_profiles()):
            return False, 'Unknown profile.'
        with profile_lock(profile_id):
            where = _open_browser(profile_id)
            if where is not None or os.path.isdir(os.path.join(ud, 'Default')):
                with cookie_ops.cookie_session(ud, where, get_chrome_executable(), log=logger.info) as conn:
                    cookie_ops.clear_cookies(conn)
    except (cookie_ops.CookieError, cdp_client.CdpError) as e:
        return False, str(e)
    except Exception as e:
        logger.warning(f"[Cookies] clear failed: {e}")
        return False, str(e)
    _set_cookie_count(profile_id, 0)
    return True, None


# ---------------------------------------------------------------------------------------------- what is done again and again
def housekeeping_loop():
    """Runs as long as the server: closes what belonged to browsers the person closed, stores the traffic counters, looks after the proxies and for a newer engine."""
    next_check = next_engine = next_emptying = next_turn = 0.0
    next_backup = time.time() + 60                                     # (the first minute belongs to whoever has just started GhostCore)
    while True:
        time.sleep(3)
        try:
            sweep_closed_browsers()
            activity.save(force=False)
            for pid in [pid for pid, due in list(erasing._doomed.items()) if due and time.time() >= due]:
                erasing.throw_away(pid)
            for pid in [pid for pid, due in list(erasing._encrypting.items()) if due and time.time() >= due]:
                erasing.encrypt_again(pid)
            if time.time() >= next_emptying:
                next_emptying = time.time() + 3600
                erasing.empty_old_bin()
            if time.time() >= next_turn:
                next_turn = time.time() + 10
                threading.Thread(target=tray_icon.look_at_timetable, daemon=True).start()
            if time.time() >= next_backup:
                next_backup = time.time() + 600
                threading.Thread(target=backups.run_if_due, daemon=True).start()
            if settings.get('killSwitch') and shield._shield['tested'] is None and not shield._shield['busy'] and not host_info.pending() and not shield.kill_switch_problem():
                shield._shield['tested'] = {'at': int(time.time()), 'result': 'unknown'}                      # (once, also when the test itself fails)
                shield._in_the_background('testing', shield._test_kill_switch)
            if time.time() - proxy_tests._dashboard['last_seen'] > 90:              # nobody looks: ask nobody
                continue
            if proxy_tests.PROXY_CHECK_SECONDS and time.time() >= next_check:
                next_check = time.time() + proxy_tests.PROXY_CHECK_SECONDS
                threading.Thread(target=proxy_tests.check_saved_proxies, daemon=True).start()
            if engine_updates.ENGINE_CHECK_ENABLED and time.time() >= next_engine:
                next_engine = time.time() + 3600                       # (GitHub itself is asked twice a day at most: the installer keeps its list for twelve hours)
                if settings.get('engineCheck'):
                    threading.Thread(target=engine_updates.look_for_engine, daemon=True).start()
        except Exception as ex:
            logger.warning(f"[Housekeeping] {ex}")


# ---------------------------------------------------------------------------------------------- starting a profile
_launching = {}                # profile id -> DevTools port it will get (None: a private line, the rule)


QUESTIONS = {'country', 'killswitch'}


class AskFirst(stealth_engine.LaunchError):
    """The start waits for the person's yes.  `ask`: what for (one of QUESTIONS); the dashboard then offers "Start anyway"."""

    def __init__(self, text, ask):
        super().__init__(text)
        self.ask = ask


def accepted(value):
    """The questions the person has already said yes to: one name, or a list of them."""
    return frozenset(v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str)) & QUESTIONS


def launch_arguments(profile):
    """What stealth_engine.launch_stealth_profile gets for a stored profile, without its place (place_for_launch): (arguments, notes)."""
    notes = []
    res, hardware, proxy = profile.get('resolution') or {}, profile.get('hardware') or {}, profile.get('proxy') or {}
    beyond_pc = hardware.get('beyondPc') is True
    if beyond_pc:
        for _code, _text in profile_rules.host_differences(profile, _host()):
            logger.warning(f"Profile '{profile.get('name')}' is set to claim more than this PC has: {_text}")
    webrtc_mode = profile_rules.webrtc_mode(proxy.get('webrtc'))
    if has_foreign_login(proxy):
        # Sealed with DPAPI but not readable here (another Windows user, or DPAPI is not working in this process):
        # sending the sealed text to the proxy can only fail, so say so and send none.
        if proxy.get('enabled'):
            notes.append('The saved proxy login was encrypted by another Windows user and cannot be read, so it was not used. Type it in again in the profile.')
            logger.warning(f"[Secrets] The proxy login of '{profile.get('name')}' cannot be decrypted in this session, so it was NOT used.")
        proxy = without_foreign_login(proxy)
    proxy_str = ''
    if proxy.get('enabled'):
        ip, port = str(proxy.get('ip') or '').strip().strip('[]'), str(proxy.get('port') or '').strip()
        proxy_str = f"{str(proxy.get('type') or 'socks5').strip().lower()}://{'[' + ip + ']' if ':' in ip else ip}:{port}"
    return dict(
        profile_id=profile['id'], name=str(profile.get('name') or 'profile'),
        width=int(res.get('width', 1920)), height=int(res.get('height', 1080)),
        useragent=str(profile.get('useragent') or ''), proxy_str=proxy_str,
        webgl_vendor=hardware.get('webGlVendor', 'Google Inc. (NVIDIA)'),
        webgl_renderer=hardware.get('webGlRenderer', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3080 (0x00002206) Direct3D11 vs_5_0 ps_5_0, D3D11)'),
        cpu_cores=int(hardware.get('cpuCores', 8)), memory_gb=int(hardware.get('memoryGb', 16)),
        proxy_user=str(proxy.get('username') or ''), proxy_pass=str(proxy.get('password') or ''),
        custom_extensions=profile.get('customExtensions') or [],
        fingerprint_seed=profile.get('fingerprintSeed') or profile.get('canvasSeed') or profile['id'],
        webrtc=webrtc_mode, os_name=profile.get('os'), beyond_pc=beyond_pc, keep_cache=profile.get('keepCache') is not False,
        private_network=proxy.get('privateNetwork') is True, tls_only=proxy.get('tlsOnly') is True, saver=data_saver.clean(profile.get('saver')),
        noise=hardware.get('canvasNoise') != 'Real',
    ), notes


def place_for_launch(profile):
    """Time zone, languages and position for this start: (arguments, notes, where the proxy comes out or None).  Asking the proxy takes a moment."""
    proxy = profile.get('proxy') or {}
    locale = proxy.get('locale', '') or profile.get('locale', '')
    accept = proxy.get('acceptLanguage', '') or profile.get('acceptLanguage', '')
    notes, source, tz, seen = [], 'direct', '', None
    if proxy.get('enabled'):
        tz, locale, accept, source = places.geo_for_launch(proxy, locale, accept)
        said = {'exit': 'exit address', 'entry': 'entry address (exit lookup unavailable)', 'stored': 'last known place (no lookup possible right now)'}
        logger.info(f"Profile '{profile.get('name')}': time zone / language from the proxy's {said.get(source, 'nothing: its place is unknown')} -> {tz}, {locale}")
        if source == 'unknown':
            notes.append('Nobody could say where this proxy is, so the time zone is UTC. Test the proxy, or type the place into the profile.')
        elif source == 'exit':
            seen = places.resolve_exit_geo(proxy)                    # (the answer from a moment ago: geo_lookup keeps it)
    else:
        # Direct network: do NOT override timezone — preserve native system timezone.
        # A typed language list without a locale left Intl and Date in the PC's own language while the page said another one.
        typed_locale = places.locale_for_languages(places.clean_accept_language(accept))
        if not locale and typed_locale and typed_locale.lower() != 'en-us':
            locale = typed_locale
    geolocation = places.geolocation_for_launch(proxy, exit_known=source in ('direct', 'exit'))
    return dict(timezone_id=tz, locale=locale, accept_language=accept, geolocation=geolocation), notes, seen


def exit_warnings(profile, now, accept=frozenset()):
    """What the person should know about the place this start comes out at, compared with the last one.  Raises AskFirst when the country is another one and the
    person wants to be asked."""
    wanted, before = settings.all(), activity.last_exit(profile['id'])
    kind, sentence = activity_mod.exit_change(before, now)
    if kind == 'country' and wanted['askCountryChange'] and 'country' not in accept:
        raise AskFirst(activity_mod.country_question(before, now), 'country')
    return [sentence] if kind and wanted['warnExitChange'] and not activity_mod.changes_all_the_time(before, kind) else []


_names = {'revision': None, 'names': {}}


def _profile_names():
    """{id: name} of the stored profiles, read again only after a change (this is asked every second)."""
    if _names['revision'] != _revision['n']:
        now, stored = _revision['n'], _profiles_store.read(default=[])
        _names.update(revision=now, names={p['id']: str(p.get('name') or p['id']) for p in stored if isinstance(p, dict) and p.get('id')} if isinstance(stored, list) else {})
    return _names['names']


def shared_exit_warning(info):
    """The sentence about other profiles that come out at the address of this open one, or ''."""
    if not info.get('exit') or not settings.get('warnSharedExit'):
        return ''
    names = _profile_names()
    others = [(names[pid], at, pid in running_processes) for pid, at in activity.same_exit(info['id'], info['exit']) if pid in names]
    return activity_mod.shared_exit(info['exit'], sorted(others, key=lambda o: not o[2])) if others else ''


def engine_for(profile, accept=frozenset()):
    """The browser program for this profile.  With the kill switch in place the usual one cannot leave this PC: right for a profile with a proxy, while one without gets the copy
    that may.  Raises AskFirst when the person wants the kill switch and it is not there for a profile that counts on it."""
    if (profile.get('proxy') or {}).get('enabled'):
        problem = shield.kill_switch_problem() if settings.get('killSwitch') and 'killswitch' not in accept else ''
        if problem:
            raise AskFirst(f'{problem} Nothing would stop this browser from going around its proxy. Put it right on the Settings page, or start the profile anyway.', 'killswitch')
        return CHROME_EXEC
    return _direct_engine(CHROME_EXEC) if firewall.in_the_way(CHROME_EXEC) else CHROME_EXEC


def _direct_engine(engine):
    try:
        return firewall.direct_engine(engine)
    except OSError as e:
        raise stealth_engine.LaunchError('The kill switch is on, so a browser that connects by itself needs a copy of the browser program which the rule does not name. '
                                         f'That copy could not be made ({e.strerror or e}).') from e


def open_profile(profile, port=None, url=None, accept=frozenset(), unlock=None):
    """Start the browser of a stored profile and wait until it answers; returns its entry for running_processes.  `port`: for other programs (the automation port), or None.
    Raises stealth_engine.LaunchError with a sentence for the person when it does not start (nothing stays behind then).
    `accept`: what the person said yes to already (see AskFirst).  `unlock`: called right before the browser starts, for a profile whose data has to be decrypted first."""
    engine = engine_for(profile, accept)
    arguments, notes = launch_arguments(profile)
    place, more, seen = place_for_launch(profile)
    now, warnings = None, []
    if seen and seen.get('exitIp'):
        now = {'ip': seen['exitIp'], **{k: seen.get(k) for k in ('countryCode', 'country', 'city', 'network', 'networkKind')}, 'proxy': activity_mod.proxy_key(profile['proxy'])}
        warnings = exit_warnings(profile, now, accept)
    details = {'notes': notes + more}
    if unlock:
        unlock()
    pid, port, bridge = stealth_engine.launch_stealth_profile(
        port=port, port_reserved=port is not None, wait=True, details=details, url=url or launcher_bat._safe_start_url(profile.get('startUrl')), engine=engine, **arguments, **place)
    count_traffic(bridge, profile['id'], profile.get('proxy') or {})
    activity.opened(profile['id'])
    if now:
        activity.came_out(profile['id'], now)
    info = {"id": profile['id'], "pid": pid, "port": port, "line": details.get('where') if port is None else None, "bridge": bridge, "user_data_dir": details['user_data_dir'],
            "name": profile.get('name'), "ws_path": details.get('ws_path'), "started_at": time.time(), "notes": details['notes'], "warnings": warnings, "exit": now['ip'] if now else '', "engine": engine}
    cdp_client.write_runtime_marker(info['user_data_dir'], way_to(info), pid, info['ws_path'], dict({k: details.get(k) for k in ('bridge_port', 'proxy', 'settings')}, engine=engine))
    return info


def _how(info):
    return f"CDP port {info['port']}" if info.get('port') else 'private line'


def _launch_in_background(profile, port, accept=frozenset(), front=False, key=None):
    """`key`: for a profile with a password, what its data is decrypted with."""
    profile_id = profile['id']
    try:
        with profile_lock(profile_id):
            if not any(p.get('id') == profile_id for p in load_profiles()):
                raise stealth_engine.LaunchError('The profile was deleted in the meantime.')
            info = open_profile(profile, port, accept=accept, unlock=None if key is None else lambda: erasing._decrypt(profile_id, key))
            running_processes[profile_id] = info
        logger.info(f"Profile '{profile.get('name')}' launched successfully (PID={info['pid']}, {_how(info)}).")
        for note in info['notes'] + info['warnings']:
            logger.warning(f"Profile '{profile.get('name')}': {note}")
    except stealth_engine.LaunchError as ex:
        launch_errors[profile_id] = {'text': str(ex), 'at': int(time.time()), **({'ask': ex.ask, 'accept': sorted(accept | {ex.ask})} if isinstance(ex, AskFirst) else {})}
        logger.error(f"[Launch] '{profile.get('name')}' was not started: {ex}")
    except Exception as ex:
        launch_errors[profile_id] = {'text': f'The profile could not be started ({ex}). ghostcore.log has the details.', 'at': int(time.time())}
        logger.exception(f"[Launch] '{profile.get('name')}' was not started")
    finally:
        if port is not None:
            cdp_client.release_port(port)
        with _profile_locks_guard:
            _launching.pop(profile_id, None)
        if profile_id not in running_processes:
            erasing.encrypt_again(profile_id)
    if front and tray.AVAILABLE:
        _lay_on_top(profile_id)


def _lay_on_top(profile_id):
    """The window of a profile somebody has just started, over the other windows: Windows opens it behind them (see tray.lay_on_top)."""
    try:
        for _ in range(20):                                    # it may take a moment until the window is there
            info = running_processes.get(profile_id)
            if not info or tray.lay_on_top(info['pid']):
                return
            time.sleep(0.25)
    except Exception as ex:                                    # the profile runs, only behind the others
        logger.warning(f"[Launch] The window of {profile_id} could not be laid over the others ({ex}).")


def adopt_running(profile):
    """A browser of this profile that is open but not in our list (GhostCore was restarted): take it over.  Returns its entry or None."""
    user_data_dir = get_profile_user_data_dir(profile.get('id'))
    if not user_data_dir or not os.path.isdir(user_data_dir):
        return None
    found = cdp_client.find_running_browser(user_data_dir)
    if not found:
        return None
    record, notes, bridge = cdp_client.read_runtime_marker(user_data_dir), [], None
    if found['where'] is None:
        logger.warning(f"[Reconcile] '{profile.get('name')}' is open, but cannot be taken over: {found['lost']}")
        notes = ['This window is still open from before GhostCore was started again, but it could not be taken over: it has no proxy connection and opens no new pages. '
                 'Stop the profile and start it again.']
    else:
        try:
            arguments, notes = launch_arguments(profile)
            bridge, more = stealth_engine.reattach_profile(found['where'], found['pid'], user_data_dir, record, arguments['proxy_str'], arguments['proxy_user'],
                                                           arguments['proxy_pass'], arguments['private_network'], arguments['tls_only'])
            notes = notes + more
        except Exception as e:
            logger.warning(f"[Reconcile] '{profile.get('name')}': {e}")
            notes = ['This window was open while GhostCore was restarted. Stop the profile and start it again.']
    count_traffic(bridge, profile['id'], profile.get('proxy') or {})
    info = {"id": profile['id'], "pid": found['pid'], "port": found['port'], "line": found['where'] if found['port'] is None else None, "bridge": bridge,
            "user_data_dir": user_data_dir, "name": profile.get('name'), "ws_path": record.get('browser'), "started_at": time.time(), "notes": notes,
            "exit": (activity.last_exit(profile['id']) or {}).get('ip', '') if bridge is not None else '', "engine": record.get('engine')}
    running_processes[profile['id']] = info
    if info['line'] is not None:                       # it is ours now: the next GhostCore after this one asks for us
        cdp_client.write_runtime_marker(user_data_dir, info['line'], info['pid'], None, {k: record.get(k) for k in ('bridge_port', 'proxy', 'settings', 'engine')})
    if found['where'] is not None:
        logger.info(f"[Reconcile] '{profile.get('name')}' is still open ({_how(info)}, PID {found['pid'] or 'unknown'}); taken over."
                    + (' ' + ' '.join(notes) if notes else ''))
    return info


def reconcile_running_processes():
    """After a GhostCore restart: browsers that stayed open get back what ended with the old GhostCore (proxy connection, time zone, location ...).
    A profile counts as running when the record in its folder names a port whose browser really is the recorded one, so a stale
    file or a reused port is never mistaken for it."""
    try:
        for p in load_profiles():
            if api_input.is_valid_profile_id(p.get('id')) and p['id'] not in running_processes:
                adopt_running(p)
    except Exception as e:
        logger.warning(f"[Reconcile Warning] Could not reconcile processes: {e}")


# ---------------------------------------------------------------------------------------------- stopping a profile
def _listening_pids(port):
    """Windows: which processes listen on this port.  Goes by the shape of the line, because netstat translates "LISTENING"."""
    if sys.platform != 'win32':
        return []
    try:
        lines = subprocess.run(['netstat', '-ano', '-p', 'TCP'], capture_output=True, text=True, timeout=5, errors='replace').stdout.splitlines()
        lines += subprocess.run(['netstat', '-ano', '-p', 'TCPv6'], capture_output=True, text=True, timeout=5, errors='replace').stdout.splitlines()
    except Exception as e:
        logger.warning(f"[Port] netstat did not work: {e}")
        return []
    pids = set()
    for parts in (line.split() for line in lines):
        if len(parts) >= 5 and parts[1].rsplit(':', 1)[-1] == str(port) and parts[2] in ('0.0.0.0:0', '[::]:0') and parts[-1].isdigit():
            pids.add(int(parts[-1]))
    return sorted(pids - {0, os.getpid()})


def _process_image_name(pid):
    """Lower-cased executable name for a PID on Windows, or '' if unknown."""
    try:
        out = subprocess.run(['tasklist', '/FI', f'PID eq {int(pid)}', '/FO', 'CSV', '/NH'], capture_output=True, text=True, timeout=5, errors='replace').stdout.strip()
        if out.startswith('"'):
            return out.split('","')[0].strip('"').lower()
    except Exception:
        pass
    return ''


def stop_profile(profile_id):
    """Close a profile's browser. Asks it to shut down itself first (so cookies and sessions are flushed to disk),
    waits up to 10 s, and only then force-ends the process. Returns 'graceful', 'forced' or 'not-running'."""
    with profile_lock(profile_id):
        info = running_processes.get(profile_id) or {}
        user_data_dir = info.get('user_data_dir') or get_profile_user_data_dir(profile_id)
        where, ws_path = way_to(info), info.get('ws_path')
        pid = info.get('pid') if isinstance(info.get('pid'), int) else None

        if not where and not pid and user_data_dir:
            found = cdp_client.find_running_browser(user_data_dir)
            if found:
                where, pid = found['where'], found['pid'] if isinstance(found.get('pid'), int) else pid

        # a port may have a new owner by now: only the browser we started is asked to close
        mine = lambda: cdp_client.is_there(where, ws_path)
        answering = mine()
        if answering and pid is None:
            pid = cdp_client.browser_pid(where)

        stealth_engine.stop_supervisor(where)              # no reconnect attempts while the browser shuts down

        outcome = 'not-running'
        if answering:
            outcome = 'graceful' if cdp_client.close_browser(where, pid, timeout=10.0, log=logger.info) else 'forced'
        elif pid and cdp_client.pid_alive(pid):
            # its line could not be taken over after a restart (see adopt_running): a click on the X, so to speak
            cdp_client.close_politely(pid)
            outcome = 'graceful' if cdp_client.wait_until_gone(None, pid, 10.0) else 'forced'
        if outcome == 'graceful':
            logger.info(f"[Stop] '{profile_id}' closed itself cleanly.")

        if outcome == 'forced':
            logger.warning(f"[Stop] '{profile_id}' did not close in time; ending the process.")
            if pid:
                cdp_client.kill_process_tree(pid)
            if isinstance(where, int) and mine():
                for other in _listening_pids(where):
                    cdp_client.kill_process_tree(other)
            time.sleep(0.3)

        _forget_process(profile_id)
        if not info and outcome != 'not-running':           # (one that was open, but not in our list)
            erasing.throw_away(profile_id)
            erasing.encrypt_again(profile_id)
        if user_data_dir and os.path.isdir(user_data_dir):
            stealth_engine.clear_stale_locks(user_data_dir)
            if outcome != 'not-running' or not mine():
                cdp_client.remove_devtools_active_port(user_data_dir)
                cdp_client.remove_runtime_marker(user_data_dir)
        return outcome


# ---------------------------------------------------------------------------------------------- profiles with a password (vault.py)
vaults = vault.Vaults(PROFILES_BASE_DIR, logger.warning)


# ---------------------------------------------------------------------------------------------- access
# The dashboard is served by this same server, so cross-origin (CORS) access is never needed.  The API exposes proxy logins and session
# cookies, so by default it listens on this PC only and rejects requests whose Host / Origin header does not point at this server (blocks
# DNS rebinding and cross-site requests).  GHOSTCORE_ALLOW_LAN=1 opts in to listening on the network: then the header must name an address of
# this PC, and everything (also the login) travels unencrypted.
ALLOW_LAN = os.environ.get('GHOSTCORE_ALLOW_LAN', '').strip() == '1'
BIND_HOST = '0.0.0.0' if ALLOW_LAN else '127.0.0.1'
ALLOWED_HOSTS = {f'localhost:{PORT}', f'127.0.0.1:{PORT}', f'[::1]:{PORT}'}
EXTRA_HOSTS = {h.strip().lower() for h in os.environ.get('GHOSTCORE_ALLOWED_HOSTS', '').split(',') if h.strip()}


API_TOKEN = sessions.load_or_create_api_token()
# The password of the dashboard, if there is one.  Being logged in (the token, a login code, the session cookie) is not enough then: see dashboard_lock.py.
dash_lock = dashboard_lock.Lock(os.path.join(BASE_DIR, 'password.json'), hmac.new(API_TOKEN.encode('utf-8'), b'ghostcore unlock 1', hashlib.sha256).digest(), lambda: settings.get('lockMinutes'), logger)


backups = auto_backup.AutoBackup(os.path.join(BASE_DIR, 'auto_backup.json'), lambda: api.backup_content(True), [BASE_DIR, PROFILES_BASE_DIR], logger)


scripts = script_access.ScriptAccess(os.path.join(BASE_DIR, 'script_tokens.json'), logger)


def _build_id():
    """Changes when the program's files change: a second start can tell a running GhostCore that is the same from one that is older."""
    h = hashlib.sha256()
    for name in sorted(n for n in os.listdir(BASE_DIR) if n.endswith('.py')):
        try:
            with open(os.path.join(BASE_DIR, name), 'rb') as f:
                h.update(name.encode('utf-8') + f.read())
        except OSError:
            pass
    return h.hexdigest()[:12]


BUILD = _build_id()
_newer = {'at': 0.0, 'seen': None, 'judged': None, 'is': False}


def newer_in_folder():
    """Did an update arrive in the folder since this GhostCore was started?  The page is read from there and is the new one already, but the program is still the old one.
    Asked every second or two, so the files are only read when their dates or sizes are different, and only when nothing changes any more (an update takes a moment)."""
    if time.time() - _newer['at'] > 4:
        _newer['at'] = time.time()
        try:
            with os.scandir(BASE_DIR) as entries:
                files = sorted((e.name, e.stat().st_mtime_ns, e.stat().st_size) for e in entries if e.name.endswith('.py'))
        except OSError:                                    # one of them is being replaced right now
            return _newer['is']
        if files == _newer['seen'] and files != _newer['judged']:
            _newer.update(judged=files, **{'is': _build_id() != BUILD})
        _newer['seen'] = files
    return _newer['is']


# Proxy passwords stay here: what goes to the dashboard has a stand-in for each of them, and what comes from it gets the real ones back (stand_in.py).  A script with the access
# token gets them as they are.
stand_ins = stand_in.StandIns(API_TOKEN.encode('utf-8'), lambda: [load_profiles(), load_proxies(), erasing.load_bin()])


# ---------------------------------------------------------------------------------------------- start
def _ask_local(method, path, token, timeout=5.0):
    """(status, parsed answer) from whatever listens on our port, or (None, None)."""
    try:
        c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=timeout)
        try:
            c.request(method, path, body='{}' if method == 'POST' else None, headers={'X-GhostCore-Token': token, 'Content-Type': 'application/json'})
            r = c.getresponse()
            body = r.read(1024 * 1024)
        finally:
            c.close()
        try:
            data = json.loads(body.decode('utf-8'))
        except ValueError:
            data = None
        return r.status, data if isinstance(data, dict) else {}
    except (OSError, http.client.HTTPException):
        return None, None


def _wait_for_free_port(seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if not is_port_open(PORT):
            return True
        time.sleep(0.25)
    return False


def _open_in_browser(url):
    import webbrowser
    try:
        webbrowser.open(url)
    except Exception:
        pass


def hand_over(open_browser=True):
    """Something already listens on our port.  Returns True when this start may go on (the port is free now), None when GhostCore runs already, False when something is in the way.
    A running GhostCore is never killed just because start.bat was clicked twice: its open profiles would lose their proxy connection."""
    status, data = _ask_local('POST', '/api/session/login-code', API_TOKEN, timeout=20)          # (one that is just starting on a slow PC needs its time, and must not be taken for an old one)
    if status == 200 and data.get('app') == 'GhostCore':
        link = f"http://127.0.0.1:{PORT}/?gc_login={data.get('code')}"
        if data.get('build') != BUILD and not data.get('running'):
            print('  An older GhostCore is still running. This one takes over.', flush=True)
            _ask_local('POST', '/api/system/quit', API_TOKEN)
            return _wait_for_free_port(10)
        older = data.get('build') != BUILD
        if older:
            print('\n  An older GhostCore is still running and has open profiles. Stop them in the dashboard, which is being opened, then start GhostCore again.\n', flush=True)
        else:
            print('\n  GhostCore is already running. The dashboard is being opened.\n', flush=True)
        if open_browser:
            _open_in_browser(link)
        return False if older else None
    for token in filter(None, (sessions._previous_token, API_TOKEN)):       # a GhostCore from before this version
        status, data = _ask_local('GET', '/api/profiles/active', token)
        if status == 200 and isinstance(data.get('activePids'), dict):
            pids = _listening_pids(PORT)
            if data['activePids'] or not pids:
                print('\n  An older GhostCore is still running' + (' and has open profiles. Stop them in the dashboard, close its window' if data['activePids'] else '. Close its window') +
                      ', then start GhostCore again.\n', flush=True)
                return False
            print('  An older GhostCore is still running. This one takes over.', flush=True)
            for pid in pids:
                cdp_client.kill_process_tree(pid)
            return _wait_for_free_port(10)
    names = ', '.join(sorted({_process_image_name(pid) or f'process {pid}' for pid in _listening_pids(PORT)})) or 'another program'
    logger.error(f"[GhostCore Engine] Port {PORT} is used by {names}. Close that program, or set GHOSTCORE_PORT to another number (for example 3100) and start again.")
    return False


def _with_its_copies(path):
    """A stored list, its rolling backups and its daily copies (store.py)."""
    folder, name = os.path.join(os.path.dirname(path), store_mod.DAILY_FOLDER), re.compile(re.escape(os.path.basename(path)[:-len('.json')]) + r'-\d{4}-\d\d-\d\d\.json')
    try:
        daily = [os.path.join(folder, n) for n in sorted(os.listdir(folder)) if name.fullmatch(n)]
    except OSError:
        daily = []
    return [path, *(path + suffix for suffix in store_mod.BACKUP_SUFFIXES), *daily]


def _seal_stored_passwords():
    ok = secure_store.is_available()
    if not ok and sys.platform == 'win32':
        time.sleep(secure_store._RETRY_AFTER + 0.2)        # one bad moment at start-up must not switch encryption off
        ok = secure_store.is_available()
    for path in [p for stored in (PROFILES_FILE, PROXIES_FILE, BIN_FILE) for p in _with_its_copies(stored)]:
        if secure_store.migrate_file(path, logger) == 'failed':
            logger.warning(f"[Secrets] Could not seal {os.path.basename(path)}; it was left unchanged.")
    if ok:
        logger.info('[Secrets] Stored proxy logins are encrypted with Windows DPAPI (tied to this Windows user).')
    else:
        logger.warning('[Secrets] Encryption at rest is unavailable on this system (' + (secure_store.last_error() or 'reason unknown') +
                       '); proxy logins are stored as plain text. Keep profiles.json/proxies.json private.')


def main(argv):
    log_to_file()
    activity.keep_in(os.path.join(BASE_DIR, 'activity.json'))
    open_browser = '--no-browser' not in argv
    for last_try in (False, True):
        goes_on = hand_over(open_browser) if is_port_open(PORT) else True
        if not goes_on:
            return 0 if goes_on is None else 1
        try:
            link_host = web.open_servers()
            break
        except OSError as e:
            if last_try or not is_port_open(PORT):       # (else it was started twice at the same moment, and the other one was quicker: ask that one)
                logger.error(f"[GhostCore Engine] Could not start on port {PORT}: {e.strerror or e}. Set GHOSTCORE_PORT to another number (for example 3100) and start again.")
                return 1
    tray_icon._link['host'] = link_host
    _seal_stored_passwords()
    reconcile_running_processes()
    erasing.erase_closed_throw_aways()
    erasing.encrypt_what_lies_open()
    host_info.start_background(CHROME_EXEC)        # reads this PC through the real browser once (about 3 s); profiles are limited to it
    threading.Thread(target=profile_check.sweep, daemon=True).start()
    threading.Thread(target=erasing.tidy_profiles_folder, daemon=True).start()
    threading.Thread(target=housekeeping_loop, daemon=True).start()
    logger.info(f"[GhostCore Engine] Server on http://{link_host}:{PORT} (listening on {BIND_HOST}{' - LAN access enabled' if ALLOW_LAN else ', this PC only'})")
    if ALLOW_LAN:
        logger.warning('[Security] GHOSTCORE_ALLOW_LAN=1: everybody in this network can reach the login page, and everything, also your login and your proxy '
                       'passwords, travels UNENCRYPTED. Use it only in a network you trust.')
    logger.info(f"[GhostCore Engine] Browser: {CHROME_EXEC or 'none yet (install one in the dashboard)'}")
    logger.info(f"[GhostCore Engine] Profiles Storage Directory: {PROFILES_BASE_DIR}")
    if open_browser:
        threading.Thread(target=_open_in_browser, args=(f"http://{link_host}:{PORT}/?gc_login={sessions.new_login_code()}",), daemon=True).start()
    with_icon = '--tray' in argv and tray.AVAILABLE
    if with_icon:                                        # what is printed now lands in ghostcore_start.log, and a login code has no place in a file
        print(f'\n  GhostCore dashboard: http://{link_host}:{PORT}/\n', flush=True)
    else:
        print(f"\n  GhostCore dashboard: http://{link_host}:{PORT}/?gc_login={sessions.new_login_code()}\n"
              f"  (this link works once, within {sessions.LOGIN_CODE_SECONDS // 60} minutes; start GhostCore again whenever you need a new one)\n", flush=True)
    for server in web.SERVERS[1:]:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    if with_icon:
        tray_icon.serve_with_icon()
    else:
        try:
            web.SERVERS[0].serve_forever()
        except KeyboardInterrupt:
            pass
    activity.save()
    if running_processes:
        print('  GhostCore has ended. Its open windows stay open, but load nothing new until GhostCore runs: start it again and it takes them over.', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
