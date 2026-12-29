"""One profile in one file (profile_move.py): what goes in, what comes out, and that a file from outside cannot do harm.
The last class moves a real profile of a real Chromium from one GhostCore to another one.
Run: python -m unittest discover -s tests -v"""
import http.server
import json
import os
import struct
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
import zlib
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
import profile_move as pm  # noqa: E402
import server_harness as h  # noqa: E402

COOKIES = [{'name': 'sid', 'value': 'secret', 'domain': '.shop.example', 'path': '/', 'secure': True}]


class InAFolder(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.old, self.new = os.path.join(self.home.name, 'old'), os.path.join(self.home.name, 'profiles', '_incoming_1')
        os.makedirs(os.path.dirname(self.new))

    def put(self, rel, data=b'x', base=None):
        path = os.path.join(base or self.old, *rel.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data)
        return path

    def read(self, rel, base=None):
        with open(os.path.join(base or self.new, *rel.split('/')), 'rb') as f:
            return f.read()

    def about(self, **more):
        return dict({'profile': {'id': 'p-1', 'name': 'Shop'}, 'engine': '158.0.8127.88', 'created': 1_800_000_000, 'cookies': 1, 'bytes': 5, 'extensions': []}, **more)


class WhatTravels(InAFolder):
    def test_names(self):
        for good in ('Default/History', 'Default/IndexedDB/https_a.example_0/x', 'Default/Ä ö.txt', 'a'):
            self.assertTrue(pm.safe(good), good)
        for bad in ('', '/etc/passwd', '../x', 'Default/../../x', 'Default//x', 'Default/./x', 'C:/x', 'Default/a:b', 'Default\\x', 'Default/x.', 'Default/x ', 'Default/CON', 'Default/aux.txt',
                    'Default/a\x00', 'Default/a\n', 'x' * 300, 'a/' * 600 + 'b', None, 5, ['a']):
            self.assertFalse(pm.safe(bad), bad)

    def test_which_files(self):
        for rel in ('Default/History', 'Default/Bookmarks', 'Default/LocalStorage', 'Default/IndexedDB/https_a_0/A1', 'Default/Local Storage/leveldb/000003.log', 'Default/Web Data', 'Default/Preferences',
                    'Default/Service Worker/CacheStorage/x/index', 'Default/Local Extension Settings/abc/000003.log', 'Default/Network/TransportSecurity', 'Default/a new kind of store/x'):
            self.assertTrue(pm.wanted(rel), rel)
        for rel in ('Default/Cookies', 'Default/Cookies-journal', 'Default/Network/Cookies', 'Default/Network/Cookies-journal', 'Default/Login Data', 'Default/Login Data For Account-journal',
                    'Default/Secure Preferences', 'Default/Cache/Cache_Data/x', 'Default/Code Cache/js/x', 'Default/GPUCache/x', 'Default/DawnWebGPUCache/x', 'Default/Sessions_Encrypted/x',
                    'Default/Sessions/x', 'Default/Extensions/abc/1/x.js', 'Default/IndexedDB/https_a_0/LOCK', 'Default/IndexedDB/https_a_0/LOG.old', 'Default/ServerCertificate',
                    'Default/Network/Device Bound Sessions/x', 'Local State', 'ghostcore_ext/config.js', 'Default/', 'Default', 'Last Version', 'default/History'):
            self.assertFalse(pm.wanted(rel), rel)

    def test_links_are_not_followed(self):
        self.put('Default/History')
        secret = self.put('secret.txt', b'private', base=self.home.name)
        try:
            os.symlink(secret, os.path.join(self.old, 'Default', 'link'))
            os.symlink(self.home.name, os.path.join(self.old, 'Default', 'folder'))
        except OSError:
            self.skipTest('no links on this system')
        self.assertEqual([rel for rel, _p, _s in pm.files_of(self.old)], ['Default/History'])

    def test_a_profile_that_was_never_opened_has_no_files(self):
        self.assertEqual(pm.files_of(self.old), [])

    def test_settings_lose_what_belongs_to_this_pc(self):
        prefs = {'download': {'default_directory': 'C:\\Users\\Me\\Downloads', 'prompt_for_download': True}, 'proxy': {'mode': 'fixed_servers'}, 'protection': {'macs': {}},
                 'extensions': {'settings': {'a' * 32: {}}, 'alerts': 1}, 'profile': {'exit_type': 'Crashed', 'name': 'x'}, 'intl': {'accept_languages': 'de'}}
        self.assertEqual(json.loads(pm.clean_settings(json.dumps(prefs).encode())),
                         {'download': {'prompt_for_download': True}, 'extensions': {'alerts': 1}, 'profile': {'exit_type': 'Normal', 'exited_cleanly': True, 'name': 'x'}, 'intl': {'accept_languages': 'de'}})
        for broken in (b'', b'{', b'[]', b'\xff\xfe', b'5'):
            self.assertIsNone(pm.clean_settings(broken), broken)

    def test_what_websites_may_do_with_this_pc_stays_behind(self):
        """its files, devices, network and programs; a camera or a notification is a question of the website, and goes along"""
        gone = ('file_system_access_chooser_data', 'file_system_write_guard', 'file_system_access_extended_permission', 'usb_chooser_data', 'usb_guard', 'hid_guard', 'serial_chooser_data',
                'bluetooth_guard', 'smart_card_guard', 'direct_sockets', 'local_network', 'local_network_access', 'loopback_network', 'web_app_installation', 'sub_apps')
        stays = ('notifications', 'media_stream_camera', 'geolocation', 'cookies', 'has_migrated_local_network_access', 'http_allowed', 'hidden_thing')
        sites = {name: {'https://shop.example:443,*': {'setting': 1}} for name in gone + stays}
        prefs = {'profile': {'content_settings': {'exceptions': sites, 'pref_version': 1}, 'default_content_setting_values': {'local_network': 1, 'popups': 2}},
                 'protocol_handler': {'allowed_origin_protocol_pairs': {'https://shop.example': {'search-ms': True}}}, 'webrtc': {'local_ips_allowed_urls': ['*']},
                 'devtools': {'file_system_paths': {'C:\\Users': ''}, 'preferences': {'theme': 'dark'}}}
        left = json.loads(pm.clean_settings(json.dumps(prefs).encode()))
        self.assertEqual(set(left['profile']['content_settings']['exceptions']), set(stays))
        self.assertEqual((left['profile']['default_content_setting_values'], left['devtools'], 'protocol_handler' in left, 'webrtc' in left),
                         ({'popups': 2}, {'preferences': {'theme': 'dark'}}, False, False))
        for odd in ({'profile': {'content_settings': 5, 'default_content_setting_values': []}}, {'profile': {'content_settings': {'exceptions': ['usb_guard']}}}, {'profile': 1, 'devtools': 1}):
            self.assertIsNotNone(pm.clean_settings(json.dumps(odd).encode()), odd)


class ThereAndBack(InAFolder):
    def stream(self, about=None, cookies=COOKIES, extensions=()):
        return b''.join(pm.pack(about or self.about(), cookies, pm.files_of(self.old), extensions))

    def test_everything_arrives_whatever_the_size_of_the_pieces(self):
        big = os.urandom(3_000_000)
        for rel, data in (('Default/History', b'abc'), ('Default/empty', b''), ('Default/IndexedDB/https_ä.example_0/blob', big), ('Default/Cache/x', b'no'), ('Default/Cookies', b'no'),
                          ('Default/Preferences', b'{"proxy": 1, "a": 2}')):
            self.put(rel, data)
        extension = os.path.join(self.home.name, 'ext')
        self.put('manifest.json', b'{"name": "Keeper"}', base=extension)
        self.put('_metadata/verified_contents.json', b'seal', base=extension)
        self.put('js/a.js', b'1', base=extension)
        own = pm.own_extension(extension)
        data = self.stream(self.about(extensions=[{'name': own['name'], 'id': own['id']}]), extensions=[own])
        for size in (1 << 20, 65_537, 997):
            u = pm.Unpack(self.new)
            for at in range(0, len(data), size):
                self.assertFalse(u.complete)
                u.feed(data[at:at + size])
            self.assertTrue(u.complete)
            self.assertEqual((u.cookies, u.about['profile'], u.about['extensions']), (COOKIES, {'id': 'p-1', 'name': 'Shop'}, [{'name': 'Keeper', 'id': own['id']}]))
            found = sorted(rel for rel, _p, _s in pm._walk(self.new))
            self.assertEqual(found, ['Default/History', 'Default/IndexedDB/https_ä.example_0/blob', 'Default/Preferences', 'Default/empty', 'moved_extensions/1_Keeper/js/a.js',
                                     'moved_extensions/1_Keeper/manifest.json'])
            self.assertEqual((self.read('Default/IndexedDB/https_ä.example_0/blob'), json.loads(self.read('Default/Preferences'))), (big, {'a': 2}))
            u.close()
            self.assertFalse(os.path.exists(self.new), 'what is not taken over is thrown away')

    def test_a_file_that_was_cut_off_is_never_complete(self):
        self.put('Default/History', b'abc' * 1000)
        data = self.stream()
        for end in (0, 1, 10, len(data) // 2, len(data) - 1):
            u = pm.Unpack(self.new)
            u.feed(data[:end])
            self.assertFalse(u.complete, end)
            u.close()

    def test_a_damaged_file(self):
        self.put('Default/History', os.urandom(5000))
        data = self.stream()
        for at in range(3, len(data) - 1, len(data) // 23):
            u = pm.Unpack(self.new)
            try:
                u.feed(data[:at] + bytes([data[at] ^ 0x55]) + data[at + 1:])
                self.assertFalse(u.complete, at)
            except pm.MoveError as e:
                self.assertIn('damaged', str(e))
            u.close()
        for other in (b'', b'hello', data + b'more', os.urandom(2000), b'GCPROFL1' + data):
            u = pm.Unpack(self.new)
            try:
                u.feed(other)
                self.assertFalse(u.complete)
            except pm.MoveError as e:
                self.assertIn('damaged', str(e))
            u.close()

    def test_a_file_that_gets_shorter_while_it_is_read_stops_everything(self):
        self.put('Default/History', b'x' * 100)
        files = [(rel, path, size + 50) for rel, path, size in pm.files_of(self.old)]
        with self.assertRaisesRegex(pm.MoveError, 'changed while it was read'):
            list(pm.pack(self.about(), [], files))


class AFileThatWantsHarm(InAFolder):
    def forged(self, *records, start=pm.START):
        out = [start]
        for head, content in records:
            text = json.dumps(head).encode()
            out += [struct.pack('>I', len(text)), text, content]
        return zlib.compress(b''.join(out))

    def record(self, kind, content=b'', **more):
        return {'kind': kind, 'size': len(content), **more}, content

    def first(self, about=None):
        return self.record('about', json.dumps(about or self.about()).encode()), self.record('cookies', b'[]')

    def refused(self, data, text='damaged'):
        u = pm.Unpack(self.new)
        with self.assertRaisesRegex(pm.MoveError, text):
            u.feed(data)
        u.close()

    def test_paths_that_lead_out_of_the_folder(self):
        for path in ('../../evil.txt', 'Default/../../evil.txt', '/tmp/evil.txt', 'C:/evil.txt', 'Default\\..\\..\\evil.txt', 'Default/a:stream', '//server/share/x', None):
            self.refused(self.forged(*self.first(), self.record('file', b'evil', path=path)))
            self.refused(self.forged(*self.first(self.about(extensions=[{'name': 'E'}])), self.record('extension', b'evil', of=0, path=path)))
        self.assertEqual(os.listdir(os.path.dirname(self.new)), [])

    def test_files_that_no_packed_profile_holds_are_not_written(self):
        evil = [self.record('file', b'evil', path=p) for p in ('Local State', 'ghostcore_ext/config.js', 'ghostcore_profile.json', 'Default/Secure Preferences', 'Default/Cookies', 'Default/Login Data',
                                                               'Default/ServerCertificate', 'Default/Extensions/a/1/x.js')]
        total = sum(len(c) for _h, c in [*self.first(), *evil])
        u = pm.Unpack(self.new)
        u.feed(self.forged(*self.first(), *evil, self.record('end', files=len(evil), bytes=total)))
        self.assertTrue(u.complete)
        self.assertFalse(os.path.exists(self.new))

    def test_records_out_of_order_or_unknown(self):
        about, cookies = self.first()
        for records in ([cookies, about], [about, about], [about, cookies, cookies], [about, self.record('file', b'x', path='Default/a')], [about, cookies, self.record('run', b'x')],
                        [about, cookies, ({'kind': 'file', 'size': -1, 'path': 'Default/a'}, b'')], [about, cookies, ({'kind': 'file', 'size': True, 'path': 'Default/a'}, b'')],
                        [about, cookies, self.record('extension', b'x', of=0, path='a')], [about, cookies, self.record('extension', b'x', of='0', path='a')], [({'size': 1}, b'x')], [([], b'')],
                        [self.record('about', b'[]')], [self.record('about', b'{"profile": {}}')], [self.record('about', b'{')], [about, self.record('cookies', b'{}')]):
            self.refused(self.forged(*records))
        self.refused(self.forged(about, cookies, self.record('end', files=5, bytes=1)))

    def test_no_file_comes_twice(self):
        u = pm.Unpack(self.new)
        with self.assertRaises(FileExistsError):
            u.feed(self.forged(*self.first(), self.record('file', b'1', path='Default/a'), self.record('file', b'2', path='Default/a')))
        u.close()
        u = pm.Unpack(self.new)
        with self.assertRaises(OSError):                                # (a file that is to be a folder as well)
            u.feed(self.forged(*self.first(), self.record('file', b'1', path='Default/a'), self.record('file', b'2', path='Default/a/b')))
        u.close()

    def test_the_disk_and_the_memory_are_not_filled(self):
        about, cookies = self.first()
        self.refused(self.forged(about, cookies, ({'kind': 'file', 'size': pm.MOST_BYTES, 'path': 'Default/a'}, b'')), 'far more in this file')
        self.refused(self.forged(({'kind': 'about', 'size': pm.MOST_ABOUT + 1}, b'')))
        self.refused(self.forged(about, ({'kind': 'cookies', 'size': pm.MOST_COOKIES + 1}, b'')))
        self.refused(zlib.compress(pm.START + struct.pack('>I', pm.MOST_HEAD + 1)))
        with mock.patch.object(pm.shutil, 'disk_usage', lambda p: mock.Mock(free=pm.KEEP_FREE + 100)):
            self.refused(self.forged(about, cookies, ({'kind': 'file', 'size': 101, 'path': 'Default/a'}, b'')), 'not enough room')
        with mock.patch.object(pm, 'MOST_FILES', 3):
            self.refused(self.forged(about, cookies, *[self.record('file', b'', path=f'Default/{n}') for n in range(4)]), 'far more')
        self.refused(self.forged(about, cookies, ({'kind': 'file', 'size': pm.MOST_SETTINGS + 1, 'path': 'Default/Preferences'}, b'')))
        # a bomb: 50 MB of zeros in 50 KB, behind a record that says it is small
        bomb = zlib.compress(zlib.decompress(self.forged(about, cookies, self.record('file', b'x', path='Default/a'))) + b'\0' * 50_000_000)
        self.assertLess(len(bomb), 100_000)
        tracemalloc.start()
        try:
            self.refused(bomb)
            self.assertLess(tracemalloc.get_traced_memory()[1], 10_000_000, 'only one block is unpacked at a time')
        finally:
            tracemalloc.stop()

    def test_the_settings_of_the_browser_are_cleaned_in_every_spelling(self):
        """Windows takes Preferences and preferences for the same file, and so would the browser"""
        settings = b'{"proxy": {"mode": "fixed_servers"}, "extensions": {"settings": {"x": {}}}, "a": 1}'
        for name in ('Default/Preferences', 'Default/preferences', 'Default/PREFERENCES'):
            u = pm.Unpack(self.new)
            u.feed(self.forged(*self.first(), self.record('file', settings, path=name)))
            self.assertEqual(os.listdir(os.path.join(self.new, 'Default')), ['Preferences'])
            self.assertEqual(json.loads(self.read('Default/Preferences', base=self.new)), {'extensions': {}, 'a': 1})
            u.close()
        u = pm.Unpack(self.new)
        with self.assertRaises(FileExistsError):
            u.feed(self.forged(*self.first(), self.record('file', settings, path='Default/Preferences'), self.record('file', b'{}', path='Default/preferences')))
        u.close()

    def test_names_that_only_look_like_those_of_the_browser(self):
        long_s, kelvin = '\u017f', '\u212a'
        for path in (f'Default/{long_s}ecure Preferences', f'Default/Preference{long_s}', f'Default/Networ{kelvin}/Cookies', f'Default/Network/Coo{kelvin}ies', f'Default/Exten{long_s}ions/a/x.js'):
            self.assertIs(pm.wanted(path), False, path)
        self.assertIs(pm.wanted('Default/IndexedDB/https_\u00e4.example_0/blob'), True)

    def test_a_newer_format(self):
        self.refused(self.forged(*self.first(), start=b'GhostCore profile 2\n'), 'made by a newer GhostCore')

    def test_what_is_said_about_the_profile_is_cut_to_size(self):
        about = pm.checked_about({'profile': {'id': 'x'}, 'engine': 'e' * 100, 'created': 'today', 'cookies': 'many', 'extensions': [{'name': 'n' * 200, 'id': 'zz'}, {'name': '../..', 'id': 'a' * 32}]})
        self.assertEqual((len(about['engine']), about['created'], about['cookies'], about['bytes']), (40, 0, 0, 0))
        self.assertEqual([(len(e['name']), e['id']) for e in about['extensions']], [(80, ''), (5, 'a' * 32)])
        self.assertEqual(pm.extension_place(about['extensions'], 1), os.path.join('moved_extensions', '2_extension'))


class LongNames(InAFolder):
    """Websites with long names make files whose path has more than 260 characters.  Windows finds those only under a special form of the path (long_path)."""
    REL = 'Default/IndexedDB/' + '/'.join('x' * 120 + str(n) for n in range(3)) + '/blob'

    def put(self, rel, data=b'x', base=None):
        path = pm.long_path(os.path.join(base or self.old, *rel.split('/')))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data)

    def test_they_travel_too(self):
        self.put(self.REL, b'far away')
        u = pm.Unpack(self.new)
        u.feed(b''.join(pm.pack(self.about(), COOKIES, pm.files_of(self.old))))
        self.assertTrue(u.complete)
        with open(pm.long_path(os.path.join(self.new, *self.REL.split('/'))), 'rb') as f:
            self.assertEqual(f.read(), b'far away')
        u.close()
        self.assertFalse(os.path.exists(self.new))

    def test_erasing_a_profile_leaves_nothing_of_them(self):
        import server
        base = os.path.join(self.home.name, 'profiles')
        folder = os.path.join(base, 'p-1_Shop')
        self.put(self.REL, base=folder)
        with mock.patch.object(server, 'PROFILES_BASE_DIR', base):
            server.erasing.erase_browser_data(folder)
        self.assertEqual(os.listdir(base), [])


class Extensions(InAFolder):
    def test_ids(self):
        folder = os.path.join(self.home.name, 'e')
        self.put('manifest.json', b'{"name": "A"}', base=folder)
        ids = pm.extension_ids(folder)
        self.assertTrue(all(len(i) == 32 and set(i) <= set('abcdefghijklmnop') for i in ids))
        # with a key the id comes from it and not from the folder: sha256("hello") begins with 2cf24dba5fb0a30e, and Chrome writes a for 0, b for 1 ... p for f
        self.put('manifest.json', json.dumps({'name': 'B', 'key': 'aGVsbG8='}).encode(), base=folder)
        self.assertEqual(pm.extension_ids(folder), ['cmpcenlkfplakdaocgoidlckmfljocjo'])
        self.put('manifest.json', json.dumps({'name': 'B', 'key': '-----BEGIN PUBLIC KEY-----\naGVs\nbG8=\n-----END PUBLIC KEY-----'}).encode(), base=folder)
        self.assertEqual(pm.extension_ids(folder), ['cmpcenlkfplakdaocgoidlckmfljocjo'], 'a key in its long form')
        self.put('manifest.json', json.dumps({'name': 'B', 'key': '***'}).encode(), base=folder)
        self.assertEqual(pm.extension_ids(folder), ids)

    def test_the_ones_that_were_installed_inside_the_browser(self):
        on, off, loaded, ours = 'a' * 32, 'b' * 32, 'c' * 32, 'd' * 32
        other = os.path.join(self.home.name, 'unpacked')
        self.put('manifest.json', b'{"name": "Loaded"}', base=other)
        for i in (on, off):
            self.put(f'Default/Extensions/{i}/1.0_0/manifest.json', json.dumps({'name': 'Name of ' + i[0], 'key': 'aGVsbG8='}).encode())
        entries = {on: {'location': 1, 'path': f'{on}\\1.0_0', 'disable_reasons': []}, off: {'location': 1, 'path': f'{off}\\1.0_0', 'disable_reasons': [1]}, loaded: {'location': 4, 'path': other},
                   ours: {'location': 8, 'path': other}, 'e' * 32: {'location': 5, 'path': 'x'}, 'f' * 32: {'location': 1, 'path': '..\\..\\..'}, 'g' * 32: 5, 'short': {'location': 1}}
        self.put('Default/Secure Preferences', json.dumps({'extensions': {'settings': entries}}).encode())
        self.put('Default/Preferences', b'{"extensions": {}}')
        self.assertEqual([(e['id'], e['name']) for e in pm.installed_extensions(self.old)], [(on, 'Name of a'), (loaded, 'Loaded')])
        self.put('Default/Secure Preferences', b'broken')
        self.assertEqual(pm.installed_extensions(self.old), [])

    def test_data_follows_to_a_new_id(self):
        a, b = 'a' * 32, 'b' * 32
        for rel in (f'Default/Local Extension Settings/{a}/1.log', f'Default/Sync Extension Settings/{a}/2.log', f'Default/IndexedDB/chrome-extension_{a}_0/x', 'Default/IndexedDB/https_a_0/y',
                    f'Default/Local Extension Settings/{"c" * 32}/3.log'):
            self.put(rel, rel.encode())
        pm.rename_data(self.old, a, b)
        self.assertEqual(sorted(rel for rel, _p, _s in pm.files_of(self.old)), sorted([f'Default/Local Extension Settings/{b}/1.log', f'Default/Sync Extension Settings/{b}/2.log',
                         f'Default/IndexedDB/chrome-extension_{b}_0/x', 'Default/IndexedDB/https_a_0/y', f'Default/Local Extension Settings/{"c" * 32}/3.log']))


PAGE = b"""<!doctype html><title>shop</title><script>
const db = new Promise((yes, no) => { const r = indexedDB.open('db', 1); r.onupgradeneeded = () => r.result.createObjectStore('s'); r.onsuccess = () => yes(r.result); r.onerror = no; });
const ask = q => new Promise(yes => { q.onsuccess = () => yes(q.result); });
(async () => {
  const d = await db, before = { cookie: document.cookie, local: localStorage.getItem('basket'), idb: await ask(d.transaction('s').objectStore('s').get('k')) };
  document.cookie = 'visit=now';
  if (!before.local) {
    document.cookie = 'seen=1; max-age=86400';
    localStorage.setItem('basket', '3 apples');
    await ask(d.transaction('s', 'readwrite').objectStore('s').put('idb value', 'k'));
  }
  await fetch('/tell', { method: 'POST', body: JSON.stringify(before) });
})();
</script>"""
WORKER = """(async () => { const kept = await chrome.storage.local.get('secret'); await fetch('%s/ext', { method: 'POST', body: JSON.stringify({ id: chrome.runtime.id, kept: kept.secret || null }) });
if (!kept.secret) await chrome.storage.local.set({ secret: 'extension value' }); })();"""


class ARealMove(unittest.TestCase):
    """A profile is used in one GhostCore, packed, and brought into another one with another home folder."""

    def setUp(self):
        h.need_browser()
        self.told, test = [], self

        class Shop(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Type', 'text/html')
                if self.path == '/':
                    self.send_header('Set-Cookie', 'login=alice; Path=/; HttpOnly; Max-Age=86400')
                self.end_headers()
                self.wfile.write(PAGE)

            def do_OPTIONS(self):
                self.send_response(204)
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                test.told.append((self.path, dict(body, header=self.headers.get('Cookie'))))
                self.send_response(200)
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
        self.shop = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Shop)
        threading.Thread(target=self.shop.serve_forever, daemon=True).start()
        self.addCleanup(self.shop.server_close)
        self.addCleanup(self.shop.shutdown)
        self.url = f'http://localhost:{self.shop.server_port}/'
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.extension = os.path.join(self.home.name, 'keeper')
        os.makedirs(self.extension)
        with open(os.path.join(self.extension, 'manifest.json'), 'w', encoding='utf-8') as f:
            json.dump({'manifest_version': 3, 'name': 'Keeper', 'version': '1', 'permissions': ['storage'], 'host_permissions': ['<all_urls>'], 'background': {'service_worker': 'w.js'}}, f)
        with open(os.path.join(self.extension, 'w.js'), 'w', encoding='utf-8') as f:
            f.write(WORKER % self.url[:-1])

    def visit(self, s, pid):
        """Open the profile, wait until page and extension have told what they know, close it."""
        self.told.clear()
        s.call('POST', '/api/profiles/launch', {'id': pid})
        s.wait_active([pid])
        self.wait_for({'/tell', '/ext'})
        s.call('POST', '/api/profiles/stop', {'id': pid})
        return dict(self.told)

    def wait_for(self, wanted):
        deadline = time.time() + 30
        while {p for p, _b in self.told} != wanted and time.time() < deadline:
            time.sleep(0.1)
        time.sleep(1.0)

    def bring_in(self, s, data, size=100_000, **finish):
        ticket = s.call('POST', '/api/profiles/unpack/start', {})[1]['ticket']
        for n, at in enumerate(range(0, len(data), size)):
            status, _h, body = s.raw('POST', f'/api/profiles/unpack/part?ticket={ticket}&n={n}', data[at:at + size], headers={'Content-Type': 'application/octet-stream'})
            answer = json.loads(body)
            self.assertEqual(status, 200, answer)
        self.assertTrue(answer['complete'])
        return answer['about'], s.call('POST', '/api/profiles/unpack/finish', {'ticket': ticket, 'extensions': True, **finish})

    def test_everything_is_there_on_the_other_pc(self):
        proxy = {'enabled': False, 'type': 'SOCKS5', 'ip': '', 'port': '', 'privateNetwork': True}
        old = h.profile('p-1', 'Shop Berlin', proxy=proxy, startUrl=self.url, customExtensions=[self.extension], group='Shops', notes='a note', automationPort=True)
        with h.Server(profiles=[old], browser=True) as s:
            first = self.visit(s, 'p-1')
            self.assertEqual((first['/tell']['cookie'], first['/tell']['local'], first['/ext']['kept']), ('', None, None), 'nothing was there before')
            self.assertEqual(self.visit(s, 'p-1')['/ext']['kept'], 'extension value')
            self.assertEqual(s.call('POST', '/api/profiles/pack', {'id': 'nobody'})[0], 404)
            status, headers, closed = s.raw('POST', '/api/profiles/pack', {'id': 'p-1'})
            self.assertEqual((status, headers.get('transfer-encoding')), (200, 'chunked'))
            self.told.clear()
            s.call('POST', '/api/profiles/launch', {'id': 'p-1'})
            s.wait_active(['p-1'])
            self.wait_for({'/tell', '/ext'})
            status, answer = s.call('POST', '/api/profiles/pack', {'id': 'p-1'})
            self.assertEqual((status, answer.get('open')), (409, True), 'not while its browser is open')
            status, _headers, data = s.raw('POST', '/api/profiles/pack', {'id': 'p-1', 'close': True})
            self.assertEqual((status, s.call('GET', '/api/profiles/active')[1]['activePids']), (200, {}), 'unless it may be closed')
            told = [pm.Unpack(os.path.join(self.home.name, str(n), 'x')) for n in range(2)]
            for u, stream in zip(told, (closed, data)):
                os.makedirs(os.path.dirname(u.folder))
                u.feed(stream)
            self.assertEqual([sorted(c['name'] for c in u.cookies) for u in told], [['login', 'seen'], ['login', 'seen', 'visit']], 'the open browser still has the ones that end with it')
        with h.Server(profiles=[], browser=True) as s:
            about, (status, done) = self.bring_in(s, data)
            self.assertEqual((about['name'], about['extensions'], about['here']), ('Shop Berlin', ['Keeper'], False))
            self.assertGreaterEqual(about['cookies'], 3)
            self.assertEqual((status, done['id'], done['cookies'], done['extensions'], done['changes']), (200, 'p-1', {'count': about['cookies'], 'failed': 0}, 1, []), done)
            stored = next(p for p in done['profiles'] if p['id'] == 'p-1')
            self.assertEqual((stored['group'], stored['notes'], stored['startUrl']), ('Shops', 'a note', self.url))
            self.assertNotIn('automationPort', stored, 'a file opens no door')
            self.assertNotIn('privateNetwork', stored['proxy'])
            there = self.visit(s, 'p-1')
            self.assertEqual((there['/tell']['local'], there['/tell']['idb']), ('3 apples', 'idb value'))
            self.assertEqual(set(there['/tell']['cookie'].split('; ')), {'seen=1', 'visit=now'}, 'also a cookie that would have ended with the session')
            self.assertIn('login=alice', there['/tell']['header'], 'and one that pages cannot read')
            self.assertEqual(there['/ext']['kept'], 'extension value', 'the extension has its data')
            self.assertNotEqual(there['/ext']['id'], first['/ext']['id'], '(although it lives in another folder and so has another id)')
            # once more: the profile is there already, so it becomes a second one with the same noise
            about, (status, again) = self.bring_in(s, data, extensions=False)
            self.assertTrue(about['here'])
            self.assertNotEqual(again['id'], 'p-1')
            second = next(p for p in again['profiles'] if p['id'] == again['id'])
            self.assertEqual((second['fingerprintSeed'], second['customExtensions'], len(again['profiles'])), ('p-1', [], 2))
            self.assertEqual([n for n in os.listdir(os.path.join(s.tmp, 'GhostCoreProfiles')) if n.startswith('_')], [], 'nothing is left over')
            self.assertEqual(s.call('GET', '/api/profiles/leftovers')[1]['folders'], [])

    def test_what_can_go_wrong(self):
        about = {'profile': {'id': 'p-9', 'name': 'New'}, 'engine': '999.0.0.0', 'extensions': []}
        newer = b''.join(pm.pack(about, [], []))
        fine = b''.join(pm.pack(dict(about, engine='100.0.0.0'), [{'name': 'a', 'value': 'b', 'domain': 'x.example'}], []))
        with h.Server(profiles=[], browser=True) as s:
            def part(ticket, n, data, kind='application/octet-stream'):
                status, _h, body = s.raw('POST', f'/api/profiles/unpack/part?ticket={ticket}&n={n}', data, headers={'Content-Type': kind})
                return status, json.loads(body)
            start = lambda: s.call('POST', '/api/profiles/unpack/start', {})[1]['ticket']
            status, answer = part(start(), 0, newer)
            self.assertEqual(status, 400)
            self.assertIn('Update the browser engine on this PC first', answer['error'])
            self.assertEqual(part(start(), 1, fine)[0], 400, 'pieces come in order')
            self.assertEqual(part('nonsense', 0, fine)[0], 404)
            self.assertEqual(part(start(), 0, fine, 'application/json')[0], 415)
            s.call('POST', '/api/profiles/unpack/stop', {'ticket': ''})
            ticket = start()
            self.assertEqual(part(ticket, 0, fine[:-20])[0], 200)
            status, answer = s.call('POST', '/api/profiles/unpack/finish', {'ticket': ticket})
            self.assertEqual((status, 'ends too early' in answer['error']), (400, True))
            self.assertEqual(s.call('POST', '/api/profiles/unpack/finish', {'ticket': ticket})[0], 404, 'it is gone then')
            self.assertEqual(s.call('GET', '/api/profiles')[1]['profiles'], [])
            # the engine cannot start: nothing is left behind
            with open(s.env['GHOSTCORE_CHROMIUM_PATH'], 'w', encoding='utf-8') as f:
                f.write('#!/bin/sh\nexit 1\n')
            _about, (status, answer) = self.bring_in(s, fine)
            self.assertEqual((status, answer['error'].startswith('The profile was not brought in: ')), (500, True), answer)
            self.assertEqual(s.call('GET', '/api/profiles')[1]['profiles'], [])
            self.assertEqual([n for n in os.listdir(os.path.join(s.tmp, 'GhostCoreProfiles'))], [])


if __name__ == '__main__':
    unittest.main()
