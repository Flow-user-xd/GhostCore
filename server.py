"""GhostCore's local server: the dashboard, its API, and everything that starts and stops browsers.

It listens on this PC only (127.0.0.1 and ::1) unless GHOSTCORE_ALLOW_LAN=1, answers nobody without a login, and never serves a file
that is not part of the dashboard.  README.md has the list of API calls; SECURITY.md says what is protected against what.
"""
import concurrent.futures
import datetime
import errno
import hashlib
import hmac
import html
import http.client
import ipaddress
import json
import logging
import os
import posixpath
import re
import secrets
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from urllib.parse import parse_qs, unquote, urlparse

import activity as activity_mod
import app_settings
import auto_backup
import cdp_client
import check_rules
import cookie_ops
import dashboard_lock
import data_saver
import extension_library
import firewall
import geo_lookup
import host_info
import import_table
import profile_check
import profile_move
import profile_rules
import report as report_mod
import script_access
import sealed_file
import secure_store
import setup_portable_chromium as setup
import stand_in
import timetable
import stealth_engine
import store as store_mod
import tray
import window_layout
from proxy_bridge import is_local_address, split_host_port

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
GEO_LOOKUP_ENABLED = os.environ.get('GHOSTCORE_GEO_LOOKUP', '1').strip() != '0'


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
    throw_away(profile_id)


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
    if not _LOOKUP_NAME_RE.match(ip.strip('[]')):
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
times = timetable.Timetable(os.path.join(BASE_DIR, 'timetable.json'), lambda pid: is_valid_profile_id(pid), logger)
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


proxy_health_cache = {}  # proxy_id -> { online: bool, latency: int, lastChecked: timestamp, location: str, timezone: str, error: str }
geo_cache = {}           # ip_address -> (time, geolocation dict); 'known' says whether it is a real answer
GEO_KEEP_SECONDS = 24 * 3600
GEO_RETRY_SECONDS = 120
_LOOKUP_NAME_RE = re.compile(r'^[0-9A-Za-z.:_-]{1,253}$')      # an IP address or a host name, nothing that could change the lookup URL

def country_code_to_flag(code):
    """Converts 2-letter ISO country code into Unicode flag emoji."""
    if not code or len(code) != 2:
        return '🌐'
    try:
        return chr(127397 + ord(code[0].upper())) + chr(127397 + ord(code[1].upper()))
    except Exception:
        return '🌐'

_TZ_RE = re.compile(r'^[A-Za-z]+(?:/[A-Za-z0-9_+\-]+){0,2}$')
_REGIONAL = {chr(c) for c in range(0x1F1E6, 0x1F200)}


def _clean_geo_text(value, limit=80):
    """Third-party text ends up in the dashboard; keep only printable, markup-free characters."""
    text = '' if value is None else str(value)
    text = re.sub(r'[<>&"\'`\\\x00-\x1f\x7f]', '', text).strip()
    return text[:limit]


def _sanitize_geo(result):
    out = dict(result)
    code = re.sub(r'[^A-Z]', '', str(out.get('countryCode', 'US')).upper())[:2]
    out['countryCode'] = code if len(code) == 2 else 'US'
    out['country'] = _clean_geo_text(out.get('country')) or out['countryCode']
    out['city'] = _clean_geo_text(out.get('city'))
    out['network'] = _clean_geo_text(out.get('network'))
    flag = str(out.get('flag') or '')
    if not (len(flag) == 2 and all(ch in _REGIONAL for ch in flag)):
        flag = country_code_to_flag(out['countryCode'])
    out['flag'] = flag
    out['location'] = (f"{flag} {out['city']}, {out['country']}" if out['city'] else f"{flag} {out['country']}").strip()
    tz = str(out.get('timezone') or '')
    out['timezone'] = tz if _TZ_RE.match(tz) else 'UTC'
    for key in ('lat', 'lng'):
        try:
            out[key] = float(out.get(key) or 0.0)
        except (TypeError, ValueError):
            out[key] = 0.0
    return out


def _languages(country_code):
    """(locale, Accept-Language header) a browser in that country usually has."""
    locale, langs = geo_lookup.languages_for(country_code)
    return locale, profile_rules.accept_language_header(langs)


def _network_of(name, kind=''):
    """Whose address it is.  ipwho.is says what kind of network that is, too; ipinfo.io only names it ("AS3320 Deutsche Telekom AG")."""
    return {'network': re.sub(r'^AS\d+\s+', '', str(name or '')), 'networkKind': kind if kind in tuple(activity_mod.NETWORKS) else ''}


def _geo_from_ipwho(data):
    """Turn an ipwho.is style answer into a geo dict (not yet sanitised); None if it is not a usable answer."""
    if not isinstance(data, dict) or not data.get('success'):
        return None
    code = str(data.get('country_code') or 'US').upper()
    flag = (data.get('flag') or {}).get('emoji') or country_code_to_flag(code)
    city = data.get('city', '') or ''
    country = data.get('country', code)
    loc_str = f"{flag} {city}, {country}".strip() if city else f"{flag} {country}".strip()
    tz = (data.get('timezone') or {}).get('id') or ('Asia/Kolkata' if code == 'IN' else 'UTC')
    loc, lang = _languages(code)
    net = data['connection'] if isinstance(data.get('connection'), dict) else {}
    return {
        'timezone': tz, 'location': loc_str, 'country': country, 'countryCode': code, 'city': city, 'flag': flag,
        'lat': data.get('latitude', 0.0), 'lng': data.get('longitude', 0.0), 'locale': loc, 'acceptLanguage': lang,
        **_network_of(net.get('isp') or net.get('org'), net.get('type')),
    }


def _geo_from_ipinfo(data):
    """Same for an ipinfo.io style answer."""
    if not isinstance(data, dict):
        return None
    code = str(data.get('country', '') or '').upper()
    if len(code) != 2:
        return None
    try:
        flag = country_code_to_flag(code)
        city = data.get('city', '') or ''
        loc_str = f"{flag} {city}, {code}".strip() if city else f"{flag} {code}".strip()
        lat, lng = 0.0, 0.0
        if 'loc' in data and ',' in str(data['loc']):
            parts = str(data['loc']).split(',')
            lat, lng = float(parts[0]), float(parts[1])
    except (TypeError, ValueError):
        return None
    loc, lang = _languages(code)
    tz = data.get('timezone') or ('Asia/Kolkata' if code == 'IN' else 'UTC')
    return {
        'timezone': tz, 'location': loc_str, 'country': code, 'countryCode': code, 'city': city, 'flag': flag,
        'lat': lat, 'lng': lng, 'locale': loc, 'acceptLanguage': lang, **_network_of(data.get('org')),
    }


def resolve_exit_geo(proxy, fresh=False):
    """Where websites will think this proxy is: the geo of its EXIT address, asked through the proxy itself
    (geo_lookup.py).  Returns the same dict as resolve_ip_geolocation plus 'exitIp', or None when lookups are
    switched off (GHOSTCORE_GEO_LOOKUP=0), the proxy cannot be reached or the lookup service did not answer.  `fresh`: not the answer from a moment ago."""
    try:
        ip = str(proxy.get('ip', '')).strip()
        port = str(proxy.get('port', '')).strip()
        if not ip or not port.isdigit():
            return None
        raw = geo_lookup.fetch_exit_geo_raw(proxy.get('type') or 'socks5', ip, int(port),
                                            proxy.get('username', '') or '', proxy.get('password', '') or '', use_cache=not fresh, tls_only=proxy.get('tlsOnly') is True)
        geo = _geo_from_ipwho(raw) or _geo_from_ipinfo(raw)
        if not geo:
            return None
        geo = _sanitize_geo(geo)
        try:
            geo['exitIp'] = str(ipaddress.ip_address(str(raw.get('ip') or '').strip()))
        except ValueError:
            pass
        return geo
    except Exception:
        return None


def auto_match_on(proxy):
    """The editor's "Match location and language to the proxy" box.  On unless it was switched off (profiles from before the box existed have no value)."""
    return not (isinstance(proxy, dict) and proxy.get('autoGeo') is False)


def clean_accept_language(value):
    """A language list typed by hand, as 'de-DE,de;q=0.9' or 'de-DE, de': plain tags in Chrome's own header format, '' when nothing usable is left."""
    tags = []
    for part in str(value or '').split(','):
        tag = part.split(';')[0].strip()
        if tag and profile_rules.valid_language_list([tag]) and tag.lower() not in [t.lower() for t in tags]:
            tags.append(tag)
    return profile_rules.accept_language_header(tags[:10]) if tags else ''


def locale_for_languages(accept_language):
    """The locale that belongs to a typed language list: its first entry.  Without it Intl and Date would keep speaking the PC's language."""
    return str(accept_language or '').split(',')[0].split(';')[0].strip()


def typed_coordinates(proxy):
    """(lat, lng) typed into the editor, or None when one is missing or impossible.  0 is a real value (the equator)."""
    try:
        lat, lng = float(proxy.get('lat')), float(proxy.get('lng'))
    except (AttributeError, TypeError, ValueError):
        return None
    return (lat, lng) if -90 <= lat <= 90 and -180 <= lng <= 180 else None


def geolocation_for_launch(proxy, exit_known=True):
    """What navigator.geolocation may answer in this profile (stealth_engine.geolocation_override turns it into the browser's own setting).
    Box off:  the typed coordinates.  Box on with a proxy: where the proxy's exit address is.  A profile that uses a proxy and has no usable
    position gets "unavailable", because the browser would otherwise hand out this PC's real position.  None = direct profile, nothing set.
    `exit_known=False`: the exit lookup of this launch just failed, do not wait for it a second time."""
    proxy = proxy if isinstance(proxy, dict) else {}
    proxied = bool(proxy.get('enabled') and proxy.get('ip') and proxy.get('port'))
    if not auto_match_on(proxy):
        typed = typed_coordinates(proxy)
        if typed:
            return {'lat': typed[0], 'lng': typed[1], 'source': 'manual'}
        return {'unavailable': True} if proxied else None
    if not proxied:
        return None
    for source, look in (('exit', lambda: resolve_exit_geo(proxy) if exit_known else None), ('entry', lambda: resolve_ip_geolocation(str(proxy.get('ip', '')).strip()))):
        geo = look()
        if geo and (geo.get('lat') or geo.get('lng')):
            return {'lat': geo['lat'], 'lng': geo['lng'], 'source': source}
    return {'unavailable': True}


def geo_for_launch(proxy, stored_locale='', stored_accept=''):
    """(timezone, locale, accept_language, source) to launch a proxied profile with.  'exit' = measured through the
    proxy; 'entry' = looked up from the proxy's own address (the old behaviour, used when the exit lookup fails).
    With the editor's match box off, the typed languages win; the time zone still follows the proxy (a time zone that does not fit the address
    is the first thing a website compares)."""
    if not auto_match_on(proxy):
        typed = clean_accept_language(stored_accept)
        tz, loc, accept, source = geo_for_launch(dict(proxy, autoGeo=True), stored_locale, '')
        return (tz, locale_for_languages(typed), typed, source) if typed else (tz, loc, accept, source)
    exit_geo = resolve_exit_geo(proxy)
    if exit_geo:
        return (exit_geo.get('timezone') or 'UTC', exit_geo.get('locale') or stored_locale or 'en-US',
                exit_geo.get('acceptLanguage') or stored_accept or 'en-US,en;q=0.9', 'exit')
    geo = resolve_ip_geolocation(str(proxy.get('ip', '')).strip())
    if geo and geo.get('known', True) and geo.get('timezone'):
        return geo['timezone'], stored_locale or geo.get('locale') or '', stored_accept or geo.get('acceptLanguage') or '', 'entry'
    # Nobody could say where this proxy is right now (service down, a gateway name, lookups switched off): what was found out before is
    # far better than UTC, which fits no proxy at all.
    stored_tz = str(proxy.get('timezone') or '') if _geo_belongs_to(proxy) else ''
    return stored_tz or 'UTC', stored_locale or 'en-US', stored_accept or 'en-US,en;q=0.9', 'stored' if stored_tz else 'unknown'


def _proxy_address(proxy):
    return f"{str(proxy.get('ip') or '').strip()}:{str(proxy.get('port') or '').strip()}"


def _geo_belongs_to(proxy):
    """Were the location values in this profile looked up for the proxy it uses now?  (Profiles from before 'geoFor' existed: yes.)"""
    return proxy.get('geoFor') in (None, '', _proxy_address(proxy))


def resolve_ip_geolocation(ip_address):
    """
    Accurately query IP geolocation APIs with priority given to real-time datacenter/residential
    APNIC/RIPE/ARIN registries (ipwho.is, ipinfo.io) over stale cached records.
    """
    ip_clean = str(ip_address or '').strip().strip('[]')
    if not ip_clean or is_local_address(ip_clean):                # (never sent to a lookup service)
        # A proxy program on this PC or in the home network (Tor, a VPN client ...): its own address says nothing about where it comes out.
        return {
            'timezone': 'UTC',
            'location': '🌐 Proxy on this network' if ip_clean else '🌐 Direct Network',
            'country': 'Local' if ip_clean else 'Direct',
            'countryCode': 'LOCAL',
            'city': '',
            'flag': '🌐',
            'lat': 0.0,
            'lng': 0.0,
            'locale': 'en-US',
            'acceptLanguage': 'en-US,en;q=0.9',
            'known': False
        }

    # Return cached IP geolocation if already resolved.  An answer is kept for a day, a failure for two minutes only: one bad moment
    # used to turn every profile of that proxy into "UTC, en-US, United States" until GhostCore was restarted.
    hit = geo_cache.get(ip_clean)
    if hit and time.time() - hit[0] < (GEO_KEEP_SECONDS if hit[1].get('known') else GEO_RETRY_SECONDS):
        return dict(hit[1])

    unknown = {
        'timezone': 'UTC', 'location': f"🌐 Proxy ({_clean_geo_text(ip_clean)})", 'country': 'Proxy Host',
        'countryCode': 'US', 'city': 'Proxy', 'flag': '🌐', 'lat': 0.0, 'lng': 0.0,
        'locale': 'en-US', 'acceptLanguage': 'en-US,en;q=0.9', 'known': False
    }
    # Privacy opt-out: never send proxy addresses to a third-party lookup service.  Only a plain address goes into the lookup URL.
    if not GEO_LOOKUP_ENABLED or not _LOOKUP_NAME_RE.match(ip_clean):
        return unknown

    for url, read in ((f"https://ipwho.is/{ip_clean}", _geo_from_ipwho), (f"https://ipinfo.io/{ip_clean}/json", _geo_from_ipinfo)):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': geo_lookup.NEUTRAL_USER_AGENT})
            with urllib.request.urlopen(req, timeout=3.5) as response:
                result = read(json.loads(response.read(65536).decode('utf-8')))
            if result:
                result = dict(_sanitize_geo(result), known=True)
                geo_cache[ip_clean] = (time.time(), result)
                return dict(result)
        except Exception:
            continue
    geo_cache[ip_clean] = (time.time(), unknown)
    return dict(unknown)

def prepare_profiles(profiles_data):
    """Everything a profile needs before it is stored: Windows only, one believable machine, the place of its proxy looked up."""
    # Windows only: a profile coming from an older dashboard tab may still carry a macOS / Linux claim
    _convert_to_windows(profiles_data)
    # One believable machine per profile: real GPU string (vendor derived from it), threads / memory / screen / system that fit the
    # GPU class and never exceed this PC.  The dashboard applies the same rules; this is the one that cannot be skipped.
    _repair_profiles(profiles_data, _host(wait=5.0))
    # Location, time zone and languages of profiles with a proxy, looked up side by side (each lookup can take seconds)
    proxied = [p['proxy'] for p in profiles_data if isinstance(p.get('proxy'), dict) and p['proxy'].get('enabled') and p['proxy'].get('ip')]
    _look_up_locations({str(px.get('ip')).strip() for px in proxied})
    for proxy in proxied:
        _fill_in_location(proxy)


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
    gone = [p for p in before if p.get('id') not in ids and p.get('id') not in for_good and p.get('throwAway') is not True and is_valid_profile_id(p.get('id'))]
    if gone:
        _change_bin(add=gone)                                # (first: whatever happens now, it is in one of the two)
    _profiles_store.write(secure_store.protect_all(profiles))
    _change_bin(drop=ids | set(for_good))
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


def _look_up_locations(addresses):
    """Warm the cache for several addresses at once, so saving 20 new proxies does not wait 20 times."""
    missing = [a for a in addresses if a not in geo_cache]
    if len(missing) < 2:
        return
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(resolve_ip_geolocation, missing))


def _fill_in_location(proxy):
    """Write what is known about the proxy's place into the profile.  A lookup that failed never replaces what an earlier one found."""
    geo = resolve_ip_geolocation(str(proxy.get('ip')).strip()) or {'known': False}
    auto, address = auto_match_on(proxy), _proxy_address(proxy)
    typed = '' if auto else clean_accept_language(proxy.get('acceptLanguage'))
    known = geo.get('known', True)
    if not known and not _geo_belongs_to(proxy):                # another proxy than the one these values were found for
        for key in ('timezone', 'locale', 'countryCode', 'country', 'city', 'location') + (('acceptLanguage', 'lat', 'lng') if auto else ()):
            proxy.pop(key, None)
    pick = lambda key, default='': (geo.get(key) if known else '') or proxy.get(key) or default
    proxy['timezone'] = pick('timezone')
    proxy['locale'] = locale_for_languages(typed) or pick('locale')
    proxy['acceptLanguage'] = typed or pick('acceptLanguage')
    proxy['countryCode'], proxy['country'], proxy['city'] = pick('countryCode'), pick('country'), pick('city')
    proxy['location'] = pick('location', f"🌐 {address}")
    if known:
        proxy['geoFor'] = address
        if auto:        # typed coordinates are never overwritten; looked-up ones never outlive their proxy
            for key in ('lat', 'lng'):
                proxy.pop(key, None)
            if geo.get('lat') or geo.get('lng'):
                proxy['lat'], proxy['lng'] = geo['lat'], geo['lng']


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
    if not is_valid_profile_id(profile_id):
        return None
    name = None
    try:
        prof = next((p for p in load_profiles() if p.get('id') == profile_id), None) or next((e['profile'] for e in load_bin() if e['profile']['id'] == profile_id), None)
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
    """How this profile's open browser is reached (its private line or its port), or None."""
    where = way_to(running_processes.get(profile_id) or {})
    return where if where and cdp_client.is_there(where) else None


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


# ---------------------------------------------------------------------------------------------- moving a whole profile (profile_move.py)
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
    folder = get_profile_user_data_dir(pid)
    sweep_closed_browsers()
    is_open = lambda: pid in running_processes or cdp_client.find_running_browser(folder)
    if pid in _launching or (is_open() and not close_it):
        raise ApiError(409, 'The browser of this profile is open, so its files change all the time. Stop it first.', open=True)
    try:
        cookies = export_profile_cookies(pid)
    except (cookie_ops.CookieError, cdp_client.CdpError) as e:
        raise ApiError(409, f'The cookies could not be read, so nothing was packed. {e}')
    if is_open():
        stop_profile(pid)
        if is_open():
            raise ApiError(409, 'The browser of this profile could not be closed, so nothing was packed.', open=True)
    record = {k: v for k, v in profile.items() if k in _MOVED_KEYS}
    if isinstance(record.get('proxy'), dict):
        record['proxy'] = without_foreign_login(record['proxy'])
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
    ids, old = {p.get('id') for p in load_profiles()} | binned_ids(), record.get('id')
    seed = record.get('fingerprintSeed') or record.get('canvasSeed') or old
    for new in (old, f'prof-{int(time.time() * 1000)}-{secrets.token_hex(3)}'):
        if is_valid_profile_id(new) and new not in ids:
            folder = stealth_engine.resolve_user_data_dir(PROFILES_BASE_DIR, new, record.get('name'))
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
    _checked_profiles([record])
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
        update_profiles([record])
        after = _machine_of(record)
        cookies = import_profile_cookies(record['id'], unpack.cookies)
    except Exception:
        update_profiles(remove=[record['id']], for_good=[record['id']])
        shutil.rmtree(profile_move.long_path(folder), ignore_errors=True)
        raise
    logger.info(f"[Move] '{record['id']}' was brought in: {unpack.files} files, {cookies['count']} cookies ({cookies['failed']} refused), {len(record['customExtensions'])} extensions.")
    return record, cookies, [f'{what}: {before[what]} \u2192 {after[what]}' for what in before if before[what] != after[what]]


# ---------------------------------------------------------------------------------------------- proxies: a new address
# Sellers of mobile proxies give a link with each: whoever opens it gets another address after a few seconds.
ROTATE_WAIT, ROTATE_PAUSE = 75, 4                     # seconds: how long the new address is waited for, and between two looks
_rotating = set()


class _OnlyWeb(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, newurl) if newurl.lower().startswith(('http://', 'https://')) else None


def _open_link(link):
    """Open the seller's link from this PC (it is about the proxy, so not through it).  Returns the words of its answer; raises ApiError."""
    opener = urllib.request.OpenerDirector()
    for handler in (urllib.request.ProxyHandler(), urllib.request.HTTPHandler(), urllib.request.HTTPSHandler(), urllib.request.HTTPDefaultErrorHandler(), _OnlyWeb(), urllib.request.HTTPErrorProcessor()):
        opener.add_handler(handler)
    words = lambda raw: ' '.join(re.sub(r'<(script|style).*?</\1>|<[^>]*>', ' ', raw.decode('utf-8', 'replace'), flags=re.S | re.I).split())[:160]
    try:
        with opener.open(urllib.request.Request(link, headers={'User-Agent': geo_lookup.NEUTRAL_USER_AGENT}), timeout=60) as answer:
            return words(answer.read(65536))
    except urllib.error.HTTPError as e:
        try:
            said = words(e.read(65536))
        except (OSError, http.client.HTTPException):
            said = ''
        raise ApiError(502, f"The seller's page answered with an error (HTTP {e.code}){': ' + said if said else ''}.")
    except (OSError, http.client.HTTPException, ValueError) as e:
        reason = getattr(e, 'reason', None) or e
        raise ApiError(502, f"The seller's page could not be opened ({getattr(reason, 'strerror', None) or reason}).")


def new_address(px):
    """Open the link and wait until the proxy comes out somewhere else.  Returns {'before', 'after', 'changed', 'said', ...}."""
    before = (resolve_exit_geo(px, fresh=True) or {}).get('exitIp') or px.get('exitIp') or ''
    said = _open_link(px['rotateUrl'])
    logger.info(f"[Proxies] The link for a new address was opened for {_proxy_address(px)}.")
    if not GEO_LOOKUP_ENABLED:
        return {'before': '', 'after': '', 'changed': None, 'said': said}
    until, after = time.time() + ROTATE_WAIT, ''
    while time.time() < until:
        after = (resolve_exit_geo(px, fresh=True) or {}).get('exitIp') or ''          # (nothing for a while: the modem is dialling)
        if after and after != before:
            break
        time.sleep(ROTATE_PAUSE)
    result = test_single_proxy(px)
    _remember_test_results([result])
    _health_of(px, result)
    return {'before': before, 'after': after, 'changed': bool(after and before and after != before), 'said': said, **{k: result.get(k) for k in ('status', 'error', 'location', 'network', 'networkKind')}}


# ---------------------------------------------------------------------------------------------- proxies: test and watch
def test_single_proxy(px, look_up=True):
    """Does this proxy really work (reached, logged in, a connection to a website opened through it), and where does it come out?"""
    ip, port = str(px.get('ip') or '').strip(), str(px.get('port') or '').strip()
    current_type = str(px.get('type') or 'SOCKS5').strip().upper()
    base = {"id": px.get('id'), "ip": ip, "port": port, "type": current_type, "detectedType": current_type, "typeChanged": False}
    problem = proxy_address_problem(ip, port)
    if not problem and has_foreign_login(px):
        problem = FOREIGN_LOGIN
    if problem:
        return dict(base, status="offline", latency=None, error=problem, kind="address")

    found = geo_lookup.check_proxy(current_type, ip.strip('[]'), int(port), str(px.get('username') or ''), str(px.get('password') or ''), tls_only=px.get('tlsOnly') is True)
    if not found['online']:
        return dict(base, status="offline", latency=None, error=f"It does not work: {found['error']}.", kind=found['kind'])
    detected = found['type']
    exit_geo = resolve_exit_geo(dict(px, type=detected)) if look_up else None
    geo = exit_geo or resolve_ip_geolocation(ip)
    return dict(base, status="online", latency=found['latency'], type=detected, detectedType=detected,
                typeChanged=geo_lookup.bridge_type(current_type) != detected, notice=found['notice'],
                exitIp=(exit_geo or {}).get('exitIp', ''), placeOf='exit' if exit_geo else 'entry' if geo.get('known', True) else 'unknown',
                location=geo.get('location') or 'Online', country=geo.get('country', ''), countryCode=geo.get('countryCode', ''),
                city=geo.get('city', ''), timezone=geo.get('timezone', 'UTC'),
                network=(exit_geo or {}).get('network', ''), networkKind=(exit_geo or {}).get('networkKind', ''))             # (of the exit: the entry of a home proxy is a hosting company's)


def _remember_test_results(results):
    """Write what a test found out into the saved proxies: the real type, the place, the speed."""
    found = {(r['ip'], r['port']): r for r in results if r.get('status') == 'online'}
    if not found:
        return
    try:
        with _proxies_store.lock:
            saved = load_proxies()
            changed = False
            for sp in saved:
                r = found.get((str(sp.get('ip') or '').strip(), str(sp.get('port') or '').strip()))
                if not r:
                    continue
                news = {'latency': r['latency'], 'type': r['detectedType'] if r.get('typeChanged') else sp.get('type')}
                if r.get('placeOf') != 'unknown':          # a lookup that failed does not wipe out a place that was known
                    news.update({k: r.get(k, '') for k in ('location', 'country', 'countryCode', 'city', 'timezone', 'exitIp', 'network', 'networkKind')})
                if any(sp.get(k) != v for k, v in news.items()):
                    sp.update(news)
                    changed = True
            if changed:
                save_proxies(saved)
    except (OSError, store_mod.StoreError) as e:
        logger.warning(f"[Proxies] The test results could not be stored: {e}")


def _health_of(px, result):
    online = result.get('status') == 'online'
    proxy_health_cache[px.get('id')] = {
        'online': online, 'latency': result.get('latency') if online else -1, 'lastChecked': int(time.time()),
        'type': result.get('detectedType') or px.get('type', 'SOCKS5'), 'error': '' if online else result.get('error', ''),
        'location': (px.get('location') or result.get('location') or 'Online') if online else 'Offline',
        'countryCode': (px.get('countryCode') or result.get('countryCode') or '') if online else 'UNKNOWN',
        'timezone': (px.get('timezone') or result.get('timezone') or '') if online else 'UTC',
    }


def test_all_proxies_concurrent(proxies_list, look_up=True):
    if not proxies_list:
        return []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as executor:
        results = list(executor.map(lambda px: test_single_proxy(px, look_up), proxies_list))
    for px, result in zip(proxies_list, results):
        if px.get('id'):
            _health_of(px, result)
    if look_up:
        _remember_test_results(results)
    return results


# The saved proxies are looked at in the background, but only while a dashboard is open: contacting every proxy from this PC's own address all
# day long, also when nobody looks, helps nobody.  GHOSTCORE_PROXY_CHECK_SECONDS sets the pause (default 300; 0 = never).
try:
    PROXY_CHECK_SECONDS = int(os.environ.get('GHOSTCORE_PROXY_CHECK_SECONDS', '300') or 0)
except ValueError:
    PROXY_CHECK_SECONDS = 300
if PROXY_CHECK_SECONDS > 0:
    PROXY_CHECK_SECONDS = max(60, PROXY_CHECK_SECONDS)
_dashboard = {'last_seen': 0.0}
_checking = threading.Event()


def check_saved_proxies():
    if _checking.is_set():
        return
    _checking.set()
    try:
        proxies = load_proxies()
        test_all_proxies_concurrent(proxies, look_up=False)
        ids = {px.get('id') for px in proxies}
        for gone in [k for k in proxy_health_cache if k not in ids]:
            proxy_health_cache.pop(gone, None)
    except Exception as ex:
        logger.warning(f"[Proxies] Background check: {ex}")
    finally:
        _checking.clear()


def housekeeping_loop():
    """Runs as long as the server: closes what belonged to browsers the person closed, stores the traffic counters, looks after the proxies and for a newer engine."""
    next_check = next_engine = next_emptying = next_turn = 0.0
    next_backup = time.time() + 60                                     # (the first minute belongs to whoever has just started GhostCore)
    while True:
        time.sleep(3)
        try:
            sweep_closed_browsers()
            activity.save(force=False)
            for pid in [pid for pid, due in list(_doomed.items()) if due and time.time() >= due]:
                throw_away(pid)
            if time.time() >= next_emptying:
                next_emptying = time.time() + 3600
                empty_old_bin()
            if time.time() >= next_turn:
                next_turn = time.time() + 10
                threading.Thread(target=look_at_timetable, daemon=True).start()
            if time.time() >= next_backup:
                next_backup = time.time() + 600
                threading.Thread(target=backups.run_if_due, daemon=True).start()
            if settings.get('killSwitch') and _shield['tested'] is None and not _shield['busy'] and not host_info.pending() and not kill_switch_problem():
                _shield['tested'] = {'at': int(time.time()), 'result': 'unknown'}                      # (once, also when the test itself fails)
                _in_the_background('testing', _test_kill_switch)
            if time.time() - _dashboard['last_seen'] > 90:              # nobody looks: ask nobody
                continue
            if PROXY_CHECK_SECONDS and time.time() >= next_check:
                next_check = time.time() + PROXY_CHECK_SECONDS
                threading.Thread(target=check_saved_proxies, daemon=True).start()
            if ENGINE_CHECK_ENABLED and time.time() >= next_engine:
                next_engine = time.time() + 3600                       # (GitHub itself is asked twice a day at most: the installer keeps its list for twelve hours)
                if settings.get('engineCheck'):
                    threading.Thread(target=look_for_engine, daemon=True).start()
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
    ), notes


def place_for_launch(profile):
    """Time zone, languages and position for this start: (arguments, notes, where the proxy comes out or None).  Asking the proxy takes a moment."""
    proxy = profile.get('proxy') or {}
    locale = proxy.get('locale', '') or profile.get('locale', '')
    accept = proxy.get('acceptLanguage', '') or profile.get('acceptLanguage', '')
    notes, source, tz, seen = [], 'direct', '', None
    if proxy.get('enabled'):
        tz, locale, accept, source = geo_for_launch(proxy, locale, accept)
        said = {'exit': 'exit address', 'entry': 'entry address (exit lookup unavailable)', 'stored': 'last known place (no lookup possible right now)'}
        logger.info(f"Profile '{profile.get('name')}': time zone / language from the proxy's {said.get(source, 'nothing: its place is unknown')} -> {tz}, {locale}")
        if source == 'unknown':
            notes.append('Nobody could say where this proxy is, so the time zone is UTC. Test the proxy, or type the place into the profile.')
        elif source == 'exit':
            seen = resolve_exit_geo(proxy)                    # (the answer from a moment ago: geo_lookup keeps it)
    else:
        # Direct network: do NOT override timezone — preserve native system timezone.
        # A typed language list without a locale left Intl and Date in the PC's own language while the page said another one.
        typed_locale = locale_for_languages(clean_accept_language(accept))
        if not locale and typed_locale and typed_locale.lower() != 'en-us':
            locale = typed_locale
    geolocation = geolocation_for_launch(proxy, exit_known=source in ('direct', 'exit'))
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
        problem = kill_switch_problem() if settings.get('killSwitch') and 'killswitch' not in accept else ''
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


def open_profile(profile, port=None, url=None, accept=frozenset()):
    """Start the browser of a stored profile and wait until it answers; returns its entry for running_processes.  `port`: for other programs (the automation port), or None.
    Raises stealth_engine.LaunchError with a sentence for the person when it does not start (nothing stays behind then).
    `accept`: what the person said yes to already (see AskFirst)."""
    engine = engine_for(profile, accept)
    arguments, notes = launch_arguments(profile)
    place, more, seen = place_for_launch(profile)
    now, warnings = None, []
    if seen and seen.get('exitIp'):
        now = {'ip': seen['exitIp'], **{k: seen.get(k) for k in ('countryCode', 'country', 'city', 'network', 'networkKind')}, 'proxy': activity_mod.proxy_key(profile['proxy'])}
        warnings = exit_warnings(profile, now, accept)
    details = {'notes': notes + more}
    pid, port, bridge = stealth_engine.launch_stealth_profile(
        port=port, port_reserved=port is not None, wait=True, details=details, url=url or _safe_start_url(profile.get('startUrl')), engine=engine, **arguments, **place)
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


def _launch_in_background(profile, port, accept=frozenset(), front=False):
    profile_id = profile['id']
    try:
        with profile_lock(profile_id):
            if not any(p.get('id') == profile_id for p in load_profiles()):
                raise stealth_engine.LaunchError('The profile was deleted in the meantime.')
            info = open_profile(profile, port, accept=accept)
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
            if is_valid_profile_id(p.get('id')) and p['id'] not in running_processes:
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
            throw_away(profile_id)
        if user_data_dir and os.path.isdir(user_data_dir):
            stealth_engine.clear_stale_locks(user_data_dir)
            if outcome != 'not-running' or not mine():
                cdp_client.remove_devtools_active_port(user_data_dir)
                cdp_client.remove_runtime_marker(user_data_dir)
        return outcome


# ---------------------------------------------------------------------------------------------- browser data on disk
def _looks_like_browser_data(path):
    return os.path.isdir(path) and not os.path.islink(path) and any(os.path.exists(os.path.join(path, n)) for n in ('Default', 'Local State', 'ghostcore_ext'))


PASSING_FOLDERS = ('_erasing_', '_incoming_')         # on their way out of the disk, or into the list (see "moving a whole profile")
_passing = set()                                      # the ones this GhostCore is busy with


def tidy_profiles_folder():
    """Remove what a GhostCore that was killed in the middle of it left behind."""
    try:
        for name in os.listdir(PROFILES_BASE_DIR):
            if name.startswith(PASSING_FOLDERS) and name not in _passing:
                shutil.rmtree(profile_move.long_path(os.path.join(PROFILES_BASE_DIR, name)), ignore_errors=True)
    except OSError as e:
        logger.warning(f'[Profiles] {e}')


def erase_browser_data(path):
    """Delete one profile's browser folder (cookies, logins, history ...) for good.  Raises OSError / ValueError when it does not."""
    base = os.path.realpath(PROFILES_BASE_DIR)
    if not path or os.path.dirname(os.path.realpath(path)) != base:
        raise ValueError('not a profile folder')
    if not os.path.isdir(path):
        return
    if not _looks_like_browser_data(path):
        raise ValueError('this folder does not look like browser data')
    if cdp_client.find_running_browser(path):
        raise OSError('its browser is still open')
    # renaming first is all or nothing: when a file is still in use Windows refuses, and the folder stays complete
    doomed = os.path.join(base, f'_erasing_{uuid.uuid4().hex[:12]}')
    _passing.add(os.path.basename(doomed))
    for attempt in range(12):
        try:
            os.rename(path, doomed)
            break
        except OSError:
            if attempt == 11:
                raise
            time.sleep(0.5)                          # a browser that has just closed holds its files a moment longer
    doomed = profile_move.long_path(doomed)          # (websites with long names make files that Windows finds, and deletes, only under this kind of path)
    shutil.rmtree(doomed, ignore_errors=True)
    if os.path.isdir(doomed):
        time.sleep(1.0)
        shutil.rmtree(doomed)


def _folder_size(path, deadline):
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
        if time.time() > deadline:
            break
    return total


def leftover_folders():
    """Browser folders no profile uses any more: deleting a profile left its cookies, logins and history on the disk without a word."""
    ids = [p['id'] for p in load_profiles() if is_valid_profile_id(p.get('id'))] + sorted(binned_ids())
    used = {os.path.normcase(os.path.abspath(get_profile_user_data_dir(i) or '')) for i in ids}
    out, deadline = [], time.time() + 8
    for name in sorted(os.listdir(PROFILES_BASE_DIR)):
        path = os.path.join(PROFILES_BASE_DIR, name)
        owner = stealth_engine.folder_owner(path)
        if os.path.normcase(os.path.abspath(path)) in used or owner in ids or not _looks_like_browser_data(path):
            continue
        if name.startswith(PASSING_FOLDERS) or (owner is None and any(name.startswith(i + '_') for i in ids)):
            continue
        out.append({'folder': name, 'megabytes': round(_folder_size(path, deadline) / 1048576, 1), 'lastUsed': int(os.path.getmtime(path))})
    return out


# ---------------------------------------------------------------------------------------------- recycle bin
# A deleted profile stays in recycle_bin.json for 30 days, and what its browser stored stays where it is.  "Bring back" gives all of it back, with cookies and logins.
BIN_DAYS = 30


def _bin_entries():
    """[{'deletedAt': seconds, 'profile': {...}}] as they are stored, what was deleted last comes first."""
    stored, now = _bin_store.read(default=[]), int(time.time())
    return [{'deletedAt': e['deletedAt'] if isinstance(e.get('deletedAt'), int) and e['deletedAt'] > 0 else now, 'profile': e['profile']} for e in (stored if isinstance(stored, list) else [])
            if isinstance(e, dict) and isinstance(e.get('profile'), dict) and is_valid_profile_id(e['profile'].get('id'))]


def load_bin():
    return secure_store.reveal_all(_bin_entries())


def binned_ids():
    return {e['profile']['id'] for e in _bin_entries()}


def _change_bin(add=(), drop=()):
    with _bin_store.lock:
        entries, new = _bin_entries(), {p['id'] for p in add}
        kept = [e for e in entries if e['profile']['id'] not in new and e['profile']['id'] not in drop]
        if new or len(kept) < len(entries):
            fresh = [{'deletedAt': int(time.time()), 'profile': {k: v for k, v in p.items() if k not in ('status', 'pid')}} for p in add]
            _bin_store.write(secure_store.protect_all(fresh + kept), backups=False)


def bring_back(ids):
    """From the recycle bin into the list.  Returns the profiles that came back."""
    with _profiles_lock:
        listed = {p.get('id') for p in load_profiles()}
        back = _checked_profiles([e['profile'] for e in load_bin() if e['profile']['id'] in ids and e['profile']['id'] not in listed])
        if back:
            update_profiles(back)
    return back


def erase_from_bin(ids):
    """For good: what the browser stored, the settings, the counters, the place in the backups.  Returns what could not be erased: [{'id', 'name', 'error'}]."""
    problems = []
    for entry in [e for e in _bin_entries() if e['profile']['id'] in ids]:
        pid = entry['profile']['id']
        with profile_lock(pid):
            if pid in _profile_ids():                         # it is in the list again: then this is only an old note, and its data is in use
                _change_bin(drop=[pid])
                continue
            try:
                erase_browser_data(get_profile_user_data_dir(pid))
            except ValueError:                               # no browser ever stored anything there
                pass
            except OSError as e:
                problems.append({'id': pid, 'name': str(entry['profile'].get('name') or pid), 'error': str(e.strerror or e)})
                continue
            forget_for_good([pid])
            _change_bin(drop=[pid])
        logger.info(f"[Recycle bin] '{pid}' is erased for good.")
    return problems


def empty_old_bin():
    old = [e['profile']['id'] for e in _bin_entries() if time.time() - e['deletedAt'] > BIN_DAYS * 86400]
    for p in erase_from_bin(old) if old else []:
        logger.warning(f"[Recycle bin] '{p['id']}' could not be erased after {BIN_DAYS} days ({p['error']}). GhostCore tries again.")


def forget_for_good(ids):
    activity.forget(ids)
    forget_in_backups(ids)
    times.forget_profiles(ids)


def _profile_ids():
    stored = _profiles_store.read(default=[])
    return {p.get('id') for p in stored if isinstance(p, dict)} if isinstance(stored, list) else set()


def delete_profiles(ids, erase):
    """Remove profiles: a running browser is closed first.  They go into the recycle bin; with `erase` they are erased for good, with everything their browsers stored.  Returns the answer
    for the dashboard."""
    folders, problems = {}, []
    # All locks at once and until the end: a profile that is just starting is waited for and closed, and nothing can start one in between.
    locks = [profile_lock(pid) for pid in sorted(set(ids))]
    for lock in locks:
        lock.acquire()
    try:
        for_one_visit = {pid for pid in ids if is_throw_away(pid)}              # (the promise holds here too, tick or no tick)
        for pid in ids:
            folders[pid] = get_profile_user_data_dir(pid)
            stop_profile(pid)
        for_good = set(ids) if erase else for_one_visit
        profiles = update_profiles(remove=ids, for_good=for_good)
        forget_for_good(for_good)
        for pid in ids:
            launch_errors.pop(pid, None)
            _doomed.pop(pid, None)
            if pid in for_good:
                try:
                    erase_browser_data(folders[pid])
                except (OSError, ValueError) as e:
                    problems.append({'id': pid, 'folder': os.path.basename(folders[pid] or ''), 'error': str(getattr(e, 'strerror', None) or e)})
    finally:
        for lock in locks:
            lock.release()
    return {"success": True, "profiles": with_status(profiles), "revision": _revision['n'], "notErased": problems, "binned": len(binned_ids())}


# ---------------------------------------------------------------------------------------------- throw-away profiles
# A profile with `throwAway` is good for one visit: once its browser is closed, by whomever, everything GhostCore has about it is erased.  "Keep this profile" in the dashboard
# takes the mark away in time.  If GhostCore or the PC goes off in the middle, the next start of GhostCore finishes the job.
_doomed = {}                   # the ones that are closed and not erased yet: profile id -> 0 (somebody is at it) or when to try again (a file was still in use)
ERASE_AGAIN_SECONDS = 30


def is_throw_away(profile_id):
    stored = _profiles_store.read(default=[])
    return any(isinstance(p, dict) and p.get('id') == profile_id and p.get('throwAway') is True for p in stored) if isinstance(stored, list) else False


def throw_away(profile_id):
    """Erase it if it is one of these.  In the background: whoever saw that its browser is gone may hold its lock, and a big folder takes a moment."""
    if is_throw_away(profile_id):
        _doomed[profile_id] = 0
        threading.Thread(target=erase_throw_away, args=(profile_id,), daemon=True).start()
    else:
        _doomed.pop(profile_id, None)


def forget_in_backups(ids):
    """The copies of the profile list (.bak and the daily ones) hold name, note and proxy of profiles that are gone.  Right for the others, but not for these."""
    if ids:
        _profiles_store.scrub(lambda data: [p for p in data if not (isinstance(p, dict) and p.get('id') in ids)]
                              if isinstance(data, list) and any(isinstance(p, dict) and p.get('id') in ids for p in data) else None)


def erase_throw_away(profile_id):
    """What its browser stored, its entry in the list, its counters, its place in the backups.  Returns True when nothing is left to do."""
    try:
        with profile_lock(profile_id):
            if not is_throw_away(profile_id) or profile_id in running_processes:              # deleted or kept in the meantime, or open again
                _doomed.pop(profile_id, None)
                return True
            erase_browser_data(get_profile_user_data_dir(profile_id))
            update_profiles(remove=[profile_id], for_good=[profile_id])
            forget_for_good([profile_id])
            launch_errors.pop(profile_id, None)
            _doomed.pop(profile_id, None)
        logger.info(f"[Throw-away] '{profile_id}' was closed and is erased.")
        return True
    except Exception as e:
        _doomed[profile_id] = time.time() + ERASE_AGAIN_SECONDS
        reason = str(getattr(e, 'strerror', None) or e)
        launch_errors[profile_id] = {'text': f'This throw-away profile is closed, but its data could not be erased yet ({reason}). GhostCore tries again.', 'at': (launch_errors.get(profile_id) or {}).get('at') or int(time.time()), 'erase': True}
        logger.warning(f"[Throw-away] '{profile_id}' could not be erased yet: {reason}")
        return False


def erase_closed_throw_aways():
    """At the start: the ones whose browser was closed while GhostCore did not run.  One that was never opened stays."""
    used = activity.all_used()
    for p in load_profiles():
        pid = p.get('id')
        if p.get('throwAway') is True and is_valid_profile_id(pid) and pid not in running_processes and (pid in used or cdp_client.read_runtime_marker(get_profile_user_data_dir(pid))):
            throw_away(pid)


# ---------------------------------------------------------------------------------------------- start without GhostCore (.bat and command line)
def _one_line(value):
    """Text for a command line: no line breaks, no quotes (nothing in a browser switch needs one)."""
    return re.sub(r'[\x00-\x1f\x7f"\u201c\u201d]', '', '' if value is None else str(value)).strip()


def _bat_safe(value, default=''):
    """Strip characters that cmd.exe would treat as syntax from text placed in a .bat file."""
    text = re.sub(r'[&|<>^%`!]', '', _one_line(value)).strip()
    return text or default


def _safe_start_url(value):
    url = _one_line(value)
    return url if re.match(r'^(https?://\S+|about:blank)$', url, re.I) else 'about:blank'


def build_launcher(prof):
    """How to start this profile without GhostCore: the .bat file, and the same line for the Command Prompt and PowerShell.
    One place makes all three, from cleaned values and the profile's real folder.  Returns a dict with 'notes': what is missing this way."""
    px_cfg = prof.get('proxy') or {}
    hardware, res = prof.get('hardware') or {}, prof.get('resolution') or {}
    user_data_dir = get_profile_user_data_dir(prof['id'])
    os.makedirs(user_data_dir, exist_ok=True)
    stealth_engine.remember_folder_owner(user_data_dir, prof['id'])
    has_proxy = bool(px_cfg.get('enabled'))
    if has_proxy and proxy_address_problem(px_cfg.get('ip'), px_cfg.get('port')):
        raise ApiError(400, proxy_address_problem(px_cfg.get('ip'), px_cfg.get('port')))
    px_locale = _one_line(px_cfg.get('locale') or prof.get('locale') or '')
    px_webrtc = profile_rules.webrtc_mode(px_cfg.get('webrtc'))
    px_tz = str(px_cfg.get('timezone') or '') if has_proxy else ''
    px_tz = px_tz if _TZ_RE.match(px_tz) else ''
    useragent = _one_line(stealth_engine.sanitize_user_agent(str(prof.get('useragent') or '')))
    if prof['id'] in running_processes:
        ext_dir = os.path.join(user_data_dir, 'ghostcore_ext')          # in use right now: leave its files alone
    else:
        ext_dir = stealth_engine.prepare_profile_extension(
            profile_id=prof['id'], user_data_dir=user_data_dir,
            webgl_vendor=hardware.get('webGlVendor', 'Google Inc. (NVIDIA)'),
            webgl_renderer=hardware.get('webGlRenderer', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4090 (0x00002684) Direct3D11 vs_5_0 ps_5_0, D3D11)'),
            cpu_cores=hardware.get('cpuCores', 8), memory_gb=hardware.get('memoryGb', 16), beyond_pc=hardware.get('beyondPc') is True,
            timezone_id=px_tz, width=res.get('width', 1920), height=res.get('height', 1080), useragent=useragent,
            fingerprint_seed=prof.get('fingerprintSeed') or prof.get('canvasSeed') or prof['id'], locale=px_locale,
            accept_language=px_cfg.get('acceptLanguage') or prof.get('acceptLanguage') or '', webrtc=px_webrtc, cdp_workers=False, os_name=prof.get('os'), proxied=has_proxy)
    custom, notes = stealth_engine.usable_extensions(prof.get('customExtensions'), user_data_dir, renew=prof['id'] not in running_processes)

    args = [f'--user-data-dir={user_data_dir}']
    if prof.get('automationPort') is True:
        args += ['--remote-debugging-port=9222', f'--remote-allow-origins={stealth_engine.get_cdp_allowed_origins(9222)}']
    args += [f'--load-extension={",".join([ext_dir] + custom)}', '--extension-mime-request-handling=always-prompt-for-install', stealth_engine.ENGINE_FEATURES_ARG,
             '--enable-extensions', '--silent-debugger-extension-api', '--window-size=%d,%d' % stealth_engine.claimed_screen(int(res.get('width', 1920)), int(res.get('height', 1080))),
             f'--user-agent={useragent}', '--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--disable-breakpad']
    if re.match(r'^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$', px_locale):
        args.append(f'--lang={px_locale}')
    if has_proxy:
        kind = stealth_engine.bridge_type_of(f"{px_cfg.get('type') or 'socks5'}://").lower()
        ip = str(px_cfg['ip']).strip().strip('[]')
        address = f"{'[' + ip + ']' if ':' in ip else ip}:{str(px_cfg['port']).strip()}"
        args.append(f"--proxy-server={kind}://{address}")
        if is_local_address(ip) and re.match(r'^[0-9a-fA-F.:]+$', ip):
            args.append(f'--ip-address-space-overrides={address}=public')          # (see stealth_engine.bridge_switches)
        notes.append('Started this way, web pages can still make this PC look up a name (with the address of a WebRTC call server). GhostCore prevents that.')
        if px_cfg.get('username') or px_cfg.get('password'):
            notes.append('This proxy needs a login. Started this way the browser cannot log in to a SOCKS proxy at all, so no page will load. Start the profile from GhostCore instead.'
                         if kind.startswith('socks') else
                         'This proxy needs a login. Started this way the browser asks for the user name and password in a window.')
    else:
        args.append('--no-proxy-server')
    args += profile_rules.webrtc_args(px_webrtc, bool(has_proxy))
    args.append(_safe_start_url(prof.get('startUrl')))
    notes.append("Started this way, the browser's own time zone, language and location settings are not covered (GhostCore sets them while it runs); only the page protection is active.")

    chrome = CHROME_EXEC or os.path.join(BASE_DIR, 'browser_core', 'chrome.exe')
    if firewall.in_the_way(chrome) and not (has_proxy and re.match(r'(127\.[\d.]+|::1|localhost)$', ip, re.I)):     # without the bridge even a profile with a proxy has to leave this PC by itself
        try:
            chrome = _direct_engine(chrome)
        except stealth_engine.LaunchError as e:
            raise ApiError(409, str(e)) from e
        if has_proxy:
            notes.append('The kill switch does not cover a profile that is started this way.')
    quoted = lambda a: f'"{a}"' if re.search(r'[\s&|<>^(),;!%\']', a) or not a else a
    for_bat = lambda a: quoted(a).replace('%', '%%')
    for_ps = lambda a: "'" + a.replace("'", "''") + "'"
    title = _bat_safe(prof.get('name'), 'profile')
    bat = ['@echo off', 'chcp 65001 >nul', f'title GhostCore - {title}', f'echo Starting GhostCore profile: {title}']
    if px_tz:
        bat.append(f'set "TZ={px_tz}"')
    bat.append(f'start "" "{chrome.replace("%", "%%")}" ' + ' '.join(map(for_bat, args)))
    return {"userDataDir": user_data_dir, "extensionDir": ext_dir, "chromePath": chrome, "notes": notes, "bat": '\r\n'.join(bat) + '\r\n',
            "cmd": f'"{chrome}" ' + ' '.join(map(quoted, args)), "powershell": '& ' + ' '.join(map(for_ps, [chrome] + args))}


# ---------------------------------------------------------------------------------------------- kill switch
_shield = {'busy': '', 'error': '', 'tested': None}           # busy: 'asking' (Windows waits for the person) or 'testing'; tested: {'at', 'result'} (firewall.try_direct)
_shield_lock = threading.Lock()


def _own_engine():
    """The portable engine of GhostCore, or None.  The rule names a program: never the Chrome or Edge somebody uses for other things."""
    current = get_chrome_executable()
    return current if current and os.path.normcase(os.path.dirname(os.path.abspath(current))) == os.path.normcase(setup.ENGINE_DIR) else None


def kill_switch():
    """For the Settings page."""
    engine, wanted = _own_engine(), settings.get('killSwitch')
    why = firewall.problem_with(engine or '') or ('' if engine else "The kill switch needs GhostCore's own browser engine. Install it first.")
    return {"available": not why, "why": why, "on": bool(engine) and firewall.blocks(engine), "there": bool(firewall.own_rule(engine)), "wanted": wanted,
            "offFor": firewall.switched_off_for(), **_shield}


def kill_switch_problem():
    """What is wrong with the kill switch the person wants, in one sentence, or ''."""
    engine, off = _own_engine(), firewall.switched_off_for()
    if not engine or not firewall.blocks(engine):
        return 'The kill switch is meant to be on, but its rule is not in the Windows Firewall any more.'
    if off:
        return f'The kill switch is on, but the Windows Firewall is switched off for {" and ".join(off)} networks.'
    if (_shield['tested'] or {}).get('result') == 'open':
        return 'The rule of the kill switch is there, but Windows does not apply it (does another security program manage the firewall?).'
    return ''


def _test_kill_switch():
    _shield['busy'] = 'testing'
    _shield['tested'] = {'at': int(time.time()), 'result': firewall.try_direct(_own_engine())}
    logger.info(f"[Kill switch] a direct connection was tried: {_shield['tested']['result']}")


def _in_the_background(what, work):
    """Run one thing with the kill switch at a time.  (Windows may wait for the person's answer for minutes.)"""
    with _shield_lock:
        if _shield['busy']:
            raise ApiError(409, 'Windows is still waiting for your answer. Look for a window that asks about the firewall, perhaps behind this one or in the task bar.'
                                if _shield['busy'] == 'asking' else 'The kill switch is being tested right now.')
        _shield.update(busy=what, error='')

    def run():
        try:
            work()
        except firewall.FirewallError as e:
            _shield['error'] = str(e)
            logger.warning(f'[Kill switch] {e}' + (f' ({e.detail})' if e.detail else ''))
        except Exception as e:
            _shield['error'] = f'That did not work ({e}). ghostcore.log has the details.'
            logger.exception('[Kill switch]')
        finally:
            _shield['busy'] = ''
    threading.Thread(target=run, daemon=True).start()


def switch_kill_switch(on):
    engine = _own_engine()
    problem = firewall.problem_with(engine or '') or ('' if engine else "The kill switch needs GhostCore's own browser engine.")
    if problem:
        raise ApiError(409, problem)
    sweep_closed_browsers()
    cut_off = [str(i.get('name') or i['id']) for i in list(running_processes.values()) if i.get('bridge') is None and _same_file(i.get('engine') or engine, engine)]
    if on and cut_off:
        raise ApiError(409, f'Close the open profiles without a proxy first ({", ".join(sorted(cut_off))[:200]}): the kill switch would cut their connection. They work again when you start them anew.')

    def work():
        firewall.switch_rule(engine, on)
        settings.change({'killSwitch': on})
        _shield['tested'] = None
        logger.info(f"[Kill switch] switched {'on' if on else 'off'}.")
        if on:
            _test_kill_switch()
    _in_the_background('asking', work)


def _same_file(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


# ---------------------------------------------------------------------------------------------- checking a profile (profile_check.py)
# One check at a time: two would disturb each other's measurements.  The answer stays here until the next check, or until GhostCore ends; nothing of it is stored.
_check = {'state': 'none'}               # state: 'none', 'running', 'done', 'failed' (with `error`) or 'stopped'
_check_stop, _check_lock = threading.Event(), threading.Lock()


def checking():
    return _check['state'] == 'running'


def _real_proxy(profile, seen, notes):
    """What a check says about the profile's own proxy.  It is asked where it comes out, as at every start; the test pages go through the stand-in instead."""
    out = []

    def add(ok, name, detail=''):
        out.append(check_rules.Finding({True: 'PASS', False: 'FAIL', None: 'INFO'}[ok], name, '' if ok else str(detail), 'proxy'))
    tested = test_single_proxy(profile['proxy'])
    add(tested['status'] == 'online', 'your proxy answers and opens websites', tested.get('error'))
    if tested['status'] == 'online':
        if seen and seen.get('exitIp'):
            add(True, 'the time zone belongs to the place where your proxy comes out')
            add(None, 'your proxy comes out in', f"{', '.join(t for t in (seen.get('city'), seen.get('country')) if t) or 'a place nobody knows'} (answers in {tested['latency']} ms)")
            if activity_mod.whose(seen) or seen.get('network'):
                add(None, 'its address belongs to', activity_mod.whose(seen) or seen['network'])
        elif notes:
            add(False, 'the time zone belongs to the place where your proxy comes out', ' '.join(notes))
        else:
            add(None, 'the place of your proxy', 'It could not be asked where it comes out right now, so the last known place, or the one of its own address, was used.')
    if settings.get('killSwitch'):
        problem = kill_switch_problem()
        add(not problem, 'the kill switch is in place', problem)
    return out


def _claims(profile, arguments, place):
    """The profile in one line, for a report: what it says about itself, nothing that could name the person or the proxy."""
    proxy, languages = profile.get('proxy') or {}, stealth_engine.plain_language_list(place.get('accept_language') or '', place.get('locale') or '')
    return ', '.join([str(profile.get('os') or 'Windows'), arguments['webgl_renderer'], f"{arguments['cpu_cores']} threads", f"{arguments['memory_gb']} GB", f"{arguments['width']}x{arguments['height']}",
                      f"languages {' '.join(languages)}", f"time zone {place.get('timezone_id') or 'of this PC'}", f"WebRTC {arguments['webrtc']}",
                      f"proxy {proxy.get('type')}" if proxy.get('enabled') else 'no proxy', *(['more than this PC has allowed'] if arguments['beyond_pc'] else [])])


def _check_in_background(profile, stopped):
    now, t0, name, end = _check, time.time(), profile.get('name'), {'state': 'failed', 'error': 'The check was cut off.'}
    try:
        engine = engine_for(profile, QUESTIONS)              # (nothing leaves this PC, so a missing kill switch is only reported)
        arguments, left_out = launch_arguments(profile)
        proxied = bool((profile.get('proxy') or {}).get('enabled'))
        if proxied:
            now['steps'].append('Your proxy is asked where it comes out')
        place, notes, seen = place_for_launch(profile)
        about_proxy = _real_proxy(profile, seen, notes) if proxied else []
        now['claims'] = _claims(profile, arguments, place)
        found, report = profile_check.check(arguments, place, engine, now['steps'].append, stopped)
        result = profile_check.summary(found + about_proxy)
        result['choices'] = profile_check.choices(profile, host_info.current(CHROME_EXEC), report, place, seen)
        if arguments['custom_extensions']:
            left_out.append('Your own extensions were left out: what they change in pages is not part of this check.')
        result['left_out'] = left_out + [note for note in report['notes'] if note not in left_out]
        end = {'state': 'done', 'result': result}
        logger.info(f"[Check] '{name}': {result['passed']} checks passed, {result['failed']} failed ({time.time() - t0:.0f} s).")
        for bad in (b for g in result['groups'] for b in g['bad']):
            logger.warning(f"[Check] '{name}': FAILED {bad['text']} -> {bad['detail']}")
    except profile_check.Stopped:
        end = {'state': 'stopped'}
    except (profile_check.CheckError, stealth_engine.LaunchError) as e:
        end = {'state': 'failed', 'error': str(e)}
        logger.warning(f"[Check] '{name}': {e}")
    except Exception as e:
        end = {'state': 'failed', 'error': f'The check could not be finished ({type(e).__name__}). ghostcore.log has the details.'}
        logger.exception(f"[Check] '{name}'")
    finally:
        now.update(end, seconds=int(time.time() - t0))                         # (all at once: the dashboard looks at any moment)


def start_check(profile):
    """Check one profile in the background."""
    global _check, _check_stop
    with _check_lock:
        if checking():
            raise ApiError(409, 'Another profile is being checked right now. One check at a time, otherwise they disturb each other.')
        _check_stop = threading.Event()
        _check = {'state': 'running', 'id': profile['id'], 'name': str(profile.get('name') or ''), 'at': int(time.time()), 'steps': [], 'error': ''}
    threading.Thread(target=_check_in_background, args=(profile, _check_stop), daemon=True).start()


def report_text():
    """For "Copy a report": this GhostCore, this PC, the last check and the last warnings, without anything secret (report.py)."""
    engine, host = CHROME_EXEC, host_info.current(CHROME_EXEC)
    gpu = ((host.get('gpu') or {}).get('webgl') or {}).get('renderer') or 'unknown'
    screen = 'screen {}x{} at {} %'.format(*host['screen'], round((host.get('dpr') or 1) * 100)) if host.get('screen') else 'screen unknown'
    wanted, shield, profiles, proxies = settings.all(), kill_switch(), load_profiles(), load_proxies()
    proxied = sum(1 for p in profiles if (p.get('proxy') or {}).get('enabled'))
    facts = [
        ('GhostCore', f'{BUILD}, {report_mod.system_line()}'),
        ('Browser engine', f'{stealth_engine.get_installed_chromium_version()[1]}, {os.path.basename(os.path.dirname(engine))}/{os.path.basename(engine)}' if engine else 'none'),
        ('This PC', f"{host.get('os') or 'not Windows'}, {host.get('threads')} threads, {host.get('deviceMemory')} GB, {screen}, {gpu} (read from the {host.get('source')})"),
        ('Profiles', f'{len(profiles)}, {proxied} with a proxy, {len(running_processes)} open; {len(proxies)} stored proxies'),
        ('Settings', ', '.join(f"{name} {'on' if wanted[name] else 'off'}" for name in app_settings.SWITCHES)),
        ('Kill switch', f"{'on' if shield['on'] else 'off'}, wanted {'on' if shield['wanted'] else 'off'}, last test {(shield['tested'] or {}).get('result', 'none')}{', ' + shield['why'] if shield['why'] else ''}"),
        ('Switches', ', '.join(f"{k}={v if v in ('0', '1') else '...'}" for k, v in sorted(os.environ.items()) if k.startswith('GHOSTCORE_')) or 'none'),
    ]
    known = report_mod.known_secrets(profiles + [e['profile'] for e in load_bin()], proxies, API_TOKEN)
    if _check.get('name'):
        known.setdefault(_check['name'], '[the profile]')               # (it may have another name by now, or be gone)
    mask = report_mod.Mask(known)
    return report_mod.text(facts, mask, _check if _check['state'] in ('done', 'failed') else None, report_mod.last_warnings(LOG_FILE))


# ---------------------------------------------------------------------------------------------- browser engine
ENGINE_BUSY = ('starting', 'downloading', 'extracting')
chromium_install_state = {"status": "idle", "percent": 0, "mb_done": 0, "mb_total": 0, "label": "", "error": None}
_install_lock = threading.Lock()


def _engine_in_use():
    """Why the engine cannot be replaced right now, or ''."""
    if checking():
        return 'A profile is being checked right now. Wait until the check is finished.'
    return 'Close every running profile first: the browser engine cannot be replaced while it is in use.' if running_processes or _launching else ''


def _engine_changed():
    get_chrome_executable()
    _shield['tested'] = None                                # (housekeeping tries again)
    host_info.invalidate()                                  # a new browser: read this PC again
    host_info.start_background(CHROME_EXEC)


def start_engine_install(version):
    """Download and install a browser engine in the background.  `version` is a version number or a release tag, nothing else: the address is
    always built from the official release list."""
    global chromium_install_state
    version = str(version or '').strip()
    if version and not setup.VERSION_RE.match(version):
        raise ApiError(400, 'That is not a version number (example: 158.0.8127.88).')
    sweep_closed_browsers()
    if _engine_in_use():
        raise ApiError(409, _engine_in_use())
    with _install_lock:
        if chromium_install_state.get('status') in ENGINE_BUSY:
            raise ApiError(409, 'Chromium installation already in progress.')
        chromium_install_state = {"status": "starting", "percent": 0, "mb_done": 0, "mb_total": 0, "label": "", "error": None}

    def run():
        try:
            done = setup.download_and_setup_portable_chromium(force_interactive=False, chosen_version=version or None, progress_callback=chromium_install_state.update,
                                                              may_replace=lambda: not _engine_in_use())
            if not done and chromium_install_state.get('status') != 'error':
                chromium_install_state.update(status='error', error='The engine could not be installed. ghostcore.log has the details.')
            _engine_changed()
        except Exception as ex:
            logger.exception('[Engine] installation failed')
            chromium_install_state.update(status='error', error=str(ex))
    threading.Thread(target=run, daemon=True).start()


ENGINE_CHECK_ENABLED = os.environ.get('GHOSTCORE_ENGINE_CHECK', '1').strip() != '0'
ENGINE_LATER_SECONDS = 3 * 24 * 3600
_engine_news = {'at': 0.0, 'newest': None, 'tested': None, 'from': ''}
_engine_look = threading.Lock()


def look_for_engine(now=False):
    """Which engines are there?  (GitHub's public list of releases; `now`: ask even when the stored list is fresh.)"""
    with _engine_look:
        releases = setup.fetch_all_releases(force_refresh=now)
        _engine_news.update({'at': time.time(), 'newest': setup.newest_release(releases), 'from': setup.release_source(),
                             'tested': setup.newest_release([r for r in releases if int(r['major']) <= setup.TESTED_MAJOR])})


def engine_news():
    """Is there a newer engine than the one in use?  Only said for our own portable engine: an installed Chrome looks after itself.  When the newest one belongs to a
    series this GhostCore was not tested with, `safe` is the newest one it was tested with (if that is newer than the one in use)."""
    current, installed, newest, wanted = get_chrome_executable(), stealth_engine.get_installed_chromium_version()[1], _engine_news['newest'], settings.all()
    ours = bool(current) and os.path.normcase(os.path.dirname(os.path.abspath(current))) == os.path.normcase(setup.ENGINE_DIR)
    is_newer = lambda r: bool(ours and r and setup.version_key(installed) and setup.version_key(r['version']) > setup.version_key(installed))
    brief = lambda r: {k: r[k] for k in ('version', 'tag', 'major')} if r else None
    newer, tested = is_newer(newest), bool(newest) and int(newest['major']) <= setup.TESTED_MAJOR
    return {"installed": installed if current else '', "ours": ours, "newer": newer, "newest": brief(newest), "safe": brief(_engine_news['tested']) if not tested and is_newer(_engine_news['tested']) else None,
            "later": newer and wanted['engineLater'] == newest['version'] and wanted['engineLaterUntil'] > time.time(), "tested": tested, "testedMajor": setup.TESTED_MAJOR,
            "lookedAt": int(_engine_news['at']), "from": _engine_news['from'], "allowed": ENGINE_CHECK_ENABLED}


def roll_back_engine():
    """The engine from before the last installation takes its place again (it was kept for this)."""
    sweep_closed_browsers()
    if _engine_in_use() or chromium_install_state.get('status') in ENGINE_BUSY:
        raise ApiError(409, _engine_in_use() or 'Chromium installation already in progress.')
    try:
        setup.rollback_engine()
    except (RuntimeError, OSError) as e:
        raise ApiError(409, str(e))
    _engine_changed()
    return {"success": True, "version": stealth_engine.get_installed_chromium_version()[1]}


# ---------------------------------------------------------------------------------------------- access
# The dashboard is served by this same server, so cross-origin (CORS) access is never needed.  The API exposes proxy logins and session
# cookies, so by default it listens on this PC only and rejects requests whose Host / Origin header does not point at this server (blocks
# DNS rebinding and cross-site requests).  GHOSTCORE_ALLOW_LAN=1 opts in to listening on the network: then the header must name an address of
# this PC, and everything (also the login) travels unencrypted.
ALLOW_LAN = os.environ.get('GHOSTCORE_ALLOW_LAN', '').strip() == '1'
BIND_HOST = '0.0.0.0' if ALLOW_LAN else '127.0.0.1'
ALLOWED_HOSTS = {f'localhost:{PORT}', f'127.0.0.1:{PORT}', f'[::1]:{PORT}'}
EXTRA_HOSTS = {h.strip().lower() for h in os.environ.get('GHOSTCORE_ALLOWED_HOSTS', '').split(',') if h.strip()}

# Strict policy: only files served by this server may run or load; no inline scripts, no third parties.
SECURITY_HEADERS = (
    ('Content-Security-Policy',
     "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
     "img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; "
     "form-action 'self'; frame-ancestors 'none'"),
    ('Referrer-Policy', 'same-origin'),              # (other websites learn nothing.  With "no-referrer" the browser sends "Origin: null" with our own login form, and that is refused)
    ('X-Frame-Options', 'DENY'),
    ('Cross-Origin-Opener-Policy', 'same-origin'),
    ('Cross-Origin-Resource-Policy', 'same-origin'),
    ('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), usb=(), serial=(), hid=(), bluetooth=(), payment=(), clipboard-read=()'),
)

MAX_BODY_BYTES = 32 * 1024 * 1024   # largest accepted POST body (cookie imports can be big)

# Only the dashboard's own UI files may be fetched as static content.  Everything else in the project folder (profiles.json, proxies.json*,
# .git, logs, source files, browser_core, ...) is never served.
STATIC_FILES = {'/', '/index.html', '/index.css', '/app.js', '/boot.js', '/matrix_bg.js', '/rabbit.js', '/favicon.ico'}
STATIC_PREFIXES = ('/assets/', '/src/data/')

# ---------------------------------------------------------------------------------------------- access token and sessions
# Another program on this PC (or another user of a shared one) must not launch profiles or read cookies just because it can reach 127.0.0.1.
#   * The access token (ghostcore.token next to server.py) is the master key.  Scripts send it as the X-GhostCore-Token header.
#   * The browser never keeps it.  GhostCore opens the dashboard with a code that works once (?gc_login=...); it is swapped for a session
#     cookie that runs out after a week without use.  Cookies are shared by every program on "localhost", whatever its port, so the
#     cookie is not the token and the token cannot be worked out from it.
#   * Without either, the lock page asks for the token.
# GHOSTCORE_API_TOKEN overrides the stored value.
TOKEN_FILE = os.path.join(BASE_DIR, 'ghostcore.token')
SESSION_COOKIE = 'gc_session'
SESSION_SECONDS = 7 * 24 * 3600
LOGIN_CODE_SECONDS = 600
TOKEN_PREFIX = 'gc2_'               # tokens without it were in the browser's cookies, its history and (blocked requests) the log: replaced once
_previous_token = ''


def load_or_create_api_token():
    global _previous_token
    env = os.environ.get('GHOSTCORE_API_TOKEN', '').strip()
    if len(env) >= 16 and re.fullmatch(r'[A-Za-z0-9._~-]+', env):
        return env
    try:
        with open(TOKEN_FILE, 'r', encoding='utf-8') as f:
            stored = f.read().strip()
        if len(stored) >= 32 and re.fullmatch(r'[A-Za-z0-9_-]+', stored):
            if stored.startswith(TOKEN_PREFIX):
                return stored
            _previous_token = stored
    except (OSError, ValueError):
        pass
    fresh = TOKEN_PREFIX + secrets.token_urlsafe(32)
    try:
        fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(fresh)
    except OSError as e:
        logger.warning(f"[Security] Could not store the access token ({e}); it only lasts until GhostCore stops.")
    return fresh


API_TOKEN = load_or_create_api_token()


def _token_matches(candidate):
    return bool(candidate) and hmac.compare_digest(str(candidate).encode('utf-8'), API_TOKEN.encode('utf-8'))


def _sign_session(body):
    key = hmac.new(API_TOKEN.encode('utf-8'), b'ghostcore session 1', hashlib.sha256).digest()
    return hmac.new(key, body.encode('utf-8'), hashlib.sha256).hexdigest()


def new_session():
    body = f'{int(time.time()) + SESSION_SECONDS}.{secrets.token_urlsafe(12)}'
    return f'{body}.{_sign_session(body)}'


def session_seconds_left(value):
    body, _, signature = str(value or '').rpartition('.')
    if not body or not hmac.compare_digest(signature.encode('utf-8'), _sign_session(body).encode('utf-8')):
        return 0
    try:
        return max(0, int(body.split('.')[0]) - int(time.time()))
    except ValueError:
        return 0


UNLOCK_COOKIE = 'gc_unlock'
# The password of the dashboard, if there is one.  Being logged in (the token, a login code, the session cookie) is not enough then: see dashboard_lock.py.
dash_lock = dashboard_lock.Lock(os.path.join(BASE_DIR, 'password.json'), hmac.new(API_TOKEN.encode('utf-8'), b'ghostcore unlock 1', hashlib.sha256).digest(), lambda: settings.get('lockMinutes'), logger)


def needs_password_again(req):
    """Before something secret leaves GhostCore (a proxy password, cookies, a whole profile): was the password of the dashboard typed in just now?  The dashboard asks for it and repeats
    the request.  Scripts, and a dashboard without a password, are never asked."""
    if not req.is_script() and not dash_lock.is_fresh(req.cookie_values(UNLOCK_COOKIE)):
        raise ApiError(403, 'Type the password of the dashboard again first.', ask='password')


_login_codes = {}
_login_lock = threading.Lock()


def new_login_code():
    code = secrets.token_urlsafe(24)
    with _login_lock:
        now = time.time()
        for old in [c for c, until in _login_codes.items() if until < now]:
            del _login_codes[old]
        _login_codes[code] = now + LOGIN_CODE_SECONDS
    return code


def use_login_code(code):
    """A code opens the dashboard once.  (It stays good for a few more seconds, because some browsers and virus scanners load a page twice.)"""
    with _login_lock:
        until = _login_codes.get(str(code or ''))
        if until is None or until < time.time():
            return False
        _login_codes[code] = min(until, time.time() + 15)
        return True


_PROFILE_ID_RE = re.compile(r'^[A-Za-z0-9._-]{1,64}$')


def is_valid_profile_id(profile_id):
    """Profile ids end up in folder names, so only plain characters are allowed."""
    return (isinstance(profile_id, str) and bool(_PROFILE_ID_RE.match(profile_id))
            and profile_id not in ('.', '..') and '..' not in profile_id)


# ---------------------------------------------------------------------------------------------- API
class ApiError(Exception):
    """An answer other than "fine": the status code, a sentence for the person, and more fields if the dashboard needs them."""

    def __init__(self, status, text, **more):
        super().__init__(text)
        self.status, self.more = status, more


def _records(data, key):
    """The list a save request must contain.  Nothing is assumed: a request that arrived empty or cut off once wrote an empty list over everything."""
    value = data.get(key)
    if not isinstance(value, list) or any(not isinstance(r, dict) for r in value):
        raise ApiError(400, f'The request has no proper "{key}" list, so nothing was saved.')
    return value


GROUP_LIMIT, LABEL_LIMIT, NOTES_LIMIT = 60, 60, 4000


def _plain_text(value, limit, lines=False):
    """What a person typed, without control characters; '' for anything that is no text.  `lines`: it may have several, and keeps its spaces."""
    if not isinstance(value, str):
        return ''
    text = ''.join(c if c == '\n' or unicodedata.category(c) not in ('Cc', 'Cs', 'Zl', 'Zp') else ' ' for c in value.replace('\r\n', '\n').replace('\r', '\n'))
    text = '\n'.join(row.rstrip() for row in text.split('\n')) if lines else ' '.join(text.split())
    return text.strip()[:limit].rstrip()


def _checked_profiles(profiles):
    seen = set()
    for p in profiles:
        if not is_valid_profile_id(p.get('id')):
            raise ApiError(400, "Invalid profile id (use letters, digits, '.', '_' or '-').")
        if p['id'] in seen:
            raise ApiError(400, f"Two profiles have the same id ({p['id']}), so nothing was saved.")
        seen.add(p['id'])
        for key in ('resolution', 'hardware', 'proxy', 'storage'):
            if p.get(key) is not None and not isinstance(p[key], dict):
                raise ApiError(400, f'The profile "{str(p.get("name") or p["id"])[:60]}" is damaged ({key}), so nothing was saved.')
        if not re.fullmatch(r"[A-Za-z0-9 ./;:,()_+-]{0,400}", str(p.get('useragent') or '')):      # nothing else belongs in one (quotes, & ... do in an attack)
            p['useragent'] = stealth_engine.sanitize_user_agent('')
        if not isinstance(p.get('name'), str) or not p['name'].strip():
            p['name'] = p['id']
        p['name'] = p['name'][:120]
        if p.get('throwAway') is not True:                   # (only a clear yes: this mark erases things)
            p.pop('throwAway', None)
        for key, limit in (('group', GROUP_LIMIT), ('notes', NOTES_LIMIT)):
            _keep_text(p, key, _plain_text(p.get(key), limit, lines=key == 'notes'))
        p['saver'] = data_saver.clean(p.get('saver'))
        if not p['saver']:
            del p['saver']
        if isinstance(p.get('proxy'), dict):
            _only_real_https(p['proxy'])
            for key in ('label', 'group', 'rotateUrl'):      # (these belong to the entry on the Proxies page)
                p['proxy'].pop(key, None)
    return profiles


def _keep_text(record, key, text):
    if text:
        record[key] = text
    else:
        record.pop(key, None)


def _only_real_https(proxy):
    """`tlsOnly`: encrypted or not at all.  Only an HTTPS proxy can keep that promise."""
    if proxy.get('tlsOnly') is not True or str(proxy.get('type') or '').upper() != 'HTTPS':
        proxy.pop('tlsOnly', None)


def _checked_link(value):
    """The seller's link that gives a proxy a new address, or ''.  Raises ApiError."""
    link = str(value or '').strip()
    if not link:
        return ''
    try:
        parts = urllib.parse.urlsplit(link)
        good = parts.scheme in ('http', 'https') and parts.hostname and (parts.port is None or parts.port > 0) and len(link) <= 2000 and not re.search(r'[\s\x00-\x1f\x7f]', link)
    except ValueError:
        good = False
    if not good and not secure_store.is_protected(link):
        raise ApiError(400, 'The link for a new address must be a whole web address, for example https://seller.example/rotate?key=...  Nothing was saved.')
    return link


# A template is what a group of new profiles has in common, typed once (templates.json).  It never holds a machine, a noise seed, a cookie or a login: every profile made from it
# (by the dashboard, app.js "Templates") becomes a PC of its own.  Of the proxy it only says how one is chosen.
TEMPLATES_LIMIT, EXTENSIONS_LIMIT = 200, 50


def _checked_template(t):
    """A template in the form it is stored in, with nothing else in it.  Raises ApiError with a sentence when something in it cannot be used."""
    name, start, typed = _plain_text(t.get('name'), 60), _plain_text(t.get('startUrl'), 2000), _plain_text(t.get('languages'), 200)
    if not name:
        raise ApiError(400, 'The template needs a name.')
    if start and _safe_start_url(start) == 'about:blank':
        raise ApiError(400, 'The start page must be a full address, for example https://example.com/')
    if typed and not profile_rules.valid_language_list([tag.split(';')[0].strip() for tag in typed.split(',')]):
        raise ApiError(400, f'"{typed}" is not a list of languages. Example: de-DE, de, en')
    extensions = t.get('extensions') or []
    if not isinstance(extensions, list) or any(not isinstance(e, str) for e in extensions):
        raise ApiError(400, 'The list of extensions is damaged, so nothing was saved.')
    extensions = [e for e in dict.fromkeys(_plain_text(e, 400) for e in extensions) if e]
    if len(extensions) > EXTENSIONS_LIMIT or any(',' in e for e in extensions):
        raise ApiError(400, 'The browser cannot load an extension from a folder with a comma in its name. Rename the folder first.' if len(extensions) <= EXTENSIONS_LIMIT
                       else f'A template can hold {EXTENSIONS_LIMIT} extensions at most.')
    country = str(t.get('country') or '').strip().upper()
    return {'id': t['id'] if is_valid_profile_id(t.get('id')) else 'tpl-' + uuid.uuid4().hex[:12], 'name': name, 'machine': t['machine'] if t.get('machine') in profile_rules.CATEGORIES else '',
            'proxy': 'free' if t.get('proxy') == 'free' else 'none', 'country': country if t.get('proxy') == 'free' and re.fullmatch('[A-Z]{2}', country) else '',
            'languages': clean_accept_language(typed), 'webrtc': profile_rules.webrtc_mode(t.get('webrtc')), 'startUrl': start, 'extensions': extensions,
            'group': _plain_text(t.get('group'), GROUP_LIMIT), 'keepCache': t.get('keepCache') is not False, 'throwAway': t.get('throwAway') is True, 'saver': data_saver.clean(t.get('saver'))}


def load_templates():
    """The stored templates.  What somebody changed in the file by hand is cleaned, or left out when it cannot be used."""
    out, stored = [], _templates_store.read(default=[])
    for t in stored if isinstance(stored, list) else []:
        try:
            out.append(_checked_template(t))
        except (ApiError, AttributeError):
            continue
    return out


def _checked_proxies(proxies):
    known = {px.get('id') for px in load_proxies()}
    for i, px in enumerate(proxies, 1):
        px['ip'], px['port'] = str(px.get('ip') or '').strip(), str(px.get('port') or '').strip()
        problem = proxy_address_problem(px['ip'], px['port'])
        if problem and px.get('id') not in known:             # (one that is in the pool already may stay there until it is corrected or deleted)
            raise ApiError(400, f'Proxy {i}: {problem} Nothing was saved.')
        if not isinstance(px.get('id'), str) or not px['id']:
            px['id'] = 'px-' + uuid.uuid4().hex[:12]
        _only_real_https(px)
        for key, limit in (('label', LABEL_LIMIT), ('group', GROUP_LIMIT)):
            _keep_text(px, key, _plain_text(px.get(key), limit))
        _keep_text(px, 'rotateUrl', _checked_link(px.get('rotateUrl')))
    return proxies


def _ids(data, key='ids'):
    ids = data.get(key, [])
    if not isinstance(ids, list) or any(not is_valid_profile_id(i) for i in ids):
        raise ApiError(400, 'Invalid profile id.')
    return ids


def _shown(info):
    """What an open profile's entry says for the dashboard and for scripts: its DevTools port, when it has one."""
    return f"Port {info['port']}" if info.get('port') else 'Active'


def with_status(profiles):
    for p in profiles:
        info = running_processes.get(p.get('id'))
        p['status'] = 'running' if info else 'starting' if p.get('id') in _launching else 'stopped'
        if info:
            p['pid'] = _shown(info)
        else:
            p.pop('pid', None)
    return profiles


def _proxy_fails(info):
    """Did the last connection of this open browser fail because of its proxy (and not because of the website)?"""
    bridge = info.get('bridge')
    last = bridge.diagnostics().get('lastError') if bridge is not None and hasattr(bridge, 'diagnostics') else None
    return bool(last) and last['kind'] != 'target'


def notes_for(info):
    """What the person should know about an open browser: an address that is new or shared, protection that is missing, a proxy that stopped working."""
    notes = list(info.get('warnings') or []) + [n for n in [shared_exit_warning(info)] if n] + list(info.get('notes') or [])
    state, reason = stealth_engine.supervisor_status(way_to(info))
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
    return {"major": major_v, "full": full_v, "icon": _icon['tray'] is not None, "build": BUILD}


def api_host(req, data):
    try:
        wait = min(20.0, max(0.0, float(req.query.get('wait', '0'))))
    except ValueError:
        wait = 0.0
    return {"host": _host(wait=wait), "pending": bool(host_info.pending())}


def api_host_refresh(req, data):
    return {"host": _with_family(host_info.refresh(CHROME_EXEC)), "pending": False}


def api_profiles(req, data):
    sweep_closed_browsers()
    return {"profiles": with_status(load_profiles()), "chromePath": CHROME_EXEC, "profilesDir": PROFILES_BASE_DIR,
            "chromeAvailable": CHROME_EXEC is not None, "revision": _revision['n'], "lan": ALLOW_LAN, "binned": len(binned_ids()),
            "hasPassword": dash_lock.is_set()}


def api_profiles_active(req, data):
    """Asked every few seconds by an open dashboard."""
    _dashboard['last_seen'] = time.time()
    idle = str(req.headers.get('X-GhostCore-Idle') or '')
    if idle.isdigit() and not req.is_script():
        dash_lock.used(int(idle[:9]))
    sweep_closed_browsers()
    running = list(running_processes.items())
    recent = time.time() - 600
    return {"activePids": {pid: _shown(info) for pid, info in running},
            "launching": sorted(_launching), "errors": {pid: e for pid, e in list(launch_errors.items()) if e['at'] > recent},
            "warnings": {pid: {'text': text, 'at': int(info['started_at'])} for pid, info in running if info['started_at'] > recent
                         for text in [' '.join(list(info.get('warnings') or []) + [shared_exit_warning(info)]).strip()] if text},
            "engineLook": int(_engine_news['at']), "notes": {pid: notes for pid, info in running for notes in [notes_for(info)] if notes}, "revision": _revision['n'],
            "proxyTrouble": [pid for pid, info in running if _proxy_fails(info)],
            "newer": newer_in_folder(), "locksIn": dash_lock.locks_in(), "noBackup": backups.reminder()}


def api_profiles_diagnostics(req, data):
    """Is the extension that answers the local proxy bridge's login alive?  (No credentials are included.)"""
    out = {}
    for pid, info in list(running_processes.items()):
        if _process_entry_dead(info):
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
        out[pid] = {"port": info.get('port'), "bridge": diag, "hint": hint, "supervisor": stealth_engine.supervisor_status(way_to(info))[0], "notes": notes_for(info)}
    return {"profiles": out}


def api_profiles_save(req, data):
    profiles = _checked_profiles(_records(data, 'profiles'))
    if data.get('baseRevision') is not None and data['baseRevision'] != _revision['n']:
        raise ApiError(409, 'The profiles were changed somewhere else in the meantime, so nothing was saved.', revision=_revision['n'])
    save_profiles(profiles)
    activity.keep_only([p['id'] for p in profiles] + sorted(binned_ids()))
    return {"success": True, "profiles": with_status(profiles), "revision": _revision['n'], "binned": len(binned_ids())}


def api_profiles_update(req, data):
    if 'upsert' not in data and 'remove' not in data:
        raise ApiError(400, 'The request names no profile, so nothing was saved.')
    upsert = _checked_profiles(_records(data, 'upsert')) if 'upsert' in data else []
    profiles = update_profiles(upsert, _ids(data, 'remove'), 'end' if data.get('position') == 'end' else 'start')
    return {"success": True, "profiles": with_status(profiles), "revision": _revision['n']}


def api_profiles_delete(req, data):
    ids = _ids(data)
    if not ids:
        raise ApiError(400, 'The request names no profile, so nothing was deleted.')
    return delete_profiles(ids, data.get('erase') is True)


def api_bin(req, data):
    """What lies in the recycle bin, how big it is and when it is erased."""
    out, listed, deadline = [], _profile_ids(), time.time() + 8
    for e in _bin_entries():
        p = e['profile']
        folder = get_profile_user_data_dir(p['id'])
        if p['id'] not in listed:
            out.append({'id': p['id'], 'name': str(p.get('name') or p['id']), 'group': str(p.get('group') or ''), 'deletedAt': e['deletedAt'], 'erasedAt': e['deletedAt'] + BIN_DAYS * 86400,
                        'megabytes': round(_folder_size(folder, deadline) / 1048576, 1) if folder and os.path.isdir(folder) else 0})
    return {"profiles": out, "days": BIN_DAYS}


def api_bin_restore(req, data):
    """{"ids": [...]}: back into the list, with everything they had."""
    back = bring_back(_ids(data))
    if not back:
        raise ApiError(404, 'This is not in the recycle bin any more.')
    return {"success": True, "restored": [p['id'] for p in back], "profiles": with_status(load_profiles()), "revision": _revision['n'], "binned": len(binned_ids())}


def api_bin_erase(req, data):
    """{"ids": [...]}: for good."""
    ids = _ids(data)
    if not ids:
        raise ApiError(400, 'The request names no profile, so nothing was erased.')
    problems = erase_from_bin(ids)
    return {"success": not problems, "notErased": problems, "binned": len(binned_ids())}


def api_leftovers(req, data):
    return {"folders": leftover_folders(), "profilesDir": PROFILES_BASE_DIR}


def api_leftovers_erase(req, data):
    wanted = data.get('folders')
    if not isinstance(wanted, list) or not wanted:
        raise ApiError(400, 'The request names no folder, so nothing was deleted.')
    unused, problems, erased = {f['folder'] for f in leftover_folders()}, [], []
    for name in wanted:
        try:
            if name not in unused:
                raise ValueError('it belongs to a profile or is no browser folder')
            erase_browser_data(os.path.join(PROFILES_BASE_DIR, name))
            erased.append(name)
        except (OSError, ValueError) as e:
            problems.append({'folder': str(name)[:200], 'error': str(getattr(e, 'strerror', None) or e)})
    return {"success": not problems, "erased": erased, "notErased": problems}


def _launch_answer(profile_id, port, **more):
    """For scripts: `port` and `wsEndpoint` are null when the profile runs without an automation port."""
    return {"success": True, "pid": f"Port {port}" if port else "Active", "port": port, "wsEndpoint": f"http://127.0.0.1:{port}" if port else None,
            "userDataDir": get_profile_user_data_dir(profile_id), **more}


NO_AUTOMATION = ('This profile is open without an automation port, so other programs cannot connect to it. Stop it, then start it with "automation": true, '
                 'or switch the automation port on in the profile.')


def api_launch(req, data):
    """`accept`: what the person says yes to, one name or a list: 'country' (it comes out in another country than last time, see the setting askCountryChange),
    'killswitch' (the kill switch is wanted, but does not work right now).
    `automation`: true opens a DevTools port for this start, for Playwright, Puppeteer and the like (a profile can also have it switched on for good).
    `front`: somebody has just clicked and waits for the window: it is laid over the others (the dashboard says so; a script leaves the person's windows alone)."""
    profile_id, accept = data.get('id'), accepted(data.get('accept'))
    profile = next((p for p in load_profiles() if p.get('id') == profile_id), None)
    if not profile or not is_valid_profile_id(profile_id):
        logger.error(f"Launch requested for a profile that does not exist: {str(profile_id)[:80]!r}")
        raise ApiError(404, 'This profile does not exist any more.')
    if not get_chrome_executable():
        logger.error("No browser engine found.")
        raise ApiError(500, 'Chromium browser core is not installed. Please install one of the latest 3 versions.', notInstalled=True)
    if chromium_install_state.get('status') in ENGINE_BUSY:
        raise ApiError(409, 'The browser engine is being installed. Start the profile when that is finished.')
    host_info.start_background(CHROME_EXEC)              # does nothing unless the engine, Windows or the main screen changed since the last look
    _repair_profiles([profile], _host(wait=15.0))        # the first read of this PC may still be running: wait for it
    valid, err_msg = validate_launch_inputs(profile)
    if not valid:
        logger.warning(f"[Launch] '{profile.get('name')}' was not started: {err_msg}")
        raise ApiError(400, err_msg)
    automation = data.get('automation') is True or profile.get('automationPort') is True

    with _profile_locks_guard:
        if profile_id in _launching:
            return _launch_answer(profile_id, _launching[profile_id], alreadyLaunching=True)
        _launching[profile_id] = None                      # taken: a second click cannot get past this
    port = None
    try:
        existing = running_processes.get(profile_id)
        if existing and _process_entry_dead(existing):
            _forget_process(profile_id)
            existing = None
        if profile_id in _doomed and not existing:
            raise ApiError(409, 'This was a throw-away profile: its browser is closed, and it is being erased.')
        existing = existing or adopt_running(profile)
        if existing:
            with _profile_locks_guard:
                _launching.pop(profile_id, None)
            hint = {"hint": NO_AUTOMATION} if data.get('automation') is True and not existing['port'] else {}
            return _launch_answer(profile_id, existing['port'], alreadyRunning=True, **hint)
        launch_errors.pop(profile_id, None)
        if automation:
            port = cdp_client.reserve_port(in_use={i.get('port') for i in list(running_processes.values())})
        _launching[profile_id] = port
        logger.info(f"Launching Chrome Profile: '{profile.get('name')}' (id={profile_id})...")
        threading.Thread(target=_launch_in_background, args=(profile, port, accept, data.get('front') is True), daemon=True).start()
    except Exception as e:
        if port:
            cdp_client.release_port(port)
        with _profile_locks_guard:
            _launching.pop(profile_id, None)
        if isinstance(e, cdp_client.CdpError):
            raise ApiError(500, str(e))
        raise
    return _launch_answer(profile_id, port)


def api_stop(req, data):
    profile_id = data.get('id')
    if not is_valid_profile_id(profile_id):
        raise ApiError(400, 'Invalid profile id.')
    return {"success": True, "outcome": stop_profile(profile_id)}


def api_check(req, data):
    """The check that runs, or the last one."""
    return {k: v for k, v in _check.items() if k != 'claims'}


def api_check_start(req, data):
    profile_id = data.get('id')
    profile = next((p for p in load_profiles() if p.get('id') == profile_id), None)
    if not profile or not is_valid_profile_id(profile_id):
        raise ApiError(404, 'This profile does not exist any more.')
    if not get_chrome_executable():
        raise ApiError(409, 'There is no browser engine yet. Install one first (three dots at the top right).')
    if chromium_install_state.get('status') in ENGINE_BUSY:
        raise ApiError(409, 'The browser engine is being installed. Check the profile when that is finished.')
    _repair_profiles([profile], _host(wait=15.0))             # (as at a start)
    valid, problem = validate_launch_inputs(profile)
    if not valid:
        raise ApiError(400, problem)
    start_check(profile)
    return api_check(req, data)


def api_check_stop(req, data):
    _check_stop.set()
    return {"success": True}


def api_report(req, data):
    return {"text": report_text()}


_pack_problem = {'text': ''}


def api_pack(req, data):
    """{"id": ..., "close": true}: one whole profile as a stream.  The dashboard encrypts it while it arrives.  `close`: its browser may be closed for this."""
    pid = data.get('id')
    profile = next((p for p in load_profiles() if p.get('id') == pid), None)
    if profile is None or not is_valid_profile_id(pid):
        raise ApiError(404, 'This profile does not exist any more.')
    if profile.get('throwAway') is True:
        raise ApiError(409, 'This is a throw-away profile. Choose "Keep this profile" first, then it can be moved.')
    needs_password_again(req)
    _pack_problem['text'] = ''
    with profile_lock(pid):                                 # nobody starts it meanwhile
        about, blocks = pack_profile(profile, data.get('close') is True)
        try:
            req.send_stream(blocks)
        except (profile_move.MoveError, OSError) as e:      # too late for an answer: the stream breaks off, and the dashboard asks why
            if not isinstance(e, ConnectionError):
                logger.warning(f"[Move] '{pid}' could not be packed: {e}")
                _pack_problem['text'] = str(e) if isinstance(e, profile_move.MoveError) else f'A file could not be read ({e.strerror or e}).'


def api_pack_problem(req, data):
    return {"problem": _pack_problem['text']}


def api_unpack_start(req, data):
    if not get_chrome_executable():
        raise ApiError(409, 'Install the browser engine first: it has to put the cookies in.', notInstalled=True)
    if chromium_install_state.get('status') in ENGINE_BUSY:
        raise ApiError(409, 'The browser engine is being installed. Try again when that is finished.')
    _drop_incoming()
    ticket = secrets.token_urlsafe(16)
    with _incoming_lock:
        if len(_incoming) >= 3:
            raise ApiError(409, 'Other profiles are being brought in right now. Wait until they are done.')
        _incoming[ticket] = {'unpack': profile_move.Unpack(os.path.join(PROFILES_BASE_DIR, f'_incoming_{uuid.uuid4().hex[:12]}')), 'at': time.time(), 'n': 0, 'lock': threading.Lock()}
    return {"success": True, "ticket": ticket}


def _incoming_one(ticket):
    with _incoming_lock:
        one = _incoming.get(str(ticket))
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
        _drop_incoming(ticket)
        raise ApiError(400, str(e) if isinstance(e, profile_move.MoveError) else f'The files could not be written ({e.strerror or e}).')
    shown = about and {'name': str(about['profile'].get('name') or about['profile']['id'])[:120], 'created': about['created'], 'cookies': about['cookies'], 'bytes': about['bytes'],
                       'extensions': [e['name'] for e in about['extensions']], 'here': any(p.get('id') == about['profile']['id'] for p in load_profiles())}
    return {"success": True, "about": shown, "complete": unpack.complete}


def api_unpack_finish(req, data):
    """{"ticket": ..., "extensions": true or false}"""
    one = _incoming_one(data.get('ticket'))
    unpack = one['unpack']
    try:
        if not unpack.complete:
            raise ApiError(400, 'The file ends too early: it was not copied completely.')
        record, cookies, changes = take_in_profile(unpack, data.get('extensions') is True)
    except (cookie_ops.CookieError, cdp_client.CdpError, OSError) as e:
        raise ApiError(500, f'The profile was not brought in: {getattr(e, "strerror", None) or e}')
    finally:
        _drop_incoming(data.get('ticket'))
    return {"success": True, "id": record['id'], "name": record['name'], "cookies": {'count': cookies['count'], 'failed': cookies['failed']}, "changes": changes,
            "extensions": len(record['customExtensions']), "profiles": with_status(load_profiles()), "revision": _revision['n']}


def api_unpack_stop(req, data):
    _drop_incoming(str(data.get('ticket')))
    return {"success": True}


def _known_profile(pid):
    if not is_valid_profile_id(pid) or not any(p.get('id') == pid for p in load_profiles()):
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
    ids, how, screen = _ids(data), data.get('how'), data.get('screen', 0)
    if how not in window_layout.HOW or type(screen) is not int:
        raise ApiError(400, 'Choose how the windows are to lie.')
    if not window_layout.AVAILABLE:
        raise ApiError(501, 'Windows can only be moved on Windows.')
    pids = [info['pid'] for info in (running_processes.get(pid) for pid in ids) if info and info.get('pid')]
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
    sites = _cookie_work('reading', websites_with_cookies, _known_profile(req.query.get('id', '')))
    return {"success": True, "sites": sites, "total": sum(s['count'] for s in sites)}


def api_cookies_delete(req, data):
    """{"id": ..., "sites": ["example.com", ...]}: deletes the cookies of these websites and no others."""
    pid, sites = _known_profile(data.get('id')), _asked_sites(data.get('sites'))
    if not sites:
        raise ApiError(400, 'No website was chosen, so nothing was deleted.')
    deleted, left = _cookie_work('deleting', _with_stored_cookies, pid, lambda conn: cookie_ops.delete_websites(conn, sites), (0, []))
    _set_cookie_count(pid, len(left))
    return {"success": True, "deleted": deleted, "sites": cookie_ops.websites(left), "total": len(left)}


def api_cookies_export(req, data):
    """?id=...&sites=a.example,b.example (without `sites`: all of them)"""
    needs_password_again(req)
    profile_id, sites = req.query.get('id', ''), _asked_sites([s for s in req.query.get('sites', '').split(',') if s])
    prof_name = next((p.get('name', '') for p in load_profiles() if p.get('id') == profile_id), '')
    result = {"success": True, "cookies": [], "profileName": prof_name, "profileId": profile_id}
    try:
        result['cookies'] = export_profile_cookies(profile_id, sites)
    except (cookie_ops.CookieError, cdp_client.CdpError) as e:
        result.update(success=False, error=str(e))
    except Exception as e:
        logger.warning(f"[Cookies] export failed: {e}")
        result.update(success=False, error=f"Export failed: {e}")
    return result


def api_cookies_import(req, data):
    try:
        result = import_profile_cookies(data.get('id'), data.get('cookies'), data.get('mode'))
        return {"success": True, "count": result['count'], "failed": result['failed'], "errors": result['errors'],
                "persistedSession": result['persistedSession'], "removed": result['removed'], "total": result['total'], "sites": result['sites']}
    except (cookie_ops.CookieError, cdp_client.CdpError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        logger.warning(f"[Cookies] import failed: {e}")
        return {"success": False, "error": f"Import failed: {e}"}


def api_cookies_clear(req, data):
    success, err = clear_profile_cookies(data.get('id'))
    return {"success": True} if success else {"success": False, "error": err}


def api_proxies(req, data):
    return {"proxies": load_proxies(), "revision": _revision['n']}


def api_proxies_health(req, data):
    return {"health": proxy_health_cache, "checking": _checking.is_set(), "everySeconds": PROXY_CHECK_SECONDS}


def api_proxies_save(req, data):
    proxies = _checked_proxies(_records(data, 'proxies'))
    save_proxies(proxies)
    return {"success": True, "proxies": proxies, "revision": _revision['n']}


def api_proxies_update(req, data):
    if 'upsert' not in data and 'remove' not in data:
        raise ApiError(400, 'The request names no proxy, so nothing was saved.')
    upsert = _checked_proxies(_records(data, 'upsert')) if 'upsert' in data else []
    remove = data.get('remove') or []
    if not isinstance(remove, list):
        raise ApiError(400, 'The request is not valid, so nothing was saved.')
    with _proxies_store.lock:
        merged = merge_records(load_proxies(), upsert, {str(i) for i in remove}, 'end' if data.get('position') == 'end' else 'start')
        save_proxies(merged)
    return {"success": True, "proxies": merged, "revision": _revision['n']}


def api_proxies_add(req, data):
    """{"proxies": [...]}: new ones go to the end of the list.  One that is there already (same address, port and user name) is not added again: it takes over a new password and
    type.  `guessed`: nobody said the type of this one, so it does not change a known one.  Label, group and the like only fill what is empty."""
    key = lambda px: (str(px.get('ip') or '').strip().lower(), str(px.get('port') or '').strip(), str(px.get('username') or ''))
    extras = ('label', 'group', 'rotateUrl', 'tlsOnly')
    found = _checked_proxies([{k: px.get(k) for k in ('type', 'ip', 'port', 'username', 'password', 'guessed') + extras} for px in _records(data, 'proxies')])
    with _proxies_store.lock:
        pool = load_proxies()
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
                _only_real_https(old)
                changed.add(old.get('id'))
        count['updated'] = len(changed) - count['fresh']
        if changed:
            save_proxies(pool)
    return {"success": True, "proxies": pool, "revision": _revision['n'], **count}


def _proxy_line(px):
    """One line that says everything, as src/data/proxyLine.js reads it: type, login (also with : and @ in it), address."""
    code = lambda text: urllib.parse.quote(text, safe="!*'()")
    px = without_foreign_login(px)
    user, password, host = str(px.get('username') or ''), str(px.get('password') or ''), str(px.get('ip') or '')
    login = f"{code(user)}{':' + code(password) if password else ''}@" if user or password else ''
    return f"{str(px.get('type') or 'SOCKS5').lower()}://{login}{f'[{host}]' if ':' in host else host}:{px.get('port')}"


def api_proxies_export(req, data):
    """{"ids": [...]}: these proxies with their logins, one per line."""
    wanted = data.get('ids')
    if not isinstance(wanted, list) or not wanted:
        raise ApiError(400, 'The request names no proxy.')
    needs_password_again(req)
    lines = [_proxy_line(px) for px in load_proxies() if px.get('id') in wanted]
    return {"text": '\r\n'.join(lines + ['']), "count": len(lines)}


def api_proxy_password(req, data):
    """{"password": a stand-in}: the password itself, for somebody who wants to see it."""
    password = data.get('password')
    if not isinstance(password, str) or not password:
        raise ApiError(400, 'There is no password.')
    if secure_store.is_protected(password):
        raise ApiError(409, 'This password was encrypted by another Windows user and cannot be read here. Type it in again.')
    needs_password_again(req)
    return {"plain": password}


def api_proxy_new_address(req, data):
    """{"id": ...}: opens the seller's link for this proxy, and answers when it comes out at another address (or after a good minute)."""
    px = next((x for x in load_proxies() if x.get('id') == data.get('id')), None)
    if px is None:
        raise ApiError(404, 'This proxy is not in the list any more.')
    if not px.get('rotateUrl'):
        raise ApiError(409, 'There is no link for a new address at this proxy. Choose "Edit" and paste the one your seller gave you.')
    if secure_store.is_protected(px['rotateUrl']) or has_foreign_login(px):
        raise ApiError(409, FOREIGN_LOGIN)
    if px['id'] in _rotating:
        raise ApiError(409, 'This proxy is getting a new address right now.')
    _rotating.add(px['id'])
    try:
        return dict(new_address(px), success=True)
    finally:
        _rotating.discard(px['id'])


def api_proxy_test(req, data):
    res = test_single_proxy(data)
    _remember_test_results([res])
    if data.get('id'):
        _health_of(data, res)
    return dict(res, success=res['status'] == 'online')


def api_proxies_test_all(req, data):
    proxies = _records(data, 'proxies')
    return {"success": True, "results": test_all_proxies_concurrent(proxies)}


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
    return {'ghostcoreBackup': 2, 'created': created, 'passwords': with_passwords, 'profiles': [plain(p) for p in load_profiles() if p.get('throwAway') is not True],
            'proxies': [plain(px) for px in load_proxies()], 'templates': load_templates(), 'timetable': [{k: v for k, v in e.items() if k != 'next'} for e in times.all()]}


backups = auto_backup.AutoBackup(os.path.join(BASE_DIR, 'auto_backup.json'), lambda: backup_content(True), [BASE_DIR, PROFILES_BASE_DIR], logger)


def api_auto_backup(req, data):
    return dict(backups.state(), suggestions=auto_backup.suggestions())


def api_auto_backup_set(req, data):
    """{"folder": ..., "filePassword": ...}: the first backup is made at once.  Without a password the one that is set stays."""
    needs_password_again(req)
    folder, password = data.get('folder'), data.get('filePassword') or ''
    if not isinstance(folder, str) or not isinstance(password, str):
        raise ApiError(400, 'The request is not valid, so nothing was changed.')
    try:
        backups.set_up(folder, password)
    except (auto_backup.BackupError, sealed_file.SealError) as e:
        raise ApiError(400, str(e))
    return dict(backups.state(), success=True)


def api_auto_backup_now(req, data):
    try:
        backups.run()
    except auto_backup.BackupError as e:
        raise ApiError(409, str(e))
    return dict(backups.state(), success=True)


def api_auto_backup_off(req, data):
    backups.switch_off()
    return dict(backups.state(), success=True)


def api_backup(req, data):
    """{"filePassword": ...}: the text for a backup file, with the proxy passwords in it and encrypted.  Without a password for the file: readable, and without theirs."""
    password = data.get('filePassword') or ''
    if not isinstance(password, str) or 0 < len(password) < 8:
        raise ApiError(400, 'Use at least 8 characters for the password of the file.')
    content = backup_content(bool(password))
    if password:
        needs_password_again(req)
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
    return {"templates": load_templates()}


def _store_templates(templates):
    _templates_store.write(templates)
    _changed()                                             # (another window of the dashboard then looks again)
    return {"success": True, "templates": templates, "revision": _revision['n']}


def api_templates_save(req, data):
    """{"template": {...}}: a new one, or the new version of the one with this id."""
    if not isinstance(data.get('template'), dict):
        raise ApiError(400, 'The request holds no template, so nothing was saved.')
    new = _checked_template(data['template'])
    with _templates_store.lock:
        known = load_templates()
        if any(t['id'] != new['id'] and t['name'].casefold() == new['name'].casefold() for t in known):
            raise ApiError(409, f'There is already a template called "{new["name"]}". Choose another name.')
        changed = [new if t['id'] == new['id'] else t for t in known]
        if new not in changed:
            if len(known) >= TEMPLATES_LIMIT:
                raise ApiError(400, f'{TEMPLATES_LIMIT} templates are the most GhostCore keeps. Delete one first.')
            changed.append(new)
        return dict(_store_templates(changed), id=new['id'])


def api_templates_delete(req, data):
    """{"id": ...}.  Profiles that were made from it stay as they are."""
    with _templates_store.lock:
        return _store_templates([t for t in load_templates() if t['id'] != data.get('id')])


def api_timetable(req, data):
    return {"entries": times.all()}


def api_timetable_save(req, data):
    """{"entry": {...}}: a new one, or the new version of the one with this id."""
    if not isinstance(data.get('entry'), dict):
        raise ApiError(400, 'The request holds no entry, so nothing was saved.')
    try:
        entry_id = times.save(data['entry'])
    except timetable.TimetableError as e:
        raise ApiError(400, str(e))
    return {"success": True, "id": entry_id, "entries": times.all()}


def api_timetable_delete(req, data):
    times.remove(data.get('id'))
    return {"success": True, "entries": times.all()}


def _from_library(call, *args):
    try:
        return call(*args)
    except extension_library.LibraryError as e:
        raise ApiError(400, str(e))


def api_extensions(req, data):
    return {"extensions": library.all()}


def api_extensions_look(req, data):
    """{"where": a link to the Chrome Web Store, an id, or a folder, .crx or .zip on this PC}: what it is and what it may do.  Nothing is added yet; the `ticket` is for that."""
    return dict(_from_library(library.look, data.get('where')), success=True)


def api_extensions_newer(req, data):
    """{"id": ...}: `found` is what the Web Store has now, with a ticket, or nothing when that is here already."""
    return {"success": True, "found": _from_library(library.look_for_newer, data.get('id'))}


def api_extensions_add(req, data):
    """{"ticket": ...}: what was looked at goes into the library, in the place of an older version of it.  The profiles get it at their next start."""
    ext_id = _from_library(library.add, data.get('ticket'))
    logger.info(f'[Extensions] "{ext_id}" is in the library now.')
    _changed()
    return {"success": True, "id": ext_id, "extensions": library.all(), "revision": _revision['n']}


def api_extensions_forget(req, data):
    library.forget(data.get('ticket'))
    return {"success": True}


def api_extensions_remove(req, data):
    """{"id": ...}: out of the library, and out of every profile and template."""
    ref = f"{extension_library.MARK}{data.get('id')}"
    _from_library(library.remove, data.get('id'))
    without = lambda one, key: dict(one, **{key: [e for e in one[key] if e != ref]})
    with _profiles_lock:
        having = [without(p, 'customExtensions') for p in load_profiles() if ref in (p.get('customExtensions') or [])]
        if having:
            update_profiles(having)
    with _templates_store.lock:
        templates = load_templates()
        if any(ref in t['extensions'] for t in templates):
            _templates_store.write([without(t, 'extensions') for t in templates])
    logger.info(f"[Extensions] \"{data.get('id')}\" was taken out of the library and out of {len(having)} profiles.")
    _changed()
    return {"success": True, "extensions": library.all(), "profiles": with_status(load_profiles()), "templates": load_templates(), "revision": _revision['n']}


def _keys_of_proxies():
    """{id in the pool: its key in the counters}"""
    return {px['id']: activity_mod.proxy_key(px) for px in load_proxies() if isinstance(px, dict) and px.get('id')}


_used_before = {}               # profile id -> when its folder was written the last time (for profiles that were used before GhostCore kept a record)


def _last_used():
    """{profile id: when it was used the last time}; now for an open one, nothing for one that was never opened."""
    used, now, since = activity.all_used(), int(time.time()), activity.since()
    for pid in _profile_names():
        if pid not in used:
            if pid not in _used_before:
                try:
                    _used_before[pid] = int(os.path.getmtime(os.path.join(get_profile_user_data_dir(pid), 'Local State')))     # the browser writes it while it runs
                except (OSError, ValueError):
                    _used_before[pid] = 0
            if 0 < _used_before[pid] < since:                     # (later: the hidden browser that reads and sets cookies wrote it)
                used[pid] = _used_before[pid]
    used.update({pid: now for pid in list(running_processes)})
    return used


def api_activity(req, data):
    """Traffic of every profile and saved proxy (bytes: [from the proxy, to the proxy]), where each profile came out at its last start, and when it was used the last time."""
    proxies, total = activity.all_traffic('proxies'), {'month': [0, 0], 'total': [0, 0], 'since': 0}
    for one in proxies.values():
        for span in ('month', 'total'):
            total[span] = [a + b for a, b in zip(total[span], one[span])]
        total['since'] = min(one['since'], total['since'] or one['since'])
    return {"traffic": {"profiles": activity.all_traffic('profiles'), "proxies": {pid: proxies[key] for pid, key in _keys_of_proxies().items() if key in proxies}, "all": total},
            "exits": activity.all_exits(), "used": _last_used()}


def api_activity_reset(req, data):
    """Set traffic counters to zero: {"profiles": [ids]}, {"proxies": [ids]} or {"all": true}.  {"exits": true} forgets the addresses."""
    if data.get('exits') is True:
        activity.forget_exits()
        return api_activity(req, data)
    if data.get('all') is True:
        activity.reset(everything=True)
        return api_activity(req, data)
    profiles, wanted = _ids(data, 'profiles'), data.get('proxies') or []
    if not isinstance(wanted, list) or not (profiles or wanted):
        raise ApiError(400, 'The request names no profile and no proxy, so nothing was set to zero.')
    keys = _keys_of_proxies()
    activity.reset(profiles, [keys[str(i)] for i in wanted if str(i) in keys])
    return api_activity(req, data)


def _switches():
    return {k: v for k, v in settings.all().items() if k in app_settings.CHANGEABLE}


def api_settings(req, data):
    return {"settings": _switches()}


def api_settings_change(req, data):
    wrong = [k for k in data if k not in app_settings.CHANGEABLE]
    if wrong:
        raise ApiError(400, f'There is no setting "{str(wrong[0])[:40]}", so nothing was changed.')
    try:
        settings.change(data)
    except ValueError as e:
        raise ApiError(400, str(e))
    return {"success": True, "settings": _switches()}


def _unlock_with(req, ticket):
    req.extra_headers.append(('Set-Cookie', f'{UNLOCK_COOKIE}={ticket}; Path=/; HttpOnly; SameSite=Strict'))          # (gone when the browser is closed)


def api_lock_password(req, data):
    """{"old": ..., "new": ...}: sets, changes or (new: "") removes the password.  Every other browser is locked then."""
    was_set = dash_lock.is_set()
    try:
        _unlock_with(req, dash_lock.change(data.get('old'), data.get('new')))
    except dashboard_lock.LockError as e:
        raise ApiError(400, str(e))
    logger.info(f"[Lock] The dashboard {'has a password now' if not was_set else 'has another password now' if dash_lock.is_set() else 'has no password any more'}.")
    return {"success": True, "hasPassword": dash_lock.is_set()}


def api_lock_confirm(req, data):
    """{"entered": ...}: the password once more, before something secret is given out."""
    try:
        _unlock_with(req, dash_lock.enter(data.get('entered')))
    except dashboard_lock.LockError as e:
        raise ApiError(400, str(e))
    return {"success": True}


def api_lock_sure(req, data):
    """Would something secret be given out right now?"""
    needs_password_again(req)
    return {"success": True}


def lock_now():
    if dash_lock.is_set():
        dash_lock.lock()
        logger.info('[Lock] The dashboard is locked.')


def api_lock_now(req, data):
    if not dash_lock.is_set():
        raise ApiError(409, 'The dashboard has no password, so it cannot be locked. Set one on the Settings page.')
    lock_now()
    return {"success": True}


scripts = script_access.ScriptAccess(os.path.join(BASE_DIR, 'script_tokens.json'), logger)


def api_scripts(req, data):
    return {"tokens": scripts.all()}


def api_scripts_add(req, data):
    """{"name": ..., "right": "run" or "drive"}: a token with limited rights.  Its text is in this answer and nowhere else."""
    needs_password_again(req)
    name = _plain_text(data.get('name'), 60)
    try:
        token = scripts.add(name, data.get('right'))
    except ValueError as e:
        raise ApiError(400, str(e))
    logger.info(f'[Scripts] There is a new token for scripts: "{name}" ({data["right"]}).')
    return {"success": True, "token": token, "tokens": scripts.all()}


def api_scripts_remove(req, data):
    """{"id": ...}: from now on this token opens nothing."""
    if not scripts.remove(data.get('id')):
        raise ApiError(404, 'There is no such token any more.')
    logger.info('[Scripts] A token for scripts was taken back.')
    return {"success": True, "tokens": scripts.all()}


# What a script with such a token may ask, and what it gets
def limited_profiles(req, data):
    return {"profiles": [{k: p.get(k, '') for k in ('id', 'name', 'group', 'status')} for p in with_status(load_profiles())], "revision": _revision['n']}


def limited_active(req, data):
    sweep_closed_browsers()
    return {"activePids": {pid: _shown(info) if req.limited == 'drive' else 'Active' for pid, info in list(running_processes.items())}, "launching": sorted(_launching),
            "errors": {pid: {k: e[k] for k in ('text', 'at', 'ask') if k in e} for pid, e in list(launch_errors.items()) if e['at'] > time.time() - 600}, "revision": _revision['n']}


def limited_launch(req, data):
    """No `accept`: a yes to another country, or to a start without the kill switch, comes from the person."""
    if data.get('automation') is True and req.limited != 'drive':
        raise ApiError(403, 'This token may start and stop profiles, but not open an automation port. Make one for that on the Settings page.')
    answer = api_launch(req, {'id': data.get('id'), 'automation': data.get('automation') is True})
    return {k: v for k, v in answer.items() if k in ('success', 'alreadyRunning', 'alreadyLaunching', 'hint') or (req.limited == 'drive' and k in ('port', 'wsEndpoint'))}


LIMITED_ROUTES = {'GET': {'/api/version': api_version, '/api/profiles': limited_profiles, '/api/profiles/active': limited_active},
                  'POST': {'/api/profiles/launch': limited_launch, '/api/profiles/stop': api_stop}}


def api_resolve_geo(req, data):
    return resolve_ip_geolocation(req.query.get('ip', '').strip())


def _profile_from_query(req):
    prof = next((p for p in load_profiles() if p.get('id') == req.query.get('id', '')), None)
    if not prof or not is_valid_profile_id(prof.get('id')):
        raise ApiError(404, 'This profile does not exist any more.')
    if prof.get('throwAway') is True:
        raise ApiError(409, 'A throw-away profile is started from GhostCore, which erases it afterwards. Started from a file, its data would stay. Choose "Keep this profile" first.')
    return prof


def api_prepare_cli(req, data):
    prof = _profile_from_query(req)
    made = build_launcher(prof)
    path = os.path.join(made['userDataDir'], 'launch.bat')
    with open(path, 'w', encoding='utf-8', newline='') as f:         # newline='': the text has its Windows line ends already
        f.write(made['bat'])
    made.pop('bat')
    return dict(made, success=True, launcherPath=path)


def api_download_launcher(req, data):
    prof = _profile_from_query(req)
    body = build_launcher(prof)['bat'].encode('utf-8')
    plain = re.sub(r'[^A-Za-z0-9._-]+', '_', str(prof.get('name') or '')).strip('_')[:60] or 'profile'
    full = urllib.parse.quote(f"launch_{_one_line(prof.get('name'))[:60] or 'profile'}.bat", safe='')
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
    current = get_chrome_executable()
    return {"versions": versions, "availableSeries": setup.get_all_available_series(), "listFrom": setup.release_source(), "previousEngine": setup.has_previous_engine(), "chromeAvailable": current is not None, "chromePath": current,
            "installState": chromium_install_state}


def api_chromium_status(req, data):
    current = get_chrome_executable()
    return {"chromeAvailable": current is not None, "chromePath": current, "installState": chromium_install_state}


def api_engine_news(req, data):
    return engine_news()


def api_engine_look(req, data):
    look_for_engine(now=True)
    return engine_news()


def api_engine_later(req, data):
    """Not now: the notice about this version stays away for three days."""
    settings.change({'engineLater': str(data.get('version') or ''), 'engineLaterUntil': int(time.time()) + ENGINE_LATER_SECONDS})
    return engine_news()


def api_kill_switch(req, data):
    return kill_switch()


def api_kill_switch_change(req, data):
    """{"on": true | false}: Windows asks the person for administrator rights; the answer to this request does not wait for that (see `busy`)."""
    if not isinstance(data.get('on'), bool):
        raise ApiError(400, 'The request does not say whether the kill switch is to be on, so nothing was changed.')
    switch_kill_switch(data['on'])
    return kill_switch()


def api_kill_switch_test(req, data):
    if not kill_switch()['on']:
        raise ApiError(409, 'The kill switch is off, so there is nothing to test.')
    _in_the_background('testing', _test_kill_switch)
    return kill_switch()


def api_engine_rollback(req, data):
    return roll_back_engine()


def api_install_chromium(req, data):
    start_engine_install(data.get('version'))
    return {"success": True, "message": "Chromium download started"}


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


def api_restart(req, data):
    """Start the GhostCore that lies in the folder now.  It takes the place of this one (hand_over) and opens no page of its own: the one that asked goes on."""
    if _icon['tray'] is None:
        raise ApiError(409, 'GhostCore runs in a window of its own. Close that window, then start it again with start.bat.')
    if running_processes or _launching:
        raise ApiError(409, 'A profile is open. Stop it first: a new GhostCore only takes over when none is open.')
    if checking() or chromium_install_state.get('status') in ENGINE_BUSY or _incoming:
        raise ApiError(409, 'GhostCore is busy right now (a check, a browser engine or a profile from another PC). Try again when that is finished.')
    logger.info('[GhostCore] Starts again, because the dashboard asked for it.')
    start_in_tray = os.path.join(BASE_DIR, 'tools', 'start_in_tray.py')
    subprocess.Popen([sys.executable, start_in_tray, '--no-browser'], cwd=BASE_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     **({'creationflags': subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == 'win32' else {'start_new_session': True}))
    return {"success": True}


def _token_only(req):
    if not _token_matches(req.headers.get('X-GhostCore-Token')):
        raise ApiError(403, 'Only GhostCore itself may ask this.')


def api_login_code(req, data):
    _token_only(req)
    return {"app": "GhostCore", "build": BUILD, "running": len(running_processes) + len(_launching), "code": new_login_code()}


def api_quit(req, data):
    """Used by a newer GhostCore that takes over: ends this server (open browsers stay open)."""
    _token_only(req)
    logger.info('[GhostCore] A newer GhostCore takes over; this one ends.')
    end_program(False)
    return {"success": True}


def api_exit(req, data):
    """{"close": true}: ends GhostCore and closes the open browsers.  Without `close` they stay open, but load nothing new until GhostCore runs again."""
    threading.Thread(target=lambda: (time.sleep(0.5), end_program(data.get('close') is True)), daemon=True).start()          # (the answer goes out first)
    return {"success": True}


def api_logout(req, data):
    req.extra_headers.append(('Set-Cookie', f'{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'))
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


# Proxy passwords stay here: what goes to the dashboard has a stand-in for each of them, and what comes from it gets the real ones back (stand_in.py).  A script with the access
# token gets them as they are.
stand_ins = stand_in.StandIns(API_TOKEN.encode('utf-8'), lambda: [load_profiles(), load_proxies(), load_bin()])


# ---------------------------------------------------------------------------------------------- HTTP
LOCK_PAGE = '''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>GhostCore is locked</title>
<style>body{font:16px/1.55 system-ui,sans-serif;background:#f4f6fa;color:#0f1b33;display:grid;place-items:center;min-height:100vh;margin:0}
main{max-width:34rem;padding:2rem;background:#fff;border:1px solid #d5dcea;border-radius:14px}h1{margin:0 0 .6rem;font-size:1.4rem}
code{background:#eef2fb;padding:.1rem .4rem;border-radius:4px}form{display:flex;gap:.6rem;margin:1rem 0 0}
input{flex:1;min-width:0;padding:.6rem .7rem;border:1px solid #9aa8c4;border-radius:8px;font:inherit}
button{padding:.6rem 1.1rem;border:0;border-radius:8px;background:#1d4ed8;color:#fff;font:inherit;font-weight:600;cursor:pointer}
.bad{color:#b42318;font-weight:600}.small{color:#55627d;font-size:.88rem;margin-bottom:0}</style></head><body><main><h1>GhostCore is locked</h1>
__REST__
</main></body></html>'''
NOT_LOGGED_IN = '''<p>Start GhostCore with <code>start.bat</code> (or <code>python server.py</code>): the dashboard then opens by itself, already logged in. If it is running, just start it once more.</p>
<p>Or open the file <code>ghostcore.token</code> in the GhostCore folder and paste its text here:</p>__MESSAGE__
<form method="post" action="/login"><input name="token" type="password" autocomplete="off" autofocus aria-label="Access token" placeholder="gc2_..."><button type="submit">Open</button></form>'''
PASSWORD_WANTED = '''<p>Type the password of the dashboard. Profiles that are open go on running.</p>__MESSAGE__
<form method="post" action="/login"><input name="password" type="password" autocomplete="current-password" autofocus aria-label="Password" placeholder="Password"><button type="submit">Unlock</button></form>
<p class="small">Forgotten? README.md in the GhostCore folder says what to do, under "Password and lock".</p>'''


class GhostCoreRequestHandler(SimpleHTTPRequestHandler):
    timeout = 15                                     # a request that stops half-way does not hold its thread for ever
    server_version, sys_version = 'GhostCore', ''    # not the Python version
    # The types of our own files, fixed: Python asks the Windows registry otherwise, where ".js" is "text/plain" on many PCs (some editors set
    # that), and a browser refuses to run such a file: the dashboard stayed empty.
    extensions_map = {'': 'application/octet-stream', '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
                      '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.ico': 'image/x-icon', '.woff2': 'font/woff2',
                      '.woff': 'font/woff', '.ttf': 'font/ttf', '.webp': 'image/webp', '.txt': 'text/plain; charset=utf-8'}

    def __init__(self, *args, **kwargs):
        self.extra_headers = []
        self.query = {}
        self.limited = ''                            # what a script with a token of its own may do (script_access.py), else ''
        super().__init__(*args, directory=BASE_DIR, **kwargs)     # whatever folder GhostCore was started from

    def version_string(self):
        return self.server_version

    def end_headers(self):
        self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
        self.send_header('Pragma', 'no-cache')
        self.send_header('Expires', '0')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for name, value in SECURITY_HEADERS + tuple(self.extra_headers):
            self.send_header(name, value)
        super().end_headers()

    def log_request(self, code='-', size='-'):
        if not (str(getattr(code, 'value', code)).isdigit() and int(code) < 400):      # the dashboard asks every few seconds: only problems are worth a line
            super().log_request(code, size)

    def log_message(self, format, *args):
        sys.stderr.write("%s - - [%s] %s\n" % (self.address_string(), self.log_date_time_string(), mask_secrets((format % args) if args else str(format))))

    # ------------------------------------------------------------ answers
    def _send(self, body, content_type, status=200, headers=()):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def send_stream(self, blocks):
        """An answer whose length nobody knows yet.  It is sent in chunks, so the browser notices when it breaks off."""
        self.protocol_version, self.close_connection = 'HTTP/1.1', True
        self.connection.settimeout(120)                      # (the other side has work to do with every piece)
        self.send_response(200)
        for name, value in (('Content-Type', 'application/octet-stream'), ('Transfer-Encoding', 'chunked'), ('Connection', 'close')):
            self.send_header(name, value)
        self.end_headers()
        for block in blocks:
            if block:
                self.wfile.write(b'%x\r\n%s\r\n' % (len(block), block))
        self.wfile.write(b'0\r\n\r\n')

    def _json(self, value, status=200):
        self._send(json.dumps(value).encode('utf-8'), 'application/json', status)

    def _send_locked_page(self, message='', rest=NOT_LOGGED_IN):
        rest = rest.replace('__MESSAGE__', f'<p class="bad">{message}</p>' if message else '')
        self._send(LOCK_PAGE.replace('__REST__', rest).encode('utf-8'), 'text/html; charset=utf-8', 401)

    def _log_in(self):
        """The visitor proved who they are: a session of its own for this browser, and an address without any code in it."""
        self._send(b'', 'text/plain', 302, [('Set-Cookie', self._session_cookie()), ('Location', '/')])

    def _unlock(self, password):
        """The form of the locked dashboard."""
        try:
            _unlock_with(self, dash_lock.enter(password))
        except dashboard_lock.LockError as e:
            return self._send_locked_page(html.escape(str(e)), PASSWORD_WANTED)
        self._send(b'', 'text/plain', 302, [('Location', '/')])

    @staticmethod
    def _session_cookie():
        return f'{SESSION_COOKIE}={new_session()}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_SECONDS}'

    # ------------------------------------------------------------ who may ask
    def cookie_values(self, wanted):
        return [value for name, _, value in (part.strip().partition('=') for part in (self.headers.get('Cookie') or '').split(';')) if name == wanted]

    def _session_left(self):
        return max([session_seconds_left(value) for value in self.cookie_values(SESSION_COOKIE)] or [0])

    def is_script(self):
        return _token_matches(self.headers.get('X-GhostCore-Token'))

    def _logged_in(self):
        return self.is_script() or self._session_left() > 0

    def _unlocked(self):
        return self.is_script() or dash_lock.admits(self.cookie_values(UNLOCK_COOKIE))

    def _host_allowed(self, host):
        if host in ALLOWED_HOSTS or host in EXTRA_HOSTS:
            return True
        if not ALLOW_LAN:
            return False
        # on the network: the address this very connection was made to, or this PC's name
        name, port = split_host_port(host, 80)
        return port == PORT and name in (self.connection.getsockname()[0], socket.gethostname().lower(), socket.gethostname().lower() + '.local')

    def _guard(self):
        """Reject requests aimed at a different host, sent from another origin,
        or labelled cross-site by the browser itself (Fetch Metadata); then require a login."""
        path = urlparse(self.path).path
        host = (self.headers.get('Host') or '').strip().lower()
        origin = (self.headers.get('Origin') or '').strip().lower()
        site = (self.headers.get('Sec-Fetch-Site') or '').strip().lower()
        same_origin = not origin or (origin.startswith('http://') and self._host_allowed(origin[7:])) or (origin.startswith('https://') and origin[8:] in EXTRA_HOSTS)
        # Browsers set Sec-Fetch-Site on every request and pages cannot forge it; scripts and curl send nothing and keep working.  Only opening
        # the dashboard itself through a link from somewhere else is fine.
        opened_by_link = path in ('/', '/index.html') and self.command in ('GET', 'HEAD') and (self.headers.get('Sec-Fetch-Mode') or 'navigate').lower() == 'navigate'
        if (host and not self._host_allowed(host)) or not same_origin or (site and site not in ('same-origin', 'none') and not opened_by_link):
            logger.warning(f"[Security] Blocked {self.command} {path[:120]!r} (Host={host[:80]!r}, Origin={origin[:80]!r}, Sec-Fetch-Site={site[:20]!r})")
            self.send_error(403, "Forbidden")
            return False
        return self._check_access(path)

    def _check_access(self, path):
        if path == '/favicon.ico' or path == '/login':
            return True
        if path in ('/', '/index.html'):
            query = parse_qs(urlparse(self.path).query)
            code, token = (query.get('gc_login') or [''])[0], (query.get('gc_token') or [''])[0]
            if (code and use_login_code(code)) or _token_matches(token):
                self._log_in()
                return False
            if self._logged_in() and not self._unlocked():
                self._send_locked_page(rest=PASSWORD_WANTED)
                return False
            if self._logged_in():
                if 0 < self._session_left() < SESSION_SECONDS - 24 * 3600:
                    self.extra_headers.append(('Set-Cookie', self._session_cookie()))      # in use: the week starts again
                return True
            self._send_locked_page('This link was used already or is too old.' if code else '')
            return False
        self.limited = scripts.right_of(self.headers.get('X-GhostCore-Token'))
        if self.limited:
            if path in LIMITED_ROUTES.get(self.command, {}):
                return True
            self._json({"success": False, "error": "This token may only see, start and stop profiles."}, 403)
            return False
        if not self._logged_in():
            self._json({"error": "unauthorized", "hint": "open GhostCore from the link it prints at start-up"}, 401)
            return False
        if not self._unlocked():
            self.extra_headers.append(('X-GhostCore-Locked', '1'))           # (the page then loads itself again, and that is the page that asks for the password)
            self._json({"error": "The dashboard is locked.", "locked": True}, 401)
            return False
        if self.command == 'POST' and not self.is_script():
            dash_lock.used()                                      # whoever clicks is there
        return True

    # ------------------------------------------------------------ requests
    @staticmethod
    def _static_allowed(raw_path):
        path = posixpath.normpath(unquote(urlparse(raw_path).path))
        if not path.startswith('/') or '\\' in path or '\x00' in path:
            return False
        if path in STATIC_FILES:
            return True
        return path.startswith(STATIC_PREFIXES) and '..' not in path.split('/')

    def list_directory(self, path):
        self.send_error(404, "Not found")
        return None

    def do_HEAD(self):
        if not self._guard():
            return
        if not self._static_allowed(self.path):
            self.send_error(404, "Not found")
            return
        super().do_HEAD()

    def do_OPTIONS(self):
        # No CORS: preflights are not answered, so cross-origin calls fail.
        if not self._guard():
            return
        self.send_response(204)
        self.end_headers()

    def _run(self, route, data):
        """Call one API function; every way it can fail becomes an answer the dashboard can show."""
        self.query = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        try:
            answer = route(self, stand_ins.open(data))
            if answer is not None:
                self._json(answer if self.is_script() else stand_ins.hide(answer))
        except stand_in.Unknown:
            self._json({"success": False, "error": "A saved proxy password is not stored any more, so nothing was changed. Type it in again."}, 409)
        except RecursionError:
            self._json({"success": False, "error": "The request is nested too deeply, so nothing was changed."}, 400)
        except ApiError as e:
            self._json(dict(e.more, success=False, error=str(e)), e.status)
        except store_mod.StoreError as e:
            logger.error(f"[Storage] {e}")
            self._json({"success": False, "error": str(e)}, 503)
        except (BrokenPipeError, ConnectionError):
            pass                                             # the browser tab went away
        except OSError as e:
            logger.exception(f"[API] {urlparse(self.path).path}")
            self._json({"success": False, "error": f"This did not work: {e.strerror or e}."}, 500)
        except Exception as e:
            logger.exception(f"[API] {urlparse(self.path).path}")
            self._json({"success": False, "error": f"Something went wrong inside GhostCore ({type(e).__name__}). ghostcore.log has the details."}, 500)

    def do_GET(self):
        if not self._guard():
            return
        path = urlparse(self.path).path
        routes = LIMITED_ROUTES['GET'] if self.limited else GET_ROUTES
        if path in routes:
            return self._run(routes[path], {})
        if path == '/login':
            return self._send_locked_page(rest=PASSWORD_WANTED if self._logged_in() and not self._unlocked() else NOT_LOGGED_IN)
        if not self._static_allowed(self.path):
            self.send_error(404, "Not found")
            return None
        return super().do_GET()

    def _read_body(self):
        """The whole body, or None after an error answer."""
        try:
            length = int(self.headers.get('Content-Length', 0) or 0)
        except ValueError:
            length = -1
        if length < 0:
            self.send_error(400, "Bad Content-Length")
            return None
        if length > MAX_BODY_BYTES:
            logger.warning(f"[Security] Rejected oversized POST ({length} bytes) to {urlparse(self.path).path[:120]}")
            self.send_error(413, "Payload too large")
            return None
        body = self.rfile.read(length) if length else b''
        if len(body) != length:
            self.send_error(400, "The request was cut off")
            return None
        return body

    def _read_off(self):
        """What came with a refused request is read and thrown away.  Windows resets a connection that is closed with something unread in it, and the visitor never sees the answer."""
        try:
            left = min(int(self.headers.get('Content-Length') or 0), 1 << 20)
            self.connection.settimeout(1)
            while left > 0:
                got = self.rfile.read1(min(left, 65536))
                if not got:
                    break
                left -= len(got)
        except (ValueError, OSError):
            pass

    def do_POST(self):
        if not self._guard():
            return self._read_off()
        path = urlparse(self.path).path
        body = self._read_body()
        if body is None:
            return
        if path == '/login':
            form = parse_qs(body[:4000].decode('utf-8', 'replace'), keep_blank_values=True)
            if 'password' in form and self._logged_in():
                return self._unlock(form['password'][0])
            if _token_matches((form.get('token') or [''])[0].strip()):
                return self._log_in()
            time.sleep(0.5)
            return self._send_locked_page('That is not the text in ghostcore.token.')
        if path in RAW_ROUTES:
            if (self.headers.get('Content-Type') or '').split(';')[0].strip().lower() != 'application/octet-stream':
                return self._json({"success": False, "error": "This address takes application/octet-stream."}, 415)
            return self._run(RAW_ROUTES[path], body)
        route = (LIMITED_ROUTES['POST'] if self.limited else POST_ROUTES).get(path)
        if route is None:
            return self._json({"success": False, "error": "Not found"}, 404)
        try:
            data = json.loads(body.decode('utf-8')) if body else {}
            if not isinstance(data, dict):
                raise ValueError('not an object')
        except (ValueError, RecursionError):
            return self._json({"success": False, "error": "The request was not complete or not valid JSON, so nothing was changed."}, 400)
        return self._run(route, data)


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64                              # Python's 5 turned visitors away when the dashboard asked many things at once
    allow_reuse_address = sys.platform != 'win32'        # on Windows this would let any other program share, and so steal, the port

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        socketserver.TCPServer.server_bind(self)         # (HTTPServer's own version also asks DNS for this PC's name, which can take seconds)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            logger.exception('[HTTP] request failed')


class LocalServer6(LocalServer):
    address_family = getattr(socket, 'AF_INET6', socket.AF_INET)


SERVERS = []
PORT_TAKEN = (errno.EADDRINUSE, errno.EACCES, 10013, 10048)


def _listen(kind, host, patience):
    """A server on our port.  Windows keeps an exclusive port closed for some seconds after a program has ended while its last connections run out: then wait a
    moment.  When somebody answers there, the port has an owner and waiting is no use."""
    deadline = time.time() + patience
    while True:
        try:
            return kind((host, PORT), GhostCoreRequestHandler)
        except OSError as e:
            if e.errno not in PORT_TAKEN or time.time() > deadline:
                raise
            try:
                socket.create_connection(('127.0.0.1' if host == '0.0.0.0' else host, PORT), timeout=0.5).close()
                owned = True
            except OSError:
                owned = False
            if owned:
                raise
            time.sleep(0.5)


def open_servers():
    """Listen on 127.0.0.1 and on ::1.  Browsers try ::1 first for "localhost": another program that sits there would get our visitors and
    their login.  Returns the host name to use in links."""
    SERVERS.append(_listen(LocalServer, BIND_HOST, 20))
    if not socket.has_ipv6:
        return 'localhost'
    try:
        SERVERS.append(_listen(LocalServer6, '::1', 5))
    except OSError as e:
        if e.errno in PORT_TAKEN:
            logger.warning(f"[Security] Another program already listens on [::1]:{PORT}. The dashboard is opened as http://127.0.0.1:{PORT}/ instead; do not use \"localhost\".")
            return '127.0.0.1'
    return 'localhost'


# ---------------------------------------------------------------------------------------------- the icon beside the clock (tray.py)
# start.bat starts GhostCore without a window.  A black window that somebody closes by accident took the proxy connection of every open profile with it.
_link, _icon, _ending = {'host': 'localhost'}, {'tray': None}, threading.Event()


def end_program(close_browsers):
    """The end of this program, from the icon, the dashboard, a newer GhostCore, or Windows."""
    if _ending.is_set():
        return
    _ending.set()
    logger.info(f"[GhostCore] Ends{f', and closes {len(running_processes)} browser' + 's' * (len(running_processes) != 1) if close_browsers and running_processes else ''}.")
    if close_browsers and running_processes:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(stop_profile, list(running_processes)))
        until = time.time() + 15                             # throw-away profiles among them are erased now (what is not finished by then, the next start does)
        while 0 in list(_doomed.values()) and time.time() < until:
            time.sleep(0.1)
    for server in SERVERS:
        threading.Thread(target=server.shutdown, daemon=True).start()
    if _icon['tray']:
        _icon['tray'].stop()


def open_dashboard():
    _open_in_browser(f"http://{_link['host']}:{PORT}/?gc_login={new_login_code()}")


def _start_and_say(pid, name):
    """There may be no page that could show what goes wrong, so the icon says it.  Returns what went wrong, or None."""
    icon = _icon['tray']
    try:
        api_launch(None, {'id': pid})
        for _ in range(600):
            if pid not in _launching:
                break
            time.sleep(0.2)
        failed = launch_errors.get(pid)
        news = ' '.join((running_processes.get(pid) or {}).get('warnings') or [])
    except ApiError as e:
        failed, news = {'text': str(e)}, ''
    if news and icon and not failed:
        icon.say(name[:63], news)
    if failed and icon:
        icon.say(f'{name}: {"waits for your yes" if failed.get("ask") else "not started"}'[:63], failed['text'])
    return failed


def _start_from_icon(pid, name):
    if (_start_and_say(pid, name) or {}).get('ask') and _icon['tray']:
        open_dashboard()


_turn = threading.Lock()


def look_at_timetable():
    """Open and close what the timetable says, one profile after the other."""
    def start(pid, entry):
        name = names.get(pid) or pid
        logger.info(f"[Timetable] '{name}' is opened ({entry['start']}{', ' + entry['name'] if entry['name'] else ''}).")
        failed = _start_and_say(pid, name)
        if failed:
            logger.warning(f"[Timetable] '{name}' was not opened: {failed['text']}")
            launch_errors.setdefault(pid, {'text': f"The timetable could not open it. {failed['text']}", 'at': int(time.time())})
        return pid in running_processes

    def stop(pid):
        logger.info(f"[Timetable] '{names.get(pid) or pid}' is closed.")
        stop_profile(pid)
    if not _turn.acquire(blocking=False):                     # the turn before is still opening browsers
        return
    try:
        names = {}

        def known():
            profiles = load_profiles()
            names.update({p['id']: str(p.get('name') or p['id']) for p in profiles if p.get('id')})
            return [(p['id'], str(p.get('group') or '')) for p in profiles if p.get('id')]
        times.look(known, lambda pid: pid in running_processes or pid in _launching, start, stop)
    except Exception as ex:
        logger.warning(f'[Timetable] {ex}')
    finally:
        _turn.release()


def _exit_from_icon():
    count, answer = len(running_processes), 'yes'
    if count:
        answer = _icon['tray'].ask('Exit GhostCore', f"{'One profile is' if count == 1 else f'{count} profiles are'} open.\n\nClose {'its browser' if count == 1 else 'their browsers'} as well?\n\n"
                                   'Yes: closed as with a click on the X. Logins stay.\nNo: the windows stay open, but load nothing new until GhostCore runs again.')
    if answer != 'cancel':
        end_program(answer == 'yes')


def icon_menu():
    """What stands in the menu of the icon: asked every time it opens."""
    sweep_closed_browsers()
    names = {p['id']: str(p.get('name') or p['id']) for p in load_profiles() if p.get('id')}
    title = lambda pid: names.get(pid, pid)
    now, starting = sorted(running_processes, key=lambda pid: title(pid).lower()), sorted(set(_launching) - set(running_processes))
    items = [tray.Item('Open the dashboard', do=open_dashboard, main=True), tray.LINE]
    if not dash_lock.is_open():                          # (no names, and nothing to start: whoever sits here has not typed the password)
        return items + [tray.Item('Locked, no profile is open' if not now else 'Locked, one profile is open' if len(now) == 1 else f'Locked, {len(now)} profiles are open'), tray.LINE,
                        tray.Item('Exit GhostCore', do=_exit_from_icon)]
    items += [tray.Item(title(pid), sub=[tray.Item('Show its windows', do=lambda pid=pid: tray.bring_to_front((running_processes.get(pid) or {}).get('pid'))),
                                         tray.Item('Stop', do=lambda pid=pid: stop_profile(pid))]) for pid in now[:25]]
    items += [tray.Item(f'{title(pid)} (starting)') for pid in starting[:5]]
    if len(now) > 1:
        items.append(tray.Item(f'Stop all {len(now)}', do=lambda: [stop_profile(pid) for pid in list(running_processes)]))
    if not now and not starting:
        items.append(tray.Item('No profile is open'))
    used = _last_used()
    recent = sorted((pid for pid in names if pid not in running_processes and pid not in _launching), key=lambda pid: -used.get(pid, 0))[:12]
    if recent:
        items.append(tray.Item('Start a profile', sub=[tray.Item(title(pid), do=lambda pid=pid: _start_from_icon(pid, title(pid))) for pid in recent]))
    if dash_lock.is_set():
        items += [tray.LINE, tray.Item('Lock the dashboard', do=lock_now)]
    return items + [tray.LINE, tray.Item('Show the log', do=lambda: os.startfile(LOG_FILE)), tray.Item('Exit GhostCore', do=_exit_from_icon)]


def icon_tip():
    return f'GhostCore: {len(running_processes)} open' if running_processes else 'GhostCore'


def serve_with_icon():
    """The server in a thread, and the icon in this one until GhostCore ends.  Without the icon the server still runs: the dashboard can end it too."""
    server = threading.Thread(target=SERVERS[0].serve_forever, daemon=True)
    server.start()
    icon = _icon['tray'] = tray.Tray('GhostCore', os.path.join(BASE_DIR, 'favicon.ico'), icon_menu, open_dashboard, icon_tip, activity.save, lambda text: logger.warning(f'[Icon] {text}'))
    if not settings.get('trayHint'):
        icon.say('GhostCore runs here', 'A click opens the dashboard. To end GhostCore: right-click, then Exit. Windows may hide the icon behind the small arrow beside the clock.')
        try:
            settings.change({'trayHint': True})
        except (ValueError, store_mod.StoreError):
            pass
    for handle in (1, 2):                                # what is said from now on is in ghostcore.log; the file of the start does not grow
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), handle)
        except OSError:
            pass
    try:
        icon.run()
        end_program(False)                               # (nothing new when the end came from us; when Windows or the Task Manager closed the icon, GhostCore must not run on unseen)
    except OSError as e:
        logger.error(f'[Icon] The icon beside the clock could not be shown: {e}. GhostCore runs on; you can end it on the Settings page of the dashboard.')
        _icon['tray'] = None
    server.join()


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
    for token in filter(None, (_previous_token, API_TOKEN)):       # a GhostCore from before this version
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


def _seal_stored_passwords():
    ok = secure_store.is_available()
    if not ok and sys.platform == 'win32':
        time.sleep(secure_store._RETRY_AFTER + 0.2)        # one bad moment at start-up must not switch encryption off
        ok = secure_store.is_available()
    for path in (PROFILES_FILE, PROXIES_FILE, PROFILES_FILE + '.bak', PROXIES_FILE + '.bak', BIN_FILE):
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
            link_host = open_servers()
            break
        except OSError as e:
            if last_try or not is_port_open(PORT):       # (else it was started twice at the same moment, and the other one was quicker: ask that one)
                logger.error(f"[GhostCore Engine] Could not start on port {PORT}: {e.strerror or e}. Set GHOSTCORE_PORT to another number (for example 3100) and start again.")
                return 1
    _link['host'] = link_host
    _seal_stored_passwords()
    reconcile_running_processes()
    erase_closed_throw_aways()
    host_info.start_background(CHROME_EXEC)        # reads this PC through the real browser once (about 3 s); profiles are limited to it
    threading.Thread(target=profile_check.sweep, daemon=True).start()
    threading.Thread(target=tidy_profiles_folder, daemon=True).start()
    threading.Thread(target=housekeeping_loop, daemon=True).start()
    logger.info(f"[GhostCore Engine] Server on http://{link_host}:{PORT} (listening on {BIND_HOST}{' - LAN access enabled' if ALLOW_LAN else ', this PC only'})")
    if ALLOW_LAN:
        logger.warning('[Security] GHOSTCORE_ALLOW_LAN=1: everybody in this network can reach the login page, and everything, also your login and your proxy '
                       'passwords, travels UNENCRYPTED. Use it only in a network you trust.')
    logger.info(f"[GhostCore Engine] Browser: {CHROME_EXEC or 'none yet (install one in the dashboard)'}")
    logger.info(f"[GhostCore Engine] Profiles Storage Directory: {PROFILES_BASE_DIR}")
    if open_browser:
        threading.Thread(target=_open_in_browser, args=(f"http://{link_host}:{PORT}/?gc_login={new_login_code()}",), daemon=True).start()
    with_icon = '--tray' in argv and tray.AVAILABLE
    if with_icon:                                        # what is printed now lands in ghostcore_start.log, and a login code has no place in a file
        print(f'\n  GhostCore dashboard: http://{link_host}:{PORT}/\n', flush=True)
    else:
        print(f"\n  GhostCore dashboard: http://{link_host}:{PORT}/?gc_login={new_login_code()}\n"
              f"  (this link works once, within {LOGIN_CODE_SECONDS // 60} minutes; start GhostCore again whenever you need a new one)\n", flush=True)
    for server in SERVERS[1:]:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    if with_icon:
        serve_with_icon()
    else:
        try:
            SERVERS[0].serve_forever()
        except KeyboardInterrupt:
            pass
    activity.save()
    if running_processes:
        print('  GhostCore has ended. Its open windows stay open, but load nothing new until GhostCore runs: start it again and it takes them over.', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
