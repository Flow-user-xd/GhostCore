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
import hashlib
import http.client
import json
import os
import ssl
import threading
import time
import urllib.parse

from proxy_bridge import ProxyBridge

DEFAULT_URLS = ('https://ipwho.is/', 'https://ipinfo.io/json')
CACHE_SECONDS = 600
_MAX_BODY = 65536

_cache = {}
_cache_lock = threading.Lock()


def lookups_enabled():
    return os.environ.get('GHOSTCORE_GEO_LOOKUP', '1').strip() != '0'


def lookup_urls():
    override = os.environ.get('GHOSTCORE_GEO_URL', '').strip()
    return (override,) if override else DEFAULT_URLS


def _cache_key(ptype, ip, port, user, password):
    # hashed so a credential never sits in a readable dict key
    raw = '\x00'.join(str(x) for x in (ptype, ip, port, user, password))
    return hashlib.sha256(raw.encode('utf-8', 'replace')).hexdigest()


def fetch_json_via_bridge(bridge_port, url, timeout=6.0):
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
        conn.set_tunnel(parts.hostname, port)
        conn.request('GET', path, headers={'User-Agent': 'GhostCore/1.0', 'Accept': 'application/json'})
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


def fetch_exit_geo_raw(ptype, ip, port, username='', password='', timeout=6.0, use_cache=True):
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
        bridge = ProxyBridge('SOCKS5' if 'socks' in str(ptype).lower() else 'HTTP', ip, int(port), username, password)
        bridge.start()
        for url in lookup_urls():
            data = fetch_json_via_bridge(bridge.local_port, url, timeout)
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


def clear_cache():
    with _cache_lock:
        _cache.clear()
