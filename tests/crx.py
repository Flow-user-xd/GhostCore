"""Extension files for the tests: signed like the ones of the Chrome Web Store, with a key made for this purpose alone, and a small store that hands them out."""
import hashlib
import http.server
import io
import json
import struct
import threading
import zipfile

# An RSA key of 1024 bits that protects nothing: it exists to sign test files.
N = 0xe5af6fc95a8436fb3b91dfcaad31a87e7f6272300297d3f58039e4aa418af45509a4267dc52442532600167b8a6befc3ea1ff8879f12863c8aa1e3d2722a55839c6bed501d2cf52dade5374fdeb4159a3b0a19c76fdfebfa944bb3415f0d1dfc0e7cda9933217b0a97afb85dd8b3e2988f50b77f94a736e8089abcc629d3f931  # noqa: E501
D = 0xd1b81e99fbcc3d67a83cc9da85c991cfef0034c3219b002e69a672e402749e2407699abbbc061f894c69481e058608a71a5f96ce3eb0eb60dc347590f22d3565fb50cfb80d1091ec6f7752e3f5679541568ef436066ab689ff5228405232e846d20826cbe3f7e3a681821beac21f6fa100381a5113f4b82c3b38cad10dae8401  # noqa: E501


def _der(tag, content):
    size = len(content)
    if size < 128:
        return bytes([tag, size]) + content
    more = size.to_bytes((size.bit_length() + 7) // 8, 'big')
    return bytes([tag, 0x80 | len(more)]) + more + content


def _number(n):
    return _der(2, n.to_bytes(n.bit_length() // 8 + 1, 'big'))


KEY = _der(0x30, bytes.fromhex('300d06092a864886f70d0101010500') + _der(3, b'\0' + _der(0x30, _number(N) + _number(65537))))
ID = ''.join(chr(ord('a') + int(c, 16)) for c in hashlib.sha256(KEY).hexdigest()[:32])


def _field(number, content):
    def varint(n):
        out = b''
        while True:
            out += bytes([(n & 0x7F) | (0x80 if n > 127 else 0)])
            n >>= 7
            if not n:
                return out
    return varint(number << 3 | 2) + varint(len(content)) + content


def archive(manifest, files=()):
    """A .zip with an extension in it."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('manifest.json', json.dumps({'manifest_version': 3, 'version': '1.0', **manifest}))
        for name, content in dict(files).items():
            z.writestr(name, content)
    return out.getvalue()


def signed(data, own=None):
    """The .crx (version 3) of a .zip.  `own`: another id written into it than the one of the key."""
    head = _field(1, own or hashlib.sha256(KEY).digest()[:16])
    text = b'CRX3 SignedData\x00' + struct.pack('<I', len(head)) + head + data
    proof = b'\x00\x01' + b'\xff' * (128 - 3 - 51) + b'\x00' + bytes.fromhex('3031300d060960864801650304020105000420') + hashlib.sha256(text).digest()
    signature = pow(int.from_bytes(proof, 'big'), D, N).to_bytes(128, 'big')
    header = _field(2, _field(1, b'another key') + _field(2, b'x')) + _field(2, _field(1, KEY) + _field(2, signature)) + _field(10000, head)
    return b'Cr24' + struct.pack('<II', 3, len(header)) + header + data


class Store:
    """`has`: id -> the file, or a number: the status it answers with.  `url` is what GHOSTCORE_EXTENSION_STORE_URL wants."""

    def __init__(self):
        store = self
        self.has, self.asked = {}, []

        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                store.asked.append((self.path, self.headers.get('User-Agent')))
                if self.path.startswith('/blob/'):
                    status, body = 200, store.has.get(self.path[6:], b'')
                else:
                    ext_id = self.path.split('id=')[1].split('&')[0]
                    status, body = (302, b'') if isinstance(store.has.get(ext_id), bytes) else (store.has.get(ext_id, 204), b'')
                self.send_response(status)
                if status == 302:
                    self.send_header('Location', f'/blob/{ext_id}')
                if status != 204:
                    self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        self._web = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Answer)
        threading.Thread(target=self._web.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self._web.server_address[1]}/crx?v={{version}}&id={{id}}'

    def close(self):
        self._web.shutdown()
        self._web.server_close()
