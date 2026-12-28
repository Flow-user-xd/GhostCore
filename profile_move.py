"""One profile, whole, in one file: to take it to another PC (or to keep it).

What is in it: the profile's settings with the proxy login, its cookies, and what websites and extensions stored in its browser (local storage, databases, history, bookmarks,
site permissions).  What is not, because it is tied to one PC or one Windows account: passwords that are saved in the browser itself, open tabs, certificates, and what websites were
allowed to do with this PC's files, devices and network.  Caches are left out.

Windows encrypts cookies for the account they were made in, so the files cannot simply be copied: the browser itself hands them out and takes them in (cookie_ops.py).  All other
files are copied while the browser is closed.  An extension that was installed inside the browser would be thrown out on another PC (the list of extensions is sealed with the
PC's own number), so it travels as a folder and is loaded from there; it keeps its id, and with it its data.

The dashboard encrypts the stream with the person's password before it becomes a file, and decrypts it on the other PC; this module only sees the plain stream:

    GhostCore profile 1\\n, then records: 4 bytes length of the head, the head (JSON), and `size` bytes of content; everything together compressed (zlib)
    {"kind": "about", "size": n}                                    JSON: the profile, the version of the engine, what follows
    {"kind": "cookies", "size": n}                                  JSON: a list as cookie_ops.export_cookies() makes it
    {"kind": "extension", "of": 0, "path": "manifest.json", ...}    a file of about['extensions'][0]
    {"kind": "file", "path": "Default/History", "size": n}
    {"kind": "end", "size": 0, "files": n, "bytes": n}
"""
import base64
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import time
import zlib

START = b'GhostCore profile 1\n'
BLOCK = 1 << 20
MOST_FILES, MOST_BYTES = 300_000, 40 * 1024 ** 3
MOST_ABOUT, MOST_COOKIES, MOST_SETTINGS, MOST_HEAD = 8 << 20, 128 << 20, 64 << 20, 64 << 10
KEEP_FREE = 1024 ** 3                              # so much room stays on the disk
EXTENSIONS_FOLDER = 'moved_extensions'

# Folders and files of Default that stay behind (small letters).  Caches; what only this PC can read; what the browser makes anew by itself.
_LEAVE_FOLDERS = {
    'cache', 'code cache', 'gpucache', 'dawncache', 'dawngraphitecache', 'dawnwebgpucache', 'graphitedawncache', 'shadercache', 'grshadercache', 'shared dictionary', 'blob_storage',
    'sessions', 'sessions_encrypted', 'sync data', 'clientcertificates', 'gcm store', 'extensions', 'extension rules', 'extension scripts', 'extension state',
    'autofillaimodelcache', 'optimization_guide_hint_cache_store', 'optimization_guide_model_store', 'segmentation platform', 'jumplisticons', 'jumplisticonsmostvisited',
    'jumplisticonsrecentclosed', 'web applications', 'network/device bound sessions', 'commerce_subscription_db', 'discounts_db', 'discount_infos_db', 'parcel_tracking_db', 'chrome_cart_db'}
_LEAVE_FILES = re.compile(r'(network/)?cookies(-.*)?|(network/)?device bound sessions(-.*)?|login data.*|secure preferences|servercertificate(-.*)?|extension cookies(-.*)?'
                          r'|safe browsing cookies(-.*)?|(.*/)?lock|(.*/)?log(\.old)?|.*\.tmp|google profile\.ico')
_ODD_NAMES = re.compile(r'(con|prn|aux|nul|com\d|lpt\d)(\..*)?', re.I)
# Settings of the browser that belong to the PC (folders with the name of the Windows user, programs a website may start), or that nobody should bring in from outside
_LEAVE_SETTINGS = (('download', 'default_directory'), ('savefile', 'default_directory'), ('selectfile', 'last_directory'), ('printing',), ('proxy',), ('protection',), ('extensions', 'settings'),
                   ('protocol_handler',), ('webrtc',), ('devtools', 'file_system_paths'))
# Permissions of websites for the files, devices and network of one PC: on another PC they would open what the person there never allowed
_LEAVE_PERMISSIONS = re.compile(r'(file_system|usb|hid|serial|bluetooth|smart_card|direct_sockets|(local|loopback|private|insecure_private)_network|web_printing|web_app|sub_apps|controlled_frame)(_.*)?')
SETTINGS = 'Default/Preferences'


class MoveError(Exception):
    """A problem worth showing to the person as it is."""


# ---------------------------------------------------------------------------------------------- which files
def long_path(path):
    """Windows takes paths of more than 260 characters only in this form; websites with long names make such files."""
    path = os.path.abspath(path)
    return path if sys.platform != 'win32' or path.startswith('\\\\') else '\\\\?\\' + path


def safe(rel):
    """A path that stays inside the folder it is unpacked in, on every system: 'a/b/c'."""
    parts = rel.split('/') if isinstance(rel, str) else []
    return bool(parts) and len(rel) < 1000 and all(p and p not in ('.', '..') and len(p) < 256 and p == p.rstrip('. ') and not re.search(r'[\x00-\x1f<>:"\\|?*]', p)
                                                   and not _ODD_NAMES.fullmatch(p) for p in parts)


def wanted(rel):
    """Does this file of the browser's folder travel?  `rel`: 'Default/IndexedDB/...'."""
    head, _, rest = rel.partition('/')
    rest = rest.lower()
    folders = rest.split('/')[:-1]
    first = rest.split('/')[0]
    if not (rest if first == 'network' else first).isascii():
        return False                                   # (the browser's own names are plain letters: this one only looks like one of them, and Windows may take it for the same)
    return head == 'Default' and bool(rest) and not any('/'.join(folders[:n]) in _LEAVE_FOLDERS for n in (1, 2)) and not _LEAVE_FILES.fullmatch(rest)


def _walk(folder):
    """(relative path with '/', full path, size) of every ordinary file below; links are not followed."""
    waiting = [('', folder)]
    while waiting:
        before, here = waiting.pop()
        for e in sorted(os.scandir(long_path(here)), key=lambda e: e.name):
            rel = before + e.name
            if e.is_symlink() or (hasattr(e, 'is_junction') and e.is_junction()):
                continue
            if e.is_dir(follow_symlinks=False):
                waiting.append((rel + '/', os.path.join(here, e.name)))
            elif e.is_file(follow_symlinks=False):
                yield rel, os.path.join(here, e.name), e.stat(follow_symlinks=False).st_size


def files_of(user_data_dir):
    """[(relative path, full path, size)] of what travels."""
    start = os.path.join(user_data_dir, 'Default')
    if not os.path.isdir(start):
        return []
    return sorted((f'Default/{rel}', path, size) for rel, path, size in _walk(start) if wanted(f'Default/{rel}') and safe(f'Default/{rel}'))


def clean_settings(data):
    """The browser's file `Preferences` without what belongs to one PC; None when it cannot be read."""
    try:
        prefs = json.loads(data.decode('utf-8'))
        for way in _LEAVE_SETTINGS:
            here = prefs
            for name in way[:-1]:
                here = here.get(name) if isinstance(here, dict) else None
            if isinstance(here, dict):
                here.pop(way[-1], None)
        if isinstance(prefs.get('profile'), dict):
            prefs['profile'].update(exit_type='Normal', exited_cleanly=True)                 # (or the first start would offer to restore pages of the old PC)
            sites = prefs['profile'].get('content_settings')
            for shelf in (sites.get('exceptions') if isinstance(sites, dict) else None, prefs['profile'].get('default_content_setting_values')):
                for name in [n for n in shelf if _LEAVE_PERMISSIONS.fullmatch(n)] if isinstance(shelf, dict) else []:
                    del shelf[name]
        return json.dumps(prefs, separators=(',', ':')).encode('utf-8')
    except (ValueError, AttributeError, RecursionError):
        return None


# ---------------------------------------------------------------------------------------------- extensions
def _manifest(folder):
    try:
        with open(long_path(os.path.join(folder, 'manifest.json')), encoding='utf-8-sig') as f:
            found = json.load(f)
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _id_from(data):
    return ''.join(chr(ord('a') + int(c, 16)) for c in hashlib.sha256(data).hexdigest()[:32])


def extension_ids(folder):
    """The id the browser gives an extension that is loaded from this folder: from the key in its manifest, else from the folder's path (then in every spelling it may have been typed)."""
    key = _manifest(folder).get('key')
    if isinstance(key, str):
        try:
            return [_id_from(base64.b64decode(re.sub(r'-----[^-]+-----|\s', '', key), validate=True))]
        except ValueError:
            pass
    out = []
    for path in (os.path.abspath(folder), str(folder), os.path.abspath(folder) + os.sep):
        if sys.platform == 'win32' and path[1:2] == ':':
            path = path[0].upper() + path[1:]
        found = _id_from(path.encode('utf-16-le' if sys.platform == 'win32' else 'utf-8', 'surrogatepass'))
        if found not in out:
            out.append(found)
    return out


def _title(folder, fallback):
    name = _manifest(folder).get('name')
    return name[:80] if isinstance(name, str) and name and not name.startswith('__MSG_') else fallback


def own_extension(folder):
    """{'folder', 'id', 'name'} of an extension the person added to the profile as a folder or an archive."""
    return {'folder': folder, 'id': extension_ids(folder)[0], 'name': _title(folder, os.path.basename(folder))}


def installed_extensions(user_data_dir):
    """[{'folder', 'id', 'name'}]: extensions that were installed inside the browser and are switched on there."""
    base, known = os.path.join(user_data_dir, 'Default'), {}
    for name in ('Preferences', 'Secure Preferences'):                 # (Windows seals this list, so it is in the second one)
        try:
            with open(long_path(os.path.join(base, name)), encoding='utf-8') as f:
                known.update(json.load(f)['extensions']['settings'])
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            pass
    out = []
    for ext_id, e in sorted(known.items()):
        if not re.fullmatch('[a-p]{32}', ext_id) or not isinstance(e, dict) or e.get('disable_reasons') or e.get('state') == 0:
            continue
        path = str(e.get('path') or '')
        if e.get('location') in (1, 6) and safe(path.replace('\\', '/')):                    # installed from a file or a store: a folder below Extensions
            folder = os.path.join(base, 'Extensions', *re.split(r'[\\/]', path))
        elif e.get('location') == 4 and os.path.isabs(path) and not path.startswith('\\\\'):  # "Load unpacked"
            folder = path
        else:
            continue                                                   # the browser's own ones, and those from the command line (GhostCore's, and the person's: own_extension)
        if _manifest(folder):
            out.append({'folder': folder, 'id': ext_id, 'name': _title(folder, ext_id)})
    return out


def rename_data(user_data_dir, old, new):
    """The data of an extension follows it to its new id."""
    default = os.path.join(user_data_dir, 'Default')
    for shelf in ('Local Extension Settings', 'Sync Extension Settings', 'IndexedDB'):
        there = os.path.join(default, shelf)
        for name in os.listdir(long_path(there)) if os.path.isdir(there) else []:
            wanted_name = new if name == old else name.replace(f'chrome-extension_{old}_', f'chrome-extension_{new}_') if name.startswith(f'chrome-extension_{old}_') else ''
            if wanted_name and not os.path.exists(os.path.join(there, wanted_name)):
                os.rename(long_path(os.path.join(there, name)), long_path(os.path.join(there, wanted_name)))


# ---------------------------------------------------------------------------------------------- out
def _content(path, size, patience=5.0):
    """`size` bytes of a file, block by block.  Right after the browser has closed, Windows (or a virus scanner) can still hold a file for a moment."""
    deadline = time.time() + patience
    while True:
        try:
            f = open(long_path(path), 'rb')
            break
        except PermissionError:
            if time.time() > deadline:
                raise
            time.sleep(0.25)
    with f:
        while size:
            data = f.read(min(BLOCK, size))
            if not data:
                raise MoveError(f'"{os.path.basename(path)}" changed while it was read. Close the browser of this profile and try again.')
            size -= len(data)
            yield data


def pack(about, cookies, files, extensions=()):
    """The stream, block by block.  `files`: from files_of(); `extensions`: [{'folder', ...}] in the order of about['extensions']."""
    squeeze, waiting, held, count, total = zlib.compressobj(5), [], 0, 0, 0

    def records():
        for kind, value in (('about', about), ('cookies', cookies)):
            data = json.dumps(value).encode('utf-8')
            yield {'kind': kind, 'size': len(data)}, [data]
        for n, e in enumerate(extensions):
            for rel, path, size in sorted(_walk(e['folder'])):
                if safe(rel) and not rel.startswith('_metadata/'):                          # (the store's seal; an extension loaded from a folder may not have one)
                    yield {'kind': 'extension', 'of': n, 'path': rel, 'size': size}, _content(path, size)
        for rel, path, size in files:
            if rel == SETTINGS:
                data = clean_settings(b''.join(_content(path, size)))
                if data:
                    yield {'kind': 'file', 'path': rel, 'size': len(data)}, [data]
            else:
                yield {'kind': 'file', 'path': rel, 'size': size}, _content(path, size)

    def plain():
        nonlocal count, total
        yield START
        for head, content in records():
            text = json.dumps(head).encode('utf-8')
            yield struct.pack('>I', len(text)) + text
            for data in content:
                total += len(data)
                yield data
            count += head['kind'] in ('file', 'extension')
        text = json.dumps({'kind': 'end', 'size': 0, 'files': count, 'bytes': total}).encode('utf-8')
        yield struct.pack('>I', len(text)) + text

    for data in plain():
        out = squeeze.compress(data)
        waiting.append(out)
        held += len(out)
        if held >= BLOCK:
            yield b''.join(waiting)
            waiting, held = [], 0
    yield b''.join(waiting) + squeeze.flush()


# ---------------------------------------------------------------------------------------------- in
class Unpack:
    """Takes the stream in pieces and unpacks it into `folder` (new, below the folder of all profiles).  Nothing in the stream is believed: every path is checked, only files that
    pack() would send are written, and the disk is not filled up."""
    DAMAGED = 'This file is damaged, or it does not hold a GhostCore profile.'

    def __init__(self, folder):
        self.folder, self.about, self.cookies = folder, None, None
        self.files, self.bytes, self.done = 0, 0, False
        self._zip, self._plain, self._head, self._left, self._to, self._begun = zlib.decompressobj(), bytearray(), None, 0, None, False

    def feed(self, data):
        try:
            while True:
                if self._zip.eof:
                    if data or self._zip.unused_data:
                        raise MoveError(self.DAMAGED)
                    return
                got = self._zip.decompress(data, BLOCK)
                data = self._zip.unconsumed_tail
                self._take(got)
                if not got and not data and not self._zip.eof:
                    return
        except zlib.error as e:
            raise MoveError(self.DAMAGED) from e

    @property
    def complete(self):
        return self.done and self._zip.eof

    def close(self):
        """Stop here; what was unpacked is thrown away unless it was taken over (then the folder has another name by now)."""
        if hasattr(self._to, 'close'):
            self._to.close()
            self._to = None
        shutil.rmtree(long_path(self.folder), ignore_errors=True)

    def _take(self, data):
        self._plain += data
        while True:
            if self._left:                                             # content of the record we are in
                if not self._plain:
                    return
                part = bytes(self._plain[:self._left])
                del self._plain[:len(part)]
                self._left -= len(part)
                self.bytes += len(part)
                if self._to is not None:
                    self._to.append(part) if isinstance(self._to, list) else self._to.write(part)
                if self._left:
                    return
            if self._head is not None:
                self._finish()
                continue
            if not self._begun:
                if len(self._plain) < len(START):
                    if not START.startswith(bytes(self._plain)):
                        raise MoveError(self.DAMAGED)
                    return
                if self._plain[:len(START)] != START:
                    newer = self._plain.startswith(b'GhostCore profile ')
                    raise MoveError('This file was made by a newer GhostCore. Update GhostCore on this PC first.' if newer else self.DAMAGED)
                del self._plain[:len(START)]
                self._begun = True
            if self.done and self._plain:
                raise MoveError(self.DAMAGED)
            if len(self._plain) < 4:
                return
            size = struct.unpack('>I', self._plain[:4])[0]
            if size > MOST_HEAD:
                raise MoveError(self.DAMAGED)
            if len(self._plain) < 4 + size:
                return
            try:
                head = json.loads(bytes(self._plain[4:4 + size]).decode('utf-8'))
                kind, length = head['kind'], head['size']
            except (ValueError, KeyError, TypeError, RecursionError) as e:
                raise MoveError(self.DAMAGED) from e
            if type(length) is not int or length < 0:
                raise MoveError(self.DAMAGED)
            del self._plain[:4 + size]
            self._start(kind, head, length)

    def _start(self, kind, head, length):
        if (kind == 'about') != (self.about is None) or (kind == 'cookies') != (self.about is not None and self.cookies is None):
            raise MoveError(self.DAMAGED)                              # about comes first, then the cookies, then the rest
        self._head, self._left, self._to = head, length, None
        if kind in ('about', 'cookies'):
            if length > (MOST_ABOUT if kind == 'about' else MOST_COOKIES):
                raise MoveError(self.DAMAGED)
            self._to = []
        elif kind in ('file', 'extension'):
            path = self._place(kind, head)
            self.files += 1
            if self.files > MOST_FILES or self.bytes + length > MOST_BYTES:
                raise MoveError('There is far more in this file than one profile can hold, so it was not unpacked.')
            if kind == 'file' and head['path'].lower() == SETTINGS.lower():                  # (Windows takes Preferences and preferences for one file)
                if length > MOST_SETTINGS:
                    raise MoveError(self.DAMAGED)
                self._to = []
                return
            if path and length > shutil.disk_usage(os.path.dirname(self.folder)).free - KEEP_FREE:
                raise MoveError('There is not enough room on this PC for this profile.')
            if path:
                os.makedirs(long_path(os.path.dirname(path)), exist_ok=True)
                self._to = open(long_path(path), 'xb')                     # (x: no file comes twice)
        elif kind == 'end':
            if (head.get('files'), head.get('bytes')) != (self.files, self.bytes):
                raise MoveError(self.DAMAGED)
            self.done = True
        else:
            raise MoveError(self.DAMAGED)

    def _place(self, kind, head):
        """Where this file goes; None: it is read and thrown away."""
        rel = head.get('path')
        if not safe(rel):
            raise MoveError(self.DAMAGED)
        if kind == 'file':
            return os.path.join(self.folder, *rel.split('/')) if wanted(rel) else None
        n, known = head.get('of'), self.about['extensions']
        if type(n) is not int or not 0 <= n < len(known):
            raise MoveError(self.DAMAGED)
        return os.path.join(self.folder, extension_place(known, n), *rel.split('/'))

    def _finish(self):
        head, to = self._head, self._to
        self._head = self._to = None
        if isinstance(to, list) and head['kind'] == 'file':
            data, path = clean_settings(b''.join(to)), os.path.join(self.folder, *SETTINGS.split('/'))
            if data:
                os.makedirs(long_path(os.path.dirname(path)), exist_ok=True)
                with open(long_path(path), 'xb') as f:
                    f.write(data)
        elif isinstance(to, list):
            try:
                value = json.loads(b''.join(to).decode('utf-8'))
            except (ValueError, RecursionError) as e:
                raise MoveError(self.DAMAGED) from e
            if head['kind'] == 'cookies':
                if not isinstance(value, list):
                    raise MoveError(self.DAMAGED)
                self.cookies = [c for c in value if isinstance(c, dict)]
            else:
                self.about = checked_about(value)
        elif to is not None:
            to.close()


def checked_about(value):
    """The first record in the form the rest of the program can rely on; raises MoveError."""
    if not isinstance(value, dict) or not isinstance(value.get('profile'), dict) or not isinstance(value['profile'].get('id'), str):
        raise MoveError(Unpack.DAMAGED)
    known = value.get('extensions') if isinstance(value.get('extensions'), list) else []
    if len(known) > 200 or any(not isinstance(e, dict) for e in known):
        raise MoveError(Unpack.DAMAGED)
    return {'profile': value['profile'], 'engine': str(value.get('engine') or '')[:40], 'created': value.get('created') if isinstance(value.get('created'), (int, float)) else 0,
            'cookies': value.get('cookies') if isinstance(value.get('cookies'), int) else 0, 'bytes': value.get('bytes') if isinstance(value.get('bytes'), int) else 0,
            'extensions': [{'name': str(e.get('name') or 'extension')[:80], 'id': e['id'] if re.fullmatch('[a-p]{32}', str(e.get('id') or '')) else ''} for e in known]}


def extension_place(known, n):
    """The folder of extension number n inside the profile's folder."""
    return os.path.join(EXTENSIONS_FOLDER, f'{n + 1}_' + (re.sub(r'[^A-Za-z0-9]+', '_', known[n]['name']).strip('_')[:40] or 'extension'))
