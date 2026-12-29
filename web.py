"""The web server on this PC: which requests are answered at all, the pages and files of the dashboard, and the way from a request to its function in api.py."""
import errno
import html
import json
import logging
import posixpath
import socket
import socketserver
import sys
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import api
import dashboard_lock
import sessions
import stand_in
import store as store_mod
from errors import ApiError
from proxy_bridge import split_host_port

logger = logging.getLogger('GhostCore')
app = None                     # server.py, what all parts share: it puts itself here when it is loaded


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
        super().__init__(*args, directory=app.BASE_DIR, **kwargs)     # whatever folder GhostCore was started from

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
        sys.stderr.write("%s - - [%s] %s\n" % (self.address_string(), self.log_date_time_string(), app.mask_secrets((format % args) if args else str(format))))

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
            api._unlock_with(self, app.dash_lock.enter(password))
        except dashboard_lock.LockError as e:
            return self._send_locked_page(html.escape(str(e)), PASSWORD_WANTED)
        self._send(b'', 'text/plain', 302, [('Location', '/')])

    @staticmethod
    def _session_cookie():
        return f'{sessions.SESSION_COOKIE}={sessions.new_session()}; Path=/; HttpOnly; SameSite=Strict; Max-Age={sessions.SESSION_SECONDS}'

    # ------------------------------------------------------------ who may ask
    def cookie_values(self, wanted):
        return [value for name, _, value in (part.strip().partition('=') for part in (self.headers.get('Cookie') or '').split(';')) if name == wanted]

    def _session_left(self):
        return max([sessions.session_seconds_left(value) for value in self.cookie_values(sessions.SESSION_COOKIE)] or [0])

    def is_script(self):
        return sessions._token_matches(self.headers.get('X-GhostCore-Token'))

    def _logged_in(self):
        return self.is_script() or self._session_left() > 0

    def _unlocked(self):
        return self.is_script() or app.dash_lock.admits(self.cookie_values(sessions.UNLOCK_COOKIE))

    def _host_allowed(self, host):
        if host in app.ALLOWED_HOSTS or host in app.EXTRA_HOSTS:
            return True
        if not app.ALLOW_LAN:
            return False
        # on the network: the address this very connection was made to, or this PC's name
        name, port = split_host_port(host, 80)
        return port == app.PORT and name in (self.connection.getsockname()[0], socket.gethostname().lower(), socket.gethostname().lower() + '.local')

    def _guard(self):
        """Reject requests aimed at a different host, sent from another origin,
        or labelled cross-site by the browser itself (Fetch Metadata); then require a login."""
        path = urlparse(self.path).path
        host = (self.headers.get('Host') or '').strip().lower()
        origin = (self.headers.get('Origin') or '').strip().lower()
        site = (self.headers.get('Sec-Fetch-Site') or '').strip().lower()
        same_origin = not origin or (origin.startswith('http://') and self._host_allowed(origin[7:])) or (origin.startswith('https://') and origin[8:] in app.EXTRA_HOSTS)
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
            if (code and sessions.use_login_code(code)) or sessions._token_matches(token):
                self._log_in()
                return False
            if self._logged_in() and not self._unlocked():
                self._send_locked_page(rest=PASSWORD_WANTED)
                return False
            if self._logged_in():
                if 0 < self._session_left() < sessions.SESSION_SECONDS - 24 * 3600:
                    self.extra_headers.append(('Set-Cookie', self._session_cookie()))      # in use: the week starts again
                return True
            self._send_locked_page('This link was used already or is too old.' if code else '')
            return False
        self.limited = app.scripts.right_of(self.headers.get('X-GhostCore-Token'))
        if self.limited:
            if path in api.LIMITED_ROUTES.get(self.command, {}):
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
            app.dash_lock.used()                                      # whoever clicks is there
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
            answer = route(self, app.stand_ins.open(data))
            if answer is not None:
                self._json(answer if self.is_script() else app.stand_ins.hide(answer))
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
        routes = api.LIMITED_ROUTES['GET'] if self.limited else api.GET_ROUTES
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
            if sessions._token_matches((form.get('token') or [''])[0].strip()):
                return self._log_in()
            time.sleep(0.5)
            return self._send_locked_page('That is not the text in ghostcore.token.')
        if path in api.RAW_ROUTES:
            if (self.headers.get('Content-Type') or '').split(';')[0].strip().lower() != 'application/octet-stream':
                return self._json({"success": False, "error": "This address takes application/octet-stream."}, 415)
            return self._run(api.RAW_ROUTES[path], body)
        route = (api.LIMITED_ROUTES['POST'] if self.limited else api.POST_ROUTES).get(path)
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
            return kind((host, app.PORT), GhostCoreRequestHandler)
        except OSError as e:
            if e.errno not in PORT_TAKEN or time.time() > deadline:
                raise
            try:
                socket.create_connection(('127.0.0.1' if host == '0.0.0.0' else host, app.PORT), timeout=0.5).close()
                owned = True
            except OSError:
                owned = False
            if owned:
                raise
            time.sleep(0.5)


def open_servers():
    """Listen on 127.0.0.1 and on ::1.  Browsers try ::1 first for "localhost": another program that sits there would get our visitors and
    their login.  Returns the host name to use in links."""
    SERVERS.append(_listen(LocalServer, app.BIND_HOST, 20))
    if not socket.has_ipv6:
        return 'localhost'
    try:
        SERVERS.append(_listen(LocalServer6, '::1', 5))
    except OSError as e:
        if e.errno in PORT_TAKEN:
            logger.warning(f"[Security] Another program already listens on [::1]:{app.PORT}. The dashboard is opened as http://127.0.0.1:{app.PORT}/ instead; do not use \"localhost\".")
            return '127.0.0.1'
    return 'localhost'
