"""GhostCore JSON store: one lock, atomic writes, rotating backups, recovery from a damaged file.

Used for profiles.json, proxies.json, templates.json, settings.json and activity.json (that one without backups). The file format is unchanged
(a plain JSON document), so older tools and the secret scanner keep working.

Guarantees
  * Writers in the same process never interleave (one RLock per file).
  * A write is serialised in memory first, written to a temporary file, flushed to disk and then swapped in
    with os.replace. A crash or a full disk leaves the previous file untouched.
  * The previous good file is kept as <file>.bak, with two older generations (<file>.bak.1, <file>.bak.2).
    A generation only rotates when the content really changed, so repeated identical saves cannot push a good
    backup out of the chain.
  * If the main file cannot be parsed, the newest readable backup is used AND written back as the main file, so the second read
    gives the same answer as the first.  The damaged file is kept as <file>.corrupt-<timestamp>.
  * A file that is only locked for a moment (antivirus, OneDrive, the search indexer) is not damaged: the read is repeated, then
    the last good content is used; the file is never moved away for that.
  * A main file that has disappeared while its backup is still there is restored from it.
  * The first change of a day puts a copy of the state before it into backups/<name>-<date>.json (the newest 14 are kept).
  * scrub() takes something out of all these copies: for what the person was promised to be erased for good.
"""
import copy
import datetime
import json
import os
import re
import threading
import time
import uuid

_REGISTRY = {}
_REGISTRY_LOCK = threading.Lock()

BACKUP_SUFFIXES = ('.bak', '.bak.1', '.bak.2')
DAILY_FOLDER = 'backups'
DAILY_KEEP = 14
LOCK_RETRIES = 8            # a locked file is tried again for about 1.8 s in all
_NOTHING = object()


class StoreError(OSError):
    """The file could not be read or written safely."""


def get_store(path, logger=None):
    """One JsonStore (and therefore one lock) per file path."""
    key = os.path.abspath(path)
    with _REGISTRY_LOCK:
        store = _REGISTRY.get(key)
        if store is None:
            store = _REGISTRY[key] = JsonStore(key, logger)
        return store


class JsonStore:
    def __init__(self, path, logger=None):
        self.path = path
        self.lock = threading.RLock()
        self.logger = logger
        self._last_good = _NOTHING          # what the last successful read or write held

    # ------------------------------------------------------------------ helpers
    def _log(self, level, msg):
        if self.logger is not None:
            getattr(self.logger, level)(msg)

    @staticmethod
    def _parse(path):
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def _parse_patiently(self, path):
        """_parse, repeated while another program holds the file.  A damaged file raises ValueError at once."""
        for i in range(LOCK_RETRIES):
            try:
                return self._parse(path)
            except FileNotFoundError:
                raise
            except OSError:
                if i == LOCK_RETRIES - 1:
                    raise
                time.sleep(0.05 * (i + 1))

    def _backup_paths(self):
        return [self.path + s for s in BACKUP_SUFFIXES]

    # ------------------------------------------------------------------ read
    def read(self, default=None):
        """Return the stored document, or `default` when there is nothing usable (no file and no backup)."""
        with self.lock:
            name = os.path.basename(self.path)
            try:
                data = self._parse_patiently(self.path)
                self._last_good = copy.deepcopy(data)
                return data
            except FileNotFoundError:
                data = self._restore(f"{name} is missing")
                return default if data is _NOTHING else data
            except OSError as exc:
                if self._last_good is not _NOTHING:
                    self._log('warning', f"{name} is in use by another program ({exc}); using the content read before.")
                    return copy.deepcopy(self._last_good)
                raise StoreError(f"{name} is in use by another program and could not be read: {exc}") from exc
            except ValueError as exc:                    # not JSON / not UTF-8: really damaged
                self._log('warning', f"{name} is damaged ({exc}); looking for a backup.")
                self._quarantine()
                data = self._restore(f"{name} was damaged")
                if data is _NOTHING:
                    self._log('error', f"No readable backup for {name}; starting from the default.")
                    return default
                return data

    def _restore(self, why):
        """What this process last read or wrote (the newest state there is), else the newest readable backup.  It is written back as
        the main file.  _NOTHING when there is neither."""
        for bak in [None] + self._backup_paths():
            if bak is None:
                if self._last_good is _NOTHING:
                    continue
                data = copy.deepcopy(self._last_good)
            else:
                try:
                    data = self._parse_patiently(bak)
                except (OSError, ValueError):
                    continue
            try:
                self._swap_in(json.dumps(data, indent=2).encode('utf-8'))
            except Exception as exc:
                self._log('error', f"{why}; its backup is used, but could not be written back: {exc}")
            self._log('warning', f"{why}: restored from {os.path.basename(bak) if bak else 'memory'}.")
            self._last_good = copy.deepcopy(data)
            return data
        return _NOTHING

    def _quarantine(self):
        """Keep a damaged file for inspection and take it out of the way (so it is never copied into the backups)."""
        target = f"{self.path}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            os.replace(self.path, target)
            self._log('warning', f"Damaged file kept as {os.path.basename(target)}.")
        except OSError:
            pass

    def _swap_in(self, payload, before_replace=None, path=None):
        """Temporary file, flush to disk, then replace: the main file (or the copy at `path`) is always either the old or the new content.
        `before_replace` runs once the new content is safely on the disk (a full disk has failed by then)."""
        path = path or self.path
        tmp = f"{path}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
        try:
            with open(tmp, 'wb') as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            if before_replace:
                before_replace()
            self._replace(tmp, path)
        finally:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass

    # ------------------------------------------------------------------ write
    def write(self, data, indent=2, ensure_ascii=True, backups=True):
        """Atomically replace the file with `data`. Raises StoreError if that is not possible.  backups=False: for files that change every minute and hold nothing a
        person would miss for long."""
        text = json.dumps(data, indent=indent, ensure_ascii=ensure_ascii)
        payload = text.encode('utf-8')
        with self.lock:
            try:
                self._swap_in(payload, (lambda: self._rotate_backups(payload)) if backups else None)
                self._last_good = json.loads(text)
            except Exception as exc:
                self._log('error', f"Could not save {os.path.basename(self.path)}: {exc}")
                raise StoreError(f"Could not save {os.path.basename(self.path)}: {exc}") from exc

    def update(self, fn, default=None):
        """Read, let fn(data) return the new document (or None to keep the same object), write. Serialised."""
        with self.lock:
            data = self.read(default)
            result = fn(data)
            new_data = data if result is None else result
            self.write(new_data)
            return new_data

    def scrub(self, fn):
        """Take something out of the backups and the daily copies too: fn(data) returns the document without it, or None when it is not in there.  The main file is left alone.
        Returns the names of the copies that could not be changed."""
        folder, stem = os.path.join(os.path.dirname(self.path) or '.', DAILY_FOLDER), os.path.splitext(os.path.basename(self.path))[0]
        failed = []
        with self.lock:
            try:
                daily = [os.path.join(folder, n) for n in sorted(os.listdir(folder)) if n.startswith(stem + '-') and n.endswith('.json')]
            except OSError:
                daily = []
            for path in self._backup_paths() + daily:
                try:
                    data = fn(self._parse_patiently(path))
                    if data is not None:
                        self._swap_in(json.dumps(data, indent=2).encode('utf-8'), path=path)
                except (FileNotFoundError, ValueError):          # not there, or damaged (nobody can read anything out of it with GhostCore)
                    continue
                except OSError as exc:
                    self._log('warning', f"{os.path.basename(path)} could not be changed: {exc}")
                    failed.append(os.path.basename(path))
        return failed

    @staticmethod
    def _replace(src, dst, attempts=6):
        """os.replace with a short retry: on Windows an antivirus scan or the search indexer can hold the file."""
        for i in range(attempts):
            try:
                os.replace(src, dst)
                return
            except PermissionError:
                if i == attempts - 1:
                    raise
                time.sleep(0.05 * (i + 1))

    def _rotate_backups(self, new_payload):
        """Shift .bak -> .bak.1 -> .bak.2 and copy the current good file into .bak, only if it differs."""
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, 'rb') as f:
                current = f.read()
        except OSError:
            return
        if current == new_payload:
            return
        try:
            json.loads(current.decode('utf-8'))      # never put a damaged file into the chain
        except Exception:
            return
        self._daily_copy(current)
        b0, b1, b2 = self._backup_paths()
        try:
            if os.path.exists(b1):
                os.replace(b1, b2)
            if os.path.exists(b0):
                os.replace(b0, b1)
            with open(b0, 'wb') as f:
                f.write(current)
                f.flush()
                os.fsync(f.fileno())
        except OSError as exc:
            self._log('warning', f"Backup rotation for {os.path.basename(self.path)} failed: {exc}")

    def _daily_copy(self, current):
        """The state before the first change of a day, kept for two weeks: the three rolling backups are used up by three clicks."""
        folder = os.path.join(os.path.dirname(self.path) or '.', DAILY_FOLDER)
        stem = os.path.splitext(os.path.basename(self.path))[0]
        target = os.path.join(folder, f"{stem}-{datetime.date.today().isoformat()}.json")
        try:
            if os.path.exists(target) or current.strip() in (b'[]', b'{}', b'null', b''):
                return
            os.makedirs(folder, exist_ok=True)
            with open(target + '.tmp', 'wb') as f:
                f.write(current)
            os.replace(target + '.tmp', target)
            pattern = re.compile(re.escape(stem) + r'-\d{4}-\d{2}-\d{2}\.json$')
            for old in sorted(n for n in os.listdir(folder) if pattern.match(n))[:-DAILY_KEEP]:
                os.remove(os.path.join(folder, old))
        except OSError as exc:
            self._log('warning', f"Daily backup of {os.path.basename(self.path)} failed: {exc}")
