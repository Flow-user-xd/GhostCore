"""Encrypted backup files ("Back up all profiles", "Restore from a backup file").

    {"ghostcoreBackup": 2, "encrypted": true, "rounds": 600000, "salt": ..., "iv": ..., "data": ...}        (AES-256-GCM; the key comes from the password through PBKDF2-SHA-256)

Python brings no AES, so the system's is used: CNG on Windows (bcrypt.dll, part of every Windows), else OpenSSL's libcrypto, which Python itself needs.  Each of them has to solve a
published example before it is trusted, and a file only counts once it was opened again.
"""
import base64
import ctypes
import ctypes.util
import glob
import hashlib
import json
import os
import secrets
import sys

ROUNDS = 600_000
MOST_ROUNDS = 5_000_000             # a file that asks for more only wants to keep us busy
KEY_BYTES, IV_BYTES, TAG_BYTES, SALT_BYTES = 32, 12, 16, 16
# AES-256-GCM, test case 14 of the GCM specification: key, iv and text are zeros
EXAMPLE = bytes.fromhex('cea7403d4d606b6e074ec5d3baf39d18' 'd0d1c8a799996bf0265b98b5d48ab919')


class SealError(Exception):
    """The file could not be made or opened.  The text is a sentence for the person."""


class _Windows:
    """CNG, the encryption functions of Windows."""
    name = 'Windows'

    class _Mode(ctypes.Structure):                  # BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO
        _fields_ = [('size', ctypes.c_ulong), ('version', ctypes.c_ulong), ('nonce', ctypes.c_char_p), ('nonce_size', ctypes.c_ulong), ('more', ctypes.c_char_p), ('more_size', ctypes.c_ulong),
                    ('tag', ctypes.c_void_p), ('tag_size', ctypes.c_ulong), ('mac', ctypes.c_char_p), ('mac_size', ctypes.c_ulong), ('aad', ctypes.c_ulong), ('data', ctypes.c_ulonglong), ('flags', ctypes.c_ulong)]

    def __init__(self):
        self._dll, self._aes = ctypes.WinDLL('bcrypt'), ctypes.c_void_p()
        for name in ('BCryptOpenAlgorithmProvider', 'BCryptSetProperty', 'BCryptGenerateSymmetricKey', 'BCryptEncrypt', 'BCryptDecrypt', 'BCryptDestroyKey'):
            getattr(self._dll, name).restype = ctypes.c_ulong
        self._dll.BCryptSetProperty.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
        self._dll.BCryptGenerateSymmetricKey.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_ulong]
        for f in (self._dll.BCryptEncrypt, self._dll.BCryptDecrypt):
            f.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
        self._dll.BCryptDestroyKey.argtypes = [ctypes.c_void_p]
        self._well(self._dll.BCryptOpenAlgorithmProvider(ctypes.byref(self._aes), ctypes.c_wchar_p('AES'), None, 0))
        mode = ctypes.create_unicode_buffer('ChainingModeGCM')
        self._well(self._dll.BCryptSetProperty(self._aes, 'ChainingMode', mode, ctypes.sizeof(mode), 0))

    @staticmethod
    def _well(status):
        if status:
            raise OSError(f'CNG error {status:#x}')

    def _run(self, function, key, iv, data, tag):
        handle, out, done = ctypes.c_void_p(), ctypes.create_string_buffer(len(data) or 1), ctypes.c_ulong()
        self._well(self._dll.BCryptGenerateSymmetricKey(self._aes, ctypes.byref(handle), None, 0, key, len(key), 0))
        try:
            mode = self._Mode(nonce=iv, nonce_size=len(iv), tag=ctypes.addressof(tag), tag_size=TAG_BYTES, version=1)
            mode.size = ctypes.sizeof(mode)
            status = function(handle, data, len(data), ctypes.byref(mode), None, 0, out, len(data), ctypes.byref(done), 0)
        finally:
            self._dll.BCryptDestroyKey(handle)
        return status, out.raw[:done.value]

    def encrypt(self, key, iv, data):
        tag = ctypes.create_string_buffer(TAG_BYTES)
        status, out = self._run(self._dll.BCryptEncrypt, key, iv, data, tag)
        self._well(status)
        return out + tag.raw

    def decrypt(self, key, iv, data, tag):
        status, out = self._run(self._dll.BCryptDecrypt, key, iv, data, ctypes.create_string_buffer(tag, TAG_BYTES))
        if status == 0xC000A002:                    # STATUS_AUTH_TAG_MISMATCH
            return None
        self._well(status)
        return out


class _OpenSsl:
    """libcrypto, which comes with Python (Windows) or with the system."""
    name = 'OpenSSL'

    def __init__(self):
        self._dll = self._find()
        for name, answer, arguments in (('EVP_CIPHER_CTX_new', ctypes.c_void_p, []), ('EVP_CIPHER_CTX_free', None, [ctypes.c_void_p]), ('EVP_aes_256_gcm', ctypes.c_void_p, []),
                                        ('EVP_CIPHER_CTX_ctrl', ctypes.c_int, [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]),
                                        *[(f'EVP_{way}Init_ex', ctypes.c_int, [ctypes.c_void_p] * 3 + [ctypes.c_char_p] * 2) for way in ('Encrypt', 'Decrypt')],
                                        *[(f'EVP_{way}Update', ctypes.c_int, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]) for way in ('Encrypt', 'Decrypt')],
                                        *[(f'EVP_{way}Final_ex', ctypes.c_int, [ctypes.c_void_p] * 3) for way in ('Encrypt', 'Decrypt')]):
            f = getattr(self._dll, name)
            f.restype, f.argtypes = answer, arguments

    @staticmethod
    def _find():
        if sys.platform == 'win32':
            names = [p for folder in (os.path.join(sys.base_prefix, 'DLLs'), sys.base_prefix) for p in sorted(glob.glob(os.path.join(folder, 'libcrypto-*.dll')))]
        else:
            names = [n for n in (ctypes.util.find_library('crypto'), 'libcrypto.so.3', 'libcrypto.so.1.1') if n]
        for name in names:
            try:
                return ctypes.CDLL(name)
            except OSError:
                continue
        raise OSError('libcrypto was not found')

    def _run(self, way, key, iv, data, tag=None):
        context, out, n = self._dll.EVP_CIPHER_CTX_new(), ctypes.create_string_buffer(len(data) + 16), ctypes.c_int()
        try:
            good = getattr(self._dll, f'EVP_{way}Init_ex')(context, self._dll.EVP_aes_256_gcm(), None, key, iv) == 1
            good = good and getattr(self._dll, f'EVP_{way}Update')(context, out, ctypes.byref(n), data, len(data)) == 1
            if tag is not None:
                good = good and self._dll.EVP_CIPHER_CTX_ctrl(context, 0x11, TAG_BYTES, ctypes.create_string_buffer(tag, TAG_BYTES)) == 1
            if not good:
                raise OSError('OpenSSL refused')
            rest = ctypes.c_int()
            if getattr(self._dll, f'EVP_{way}Final_ex')(context, ctypes.byref(out, n.value), ctypes.byref(rest)) != 1:
                if tag is not None:
                    return None
                raise OSError('OpenSSL refused')
            made = ctypes.create_string_buffer(TAG_BYTES)
            if tag is None and self._dll.EVP_CIPHER_CTX_ctrl(context, 0x10, TAG_BYTES, made) != 1:
                raise OSError('OpenSSL refused')
            return out.raw[:n.value + rest.value] + (made.raw if tag is None else b'')
        finally:
            self._dll.EVP_CIPHER_CTX_free(context)

    def encrypt(self, key, iv, data):
        return self._run('Encrypt', key, iv, data)

    def decrypt(self, key, iv, data, tag):
        return self._run('Decrypt', key, iv, data, tag)


_way, _why_not = None, ''


def _works(way):
    key, iv, zeros = bytes(KEY_BYTES), bytes(IV_BYTES), bytes(16)
    wrong = EXAMPLE[16:17] + b'x' + EXAMPLE[18:]
    return way.encrypt(key, iv, zeros) == EXAMPLE and way.decrypt(key, iv, EXAMPLE[:16], EXAMPLE[16:]) == zeros and way.decrypt(key, iv, EXAMPLE[:16], wrong) is None


def _cipher():
    global _way, _why_not
    if _way is None:
        reasons = []
        for kind in ([_Windows] if sys.platform == 'win32' else []) + [_OpenSsl]:
            try:
                way = kind()
                if _works(way):
                    _way = way
                    break
                reasons.append(f'{kind.name}: the example did not come out right')
            except (OSError, AttributeError, ValueError) as e:
                reasons.append(f'{kind.name}: {e}')
        _why_not = '' if _way else '; '.join(reasons)
    if _way is None:
        raise SealError(f'This PC offers no encryption GhostCore can use ({_why_not}).')
    return _way


def available():
    """What does the encryption here ('Windows', 'OpenSSL'), or '' when nothing can."""
    try:
        return _cipher().name
    except SealError:
        return ''


def encrypt(key, iv, data):
    return _cipher().encrypt(key, iv, data)


def decrypt(key, iv, data):
    """The plain bytes, or None when the key is wrong or the data was changed."""
    return _cipher().decrypt(key, iv, data[:-TAG_BYTES], data[-TAG_BYTES:]) if len(data) >= TAG_BYTES else None


def key_of(password, salt, rounds=ROUNDS):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, rounds, KEY_BYTES)


def new_salt():
    return secrets.token_bytes(SALT_BYTES)


def seal(content, key, salt, rounds=ROUNDS):
    """The file for `content` (anything JSON can hold), as a dict.  `key`: key_of(password, salt, rounds).  It is opened again before it is given out."""
    iv, plain = secrets.token_bytes(IV_BYTES), json.dumps(content, ensure_ascii=False).encode('utf-8')
    data = encrypt(key, iv, plain)
    if decrypt(key, iv, data) != plain:
        raise SealError('The encrypted file could not be opened again, so it was not used.')
    text = lambda b: base64.b64encode(b).decode('ascii')
    return {'ghostcoreBackup': 2, 'encrypted': True, 'rounds': rounds, 'salt': text(salt), 'iv': text(iv), 'data': text(data)}


def unseal(file, password=None, key=None):
    """What is in such a file, opened with its password or directly with its key.  Raises SealError."""
    try:
        salt, iv, data = (base64.b64decode(file[name], validate=True) for name in ('salt', 'iv', 'data'))
        rounds = int(file['rounds'])
        if not (file.get('encrypted') and 1 <= rounds <= MOST_ROUNDS and len(iv) == IV_BYTES and salt):
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError):
        raise SealError('This is not an encrypted GhostCore backup.') from None
    plain = decrypt(key or key_of(password, salt, rounds), iv, data)
    if plain is None:
        raise SealError('The password is wrong, or the file is damaged.')
    return json.loads(plain.decode('utf-8'))
