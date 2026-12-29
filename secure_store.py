"""
GhostCore secret storage.

Proxy logins used to sit in profiles.json / proxies.json as plain text. On Windows they are
now sealed with DPAPI (CryptProtectData), which ties them to the current Windows user account:
another user, another PC or a copied-off file cannot read them.  That goes for the password, for
the user name (it often holds a customer number) and for the seller's link that gives a proxy a
new address (it holds a key).

Design rules (this protects data, so it is deliberately conservative):
  * Every protect() is verified by decrypting the result again; if that does not round-trip
    the plain text is kept, so a broken backend can never lock you out of a password.
  * Values that cannot be decrypted (other PC / other user) are returned unchanged and are
    never re-encrypted or overwritten.
  * Old plain-text files keep working and are upgraded in place the next time they are saved
    (or at server start).
  * On non-Windows systems nothing is encrypted; values stay as they are and a warning is logged.

What this does NOT protect against: malware already running as the same Windows user (it can
call DPAPI too). It protects files at rest: backups, cloud-sync folders, stolen/copied folders,
accidental git commits.
"""
import base64
import copy
import json
import os
import sys
import time

PREFIX = 'ghostcore-dpapi:v1:'
_ENTROPY = b'GhostCore.proxy-secret.v1'   # app-specific salt; not a secret
_SECRET_KEYS = ('password', 'username', 'rotateUrl')


# --------------------------------------------------------------------------- backends
class _DpapiBackend:
    name = 'dpapi'

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.c_void_p)]

        self._ctypes = ctypes
        self._blob = DATA_BLOB
        crypt32 = ctypes.WinDLL('crypt32', use_last_error=True)
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR, ctypes.POINTER(DATA_BLOB),
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DATA_BLOB)]
        crypt32.CryptProtectData.restype = wintypes.BOOL
        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.POINTER(DATA_BLOB),
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DATA_BLOB)]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        self._crypt32 = crypt32
        self._kernel32 = kernel32

    def _call(self, protect, data):
        ctypes = self._ctypes
        in_buf = ctypes.create_string_buffer(data, len(data))
        blob_in = self._blob(len(data), ctypes.cast(in_buf, ctypes.c_void_p))
        ent_buf = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
        blob_ent = self._blob(len(_ENTROPY), ctypes.cast(ent_buf, ctypes.c_void_p))
        blob_out = self._blob()
        CRYPTPROTECT_UI_FORBIDDEN = 0x1
        if protect:
            ok = self._crypt32.CryptProtectData(ctypes.byref(blob_in), 'GhostCore', ctypes.byref(blob_ent), None, None,
                    CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
        else:
            ok = self._crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, ctypes.byref(blob_ent), None, None,
                    CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
        if not ok:
            raise OSError(f'DPAPI call failed (error {ctypes.get_last_error()})')
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            self._kernel32.LocalFree(blob_out.pbData)

    def protect(self, data: bytes) -> bytes:
        return self._call(True, data)

    def unprotect(self, data: bytes) -> bytes:
        return self._call(False, data)


_backend = None
_backend_checked = False
_backend_error = ''
_backend_failed_at = 0.0
_RETRY_AFTER = 2.0          # seconds: a failed self-test is repeated after this long, so one bad moment is not permanent
# What was sealed or opened before is not asked again: the lists are read many times a minute, and a save that changes nothing leaves the file as it was.
_plain_of, _sealed_of, _MOST_KEPT = {}, {}, 20000


def _keep(plain, sealed):
    if len(_plain_of) >= _MOST_KEPT:
        _plain_of.clear()
        _sealed_of.clear()
    _plain_of[sealed], _sealed_of[plain] = plain, sealed


def _get_backend():
    """DPAPI on Windows if (and only if) it passes a live self-test; otherwise None.
    A success is kept for the life of the process.  A failure is remembered (see last_error) but tried again after a
    couple of seconds: a one-off failure at start-up used to switch encryption off until the next restart."""
    global _backend, _backend_checked, _backend_error, _backend_failed_at
    if _backend is not None:
        return _backend
    if _backend_checked and (sys.platform != 'win32' or time.time() - _backend_failed_at < _RETRY_AFTER):
        return None
    _backend_checked = True
    if sys.platform != 'win32':
        _backend_error = 'not running on Windows'
        return None
    try:
        candidate = _DpapiBackend()
        probe = b'ghostcore-self-test-\xc3\xa9'
        if candidate.unprotect(candidate.protect(probe)) == probe:
            _backend, _backend_error = candidate, ''
        else:
            _backend_error = 'the DPAPI self-test did not round-trip'
    except Exception as e:
        _backend = None
        _backend_error = f'{type(e).__name__}: {e}'
    if _backend is None:
        _backend_failed_at = time.time()
    return _backend


def last_error() -> str:
    """Why the backend is unavailable ('' when it works).  No secrets are ever part of it."""
    return _backend_error


def _set_backend_for_tests(backend):
    """Tests inject a fake backend (object with protect/unprotect/name). Pass None to reset."""
    global _backend, _backend_checked, _backend_error, _backend_failed_at
    _backend = backend
    _backend_checked = backend is not None
    _backend_error, _backend_failed_at = '', 0.0
    _plain_of.clear()
    _sealed_of.clear()


# --------------------------------------------------------------------------- public API
def is_available() -> bool:
    return _get_backend() is not None


def backend_name() -> str:
    b = _get_backend()
    return b.name if b else 'none'


def is_protected(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def protect_secret(value):
    """Plain text -> sealed string. Anything that cannot be sealed *and verified* is returned as is."""
    if not isinstance(value, str) or value == '' or is_protected(value):
        return value
    backend = _get_backend()
    if backend is None:
        return value
    if value in _sealed_of:
        return _sealed_of[value]
    try:
        raw = value.encode('utf-8')
        blob = backend.protect(raw)
        if backend.unprotect(blob) != raw:      # opened once before it is trusted
            return value
        sealed = PREFIX + base64.b64encode(blob).decode('ascii')
        _keep(value, sealed)
        return sealed
    except Exception:
        return value


class CannotSeal(OSError):
    """Windows did not encrypt something that must never lie on the disk in plain text."""


def seal_key(value):
    """Like protect_secret, for the keys GhostCore keeps for itself (the automatic backup, an open profile with a password): sealed, or not stored at all.  A proxy login that
    cannot be sealed stays readable, because it would be lost otherwise; a key is made from a password somebody knows, so it can be asked for again.  Where Windows' encryption
    does not exist (only tests run there) nothing is refused."""
    for wait in (0, _RETRY_AFTER + 0.2):
        if wait:
            time.sleep(wait)                      # one bad moment is not the end
        sealed = protect_secret(value)
        if is_protected(sealed) or sys.platform != 'win32':
            return sealed
    raise CannotSeal('Windows could not encrypt a key just now, so nothing was stored. Please try again.')


def reveal_secret(value):
    """Sealed string -> plain text. Plain text passes through; undecryptable values stay unchanged."""
    if not is_protected(value):
        return value
    if value in _plain_of:
        return _plain_of[value]
    backend = _get_backend()
    if backend is None:
        return value
    try:
        blob = base64.b64decode(value[len(PREFIX):].encode('ascii'), validate=True)
        plain = backend.unprotect(blob).decode('utf-8')
        _keep(plain, value)
        return plain
    except Exception:
        return value


def _walk(obj, fn):
    if isinstance(obj, dict):
        for key, val in list(obj.items()):
            if key in _SECRET_KEYS and isinstance(val, str):
                obj[key] = fn(val)
            else:
                _walk(val, fn)
    elif isinstance(obj, list):
        for item in obj:
            _walk(item, fn)
    return obj


def protect_all(data):
    """Return a deep copy of ``data`` with every secret field sealed (input is not modified)."""
    return _walk(copy.deepcopy(data), protect_secret)


def reveal_all(data):
    """Decrypt every secret field in place and return ``data``."""
    return _walk(data, reveal_secret)


def count_plaintext(data) -> int:
    n = 0

    def _count(v):
        nonlocal n
        if isinstance(v, str) and v != '' and not is_protected(v):
            n += 1
        return v
    _walk(copy.deepcopy(data), _count)
    return n


def _only_sealed(before, after, secret=False) -> bool:
    """Is the only difference that plain logins are sealed now, and does each of them open again to what it was?  A value that was sealed before
    (the password, by a version that did not seal user names yet; or on another PC, so that it cannot be opened here) has to be the very same text."""
    if isinstance(before, dict):
        return isinstance(after, dict) and before.keys() == after.keys() and all(_only_sealed(v, after[k], k in _SECRET_KEYS) for k, v in before.items())
    if isinstance(before, list):
        return isinstance(after, list) and len(before) == len(after) and all(map(_only_sealed, before, after))
    if secret and isinstance(before, str) and before != '' and not is_protected(before):
        return is_protected(after) and reveal_secret(after) == before
    return type(before) is type(after) and before == after


def migrate_file(path, logger=None) -> str:
    """Seal plain-text logins in one JSON file. Returns 'migrated', 'clean', 'skipped' or 'failed'.

    The new file is re-read and compared with the original before it replaces the old one, so a
    failure at any step leaves the original untouched.
    """
    def log(msg):
        if logger:
            logger.info(msg)

    if not os.path.exists(path) or not is_available():
        return 'skipped'
    try:
        with open(path, 'r', encoding='utf-8') as f:
            original = json.load(f)
    except Exception:
        return 'skipped'
    if count_plaintext(original) == 0:
        return 'clean'
    tmp = path + '.migrating'
    try:
        sealed = protect_all(original)
        if count_plaintext(sealed) != 0:
            return 'failed'             # something could not be sealed; keep the original as it is
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(sealed, f, indent=2)
        with open(tmp, 'r', encoding='utf-8') as f:
            written = json.load(f)
        if not _only_sealed(original, written):
            os.remove(tmp)
            return 'failed'
        os.replace(tmp, path)
        log(f'[Secrets] Sealed stored logins in {os.path.basename(path)}')
        return 'migrated'
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return 'failed'


def load_json_revealed(path):
    """Read a JSON file and decrypt its secret fields (for scripts such as test_fingerprint.py)."""
    with open(path, 'r', encoding='utf-8') as f:
        return reveal_all(json.load(f))


if __name__ == '__main__':
    print(f'backend: {backend_name()}')
    if not is_available():
        print('DPAPI not available on this system; passwords stay as plain text.')
        sys.exit(1)
    sample = 'p@ss w0rd ✓'
    sealed = protect_secret(sample)
    ok = is_protected(sealed) and reveal_secret(sealed) == sample
    print('round trip:', 'OK' if ok else 'FAILED')
    sys.exit(0 if ok else 2)
