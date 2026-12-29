"""The password of the dashboard, and when it locks itself.

GhostCore is open for whoever sits at this PC: start.bat opens the dashboard.  With a password it asks first: after GhostCore was started, when nobody has used the dashboard for some
minutes, and after "Lock now".  Open profiles run on, and so do scripts, which have the access token.

Good against somebody who sits down at this PC and clicks.  Not against somebody who can read or change the files of this Windows user: the token lies in ghostcore.token, and without
password.json there is no password.

  * password.json holds a salt and what PBKDF2-SHA-256 makes of the password, never the password itself.
  * Whoever typed it in gets a ticket (a cookie), signed with a key that is a new one after every start and every lock: locking is throwing that key away.
  * After three wrong tries the next one has to wait.
"""
import base64
import hashlib
import hmac
import json
import math
import os
import secrets
import threading
import time
import uuid

ROUNDS = 600_000
SHORTEST = 6
FRESH_SECONDS = 300                  # so long after typing it nobody is asked again before a password or a cookie is given out
FREE_TRIES, LONGEST_WAIT = 3, 60


class LockError(Exception):
    """The text is a sentence for the person."""


def _hash(password, salt, rounds):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8', 'surrogatepass'), salt, rounds)


class Lock:
    def __init__(self, path, secret, minutes, logger=None):
        """`secret`: bytes nobody else knows.  `minutes()`: after how many minutes without use it locks itself; 0: never."""
        self._path, self._secret, self._minutes, self._logger = path, secret, minutes, logger
        self._guard = threading.RLock()
        self._key, self._open, self._used = b'', False, (0.0, 0.0)
        self._wrong, self._wait_until = 0, 0.0
        self.problem = ''
        self._known = self._read()
        self.lock()

    # ------------------------------------------------------------------ the file
    def _read(self):
        """What is stored, or None when there is no password.  A file nobody can read means locked, not open."""
        for attempt in range(6):
            try:
                with open(self._path, encoding='utf-8') as f:
                    data = json.load(f)
                found = {'salt': base64.b64decode(data['salt'], validate=True), 'rounds': int(data['rounds']), 'hash': base64.b64decode(data['hash'], validate=True)}
                if not (found['salt'] and len(found['hash']) == 32 and 1 <= found['rounds'] <= 10_000_000):
                    raise ValueError('it holds no password')
                return found
            except FileNotFoundError:
                return None
            except OSError as e:                             # (another program holds it for a moment)
                self.problem = f'password.json could not be read ({e.strerror or e}).'
                time.sleep(0.1 * (attempt + 1))
            except (ValueError, TypeError, KeyError) as e:
                self.problem = 'password.json is damaged.'
                if self._logger:
                    self._logger.error(f'[Lock] password.json is damaged ({e}): the dashboard stays locked. README.md says what to do.')
                break
        return {}

    def _write(self, known):
        text = json.dumps({'about': 'Password of the GhostCore dashboard. Forgotten? See "Password and lock" in README.md.', 'rounds': known['rounds'],
                           **{k: base64.b64encode(known[k]).decode('ascii') for k in ('salt', 'hash')}}, indent=2)
        tmp = f'{self._path}.{uuid.uuid4().hex[:8]}.tmp'
        try:
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    # ------------------------------------------------------------------ open or locked
    def is_set(self):
        return self._known is not None

    def _idle(self):
        """Seconds since the dashboard was used.  Two clocks: one that somebody can set back, and one that may stand still while the PC sleeps."""
        return max(time.time() - self._used[0], time.monotonic() - self._used[1], 0.0)

    def is_open(self):
        """Is it open for the one who typed the password in?  (Asking is what locks it when the time is over.)"""
        if not self.is_set():
            return True
        with self._guard:
            minutes = self._minutes()
            if self._open and minutes and self._idle() >= minutes * 60:
                if self._logger:
                    self._logger.info(f'[Lock] Nobody used the dashboard for {minutes} minutes: it is locked.')
                self.lock()
            return self._open

    def locks_in(self):
        """Seconds until it locks itself, or None."""
        minutes = self._minutes()
        return max(0, math.ceil(minutes * 60 - self._idle())) if self.is_set() and self.is_open() and minutes else None

    def used(self, seconds_ago=0):
        """Somebody used the dashboard, `seconds_ago`."""
        with self._guard:
            if 0 <= seconds_ago < self._idle():
                self._used = (time.time() - seconds_ago, time.monotonic() - seconds_ago)

    def lock(self):
        with self._guard:
            self._key, self._open = secrets.token_bytes(32), False

    # ------------------------------------------------------------------ the password
    def _right(self, text):
        return bool(self._known) and hmac.compare_digest(_hash(text, self._known['salt'], self._known['rounds']), self._known['hash'])

    def enter(self, text):
        """The right password opens it and returns a ticket.  Anything else raises LockError."""
        with self._guard:                                    # (one after the other: nobody gets more tries by asking twenty times at once)
            if self._known == {}:
                raise LockError(f'{self.problem} README.md says what to do ("Password and lock").')
            wait = self._wait_until - time.monotonic()
            if wait > 0:
                raise LockError(f'Too many wrong tries. Wait {math.ceil(wait)} seconds.')
            if not isinstance(text, str) or not self._right(text):
                self._wrong += 1
                if self._wrong >= FREE_TRIES:
                    self._wait_until = time.monotonic() + min(LONGEST_WAIT, 5 * 2 ** min(self._wrong - FREE_TRIES, 10))
                if self._logger:
                    self._logger.warning('[Lock] A wrong password was typed in.')
                raise LockError('This is not the password.')
            self._wrong, self._wait_until = 0, 0.0
            self._open, self._used = True, (time.time(), time.monotonic())
            return self._ticket()

    def change(self, old, new):
        """Set, change or (new='') remove it.  Every other browser is locked then; this one gets the ticket that is returned."""
        with self._guard:
            if self.is_set():
                self.enter(old)
            if not isinstance(new, str) or 0 < len(new) < SHORTEST:
                raise LockError(f'Use at least {SHORTEST} characters.')
            try:
                if new:
                    salt = secrets.token_bytes(16)
                    known = {'salt': salt, 'rounds': ROUNDS, 'hash': _hash(new, salt, ROUNDS)}
                    self._write(known)
                else:
                    known = None
                    if os.path.exists(self._path):
                        os.remove(self._path)
            except OSError as e:
                raise LockError(f'password.json could not be changed ({e.strerror or e}), so the password is the same as before.') from e
            self._known, self.problem = known, ''
            self.lock()
            self._open, self._used = True, (time.time(), time.monotonic())
            return self._ticket()

    # ------------------------------------------------------------------ tickets
    def _sign(self, body):
        return hmac.new(self._secret + self._key, body.encode('ascii', 'replace'), hashlib.sha256).hexdigest()

    def _ticket(self):
        body = f'{int(time.time())}.{secrets.token_urlsafe(9)}'
        return f'{body}.{self._sign(body)}'

    def _typed_at(self, tickets):
        """When the password was typed in for one of these tickets (the latest), or None: none of them is good."""
        found = []
        for ticket in tickets:
            body, _, signature = str(ticket or '').rpartition('.')
            if body and hmac.compare_digest(signature.encode('utf-8', 'replace'), self._sign(body).encode('ascii')):
                found.append(int(body.split('.')[0]))
        return max(found, default=None)

    def admits(self, tickets):
        return not self.is_set() or (self.is_open() and self._typed_at(tickets) is not None)

    def is_fresh(self, tickets):
        """Was the password typed in just now?  (Without a password: yes.)"""
        if not self.is_set():
            return True
        at = self._typed_at(tickets) if self.is_open() else None
        return at is not None and 0 <= time.time() - at <= FRESH_SECONDS
