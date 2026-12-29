"""Profiles with a password: everything their browser stored is encrypted while the browser is closed.  For a PC that others use too, and for a laptop that gets lost.

In the folder of all profiles:
    <profile id>.vault    the browser's folder as one encrypted file.  Its head holds the key, locked with the password.
    <profile id>.key      only while the profile is open and until it is encrypted again: the same key, sealed for this Windows account (DPAPI).  With it GhostCore encrypts the folder
                          once the browser is closed, also after a crash or a power cut, without asking for the password.

The order of the steps leaves one complete copy at every moment:
    closing     folder -> .vault.new -> read back and compared -> takes the place of .vault -> the folder is deleted -> .key is deleted
    opening     .key is written, .vault is unpacked into a folder beside it, and only the complete one gets the real name.  The old .vault stays until the next one is complete.
So a folder that is there together with its .key is always the newest state, and whatever was interrupted is simply done again.  A folder without .key beside a .vault belongs to neither:
it is put aside, never taken for the profile.

Nobody gets in without the password: GhostCore does not know it and cannot set a new one.

The file: START, 4 bytes length, the head (JSON), then blocks of 4 bytes length and content.  A block is compressed (zlib) and encrypted (AES-256-GCM) with its number and whether it is the
last one, so nothing can be changed, moved or cut off unnoticed.  In the blocks: for each file 4 bytes length, {"path", "size", "time"} and the content; at the end {"files", "bytes"}.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import struct
import time
import zlib

import sealed_file
import secure_store
from profile_move import _walk, long_path

START = b'GhostCore vault 1\n'
BLOCK = 1 << 20
MOST_HEAD = 1 << 16
SHORTEST = 8
KEEP_FREE = 256 << 20                              # so much room stays on the disk
# What the browser makes anew by itself (small letters, below the folder and below Default), and the caches with the pages it loaded: not worth the time, and not left on the disk either
_LEAVE = {'cache', 'code cache', 'gpucache', 'dawncache', 'dawngraphitecache', 'dawnwebgpucache', 'graphitedawncache', 'shadercache', 'grshadercache', 'shared dictionary', 'blob_storage',
          'crashpad', 'browsermetrics', 'component_crx_cache', 'extensions_crx_cache', 'optimization_guide_model_store', 'ghostcore_ext'}


class VaultError(Exception):
    """A problem worth showing to the person as it is."""


def _text(data):
    return base64.b64encode(data).decode('ascii')


def _again(work, *args, tries=12):
    """Right after the browser has closed, Windows or a virus scanner can still hold a file for a moment."""
    for left in range(tries, 0, -1):
        try:
            return work(*args)
        except PermissionError:
            if left == 1:
                raise
            time.sleep(0.5)


def _well(rel):
    """Does this path stay in the folder it is unpacked in?"""
    return all(p not in ('', '.', '..') and not (os.name == 'nt' and re.search(r'[\\:]', p)) for p in rel.split('/'))


def _files(folder):
    for rel, path, size in _walk(folder):
        parts = rel.lower().split('/')
        if not _well(rel):
            raise VaultError(f'"{path}" has a name that cannot be kept.')
        if parts[0] not in _LEAVE and not (parts[0] == 'default' and len(parts) > 2 and parts[1] in _LEAVE):
            yield rel, path, size


# ---------------------------------------------------------------------------------------------- the key
def record_for(password, key):
    """What goes into the head of the file: the key, locked with the password."""
    salt, iv, rounds = sealed_file.new_salt(), secrets.token_bytes(sealed_file.IV_BYTES), sealed_file.ROUNDS
    return {'rounds': rounds, 'salt': _text(salt), 'key': _text(iv + sealed_file.encrypt(sealed_file.key_of(password, salt, rounds), iv, key))}


def key_from(record, password):
    """The key, or None when this is not the password."""
    try:
        salt, box, rounds = base64.b64decode(record['salt'], validate=True), base64.b64decode(record['key'], validate=True), int(record['rounds'])
        if not 1 <= rounds <= sealed_file.MOST_ROUNDS:
            raise ValueError
    except (KeyError, TypeError, ValueError) as e:
        raise VaultError('The encrypted file of this profile is damaged.') from e
    n = sealed_file.IV_BYTES
    return sealed_file.decrypt(sealed_file.key_of(password, salt, rounds), box[:n], box[n:])


# ---------------------------------------------------------------------------------------------- the file
def _iv(number, last):
    return struct.pack('>QI', number, 1 if last else 0)


def _content_key(key, mark):
    return hmac.new(key, b'GhostCore vault content' + mark, hashlib.sha256).digest()             # (another one for each file, so a number never counts twice for the same key)


def _plain(folder):
    count = total = 0
    for rel, path, size in _files(folder):
        head = json.dumps({'path': rel, 'size': size, 'time': os.stat(long_path(path)).st_mtime_ns}).encode('utf-8')
        yield struct.pack('>I', len(head)) + head
        with _again(open, long_path(path), 'rb') as f:
            left = size
            while left:
                data = f.read(min(BLOCK, left))
                if not data:
                    raise VaultError(f'"{os.path.basename(path)}" changed while it was read.')
                left -= len(data)
                yield data
        count, total = count + 1, total + size
    head = json.dumps({'files': count, 'bytes': total}).encode('utf-8')
    yield struct.pack('>I', len(head)) + head


def write(folder, target, record, key):
    """Encrypt what is in `folder` into the new file `target`, and make sure that it can be opened again.  Returns how many files there are."""
    mark, digest, waiting, number = secrets.token_bytes(32), hashlib.sha256(), bytearray(), 0
    head, inner = json.dumps(dict(record, mark=_text(mark))).encode('utf-8'), _content_key(key, mark)
    size = sum(s for _r, _p, s in _files(folder)) if os.path.isdir(folder) else 0
    if shutil.disk_usage(os.path.dirname(target)).free < size + KEEP_FREE:
        raise VaultError(f'There is not enough room on the disk: {size // 1048576 + 1} MB are needed for a moment.')
    with open(target, 'wb') as f:
        def block(data, last):
            nonlocal number
            sealed = sealed_file.encrypt(inner, _iv(number, last), zlib.compress(bytes(data), 1))
            f.write(struct.pack('>I', len(sealed)) + sealed)
            number += 1
        f.write(START + struct.pack('>I', len(head)) + head)
        for data in _plain(folder) if os.path.isdir(folder) else [struct.pack('>I', 23) + b'{"files":0, "bytes": 0}']:
            digest.update(data)
            waiting += data
            while len(waiting) > BLOCK:
                block(waiting[:BLOCK], False)
                del waiting[:BLOCK]
        block(waiting, True)
        f.flush()
        os.fsync(f.fileno())
    again = hashlib.sha256()
    for data in _blocks(target, key):
        again.update(data)
    if again.digest() != digest.digest():
        raise VaultError('The encrypted file could not be read back as it was written.')


def read_record(path):
    """(the head of a file, where its blocks begin)"""
    try:
        with open(path, 'rb') as f:
            if f.read(len(START)) != START:
                raise ValueError
            length = struct.unpack('>I', f.read(4))[0]
            if length > MOST_HEAD:
                raise ValueError
            record = json.loads(f.read(length).decode('utf-8'))
            if not isinstance(record, dict):
                raise ValueError
            return record, f.tell()
    except (ValueError, struct.error) as e:
        raise VaultError('The encrypted file of this profile is damaged.') from e


def _blocks(path, key):
    """The plain blocks, each only after it was found unchanged."""
    record, begin = read_record(path)
    damaged = VaultError('The encrypted file of this profile is damaged.')
    try:
        inner = _content_key(key, base64.b64decode(record['mark'], validate=True))
    except (KeyError, TypeError, ValueError) as e:
        raise damaged from e
    with open(path, 'rb') as f:
        end, number, last = f.seek(0, os.SEEK_END), 0, False
        f.seek(begin)
        while not last:
            head = f.read(4)
            size = struct.unpack('>I', head)[0] if len(head) == 4 else 0
            if not 0 < size <= 2 * BLOCK:
                raise damaged
            sealed, last = f.read(size), f.tell() == end
            data = sealed_file.decrypt(inner, _iv(number, last), sealed)
            if data is None:
                raise damaged
            yield zlib.decompress(data)
            number += 1


def unpack(path, folder, key):
    """Everything in the file `path`, into the new folder `folder`."""
    waiting, blocks, files, total = bytearray(), _blocks(path, key), 0, 0

    def take(n):
        while len(waiting) < n:
            data = next(blocks, None)
            if data is None:
                raise VaultError('The encrypted file of this profile is damaged.')
            waiting.extend(data)
        part = bytes(waiting[:n])
        del waiting[:n]
        return part
    os.makedirs(long_path(folder))
    while True:
        head = json.loads(take(struct.unpack('>I', take(4))[0]).decode('utf-8'))
        if 'files' in head:
            if (head['files'], head['bytes']) != (files, total) or waiting or next(blocks, None) is not None:
                raise VaultError('The encrypted file of this profile is damaged.')
            return files
        if not _well(head['path']):
            raise VaultError('The encrypted file of this profile is damaged.')
        place = os.path.join(folder, *head['path'].split('/'))
        os.makedirs(long_path(os.path.dirname(place)), exist_ok=True)
        left = head['size']
        with open(long_path(place), 'wb') as f:
            while left:
                part = take(min(left, len(waiting) or min(left, BLOCK)))
                f.write(part)
                left -= len(part)
        os.utime(long_path(place), ns=(head['time'], head['time']))
        files, total = files + 1, total + head['size']


# ---------------------------------------------------------------------------------------------- the profiles
class Vaults:
    """All vaults below one folder.  The caller sees to it that nobody else touches a profile at the same time (server.profile_lock)."""

    def __init__(self, base, log=lambda text: None):
        self.base, self.log = base, log

    def path(self, pid, kind='.vault'):
        return os.path.join(self.base, pid + kind)

    def has(self, pid):
        """Does this profile have a password?"""
        return os.path.exists(self.path(pid)) or os.path.exists(self.path(pid, '.key'))

    def held(self):
        """The profiles whose data lies open, or has to be encrypted again."""
        try:
            return sorted(name[:-4] for name in os.listdir(self.base) if name.endswith('.key'))
        except OSError:
            return []

    def all(self):
        """{id: size in bytes of its file}"""
        try:
            return {name[:-6]: os.path.getsize(os.path.join(self.base, name)) for name in os.listdir(self.base) if name.endswith('.vault')}
        except OSError:
            return {}

    def _held(self, pid):
        """(what goes into the head, the key) from .key, or (None, None)."""
        try:
            with open(self.path(pid, '.key'), encoding='utf-8') as f:
                stored = json.load(f)
            key = base64.b64decode(secure_store.reveal_secret(stored['key']), validate=True)
            return (stored['record'], key) if len(key) == 32 and isinstance(stored['record'], dict) else (None, None)
        except (OSError, ValueError, KeyError, TypeError):
            return None, None

    def _hold(self, pid, record, key):
        path, sealed = self.path(pid, '.key'), secure_store.seal_key(_text(key))
        with open(path + '.new', 'w', encoding='utf-8') as f:
            json.dump({'record': {k: record[k] for k in ('rounds', 'salt', 'key')}, 'key': sealed}, f)
            f.flush()
            os.fsync(f.fileno())
        _again(os.replace, path + '.new', path)

    def key(self, pid, password):
        """The key of this profile, or None when this is not its password."""
        try:
            record = read_record(self.path(pid))[0]
        except FileNotFoundError:
            record = self._held(pid)[0]
            if record is None:
                raise VaultError('The key of this profile is gone.') from None
        return key_from(record, password)

    def set(self, pid, password):
        """Give a profile a password.  What it has stored is encrypted by the next close()."""
        if self.has(pid):
            raise VaultError('This profile has a password already.')
        key = secrets.token_bytes(32)                            # a random one: the password only opens it
        self._hold(pid, record_for(password, key), key)

    def open(self, pid, folder, key):
        """Decrypt the profile into its folder.  The caller asked for the password (key())."""
        path, held = self.path(pid), self._held(pid)[1]
        if held is not None and os.path.isdir(folder):
            return                                               # it was not encrypted yet: this is the newest state
        if not os.path.exists(path):
            return                                               # nothing was ever stored
        if os.path.isdir(folder):
            aside = os.path.join(self.base, f'_aside_{pid}_{int(time.time())}')
            os.rename(folder, aside)
            self.log(f'[Password] There was a folder beside the encrypted data of {pid}. It does not belong to it, and is now called {os.path.basename(aside)}.')
        self._hold(pid, read_record(path)[0], key)
        doing = os.path.join(self.base, f'_opening_{secrets.token_hex(6)}')
        try:
            unpack(path, doing, key)
            _again(os.rename, long_path(doing), long_path(folder))
        except BaseException:
            shutil.rmtree(long_path(doing), ignore_errors=True)
            _again(os.remove, self.path(pid, '.key'))
            raise

    def close(self, pid, folder, erase):
        """Encrypt the profile and delete its folder with erase(folder).  Returns False when it does not have to be encrypted."""
        record, key = self._held(pid)
        if key is None:
            return False
        path = self.path(pid)
        if os.path.isdir(folder) or not os.path.exists(path):
            write(folder, path + '.new', record, key)
            _again(os.replace, path + '.new', path)
            if os.path.isdir(folder):
                erase(folder)
        _again(os.remove, self.path(pid, '.key'))
        return True

    def change(self, pid, old, new):
        """Another password for the same data.  False when `old` is not the password."""
        key = self.key(pid, old)
        if key is None:
            return False
        record, path = record_for(new, key), self.path(pid)
        if os.path.exists(path):
            stored, begin = read_record(path)
            head = json.dumps(dict(record, mark=stored['mark'])).encode('utf-8')
            with open(path, 'rb') as source, open(path + '.new', 'wb') as f:
                source.seek(begin)
                f.write(START + struct.pack('>I', len(head)) + head)
                shutil.copyfileobj(source, f, BLOCK)
                f.flush()
                os.fsync(f.fileno())
            for _ in _blocks(path + '.new', key_from(record, new)):
                pass
            _again(os.replace, path + '.new', path)
        if self._held(pid)[1] is not None:
            self._hold(pid, record, key)
        return True

    def remove(self, pid, folder, password):
        """No password any more: the data lies in its folder again.  False when this is not the password."""
        key = self.key(pid, password)
        if key is None:
            return False
        self.open(pid, folder, key)
        self.forget(pid)
        return True

    def forget(self, pid):
        """Delete the encrypted data and the key for good."""
        for kind in ('.key', '.key.new', '.vault.new', '.vault'):
            if os.path.exists(self.path(pid, kind)):
                _again(os.remove, self.path(pid, kind))

    def tidy(self):
        """What a GhostCore that was killed in the middle of it left behind."""
        try:
            for name in os.listdir(self.base):
                if name.endswith(('.vault.new', '.key.new')):
                    os.remove(os.path.join(self.base, name))
        except OSError as e:
            self.log(f'[Password] {e}')
