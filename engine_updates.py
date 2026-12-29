"""The browser engine: installing a version, going back to the one before, and the look for a newer one.  The work itself: setup_portable_chromium.py."""
import logging
import os
import threading
import time

import check_run
import host_info
import setup_portable_chromium as setup
import shield
import stealth_engine
from errors import ApiError

logger = logging.getLogger('GhostCore')
app = None                     # server.py, what all parts share: it puts itself here when it is loaded


ENGINE_BUSY = ('starting', 'downloading', 'extracting')
chromium_install_state = {"status": "idle", "percent": 0, "mb_done": 0, "mb_total": 0, "label": "", "error": None}
_install_lock = threading.Lock()


def _engine_in_use():
    """Why the engine cannot be replaced right now, or ''."""
    if check_run.checking():
        return 'A profile is being checked right now. Wait until the check is finished.'
    return 'Close every running profile first: the browser engine cannot be replaced while it is in use.' if app.running_processes or app._launching else ''


def _engine_changed():
    app.get_chrome_executable()
    shield._shield['tested'] = None                                # (housekeeping tries again)
    host_info.invalidate()                                  # a new browser: read this PC again
    host_info.start_background(app.CHROME_EXEC)


def start_engine_install(version):
    """Download and install a browser engine in the background.  `version` is a version number or a release tag, nothing else: the address is
    always built from the official release list."""
    global chromium_install_state
    version = str(version or '').strip()
    if version and not setup.VERSION_RE.match(version):
        raise ApiError(400, 'That is not a version number (example: 158.0.8127.88).')
    app.sweep_closed_browsers()
    if _engine_in_use():
        raise ApiError(409, _engine_in_use())
    with _install_lock:
        if chromium_install_state.get('status') in ENGINE_BUSY:
            raise ApiError(409, 'Chromium installation already in progress.')
        chromium_install_state = {"status": "starting", "percent": 0, "mb_done": 0, "mb_total": 0, "label": "", "error": None}

    def run():
        try:
            done = setup.download_and_setup_portable_chromium(force_interactive=False, chosen_version=version or None, progress_callback=chromium_install_state.update,
                                                              may_replace=lambda: not _engine_in_use())
            if not done and chromium_install_state.get('status') != 'error':
                chromium_install_state.update(status='error', error='The engine could not be installed. ghostcore.log has the details.')
            _engine_changed()
        except Exception as ex:
            logger.exception('[Engine] installation failed')
            chromium_install_state.update(status='error', error=str(ex))
    threading.Thread(target=run, daemon=True).start()


ENGINE_CHECK_ENABLED = os.environ.get('GHOSTCORE_ENGINE_CHECK', '1').strip() != '0'
ENGINE_LATER_SECONDS = 3 * 24 * 3600
_engine_news = {'at': 0.0, 'newest': None, 'tested': None, 'from': ''}
_engine_look = threading.Lock()


def look_for_engine(now=False):
    """Which engines are there?  (GitHub's public list of releases; `now`: ask even when the stored list is fresh.)"""
    with _engine_look:
        releases = setup.fetch_all_releases(force_refresh=now)
        _engine_news.update({'at': time.time(), 'newest': setup.newest_release(releases), 'from': setup.release_source(),
                             'tested': setup.newest_release([r for r in releases if int(r['major']) <= setup.TESTED_MAJOR])})


def engine_news():
    """Is there a newer engine than the one in use?  Only said for our own portable engine: an installed Chrome looks after itself.  When the newest one belongs to a
    series this GhostCore was not tested with, `safe` is the newest one it was tested with (if that is newer than the one in use)."""
    current, installed, newest, wanted = app.get_chrome_executable(), stealth_engine.get_installed_chromium_version()[1], _engine_news['newest'], app.settings.all()
    ours = bool(current) and os.path.normcase(os.path.dirname(os.path.abspath(current))) == os.path.normcase(setup.ENGINE_DIR)
    is_newer = lambda r: bool(ours and r and setup.version_key(installed) and setup.version_key(r['version']) > setup.version_key(installed))
    brief = lambda r: {k: r[k] for k in ('version', 'tag', 'major')} if r else None
    newer, tested = is_newer(newest), bool(newest) and int(newest['major']) <= setup.TESTED_MAJOR
    return {"installed": installed if current else '', "ours": ours, "newer": newer, "newest": brief(newest), "safe": brief(_engine_news['tested']) if not tested and is_newer(_engine_news['tested']) else None,
            "later": newer and wanted['engineLater'] == newest['version'] and wanted['engineLaterUntil'] > time.time(), "tested": tested, "testedMajor": setup.TESTED_MAJOR,
            "lookedAt": int(_engine_news['at']), "from": _engine_news['from'], "allowed": ENGINE_CHECK_ENABLED}


def roll_back_engine():
    """The engine from before the last installation takes its place again (it was kept for this)."""
    app.sweep_closed_browsers()
    if _engine_in_use() or chromium_install_state.get('status') in ENGINE_BUSY:
        raise ApiError(409, _engine_in_use() or 'Chromium installation already in progress.')
    try:
        setup.rollback_engine()
    except (RuntimeError, OSError) as e:
        raise ApiError(409, str(e))
    _engine_changed()
    return {"success": True, "version": stealth_engine.get_installed_chromium_version()[1]}
