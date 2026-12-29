"""Where an address is: country, city, time zone and languages of a proxy, asked of two public services (GHOSTCORE_GEO_LOOKUP=0 switches that off).
The address websites really see is found out through the proxy itself: geo_lookup.py."""
import concurrent.futures
import ipaddress
import json
import os
import re
import time
import urllib.request

import activity as activity_mod
import geo_lookup
import profile_rules
from proxy_bridge import is_local_address


GEO_LOOKUP_ENABLED = os.environ.get('GHOSTCORE_GEO_LOOKUP', '1').strip() != '0'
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
