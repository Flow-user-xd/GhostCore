"""The browser data of profiles on this disk: the recycle bin, folders nobody knows, throw-away profiles, and the ones with a password, which are encrypted when they are closed (vault.py)."""
import logging
import os
import shutil
import threading
import time
import uuid

import api
import api_input
import cdp_client
import profile_move
import sealed_file
import secure_store
import stealth_engine
import vault
from errors import ApiError

logger = logging.getLogger('GhostCore')
app = None                     # server.py, what all parts share: it puts itself here when it is loaded


def _looks_like_browser_data(path):
    return os.path.isdir(path) and not os.path.islink(path) and any(os.path.exists(os.path.join(path, n)) for n in ('Default', 'Local State', 'ghostcore_ext'))


PASSING_FOLDERS = ('_erasing_', '_incoming_', '_opening_')         # on their way out of the disk, or into the list (see "moving a whole profile", vault.py)
_passing = set()                                      # the ones this GhostCore is busy with


def tidy_profiles_folder():
    """Remove what a GhostCore that was killed in the middle of it left behind."""
    try:
        for name in os.listdir(app.PROFILES_BASE_DIR):
            if name.startswith(PASSING_FOLDERS) and name not in _passing:
                shutil.rmtree(profile_move.long_path(os.path.join(app.PROFILES_BASE_DIR, name)), ignore_errors=True)
    except OSError as e:
        logger.warning(f'[Profiles] {e}')


def erase_browser_data(path):
    """Delete one profile's browser folder (cookies, logins, history ...) for good.  Raises OSError / ValueError when it does not."""
    base = os.path.realpath(app.PROFILES_BASE_DIR)
    if not path or os.path.dirname(os.path.realpath(path)) != base:
        raise ValueError('not a profile folder')
    if not os.path.isdir(path):
        return
    if not _looks_like_browser_data(path):
        raise ValueError('this folder does not look like browser data')
    if cdp_client.find_running_browser(path):
        raise OSError('its browser is still open')
    # renaming first is all or nothing: when a file is still in use Windows refuses, and the folder stays complete
    doomed = os.path.join(base, f'_erasing_{uuid.uuid4().hex[:12]}')
    _passing.add(os.path.basename(doomed))
    for attempt in range(12):
        try:
            os.rename(path, doomed)
            break
        except OSError:
            if attempt == 11:
                raise
            time.sleep(0.5)                          # a browser that has just closed holds its files a moment longer
    doomed = profile_move.long_path(doomed)          # (websites with long names make files that Windows finds, and deletes, only under this kind of path)
    shutil.rmtree(doomed, ignore_errors=True)
    if os.path.isdir(doomed):
        time.sleep(1.0)
        shutil.rmtree(doomed)


def _folder_size(path, deadline):
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
        if time.time() > deadline:
            break
    return total


def leftover_folders():
    """Browser folders no profile uses any more: deleting a profile left its cookies, logins and history on the disk without a word."""
    ids = [p['id'] for p in app.load_profiles() if api_input.is_valid_profile_id(p.get('id'))] + sorted(binned_ids())
    encrypted = [{'folder': f'{pid}.vault', 'megabytes': round(size / 1048576, 1), 'lastUsed': int(os.path.getmtime(app.vaults.path(pid)))} for pid, size in sorted(app.vaults.all().items()) if pid not in ids]
    used = {os.path.normcase(os.path.abspath(app.get_profile_user_data_dir(i) or '')) for i in ids}
    out, deadline = [], time.time() + 8
    for name in sorted(os.listdir(app.PROFILES_BASE_DIR)):
        path = os.path.join(app.PROFILES_BASE_DIR, name)
        owner = stealth_engine.folder_owner(path)
        if os.path.normcase(os.path.abspath(path)) in used or owner in ids or not _looks_like_browser_data(path):
            continue
        if name.startswith(PASSING_FOLDERS) or (owner is None and any(name.startswith(i + '_') for i in ids)):
            continue
        out.append({'folder': name, 'megabytes': round(_folder_size(path, deadline) / 1048576, 1), 'lastUsed': int(os.path.getmtime(path))})
    return out + encrypted


# ---------------------------------------------------------------------------------------------- recycle bin
# A deleted profile stays in recycle_bin.json for 30 days, and what its browser stored stays where it is.  "Bring back" gives all of it back, with cookies and logins.
BIN_DAYS = 30


def _bin_entries():
    """[{'deletedAt': seconds, 'profile': {...}}] as they are stored, what was deleted last comes first."""
    stored, now = app._bin_store.read(default=[]), int(time.time())
    return [{'deletedAt': e['deletedAt'] if isinstance(e.get('deletedAt'), int) and e['deletedAt'] > 0 else now, 'profile': e['profile']} for e in (stored if isinstance(stored, list) else [])
            if isinstance(e, dict) and isinstance(e.get('profile'), dict) and api_input.is_valid_profile_id(e['profile'].get('id'))]


def load_bin():
    return secure_store.reveal_all(_bin_entries())


def binned_ids():
    return {e['profile']['id'] for e in _bin_entries()}


def _change_bin(add=(), drop=()):
    with app._bin_store.lock:
        entries, new = _bin_entries(), {p['id'] for p in add}
        kept = [e for e in entries if e['profile']['id'] not in new and e['profile']['id'] not in drop]
        if new or len(kept) < len(entries):
            fresh = [{'deletedAt': int(time.time()), 'profile': {k: v for k, v in p.items() if k not in ('status', 'pid')}} for p in add]
            app._bin_store.write(secure_store.protect_all(fresh + kept), backups=False)


def bring_back(ids):
    """From the recycle bin into the list.  Returns the profiles that came back."""
    with app._profiles_lock:
        listed = {p.get('id') for p in app.load_profiles()}
        back = api_input._checked_profiles([e['profile'] for e in load_bin() if e['profile']['id'] in ids and e['profile']['id'] not in listed])
        if back:
            app.update_profiles(back)
    return back


def erase_from_bin(ids):
    """For good: what the browser stored, the settings, the counters, the place in the backups.  Returns what could not be erased: [{'id', 'name', 'error'}]."""
    problems = []
    for entry in [e for e in _bin_entries() if e['profile']['id'] in ids]:
        pid = entry['profile']['id']
        with app.profile_lock(pid):
            if pid in _profile_ids():                         # it is in the list again: then this is only an old note, and its data is in use
                _change_bin(drop=[pid])
                continue
            try:
                try:
                    erase_browser_data(app.get_profile_user_data_dir(pid))
                except ValueError:                           # no browser ever stored anything there
                    pass
                app.vaults.forget(pid)
                _encrypting.pop(pid, None)
            except OSError as e:
                problems.append({'id': pid, 'name': str(entry['profile'].get('name') or pid), 'error': str(e.strerror or e)})
                continue
            forget_for_good([pid])
            _change_bin(drop=[pid])
        logger.info(f"[Recycle bin] '{pid}' is erased for good.")
    return problems


def empty_old_bin():
    old = [e['profile']['id'] for e in _bin_entries() if time.time() - e['deletedAt'] > BIN_DAYS * 86400]
    for p in erase_from_bin(old) if old else []:
        logger.warning(f"[Recycle bin] '{p['id']}' could not be erased after {BIN_DAYS} days ({p['error']}). GhostCore tries again.")


def forget_for_good(ids):
    app.activity.forget(ids)
    forget_in_backups(ids)
    app.times.forget_profiles(ids)


def _profile_ids():
    stored = app._profiles_store.read(default=[])
    return {p.get('id') for p in stored if isinstance(p, dict)} if isinstance(stored, list) else set()


def delete_profiles(ids, erase):
    """Remove profiles: a running browser is closed first.  They go into the recycle bin; with `erase` they are erased for good, with everything their browsers stored.  Returns the answer
    for the dashboard."""
    folders, problems = {}, []
    # All locks at once and until the end: a profile that is just starting is waited for and closed, and nothing can start one in between.
    locks = [app.profile_lock(pid) for pid in sorted(set(ids))]
    for lock in locks:
        lock.acquire()
    try:
        for_one_visit = {pid for pid in ids if is_throw_away(pid)}              # (the promise holds here too, tick or no tick)
        for pid in ids:
            folders[pid] = app.get_profile_user_data_dir(pid)
            app.stop_profile(pid)
        for_good = set(ids) if erase else for_one_visit
        profiles = app.update_profiles(remove=ids, for_good=for_good)
        forget_for_good(for_good)
        for pid in ids:
            app.launch_errors.pop(pid, None)
            _doomed.pop(pid, None)
            if pid in for_good:
                try:
                    app.vaults.forget(pid)
                    erase_browser_data(folders[pid])
                except (OSError, ValueError) as e:
                    problems.append({'id': pid, 'folder': os.path.basename(folders[pid] or ''), 'error': str(getattr(e, 'strerror', None) or e)})
    finally:
        for lock in locks:
            lock.release()
    return {"success": True, "profiles": api.with_status(profiles), "revision": app._revision['n'], "notErased": problems, "binned": len(binned_ids())}


# ---------------------------------------------------------------------------------------------- throw-away profiles
# A profile with `throwAway` is good for one visit: once its browser is closed, by whomever, everything GhostCore has about it is erased.  "Keep this profile" in the dashboard
# takes the mark away in time.  If GhostCore or the PC goes off in the middle, the next start of GhostCore finishes the job.
_doomed = {}                   # the ones that are closed and not erased yet: profile id -> 0 (somebody is at it) or when to try again (a file was still in use)
ERASE_AGAIN_SECONDS = 30


def is_throw_away(profile_id):
    stored = app._profiles_store.read(default=[])
    return any(isinstance(p, dict) and p.get('id') == profile_id and p.get('throwAway') is True for p in stored) if isinstance(stored, list) else False


def throw_away(profile_id):
    """Erase it if it is one of these.  In the background: whoever saw that its browser is gone may hold its lock, and a big folder takes a moment."""
    if is_throw_away(profile_id):
        _doomed[profile_id] = 0
        threading.Thread(target=erase_throw_away, args=(profile_id,), daemon=True).start()
    else:
        _doomed.pop(profile_id, None)


def forget_in_backups(ids):
    """The copies of the profile list (.bak and the daily ones) hold name, note and proxy of profiles that are gone.  Right for the others, but not for these."""
    if ids:
        app._profiles_store.scrub(lambda data: [p for p in data if not (isinstance(p, dict) and p.get('id') in ids)]
                              if isinstance(data, list) and any(isinstance(p, dict) and p.get('id') in ids for p in data) else None)


def erase_throw_away(profile_id):
    """What its browser stored, its entry in the list, its counters, its place in the backups.  Returns True when nothing is left to do."""
    try:
        with app.profile_lock(profile_id):
            if not is_throw_away(profile_id) or profile_id in app.running_processes:              # deleted or kept in the meantime, or open again
                _doomed.pop(profile_id, None)
                return True
            erase_browser_data(app.get_profile_user_data_dir(profile_id))
            app.update_profiles(remove=[profile_id], for_good=[profile_id])
            forget_for_good([profile_id])
            app.launch_errors.pop(profile_id, None)
            _doomed.pop(profile_id, None)
        logger.info(f"[Throw-away] '{profile_id}' was closed and is erased.")
        return True
    except Exception as e:
        _doomed[profile_id] = time.time() + ERASE_AGAIN_SECONDS
        reason = str(getattr(e, 'strerror', None) or e)
        app.launch_errors[profile_id] = {'text': f'This throw-away profile is closed, but its data could not be erased yet ({reason}). GhostCore tries again.', 'at': (app.launch_errors.get(profile_id) or {}).get('at') or int(time.time()), 'erase': True}
        logger.warning(f"[Throw-away] '{profile_id}' could not be erased yet: {reason}")
        return False


def erase_closed_throw_aways():
    """At the start: the ones whose browser was closed while GhostCore did not run.  One that was never opened stays."""
    used = app.activity.all_used()
    for p in app.load_profiles():
        pid = p.get('id')
        if p.get('throwAway') is True and api_input.is_valid_profile_id(pid) and pid not in app.running_processes and (pid in used or cdp_client.read_runtime_marker(app.get_profile_user_data_dir(pid))):
            throw_away(pid)
_encrypting = {}               # the ones that are closed and not encrypted yet: profile id -> 0 (somebody is at it) or when to try again (a file was still in use, the disk is full)
ENCRYPT_AGAIN_SECONDS = 30


def encrypt_again(profile_id):
    """Encrypt what its browser stored, if it has a password.  In the background: whoever saw that its browser is gone may hold its lock, and a big folder takes a moment."""
    if os.path.exists(app.vaults.path(profile_id, '.key')):
        _encrypting[profile_id] = 0
        threading.Thread(target=_encrypt, args=(profile_id,), daemon=True).start()
    else:
        _encrypting.pop(profile_id, None)


def _encrypt(profile_id):
    try:
        with app.profile_lock(profile_id):
            folder = app.get_profile_user_data_dir(profile_id)
            if profile_id in app.running_processes or profile_id in app._launching or cdp_client.find_running_browser(folder):         # open again in the meantime: when it is closed
                _encrypting.pop(profile_id, None)
                return
            begun = time.time()
            if app.vaults.close(profile_id, folder, erase_browser_data):
                logger.info(f"[Password] '{profile_id}' is closed and encrypted ({time.time() - begun:.1f} s, {app.vaults.all().get(profile_id, 0) // 1048576} MB).")
            if (app.launch_errors.get(profile_id) or {}).get('encrypt'):
                app.launch_errors.pop(profile_id, None)
            _encrypting.pop(profile_id, None)
    except Exception as e:
        _encrypting[profile_id] = time.time() + ENCRYPT_AGAIN_SECONDS
        reason = str(getattr(e, 'strerror', None) or e)
        app.launch_errors[profile_id] = {'text': f'This profile is closed, but its data could not be encrypted yet ({reason}). GhostCore tries again.', 'at': (app.launch_errors.get(profile_id) or {}).get('at') or int(time.time()), 'encrypt': True}
        logger.warning(f"[Password] '{profile_id}' could not be encrypted yet: {reason}")


def _decrypt(profile_id, key):
    begun = time.time()
    try:
        app.vaults.open(profile_id, app.get_profile_user_data_dir(profile_id), key)
    except (vault.VaultError, sealed_file.SealError, OSError) as e:
        raise stealth_engine.LaunchError(f'Its data could not be decrypted: {getattr(e, "strerror", None) or e}') from e
    logger.info(f"[Password] '{profile_id}' is decrypted ({time.time() - begun:.1f} s).")


def encrypt_what_lies_open():
    """At the start: profiles with a password whose browser was closed while GhostCore did not run."""
    app.vaults.tidy()
    ours = _profile_ids() | binned_ids()
    for pid in app.vaults.held():
        if pid in ours and pid not in app.running_processes:
            encrypt_again(pid)


def key_for_launch(profile_id, password):
    """The key of a profile with a password, None for one without.  Raises ApiError 423, which makes the dashboard ask."""
    if not app.vaults.has(profile_id):
        return None
    if not isinstance(password, str) or not password:
        raise ApiError(423, 'This profile has a password. Type it to open the profile.', ask='password')
    try:
        key = app.vaults.key(profile_id, password)
    except (vault.VaultError, sealed_file.SealError, OSError) as e:
        raise ApiError(409, str(getattr(e, 'strerror', None) or e))
    if key is None:
        raise ApiError(423, 'That is not the password of this profile.', ask='password', wrong=True)
    return key
