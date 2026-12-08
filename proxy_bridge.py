"""
GhostCore Proxy Bridge — Local HTTP CONNECT Proxy
====================================================
Chrome connects here as a plain HTTP proxy (127.0.0.1:LOCAL_PORT).
This bridge relays traffic through the remote SOCKS5/HTTP proxy,
handling username/password authentication transparently.

This is the same approach used by GoLogin, Multilogin, and AdsPower.
"""

import os
import sys
import socket
import struct
import select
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


class ProxyBridge:
    """
    Local HTTP CONNECT proxy that authenticates with a remote
    SOCKS5 or HTTP proxy on behalf of Chrome.
    """

    READY_PATH = "/ghostcore-ready"

    def __init__(self, remote_type, remote_ip, remote_port, username="", password="", auth_token="", ready_wait=None, devtools_grace=None):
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
        self.stats = {"challenged": 0, "authenticated": 0, "ready_after": None, "ready_via": None, "extension_after": None, "devtools_after": None, "waited": 0, "never_ready_logged": False}
        self._hosts_lock = threading.Lock()
        self._host_counts = {}       # host name -> [times refused, times let through]; names only, for diagnostics
        self.remote_type = str(remote_type).upper()  # "SOCKS5", "HTTP", "HTTPS"
        self.remote_ip = str(remote_ip).strip()
        self.remote_port = int(remote_port)
        self.username = str(username).strip()
        self.password = str(password).strip()
        self.server_socket = None
        self.local_port = 0
        self.running = False

    def start(self):
        # Auto-detect the actual proxy protocol before starting
        self._auto_detect_protocol()

        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_socket.bind(('127.0.0.1', 0))
        self.local_port = self.server_socket.getsockname()[1]
        self.server_socket.listen(64)
        self.running = True

        t = threading.Thread(target=self._accept_loop, daemon=True)
        t.start()
        if self.auth_token and self.ready_wait > 0:
            w = threading.Timer(self.ready_wait + 3.0, self._watchdog)
            w.daemon = True
            w.start()
        time.sleep(0.05)  # Let the listener bind
        print(f"[ProxyBridge] Listening 127.0.0.1:{self.local_port} -> {self.remote_type} {self.remote_ip}:{self.remote_port}")
        return self.local_port

    def _auto_detect_protocol(self):
        """Probe the remote proxy to determine if it is SOCKS5 or HTTP."""
        s = None
        try:
            s = socket.create_connection((self.remote_ip, self.remote_port), timeout=5)
            # Send a SOCKS5 greeting
            s.sendall(b"\x05\x02\x00\x02")
            s.settimeout(3)
            resp = s.recv(2)
            if resp and resp[0] == 0x05:
                # Server answered with SOCKS5 version byte — it's a SOCKS5 proxy
                if self.remote_type != "SOCKS5":
                    print(f"[ProxyBridge] Auto-detected SOCKS5 (was configured as {self.remote_type})")
                self.remote_type = "SOCKS5"
            elif resp and (resp.startswith(b"HTTP") or resp.startswith(b"\r\n") or resp.startswith(b"<!")):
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
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass

    def stop(self):
        self.running = False
        try:
            self.server_socket.close()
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
        """
        Chrome sends an HTTP request to us.  Two cases:
          • CONNECT host:port  →  HTTPS tunnel
          • GET http://...     →  Plain HTTP request forwarding
        """
        try:
            client.settimeout(15)                      # a silent local client must not hold a thread forever
            raw = b""
            while b"\r\n\r\n" not in raw:
                chunk = client.recv(4096)
                if not chunk:
                    client.close()
                    return
                raw += chunk
                if len(raw) > 65536:
                    client.close()
                    return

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
                client.close()
                return
            if self.auth_token:
                self.stats["authenticated"] += 1
                self._note_host(raw, 1)
            client.settimeout(None)

            first_line = raw.split(b"\r\n")[0].decode("utf-8", errors="replace")
            parts = first_line.split(" ")
            method = parts[0].upper()

            if method == "CONNECT":
                # HTTPS tunnel:  CONNECT host:port HTTP/1.1
                target = parts[1]
                host, port = self._parse_host_port(target, 443)
                remote = self._connect_through_remote(host, port)
                if remote is None:
                    client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                    client.close()
                    return
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                self._relay(client, remote)
            else:
                # Plain HTTP request  (GET http://host/path HTTP/1.1)
                # The bridge relays raw bytes, so one client connection can carry only ONE request: a second request
                # on the same connection would go to the first request's server (SOCKS) or lack the upstream login
                # (HTTP).  Ask for a fresh connection every time.
                raw = self._force_close(raw)
                if "SOCKS" in self.remote_type:
                    # SOCKS5: full handshake (greeting, login, CONNECT) to the destination, then send the request
                    url = parts[1] if len(parts) > 1 else "/"
                    host, port, path = self._parse_url(url)
                    remote = self._connect_through_remote(host, port)
                    if remote is None:
                        client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                        client.close()
                        return
                    # Rewrite the request line to use path-only
                    new_first = f"{method} {path} HTTP/1.1\r\n".encode("utf-8")
                    rest = raw.split(b"\r\n", 1)[1]
                    remote.sendall(new_first + rest)
                else:
                    # HTTP proxy: forward the full request with the upstream login added
                    remote = self._connect_raw_remote()
                    if remote is None:
                        client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                        client.close()
                        return
                    if self.username and self.password:
                        raw = self._inject_proxy_auth(raw)
                    remote.sendall(raw)

                self._relay(client, remote)

        except Exception as e:
            print(f"[ProxyBridge] Client handler error: {e}")
            try:
                client.close()
            except Exception:
                pass

    # ── Remote Connection ────────────────────────────────────────

    def _connect_through_remote(self, target_host, target_port):
        """Connect to target_host:target_port through the remote proxy."""
        try:
            if "SOCKS" in self.remote_type:
                return self._connect_via_socks5(target_host, target_port)
            else:
                return self._connect_via_http_proxy(target_host, target_port)
        except Exception as e:
            print(f"[ProxyBridge] Remote connection error: {e}")
            return None

    def _connect_raw_remote(self):
        """Raw TCP connection to the remote proxy (for forwarding)."""
        try:
            s = socket.create_connection((self.remote_ip, self.remote_port), timeout=15)
            if sys.platform == 'win32':
                try:
                    s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, 64)
                except Exception:
                    pass
            return s
        except Exception as e:
            print(f"[ProxyBridge] Raw connect error: {e}")
            return None

    # ── SOCKS5 ───────────────────────────────────────────────────

    def _connect_via_socks5(self, target_host, target_port):
        """Full SOCKS5 connection with auth + CONNECT to target."""
        s = socket.create_connection((self.remote_ip, self.remote_port), timeout=15)
        if sys.platform == 'win32':
            try:
                s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, 64)
            except Exception:
                pass
        s.settimeout(15)

        # Step 1: Greeting — offer auth methods
        if self.username and self.password:
            s.sendall(b"\x05\x02\x00\x02")   # NO_AUTH + USER_PASS
        else:
            s.sendall(b"\x05\x01\x00")        # NO_AUTH only

        resp = self._recv_exact(s, 2)
        if resp is None or resp[0] != 0x05:
            s.close()
            raise Exception("SOCKS5 greeting failed: no response")

        chosen_method = resp[1]

        # Step 2: Authenticate if server chose USERNAME/PASSWORD (0x02)
        if chosen_method == 0x02:
            if not (self.username and self.password):
                s.close()
                raise Exception("SOCKS5 server requires auth but no credentials provided")
            user_bytes = self.username.encode("utf-8")
            pass_bytes = self.password.encode("utf-8")
            auth_msg = bytes([0x01, len(user_bytes)]) + user_bytes + bytes([len(pass_bytes)]) + pass_bytes
            s.sendall(auth_msg)
            auth_resp = self._recv_exact(s, 2)
            if auth_resp is None or auth_resp[1] != 0x00:
                s.close()
                raise Exception("SOCKS5 authentication rejected")
        elif chosen_method == 0xFF:
            s.close()
            raise Exception("SOCKS5 server rejected all auth methods")

        # Step 3: CONNECT request
        try:
            self._socks5_connect(s, target_host, target_port)
        except Exception:
            s.close()
            raise

        s.settimeout(None)
        return s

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

        s.sendall(req)

        # Read response: at least 4 bytes header
        resp = self._recv_exact(s, 4)
        if resp is None or resp[0] != 0x05:
            raise Exception("SOCKS5 CONNECT: invalid response")
        if resp[1] != 0x00:
            error_codes = {
                1: "general failure", 2: "connection not allowed",
                3: "network unreachable", 4: "host unreachable",
                5: "connection refused", 6: "TTL expired",
                7: "command not supported", 8: "address type not supported"
            }
            msg = error_codes.get(resp[1], f"unknown error {resp[1]}")
            raise Exception(f"SOCKS5 CONNECT failed: {msg}")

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
        """HTTP CONNECT tunnel through an HTTP proxy with optional auth."""
        s = socket.create_connection((self.remote_ip, self.remote_port), timeout=15)
        if sys.platform == 'win32':
            try:
                s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, 64)
            except Exception:
                pass
        s.settimeout(15)

        shown = f"[{target_host}]" if ":" in target_host and not target_host.startswith("[") else target_host
        connect_req = f"CONNECT {shown}:{target_port} HTTP/1.1\r\nHost: {shown}:{target_port}\r\n"
        if self.username and self.password:
            creds = base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")).decode("utf-8")
            connect_req += f"Proxy-Authorization: Basic {creds}\r\n"
        connect_req += "\r\n"

        s.sendall(connect_req.encode("utf-8"))

        # Read the HTTP response
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = s.recv(4096)
            if not chunk:
                s.close()
                raise Exception("HTTP proxy: connection closed during CONNECT")
            response += chunk

        status_line = response.split(b"\r\n")[0].decode("utf-8", errors="replace")
        status_parts = status_line.split()
        if len(status_parts) < 2 or not status_parts[1].startswith("2"):
            s.close()
            raise Exception(f"HTTP proxy CONNECT rejected: {status_line}")

        s.settimeout(None)
        return s

    # ── Helpers ──────────────────────────────────────────────────

    def _recv_exact(self, s, n):
        """Receive exactly n bytes from socket s."""
        buf = b""
        while len(buf) < n:
            chunk = s.recv(n - len(buf))
            if not chunk:
                return None
            buf += chunk
        return buf

    def _relay(self, s1, s2):
        """High-throughput bidirectional data relay with TCP_NODELAY and optimized buffer sizes."""
        sockets = [s1, s2]
        for s in sockets:
            try:
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
            except Exception:
                pass

        try:
            while self.running:
                readable, _, errored = select.select(sockets, [], sockets, 5.0)
                if errored:
                    break
                for s in readable:
                    other = s2 if s is s1 else s1
                    data = s.recv(131072)
                    if not data:
                        return
                    other.sendall(data)
        except Exception:
            pass
        finally:
            try:
                s1.close()
            except Exception:
                pass
            try:
                s2.close()
            except Exception:
                pass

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
                "hostsNeverAnswered": never}

    @staticmethod
    def _force_close(raw):
        """Replace Connection / Proxy-Connection headers with 'Connection: close' (unless this is an Upgrade request)."""
        head, sep, tail = raw.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        if any(l.lower().startswith(b"upgrade:") for l in lines[1:]):
            return raw
        kept = [lines[0]] + [l for l in lines[1:] if not l.lower().startswith((b"connection:", b"proxy-connection:"))]
        kept.append(b"Connection: close")
        return b"\r\n".join(kept) + sep + tail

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

    def _inject_proxy_auth(self, raw_request):
        """Inject Proxy-Authorization header into raw HTTP request."""
        creds = base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")).decode("utf-8")
        header = f"Proxy-Authorization: Basic {creds}\r\n".encode("utf-8")
        # Insert before the final \r\n\r\n
        parts = raw_request.split(b"\r\n\r\n", 1)
        return parts[0] + b"\r\n" + header + b"\r\n" + (parts[1] if len(parts) > 1 else b"")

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


def start_local_proxy_tunnel(ptype, ip, port, username="", password="", auth_token=""):
    """Start a local HTTP proxy bridge and return (bridge, local_port)."""
    bridge = ProxyBridge(ptype, ip, int(port), username, password, auth_token)
    local_port = bridge.start()
    return bridge, local_port
