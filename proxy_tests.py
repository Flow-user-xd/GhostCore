"""Does a proxy work?  Testing one or all of them, a new address through the link of its seller, and the look at all saved ones every few minutes."""
import concurrent.futures
import http.client
import logging
import os
import re
import threading
import time
import urllib.request

import geo_lookup
import places
import store as store_mod
from errors import ApiError

logger = logging.getLogger('GhostCore')
app = None                     # server.py, what all parts share: it puts itself here when it is loaded


proxy_health_cache = {}  # proxy_id -> { online: bool, latency: int, lastChecked: timestamp, location: str, timezone: str, error: str }

# ---------------------------------------------------------------------------------------------- a new address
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
    before = (places.resolve_exit_geo(px, fresh=True) or {}).get('exitIp') or px.get('exitIp') or ''
    said = _open_link(px['rotateUrl'])
    logger.info(f"[Proxies] The link for a new address was opened for {places._proxy_address(px)}.")
    if not places.GEO_LOOKUP_ENABLED:
        return {'before': '', 'after': '', 'changed': None, 'said': said}
    until, after = time.time() + ROTATE_WAIT, ''
    while time.time() < until:
        after = (places.resolve_exit_geo(px, fresh=True) or {}).get('exitIp') or ''          # (nothing for a while: the modem is dialling)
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
    problem = app.proxy_address_problem(ip, port)
    if not problem and app.has_foreign_login(px):
        problem = app.FOREIGN_LOGIN
    if problem:
        return dict(base, status="offline", latency=None, error=problem, kind="address")

    found = geo_lookup.check_proxy(current_type, ip.strip('[]'), int(port), str(px.get('username') or ''), str(px.get('password') or ''), tls_only=px.get('tlsOnly') is True)
    if not found['online']:
        return dict(base, status="offline", latency=None, error=f"It does not work: {found['error']}.", kind=found['kind'])
    detected = found['type']
    exit_geo = places.resolve_exit_geo(dict(px, type=detected)) if look_up else None
    geo = exit_geo or places.resolve_ip_geolocation(ip)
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
        with app._proxies_store.lock:
            saved = app.load_proxies()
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
                app.save_proxies(saved)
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
        proxies = app.load_proxies()
        test_all_proxies_concurrent(proxies, look_up=False)
        ids = {px.get('id') for px in proxies}
        for gone in [k for k in proxy_health_cache if k not in ids]:
            proxy_health_cache.pop(gone, None)
    except Exception as ex:
        logger.warning(f"[Proxies] Background check: {ex}")
    finally:
        _checking.clear()
