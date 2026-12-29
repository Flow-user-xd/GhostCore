"""
GhostCore Proxy Bridge — Local HTTP CONNECT Proxy
====================================================
Chrome connects here as a plain HTTP proxy (127.0.0.1:LOCAL_PORT).
This bridge relays traffic through the remote proxy (SOCKS5, SOCKS4/4a, HTTP or HTTPS),
handling username/password authentication transparently.

It never connects to a website itself: when the remote proxy fails, the request fails.  Why it failed (wrong login, not reachable ...)
is kept in stats["last_error"] and shown in the dashboard.

It also counts the bytes that travel between this PC and the remote proxy (`traffic`, set_meter), because many proxies are paid by the gigabyte.
"""

import os
import sys
import html
import ipaddress
import socket
import ssl
import struct
import selectors
import base64
import hmac
import threading
import time

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass


class UpstreamError(Exception):
    """Why the remote proxy did not give us a connection.
    kind: 'login' (user name / password refused), 'unreachable', 'silent' (connected, then no answer), 'protocol' (it speaks something
    else), 'target' (the proxy works, this website could not be reached through it)."""

    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind


def split_host_port(address, default_port=None):
    """'host:port', '[2001:db8::1]:1080' or a bare IPv6 address -> (host without brackets, port or default)."""
    text = str(address or '').strip()
    if text.startswith('['):
        host, _, rest = text[1:].partition(']')
        port = rest[1:] if rest.startswith(':') else ''
    elif text.count(':') > 1:
        host, port = text, ''
    else:
        host, _, port = text.partition(':')
    return host, int(port) if port.isdigit() else default_port


# (not ipaddress.is_private: that also counts documentation and test ranges)
_PRIVATE_NETWORKS = [ipaddress.ip_network(n) for n in ('0.0.0.0/8', '10.0.0.0/8', '100.64.0.0/10', '172.16.0.0/12', '192.168.0.0/16', 'fc00::/7')]
_PRIVATE_ENDINGS = ('.localhost', '.local', '.localdomain', '.lan', '.home', '.home.arpa', '.internal', '.intranet', '.corp')      # none of them exists on the internet


def is_local_address(name):
    """Does this address or name mean this PC, or a private network (home, company)?  Goes by what is written: a name is never looked up here."""
    host = str(name or '').strip().strip('[]').rstrip('.').lower()
    if host.endswith(_PRIVATE_ENDINGS):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if '.' not in host:
            return bool(host)                                    # the bare name of a computer, "localhost" for one
        try:
            ip = ipaddress.ip_address(socket.inet_aton(host))    # 127.1, 0x7f.0.0.1: also written like this it is an address, and no name ends in a number
        except (OSError, ValueError):
            return False
    ip = getattr(ip, 'ipv4_mapped', None) or ip
    return ip.is_loopback or ip.is_unspecified or ip.is_link_local or ip.is_multicast or any(ip in net for net in _PRIVATE_NETWORKS if net.version == ip.version)


REFUSED_PAGE = """<!doctype html><meta charset="utf-8"><title>Not opened</title><body style="font:16px/1.5 system-ui;max-width:36em;margin:4em auto;padding:0 1em">
<h1 style="font-size:1.4em">GhostCore did not open %s</h1><p>This is an address of your own PC or of a private network, and the proxy of this profile runs right there,
so websites could reach your devices through it.</p><p>If you want this profile to use a private network, switch on "Pages may open private addresses" in the profile and start it again.</p>"""


def exclusive_listener(host='127.0.0.1', port=0, backlog=64, family=socket.AF_INET, patience=0.0):
    """A listening socket no other program can share.  On Windows SO_REUSEADDR (what Python code usually sets) lets ANY program bind the
    same port and take over connections; SO_EXCLUSIVEADDRUSE forbids that.  Elsewhere SO_REUSEADDR only means "do not wait after a restart".
    `patience`: seconds to go on trying, because an exclusive port of a program that has just ended stays closed until its last connections have run out."""
    deadline = time.time() + patience
    while True:
        try:
            return _exclusive_listener(host, port, backlog, family)
        except OSError:
            if time.time() >= deadline:
                raise
            time.sleep(0.25)


def _exclusive_listener(host, port, backlog, family):
    s = socket.socket(family, socket.SOCK_STREAM)
    try:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == getattr(socket, 'AF_INET6', None):
            s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        s.bind((host, port))
        s.listen(backlog)
        return s
    except OSError:
        s.close()
        raise


class RequestBody:
    """Where the body of one plain request ends: what comes after it on the same connection is the next request."""

    def __init__(self, head):
        fields = {name.strip().lower(): value.strip().lower() for name, _, value in (line.partition(b":") for line in head.split(b"\r\n")[1:])}
        self.endless = b"upgrade" in fields                      # something else than HTTP follows
        self.chunked = fields.get(b"transfer-encoding", b"").endswith(b"chunked")
        length = fields.get(b"content-length", b"")
        self.left = int(length) if length.isdigit() and not self.chunked else 0
        self.line, self.last, self.done = b"", False, False      # of a chunked body: the unfinished line, whether the last chunk was there, whether everything was

    def take(self, data):
        """(what still belongs to it, the rest)"""
        if self.endless:
            return data, b""
        if not self.chunked:
            n = min(self.left, len(data))
            self.left -= n
            return data[:n], data[n:]
        at = 0
        while at < len(data) and not self.done:
            if self.left:                                        # inside a chunk, or the line end after it
                n = min(self.left, len(data) - at)
                self.left -= n
                at += n
                continue
            end = data.find(b"\n", at) + 1 or len(data)
            self.line, at = self.line + data[at:end], end
            if self.line.endswith(b"\n"):
                line, self.line = self.line.strip(), b""
                if self.last:
                    self.done = not line
                else:
                    size = int(line.split(b";")[0], 16)
                    self.left, self.last = (size + 2, False) if size else (0, True)
        return data[:at], data[at:]


class ProxyBridge:
    """
    Local HTTP CONNECT proxy that authenticates with a remote
    SOCKS or HTTP(S) proxy on behalf of Chrome.
    """

    READY_PATH = "/ghostcore-ready"
    _SPOKEN = {}                 # (configured type, address, port) -> (what it really speaks, TLS, when it last worked)

    def __init__(self, remote_type, remote_ip, remote_port, username="", password="", auth_token="", ready_wait=None, devtools_grace=None,
                 connect_timeout=15, local_port=0, private_network=False, tls_only=False):
        self.auth_token = str(auth_token or "")      # when set, clients must present it (Proxy-Authorization: Basic ghostcore:<token>)
        # The browser's first requests can arrive before the extension that answers our login challenge has started.
        # The extension reports in with a ping (READY_PATH); until then a request that has no credentials waits (up to
        # ready_wait seconds) instead of being refused, so the first page of a profile does not show a sign-in box.
        if ready_wait is None:
            try:
                ready_wait = float(os.environ.get("GHOSTCORE_BRIDGE_READY_WAIT", "10"))
            except ValueError:
                ready_wait = 10.0
        self.ready_wait = max(0.0, float(ready_wait))
        # Requests are held for the EXTENSION, because it can answer every request, including one that started before the
        # browser's DevTools connection was attached.  If DevTools (see mark_ready) is ready first but the extension is still
        # silent after this many more seconds, the request gets its challenge anyway: DevTools answers it for pages it controls.
        if devtools_grace is None:
            try:
                devtools_grace = float(os.environ.get("GHOSTCORE_BRIDGE_DEVTOOLS_GRACE", "3"))
            except ValueError:
                devtools_grace = 3.0
        self.devtools_grace = max(0.0, float(devtools_grace))
        self.ready_event = threading.Event()                # the extension has checked in
        self.devtools_event = threading.Event()             # the DevTools login handler is up
        self.created_at = time.time()
        self.stats = {"challenged": 0, "authenticated": 0, "ready_after": None, "ready_via": None, "extension_after": None, "devtools_after": None, "waited": 0, "never_ready_logged": False,
                      "connected": 0, "failed": 0, "last_error": None, "notice": "", "refused": ""}
        self.traffic = [0, 0]        # bytes from / to the remote proxy since the start of this bridge
        self._traffic_lock = threading.Lock()
        self._meter = None
        self._hosts_lock = threading.Lock()
        self._host_counts = {}       # host name -> [times refused, times let through]; names only, for diagnostics
        self.remote_type = str(remote_type).upper()  # "SOCKS5", "SOCKS4", "HTTP", "HTTPS"
        self.remote_ip = str(remote_ip).strip().strip('[]')
        self.remote_port = int(remote_port)
        self.username = str(username or "").strip()
        self.password = str(password or "").strip()
        self.connect_timeout = connect_timeout
        # A proxy somewhere else has its own localhost and its own 192.168.x.x.  A proxy program on this PC or in this network (Tor, Shadowsocks, a VPN client ...) has ours:
        # through it a website would get at the programs and devices here, past the question Chromium asks before that.  `private_network`: the person wants exactly this.
        self.refuse_local = not private_network and is_local_address(self.remote_ip)
        self.has_login = bool(self.username or self.password)     # some providers use a token as the name and no password
        self.tls = False                                            # the proxy itself speaks TLS (found out in _auto_detect_protocol)
        self.tls_only = bool(tls_only) and self.remote_type == "HTTPS"       # the person wants an error rather than a login that travels unencrypted
        self._spoken_key = (self.remote_type, self.remote_ip, self.remote_port)
        self._unsure = False                       # what it speaks is only remembered, or guessed because it could not be asked
        self.server_socket = None
        self.wanted_port = int(local_port or 0)        # a browser that is still open after a GhostCore restart knows its bridge by this port
        self.local_port = 0
        self.running = False

    def start(self):
        # Auto-detect the actual proxy protocol before starting
        self._auto_detect_protocol()

        self.server_socket = exclusive_listener(port=self.wanted_port, patience=8.0 if self.wanted_port else 0.0)
        self.local_port = self.server_socket.getsockname()[1]
        self.running = True

        t = threading.Thread(target=self._accept_loop, daemon=True)
        t.start()
        if self.auth_token and self.ready_wait > 0:
            w = threading.Timer(self.ready_wait + 3.0, self._watchdog)
            w.daemon = True
            w.start()
        print(f"[ProxyBridge] Listening 127.0.0.1:{self.local_port} -> {self.remote_type} {self.remote_ip}:{self.remote_port}")
        return self.local_port

    def _auto_detect_protocol(self):
        """Find out what the remote proxy really speaks: sellers call a plain HTTP proxy "HTTPS" and mix up SOCKS and HTTP.
        An answer that worked is remembered for an hour, so the next start of a profile does not ask again."""
        if self.tls_only:
            self.tls, self._unsure = True, False
            return
        known = self._SPOKEN.get(self._spoken_key)
        if known and time.time() - known[2] < 3600:
            self.remote_type, self.tls, self._unsure = known[0], known[1], True
            return
        self._unsure = False
        if self.remote_type == "HTTPS":
            try:
                s = socket.create_connection((self.remote_ip, self.remote_port), timeout=5)
            except OSError as e:
                self.tls = True
                return self._not_reached(e)
            try:
                self._tls_wrap(s).close()
                self.tls = True
                return
            except ssl.SSLCertVerificationError as e:
                self.tls = True                            # it does speak TLS, with a certificate that is not valid: said when it is used
                print(f"[ProxyBridge] The proxy's certificate is not valid: {e}")
                return
            except (ssl.SSLError, OSError, EOFError):
                # Not TLS: a plain HTTP proxy that was labelled HTTPS, which is common.  It says something else, stays silent, or hangs up (Windows calls that
                # "reset" or "aborted", as it comes).  Its login travels unencrypted, as with every HTTP proxy, and the person is told (diagnostics -> notice).
                self.stats["notice"] = "This proxy is a plain HTTP proxy, not an HTTPS one: its login is sent unencrypted."
            self.remote_type = "HTTP"
        if self.remote_type.startswith("SOCKS4"):
            return
        try:
            s = socket.create_connection((self.remote_ip, self.remote_port), timeout=5)
        except OSError as e:
            return self._not_reached(e)
        try:
            # Send a SOCKS5 greeting
            s.sendall(b"\x05\x02\x00\x02")
            s.settimeout(3 if "SOCKS" in self.remote_type else 1.5)      # an HTTP proxy usually waits for more: do not hold up the launch
            resp = s.recv(2)
            if resp and resp[0] == 0x05:
                # Server answered with SOCKS5 version byte — it's a SOCKS5 proxy
                if self.remote_type != "SOCKS5":
                    print(f"[ProxyBridge] Auto-detected SOCKS5 (was configured as {self.remote_type})")
                self.remote_type = "SOCKS5"
            elif resp and (resp.startswith(b"HTTP") or resp.startswith(b"HT") or resp.startswith(b"\r\n") or resp.startswith(b"<!")):
                # Server explicitly responded with HTTP
                if "SOCKS" in self.remote_type:
                    print(f"[ProxyBridge] Auto-detected HTTP proxy (was configured as {self.remote_type})")
                self.remote_type = "HTTP"
            else:
                # Ambiguous or no response to probe: retain user-configured protocol
                pass
        except Exception as e:
            print(f"[ProxyBridge] Protocol detection failed ({e}), using configured: {self.remote_type}")
        finally:
            try:
                s.close()
            except OSError:
                pass

    def _not_reached(self, error):
        """It could not be asked, so it is taken for what the person called it, and asked again as soon as something does not fit."""
        print(f"[ProxyBridge] Protocol detection failed ({error}), using configured: {self.remote_type}")
        self._unsure = True

    # ── Remote socket ────────────────────────────────────────────

    def _tls_wrap(self, sock):
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2          # (Python's own rule since 3.10; said here so that nothing on this PC can lower it)
        try:
            return ctx.wrap_socket(sock, server_hostname=self.remote_ip)
        except Exception:
            sock.close()
            raise

    def _open_remote(self):
        """A connection to the remote proxy (TLS when the proxy speaks TLS), 15 s time limit still set."""
        try:
            s = socket.create_connection((self.remote_ip, self.remote_port), timeout=self.connect_timeout)
        except socket.gaierror:
            raise UpstreamError("unreachable", f"the proxy's name {self.remote_ip} could not be found")
        except (socket.timeout, TimeoutError):
            raise UpstreamError("unreachable", "the proxy did not answer in time")
        except ConnectionRefusedError:
            raise UpstreamError("unreachable", "the proxy refused the connection (wrong port, or it is switched off)")
        except OSError as e:
            raise UpstreamError("unreachable", f"the proxy could not be reached ({e.strerror or e})")
        s.settimeout(self.connect_timeout)
        if self.tls:
            try:
                return self._tls_wrap(s)
            except ssl.SSLCertVerificationError:
                raise UpstreamError("protocol", "the HTTPS proxy's certificate is not valid, so the login was not sent")
            except (ssl.SSLError, OSError) as e:
                raise UpstreamError("protocol", 'the proxy does not answer encrypted, and it is set to "Encrypted only", so its login was not sent' if self.tls_only
                                    else f"no secure connection to the HTTPS proxy ({e})")
        return s

    # ── Traffic ──────────────────────────────────────────────────

    def _tally(self, down, up):
        """`down` bytes came from the remote proxy, `up` bytes went to it."""
        with self._traffic_lock:
            self.traffic[0] += down
            self.traffic[1] += up
            tell = self._meter
        self._report(tell, down, up)

    @staticmethod
    def _report(tell, down, up):
        if tell is None or not (down or up):
            return
        try:
            tell(down, up)
        except Exception as e:                         # a page must never fail because its bytes could not be counted
            print(f"[ProxyBridge] The traffic could not be counted: {e}")

    def set_meter(self, tell):
        """tell(down, up) hears about all traffic, exactly once: at once what was counted so far, then every new piece."""
        with self._traffic_lock:
            self._meter = tell
            down, up = self.traffic
        self._report(tell, down, up)

    def _say(self, remote, data):
        """Send something to the remote proxy while the connection is being set up."""
        remote.sendall(data)
        self._tally(0, len(data))

    def note_result(self, error=None):
        """Remember how the last connection through the remote proxy went (shown in the dashboard; never a password)."""
        if error is None:
            self.stats["connected"] += 1
            if not self.tls_only:
                self._SPOKEN[self._spoken_key] = (self.remote_type, self.tls, time.time())
            if self.stats["last_error"] and self.stats["last_error"]["kind"] != "target":
                self.stats["last_error"] = None                     # it works again
            return
        self.stats["failed"] += 1
        self.stats["last_error"] = {"kind": getattr(error, "kind", "unreachable"), "text": str(error)[:200], "at": int(time.time())}

    def stop(self):
        self.running = False
        for step in ('shutdown', 'close'):              # shutdown wakes the thread that waits in accept(), so the port is really closed
            try:
                getattr(self.server_socket, step)(*((socket.SHUT_RDWR,) if step == 'shutdown' else ()))
            except Exception:
                pass

    # ── Accept Loop ──────────────────────────────────────────────

    def _accept_loop(self):
        while self.running:
            try:
                client, addr = self.server_socket.accept()
                t = threading.Thread(target=self._handle_client, args=(client,), daemon=True)
                t.start()
            except Exception:
                break

    # ── Client Handler ───────────────────────────────────────────

    def _handle_client(self, client):
        """One connection of the browser to us.  CONNECT host:port asks for a tunnel (everything encrypted).  A page without https comes as "GET http://host/path", and the
        browser sends one request after the other on the same connection, as it would to the website itself.  Each of them is looked at and rewritten, and the connection behind the
        proxy stays open with it: so a website sees the connections and the header lines of a Chrome that talks to it directly."""
        raw, remote, leads_to = b"", None, None
        try:
            while True:
                client.settimeout(15)                      # a silent local client must not hold a thread forever
                while b"\r\n\r\n" not in raw:
                    chunk = client.recv(4096)
                    if not chunk or len(raw) + len(chunk) > 65536:
                        return
                    raw += chunk

                raw, presented = self._take_proxy_authorization(raw)
                if self._is_origin_form(raw):
                    self._handle_direct_request(client, raw)
                    return
                if self.auth_token and not self._credentials_ok(presented):
                    self._wait_for_extension()
                    self.stats["challenged"] += 1
                    self._note_host(raw, 0)
                    client.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\n"
                                   b"Proxy-Authenticate: Basic realm=\"GhostCore\"\r\n"
                                   b"Content-Length: 0\r\nConnection: close\r\n\r\n")
                    return
                if self.auth_token:
                    self.stats["authenticated"] += 1
                    self._note_host(raw, 1)
                client.settimeout(None)

                head, _, rest = raw.partition(b"\r\n\r\n")
                parts = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
                method, url = parts[0].upper(), parts[1] if len(parts) > 1 else "/"
                tunnel = method == "CONNECT"
                host, port, path = (*self._parse_host_port(url, 443), "") if tunnel else self._parse_url(url)
                if self.refuse_local and is_local_address(host):
                    self._refuse(client, raw, method, host)
                    return

                to_website = tunnel or "SOCKS" in self.remote_type              # else the proxy itself gets the request, with the whole address in it
                again, wanted = remote is not None, (host, port) if to_website else None
                if again and (tunnel or leads_to != wanted):                    # (Chrome keeps a connection for one website, other programs may not)
                    remote.close()
                    again = False
                if not again:
                    remote = self._connect_through_remote(host, port) if to_website else self._connect_raw_remote()
                    if remote is None:
                        client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                        return
                    remote, early = remote if to_website else (remote, b"")      # what the other side already said together with the proxy's answer
                    leads_to = wanted
                if tunnel:
                    client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                    self._relay(client, remote, to_client=early, to_remote=rest)
                    return
                body = RequestBody(head)
                rest, following = body.take(rest)
                try:
                    self._say(remote, self._request_head(head, method, path) + rest)
                except OSError:
                    if again:
                        return                   # the website has closed the connection in the meantime: the browser sees that and sends the request once more, on a new one
                    raise
                raw = following or self._relay(client, remote, body=body)
                if raw is None:
                    return
        except Exception as e:
            print(f"[ProxyBridge] Client handler error: {e}")
        finally:
            for s in (client, remote):
                try:
                    s.close()
                except Exception:
                    pass

    def _refuse(self, client, raw, method, host):
        """An address of this PC or network (see refuse_local).  A script gets what it would get from a closed port, nothing it could tell apart from that; a person who typed
        the address, and only a page that is being opened, gets the reason."""
        self.stats["refused"] = (f"A page asked for {host[:80]}, an address of this PC or of a private network, and did not get it. "
                                 "If this profile is meant to use a private network, allow it in the profile (step Network).")
        if method == "GET" and b"\r\nupgrade-insecure-requests: 1" in raw.partition(b"\r\n\r\n")[0].lower():
            page = (REFUSED_PAGE % html.escape(host[:200])).encode("utf-8")
            client.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/html; charset=utf-8\r\nCache-Control: no-store\r\nConnection: close\r\n"
                           b"Content-Length: " + str(len(page)).encode() + b"\r\n\r\n" + page)
        elif method == "CONNECT":
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")

    # ── Remote Connection ────────────────────────────────────────

    def open_through(self, target_host, target_port):
        """One connection to target_host:target_port through the remote proxy: (socket, bytes already received).  Raises UpstreamError."""
        if self.remote_type.startswith("SOCKS4"):
            return self._connect_via_socks4(target_host, target_port)
        if "SOCKS" in self.remote_type:
            return self._connect_via_socks5(target_host, target_port)
        return self._connect_via_http_proxy(target_host, target_port)

    def _connect_through_remote(self, target_host, target_port):
        """open_through for the browser: remembers how it went; None when it failed."""
        try:
            try:
                out = self.open_through(target_host, target_port)
            except UpstreamError as e:
                if e.kind != "protocol" or not self._unsure:
                    raise
                self._SPOKEN.pop(self._spoken_key, None)               # what was remembered or guessed is wrong: ask (again), once
                self.remote_type, self.tls = self._spoken_key[0], False
                self._auto_detect_protocol()
                out = self.open_through(target_host, target_port)
            self.note_result()
            return out
        except Exception as e:
            self.note_result(e)
            print(f"[ProxyBridge] Remote connection error: {e}")
            return None

    def _connect_raw_remote(self):
        """Connection to the remote proxy itself (for forwarding plain http:// requests)."""
        try:
            s = self._open_remote()
            self.note_result()
            return s
        except Exception as e:
            self.note_result(e)
            print(f"[ProxyBridge] Raw connect error: {e}")
            return None

    # ── SOCKS4 / SOCKS4a ─────────────────────────────────────────

    def _connect_via_socks4(self, target_host, target_port):
        """SOCKS4a: a host name goes to the proxy as a name (never looked up here).  SOCKS4 has no password, only a user id."""
        s = self._open_remote()
        try:
            host = target_host.strip("[]")
            try:
                addr, name = socket.inet_pton(socket.AF_INET, host), b""
            except OSError:
                if ":" in host:
                    raise UpstreamError("target", "a SOCKS4 proxy cannot reach IPv6 addresses")
                addr = b"\x00\x00\x00\x01"
                name = (host.encode("idna") if not host.isascii() else host.encode("ascii")) + b"\x00"
            self._say(s, b"\x04\x01" + struct.pack("!H", target_port) + addr + self.username.encode("utf-8") + b"\x00" + name)
            resp = self._recv_exact(s, 8)
            if resp is None or resp[0] != 0x00:
                raise UpstreamError("protocol", "the proxy does not speak SOCKS4")
            if resp[1] != 0x5A:
                raise UpstreamError("login" if resp[1] in (0x5C, 0x5D) else "target", f"the SOCKS4 proxy refused the connection (code {resp[1]:#x})")
        except (socket.timeout, TimeoutError):
            s.close()
            raise UpstreamError("silent", "the proxy accepts the connection but does not answer")
        except ConnectionError:
            s.close()
            raise UpstreamError("protocol", "the proxy hung up while the connection was being set up")
        except Exception:
            s.close()
            raise
        s.settimeout(None)
        return s, b""

    # ── SOCKS5 ───────────────────────────────────────────────────

    def _connect_via_socks5(self, target_host, target_port):
        """Full SOCKS5 connection with auth + CONNECT to target."""
        s = self._open_remote()
        try:
            # Step 1: Greeting — offer auth methods
            self._say(s, b"\x05\x02\x00\x02" if self.has_login else b"\x05\x01\x00")      # NO_AUTH (+ USER_PASS)
            resp = self._recv_exact(s, 2)
            if resp is None or resp[0] != 0x05:
                raise UpstreamError("protocol", "the proxy does not answer like a SOCKS5 proxy (greeting failed)")

            # Step 2: Authenticate if server chose USERNAME/PASSWORD (0x02)
            if resp[1] == 0x02:
                if not self.has_login:
                    raise UpstreamError("login", "the proxy wants a user name and password, and none is saved")
                user_bytes, pass_bytes = self.username.encode("utf-8"), self.password.encode("utf-8")
                if len(user_bytes) > 255 or len(pass_bytes) > 255:
                    raise UpstreamError("login", "the proxy login is longer than SOCKS5 allows (255 characters)")
                self._say(s, bytes([0x01, len(user_bytes)]) + user_bytes + bytes([len(pass_bytes)]) + pass_bytes)
                auth_resp = self._recv_exact(s, 2)
                if auth_resp is None or auth_resp[1] != 0x00:
                    raise UpstreamError("login", "the proxy refused the user name or password (SOCKS5 authentication rejected)")
            elif resp[1] == 0xFF:
                raise UpstreamError("login", "the proxy refused every way of logging in" + ("" if self.has_login else " (it probably needs a user name and password)"))

            # Step 3: CONNECT request
            self._socks5_connect(s, target_host, target_port)
        except (socket.timeout, TimeoutError):
            s.close()
            raise UpstreamError("silent", "the proxy accepts the connection but does not answer")
        except ConnectionError:
            s.close()
            raise UpstreamError("protocol", "the proxy hung up while the connection was being set up")
        except Exception:
            s.close()
            raise
        s.settimeout(None)
        return s, b""

    def _socks5_connect(self, s, host, port):
        """Send SOCKS5 CONNECT command for host:port. Returns True on success."""
        # Build CONNECT request
        host = host.strip("[]")
        try:
            # strict dotted-quad IPv4 (inet_aton would also accept things like "123" or "127.1")
            addr_bytes = socket.inet_pton(socket.AF_INET, host)
            req = b"\x05\x01\x00\x01" + addr_bytes + struct.pack("!H", port)
        except (socket.error, OSError):
            try:
                addr_bytes = socket.inet_pton(socket.AF_INET6, host)
                req = b"\x05\x01\x00\x04" + addr_bytes + struct.pack("!H", port)
            except (socket.error, OSError):
                # Domain name: the proxy resolves it, never this computer
                host_bytes = host.encode("idna") if not host.isascii() else host.encode("ascii")
                if not 0 < len(host_bytes) < 256:
                    raise Exception("SOCKS5: host name is empty or too long")
                req = b"\x05\x01\x00\x03" + bytes([len(host_bytes)]) + host_bytes + struct.pack("!H", port)

        self._say(s, req)

        # Read response: at least 4 bytes header
        resp = self._recv_exact(s, 4)
        if resp is None or resp[0] != 0x05:
            raise UpstreamError("target", "SOCKS5 CONNECT: the proxy closed the connection")
        if resp[1] != 0x00:
            error_codes = {
                1: "general failure", 2: "connection not allowed",
                3: "network unreachable", 4: "host unreachable",
                5: "connection refused", 6: "TTL expired",
                7: "command not supported", 8: "address type not supported"
            }
            msg = error_codes.get(resp[1], f"unknown error {resp[1]}")
            raise UpstreamError("target", f"SOCKS5 CONNECT failed: {msg}")

        # Consume the rest of the response (bound address)
        atyp = resp[3]
        if atyp == 0x01:    # IPv4
            self._recv_exact(s, 4 + 2)
        elif atyp == 0x03:  # Domain
            domain_len_bytes = self._recv_exact(s, 1)
            if domain_len_bytes:
                self._recv_exact(s, domain_len_bytes[0] + 2)
        elif atyp == 0x04:  # IPv6
            self._recv_exact(s, 16 + 2)

        return True

    # ── HTTP Proxy ───────────────────────────────────────────────

    def _connect_via_http_proxy(self, target_host, target_port):
        """HTTP CONNECT tunnel through an HTTP(S) proxy with optional auth."""
        s = self._open_remote()
        try:
            shown = f"[{target_host}]" if ":" in target_host and not target_host.startswith("[") else target_host
            connect_req = f"CONNECT {shown}:{target_port} HTTP/1.1\r\nHost: {shown}:{target_port}\r\n"
            if self.has_login:
                creds = base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")).decode("utf-8")
                connect_req += f"Proxy-Authorization: Basic {creds}\r\n"
            self._say(s, (connect_req + "\r\n").encode("utf-8"))

            response = b""
            while b"\r\n\r\n" not in response:
                chunk = s.recv(4096)
                if not chunk:
                    raise UpstreamError("protocol", "HTTP proxy: connection closed during CONNECT")
                self._tally(len(chunk), 0)
                response += chunk
                if len(response) > 65536:
                    raise UpstreamError("protocol", "HTTP proxy: endless answer to CONNECT")
            head, _, early = response.partition(b"\r\n\r\n")
            status_line = head.split(b"\r\n")[0].decode("utf-8", errors="replace")
            status_parts = status_line.split()
            if len(status_parts) < 2 or not status_parts[0].upper().startswith("HTTP/"):
                raise UpstreamError("protocol", "the proxy does not answer like an HTTP proxy")
            if not status_parts[1].startswith("2"):
                code = status_parts[1]
                if code == "407":
                    raise UpstreamError("login", "the proxy refused the user name or password (HTTP 407)" if self.has_login
                                        else "the proxy wants a user name and password (HTTP 407)")
                if code in ("402", "403", "429"):
                    raise UpstreamError("login", f"the proxy refused to connect (HTTP {code}): often an expired plan, a used-up quota or an address that is not allowed")
                raise UpstreamError("target", f"HTTP proxy CONNECT rejected: {status_line[:120]}")
        except (socket.timeout, TimeoutError):
            s.close()
            raise UpstreamError("silent", "the proxy accepts the connection but does not answer")
        except ConnectionError:
            s.close()
            raise UpstreamError("protocol", "the proxy hung up while the connection was being set up")
        except Exception:
            s.close()
            raise
        s.settimeout(None)
        return s, early

    # ── Helpers ──────────────────────────────────────────────────

    def _recv_exact(self, s, n):
        """Receive exactly n bytes from the remote proxy (while the connection is being set up)."""
        buf = b""
        while len(buf) < n:
            chunk = s.recv(n - len(buf))
            if not chunk:
                return None
            self._tally(len(chunk), 0)
            buf += chunk
        return buf

    HALF_CLOSED_WAIT = 20.0        # seconds without a byte after one side has finished sending
    RELAY_BUFFER = 512 * 1024      # per direction; a slow side only stops the side that fills it

    def _relay(self, client, remote, to_client=b"", to_remote=b"", body=None):
        """Copy both directions until both sides are done, and close them.  Each direction has its own buffer, so a slow upload does not hold up the
        download on the same connection, and a side that has finished sending can still receive the rest.
        `body`: the RequestBody the client is sending.  What comes after it is the client's next request: its beginning is returned, and both sides stay open."""
        peer, following = {client: remote, remote: client}, None
        out = {client: bytearray(to_client), remote: bytearray(to_remote)}       # waiting to be written TO that socket
        finished, shut, watched = set(), set(), {}
        down = up = 0                          # counted here, told in larger pieces: a video stream passes this loop thousands of times
        told = time.time()
        sel = selectors.DefaultSelector()
        try:
            for s in (client, remote):
                s.setblocking(False)
                try:
                    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
                except OSError:
                    pass
            last = time.time()
            while self.running:
                if down + up > 262144 or ((down or up) and time.time() - told > 2.0):
                    self._tally(down, up)
                    down, up, told = 0, 0, time.time()
                for s in (client, remote):
                    if peer[s] in finished and not out[s] and s not in shut:
                        shut.add(s)
                        if not isinstance(s, ssl.SSLSocket):
                            try:
                                s.shutdown(socket.SHUT_WR)
                            except OSError:
                                pass
                    want = (selectors.EVENT_READ if s not in finished and len(out[peer[s]]) < self.RELAY_BUFFER else 0) | (selectors.EVENT_WRITE if out[s] else 0)
                    if want != watched.get(s, 0):
                        if not watched.get(s, 0):
                            sel.register(s, want)
                        elif not want:
                            sel.unregister(s)
                        else:
                            sel.modify(s, want)
                        watched[s] = want
                if len(finished) == 2 and not out[client] and not out[remote]:
                    return
                if not watched[client] and not watched[remote]:
                    return
                if finished and time.time() - last > self.HALF_CLOSED_WAIT:
                    return
                for key, mask in sel.select(1.0 if finished or down or up else 5.0):          # (what was not counted yet: soon, also while the connection rests)
                    s = key.fileobj
                    if mask & selectors.EVENT_WRITE and out[s]:
                        try:
                            sent = s.send(out[s])
                            del out[s][:sent]
                            if s is remote:
                                up += sent
                            last = time.time()
                        except (BlockingIOError, ssl.SSLWantReadError, ssl.SSLWantWriteError):
                            pass
                    if mask & selectors.EVENT_READ:
                        try:
                            while True:
                                data = s.recv(131072)
                                if not data:
                                    finished.add(s)
                                    break
                                if s is client and body is not None:
                                    data, rest = body.take(data)
                                    if rest:
                                        if remote in finished:
                                            return None                      # too late: the website has closed it, and the browser asks again on a new connection
                                        for side in (client, remote):
                                            side.settimeout(30)
                                        remote.sendall(bytes(out[remote]) + data)
                                        client.sendall(out[client])
                                        up += len(out[remote]) + len(data)
                                        following = rest
                                        return following
                                out[peer[s]] += data
                                if s is remote:
                                    down += len(data)
                                last = time.time()
                                if not (isinstance(s, ssl.SSLSocket) and s.pending()):       # TLS may hold more than the socket shows
                                    break
                        except (BlockingIOError, ssl.SSLWantReadError, ssl.SSLWantWriteError):
                            pass
        except (OSError, ValueError, KeyError):
            pass
        finally:
            if down or up:
                self._tally(down, up)
            sel.close()
            for s in (client, remote) if following is None else ():
                try:
                    s.close()
                except OSError:
                    pass
        return following

    # ── Extension check-in (see READY_PATH) ──────────────────────

    @staticmethod
    def _is_origin_form(raw):
        """True for 'GET /path HTTP/1.1' (a request made TO the bridge), false for proxy requests (CONNECT or absolute URI)."""
        first = raw.split(b"\r\n", 1)[0].split(b" ")
        return len(first) >= 2 and first[1].startswith(b"/")

    def _handle_direct_request(self, client, raw):
        """The only thing the bridge serves as a web server: the extension's check-in.  It needs the per-launch secret."""
        try:
            first = raw.split(b"\r\n", 1)[0].split(b" ")
            path = first[1].decode("latin-1")
            supplied = b""
            for line in raw.split(b"\r\n\r\n", 1)[0].split(b"\r\n")[1:]:
                if line.lower().startswith(b"x-ghostcore-token:"):
                    supplied = line.split(b":", 1)[1].strip()
            good = bool(self.auth_token) and path.split("?", 1)[0] == self.READY_PATH and \
                hmac.compare_digest(supplied, self.auth_token.encode("utf-8"))
            if good:
                self.mark_ready("extension")
                client.sendall(b"HTTP/1.1 204 No Content\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n")
            else:
                client.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        finally:
            try:
                client.close()
            except OSError:
                pass

    def mark_ready(self, via):
        """Somebody who can answer our login challenge is up: the extension ('extension', its ping) or the browser's
        DevTools connection ('devtools', see cdp_supervisor)."""
        now = round(time.time() - self.created_at, 2)
        if via == "extension":
            if self.ready_event.is_set():
                return
            self.stats["extension_after"] = now
            if self.stats["ready_after"] is None:
                self.stats["ready_after"], self.stats["ready_via"] = now, "extension"
            self.ready_event.set()
            held = f"; {self.stats['waited']} request(s) were held until then" if self.stats["waited"] else ""
            print(f"[ProxyBridge] extension checked in {now} s after the bridge started{held}", flush=True)
        else:
            if self.devtools_event.is_set():
                return
            self.stats["devtools_after"] = now
            if self.stats["ready_after"] is None:
                self.stats["ready_after"], self.stats["ready_via"] = now, "devtools"
            self.devtools_event.set()
            print(f"[ProxyBridge] the DevTools login handler is ready {now} s after the bridge started", flush=True)

    def _note_host(self, raw, idx):
        """Remember which host NAMES were refused / let through (never paths, headers or credentials)."""
        try:
            first = raw.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
            if len(first) < 2:
                return
            host = self._parse_host_port(first[1], 443)[0] if first[0].upper() == "CONNECT" else self._parse_url(first[1])[0]
            host = str(host).lower()[:100]
        except Exception:
            return
        with self._hosts_lock:
            row = self._host_counts.get(host)
            if row is None:
                if len(self._host_counts) >= 200:
                    return
                row = self._host_counts[host] = [0, 0]
            row[idx] += 1

    def _wait_for_extension(self):
        """Hold a request that has no login until the extension is up (at most ready_wait seconds; once the DevTools login
        handler is up, at most devtools_grace more)."""
        if self.ready_wait <= 0 or self.ready_event.is_set():
            return
        self.stats["waited"] += 1
        end = time.time() + self.ready_wait
        devtools_seen = None
        while True:
            now = time.time()
            if now >= end:
                return
            if self.devtools_event.is_set():
                if devtools_seen is None:
                    devtools_seen = now
                if now - devtools_seen >= self.devtools_grace:
                    return
            if self.ready_event.wait(0.1):
                return

    def _watchdog(self):
        if not self.running or not self.auth_token:
            return
        if self.stats["extension_after"] is None and not self.stats["never_ready_logged"]:
            self.stats["never_ready_logged"] = True
            if self.devtools_event.is_set():
                print("[ProxyBridge] WARNING: the GhostCore extension did not report in within "
                      f"{self.ready_wait + 3:.0f} s of the launch. The browser logs in to this bridge over DevTools, so pages load, but "
                      "the extension's own protections (page-level spoofing) may not be active. Check chrome://extensions in that "
                      "profile and that your Chromium build allows --load-extension.", flush=True)
            else:
                print("[ProxyBridge] WARNING: neither the GhostCore extension nor the DevTools login handler reported in within "
                      f"{self.ready_wait + 3:.0f} s of the launch. Without one of them the browser cannot answer the bridge's login and will show "
                      "a 'proxy requires a username and password' box. Check that the extension loaded (chrome://extensions in that "
                      "profile) and that your Chromium build allows --load-extension. Workaround: set GHOSTCORE_BRIDGE_AUTH=0 "
                      "(any program on this PC can then use the local bridge).", flush=True)

    def diagnostics(self):
        with self._hosts_lock:
            never = sorted(h for h, (refused, passed) in self._host_counts.items() if refused and not passed)[:12]
        return {"extensionReady": self.stats["extension_after"] is not None, "extensionCheckedInAfterSeconds": self.stats["extension_after"],
                "loginHandlerReady": self.ready_event.is_set() or self.devtools_event.is_set(), "loginHandlerReadyAfterSeconds": self.stats["ready_after"],
                "readyVia": self.stats["ready_via"],
                "challenged": self.stats["challenged"], "authenticated": self.stats["authenticated"],
                "heldForExtension": self.stats["waited"], "authEnabled": bool(self.auth_token),
                "connected": self.stats["connected"], "failed": self.stats["failed"], "lastError": self.stats["last_error"], "notice": " ".join(n for n in (self.stats["notice"], self.stats["refused"]) if n),
                "traffic": list(self.traffic),
                "hostsNeverAnswered": never}

    def _request_head(self, head, method, path):
        """The first lines of a plain request, as the other side has to get them.  A website behind a SOCKS proxy: only the path, and "Connection" where a browser that is told to
        use a proxy writes "Proxy-Connection", in the same place.  An HTTP proxy: as the browser wrote it, with the proxy's login."""
        lines = head.split(b"\r\n")
        if "SOCKS" in self.remote_type:
            lines[0] = f"{method} {path} HTTP/1.1".encode("latin-1")
            own = any(line.lower().startswith(b"connection:") for line in lines)
            lines = [line[6:] if line.lower().startswith(b"proxy-connection:") else line for line in lines if not (own and line.lower().startswith(b"proxy-connection:"))]
        elif self.has_login:
            at = next((i for i, line in enumerate(lines) if line.lower().startswith(b"proxy-connection:")), len(lines) - 1)
            lines.insert(at + 1, b"Proxy-Authorization: Basic " + base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")))
        return b"\r\n".join(lines) + b"\r\n\r\n"

    @staticmethod
    def _take_proxy_authorization(raw):
        """Remove the client's Proxy-Authorization header (it is for this bridge only and must never reach the
        upstream proxy or the destination site) and return (request_without_it, header_value_or_None)."""
        head, sep, tail = raw.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        kept, presented = [lines[0]], None
        for line in lines[1:]:
            if line.lower().startswith(b"proxy-authorization:"):
                presented = line.split(b":", 1)[1].strip()
            else:
                kept.append(line)
        return b"\r\n".join(kept) + sep + tail, presented

    def _credentials_ok(self, presented):
        if not presented:
            return False
        try:
            scheme, _, b64 = presented.partition(b" ")
            if scheme.lower() != b"basic":
                return False
            supplied = base64.b64decode(b64.strip())
        except Exception:
            return False
        expected = b"ghostcore:" + self.auth_token.encode("utf-8")
        return hmac.compare_digest(supplied, expected)

    @staticmethod
    def _parse_host_port(target, default_port=443):
        """Parse 'host:port', '[ipv6]:port' or a bare host.  IPv6 literals come back without their brackets."""
        target = target.strip()
        if target.startswith("["):
            end = target.find("]")
            if end > 0:
                host = target[1:end]
                rest = target[end + 1:]
                if rest.startswith(":") and rest[1:].isdigit():
                    return host, int(rest[1:])
                return host, default_port
        if target.count(":") == 1:
            h, p = target.rsplit(":", 1)
            try:
                return h, int(p)
            except ValueError:
                return target, default_port
        return target, default_port

    @staticmethod
    def _parse_url(url):
        """Parse http://host:port/path into (host, port, path)."""
        if "://" in url:
            url = url.split("://", 1)[1]
        if "/" in url:
            host_part, path = url.split("/", 1)
            path = "/" + path
        else:
            host_part = url
            path = "/"
        host, port = ProxyBridge._parse_host_port(host_part, 80)
        return host, port, path


def start_local_proxy_tunnel(ptype, ip, port, username="", password="", auth_token="", private_network=False, tls_only=False):
    """Start a local HTTP proxy bridge and return (bridge, local_port)."""
    bridge = ProxyBridge(ptype, ip, int(port), username, password, auth_token, private_network=private_network, tls_only=tls_only)
    local_port = bridge.start()
    return bridge, local_port
