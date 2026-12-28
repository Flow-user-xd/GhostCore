"""What leaves a browser: a stand-in for the proxy that sees everything the browser sends, a listener that plays a program of this PC, and the browser's connections as
the system lists them.  The button "Check this profile" (profile_check.py) and tests/leak_audit/run.py use the same ones.

Nothing here connects to anywhere.  The stand-in is every website at once, and names under ".test" exist nowhere: a page that loads shows that the proxy looked up its name.
"""
import json
import os
import re
import socket
import struct
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUTSIDE_PAGE = os.path.join(HERE, 'check_page', 'outside.html')
USER, PASSWORD = 'upstream-user', 'upstream-pass-do-not-print'          # the login of the stand-in; the profile's own is never used for it
BODY_LIMIT = 1 << 20
_ADDRESS = re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b|\b[0-9a-f]{1,4}(?::[0-9a-f]{0,4}){3,7}\b', re.I)


def outside_page(local_port=0, call_server='stun.leak.test:3478'):
    """The page of a website out there.  `local_port`: where a program of this PC listens (an Ear); `call_server`: the STUN server the page names."""
    with open(OUTSIDE_PAGE, encoding='utf-8') as f:
        return f.read().replace('LOCAL_PORT', str(int(local_port))).replace('CALL_SERVER', call_server)


def has_address(text):
    return bool(_ADDRESS.search(str(text)))


def _answer(body, ctype='text/html'):
    body = body.encode('utf-8')
    return (b'HTTP/1.1 200 OK\r\nContent-Type: ' + ctype.encode() + b'\r\nContent-Length: ' + str(len(body)).encode() + b'\r\nConnection: close\r\n\r\n' + body)


def _read_request(conn, data=b''):
    """(head, body) of one HTTP request."""
    while b'\r\n\r\n' not in data:
        more = conn.recv(4096)
        if not more:
            return data, b''
        data += more
    head, _, body = data.partition(b'\r\n\r\n')
    length = re.search(rb'(?im)^content-length:\s*(\d+)', head)
    wanted = min(int(length.group(1)), BODY_LIMIT) if length else 0
    while len(body) < wanted:
        more = conn.recv(min(65536, wanted - len(body)))
        if not more:
            break
        body += more
    return head, body


class StandIn:
    """Plays the proxy of a profile (kind 'http' or 'socks5') on 127.0.0.1, and every website behind it.
    `events`: what the browser wanted, in order: {kind: 'connect'|'http'|'socks', host, port, at, ...}.  `results`: what the page reported, None until it did."""

    def __init__(self, kind, local_port=0, call_server='stun.leak.test:3478'):
        self.kind, self.events, self.auth_headers, self.results = kind, [], [], None
        self.reported = threading.Event()
        self.page = outside_page(local_port, call_server)
        self.srv = socket.socket()
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(64)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()

    @property
    def address(self):
        return f"{'socks5' if self.kind == 'socks5' else 'http'}://127.0.0.1:{self.port}"

    def _loop(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._safe, args=(c,), daemon=True).start()

    def _safe(self, c):
        try:
            c.settimeout(5)
            (self._serve_http if self.kind == 'http' else self._serve_socks)(c)
        except (OSError, ValueError, IndexError):
            pass
        finally:
            try:
                c.close()
            except OSError:
                pass

    def _page_for(self, path, body):
        if path.endswith('/results'):
            self.results = json.loads(body or b'{}')
            self.reported.set()
        return _answer(self.page) if path.endswith('/page') else _answer('ok', 'text/plain')

    # ---- HTTP
    def _serve_http(self, c):
        first = c.recv(4096)
        if not first.startswith((b'CONNECT', b'GET', b'POST', b'HEAD')):
            c.sendall(b'HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n')        # answers the bridge's protocol probe
            return
        head, body = _read_request(c, first)
        for line in head.split(b'\r\n'):
            if line.lower().startswith(b'proxy-authorization:'):
                self.auth_headers.append(line.split(b':', 1)[1].strip().decode('latin1'))
        method, target = head.split(b'\r\n')[0].decode('latin1').split(' ')[:2]
        if method == 'CONNECT':
            host, _, port = target.rpartition(':')
            self.events.append({'at': time.time(), 'kind': 'connect', 'host': host.strip('[]'), 'port': int(port)})
            c.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
            time.sleep(0.2)
            return
        m = re.match(r'^[a-z]+://(\[[^\]]+\]|[^/:]+)(?::(\d+))?(/.*)?$', target, re.I)
        host = m.group(1).strip('[]') if m else ''
        path = (m.group(3) if m else '/') or '/'
        self.events.append({'at': time.time(), 'kind': 'http', 'host': host, 'port': int(m.group(2) or 80) if m else 80, 'path': path})
        c.sendall(self._page_for(path, body))

    # ---- SOCKS5
    @staticmethod
    def _exact(c, n):
        buf = b''
        while len(buf) < n:
            chunk = c.recv(n - len(buf))
            if not chunk:
                raise OSError('closed')
            buf += chunk
        return buf

    def _serve_socks(self, c):
        ver, n = self._exact(c, 2)
        methods = self._exact(c, n)
        if ver != 5:
            return
        if 2 in methods:
            c.sendall(b'\x05\x02')
            self._exact(c, 1)
            self._exact(c, self._exact(c, 1)[0])
            self._exact(c, self._exact(c, 1)[0])
            c.sendall(b'\x01\x00')
        else:
            c.sendall(b'\x05\x00')
        _, _cmd, _, atyp = self._exact(c, 4)
        if atyp == 3:
            host = self._exact(c, self._exact(c, 1)[0]).decode('latin1')
        elif atyp == 1:
            host = socket.inet_ntoa(self._exact(c, 4))
        else:
            host = socket.inet_ntop(socket.AF_INET6, self._exact(c, 16))
        port = struct.unpack('!H', self._exact(c, 2))[0]
        self.events.append({'at': time.time(), 'kind': 'socks', 'host': host, 'port': port, 'atyp': atyp})
        c.sendall(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
        head, body = _read_request(c)
        if head.startswith((b'GET', b'POST', b'HEAD')):
            c.sendall(self._page_for(head.split(b' ')[1].decode('latin1'), body))

    def hosts(self):
        return [e['host'] for e in self.events]

    def strange_logins(self):
        """Names in proxy logins that are not the stand-in's: the bridge's own login must never travel on."""
        import base64
        out = []
        for header in self.auth_headers:
            try:
                user = base64.b64decode(header.split(' ', 1)[1]).decode().split(':', 1)[0]
            except Exception:
                user = '?'
            if user != USER:
                out.append(user)
        return out

    def close(self):
        try:
            self.srv.close()
        except OSError:
            pass


class Ear:
    """A program of this PC that no website may talk to.  `own`: on 127.0.0.1, where only a connection that says something counts (every Chromium first connects and then decides
    whether the page may talk); otherwise on this PC's address in its network, where any connection from the browser is a direct one.  `used`: False makes one that hears nothing."""

    def __init__(self, own=False, used=True):
        self.ip, self.port, self.hits, self.srv, self.own = None, 0, 0, None, own
        if not used:
            return
        try:
            if own:
                ip = '127.0.0.1'
            else:
                probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                probe.connect(('10.255.255.255', 1))
                ip = probe.getsockname()[0]
                probe.close()
                if ip.startswith('127.'):
                    return
            self.srv = socket.socket()
            self.srv.bind((ip, 0))
            self.srv.listen(8)
            self.ip, self.port = ip, self.srv.getsockname()[1]
            threading.Thread(target=self._loop, daemon=True).start()
        except OSError:
            self.ip = None

    def _loop(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            if self.own:
                threading.Thread(target=self._listen, args=(c,), daemon=True).start()
                continue
            self.hits += 1
            t = threading.Timer(2.5, c.close)          # keep it open a moment so the list of connections can show it
            t.daemon = True
            t.start()

    def _listen(self, c):
        try:
            c.settimeout(5)
            if c.recv(1):
                self.hits += 1
        except OSError:
            pass
        c.close()

    def close(self):
        if self.srv:
            self.srv.close()


# ---------------------------------------------------------------------------------------------- the browser's own log
def names_looked_up(path):
    """The names a browser asked this PC (the system or a DNS server) about, from the log it wrote with --log-net-log.  Only complete once the browser has been closed."""
    with open(path, encoding='utf-8', errors='replace') as f:
        text = f.read()
    try:
        log = json.loads(text)
    except ValueError:                                                     # it was ended by force: the last line is missing
        log = json.loads(text.rstrip().rstrip(',') + ']}')
    kinds = {number: name for name, number in log['constants']['logEventTypes'].items()}
    asked = {'HOST_RESOLVER_MANAGER_JOB': 'host', 'DNS_TRANSACTION': 'hostname'}
    names = {str((e.get('params') or {}).get(asked.get(kinds.get(e['type'], ''), ''), '')) for e in log['events']}
    return sorted({re.sub(r'^\w+://|:\d+$|\.$', '', n) for n in names if n})


# ---------------------------------------------------------------------------------------------- connections, as the system lists them
def tree_pids(root, parents):
    """`root` and everything it started, from {process: its parent}."""
    kids = {}
    for pid, parent in parents.items():
        kids.setdefault(parent, []).append(pid)
    out, todo = set(), [root]
    while todo:
        p = todo.pop()
        if p not in out:
            out.add(p)
            todo.extend(kids.get(p, []))
    return out


def _is_loopback(ip):
    return ip.startswith('127.') or ip in ('::1', '0.0.0.0', '::') or ip.lower().startswith('::ffff:127.')


class _Linux:
    @staticmethod
    def parents():
        out = {}
        for name in os.listdir('/proc'):
            if name.isdigit():
                try:
                    with open(f'/proc/{name}/stat') as f:
                        out[int(name)] = int(f.read().rsplit(')', 1)[1].split()[1])
                except (OSError, ValueError, IndexError):
                    pass
        return out

    @staticmethod
    def _address(text):
        """'0100007F' or the 32 digits of an IPv6 address, as /proc writes them (every 4 bytes backwards)."""
        raw = bytes.fromhex(text)
        raw = b''.join(raw[i:i + 4][::-1] for i in range(0, len(raw), 4))
        return socket.inet_ntop(socket.AF_INET if len(raw) == 4 else socket.AF_INET6, raw)

    @classmethod
    def connections(cls, pids):
        """[(kind, address:port at the other end)] of these processes: connected sockets only, TCP and UDP."""
        inodes = set()
        for pid in pids:
            try:
                for fd in os.listdir(f'/proc/{pid}/fd'):
                    try:
                        m = re.match(r'socket:\[(\d+)\]', os.readlink(f'/proc/{pid}/fd/{fd}'))
                    except OSError:
                        continue
                    if m:
                        inodes.add(m.group(1))
            except OSError:
                pass
        found = []
        for kind in ('tcp', 'tcp6', 'udp', 'udp6'):
            try:
                with open(f'/proc/net/{kind}') as f:
                    rows = [row.split() for row in f.read().splitlines()[1:]]
            except OSError:
                continue
            for cols in rows:
                if len(cols) < 10 or cols[9] not in inodes or (kind.startswith('tcp') and cols[3] == '0A'):        # 0A: listening
                    continue
                address, port = cols[2].split(':')
                if int(port, 16):
                    found.append((kind, cls._address(address), int(port, 16)))
        return found


class _Windows:
    @staticmethod
    def parents():
        import ctypes
        from ctypes import wintypes

        class Entry(ctypes.Structure):                                      # PROCESSENTRY32W
            _fields_ = [('size', wintypes.DWORD), ('usage', wintypes.DWORD), ('pid', wintypes.DWORD), ('heap', ctypes.c_size_t), ('module', wintypes.DWORD),
                        ('threads', wintypes.DWORD), ('parent', wintypes.DWORD), ('priority', wintypes.LONG), ('flags', wintypes.DWORD), ('name', wintypes.WCHAR * 260)]
        k = ctypes.windll.kernel32
        k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        snapshot = k.CreateToolhelp32Snapshot(2, 0)                          # TH32CS_SNAPPROCESS
        if snapshot in (None, wintypes.HANDLE(-1).value):
            raise OSError('Windows gave no list of its processes')
        out, entry = {}, Entry()
        entry.size = ctypes.sizeof(Entry)
        try:
            more = k.Process32FirstW(snapshot, ctypes.byref(entry))
            while more:
                out[int(entry.pid)] = int(entry.parent)
                more = k.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            k.CloseHandle(snapshot)
        return out

    @staticmethod
    def _table(family):
        """The rows of Windows' TCP table (GetExtendedTcpTable, every connection with its process), as raw bytes."""
        import ctypes
        from ctypes import wintypes
        call = ctypes.windll.iphlpapi.GetExtendedTcpTable
        size, buffer = wintypes.DWORD(0), None
        for _ in range(6):                                                  # (it grows while one looks)
            code = call(buffer, ctypes.byref(size), False, family, 5, 0)    # TCP_TABLE_OWNER_PID_ALL
            if code == 0 and buffer is not None:
                return buffer.raw
            if code not in (0, 122):                                        # ERROR_INSUFFICIENT_BUFFER
                raise OSError(f'Windows gave no list of its connections (error {code})')
            size = wintypes.DWORD(size.value + 4096)
            buffer = ctypes.create_string_buffer(size.value)
        raise OSError('Windows gave no list of its connections')

    @classmethod
    def connections(cls, pids):
        found = []
        for family, kind, row in ((2, 'tcp', '<I4sI4sII'), (23, 'tcp6', '<16sII16sIIII')):          # AF_INET, AF_INET6
            raw, length = cls._table(family), struct.calcsize(row)
            for i in range(struct.unpack_from('<I', raw)[0]):
                at = 4 + i * length
                if at + length > len(raw):
                    break
                cols = struct.unpack_from(row, raw, at)
                state, address, port, pid = (cols[0], cols[3], cols[4], cols[5]) if family == 2 else (cols[6], cols[3], cols[5], cols[7])
                if pid in pids and state != 2 and port:                      # 2: listening
                    found.append((kind, socket.inet_ntop(socket.AF_INET if family == 2 else socket.AF_INET6, address), socket.ntohs(port & 0xffff)))
        return found


class Connections:
    """Looks again and again, while a browser runs, which connections it has to anywhere but this PC itself.  `seen`: ['tcp 203.0.113.7:443', ...].
    `works`: the list showed at least one connection of this browser (it always has some to GhostCore).  Where it shows none, an empty `seen` means nothing.
    `root_pid`: the browser's process, or a function that says which one it is (None while it is not started yet)."""

    def __init__(self, root_pid, every=0.2):
        self.root_pid, self.every, self.seen, self.works, self._stop = root_pid, every, [], False, threading.Event()
        self._system = _Windows if sys.platform == 'win32' else _Linux

    def _look(self):
        root = self.root_pid() if callable(self.root_pid) else self.root_pid
        for kind, address, port in self._system.connections(tree_pids(root, self._system.parents())) if root else ():
            self.works = True
            text = f'{kind} {address}:{port}'
            if not _is_loopback(address) and text not in self.seen:
                self.seen.append(text)

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self):
        while not self._stop.is_set():
            try:
                self._look()
            except OSError:                                                 # no list right now: try again
                pass
            except Exception:                                               # none at all on this system: say so rather than "nothing was seen"
                self.works = False
                return
            self._stop.wait(self.every)

    def stop(self):
        self._stop.set()
