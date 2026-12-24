import os
import sys
import json
import time
import socket
import subprocess
import signal
import threading
import urllib.request
import logging
import posixpath
import re
from logging.handlers import RotatingFileHandler
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import parse_qs, urlparse, unquote
import secure_store
import copy
import hmac
import secrets
import store as store_mod
import cdp_client
import cookie_ops
import host_info
import profile_rules

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

# Rotating Logger configuration
LOG_FILE = os.path.join(os.path.dirname(__file__), 'ghostcore.log')
logger = logging.getLogger("GhostCore")
logger.setLevel(logging.INFO)

if not logger.handlers:
    rfh = RotatingFileHandler(LOG_FILE, maxBytes=5*1024*1024, backupCount=3, encoding='utf-8')
    rfh.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s'))
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s'))
    logger.addHandler(rfh)
    logger.addHandler(sh)

# Path configuration
try:
    PORT = int(os.environ.get('GHOSTCORE_PORT', '3000'))
except ValueError:
    PORT = 3000
if not (1024 <= PORT <= 65535):
    PORT = 3000
PROFILES_FILE = os.path.join(os.path.dirname(__file__), 'profiles.json')
PROXIES_FILE = os.path.join(os.path.dirname(__file__), 'proxies.json')

OLD_PROFILES_DIR = os.path.join(os.path.expanduser('~'), 'GhostCoreProfiles')
NEW_PROFILES_DIR = os.path.join(os.path.expanduser('~'), 'GhostCoreProfiles')
PROFILES_BASE_DIR = NEW_PROFILES_DIR if (os.path.exists(NEW_PROFILES_DIR) or not os.path.exists(OLD_PROFILES_DIR)) else OLD_PROFILES_DIR

PORTABLE_CHROMIUM = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'browser_core', 'chrome.exe')

# Locate Chrome/Brave/Chromium/Edge executable on Windows
CHROME_PATHS = ([os.environ['GHOSTCORE_CHROMIUM_PATH'].strip()] if os.environ.get('GHOSTCORE_CHROMIUM_PATH', '').strip() else []) + [
    PORTABLE_CHROMIUM,
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
    r"C:\Program Files\Chromium\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Chromium\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
]

def get_chrome_executable():
    global CHROME_EXEC
    for path in CHROME_PATHS:
        if os.path.exists(path):
            CHROME_EXEC = path
            return path
    CHROME_EXEC = None
    return None

CHROME_EXEC = get_chrome_executable()

chromium_install_state = {
    "status": "idle",
    "percent": 0,
    "mb_done": 0,
    "mb_total": 0,
    "label": "",
    "error": None
}

# In-memory process tracker for launched Chrome profiles
# Key: profileId -> { "pid": int, "port": int, "bridge": ProxyBridge|None, "user_data_dir": str, "name": str }
running_processes = {}

# Ensure base profile storage directory exists
if not os.path.exists(PROFILES_BASE_DIR):
    os.makedirs(PROFILES_BASE_DIR, exist_ok=True)

def is_port_open(port):
    """Check if a local TCP port is currently open and listening."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.5)
        result = s.connect_ex(('127.0.0.1', int(port)))
        s.close()
        return result == 0
    except Exception:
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
    port = info.get('port')
    if port and not is_port_open(port):
        return (time.time() - info.get('started_at', 0)) > STARTUP_GRACE_SECONDS
    return False


def _forget_process(profile_id):
    info = running_processes.pop(profile_id, None)
    if isinstance(info, dict) and info.get('user_data_dir'):
        cdp_client.remove_runtime_marker(info['user_data_dir'])


def get_free_cdp_port():
    """Returns an unused CDP port, prioritizing standard port 9222 for Puppeteer and Playwright."""
    used_ports = {info.get('port') for info in running_processes.values() if isinstance(info, dict) and info.get('port')}
    preferred_ports = [9222] + list(range(9223, 9500))
    for port in preferred_ports:
        if port in used_ports:
            continue
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(('127.0.0.1', port))
            s.close()
            return port
        except Exception:
            continue
    import random
    return random.randint(9200, 9500)

def validate_launch_inputs(profile_dict):
    """Validates inputs before launching Chrome."""
    res = profile_dict.get('resolution', {})
    width = res.get('width', 1920)
    height = res.get('height', 1080)
    try:
        w = int(width)
        h = int(height)
        if w < 100 or w > 7680 or h < 100 or h > 4320:
            return False, "Resolution dimensions must be between 100x100 and 7680x4320."
    except Exception:
        return False, "Resolution width/height must be integers."

    proxy = profile_dict.get('proxy', {})
    if proxy.get('enabled') and proxy.get('ip'):
        port_val = str(proxy.get('port', '')).strip()
        if not port_val.isdigit() or int(port_val) < 1 or int(port_val) > 65535:
            return False, f"Invalid proxy port '{port_val}'. Must be between 1 and 65535."
    return True, None

def _default_profiles(host=None):
    """The two profiles a fresh install starts with: a laptop and a desktop that THIS PC can honestly claim to be (built from the
    first fitting machine of each kind in profile_rules.PRESETS, so they follow the same rules as every other profile)."""
    out = []
    fits = profile_rules.fitting_presets(host) or list(profile_rules.PRESETS)
    picks = []
    for cats in (('Laptops & ultrabooks', 'Gaming & creator laptops'), ('Desktops & workstations',)):
        found = next((p for p in fits if p.category in cats), None) or fits[0]
        if found not in picks:
            picks.append(found)
    major = '153'
    try:
        import stealth_engine
        major = str(stealth_engine.get_installed_chromium_version()[0] or major)
    except Exception:
        pass
    for i, preset in enumerate(picks, 1):
        hw = profile_rules.profile_from_preset(preset, host)
        gpu = profile_rules.GPU_BY_KEY[preset.gpu]
        out.append({
            "id": "prof-%d" % i,
            "name": preset.name,
            "group": "Desktops" if preset.category.startswith('Desktops') else "Laptops",
            "tags": [hw['os'], gpu.short if hasattr(gpu, 'short') and gpu.short else preset.gpu, "Stealth"],
            "status": "stopped",
            "os": hw['os'],
            "browser": "Chrome " + major,
            "useragent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/%s.0.0.0 Safari/537.36" % major,
            "resolution": hw['resolution'],
            "hardware": hw['hardware'],
            "proxy": {"enabled": False, "type": "SOCKS5", "ip": "", "port": "", "location": "Direct Network (India)", "timezone": "Asia/Kolkata", "webrtc": profile_rules.WEBRTC_DEFAULT},
            "storage": {"cookiesCount": 0, "hasSession": False}
        })
    return out


# ---------------------------------------------------------------------------
# Storage: one JsonStore per file (lock, atomic write, rotating backups, recovery).
# ---------------------------------------------------------------------------
_profiles_store = store_mod.get_store(PROFILES_FILE, logger)
_proxies_store = store_mod.get_store(PROXIES_FILE, logger)
_profiles_lock = _profiles_store.lock


def _sync_profile_browser_version(data):
    """Keep every profile's UA and browser label in step with the installed Chromium. In memory only:
    reading never rewrites the file (the next normal save stores the update)."""
    try:
        import stealth_engine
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


def _host(wait=0.0):
    """What this PC really is (host_info): threads, memory, screen, scale, Windows version.  Never raises."""
    try:
        return host_info.limits(CHROME_EXEC, wait=wait)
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
    return True

import urllib.request

proxy_health_cache = {}  # proxy_id -> { online: bool, latency: int, lastChecked: timestamp, location: str, timezone: str }
geo_cache = {}           # ip_address -> geolocation dict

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


_LOCALE_MAP = {
    'US': ('en-US', 'en-US,en;q=0.9'),
    'GB': ('en-GB', 'en-GB,en;q=0.9,en-US;q=0.8'),
    'CA': ('en-CA', 'en-CA,en-US;q=0.9,en;q=0.8'),
    'AU': ('en-AU', 'en-AU,en-US;q=0.9,en;q=0.8'),
    'DE': ('de-DE', 'de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7'),
    'FR': ('fr-FR', 'fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7'),
    'JP': ('ja-JP', 'ja-JP,ja;q=0.9,en-US;q=0.8,en;q=0.7'),
    'ES': ('es-ES', 'es-ES,es;q=0.9,en-US;q=0.8,en;q=0.7'),
    'BR': ('pt-BR', 'pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7'),
    'IN': ('en-IN', 'en-IN,en;q=0.9,hi;q=0.8,en-US;q=0.7'),
    'RU': ('ru-RU', 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7'),
    'CN': ('zh-CN', 'zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7'),
    'IT': ('it-IT', 'it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7'),
    'NL': ('nl-NL', 'nl-NL,nl;q=0.9,en-US;q=0.8,en;q=0.7'),
}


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
    loc, lang = _LOCALE_MAP.get(code, ('en-US', 'en-US,en;q=0.9'))
    return {
        'timezone': tz, 'location': loc_str, 'country': country, 'countryCode': code, 'city': city, 'flag': flag,
        'lat': data.get('latitude', 0.0), 'lng': data.get('longitude', 0.0), 'locale': loc, 'acceptLanguage': lang,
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
    loc, lang = _LOCALE_MAP.get(code, ('en-US', 'en-US,en;q=0.9'))
    tz = data.get('timezone') or ('Asia/Kolkata' if code == 'IN' else 'UTC')
    return {
        'timezone': tz, 'location': loc_str, 'country': code, 'countryCode': code, 'city': city, 'flag': flag,
        'lat': lat, 'lng': lng, 'locale': loc, 'acceptLanguage': lang,
    }


def resolve_exit_geo(proxy):
    """Where websites will think this proxy is: the geo of its EXIT address, asked through the proxy itself
    (geo_lookup.py).  Returns the same dict as resolve_ip_geolocation plus 'exitIp', or None when lookups are
    switched off (GHOSTCORE_GEO_LOOKUP=0), the proxy cannot be reached or the lookup service did not answer."""
    try:
        import geo_lookup
        ip = str(proxy.get('ip', '')).strip()
        port = str(proxy.get('port', '')).strip()
        if not ip or not port.isdigit():
            return None
        raw = geo_lookup.fetch_exit_geo_raw(proxy.get('type') or 'socks5', ip, int(port),
                                            proxy.get('username', '') or '', proxy.get('password', '') or '')
        geo = _geo_from_ipwho(raw) or _geo_from_ipinfo(raw)
        if not geo:
            return None
        geo = _sanitize_geo(geo)
        try:
            import ipaddress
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
    tz = geo['timezone'] if geo and geo.get('timezone') else proxy.get('timezone', 'America/New_York')
    loc = stored_locale or (geo.get('locale') if geo else '') or ''
    accept = stored_accept or (geo.get('acceptLanguage') if geo else '') or ''
    return tz, loc, accept, 'entry'


def resolve_ip_geolocation(ip_address):
    """
    Accurately query IP geolocation APIs with priority given to real-time datacenter/residential
    APNIC/RIPE/ARIN registries (ipwho.is, ipinfo.io) over stale cached records.
    """
    ip_clean = str(ip_address).strip()
    if not ip_clean or ip_clean in ['127.0.0.1', 'localhost', '0.0.0.0', '::1']:
        return {
            'timezone': 'UTC',
            'location': '🌐 Direct Network',
            'country': 'Direct',
            'countryCode': 'LOCAL',
            'city': 'Direct Network',
            'flag': '🌐',
            'lat': 0.0,
            'lng': 0.0,
            'locale': 'en-US',
            'acceptLanguage': 'en-US,en;q=0.9'
        }

    # Return cached IP geolocation if already resolved
    if ip_clean in geo_cache:
        return geo_cache[ip_clean]

    # Privacy opt-out: never send proxy IPs to a third-party lookup service.
    if not GEO_LOOKUP_ENABLED:
        return {
            'timezone': 'UTC', 'location': f"🌐 Proxy ({ip_clean})", 'country': 'Proxy Host',
            'countryCode': 'US', 'city': 'Proxy', 'flag': '🌐', 'lat': 0.0, 'lng': 0.0,
            'locale': 'en-US', 'acceptLanguage': 'en-US,en;q=0.9'
        }

    # Tier 1: ipwho.is (Highest accuracy for datacenter & cloud IP reassignments, returns country, city, flag emoji & timezone)
    try:
        url = f"https://ipwho.is/{ip_clean}"
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) GhostCore/1.0'})
        with urllib.request.urlopen(req, timeout=3.5) as response:
            result = _geo_from_ipwho(json.loads(response.read().decode('utf-8')))
            if result:
                result = _sanitize_geo(result)
                geo_cache[ip_clean] = result
                return result
    except Exception:
        pass

    # Tier 2: ipinfo.io (Real-time autonomous system & BGP router geolocation)
    try:
        url = f"https://ipinfo.io/{ip_clean}/json"
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=3.5) as response:
            result = _geo_from_ipinfo(json.loads(response.read().decode('utf-8')))
            if result:
                result = _sanitize_geo(result)
                geo_cache[ip_clean] = result
                return result
    except Exception:
        pass

    fallback_result = {
        'timezone': 'UTC',
        'location': f"🌐 Proxy ({ip_clean})",
        'country': 'Proxy Host',
        'countryCode': 'US',
        'city': 'Proxy',
        'flag': '🌐',
        'lat': 0.0,
        'lng': 0.0,
        'locale': 'en-US',
        'acceptLanguage': 'en-US,en;q=0.9'
    }
    geo_cache[ip_clean] = fallback_result
    return fallback_result

def save_profiles(profiles_data):
    # Windows only: a profile coming from an older dashboard tab may still carry a macOS / Linux claim
    _convert_to_windows(profiles_data)
    # One believable machine per profile: real GPU string (vendor derived from it), threads / memory / screen / system that fit the
    # GPU class and never exceed this PC.  The dashboard applies the same rules; this is the one that cannot be skipped.
    _repair_profiles(profiles_data, _host(wait=5.0))
    # Auto-derive accurate geolocation, timezone, locale & acceptLanguage for enabled proxies
    for p in profiles_data:
        proxy = p.get('proxy', {})
        if proxy.get('enabled') and proxy.get('ip'):
            ip = proxy.get('ip', '').strip()
            geo = resolve_ip_geolocation(ip)
            if geo:
                proxy['timezone'] = geo.get('timezone') or proxy.get('timezone') or 'UTC'
                typed = '' if auto_match_on(proxy) else clean_accept_language(proxy.get('acceptLanguage'))
                proxy['locale'] = locale_for_languages(typed) or geo.get('locale') or proxy.get('locale') or 'en-US'
                proxy['acceptLanguage'] = typed or geo.get('acceptLanguage') or proxy.get('acceptLanguage') or 'en-US,en;q=0.9'
                proxy['countryCode'] = geo.get('countryCode', 'US')
                proxy['country'] = geo.get('country', '')
                proxy['city'] = geo.get('city', '')
                proxy['location'] = geo.get('location') or f"🌐 {ip}:{proxy.get('port', '')}"
                if auto_match_on(proxy):        # typed coordinates are never overwritten; looked-up ones never outlive their proxy
                    for key in ('lat', 'lng'):
                        proxy.pop(key, None)
                    if geo.get('lat') or geo.get('lng'):
                        proxy['lat'], proxy['lng'] = geo['lat'], geo['lng']

    with _profiles_lock:
        _profiles_store.write(secure_store.protect_all(profiles_data))

def load_proxies():
    data = _proxies_store.read(default=[])
    return secure_store.reveal_all(data) if isinstance(data, list) else []

def save_proxies(proxies_data):
    with _proxies_store.lock:
        _proxies_store.write(secure_store.protect_all(proxies_data))

# Per-profile locks: launch, stop and cookie work on the same profile never overlap.
_profile_locks = {}
_profile_locks_guard = threading.Lock()
_launching = set()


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
        prof = next((p for p in load_profiles() if p.get('id') == profile_id), None)
        name = prof.get('name') if prof else None
    except Exception:
        pass
    import stealth_engine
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


def _live_debug_port(profile_id):
    """DevTools port of this profile's running browser, or None."""
    info = running_processes.get(profile_id) or {}
    port = info.get('port')
    if port and cdp_client.browser_version_info(port, 1.0):
        return port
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


def import_profile_cookies(profile_id, cookie_input):
    """Import cookies through the browser. Returns {'count', 'failed', 'errors', 'persistedSession', 'total'}.
    Raises cookie_ops.CookieError / cdp_client.CdpError with a message fit for the user."""
    ud = get_profile_user_data_dir(profile_id)
    if not ud:
        raise cookie_ops.CookieError('Invalid profile id.')
    if not any(p.get('id') == profile_id for p in load_profiles()):
        raise cookie_ops.CookieError('Unknown profile. Save the profile first, then import cookies.')
    parsed = cookie_ops.parse_cookie_input(cookie_input)
    if not parsed:
        return {'count': 0, 'failed': 0, 'errors': [], 'persistedSession': 0, 'total': None}
    with profile_lock(profile_id):
        port = _live_debug_port(profile_id)
        with cookie_ops.cookie_session(ud, port, get_chrome_executable(), log=logger.info) as conn:
            result = cookie_ops.import_cookies(conn, parsed)
    _set_cookie_count(profile_id, result.get('total'))
    return result


def export_profile_cookies(profile_id):
    ud = get_profile_user_data_dir(profile_id)
    if not ud:
        raise cookie_ops.CookieError('Invalid profile id.')
    with profile_lock(profile_id):
        port = _live_debug_port(profile_id)
        if port is None and not os.path.isdir(os.path.join(ud, 'Default')):
            return []                              # never launched: nothing to export, no browser needed
        with cookie_ops.cookie_session(ud, port, get_chrome_executable(), log=logger.info) as conn:
            return cookie_ops.export_cookies(conn)


def clear_profile_cookies(profile_id):
    try:
        ud = get_profile_user_data_dir(profile_id)
        if not ud:
            return False, 'Invalid profile id.'
        if not any(p.get('id') == profile_id for p in load_profiles()):
            return False, 'Unknown profile.'
        with profile_lock(profile_id):
            port = _live_debug_port(profile_id)
            if port is not None or os.path.isdir(os.path.join(ud, 'Default')):
                with cookie_ops.cookie_session(ud, port, get_chrome_executable(), log=logger.info) as conn:
                    cookie_ops.clear_cookies(conn)
    except (cookie_ops.CookieError, cdp_client.CdpError) as e:
        return False, str(e)
    except Exception as e:
        logger.warning(f"[Cookies] clear failed: {e}")
        return False, str(e)
    _set_cookie_count(profile_id, 0)
    return True, None

def test_single_proxy(px):
    ip = px.get('ip', '').strip()
    port = px.get('port', '').strip()
    current_type = px.get('type', 'SOCKS5').upper()
    if not ip or not port:
        return { "ip": ip, "port": port, "status": "offline", "latency": None, "error": "Missing IP or port" }

    detected_type = current_type
    lat = None
    is_online = False

    # Probe protocols: try current type first, then alternate
    types_to_try = [current_type]
    alt_type = 'HTTP' if current_type.startswith('SOCKS') else 'SOCKS5'
    types_to_try.append(alt_type)

    for candidate in types_to_try:
        t0 = time.time()
        try:
            s = socket.create_connection((ip, int(port)), timeout=2.5)
            s.settimeout(2.5)
            if candidate.startswith('SOCKS'):
                # SOCKS5 Handshake greeting
                s.sendall(b"\x05\x02\x00\x02")
                resp = s.recv(2)
                if len(resp) >= 2 and resp[0] == 5:
                    lat = int((time.time() - t0) * 1000)
                    detected_type = 'SOCKS5'
                    is_online = True
                    s.close()
                    break
            else:
                # HTTP Proxy CONNECT probe
                s.sendall(b"CONNECT www.google.com:443 HTTP/1.1\r\nHost: www.google.com:443\r\n\r\n")
                resp = s.recv(16)
                if resp.startswith(b"HTTP/"):
                    lat = int((time.time() - t0) * 1000)
                    detected_type = 'HTTP'
                    is_online = True
                    s.close()
                    break
            s.close()
        except Exception:
            pass

    # If handshakes timed out but raw TCP port connects:
    if not is_online:
        t0 = time.time()
        try:
            s = socket.create_connection((ip, int(port)), timeout=2.5)
            s.close()
            lat = int((time.time() - t0) * 1000)
            is_online = True
            port_num = int(port)
            if port_num in [80, 8080, 3128, 8000, 8888, 8081, 8085, 8443]:
                detected_type = 'HTTP'
            elif port_num in [1080, 1081, 9050, 9150, 1085]:
                detected_type = 'SOCKS5'
            else:
                detected_type = current_type
        except Exception as err:
            return {
                "id": px.get('id'),
                "ip": ip,
                "port": port,
                "type": current_type,
                "detectedType": current_type,
                "status": "offline",
                "latency": None,
                "error": str(err)
            }

    geo = resolve_ip_geolocation(ip)
    flag = geo.get('flag') or country_code_to_flag(geo.get('countryCode', ''))
    city = geo.get('city', '')
    country = geo.get('country', geo.get('countryCode', 'Online'))
    loc_display = geo.get('location') or f"{flag} {city + ', ' if city else ''}{country}".strip()

    return {
        "id": px.get('id'),
        "ip": ip,
        "port": port,
        "type": detected_type,
        "detectedType": detected_type,
        "typeChanged": detected_type != current_type,
        "status": "online",
        "latency": lat or 45,
        "location": loc_display,
        "country": country,
        "countryCode": geo.get('countryCode', 'US'),
        "city": city,
        "timezone": geo.get('timezone', 'UTC')
    }

def test_all_proxies_concurrent(proxies_list):
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as executor:
        results = list(executor.map(test_single_proxy, proxies_list))

    # Auto-update saved proxies pool if protocol or location was corrected/updated
    try:
        saved = load_proxies()
        changed = False
        res_map = {f"{r.get('ip')}:{r.get('port')}": r for r in results if r.get('status') == 'online'}
        for sp in saved:
            key = f"{sp.get('ip')}:{sp.get('port')}"
            if key in res_map:
                r = res_map[key]
                if r.get('detectedType') and r['detectedType'] != sp.get('type'):
                    sp['type'] = r['detectedType']
                    changed = True
                if r.get('location'):
                    sp['location'] = r['location']
                    changed = True
                if r.get('latency'):
                    sp['latency'] = r['latency']
                    changed = True
        if changed:
            save_proxies(saved)
    except Exception:
        pass

    return results

def _proxy_health_check_loop():
    while True:
        try:
            proxies = load_proxies()
            for px in proxies:
                px_id = px.get('id')
                ip = px.get('ip', '').strip()
                port = px.get('port', '').strip()
                if not ip or not port:
                    continue

                res = test_single_proxy(px)
                if res.get('status') == 'online':
                    proxy_health_cache[px_id] = {
                        'online': True,
                        'latency': res.get('latency', 50),
                        'lastChecked': int(time.time()),
                        'type': res.get('detectedType', px.get('type', 'SOCKS5')),
                        'location': res.get('location', 'Online'),
                        'countryCode': res.get('countryCode', 'US'),
                        'timezone': res.get('timezone', 'America/New_York')
                    }
                else:
                    proxy_health_cache[px_id] = {
                        'online': False,
                        'latency': -1,
                        'lastChecked': int(time.time()),
                        'type': px.get('type', 'SOCKS5'),
                        'location': 'Offline',
                        'countryCode': 'UNKNOWN',
                        'timezone': 'UTC'
                    }
        except Exception as ex:
            print(f"[Proxy Health Check Loop Error] {ex}", flush=True)

        time.sleep(30)

# Start background health checker thread
health_thread = threading.Thread(target=_proxy_health_check_loop, daemon=True)
health_thread.start()

# ---------------------------------------------------------------------------
# Access control
# The dashboard is served by this same server, so cross-origin (CORS) access is
# never needed. The API exposes proxy logins and session cookies, so by default
# it listens on loopback only and rejects requests whose Host/Origin header does
# not point at this server (blocks DNS-rebinding and cross-site POSTs).
# Set GHOSTCORE_ALLOW_LAN=1 to opt in to listening on all interfaces.
# ---------------------------------------------------------------------------
ALLOW_LAN = os.environ.get('GHOSTCORE_ALLOW_LAN', '').strip() == '1'
BIND_HOST = '0.0.0.0' if ALLOW_LAN else '127.0.0.1'
ALLOWED_HOSTS = {f'localhost:{PORT}', f'127.0.0.1:{PORT}', f'[::1]:{PORT}'}
ALLOWED_ORIGINS = {f'http://{h}' for h in ALLOWED_HOSTS}

# Only the dashboard's own UI files may be fetched as static content.
# Everything else in the project folder (profiles.json, proxies.json*, .git,
# logs, source files, browser_core, ...) is never served.
# Strict policy: only files served by this server may run or load; no inline scripts, no third parties.
SECURITY_HEADERS = (
    ('Content-Security-Policy',
     "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
     "img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; "
     "form-action 'self'; frame-ancestors 'none'"),
    ('Referrer-Policy', 'no-referrer'),
    ('X-Frame-Options', 'DENY'),
    ('Cross-Origin-Opener-Policy', 'same-origin'),
    ('Cross-Origin-Resource-Policy', 'same-origin'),
    ('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), usb=(), serial=(), hid=(), bluetooth=(), payment=(), clipboard-read=()'),
)

MAX_BODY_BYTES = 32 * 1024 * 1024   # largest accepted POST body (cookie imports can be big)
GEO_LOOKUP_ENABLED = os.environ.get('GHOSTCORE_GEO_LOOKUP', '1').strip() != '0'

# ---------------------------------------------------------------------------
# Access token. The dashboard and the API only answer callers that present it, so another program on this PC
# (or another user of a shared machine) cannot launch profiles or read cookies just because it can reach 127.0.0.1.
# It is created once, kept in ghostcore.token next to server.py, and handed to the dashboard through the link
# GhostCore opens at start-up (?gc_token=...), which is exchanged for an HttpOnly cookie.
# Scripts can send it as the X-GhostCore-Token header. GHOSTCORE_API_TOKEN overrides the stored value.
# ---------------------------------------------------------------------------
TOKEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ghostcore.token')
SESSION_COOKIE = 'gc_session'


def load_or_create_api_token():
    env = os.environ.get('GHOSTCORE_API_TOKEN', '').strip()
    if len(env) >= 16 and re.fullmatch(r'[A-Za-z0-9._~-]+', env):
        return env
    try:
        with open(TOKEN_FILE, 'r', encoding='utf-8') as f:
            stored = f.read().strip()
        if len(stored) >= 32 and re.fullmatch(r'[A-Za-z0-9_-]+', stored):
            return stored
    except OSError:
        pass
    fresh = secrets.token_urlsafe(32)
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

_PROFILE_ID_RE = re.compile(r'^[A-Za-z0-9._-]{1,64}$')


def is_valid_profile_id(profile_id):
    """Profile ids end up in folder names, so only plain characters are allowed."""
    return (isinstance(profile_id, str) and bool(_PROFILE_ID_RE.match(profile_id))
            and profile_id not in ('.', '..') and '..' not in profile_id)


def _bat_safe(value, default=''):
    """Strip characters that cmd.exe would treat as syntax from text placed in a .bat file."""
    text = '' if value is None else str(value)
    text = re.sub(r'[\x00-\x1f"&|<>^%`]', '', text).strip()
    return text or default


def _bat_safe_url(value):
    """Only http(s) or about:blank; the result is placed inside double quotes in the .bat."""
    url = re.sub(r'[\x00-\x1f"]', '', '' if value is None else str(value)).strip()
    if not re.match(r'^(https?://|about:blank$)', url, re.I):
        return 'about:blank'
    return url.replace('%', '%%')   # '%' is special inside batch files


def _run_quiet(args, timeout=5):
    """Run a command without a shell (no quoting/injection issues)."""
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


STATIC_FILES = {'/', '/index.html', '/index.css', '/app.js', '/boot.js', '/matrix_bg.js', '/rabbit.js', '/favicon.ico'}
STATIC_PREFIXES = ('/assets/', '/src/data/')


class GhostCoreRequestHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
        self.send_header('Pragma', 'no-cache')
        self.send_header('Expires', '0')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        super().end_headers()

    def log_message(self, format, *args):
        text = (format % args) if args else str(format)
        text = re.sub(r'gc_token=[^&\s"]+', 'gc_token=***', text)
        sys.stderr.write("%s - - [%s] %s\n" % (self.address_string(), self.log_date_time_string(), text))

    def _token_ok(self):
        if _token_matches(self.headers.get('X-GhostCore-Token')):
            return True
        for part in (self.headers.get('Cookie') or '').split(';'):
            name, _, value = part.strip().partition('=')
            if name == SESSION_COOKIE and _token_matches(value):
                return True
        return False

    def _send_locked_page(self):
        body = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>GhostCore is locked</title>'
                '<style>body{font:16px/1.55 system-ui,sans-serif;background:#0b0f14;color:#e6edf3;display:grid;'
                'place-items:center;min-height:100vh;margin:0}main{max-width:36rem;padding:2rem}'
                'code{background:#1c2430;padding:.1rem .4rem;border-radius:4px}</style></head><body><main>'
                '<h1>GhostCore is locked</h1>'
                '<p>This page needs the access link GhostCore opens when it starts. Start it with <code>start.bat</code> '
                '(or <code>python server.py</code>) and the dashboard opens by itself.</p>'
                f'<p>If you closed that tab, open <code>http://localhost:{PORT}/?gc_token=</code> followed by the text in '
                '<code>ghostcore.token</code> next to <code>server.py</code>.</p></main></body></html>').encode('utf-8')
        self.send_response(401)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def _check_access(self):
        """Token check. The dashboard link carries ?gc_token=..., which is swapped for a cookie and removed from the URL."""
        parsed = urlparse(self.path)
        path = parsed.path
        if path == '/favicon.ico':
            return True
        if path in ('/', '/index.html'):
            offered = (parse_qs(parsed.query).get('gc_token') or [''])[0]
            if _token_matches(offered):
                self.send_response(302)
                self.send_header('Set-Cookie', f'{SESSION_COOKIE}={API_TOKEN}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000')
                self.send_header('Location', '/')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return False
            if not self._token_ok():
                self._send_locked_page()
                return False
            return True
        if not self._token_ok():
            body = b'{"error": "unauthorized", "hint": "open GhostCore from the link it prints at start-up"}'
            self.send_response(401)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)
            return False
        return True

    def _guard(self):
        """Reject requests aimed at a different host, sent from another origin,
        or labelled cross-site by the browser itself (Fetch Metadata); then require the access token."""
        if not ALLOW_LAN:
            host = (self.headers.get('Host') or '').strip().lower()
            origin = (self.headers.get('Origin') or '').strip().lower()
            if (host and host not in ALLOWED_HOSTS) or (origin and origin not in ALLOWED_ORIGINS):
                logger.warning(f"[Security] Blocked {self.command} {self.path} (Host={host!r}, Origin={origin!r})")
                self.send_error(403, "Forbidden")
                return False
        # Browsers set Sec-Fetch-Site on every request and pages cannot forge it.
        # Scripts/curl send nothing and keep working.
        if urlparse(self.path).path.startswith('/api/'):
            site = (self.headers.get('Sec-Fetch-Site') or '').strip().lower()
            if site and site not in ('same-origin', 'none'):
                logger.warning(f"[Security] Blocked {self.command} {self.path} (Sec-Fetch-Site={site!r})")
                self.send_error(403, "Forbidden")
                return False
        return self._check_access()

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

    def do_GET(self):
        if not self._guard():
            return
        parsed = urlparse(self.path)

        if parsed.path == '/api/version':
            try:
                import stealth_engine
                major_v, full_v = stealth_engine.get_installed_chromium_version()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"major": major_v, "full": full_v}).encode('utf-8'))
            except Exception as e:
                self.send_response(500)
                self.end_headers()
            return
            
        if parsed.path == '/api/host':
            try:
                wait = min(20.0, max(0.0, float((urllib.parse.parse_qs(parsed.query).get('wait') or ['0'])[0])))
            except ValueError:
                wait = 0.0
            host = _host(wait=wait)
            body = json.dumps({"host": host, "pending": bool(host_info.pending())}).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == '/api/profiles':
            profiles = load_profiles()
            # Clean up dead processes using socket check
            for pid, info in list(running_processes.items()):
                if _process_entry_dead(info):
                    _forget_process(pid)

            for p in profiles:
                pid = p.get('id')
                if pid in running_processes:
                    p['status'] = 'running'
                    p['pid'] = f"Port {running_processes[pid].get('port', '')}"
                else:
                    p['status'] = 'stopped'
            
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({
                "profiles": profiles,
                "chromePath": CHROME_EXEC,
                "profilesDir": PROFILES_BASE_DIR,
                "chromeAvailable": CHROME_EXEC is not None
            }).encode('utf-8'))
            return

        elif parsed.path == '/api/profile/prepare-cli':
            from urllib.parse import parse_qs
            qs = parse_qs(parsed.query)
            prof_id = qs.get('id', [''])[0]
            profiles = load_profiles()
            prof = next((p for p in profiles if p.get('id') == prof_id), None)
            if prof:
                safe_name = "".join(c if c.isalnum() else "_" for c in prof.get('name', 'profile')).lower()
                user_data_dir = os.path.join(PROFILES_BASE_DIR, f"{prof_id}_{safe_name}")
                os.makedirs(user_data_dir, exist_ok=True)
                
                px_cfg = prof.get('proxy', {})
                px_locale = px_cfg.get('locale') or prof.get('locale', '')
                px_accept_lang = px_cfg.get('acceptLanguage') or prof.get('acceptLanguage', '')
                px_webrtc = profile_rules.webrtc_mode(px_cfg.get('webrtc'))
                px_tz = px_cfg.get('timezone', '')

                from stealth_engine import prepare_profile_extension
                ext_dir = prepare_profile_extension(
                    profile_id=prof_id,
                    user_data_dir=user_data_dir,
                    webgl_vendor=prof.get('hardware', {}).get('webGlVendor', 'Google Inc. (NVIDIA)'),
                    webgl_renderer=prof.get('hardware', {}).get('webGlRenderer', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4090 (0x00002684) Direct3D11 vs_5_0 ps_5_0, D3D11)'),
                    cpu_cores=prof.get('hardware', {}).get('cpuCores', 8),
                    memory_gb=prof.get('hardware', {}).get('memoryGb', 16),
                    beyond_pc=prof.get('hardware', {}).get('beyondPc') is True,
                    timezone_id=px_tz,
                    width=prof.get('resolution', {}).get('width', 1920),
                    height=prof.get('resolution', {}).get('height', 1080),
                    useragent=prof.get('useragent', ''),
                    fingerprint_seed=prof.get('fingerprintSeed') or prof.get('canvasSeed') or prof_id,
                    locale=px_locale,
                    accept_language=px_accept_lang,
                    webrtc=px_webrtc,
                    os_name=prof.get('os')
                )

                has_proxy = px_cfg.get('enabled') and px_cfg.get('ip')
                px_flag = '--no-proxy-server'
                if has_proxy:
                    ptype = (px_cfg.get('type') or 'http').lower()
                    px_ip = px_cfg.get('ip')
                    px_port = px_cfg.get('port')
                    ptype = _bat_safe(ptype, 'http')
                    px_ip = _bat_safe(px_ip)
                    px_port = _bat_safe(px_port)
                    px_flag = f'--proxy-server="{ptype}://{px_ip}:{px_port}"'
                rtc_flags = ' '.join(profile_rules.webrtc_args(px_webrtc, bool(has_proxy)))
                if rtc_flags:
                    px_flag += ' ' + rtc_flags

                bat_path = os.path.join(user_data_dir, "launch.bat")
                w_val = prof.get("resolution", {}).get("width", 1920)
                h_val = prof.get("resolution", {}).get("height", 1080)
                ua_val = _bat_safe(prof.get("useragent", ""))
                w_val = _bat_safe(w_val, '1920')
                h_val = _bat_safe(h_val, '1080')

                from stealth_engine import resolve_and_unpack_extension, ENGINE_FEATURES_ARG as stealth_engine_features
                custom_exts = prof.get("customExtensions") or []
                valid_custom_exts = []
                for e in custom_exts:
                    resolved = resolve_and_unpack_extension(e, user_data_dir)
                    if resolved and resolved not in valid_custom_exts:
                        valid_custom_exts.append(resolved)
                all_exts = [ext_dir] + valid_custom_exts
                ext_list_str = ','.join(all_exts)

                tz_env_line = f"set TZ={_bat_safe(px_tz)}\r\n" if _bat_safe(px_tz) else ""
                lang_flag = f'--lang={_bat_safe(px_locale)} ' if _bat_safe(px_locale) else ""
                target_start_url = _bat_safe_url(prof.get("startUrl") or "about:blank")

                cdp_origins = _bat_safe(os.environ.get('GHOSTCORE_CDP_ORIGINS')) or 'http://127.0.0.1:9222,http://localhost:9222'
                safe_title = _bat_safe(prof.get("name"), 'profile')
                bat_content = f'@echo off\r\ntitle GhostCore - {safe_title}\r\necho Starting GhostCore Profile: {safe_title}...\r\n{tz_env_line}start "" "{CHROME_EXEC}" --user-data-dir="{user_data_dir}" --remote-debugging-port=9222 --remote-allow-origins={cdp_origins} --load-extension="{ext_list_str}" --extension-mime-request-handling=always-prompt-for-install {stealth_engine_features} --enable-extensions --silent-debugger-extension-api --window-size={w_val},{h_val} --user-agent="{ua_val}" {lang_flag}{px_flag} --no-first-run --no-default-browser-check "{target_start_url}"\r\n'
                try:
                    with open(bat_path, 'w', encoding='utf-8') as bf:
                        bf.write(bat_content)
                except Exception:
                    pass

                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({
                    "success": True,
                    "userDataDir": user_data_dir,
                    "extensionDir": ext_dir,
                    "chromePath": CHROME_EXEC,
                    "launcherPath": bat_path
                }).encode('utf-8'))
                return
            else:
                self.send_response(404)
                self.end_headers()
                return

        elif parsed.path == '/api/profile/download-launcher':
            from urllib.parse import parse_qs
            qs = parse_qs(parsed.query)
            prof_id = qs.get('id', [''])[0]
            profiles = load_profiles()
            prof = next((p for p in profiles if p.get('id') == prof_id), None)
            if prof:
                safe_name = "".join(c if c.isalnum() else "_" for c in prof.get('name', 'profile')).lower()
                user_data_dir = os.path.join(PROFILES_BASE_DIR, f"{prof_id}_{safe_name}")
                bat_path = os.path.join(user_data_dir, "launch.bat")
                if os.path.exists(bat_path):
                    with open(bat_path, 'r', encoding='utf-8') as bf:
                        bat_content = bf.read()
                    if '--extensions-on-chrome-urls' in bat_content or '--disable-popup-blocking' in bat_content:
                        bat_content = bat_content.replace('--extensions-on-chrome-urls', '').replace('--disable-popup-blocking', '')
                        try:
                            with open(bat_path, 'w', encoding='utf-8') as bf:
                                bf.write(bat_content)
                        except Exception:
                            pass
                else:
                    target_start_url = _bat_safe_url(prof.get("startUrl") or "about:blank")
                    bat_content = f'@echo off\r\ntitle GhostCore - {_bat_safe(prof.get("name"), "profile")}\r\necho Starting GhostCore Profile...\r\nstart "" "{CHROME_EXEC}" --user-data-dir="{user_data_dir}" --no-first-run "{target_start_url}"\r\n'

                self.send_response(200)
                self.send_header('Content-Type', 'application/x-bat')
                self.send_header('Content-Disposition', f'attachment; filename="launch_{safe_name}.bat"')
                self.end_headers()
                self.wfile.write(bat_content.encode('utf-8'))
                return
            else:
                self.send_response(404)
                self.end_headers()
                return

        elif parsed.path == '/api/profile/resolve-proxy-geo':
            from urllib.parse import parse_qs
            qs = parse_qs(parsed.query)
            ip = qs.get('ip', [''])[0].strip()
            geo = resolve_ip_geolocation(ip)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(geo).encode('utf-8'))
            return

        elif parsed.path == '/api/proxies':
            proxies = load_proxies()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"proxies": proxies}).encode('utf-8'))
            return

        elif parsed.path == '/api/proxies/health':
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"health": proxy_health_cache}).encode('utf-8'))
            return

        elif parsed.path == '/api/profiles/diagnostics':
            # Is the extension that answers the local proxy bridge's login alive?  (No credentials are included.)
            out = {}
            for pid, info in list(running_processes.items()):
                if not isinstance(info, dict) or _process_entry_dead(info):
                    continue
                bridge, diag, hint = info.get('bridge'), None, ''
                try:
                    diag = bridge.diagnostics() if bridge is not None and hasattr(bridge, 'diagnostics') else None
                except Exception:
                    diag = None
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
                out[pid] = {"port": info.get('port'), "bridge": diag, "hint": hint}
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"profiles": out}).encode('utf-8'))
            return

        elif parsed.path == '/api/profiles/active':
            active_map = {}
            for pid, info in list(running_processes.items()):
                if _process_entry_dead(info):
                    _forget_process(pid)
                    continue
                cdp_port = info.get('port') if isinstance(info, dict) else None
                active_map[pid] = f"Port {cdp_port}" if cdp_port else "Active"
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"activePids": active_map}).encode('utf-8'))
            return

        elif parsed.path == '/api/profiles/cookies/export':
            from urllib.parse import parse_qs
            qs = parse_qs(parsed.query)
            profile_id = qs.get('id', [''])[0]
            prof_name = ""
            for p in load_profiles():
                if p.get('id') == profile_id:
                    prof_name = p.get('name', '')
                    break
            try:
                cookies = export_profile_cookies(profile_id)
                result = {"success": True, "cookies": cookies, "profileName": prof_name, "profileId": profile_id}
            except (cookie_ops.CookieError, cdp_client.CdpError) as e:
                result = {"success": False, "error": str(e), "cookies": [], "profileName": prof_name, "profileId": profile_id}
            except Exception as e:
                logger.warning(f"[Cookies] export failed: {e}")
                result = {"success": False, "error": f"Export failed: {e}", "cookies": [], "profileName": prof_name, "profileId": profile_id}
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(result).encode('utf-8'))
            return

        elif parsed.path == '/api/system/chromium-versions':
            from urllib.parse import parse_qs
            from setup_portable_chromium import (
                fetch_latest_releases,
                get_all_available_series,
                fetch_series_releases,
                fetch_specific_version,
                search_all_specific_versions
            )
            query_params = parse_qs(parsed.query)
            if 'query' in query_params:
                spec_ver = query_params['query'][0]
                versions = search_all_specific_versions(spec_ver)
            elif 'series' in query_params:
                series_num = query_params['series'][0]
                versions = fetch_series_releases(series_num)
            else:
                versions = fetch_latest_releases(3)

            series_list = get_all_available_series()
            current_chrome = get_chrome_executable()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({
                "versions": versions,
                "availableSeries": series_list,
                "chromeAvailable": current_chrome is not None,
                "chromePath": current_chrome,
                "installState": chromium_install_state
            }).encode('utf-8'))
            return

        elif parsed.path == '/api/system/chromium-status':
            current_chrome = get_chrome_executable()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({
                "chromeAvailable": current_chrome is not None,
                "chromePath": current_chrome,
                "installState": chromium_install_state
            }).encode('utf-8'))
            return

        if not self._static_allowed(self.path):
            self.send_error(404, "Not found")
            return
        return super().do_GET()

    def do_POST(self):
        if not self._guard():
            return
        parsed = urlparse(self.path)
        try:
            content_length = int(self.headers.get('Content-Length', 0) or 0)
        except ValueError:
            self.send_error(400, "Bad Content-Length")
            return
        if content_length < 0:
            self.send_error(400, "Bad Content-Length")
            return
        if content_length > MAX_BODY_BYTES:
            logger.warning(f"[Security] Rejected oversized POST ({content_length} bytes) to {self.path}")
            self.send_error(413, "Payload too large")
            return
        body_data = self.rfile.read(content_length) if content_length > 0 else b'{}'
        
        try:
            payload = json.loads(body_data.decode('utf-8'))
        except Exception:
            payload = {}

        if parsed.path == '/api/host/refresh':
            host = host_info.refresh(CHROME_EXEC)
            body = json.dumps({"host": host, "pending": False}).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == '/api/profiles/save':
            profiles = payload.get('profiles', [])
            if not isinstance(profiles, list) or any(
                    not isinstance(p, dict) or not is_valid_profile_id(p.get('id')) for p in profiles):
                self.send_response(400)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": "Invalid profile id (use letters, digits, '.', '_' or '-')."}).encode('utf-8'))
                return
            try:
                save_profiles(profiles)
            except OSError as e:
                self.send_response(500)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": f"Profiles could not be saved: {e}"}).encode('utf-8'))
                return
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": True, "profiles": profiles}).encode('utf-8'))
            return

        elif parsed.path == '/api/system/install-chromium':
            selected_ver = payload.get('version')
            selected_url = payload.get('url')

            if chromium_install_state.get('status') in ('downloading', 'extracting', 'starting'):
                self.send_response(409)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"error": "Chromium installation already in progress."}).encode('utf-8'))
                return

            def run_installer():
                global chromium_install_state, CHROME_EXEC
                from setup_portable_chromium import download_and_setup_portable_chromium
                def cb(info):
                    chromium_install_state.update(info)
                try:
                    chromium_install_state = {"status": "starting", "percent": 0, "mb_done": 0, "mb_total": 0, "label": "", "error": None}
                    download_and_setup_portable_chromium(force_interactive=False, chosen_version=selected_ver, progress_callback=cb)
                    CHROME_EXEC = get_chrome_executable()
                    try:
                        import stealth_engine
                        stealth_engine.CHROME_EXEC = CHROME_EXEC
                    except Exception:
                        pass
                    host_info.invalidate()                 # a new browser: read this PC again
                    host_info.start_background(CHROME_EXEC)
                except Exception as ex:
                    chromium_install_state = {"status": "error", "error": str(ex), "percent": 0}

            t = threading.Thread(target=run_installer, daemon=True)
            t.start()

            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": True, "message": "Chromium download started"}).encode('utf-8'))
            return

        elif parsed.path == '/api/proxy/test':
            res = test_single_proxy(payload)
            if res.get('status') == 'online':
                # Update saved proxies if exists
                try:
                    proxies = load_proxies()
                    updated = False
                    for px in proxies:
                        if px.get('ip') == payload.get('ip') and str(px.get('port')) == str(payload.get('port')):
                            if res.get('detectedType') and px.get('type') != res.get('detectedType'):
                                px['type'] = res.get('detectedType')
                                updated = True
                            if res.get('location'):
                                px['location'] = res.get('location')
                                updated = True
                            if res.get('latency'):
                                px['latency'] = res.get('latency')
                                updated = True
                            if res.get('countryCode'):
                                px['countryCode'] = res.get('countryCode')
                                updated = True
                            if res.get('city'):
                                px['city'] = res.get('city')
                                updated = True
                            if res.get('country'):
                                px['country'] = res.get('country')
                                updated = True
                            if res.get('timezone'):
                                px['timezone'] = res.get('timezone')
                                updated = True
                    if updated:
                        save_proxies(proxies)
                except Exception:
                    pass
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({
                    "success": True,
                    "latency": res.get('latency'),
                    "ip": res.get('ip'),
                    "port": res.get('port'),
                    "type": res.get('type'),
                    "detectedType": res.get('detectedType'),
                    "typeChanged": res.get('typeChanged', False),
                    "location": res.get('location', 'Online'),
                    "country": res.get('country', ''),
                    "countryCode": res.get('countryCode', 'US'),
                    "city": res.get('city', ''),
                    "timezone": res.get('timezone', 'UTC')
                }).encode('utf-8'))
                return
            else:
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({
                    "success": False,
                    "error": res.get('error', 'Connection failed')
                }).encode('utf-8'))
                return

        elif parsed.path == '/api/profiles/cookies/import':
            profile_id = payload.get('id')
            raw_cookies = payload.get('cookies')
            try:
                result = import_profile_cookies(profile_id, raw_cookies)
                out = {"success": True, "count": result['count'], "failed": result['failed'], "errors": result['errors'],
                       "persistedSession": result['persistedSession'], "total": result['total']}
            except (cookie_ops.CookieError, cdp_client.CdpError) as e:
                out = {"success": False, "error": str(e)}
            except Exception as e:
                logger.warning(f"[Cookies] import failed: {e}")
                out = {"success": False, "error": f"Import failed: {e}"}
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(out).encode('utf-8'))
            return

        elif parsed.path == '/api/profiles/cookies/clear':
            profile_id = payload.get('id')
            success, err = clear_profile_cookies(profile_id)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            if success:
                self.wfile.write(json.dumps({"success": True}).encode('utf-8'))
            else:
                self.wfile.write(json.dumps({"success": False, "error": err}).encode('utf-8'))
            return

        elif parsed.path == '/api/proxies/test-all':
            proxies_list = payload.get('proxies', [])
            results = test_all_proxies_concurrent(proxies_list)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": True, "results": results}).encode('utf-8'))
            return

        elif parsed.path == '/api/profiles/launch':
            profile_id = payload.get('id')
            profiles = load_profiles()
            profile = next((p for p in profiles if p['id'] == profile_id), None)

            if not profile:
                logger.error(f"Launch requested for non-existent profile ID: {profile_id}")
                self.send_response(404)
                self.end_headers()
                return

            CHROME_EXEC = get_chrome_executable()
            if not CHROME_EXEC:
                logger.error("Google Chrome or Chromium executable not found on system!")
                self.send_response(500)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({
                    "error": "Chromium browser core is not installed. Please install one of the latest 3 versions.",
                    "notInstalled": True
                }).encode('utf-8'))
                return

            _repair_profiles([profile], _host(wait=15.0))        # the first read of this PC may still be running: wait for it
            valid, err_msg = validate_launch_inputs(profile)
            if not valid:
                logger.warning(f"Validation error launching profile '{profile_id}': {err_msg}")
                self.send_response(400)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": err_msg}).encode('utf-8'))
                return

            logger.info(f"Launching Chrome Profile: '{profile.get('name')}' (id={profile_id})...")

            existing = running_processes.get(profile_id)
            if existing and existing.get('port') and cdp_client.browser_version_info(existing['port'], 1.0):
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({
                    "success": True, "alreadyRunning": True,
                    "pid": f"Port {existing['port']}", "port": existing['port'],
                    "wsEndpoint": f"http://127.0.0.1:{existing['port']}",
                    "userDataDir": existing.get('user_data_dir')
                }).encode('utf-8'))
                return

            import stealth_engine as _se
            user_data_dir = _se.resolve_user_data_dir(PROFILES_BASE_DIR, profile_id, profile.get('name'))
            os.makedirs(user_data_dir, exist_ok=True)

            for s_file in ['SingletonLock', 'SingletonCookie', 'SingletonSocket']:
                s_path = os.path.join(user_data_dir, s_file)
                if os.path.exists(s_path) or os.path.islink(s_path):
                    try:
                        os.remove(s_path)
                    except Exception:
                        pass

            cdp_port = get_free_cdp_port()

            res = profile.get('resolution', {})
            width = int(res.get('width', 1920))
            height = int(res.get('height', 1080))
            useragent = profile.get('useragent', '')
            proxy = profile.get('proxy', {})

            hardware = profile.get('hardware', {})
            cpu_cores = int(hardware.get('cpuCores', 8))
            memory_gb = int(hardware.get('memoryGb', 16))
            beyond_pc = hardware.get('beyondPc') is True
            if beyond_pc:
                for _code, _text in profile_rules.host_differences(profile, _host()):
                    logger.warning(f"Profile '{profile.get('name')}' is set to claim more than this PC has: {_text}")
            webgl_vendor = hardware.get('webGlVendor', 'Google Inc. (NVIDIA)')
            webgl_renderer = hardware.get('webGlRenderer', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3080 (0x00002206) Direct3D11 vs_5_0 ps_5_0, D3D11)')

            proxy_str = ""
            geo_pending = False
            proxy_user = proxy.get('username', '')
            proxy_pass = proxy.get('password', '')
            if secure_store.is_protected(proxy_pass):
                # Sealed with DPAPI but not readable here (another Windows user, or DPAPI is not working in this process):
                # sending the sealed text to the proxy as a password can only fail, so say so and use an empty one.
                logger.warning(f"[Secrets] The saved proxy password of '{profile.get('name')}' is encrypted and cannot be decrypted in this "
                               "session, so it was NOT used. Start GhostCore as the same Windows user that saved it, or enter the "
                               "password again in the profile.")
                proxy_pass = ''
                proxy = dict(proxy, password='')
            proxy_tz = ""
            proxy_locale = proxy.get('locale', '') or profile.get('locale', '')
            proxy_accept_lang = proxy.get('acceptLanguage', '') or profile.get('acceptLanguage', '')
            webrtc_mode = profile_rules.webrtc_mode(proxy.get('webrtc'))

            if proxy.get('enabled') and proxy.get('ip') and proxy.get('port'):
                ip = proxy.get('ip', '').strip()
                port_num = proxy.get('port', '').strip()
                ptype = proxy.get('type', 'socks5').lower()
                proxy_str = f"{ptype}://{ip}:{port_num}"
                geo_pending = True      # the lookup goes through the proxy, which takes a moment: done in the background launch
            else:
                # Direct network: do NOT override timezone — preserve native system timezone
                proxy_tz = ""
                # A typed language list without a locale left Intl and Date in the PC's own language while the page said another one.
                typed_locale = locale_for_languages(clean_accept_language(proxy_accept_lang))
                if not proxy_locale and typed_locale and typed_locale.lower() != 'en-us':
                    proxy_locale = typed_locale

            from stealth_engine import launch_stealth_profile

            def _launch_wrapper():
                try:
                    with profile_lock(profile_id):
                        launch_tz, launch_locale, launch_accept = proxy_tz, proxy_locale, proxy_accept_lang
                        if geo_pending:
                            launch_tz, launch_locale, launch_accept, geo_source = geo_for_launch(proxy, proxy_locale, proxy_accept_lang)
                            logger.info(f"Profile '{profile.get('name')}': time zone / language from the proxy's "
                                        f"{'exit address' if geo_source == 'exit' else 'entry address (exit lookup unavailable)'} -> {launch_tz}, {launch_locale}")
                        launch_geo = geolocation_for_launch(proxy, exit_known=not geo_pending or geo_source == 'exit')
                        launch_url = profile.get('startUrl') or "about:blank"
                        real_pid, port_used, active_bridge = launch_stealth_profile(
                            profile_id, profile['name'], width, height, useragent,
                            proxy_str, cdp_port, launch_url,
                            webgl_vendor, webgl_renderer, cpu_cores, memory_gb,
                            proxy_user, proxy_pass, launch_tz,
                            custom_extensions=profile.get('customExtensions') or [],
                            fingerprint_seed=profile.get('fingerprintSeed') or profile.get('canvasSeed') or profile_id,
                            locale=launch_locale,
                            accept_language=launch_accept,
                            webrtc=webrtc_mode,
                            os_name=profile.get('os'),
                            beyond_pc=beyond_pc,
                            geolocation=launch_geo
                        )
                        running_processes[profile_id] = {
                            "pid": real_pid,
                            "port": port_used,
                            "bridge": active_bridge,
                            "user_data_dir": user_data_dir,
                            "name": profile.get('name'),
                            "started_at": time.time()
                        }
                        cdp_client.write_runtime_marker(user_data_dir, port_used, real_pid)
                    logger.info(f"Profile '{profile.get('name')}' launched successfully (PID={real_pid}, CDP Port={port_used}).")
                except Exception as ex:
                    logger.error(f"[LAUNCH ERROR] {ex}")
                finally:
                    with _profile_locks_guard:
                        _launching.discard(profile_id)

            with _profile_locks_guard:
                if profile_id in _launching:
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": True, "alreadyLaunching": True, "port": cdp_port,
                                                 "pid": f"Port {cdp_port}", "userDataDir": user_data_dir}).encode('utf-8'))
                    return
                _launching.add(profile_id)
            try:
                t = threading.Thread(target=_launch_wrapper)
                t.daemon = True
                t.start()
            except Exception:
                with _profile_locks_guard:
                    _launching.discard(profile_id)
                raise

            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({
                "success": True,
                "pid": f"Port {cdp_port}",
                "port": cdp_port,
                "wsEndpoint": f"http://127.0.0.1:{cdp_port}",
                "userDataDir": user_data_dir,
                "command": f"python stealth_engine.py ({profile_id})"
            }).encode('utf-8'))
            return

        elif parsed.path == '/api/profiles/stop':
            profile_id = payload.get('id')
            if not is_valid_profile_id(profile_id):
                self.send_response(400)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": "Invalid profile id."}).encode('utf-8'))
                return
            outcome = stop_profile(profile_id)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": True, "outcome": outcome}).encode('utf-8'))
            return

        elif parsed.path == '/api/proxies/save':
            proxies = payload.get('proxies', [])
            save_proxies(proxies)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": True}).encode('utf-8'))
            return

        self.send_response(404)
        self.end_headers()

def _kill_listener_on_port(port):
    """Last resort when a browser ignores Browser.close and its PID is unknown (Windows): end whatever listens on its debugging port."""
    try:
        result = subprocess.run(['netstat', '-ano'], capture_output=True, text=True, timeout=3)
        my_pid = os.getpid()
        for line in result.stdout.strip().splitlines():
            parts = line.strip().split()
            if len(parts) >= 5 and 'LISTENING' in parts and parts[1].rsplit(':', 1)[-1] == str(port):
                pid_str = parts[-1]
                if pid_str.isdigit() and int(pid_str) > 0 and int(pid_str) != my_pid:
                    cdp_client.kill_process_tree(int(pid_str))
    except Exception as net_err:
        logger.warning(f"[Stop] Error freeing CDP port {port}: {net_err}")


def stop_profile(profile_id):
    """Close a profile's browser. Asks it to shut down itself first (so cookies and sessions are flushed to disk),
    waits up to 10 s, and only then force-ends the process. Returns 'graceful', 'forced' or 'not-running'."""
    with profile_lock(profile_id):
        info = running_processes.get(profile_id) or {}
        user_data_dir = info.get('user_data_dir') or get_profile_user_data_dir(profile_id)
        port = info.get('port')
        pid = info.get('pid') if isinstance(info.get('pid'), int) else None
        bridge = info.get('bridge')

        if not port and user_data_dir:
            found = cdp_client.find_running_browser(user_data_dir)
            if found:
                port = found['port']
                pid = found['pid'] if isinstance(found.get('pid'), int) else pid

        answering = bool(port and cdp_client.browser_version_info(port, 1.0))
        if answering and pid is None:
            pid = cdp_client.browser_pid(port)

        try:
            import stealth_engine
            stealth_engine.stop_supervisor(port)       # no reconnect attempts while the browser shuts down
        except Exception:
            pass

        outcome = 'not-running'
        if answering:
            if cdp_client.close_browser(port, pid, timeout=10.0, log=logger.info):
                outcome = 'graceful'
                logger.info(f"[Stop] '{profile_id}' closed itself cleanly.")
            else:
                outcome = 'forced'
        elif pid and cdp_client.pid_alive(pid):
            outcome = 'forced'

        if outcome == 'forced':
            logger.warning(f"[Stop] '{profile_id}' did not close in time; ending the process.")
            if pid:
                cdp_client.kill_process_tree(pid)
            if port and cdp_client.browser_version_info(port, 0.5):
                _kill_listener_on_port(port)

        if bridge:
            try:
                bridge.stop()
            except Exception as b_err:
                logger.warning(f"[Stop] Error closing Proxy Bridge: {b_err}")

        running_processes.pop(profile_id, None)

        if user_data_dir and os.path.isdir(user_data_dir):
            if outcome == 'forced':
                time.sleep(0.3)
            for leftover in ('SingletonLock', 'SingletonCookie', 'SingletonSocket'):
                lf_path = os.path.join(user_data_dir, leftover)
                try:
                    if os.path.exists(lf_path) or os.path.islink(lf_path):
                        os.remove(lf_path)
                except Exception:
                    pass
            if outcome != 'not-running' or not (port and cdp_client.browser_version_info(port, 0.5)):
                cdp_client.remove_devtools_active_port(user_data_dir)
                cdp_client.remove_runtime_marker(user_data_dir)
        return outcome


def reconcile_running_processes():
    """Rebuild running_processes after a GhostCore restart. A profile counts as running when the record in its folder
    (ghostcore_run.json or DevToolsActivePort) names a port whose browser really is the recorded process, so a stale
    file or a reused port is never mistaken for it. Works on Windows, which has no SingletonLock."""
    try:
        for p in load_profiles():
            prof_id = p.get('id')
            if not is_valid_profile_id(prof_id) or prof_id in running_processes:
                continue
            user_data_dir = get_profile_user_data_dir(prof_id)
            if not user_data_dir or not os.path.isdir(user_data_dir):
                continue
            found = cdp_client.find_running_browser(user_data_dir)
            if not found:
                continue
            port, pid = found['port'], found['pid']
            running_processes[prof_id] = {
                "pid": pid if pid else "Reconciled",
                "port": port,
                "bridge": None,
                "user_data_dir": user_data_dir,
                "name": p.get('name'),
                "started_at": time.time()
            }
            logger.info(f"[Reconcile] Recovered running profile '{p.get('name')}' on CDP port {port} (PID {pid or 'unknown'}).")
            if (p.get('proxy') or {}).get('enabled'):
                logger.warning(f"[Reconcile] '{p.get('name')}' uses a proxy. Its local proxy bridge ended with the previous GhostCore session, "
                               "so stop and launch the profile again to restore proxy routing.")
    except Exception as e:
        logger.warning(f"[Reconcile Warning] Could not reconcile processes: {e}")

def _process_image_name(pid):
    """Lower-cased executable name for a PID on Windows, or '' if unknown."""
    try:
        out = subprocess.run(
            ['tasklist', '/FI', f'PID eq {int(pid)}', '/FO', 'CSV', '/NH'],
            capture_output=True, text=True, timeout=3
        ).stdout.strip()
        if out.startswith('"'):
            return out.split('","')[0].strip('"').lower()
    except Exception:
        pass
    return ''

def clear_port_3000_conflicts():
    """Frees port 3000 if a stale GhostCore (Python) process holds it.
    Any other program is left alone and reported in the log instead."""
    try:
        if sys.platform == 'win32':
            result = subprocess.run(
                ['netstat', '-ano'],
                capture_output=True, text=True, timeout=3
            )
            my_pid = os.getpid()
            for line in result.stdout.strip().split('\n'):
                line = line.strip()
                if 'LISTENING' in line:
                    parts = line.split()
                    if len(parts) >= 5:
                        local_addr = parts[1]
                        # Ensure it specifically binds to our port (not 30000, 13000, etc.)
                        if local_addr.rsplit(':', 1)[-1] == str(PORT):
                            pid_str = parts[-1]
                            if pid_str.isdigit():
                                p_int = int(pid_str)
                                if p_int > 0 and p_int != my_pid:
                                    image = _process_image_name(p_int)
                                    if not (image.startswith('python') or image == 'py.exe'):
                                        logger.warning(f"[Conflict] Port {PORT} is in use by '{image or 'unknown process'}' (PID {p_int}); not terminating it. Close that program or change PORT.")
                                        continue
                                    logger.info(f"[Conflict] Terminating stale Python process PID {p_int} on port {PORT}...")
                                    subprocess.run(['taskkill', '/F', '/PID', str(p_int), '/T'], capture_output=True)
                                    time.sleep(0.5)
    except Exception as e:
        logger.warning(f"[Conflict Warning] Could not clear port 3000 conflicts: {e}")

GhostCoreRequestHandler = GhostCoreRequestHandler

if __name__ == '__main__':
    _dpapi_ok = secure_store.is_available()
    if not _dpapi_ok and sys.platform == 'win32':
        time.sleep(secure_store._RETRY_AFTER + 0.2)        # one bad moment at start-up must not switch encryption off
        _dpapi_ok = secure_store.is_available()
    for _secret_file in (PROFILES_FILE, PROXIES_FILE, PROFILES_FILE + '.bak', PROXIES_FILE + '.bak'):
        if secure_store.migrate_file(_secret_file, logger) == 'failed':
            logger.warning(f"[Secrets] Could not seal {os.path.basename(_secret_file)}; it was left unchanged.")
    if secure_store.is_available():
        logger.info('[Secrets] Stored proxy passwords are encrypted with Windows DPAPI (tied to this Windows user).')
    else:
        logger.warning('[Secrets] Encryption at rest is unavailable on this system (' + (secure_store.last_error() or 'reason unknown') +
                       '); proxy passwords are stored as plain text. Keep profiles.json/proxies.json private.')
    clear_port_3000_conflicts()
    reconcile_running_processes()
    host_info.start_background(CHROME_EXEC)        # reads this PC through the real browser once (about 3 s); profiles are limited to it
    logger.info(f"[GhostCore Engine] Starting server on http://localhost:{PORT} (listening on {BIND_HOST}{' - LAN access enabled' if ALLOW_LAN else ', loopback only'})")
    logger.info(f"[GhostCore Engine] Detected Chrome Executable: {CHROME_EXEC}")
    logger.info(f"[GhostCore Engine] Profiles Storage Directory: {PROFILES_BASE_DIR}")
    try:
        try:
            server = ThreadingHTTPServer((BIND_HOST, PORT), GhostCoreRequestHandler)
        except OSError:
            logger.info("[GhostCore Engine] Port "+str(PORT)+" busy, clearing conflicts and retrying...")
            clear_port_3000_conflicts()
            time.sleep(1.0)
            server = ThreadingHTTPServer((BIND_HOST, PORT), GhostCoreRequestHandler)

        if '--no-browser' not in sys.argv:
            def _auto_open_dashboard():
                time.sleep(0.5)
                import webbrowser
                try:
                    webbrowser.open(f"http://localhost:{PORT}/?gc_token={API_TOKEN}")
                except Exception:
                    pass
            threading.Thread(target=_auto_open_dashboard, daemon=True).start()
        print(f"\n  GhostCore dashboard: http://localhost:{PORT}/?gc_token={API_TOKEN}\n  (this link is private to you; the token is stored in ghostcore.token)\n", flush=True)

        server.serve_forever()
    except Exception as e:
        logger.error(f"[Server Error] Could not start server on port {PORT}: {e}")
