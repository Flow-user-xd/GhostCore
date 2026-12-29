"""Exit-IP geolocation through the proxy bridge.

Why: the time zone, language and location a profile shows must match the address websites actually see, which is the
proxy's EXIT address.  The old lookup asked a public service about the proxy's ENTRY address from this computer.  That
is wrong for any proxy whose exit differs from its entry (every residential / rotating / gateway product), and it
told the lookup service which proxy you use.

Here a short-lived bridge to the same upstream proxy is opened and the service is asked "where am I?" through it, so
the answer describes the exit address and the proxy's own address never leaves this machine.

  GHOSTCORE_GEO_LOOKUP=0   no lookup at all (nothing is sent anywhere)
  GHOSTCORE_GEO_URL=<url>  use this lookup URL instead of the built-in ones (used by the tests)

No credential is logged or returned by anything in this module.
"""
import base64
import hashlib
import http.client
import json
import os
import secrets
import ssl
import threading
import time
import urllib.parse

from proxy_bridge import ProxyBridge, UpstreamError

DEFAULT_URLS = ('https://ipwho.is/', 'https://ipinfo.io/json')
CACHE_SECONDS = 600
_MAX_BODY = 65536
# What the lookup service sees as the asking program.  It used to say "GhostCore/1.0", which told the service (and anybody reading its log)
# which addresses are used with GhostCore.
NEUTRAL_USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36'
PLAIN_TARGET = ('www.google.com', 443)       # only a connection is opened there, nothing is sent

_cache = {}
_cache_lock = threading.Lock()
on_traffic = None              # set by the server: on_traffic(proxy, down, up) hears what the lookups and tests in here cost ({'ip', 'port', 'username'})


def _count(bridge, ip, port, username):
    if on_traffic is not None:
        proxy = {'ip': ip, 'port': port, 'username': username}
        bridge.set_meter(lambda down, up: on_traffic(proxy, down, up))

# ---------------------------------------------------------------------------------------------- language of a country
# The language list a Chrome installed there usually sends: the national language, then US English (Chrome's own order).  Countries that are
# not listed get en-US.  English-speaking countries have their own lists.
_ENGLISH = {
    'US': 'en-US,en', 'GB': 'en-GB,en,en-US', 'CA': 'en-CA,en-US,en', 'AU': 'en-AU,en-US,en', 'IN': 'en-IN,en,hi,en-US', 'IE': 'en-IE,en,en-US',
    'NZ': 'en-NZ,en,en-US', 'ZA': 'en-ZA,en,en-US', 'SG': 'en-SG,en,en-US', 'PH': 'en-PH,en,en-US', 'NG': 'en-NG,en,en-US', 'KE': 'en-KE,en,en-US',
    'LK': 'en-LK,en,en-US', 'PK': 'en-PK,en,en-US', 'MY': 'en-MY,en,ms,en-US', 'AE': 'en-AE,en,ar,en-US',
}
_NATIONAL = {
    'DE': 'de-DE', 'AT': 'de-AT', 'CH': 'de-CH', 'FR': 'fr-FR', 'BE': 'nl-BE', 'NL': 'nl-NL', 'LU': 'fr-LU', 'ES': 'es-ES', 'PT': 'pt-PT', 'IT': 'it-IT',
    'PL': 'pl-PL', 'CZ': 'cs-CZ', 'SK': 'sk-SK', 'HU': 'hu-HU', 'RO': 'ro-RO', 'MD': 'ro-MD', 'BG': 'bg-BG', 'GR': 'el-GR', 'HR': 'hr-HR', 'RS': 'sr-RS',
    'SI': 'sl-SI', 'LT': 'lt-LT', 'LV': 'lv-LV', 'EE': 'et-EE', 'SE': 'sv-SE', 'NO': 'nb-NO', 'DK': 'da-DK', 'FI': 'fi-FI', 'UA': 'uk-UA', 'RU': 'ru-RU',
    'BY': 'ru-BY', 'KZ': 'ru-KZ', 'TR': 'tr-TR', 'IL': 'he-IL', 'SA': 'ar-SA', 'EG': 'ar-EG', 'MA': 'fr-MA', 'JP': 'ja-JP', 'KR': 'ko-KR', 'CN': 'zh-CN',
    'TW': 'zh-TW', 'HK': 'zh-HK', 'TH': 'th-TH', 'VN': 'vi-VN', 'ID': 'id-ID', 'BD': 'bn-BD', 'BR': 'pt-BR', 'MX': 'es-MX', 'AR': 'es-AR', 'CL': 'es-CL',
    'CO': 'es-CO', 'PE': 'es-PE', 'EC': 'es-EC', 'VE': 'es-VE', 'UY': 'es-UY',
}


def languages_for(country_code):
    """(locale, language list without weights) for a two-letter country code."""
    code = str(country_code or '').upper()
    if code in _ENGLISH:
        langs = _ENGLISH[code].split(',')
    elif code in _NATIONAL:
        tag = _NATIONAL[code]
        langs = [tag, tag.split('-')[0], 'en-US', 'en']
    else:
        langs = ['en-US', 'en']
    return langs[0], langs


def lookups_enabled():
    return os.environ.get('GHOSTCORE_GEO_LOOKUP', '1').strip() != '0'


def lookup_urls():
    override = os.environ.get('GHOSTCORE_GEO_URL', '').strip()
    return (override,) if override else DEFAULT_URLS


def _cache_key(ptype, ip, port, user, password):
    # hashed so a credential never sits in a readable dict key
    raw = '\x00'.join(str(x) for x in (ptype, ip, port, user, password))
    return hashlib.sha256(raw.encode('utf-8', 'replace')).hexdigest()


def fetch_json_via_bridge(bridge_port, url, timeout=6.0, bridge_secret=''):
    """GET `url` through the local bridge (CONNECT tunnel) and return the decoded JSON object, or None."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        return None
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    path = (parts.path or '/') + (('?' + parts.query) if parts.query else '')
    if parts.scheme == 'https':
        conn = http.client.HTTPSConnection('127.0.0.1', bridge_port, timeout=timeout, context=ssl.create_default_context())
    else:
        conn = http.client.HTTPConnection('127.0.0.1', bridge_port, timeout=timeout)
    try:
        login = {'Proxy-Authorization': 'Basic ' + base64.b64encode(b'ghostcore:' + bridge_secret.encode()).decode()} if bridge_secret else {}
        conn.set_tunnel(parts.hostname, port, headers=login)
        conn.request('GET', path, headers={'User-Agent': NEUTRAL_USER_AGENT, 'Accept': 'application/json'})
        resp = conn.getresponse()
        if resp.status != 200:
            return None
        data = json.loads(resp.read(_MAX_BODY).decode('utf-8', 'replace'))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass


def fetch_exit_geo_raw(ptype, ip, port, username='', password='', timeout=6.0, use_cache=True, tls_only=False):
    """Ask the lookup service about the proxy's exit address, going through the proxy itself.

    Returns the service's raw JSON object (the caller normalises it), or None when the lookup is switched off, the
    proxy cannot be reached, or the service did not answer."""
    if not lookups_enabled():
        return None
    key = _cache_key(ptype, ip, port, username, password)
    now = time.time()
    if use_cache:
        with _cache_lock:
            hit = _cache.get(key)
            if hit and now - hit[0] < CACHE_SECONDS:
                return dict(hit[1])
    bridge = None
    try:
        # the few seconds this bridge exists it wants a login too, like the one a profile uses
        secret = secrets.token_urlsafe(24)
        bridge = ProxyBridge(bridge_type(ptype), ip, int(port), username, password, secret, ready_wait=0, private_network=True, tls_only=tls_only)       # (our own question, no page's)
        _count(bridge, ip, port, username)
        bridge.start()
        for url in lookup_urls():
            data = fetch_json_via_bridge(bridge.local_port, url, timeout, secret)
            if data:
                with _cache_lock:
                    _cache[key] = (time.time(), dict(data))
                return data
        return None
    except Exception:
        return None
    finally:
        if bridge is not None:
            try:
                bridge.stop()
            except Exception:
                pass


def bridge_type(ptype):
    """The bridge's name for a proxy type as it is written in a profile or a proxy address."""
    t = str(ptype or 'SOCKS5').strip().upper()
    if t.startswith('SOCKS4'):
        return 'SOCKS4'
    if 'SOCKS' in t:
        return 'SOCKS5'
    return 'HTTPS' if t == 'HTTPS' else 'HTTP'


def check_proxy(ptype, ip, port, username='', password='', timeout=8.0, tls_only=False):
    """Does this proxy really work: reach it, log in, open a connection to a website through it.
    Returns {'online', 'type', 'latency', 'kind', 'error', 'notice'}.  kind (when offline): login / unreachable / silent / protocol / target.
    The old check only looked for an open port, so a wrong password and a dead proxy were both "online".
    `tls_only`: an HTTPS proxy that is to be used encrypted or not at all."""
    first = bridge_type(ptype)
    target = PLAIN_TARGET
    override = os.environ.get('GHOSTCORE_GEO_URL', '').strip()
    if override:
        parts = urllib.parse.urlsplit(override)
        target = (parts.hostname or 'localhost', parts.port or (443 if parts.scheme == 'https' else 80))
    failure = None
    for kind in [first] + [t for t in ('HTTP', 'SOCKS5', 'SOCKS4') if t != first and not (tls_only and first == 'HTTPS')]:
        b = ProxyBridge(kind, ip, int(port), username, password, connect_timeout=timeout if kind == first else min(timeout, 4.0), tls_only=tls_only)
        b.running = True
        _count(b, ip, port, username)
        try:
            b._auto_detect_protocol()
            t0 = time.time()
            sock, _early = b.open_through(*target)
            sock.close()
            return {'online': True, 'type': 'HTTPS' if b.tls else b.remote_type, 'latency': max(1, int((time.time() - t0) * 1000)), 'kind': '', 'error': '',
                    'notice': b.stats['notice']}
        except UpstreamError as e:
            if e.kind == 'target':                 # the proxy let us in and then could not reach that one website: it works
                return {'online': True, 'type': 'HTTPS' if b.tls else b.remote_type, 'latency': max(1, int((time.time() - t0) * 1000)), 'kind': 'target', 'error': '',
                        'notice': f'The proxy works, but could not open {target[0]} ({e}).'}
            failure = failure or (e.kind, str(e))
            if e.kind not in ('protocol', 'silent'):
                failure = (e.kind, str(e))
                break
        except (OSError, ValueError) as e:
            failure = failure or ('unreachable', str(e))
            break
    return {'online': False, 'type': first, 'latency': None, 'kind': failure[0], 'error': failure[1], 'notice': ''}


def clear_cache():
    with _cache_lock:
        _cache.clear()
