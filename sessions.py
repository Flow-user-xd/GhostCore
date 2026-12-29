"""Who may use the dashboard: the access token, login codes that work once, and the sessions in the browser's cookies."""
import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
import time

from errors import ApiError

logger = logging.getLogger('GhostCore')
app = None                     # server.py, what all parts share: it puts itself here when it is loaded


# Another program on this PC (or another user of a shared one) must not launch profiles or read cookies just because it can reach 127.0.0.1.
#   * The access token (ghostcore.token next to server.py) is the master key.  Scripts send it as the X-GhostCore-Token header.
#   * The browser never keeps it.  GhostCore opens the dashboard with a code that works once (?gc_login=...); it is swapped for a session
#     cookie that runs out after a week without use.  Cookies are shared by every program on "localhost", whatever its port, so the
#     cookie is not the token and the token cannot be worked out from it.
#   * Without either, the lock page asks for the token.
# GHOSTCORE_API_TOKEN overrides the stored value.
TOKEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ghostcore.token')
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


def _token_matches(candidate):
    return bool(candidate) and hmac.compare_digest(str(candidate).encode('utf-8'), app.API_TOKEN.encode('utf-8'))


def _sign_session(body):
    key = hmac.new(app.API_TOKEN.encode('utf-8'), b'ghostcore session 1', hashlib.sha256).digest()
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


def needs_password_again(req):
    """Before something secret leaves GhostCore (a proxy password, cookies, a whole profile): was the password of the dashboard typed in just now?  The dashboard asks for it and repeats
    the request.  Scripts, and a dashboard without a password, are never asked."""
    if not req.is_script() and not app.dash_lock.is_fresh(req.cookie_values(UNLOCK_COOKIE)):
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
