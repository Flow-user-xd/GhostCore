"""The automatic backup: whenever something changed, an encrypted copy of all settings goes into a folder the person chose (a USB drive, another disk, a folder that OneDrive keeps in step).

The daily copies in backups/ lie on the same disk as the originals: they help after a mistake, not after a broken disk or a stolen PC.

  * One file a day, <folder>/GhostCore backups/ghostcore_backup_<PC>_<date>.json; what changes later on that day replaces it, at most once an hour.  The newest 14 are kept.
  * The same file as "Back up all profiles… with proxy passwords" makes (sealed_file.py), so "Restore from a backup file…" opens it, also on another PC, with the password that was chosen here.
  * That password is not stored.  auto_backup.json holds the key that was made from it, and Windows seals that for this Windows user.
  * Every file is read back from the disk and opened before it counts.
"""
import base64
import datetime
import hashlib
import json
import os
import re
import socket
import sys
import threading
import time
import uuid

import sealed_file
import secure_store
import store

FOLDER = 'GhostCore backups'
KEEP, EVERY = 14, 3600
REMIND_AFTER = 3 * 86400             # a USB drive is not always there: say something when there was no backup for so long although something changed
SHORTEST = 8
FOREIGN = 'The key for the files was made by another Windows user. Set the automatic backup up again.'


class BackupError(Exception):
    """The text is a sentence for the person."""


def _reason(e):
    return e.strerror or str(e) if isinstance(e, OSError) else str(e)


def suggestions():
    """Folders on this PC that are a good place: they are kept in step with the internet, or lie on another drive."""
    found, home = [], os.path.expanduser('~')
    places = [(os.environ.get(name), 'OneDrive') for name in ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial')]
    places += [(os.path.join(home, name), name) for name in ('OneDrive', 'Dropbox', 'Google Drive', 'My Drive')]
    if sys.platform == 'win32':
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.SetErrorMode(1)                             # (an empty card reader is no reason for a message window)
        system, letters = os.environ.get('SystemDrive', 'C:').upper(), kernel32.GetLogicalDrives()
        kinds = {2: 'USB drive or card', 3: 'another drive of this PC', 4: 'network drive'}
        for n in range(26):
            root = f'{chr(65 + n)}:\\'
            if letters >> n & 1 and root[:2] != system:
                places.append((root, kinds.get(kernel32.GetDriveTypeW(ctypes.c_wchar_p(root)))))
    for path, what in places:
        if path and what and os.path.isdir(path) and os.path.normcase(path) not in [os.path.normcase(f['folder']) for f in found]:
            found.append({'folder': path, 'what': what})
    return found


class AutoBackup:
    def __init__(self, path, content, own_folders, logger=None):
        """`content()`: what goes into the file, passwords included.  `own_folders`: GhostCore's own, where a copy would be gone together with the original."""
        self._store, self._content, self._own, self._logger = store.get_store(path, logger), content, own_folders, logger
        self._guard = threading.RLock()
        self._next_try = 0.0
        self._pc = re.sub(r'[^A-Za-z0-9]+', '-', os.environ.get('COMPUTERNAME') or socket.gethostname()).strip('-')[:40] or 'PC'          # two PCs may use the same folder

    # ------------------------------------------------------------------ what is known
    def _known(self):
        """{'folder', 'salt', 'rounds', 'key', 'last', 'problem'}, or None when it is not set up (or the file cannot be used)."""
        data = self._store.read(default={})
        if not isinstance(data, dict) or not isinstance(data.get('folder'), str) or not data['folder']:
            return None
        try:
            salt, rounds = base64.b64decode(data['salt'], validate=True), int(data['rounds'])
            sealed = secure_store.reveal_secret(data['key'])
            key = None if secure_store.is_protected(sealed) else base64.b64decode(sealed, validate=True)      # None: another Windows user made it
        except (KeyError, TypeError, ValueError):
            return None
        part = lambda name: data[name] if isinstance(data.get(name), dict) else None
        return {'folder': data['folder'], 'salt': salt, 'rounds': rounds, 'key': key, 'last': part('last'), 'problem': part('problem') if key else {'text': FOREIGN, 'since': 1}}

    def _note(self, known, **news):
        known = dict(known, **news)
        text = lambda b: base64.b64encode(b).decode('ascii')
        try:
            key = secure_store.seal_key(text(known['key']))
        except secure_store.CannotSeal as e:
            raise BackupError(str(e)) from None
        self._store.write({'folder': known['folder'], 'salt': text(known['salt']), 'rounds': known['rounds'], 'key': key,
                           'last': known['last'], 'problem': known['problem']}, backups=False)
        return known

    def state(self):
        known = self._known()
        if known is None:
            return {'set': False}
        return {'set': True, 'folder': known['folder'], 'place': os.path.join(known['folder'], FOLDER), 'last': known['last'] and {k: known['last'].get(k) for k in ('at', 'file', 'profiles', 'proxies')},
                'problem': known['problem'], 'keeps': KEEP}

    def reminder(self):
        """A sentence when it has not worked for some days, else ''."""
        known = self._known()
        problem = known and known['problem']
        return str(problem.get('text')) if problem and isinstance(problem.get('since'), int) and time.time() - problem['since'] > REMIND_AFTER else ''

    # ------------------------------------------------------------------ setting it up
    def _checked_folder(self, folder):
        folder = str(folder or '').strip().strip('"').strip()
        if not folder:
            raise BackupError('Choose a folder.')
        if folder.replace('/', '\\').startswith('\\\\'):
            raise BackupError('A network address cannot be used here. Give the network folder a drive letter in Windows first.')
        if not os.path.isabs(folder) or (sys.platform == 'win32' and not os.path.splitdrive(folder)[0]):
            raise BackupError('Type the whole path, for example D:\\Backups.')
        if not os.path.isdir(folder):
            raise BackupError('This folder does not exist, or its drive is not connected.')
        real = os.path.normcase(os.path.realpath(folder))
        for own in self._own:
            own = os.path.normcase(os.path.realpath(own))
            if real == own or real.startswith(own.rstrip(os.sep) + os.sep):
                raise BackupError("This is one of GhostCore's own folders. A copy in there is gone together with the original.")
        return os.path.normpath(folder)

    def set_up(self, folder, password):
        """Choose the folder and the password of the files ('' keeps the one that is set), and make the first backup.  Raises BackupError; then nothing has changed."""
        folder = self._checked_folder(folder)
        with self._guard:
            known = self._known()
            if password:
                if len(password) < SHORTEST:
                    raise BackupError(f'Use at least {SHORTEST} characters for the password of the files.')
                salt, rounds = sealed_file.new_salt(), sealed_file.ROUNDS
                new = {'salt': salt, 'rounds': rounds, 'key': sealed_file.key_of(password, salt, rounds)}
            elif known and known['key']:
                new = {k: known[k] for k in ('salt', 'rounds', 'key')}
            else:
                raise BackupError('Choose a password for the files.')
            last = self._write(dict(new, folder=folder))
            self._note(dict(new, folder=folder), last=last, problem=None)

    def switch_off(self):
        """The files stay where they are."""
        with self._guard:
            self._store.write({}, backups=False)

    # ------------------------------------------------------------------ making one
    @staticmethod
    def _digest(content):
        return hashlib.sha256(json.dumps({k: v for k, v in content.items() if k != 'created'}, sort_keys=True).encode('utf-8')).hexdigest()

    def _write(self, known):
        """Write today's file and look at it again.  Returns the note about it."""
        if not os.path.isdir(known['folder']):
            raise BackupError(f"The folder {known['folder']} is not there. Is its drive connected?")
        if known['key'] is None:
            raise BackupError(FOREIGN)
        content, folder = self._content(), os.path.join(known['folder'], FOLDER)
        digest = self._digest(content)
        name = f'ghostcore_backup_{self._pc}_{datetime.date.today().isoformat()}.json'
        path, tmp = os.path.join(folder, name), os.path.join(folder, f'{name}.{uuid.uuid4().hex[:8]}.tmp')
        try:
            text = json.dumps(sealed_file.seal(content, known['key'], known['salt'], known['rounds']), indent=2)
            os.makedirs(folder, exist_ok=True)
            try:
                with open(tmp, 'w', encoding='utf-8') as f:
                    f.write(text)
                    f.flush()
                    os.fsync(f.fileno())
                for attempt in range(8):
                    try:
                        os.replace(tmp, path)
                        break
                    except PermissionError:                  # the program that keeps the folder in step looks at the old one
                        if attempt == 7:
                            raise
                        time.sleep(0.25)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
            with open(path, encoding='utf-8') as f:
                if self._digest(sealed_file.unseal(json.load(f), key=known['key'])) != digest:
                    raise BackupError('The file on the disk is not the one that was written.')
        except (OSError, ValueError, sealed_file.SealError) as e:
            raise BackupError(f'The backup could not be written to {folder} ({_reason(e)}).') from e
        self._tidy(folder)
        return {'at': int(time.time()), 'file': name, 'profiles': len(content['profiles']), 'proxies': len(content['proxies']), 'digest': digest}

    def _tidy(self, folder):
        """Only files that were made here: the name says so, and what is in them too."""
        mine = re.compile(re.escape(f'ghostcore_backup_{self._pc}_') + r'\d{4}-\d{2}-\d{2}\.json')
        try:
            for name in sorted(n for n in os.listdir(folder) if mine.fullmatch(n))[:-KEEP]:
                path = os.path.join(folder, name)
                with open(path, encoding='utf-8') as f:
                    head = f.read(200)
                if '"ghostcoreBackup": 2' in head and '"encrypted": true' in head:
                    os.remove(path)
        except (OSError, ValueError) as e:
            if self._logger:
                self._logger.warning(f'[Backup] An old file could not be removed: {_reason(e)}')

    def run(self):
        """A backup now.  Raises BackupError; the reason is kept for the dashboard."""
        with self._guard:
            known = self._known()
            if known is None:
                raise BackupError('The automatic backup is not set up.')
            self._next_try = time.time() + EVERY
            try:
                last = self._write(known)
            except BackupError as e:
                if known['key'] is not None:
                    try:
                        self._note(known, problem={'text': str(e), 'since': (known['problem'] or {}).get('since') or int(time.time())})
                    except store.StoreError:                 # (this disk is full as well: the store has written that into the log)
                        pass
                raise
            self._note(known, last=last, problem=None)

    def is_due(self):
        """Has something changed since the last one, and was that long enough ago?"""
        known = self._known()
        if known is None or time.time() < self._next_try:
            return False
        last = known['last'] or {}
        if known['problem'] or not os.path.isfile(os.path.join(known['folder'], FOLDER, str(last.get('file') or '?'))):
            return True
        return time.time() - (last.get('at') or 0) >= EVERY and self._digest(self._content()) != last.get('digest')

    def run_if_due(self):
        try:
            if self.is_due():
                self.run()
                if self._logger:
                    self._logger.info('[Backup] The automatic backup is written.')
        except (BackupError, store.StoreError) as e:
            if self._logger:
                self._logger.warning(f'[Backup] {e}')
