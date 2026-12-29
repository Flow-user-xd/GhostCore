"""Access for scripts with limited rights.

The text of ghostcore.token opens everything: cookies, proxy logins, settings.  A script that only starts and stops profiles needs less.  For it the Settings page makes a token of its own,
which can be taken back at any time without touching the others.  Two kinds:

  run     sees names and which profiles are open, starts and stops them
  drive   the same, and gets an automation port when it asks for one: it can then control the browser it started, and read its cookies

script_tokens.json holds only a fingerprint of each token (they are long and random, so nobody can guess one from it).  The token itself is shown once, when it is made.
"""
import hashlib
import hmac
import secrets
import time

import store

PREFIX = 'gcs_'
RIGHTS = ('run', 'drive')
MOST = 50


def _fingerprint(token):
    return hashlib.sha256(str(token).encode('utf-8', 'replace')).hexdigest()


class ScriptAccess:
    def __init__(self, path, logger=None):
        self._store = store.get_store(path, logger)
        self._seen = (0.0, [])

    def _known(self):
        at, known = self._seen
        if time.time() - at > 2.0:
            try:
                data = self._store.read(default=[])
            except store.StoreError:                          # another program holds the file: what was known a moment ago
                return known
            known = [t for t in data if isinstance(t, dict) and isinstance(t.get('id'), str) and isinstance(t.get('hash'), str) and len(t['hash']) == 64 and t.get('right') in RIGHTS] if isinstance(data, list) else []
            self._seen = (time.time(), known)
        return known

    def _write(self, tokens):
        self._store.write(tokens, backups=False)
        self._seen = (time.time(), tokens)

    def all(self):
        return [{k: t.get(k) for k in ('id', 'name', 'right', 'created', 'used')} for t in self._known()]

    def add(self, name, right):
        """A new token.  Returns its text, which is stored nowhere.  Raises ValueError with a sentence."""
        if right not in RIGHTS:
            raise ValueError('Choose what the script may do.')
        with self._store.lock:
            known = self._known()
            if not name:
                raise ValueError('Give the token a name, so that you know later which script has it.')
            if any(t['name'].casefold() == name.casefold() for t in known if isinstance(t.get('name'), str)):
                raise ValueError(f'There is already a token called "{name}".')
            if len(known) >= MOST:
                raise ValueError(f'{MOST} tokens are the most GhostCore keeps. Take one back first.')
            token = PREFIX + secrets.token_urlsafe(32)
            self._write(known + [{'id': 'tok-' + secrets.token_hex(6), 'name': name, 'right': right, 'hash': _fingerprint(token), 'created': int(time.time()), 'used': 0}])
        return token

    def remove(self, token_id):
        with self._store.lock:
            known = self._known()
            left = [t for t in known if t['id'] != token_id]
            if len(left) < len(known):
                self._write(left)
            return len(left) < len(known)

    def right_of(self, token):
        """'run', 'drive', or '' for a text that is no such token (any more)."""
        if not str(token or '').startswith(PREFIX):
            return ''
        wanted, found = _fingerprint(token), None
        for t in self._known():
            if hmac.compare_digest(t['hash'], wanted):
                found = t
        if found is None:
            return ''
        now = int(time.time())
        if now - (found.get('used') or 0) > 3600:              # (once an hour is enough to see which ones are still in use)
            try:
                with self._store.lock:
                    self._write([dict(t, used=now) if t['id'] == found['id'] else t for t in self._known()])
            except store.StoreError:
                pass
        return found['right']
