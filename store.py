"""GhostCore JSON store: one lock, atomic writes, rotating backups, recovery from a damaged file.

Used for profiles.json and proxies.json. The file format is unchanged (a plain JSON document), so older tools
and the secret scanner keep working.

Guarantees
  * Writers in the same process never interleave (one RLock per file).
  * A write is serialised in memory first, written to a temporary file, flushed to disk and then swapped in
    with os.replace. A crash or a full disk leaves the previous file untouched.
  * The previous good file is kept as <file>.bak, with two older generations (<file>.bak.1, <file>.bak.2).
    A generation only rotates when the content really changed, so repeated identical saves cannot push a good
    backup out of the chain.
  * If the main file cannot be parsed, the newest readable backup is used and the damaged file is kept as
    <file>.corrupt-<timestamp> instead of being overwritten.
"""
import json
import os
import threading
import time
import uuid

_REGISTRY = {}
_REGISTRY_LOCK = threading.Lock()

BACKUP_SUFFIXES = ('.bak', '.bak.1', '.bak.2')


class StoreError(OSError):
    """The file could not be written safely."""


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

    # ------------------------------------------------------------------ helpers
    def _log(self, level, msg):
        if self.logger is not None:
            getattr(self.logger, level)(msg)

    @staticmethod
    def _parse(path):
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def _backup_paths(self):
        return [self.path + s for s in BACKUP_SUFFIXES]

    # ------------------------------------------------------------------ read
    def read(self, default=None):
        """Return the stored document, or `default` when there is nothing usable.
        Falls back to the newest readable backup when the main file is damaged."""
        with self.lock:
            if os.path.exists(self.path):
                try:
                    return self._parse(self.path)
                except Exception as exc:
                    self._log('warning', f"{os.path.basename(self.path)} is unreadable ({exc}); looking for a backup.")
                    self._quarantine()
                    for bak in self._backup_paths():
                        if not os.path.exists(bak):
                            continue
                        try:
                            data = self._parse(bak)
                        except Exception:
                            continue
                        self._log('info', f"Restored {os.path.basename(self.path)} from {os.path.basename(bak)}.")
                        return data
                    self._log('error', f"No readable backup for {os.path.basename(self.path)}; starting from the default.")
            return default

    def _quarantine(self):
        """Keep a damaged file for inspection and take it out of the way (so it is never copied into the backups)."""
        target = f"{self.path}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            os.replace(self.path, target)
            self._log('warning', f"Damaged file kept as {os.path.basename(target)}.")
        except OSError:
            pass

    # ------------------------------------------------------------------ write
    def write(self, data, indent=2, ensure_ascii=True):
        """Atomically replace the file with `data`. Raises StoreError if that is not possible."""
        text = json.dumps(data, indent=indent, ensure_ascii=ensure_ascii)
        payload = text.encode('utf-8')
        with self.lock:
            tmp = f"{self.path}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
            try:
                with open(tmp, 'wb') as f:
                    f.write(payload)
                    f.flush()
                    os.fsync(f.fileno())
                self._rotate_backups(payload)
                self._replace(tmp, self.path)
            except Exception as exc:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass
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
