"""The extension library: one extension for many profiles, taken from the Chrome Web Store, from a file or from a folder, and what it may do said before it is added.

  extension_library/library.json        what is in it
  extension_library/<name>/             one extension, unpacked

A profile names it as "lib:<name>".  At the start of the profile its files are put into the profile's own folder (as links to the same data where the disk can do that, so fifty profiles do not
need fifty copies): the browser writes into the folder of an extension, and two browsers must not do that in the same one.

A file from the Web Store is only taken when it is signed with the key that belongs to its id; that key goes into the manifest, so the extension has the same id in every profile as in an
ordinary Chrome, and keeps its data there when a newer version replaces it.  The engine itself asks no store for updates: "Look for newer versions" does.
"""
import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import struct
import threading
import time
import urllib.error
import urllib.request
import zipfile

import profile_move
import store

# (Whatever is written in the environment instead: what comes from there still has to carry the right signature.)
STORE_URL = os.environ.get('GHOSTCORE_EXTENSION_STORE_URL') or 'https://clients2.google.com/service/update2/crx?response=redirect&prodversion={version}&acceptformat=crx2,crx3&x=id%3D{id}%26installsource%3Dondemand%26uc'
AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36'
MOST_DOWNLOAD, MOST_BYTES, MOST_FILES = 150 * 1024 * 1024, 300 * 1024 * 1024, 20000
ICON_BYTES, WAIT_SECONDS = 48 * 1024, 3600
MARK = 'lib:'


class LibraryError(Exception):
    """The text is a sentence for the person."""


# ---------------------------------------------------------------------------------------------- .crx files
def _fields(data):
    """The fields of a protobuf message: [(number, bytes)] (a .crx header has no others that matter)."""
    at, out = 0, []

    def number():
        nonlocal at
        value = shift = 0
        while True:
            byte = data[at]
            at += 1
            value |= (byte & 0x7F) << shift
            shift += 7
            if not byte & 0x80:
                return value
            if shift > 63:
                raise ValueError('a number is too long')
    while at < len(data):
        tag = number()
        if tag & 7 == 0:
            number()
        elif tag & 7 == 2:
            size = number()
            if at + size > len(data):
                raise ValueError('a field ends too early')
            out.append((tag >> 3, data[at:at + size]))
            at += size
        else:
            raise ValueError('an unknown kind of field')
    return out


def _der(data, at=0):
    """(tag, content, where the next element begins) of one DER element."""
    tag, size, at = data[at], data[at + 1], at + 2
    if size & 0x80:
        more = size & 0x7F
        size, at = int.from_bytes(data[at:at + more], 'big'), at + more
    return tag, data[at:at + size], at + size


def _signed_by(key, signature, text):
    """Is `signature` the RSA signature (PKCS #1 v1.5, SHA-256) of `text` with this public key (SubjectPublicKeyInfo)?"""
    try:
        _tag, outer, _ = _der(key)
        _tag, _algorithm, at = _der(outer)
        _tag, bits, _ = _der(outer, at)
        _tag, pair, _ = _der(bits[1:])
        _tag, n, at = _der(pair)
        _tag, e, _ = _der(pair, at)
        n, e = int.from_bytes(n, 'big'), int.from_bytes(e, 'big')
        size = (n.bit_length() + 7) // 8
        if n.bit_length() < 1024 or e < 3 or len(signature) != size:
            return False
        proof = bytes.fromhex('3031300d060960864801650304020105000420') + hashlib.sha256(text).digest()
        wanted = b'\x00\x01' + b'\xff' * (size - 3 - len(proof)) + b'\x00' + proof
        return hmac.compare_digest(pow(int.from_bytes(signature, 'big'), e, n).to_bytes(size, 'big'), wanted)
    except (IndexError, ValueError, OverflowError):
        return False


def id_of_key(key):
    return ''.join(chr(ord('a') + int(c, 16)) for c in hashlib.sha256(key).hexdigest()[:32])


def read_crx(data, wanted_id=''):
    """(the zip archive in it, the public key or None).  Raises LibraryError when the signature does not fit, or when it is not the extension that was asked for."""
    if data[:2] == b'PK':
        return data, None
    if data[:4] != b'Cr24' or len(data) < 16:
        raise LibraryError('This is not an extension file (.crx or .zip).')
    version, size = struct.unpack('<II', data[4:12])
    if version == 2:                                          # the old form: its key names it, the signature (SHA-1) proves nothing any more
        if wanted_id:
            raise LibraryError('The Web Store sent a file in an old form without a safe signature, so it was not used.')
        signature_size = struct.unpack('<I', data[12:16])[0]
        return data[16 + size + signature_size:], data[16:16 + size]
    if version != 3 or 12 + size > len(data):
        raise LibraryError('This extension file is damaged or of an unknown form.')
    try:
        header, archive = _fields(data[12:12 + size]), data[12 + size:]
        signed = next(v for n, v in header if n == 10000)
        own = next(v for n, v in _fields(signed) if n == 1)
        text = b'CRX3 SignedData\x00' + struct.pack('<I', len(signed)) + signed + archive
        for number, proof in header:
            parts = dict(_fields(proof)) if number == 2 else {}
            if hashlib.sha256(parts.get(1, b'')).digest()[:16] == own and _signed_by(parts[1], parts.get(2, b''), text):
                if wanted_id and id_of_key(parts[1]) != wanted_id:
                    raise LibraryError('The Web Store sent another extension than the one that was asked for, so it was not used.')
                return archive, parts[1]
    except (StopIteration, IndexError, ValueError, KeyError):
        pass
    raise LibraryError('The signature of this extension file is not valid: it was changed, or did not arrive completely. It was not used.')


# ---------------------------------------------------------------------------------------------- what it may do
_EVERYWHERE = {'<all_urls>', '*://*/*', 'http://*/*', 'https://*/*', 'http://*/', 'https://*/', '*://*/', '*://*:*/*'}
# permission -> (serious?, what it means).  Serious: it can undo what a profile is for, or get at more than the pages it works on.
_MEANS = {
    'proxy': (True, 'Replace the proxy of the profile. Websites could then see the real address of this PC (the kill switch on the Settings page prevents that)'),
    'debugger': (True, 'Control every page and read everything in it, like a developer tool'),
    'nativeMessaging': (True, 'Talk to programs on this PC'),
    'management': (True, "Switch other extensions off, GhostCore's protection of this profile among them"),
    'privacy': (True, 'Change the privacy settings of the browser, WebRTC among them'),
    'system.cpu': (True, 'Read the real processor of this PC'), 'system.memory': (True, 'Read the real memory of this PC'), 'system.display': (True, 'Read the real screens of this PC'),
    'system.storage': (True, 'Read which drives this PC has'), 'enterprise.hardwarePlatform': (True, 'Read the maker and model of this PC'),
    'desktopCapture': (True, 'Record the screen after asking'), 'contentSettings': (True, 'Change what websites may do (cookies, camera, pop-ups ...)'),
    'history': (False, 'Read and change the browsing history'), 'bookmarks': (False, 'Read and change the bookmarks'), 'downloads': (False, 'See and start downloads'),
    'tabs': (False, 'See the addresses of all open pages'), 'webNavigation': (False, 'See the addresses of all open pages'), 'topSites': (False, 'See the websites that are visited most'),
    'sessions': (False, 'See pages that were closed'), 'clipboardRead': (False, 'Read the clipboard'), 'geolocation': (False, 'Ask for the location'),
    'tabCapture': (False, 'Record a page'), 'pageCapture': (False, 'Save whole pages'), 'identity': (False, 'Log you in with a Google account after asking'),
    'browsingData': (False, 'Delete cookies, history and the cache'), 'declarativeNetRequest': (False, 'Block or redirect requests of websites'),
    'declarativeNetRequestWithHostAccess': (False, 'Block or redirect requests of websites'), 'webRequest': (False, 'Watch the requests of the websites it works on'),
    'webRequestBlocking': (False, 'Change the requests of the websites it works on'), 'webRequestAuthProvider': (False, 'Answer questions for a login'),
    'fontSettings': (False, 'Read the list of fonts and change the ones that are used'), 'ttsEngine': (False, 'Read everything that is read aloud'), 'userScripts': (False, 'Run scripts of your own choice in pages'),
}


def _hosts(patterns):
    """(everywhere?, names of websites) for match patterns."""
    names, everywhere = [], False
    for p in patterns:
        p = str(p)
        if p in _EVERYWHERE:
            everywhere = True
            continue
        m = re.match(r'^(?:\*|https?|wss?|file|ftp)://([^/]*)', p)
        if p.startswith('file:'):
            names.append('files on this PC')
        elif m and m.group(1):
            name = m.group(1).split(':')[0]
            name = name[2:] if name.startswith('*.') else name
            if name in ('*', '') or re.fullmatch(r'\*?\.?(com|net|org|[a-z]{2})', name):
                everywhere = True
            elif name not in names:
                names.append(name)
    return everywhere, names


def rights(manifest):
    """What the extension may do, in sentences: [{'text', 'serious', 'what'}], the serious ones first; `what` is the name of the permission."""
    as_list = lambda key: [p for p in manifest.get(key) or [] if isinstance(p, str)] if isinstance(manifest.get(key), list) else []
    asked, later = as_list('permissions'), as_list('optional_permissions') + as_list('optional_host_permissions')
    scripts = [m for s in manifest.get('content_scripts') or [] if isinstance(s, dict) for m in s.get('matches') or []] if isinstance(manifest.get('content_scripts'), list) else []
    is_host = lambda p: '://' in p or p == '<all_urls>'
    out = []

    def say(text, serious, what=''):
        if text not in [r['text'] for r in out]:
            out.append({'text': text, 'serious': serious, 'what': what})
    everywhere, names = _hosts([p for p in asked if is_host(p)] + as_list('host_permissions') + scripts)
    if everywhere:
        say('Read and change everything on all websites, what you type included', True)
    elif names:
        say(f"Read and change everything on {', '.join(names[:6])}{f' and {len(names) - 6} more' if len(names) > 6 else ''}", False)
    if 'cookies' in asked and (everywhere or names):
        say(f"Read the cookies of {'all websites' if everywhere else 'these websites'}: whoever has them is logged in as you", everywhere)
    for name in asked:
        if name in _MEANS:
            say(_MEANS[name][1], _MEANS[name][0], name)
    everywhere_later, names_later = _hosts([p for p in later if is_host(p)])
    if (everywhere_later and not everywhere) or names_later or [p for p in later if p in _MEANS]:
        more = (['all websites'] if everywhere_later and not everywhere else names_later[:4]) + [p for p in later if p in _MEANS][:6]
        if more:
            say(f"Ask you later for more: {', '.join(more)}", False)
    return sorted(out, key=lambda r: not r['serious'])


def _words(folder, manifest, key, limit):
    """A text of the manifest; "__MSG_name__" stands for one in the extension's own language files."""
    text = manifest.get(key)
    if not isinstance(text, str):
        return ''
    m = re.fullmatch(r'__MSG_([A-Za-z0-9_@]+)__', text.strip())
    if m:
        text = ''
        for lang in dict.fromkeys([str(manifest.get('default_locale') or 'en'), 'en', 'en_US']):
            if not re.fullmatch(r'[A-Za-z0-9_]{2,20}', lang):
                continue
            try:
                with open(os.path.join(folder, '_locales', lang, 'messages.json'), encoding='utf-8-sig') as f:
                    messages = json.load(f)
                found = {k.lower(): v for k, v in messages.items()}.get(m.group(1).lower())
                if isinstance(found, dict) and isinstance(found.get('message'), str):
                    text = found['message']
                    break
            except (OSError, ValueError, AttributeError, RecursionError):
                continue
    return ' '.join(''.join(c if c.isprintable() else ' ' for c in text).split())[:limit]


def _icon(folder, manifest):
    """A small picture as a data: address, or ''."""
    icons = manifest.get('icons')
    if not isinstance(icons, dict):
        return ''
    sizes = sorted((int(k), v) for k, v in icons.items() if str(k).isdigit() and isinstance(v, str))
    for _size, path in sorted(sizes, key=lambda s: (s[0] < 32, abs(s[0] - 48))):
        rel = path.lstrip('/').replace('\\', '/')
        kind = {'png': 'png', 'jpg': 'jpeg', 'jpeg': 'jpeg', 'webp': 'webp'}.get(rel.rsplit('.', 1)[-1].lower())
        if not kind or not profile_move.safe(rel):
            continue
        try:
            full = os.path.join(folder, *rel.split('/'))
            if os.path.getsize(full) <= ICON_BYTES:
                with open(full, 'rb') as f:
                    return f'data:image/{kind};base64,' + base64.b64encode(f.read()).decode('ascii')
        except OSError:
            continue
    return ''


def about(folder):
    """{'name', 'version', 'description', 'rights', 'icon'} of an unpacked extension.  Raises LibraryError when the browser would not load it."""
    manifest = profile_move._manifest(folder)
    if not manifest:
        raise LibraryError('There is no usable extension in it (manifest.json is missing or damaged).')
    if manifest.get('manifest_version') != 3:
        raise LibraryError('This extension is made for old browsers (Manifest V2). Current versions of Chromium do not load it any more.')
    if 'theme' in manifest or 'app' in manifest:
        raise LibraryError('This is a theme or an app, not an extension.')
    return {'name': _words(folder, manifest, 'name', 80) or os.path.basename(folder), 'version': str(manifest.get('version') or '')[:40],
            'description': _words(folder, manifest, 'description', 200), 'rights': rights(manifest), 'icon': _icon(folder, manifest)}


# ---------------------------------------------------------------------------------------------- the library
def _version_key(text):
    return [int(n) for n in re.findall(r'\d+', str(text))]


def store_id(text):
    """The id in a link to the Web Store, or an id alone; '' for anything else."""
    text = str(text or '').strip()
    m = re.fullmatch('[a-p]{32}', text) or re.match(r'https?://(?:chromewebstore\.google\.com|chrome\.google\.com/webstore)/(?:[^?#]*/)?([a-p]{32})(?=[/?#]|$)', text)
    return (m.group(1) if m.groups() else m.group(0)) if m else ''


def _link_or_copy(src, dst):
    try:
        os.link(src, dst)
    except OSError:                                          # another disk, or a file system without links
        shutil.copy2(src, dst)


def _erase(path):
    shutil.rmtree(profile_move.long_path(path), ignore_errors=True)


def _rename(src, dst):
    for attempt in range(12):
        try:
            os.rename(src, dst)
            return
        except OSError:
            if attempt == 11 or not os.path.exists(src):
                raise
            time.sleep(0.5)                                  # Windows: a virus scanner looks at the new files


class Library:
    def __init__(self, folder, engine_version, logger=None):
        """`engine_version()`: '158.0.8127.88', for the store."""
        self.folder, self._engine, self._logger = folder, engine_version, logger
        self._store = store.get_store(os.path.join(folder, 'library.json'), logger)
        self._guard = threading.RLock()
        self._waiting = {}                                   # ticket -> what was looked at and is not in the library yet

    # ------------------------------------------------------------------ what is there
    def _known(self):
        data = self._store.read(default=[]) if os.path.isdir(self.folder) else []
        return [e for e in data if isinstance(e, dict) and re.fullmatch(r'[a-z0-9_-]{1,60}', str(e.get('id')))] if isinstance(data, list) else []

    def all(self):
        """The extensions, by name: [{'id', 'name', 'version', 'description', 'rights', 'icon', 'storeId', 'added', 'updated'}]."""
        out = []
        for e in self._known():
            try:
                out.append({**about(self.place_of(e['id'])), 'id': e['id'], 'storeId': e.get('storeId') or '', 'added': e.get('added'), 'updated': e.get('updated'), 'looked': e.get('looked')})
            except LibraryError as problem:
                out.append({'id': e['id'], 'name': str(e.get('name') or e['id']), 'version': '', 'description': '', 'rights': [], 'icon': '', 'storeId': e.get('storeId') or '', 'problem': str(problem)})
        return sorted(out, key=lambda e: e['name'].casefold())

    def place_of(self, ext_id):
        return os.path.join(self.folder, ext_id)

    # ------------------------------------------------------------------ looking at one
    def _download(self, ext_id):
        version = self._engine() or '158.0.0.0'
        request = urllib.request.Request(STORE_URL.format(version=version, id=ext_id), headers={'User-Agent': AGENT.format(major=version.split('.')[0])})
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                data = answer.read(MOST_DOWNLOAD + 1)
        except urllib.error.HTTPError as e:
            raise LibraryError('The Chrome Web Store does not have this extension (any more).' if e.code in (204, 400, 404) else f'The Chrome Web Store answered with an error (HTTP {e.code}). Try again later.') from e
        except OSError as e:
            reason = getattr(e, 'reason', None) or e
            raise LibraryError(f"The Chrome Web Store could not be reached ({getattr(reason, 'strerror', None) or reason}).") from e
        if not data:
            raise LibraryError('The Chrome Web Store does not have this extension for this browser version.')
        if len(data) > MOST_DOWNLOAD:
            raise LibraryError('This extension is far bigger than extensions usually are, so it was not taken.')
        return data

    def _unpack(self, data, target, wanted_id=''):
        archive, key = read_crx(data, wanted_id)
        try:
            with zipfile.ZipFile(io.BytesIO(archive)) as z:
                infos = z.infolist()
                if len(infos) > MOST_FILES or sum(i.file_size for i in infos) > MOST_BYTES:
                    raise LibraryError('The file unpacks to far more than an extension needs, so it was not taken.')
                z.extractall(profile_move.long_path(target))           # (zipfile takes "..", drive letters and leading slashes out of the names)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError) as e:
            raise LibraryError('This extension file is damaged.') from e
        return key

    @staticmethod
    def _inside(folder):
        """The folder with manifest.json: this one, or one level down (many archives have everything in one folder)."""
        if os.path.isfile(os.path.join(folder, 'manifest.json')):
            return folder
        inside = sorted(n for n in os.listdir(folder) if os.path.isdir(os.path.join(folder, n)))
        for name in [n for n in ('dist', 'build', 'extension', 'src') if n in inside] + inside:
            if os.path.isfile(os.path.join(folder, name, 'manifest.json')):
                return os.path.join(folder, name)
        raise LibraryError('There is no extension in it (manifest.json is missing).')

    def look(self, where, replace=''):
        """Get an extension (a link to the store or an id, a file, a folder) and say what it is.  Nothing is added yet: the answer has a ticket for that.  `replace`: the one it is to take the
        place of."""
        where = str(where or '').strip().strip('"').strip()
        ext_id = store_id(where)
        if not where:
            raise LibraryError('Paste a link to the Chrome Web Store, or the path of a folder, .crx or .zip.')
        if not ext_id and re.match(r'https?:', where, re.I):
            raise LibraryError('This is not a link to an extension in the Chrome Web Store. It looks like https://chromewebstore.google.com/detail/name/abcdefghijklmnopabcdefghijklmnop')
        if where.replace('/', '\\').startswith('\\\\'):
            raise LibraryError('It lies on another computer. Copy it to this PC first.')
        self.tidy()
        ticket = secrets.token_urlsafe(12)
        staging = os.path.join(self.folder, f'_new_{secrets.token_hex(6)}')
        try:
            os.makedirs(staging)
            key = None
            if ext_id:
                key = self._unpack(self._download(ext_id), staging, ext_id)
            elif os.path.isfile(where):
                if os.path.getsize(where) > MOST_DOWNLOAD:
                    raise LibraryError('This file is far bigger than extensions usually are, so it was not taken.')
                with open(where, 'rb') as f:
                    key = self._unpack(f.read(), staging)
            elif os.path.isdir(where):
                source, count, size = self._inside(where), 0, 0
                for _rel, _path, one in profile_move._walk(source):
                    count, size = count + 1, size + one
                    if count > MOST_FILES or size > MOST_BYTES:
                        raise LibraryError('This folder holds far more than an extension needs, so it was not taken.')
                shutil.copytree(profile_move.long_path(source), profile_move.long_path(staging), dirs_exist_ok=True, symlinks=False, ignore=shutil.ignore_patterns('.git', 'node_modules', '__pycache__'))
            else:
                raise LibraryError('There is nothing at this place.')
            folder = self._inside(staging)
            _erase(os.path.join(folder, '_metadata'))        # the store's check sums: for a packed extension only
            if key:
                self._name_key(folder, key)
            found = about(folder)
        except (OSError, shutil.Error, RecursionError, ValueError) as e:
            _erase(staging)
            raise LibraryError(f'It could not be read ({getattr(e, "strerror", None) or e}).') from e
        except LibraryError:
            _erase(staging)
            raise
        # What it takes the place of: the same id; without one (a folder or .zip whose manifest has no key) the same name
        own = isinstance(profile_move._manifest(folder).get('key'), str)
        same_as = replace or ext_id or (profile_move.extension_ids(folder)[0] if own else '')
        old = next((e for e in self._known() if (same_as and same_as in (e['id'], e.get('storeId'))) or (not same_as and not e.get('storeId') and not e.get('key') and e.get('name') == found['name'])), None)
        news = {}
        if old:
            try:
                before = about(self.place_of(old['id']))
                news = {'id': old['id'], 'have': before['version'], 'newRights': [r['text'] for r in found['rights'] if r['text'] not in [b['text'] for b in before['rights']]]}
            except LibraryError:
                pass
        with self._guard:
            self._waiting[ticket] = {'at': time.time(), 'staging': staging, 'folder': folder, 'id': old['id'] if old else same_as or self._free_name(found['name']), 'storeId': ext_id or (old or {}).get('storeId') or '',
                                     'name': found['name'], 'key': own}
        return dict(found, ticket=ticket, storeId=ext_id, **news)

    @staticmethod
    def _name_key(folder, key):
        path = os.path.join(folder, 'manifest.json')
        with open(path, encoding='utf-8-sig') as f:
            manifest = json.load(f)
        manifest['key'] = base64.b64encode(key).decode('ascii')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(manifest, f, indent=2)

    def _free_name(self, title):
        base = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:40] or 'extension'
        name, n = base, 2
        while os.path.exists(self.place_of(name)):
            name, n = f'{base}-{n}', n + 1
        return name

    # ------------------------------------------------------------------ in, out
    def add(self, ticket):
        """What was looked at goes into the library (in the place of an older version).  Returns its id."""
        with self._guard:
            one = self._waiting.pop(str(ticket), None)
            if one is None:
                raise LibraryError('That took too long. Look at the extension again.')
            target, old = self.place_of(one['id']), self.place_of('_old_' + secrets.token_hex(6))
            try:
                if os.path.isdir(target):
                    _rename(target, old)
                try:
                    _rename(one['folder'], target)
                except OSError:
                    if os.path.isdir(old):
                        _rename(old, target)
                    raise
            except OSError as e:
                raise LibraryError(f'The library could not be changed ({e.strerror or e}).') from e
            finally:
                _erase(one['staging'])
            _erase(old)
            now, known = int(time.time()), self._known()
            before = next((e for e in known if e['id'] == one['id']), {})
            self._store.write([e for e in known if e['id'] != one['id']] + [{'id': one['id'], 'name': one['name'], 'storeId': one['storeId'], 'key': one['key'], 'added': before.get('added') or now,
                                                                             'updated': now, 'looked': now if one['storeId'] else None, 'stamp': secrets.token_hex(8)}], backups=False)
            return one['id']

    def remove(self, ext_id):
        with self._guard:
            known = self._known()
            if ext_id not in [e['id'] for e in known]:
                raise LibraryError('This extension is not in the library any more.')
            self._store.write([e for e in known if e['id'] != ext_id], backups=False)
            _erase(self.place_of(ext_id))

    def look_for_newer(self, ext_id):
        """What the store has now, or None when that is what is here already."""
        one = next((e for e in self._known() if e['id'] == ext_id), None)
        if one is None:
            raise LibraryError('This extension is not in the library any more.')
        if not one.get('storeId'):
            raise LibraryError('This extension was added from a file, so nobody can be asked for a newer version. Add the new file.')
        found = self.look(one['storeId'], replace=ext_id)
        if _version_key(found['version']) > _version_key(found.get('have')):
            return found
        self.forget(found['ticket'])
        with self._guard:
            self._store.write([dict(e, looked=int(time.time())) if e['id'] == ext_id else e for e in self._known()], backups=False)
        return None

    def forget(self, ticket):
        with self._guard:
            one = self._waiting.pop(str(ticket), None)
        if one:
            _erase(one['staging'])

    def tidy(self):
        """Away with what somebody looked at and did not add, and with what a GhostCore that was ended in the middle left behind."""
        for ticket in [t for t, one in list(self._waiting.items()) if time.time() - one['at'] > WAIT_SECONDS]:
            self.forget(ticket)
        with self._guard:
            busy = {os.path.basename(one['staging']) for one in self._waiting.values()}
            try:
                for name in os.listdir(self.folder):
                    path = os.path.join(self.folder, name)
                    if name.startswith('_old_') or (name.startswith('_new_') and name not in busy and time.time() - os.path.getmtime(path) > 600):
                        _erase(path)
            except OSError:
                pass

    # ------------------------------------------------------------------ into a profile
    def put_into(self, ext_id, user_data_dir, renew=True):
        """The folder of this extension inside a profile, with the files the library has now.  None when it is not in the library.  `renew=False`: the browser of the profile is open, so what
        is there stays."""
        one = next((e for e in self._known() if e['id'] == ext_id), None)
        source = self.place_of(ext_id)
        if one is None or not os.path.isfile(os.path.join(source, 'manifest.json')):
            return None
        base = os.path.join(user_data_dir, 'unpacked_extensions')
        target, note = os.path.join(base, 'lib_' + ext_id), os.path.join(base, f'lib_{ext_id}.json')
        try:
            with open(note, encoding='utf-8') as f:
                current = json.load(f).get('stamp') == one.get('stamp') and os.path.isfile(os.path.join(target, 'manifest.json'))
        except (OSError, ValueError, AttributeError):
            current = False
        if current or (not renew and os.path.isfile(os.path.join(target, 'manifest.json'))):
            return target
        os.makedirs(base, exist_ok=True)
        fresh = target + '.new'
        _erase(fresh)
        with self._guard:                                    # (not while the library changes)
            shutil.copytree(profile_move.long_path(source), profile_move.long_path(fresh), copy_function=_link_or_copy)
        _erase(target)
        _rename(fresh, target)
        with open(note, 'w', encoding='utf-8') as f:
            json.dump({'stamp': one.get('stamp')}, f)
        return target
