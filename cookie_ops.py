"""Cookie import, export and clear for a profile, done through the browser itself.

Why not edit the SQLite file: Chromium keeps the real cookie values encrypted (so a database read returns empty
values), it rejects a hand-built database that lacks its own meta table, and the file layout differs by
platform and version. Asking the browser through DevTools avoids all three problems.

  * Profile running  -> talk to that browser.
  * Profile stopped  -> start a temporary headless Chromium on the same profile folder, do the work, close it
                        politely so everything is flushed to disk, and exit. No extensions, no windows, and no way to the network:
                        a profile set to "continue where you left off" used to load its old pages here, with its login cookies,
                        from this PC's own address instead of through its proxy.
"""
import contextlib
import json
import os
import re
import subprocess
import sys
import time

import cdp_client
import cdp_pipe
from cdp_client import CdpConnection, CdpError

SESSION_COOKIE_LIFETIME = 365 * 24 * 3600      # cookies without an expiry are kept for a year (Chromium caps this at 400 days)
CHUNK = 100


class CookieError(Exception):
    """A problem worth showing to the user as-is."""


# ---------------------------------------------------------------------------------------------- input parsing
def parse_cookie_input(cookie_input):
    """Accepts a list of cookie dicts, a JSON string (array, object or {"cookies": [...]}), or Netscape cookies.txt text."""
    if isinstance(cookie_input, list):
        return [c for c in cookie_input if isinstance(c, dict)]
    if isinstance(cookie_input, dict):
        inner = cookie_input.get('cookies')
        return inner if isinstance(inner, list) else [cookie_input]
    if not isinstance(cookie_input, str):
        return []
    text = cookie_input.strip()
    if text[:1] in ('[', '{'):
        try:
            return parse_cookie_input(json.loads(text))
        except Exception:
            pass
    parsed = []
    for line in text.splitlines():
        line = line.strip()
        http_only = False
        if line.startswith('#HttpOnly_'):
            line, http_only = line[len('#HttpOnly_'):], True
        if not line or line.startswith('#'):
            continue
        parts = line.split('\t')
        if len(parts) >= 7:
            try:
                expires = float(parts[4])
            except ValueError:
                expires = 0
            parsed.append({'domain': parts[0], 'path': parts[2], 'secure': parts[3].upper() == 'TRUE',
                           'expires': expires, 'name': parts[5], 'value': parts[6], 'httpOnly': http_only,
                           'hostOnly': parts[1].strip().upper() != 'TRUE' and not parts[0].startswith('.')})      # column 2: "also for subdomains"
    return parsed


_SAMESITE = {'lax': 'Lax', 'strict': 'Strict', 'none': 'None', 'no_restriction': 'None'}


def to_cdp_cookie(c, now=None):
    """Convert one cookie dict (browser-extension export, Playwright, Netscape) to a DevTools CookieParam.
    Returns (param, error_text); param is None when the cookie cannot be used."""
    now = time.time() if now is None else now
    name = c.get('name') or c.get('Name') or ''
    value = c.get('value') if c.get('value') is not None else c.get('Value', '')
    domain = (c.get('domain') or c.get('Domain') or c.get('host') or '').strip()
    path = c.get('path') or c.get('Path') or '/'
    if not name or not domain:
        return None, 'missing name or domain'
    secure = bool(c.get('secure') or c.get('is_secure'))
    http_only = bool(c.get('httpOnly') or c.get('is_httponly'))
    host_only = c.get('hostOnly')
    host_only = (not domain.startswith('.')) if host_only is None else bool(host_only)

    param = {'name': str(name), 'value': str(value), 'path': str(path), 'secure': secure, 'httpOnly': http_only}
    host = domain.lstrip('.')
    if host_only:
        param['url'] = f"{'https' if secure else 'http'}://{host}/"
    else:
        param['domain'] = '.' + host

    # A partitioned cookie (CHIPS) belongs to one site it was set inside of.  Without this it came back as an ordinary cookie, sent everywhere.
    partition = c.get('partitionKey')
    if isinstance(partition, dict) and isinstance(partition.get('topLevelSite'), str) and partition['topLevelSite']:
        param['partitionKey'] = {'topLevelSite': partition['topLevelSite'], 'hasCrossSiteAncestor': bool(partition.get('hasCrossSiteAncestor', True))}
        if not secure:
            return None, 'a partitioned cookie must be secure'

    same_site = _SAMESITE.get(str(c.get('sameSite') or c.get('samesite') or '').strip().lower())
    if same_site == 'None' and not secure:
        same_site = None                      # SameSite=None is only valid together with Secure
    if same_site:
        param['sameSite'] = same_site

    raw_exp = c.get('expirationDate', c.get('expires', 0))
    try:
        exp = float(raw_exp or 0)
    except (TypeError, ValueError):
        exp = 0
    if c.get('session'):
        exp = 0
    # Where the cookie was set: Chrome is about to send a cookie from an http page to http pages only.  Not known: like a cookie from before that rule.
    if c.get('sourceScheme') in ('Secure', 'NonSecure', 'Unset'):
        param['sourceScheme'] = c['sourceScheme']
        port = c.get('sourcePort')
        param['sourcePort'] = port if type(port) is int and (port == -1 or 0 < port < 65536) else -1
    elif not secure:
        param['sourceScheme'], param['sourcePort'] = 'Unset', -1
    if c.get('priority') in ('Low', 'Medium', 'High'):
        param['priority'] = c['priority']

    persisted_session = False
    if exp > 0:
        param['expires'] = exp
    else:
        param['expires'] = now + SESSION_COOKIE_LIFETIME
        persisted_session = True
    return param, ('persisted-session' if persisted_session else None)


# ---------------------------------------------------------------------------------------------- session
# Every request goes to a proxy that does not exist (also requests to this PC itself), and no name can be looked up.
NO_NETWORK = ('--proxy-server=http://127.0.0.1:1', '--proxy-bypass-list=<-loopback>', '--host-resolver-rules=MAP * ^NOTFOUND')


def _chrome_args_for_cookie_work(chrome_exec, user_data_dir):
    return [chrome_exec, f'--user-data-dir={user_data_dir}', '--headless=new',
            '--no-startup-window',                                   # nothing is opened, so nothing is restored either
            '--do-not-de-elevate',                                   # (GhostCore "as administrator": without this it would start itself again and lose its line to us)
            '--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--disable-sync',
            '--disable-extensions', '--disable-breakpad', '--disable-domain-reliability', '--disable-component-update', '--no-pings',
            *NO_NETWORK]


@contextlib.contextmanager
def cookie_session(user_data_dir, where=None, chrome_exec=None, log=None, start_timeout=25.0):
    """Yield a CdpConnection to the browser that owns `user_data_dir`.

    `where`: how the running profile's browser is reached (its private line or its port), if known. Without it the record in the folder is
    consulted, and if no browser is running a temporary one without a window is started, on a private line, and closed again afterwards."""
    say = log or (lambda m: None)
    os.makedirs(user_data_dir, exist_ok=True)

    if where is None:
        found = cdp_client.find_running_browser(user_data_dir)
        if found and found['where'] is None:
            raise CookieError(f"The profile is open, but its window cannot be reached ({found['lost']}). Stop the profile first.")
        if found:
            where = found['where']
    if where is not None:
        try:
            conn = CdpConnection(where, timeout=20)
        except CdpError as exc:
            raise CookieError(str(exc)) from exc
        try:
            yield conn
        finally:
            conn.close()
        return

    if not chrome_exec or not os.path.exists(chrome_exec):
        raise CookieError('Chromium is not installed, so a stopped profile cannot be read. Install the browser core first.')

    cdp_client.remove_devtools_active_port(user_data_dir)
    kwargs = {}
    if sys.platform == 'win32':
        kwargs['creationflags'] = 0x08000000                      # CREATE_NO_WINDOW
    try:
        proc, line = cdp_pipe.start(_chrome_args_for_cookie_work(chrome_exec, user_data_dir), keep=False,      # (it ends with us, whatever happens to us)
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
    except OSError as exc:
        raise CookieError(f'The browser could not be started ({exc.strerror or exc}).') from exc
    try:
        try:
            cdp_client.wait_for_browser(line, proc, user_data_dir, start_timeout)
        except CdpError as exc:
            if line.closed.is_set():
                raise CookieError('The profile is open in a browser that GhostCore does not control. Close that window first, '
                                  'or launch the profile from GhostCore and try again.') from exc
            raise CookieError('The browser did not start in time. Is the profile folder locked by another program?') from exc
        say('[Cookies] temporary browser without a window')
        yield CdpConnection(line, timeout=20)
    finally:
        if proc.poll() is None:
            cdp_client.close_browser(line, pid=proc.pid, timeout=12)
        line.close()
        if proc.poll() is None:
            try:
                proc.wait(timeout=3)
            except Exception:
                cdp_client.kill_process_tree(proc.pid)


# ---------------------------------------------------------------------------------------------- operations
def all_cookies(conn):
    return conn.call('Storage.getCookies').get('cookies', [])


# Endings below which names are given out one level further down: "shop.co.uk" is a website, "co.uk" is none.  (The browser has the whole list, but tells nobody.)
_SECOND = set('ac asn asso biz co com edu ed firm gen go gob gov gouv govt gv id ind info inf int ltd me mil mobi mod muni ne net nhs nic nom nsw or org plc police pp pro qld res sch school store tm tur vic web'.split())


def site_of(domain):
    """The website a cookie belongs to: "shop.example.co.uk" -> "example.co.uk"."""
    host = str(domain or '').strip().strip('.').lower()
    parts = host.split('.')
    if len(parts) < 3 or ':' in host or re.fullmatch(r'[\d.]+', host):
        return host
    return '.'.join(parts[-3:] if len(parts[-1]) == 2 and parts[-2] in _SECOND else parts[-2:])


def websites(cookies):
    """[{'site', 'count', 'session'}] by name; `session`: how many of them end with the browser."""
    out = {}
    for c in cookies:
        one = out.setdefault(site_of(c.get('domain')), {'count': 0, 'session': 0})
        one['count'] += 1
        one['session'] += 1 if c.get('session') else 0
    return [{'site': site, **out[site]} for site in sorted(out)]


def _key(name, domain, path, partition):
    return name, domain, path, json.dumps(partition, sort_keys=True) if partition else ''


def delete_cookies(conn, cookies):
    """Delete these ones (as the browser listed them) and leave all others alone: each is set once more, with an end that lies in the past."""
    gone = []
    for c in cookies:
        param, _note = to_cdp_cookie(dict(c, hostOnly=not str(c.get('domain', '')).startswith('.')))
        if param:
            gone.append(dict(param, expires=1))
    for i in range(0, len(gone), CHUNK):
        kind, value = conn.send_many([('Storage.setCookies', {'cookies': gone[i:i + CHUNK]})])[0]
        if kind != 'ok':                           # (one the browser takes exception to must not save the others)
            conn.send_many([('Storage.setCookies', {'cookies': [one]}) for one in gone[i:i + CHUNK]])


def delete_websites(conn, sites):
    """Delete every cookie of these websites.  Returns (how many went, what is left)."""
    before, wanted = all_cookies(conn), set(sites)
    delete_cookies(conn, [c for c in before if site_of(c.get('domain')) in wanted])
    left = all_cookies(conn)
    return len(before) - len(left), left


MODES = ('merge', 'sites', 'all')


def import_cookies(conn, parsed, mode='merge'):
    """Set cookies through the browser. Returns {'count', 'failed', 'errors', 'persistedSession', 'removed', 'total', 'sites'}.
    `mode`: 'merge' leaves every other cookie alone; 'sites' removes the older ones of the websites that are in `parsed`, 'all' every older one.  They go after the new ones are in: when the
    browser takes none of the new ones, nothing is lost."""
    now = time.time()
    before = all_cookies(conn) if mode != 'merge' else []
    params, errors, persisted = [], [], 0
    for c in parsed:
        p, note = to_cdp_cookie(c, now)
        if p is None:
            errors.append(f"{(c.get('name') or '?')}: {note}")
            continue
        if note == 'persisted-session':
            persisted += 1
        params.append(p)

    accepted = []
    for i in range(0, len(params), CHUNK):
        chunk = params[i:i + CHUNK]
        kind, value = conn.send_many([('Storage.setCookies', {'cookies': chunk})])[0]
        if kind == 'ok':
            accepted += chunk
            continue
        # The browser rejects a whole batch when one cookie is invalid; retry one by one to find which.
        for single in chunk:
            kind, value = conn.send_many([('Storage.setCookies', {'cookies': [single]})])[0]
            if kind == 'ok':
                accepted.append(single)
            else:
                errors.append(f"{single['name']}: {value}")

    removed = 0
    if accepted and before:
        new = {_key(p['name'], p.get('domain') or p['url'].split('://')[1].rstrip('/').lower(), p['path'], p.get('partitionKey')) for p in accepted}
        sites = {site_of(k[1]) for k in new}
        old = [c for c in before if (mode == 'all' or site_of(c.get('domain')) in sites) and _key(c.get('name'), c.get('domain'), c.get('path'), c.get('partitionKey')) not in new]
        delete_cookies(conn, old)
        removed = len(old)
    return {'count': len(accepted), 'failed': len(errors), 'errors': errors[:5], 'persistedSession': persisted, 'removed': removed, **_state(all_cookies(conn))}


def _state(cookies):
    return {'total': len(cookies), 'sites': websites(cookies)}


def export_cookies(conn, sites=None):
    """All of them, or the ones of these websites."""
    out = []
    for c in all_cookies(conn):
        if sites and site_of(c.get('domain')) not in sites:
            continue
        item = {'domain': c.get('domain', ''), 'name': c.get('name', ''), 'value': c.get('value', ''),
                'path': c.get('path', '/'), 'secure': bool(c.get('secure')), 'httpOnly': bool(c.get('httpOnly')),
                'hostOnly': not str(c.get('domain', '')).startswith('.'), 'session': bool(c.get('session'))}
        if not c.get('session') and c.get('expires', -1) > 0:
            item['expirationDate'] = int(c['expires'])
        if c.get('sameSite'):
            item['sameSite'] = c['sameSite']
        for key in ('partitionKey', 'sourceScheme', 'sourcePort', 'priority'):
            if c.get(key):
                item[key] = c[key]
        out.append(item)
    return out


def clear_cookies(conn):
    conn.call('Storage.clearCookies')
    return len(all_cookies(conn))
