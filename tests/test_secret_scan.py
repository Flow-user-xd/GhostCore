import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'tools')))
import secret_scan  # noqa: E402


class SecretScanTests(unittest.TestCase):
    def write(self, d, name, text):
        path = os.path.join(d, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        return path

    def test_private_file_names_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ('profiles.json', 'proxies.json', 'proxies.json.bak', 'a/profiles.json', 'x.bak', 'ghostcore.log', 'ghostcore.token', 'profiles.json.bak.1', 'proxies.json.corrupt-20260101-000000', 'cookies_Rig_prof-1.json'):
                self.assertTrue(secret_scan.scan_file(self.write(d, name, '{}')), name)

    def test_proxy_url_login_blocked_but_placeholders_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(secret_scan.scan_file(self.write(d, 'a.md', 'use http://' + 'alice' + ':' + 's3cretpw' + '@203.0.113.7:8080 here')))
            self.assertFalse(secret_scan.scan_file(self.write(d, 'b.md', 'format: http://' + 'user:password' + '@host:port')))
            self.assertFalse(secret_scan.scan_file(self.write(d, 'c.md', 'see https://example.com/a:b')))

    def test_json_password_values(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(secret_scan.scan_file(self.write(d, 'cfg.json', json.dumps({'proxy': {'password': 'hunter22'}}))))
            self.assertFalse(secret_scan.scan_file(self.write(d, 'cfg2.json', json.dumps({'proxy': {'password': ''}}))))

    def test_sealed_blob_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(secret_scan.scan_file(self.write(d, 'x.txt', 'ghostcore-dpapi:v1:' + 'A' * 40)))

    def test_clean_source_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(secret_scan.scan_file(self.write(d, 'ok.py', 'password = input("pw")\nprint(1)\n')), [])


if __name__ == '__main__':
    unittest.main()
