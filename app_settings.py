"""The dashboard's own settings (settings.json next to server.py): a few switches for the whole program, changed on the Settings page.

Only the names below exist, each with a fixed type.  A file that was edited by hand, damaged or written by another version cannot bring in anything else: what does not fit
falls back to the default.  Nothing secret belongs in here.
"""
import time

import store

DEFAULTS = {
    'engineCheck': True,             # look once a day, while a dashboard is open, whether there is a newer browser engine (asks GitHub's public list)
    'warnExitChange': True,          # say so when a profile comes out in another country or at another address than at its last start
    'askCountryChange': False,       # another country: do not open the browser before the person says yes
    'warnSharedExit': True,          # say so when two profiles come out at the same address
    'strictGpu': True,               # random profiles: only graphics cards of the same family as this PC's own (profile_rules.py, "relatives")
    'killSwitch': False,             # the person wants the rule in the Windows Firewall (firewall.py): say so when it is gone
    'lockMinutes': 15,               # with a password (dashboard_lock.py): the dashboard locks itself after so long without use; 0: never by itself
    'trayHint': False,               # the message that shows where the icon beside the clock is was seen once
    'engineLater': '',               # "Later" was clicked for this engine version ...
    'engineLaterUntil': 0,           # ... until then (seconds since 1970)
}
SWITCHES = ('engineCheck', 'warnExitChange', 'askCountryChange', 'warnSharedExit', 'strictGpu')         # what may be changed just like that (the kill switch takes a yes in Windows)
CHOICES = {'lockMinutes': (0, 5, 10, 15, 30, 60)}
CHANGEABLE = SWITCHES + tuple(CHOICES)               # by the dashboard; the rest is GhostCore's own notes
TEXT_LIMIT = 100


def _fits(name, value):
    """`value` in the form it is stored in, or None when it is not of the right type.  (True is a number for Python, but not here.)"""
    if name in CHOICES:
        return value if isinstance(value, int) and not isinstance(value, bool) and value in CHOICES[name] else None
    wanted = type(DEFAULTS[name])
    if wanted is bool:
        return value if isinstance(value, bool) else None
    if wanted is int:
        return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1e11 else None
    return value[:TEXT_LIMIT] if isinstance(value, str) else None


class Settings:
    def __init__(self, path, logger=None):
        self._store = store.get_store(path, logger)
        self._seen = (0.0, None)             # (when, what): they are asked for many times a second

    def _known(self, data):
        out = dict(DEFAULTS)
        for name in DEFAULTS:
            value = _fits(name, data.get(name)) if isinstance(data, dict) else None
            if value is not None:
                out[name] = value
        return out

    def all(self):
        at, known = self._seen
        if known is None or time.time() - at > 2.0:
            try:
                known = self._known(self._store.read(default={}))
            except store.StoreError:         # another program holds the file: what was known a moment ago, else the defaults
                known = known or dict(DEFAULTS)
            self._seen = (time.time(), known)
        return dict(known)

    def get(self, name):
        return self.all()[name]

    def change(self, changes):
        """Store some settings and return all of them.  Raises ValueError with a sentence when a name or a value is not known; then nothing is stored."""
        if not isinstance(changes, dict) or not changes:
            raise ValueError('The request names no setting, so nothing was changed.')
        clean = {}
        for name, value in changes.items():
            if name not in DEFAULTS:
                raise ValueError(f'There is no setting "{str(name)[:40]}", so nothing was changed.')
            clean[name] = _fits(name, value)
            if clean[name] is None:
                raise ValueError(f'The value for "{name}" is not valid, so nothing was changed.')
        stored = self._known(self._store.update(lambda data: dict(self._known(data), **clean), default={}))
        self._seen = (time.time(), stored)
        return dict(stored)
