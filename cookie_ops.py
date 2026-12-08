"""Cookie import, export and clear for a profile, done through the browser itself.

Why not edit the SQLite file: Chromium keeps the real cookie values encrypted (so a database read returns empty
values), it rejects a hand-built database that lacks its own meta table, and the file layout differs by
platform and version. Asking the browser through DevTools avoids all three problems.

  * Profile running  -> talk to that browser.
  * Profile stopped  -> start a temporary headless Chromium on the same profile folder, do the work, close it
                        politely so everything is flushed to disk, and exit. No proxy, no extensions, no page loads.
"""
import contextlib
import json
import os
import subprocess
import sys
import time

import cdp_client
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
                           'expires': expires, 'name': parts[5], 'value': parts[6], 'httpOnly': http_only})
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
    persisted_session = False
    if exp > 0:
        param['expires'] = exp
    else:
        param['expires'] = now + SESSION_COOKIE_LIFETIME
        persisted_session = True
    return param, ('persisted-session' if persisted_session else None)


# ---------------------------------------------------------------------------------------------- session
def _chrome_args_for_cookie_work(chrome_exec, user_data_dir):
    return [chrome_exec, f'--user-data-dir={user_data_dir}', '--remote-debugging-port=0', '--headless=new',
            '--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--disable-sync',
            '--disable-extensions', '--no-proxy-server', '--disable-breakpad', 'about:blank']


@contextlib.contextmanager
def cookie_session(user_data_dir, port=None, chrome_exec=None, log=None, start_timeout=25.0):
    """Yield a CdpConnection to the browser that owns `user_data_dir`.

    `port` is the DevTools port of a running profile, if known. Without it the folder's DevToolsActivePort file is
    consulted, and if no browser is running a temporary headless one is started and closed again afterwards."""
    say = log or (lambda m: None)
    os.makedirs(user_data_dir, exist_ok=True)

    if port is None:
        found = cdp_client.find_running_browser(user_data_dir)
        if found:
            port = found['port']
    if port is not None:
        try:
            conn = CdpConnection(port, timeout=20)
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
    proc = subprocess.Popen(_chrome_args_for_cookie_work(chrome_exec, user_data_dir),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
    conn = None
    try:
        deadline = time.time() + start_timeout
        temp_port = None
        while time.time() < deadline:
            if proc.poll() is not None:
                raise CookieError('The profile is open in a browser that GhostCore does not control. Close that window first, '
                                  'or launch the profile from GhostCore and try again.')
            file_port, ws_path = cdp_client.read_devtools_active_port(user_data_dir)
            if file_port and cdp_client.same_browser_instance(file_port, ws_path):
                temp_port = file_port
                break
            time.sleep(0.15)
        if temp_port is None:
            raise CookieError('The browser did not start in time. Is the profile folder locked by another program?')
        say(f'[Cookies] temporary headless browser on port {temp_port}')
        conn = CdpConnection(temp_port, timeout=20)
        yield conn
    finally:
        if conn is not None:
            conn.close()
        stopped = False
        if proc.poll() is None:
            try:
                p = cdp_client.read_devtools_active_port(user_data_dir)[0]
                stopped = cdp_client.close_browser(p, pid=proc.pid, timeout=12) if p else False
            except Exception:
                stopped = False
        if proc.poll() is None:
            try:
                proc.wait(timeout=3)
            except Exception:
                cdp_client.kill_process_tree(proc.pid)
        cdp_client.remove_devtools_active_port(user_data_dir)


# ---------------------------------------------------------------------------------------------- operations
def all_cookies(conn):
    return conn.call('Storage.getCookies').get('cookies', [])


def import_cookies(conn, parsed):
    """Set cookies through the browser. Returns {'count', 'failed', 'errors', 'persistedSession', 'total'}."""
    now = time.time()
    params, errors, persisted = [], [], 0
    for c in parsed:
        p, note = to_cdp_cookie(c, now)
        if p is None:
            errors.append(f"{(c.get('name') or '?')}: {note}")
            continue
        if note == 'persisted-session':
            persisted += 1
        params.append(p)

    accepted = 0
    for i in range(0, len(params), CHUNK):
        chunk = params[i:i + CHUNK]
        kind, value = conn.send_many([('Storage.setCookies', {'cookies': chunk})])[0]
        if kind == 'ok':
            accepted += len(chunk)
            continue
        # The browser rejects a whole batch when one cookie is invalid; retry one by one to find which.
        for single in chunk:
            kind, value = conn.send_many([('Storage.setCookies', {'cookies': [single]})])[0]
            if kind == 'ok':
                accepted += 1
            else:
                errors.append(f"{single['name']}: {value}")

    total = len(all_cookies(conn))
    return {'count': accepted, 'failed': len(errors), 'errors': errors[:5], 'persistedSession': persisted, 'total': total}


def export_cookies(conn):
    out = []
    for c in all_cookies(conn):
        item = {'domain': c.get('domain', ''), 'name': c.get('name', ''), 'value': c.get('value', ''),
                'path': c.get('path', '/'), 'secure': bool(c.get('secure')), 'httpOnly': bool(c.get('httpOnly')),
                'hostOnly': not str(c.get('domain', '')).startswith('.'), 'session': bool(c.get('session'))}
        if not c.get('session') and c.get('expires', -1) > 0:
            item['expirationDate'] = int(c['expires'])
        if c.get('sameSite'):
            item['sameSite'] = c['sameSite']
        out.append(item)
    return out


def clear_cookies(conn):
    conn.call('Storage.clearCookies')
    return len(all_cookies(conn))
