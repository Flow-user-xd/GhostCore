"""The probe's judge for the notification permission and navigator's property list (fix 23), with made-up reports."""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests', 'mismatch_probe'))
import check  # noqa: E402

GOOD = {'permission': 'default', 'state': 'prompt', 'own': '', 'real': True, 'getter': 'prompt', 'order': 'geolocation,midi,notifications,persistent-storage'}
OLD = {'permission': 'default', 'state': 'prompt', 'own': 'state,name,onchange', 'real': True, 'getter': 'ERR:Illegal invocation', 'order': 'notifications,geolocation,midi,persistent-storage'}


class _Exp(dict):
    def __missing__(self, key):
        return 158 if key == 'chrome_major' else ['de-DE', 'de']


def rows(notif=GOOD, names=('mediaSession', 'globalPrivacyControl', 'constructor'), gpc=False, headers=('host',)):
    native = {'main': {}, 'seams': {'notif': GOOD, 'navNames': ['mediaSession', 'constructor'], 'gpc': 'absent'}}
    ghost = copy.deepcopy(native)
    ghost['seams'] = {'notif': notif, 'navNames': list(names), 'gpc': gpc}
    ghost['net'] = {'echo': {h: 'x' for h in headers}}
    return {n: s for s, n, _ in check.evaluate(native, ghost, _Exp()) if 'notifications permission' in n or 'globalPrivacy' in n or 'Sec-GPC' in n}


class PermissionAndPropertyList(unittest.TestCase):
    def test_a_fixed_profile_passes_all_four(self):
        self.assertEqual(sorted(rows().values()), ['PASS'] * 4)

    def test_each_old_difference_fails_its_own_line(self):
        for change, word in (({'notif': OLD}, 'notifications'), ({'names': ('constructor', 'mediaSession')}, 'same order'), ({'gpc': 'absent'}, 'there and false'),
                             ({'gpc': True}, 'there and false'), ({'headers': ('host', 'sec-gpc')}, 'Sec-GPC')):
            failed = [n for n, s in rows(**change).items() if s == 'FAIL']
            self.assertEqual(len(failed), 1, (change, failed))
            self.assertIn(word, failed[0])

    def test_a_report_from_an_older_probe_has_none_of_these_lines(self):
        got = check.evaluate({'main': {}, 'seams': {}}, {'main': {}, 'seams': {}}, _Exp())
        self.assertFalse([n for _, n, _ in got if 'notifications permission' in n or 'Sec-GPC' in n])


if __name__ == '__main__':
    unittest.main()
