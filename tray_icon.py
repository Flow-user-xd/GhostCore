"""The icon beside the clock (tray.py): its menu, the timetable of the profiles, and the end of the program."""
import concurrent.futures
import logging
import os
import threading
import time

import api
import erasing
import sessions
import store as store_mod
import tray
import web
from errors import ApiError

logger = logging.getLogger('GhostCore')
app = None                     # server.py, what all parts share: it puts itself here when it is loaded


# start.bat starts GhostCore without a window.  A black window that somebody closes by accident took the proxy connection of every open profile with it.
_link, _icon, _ending = {'host': 'localhost'}, {'tray': None}, threading.Event()


def end_program(close_browsers):
    """The end of this program, from the icon, the dashboard, a newer GhostCore, or Windows."""
    if _ending.is_set():
        return
    _ending.set()
    logger.info(f"[GhostCore] Ends{f', and closes {len(app.running_processes)} browser' + 's' * (len(app.running_processes) != 1) if close_browsers and app.running_processes else ''}.")
    if close_browsers and app.running_processes:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(app.stop_profile, list(app.running_processes)))
        begun = time.time()                                  # throw-away profiles among them are erased now, and those with a password encrypted (what is not finished by then, the next start does)
        while (0 in list(erasing._doomed.values()) and time.time() < begun + 15) or (0 in list(erasing._encrypting.values()) and time.time() < begun + 60):
            time.sleep(0.1)
    for server in web.SERVERS:
        threading.Thread(target=server.shutdown, daemon=True).start()
    if _icon['tray']:
        _icon['tray'].stop()


def open_dashboard():
    app._open_in_browser(f"http://{_link['host']}:{app.PORT}/?gc_login={sessions.new_login_code()}")


def _start_and_say(pid, name):
    """There may be no page that could show what goes wrong, so the icon says it.  Returns what went wrong, or None."""
    icon = _icon['tray']
    try:
        api.api_launch(None, {'id': pid})
        for _ in range(600):
            if pid not in app._launching:
                break
            time.sleep(0.2)
        failed = app.launch_errors.get(pid)
        news = ' '.join((app.running_processes.get(pid) or {}).get('warnings') or [])
    except ApiError as e:
        failed, news = {'text': str(e), 'ask': e.more.get('ask')}, ''
    if news and icon and not failed:
        icon.say(name[:63], news)
    if failed and icon:
        icon.say(f'{name}: {"needs its password" if failed.get("ask") == "password" else "waits for your yes" if failed.get("ask") else "not started"}'[:63], failed['text'])
    return failed


def _start_from_icon(pid, name):
    if (_start_and_say(pid, name) or {}).get('ask') and _icon['tray']:
        open_dashboard()


_turn = threading.Lock()


def look_at_timetable():
    """Open and close what the timetable says, one profile after the other."""
    def start(pid, entry):
        name = names.get(pid) or pid
        logger.info(f"[Timetable] '{name}' is opened ({entry['start']}{', ' + entry['name'] if entry['name'] else ''}).")
        failed = _start_and_say(pid, name)
        if failed:
            logger.warning(f"[Timetable] '{name}' was not opened: {failed['text']}")
            app.launch_errors.setdefault(pid, {'text': f"The timetable could not open it. {failed['text']}", 'at': int(time.time())})
        return pid in app.running_processes

    def stop(pid):
        logger.info(f"[Timetable] '{names.get(pid) or pid}' is closed.")
        app.stop_profile(pid)
    if not _turn.acquire(blocking=False):                     # the turn before is still opening browsers
        return
    try:
        names = {}

        def known():
            profiles = app.load_profiles()
            names.update({p['id']: str(p.get('name') or p['id']) for p in profiles if p.get('id')})
            return [(p['id'], str(p.get('group') or '')) for p in profiles if p.get('id')]
        app.times.look(known, lambda pid: pid in app.running_processes or pid in app._launching, start, stop)
    except Exception as ex:
        logger.warning(f'[Timetable] {ex}')
    finally:
        _turn.release()


def _exit_from_icon():
    count, answer = len(app.running_processes), 'yes'
    if count:
        answer = _icon['tray'].ask('Exit GhostCore', f"{'One profile is' if count == 1 else f'{count} profiles are'} open.\n\nClose {'its browser' if count == 1 else 'their browsers'} as well?\n\n"
                                   'Yes: closed as with a click on the X. Logins stay.\nNo: the windows stay open, but load nothing new until GhostCore runs again.')
    if answer != 'cancel':
        end_program(answer == 'yes')


def icon_menu():
    """What stands in the menu of the icon: asked every time it opens."""
    app.sweep_closed_browsers()
    names = {p['id']: str(p.get('name') or p['id']) for p in app.load_profiles() if p.get('id')}
    title = lambda pid: names.get(pid, pid)
    now, starting = sorted(app.running_processes, key=lambda pid: title(pid).lower()), sorted(set(app._launching) - set(app.running_processes))
    items = [tray.Item('Open the dashboard', do=open_dashboard, main=True), tray.LINE]
    if not app.dash_lock.is_open():                          # (no names, and nothing to start: whoever sits here has not typed the password)
        return items + [tray.Item('Locked, no profile is open' if not now else 'Locked, one profile is open' if len(now) == 1 else f'Locked, {len(now)} profiles are open'), tray.LINE,
                        tray.Item('Exit GhostCore', do=_exit_from_icon)]
    items += [tray.Item(title(pid), sub=[tray.Item('Show its windows', do=lambda pid=pid: tray.bring_to_front((app.running_processes.get(pid) or {}).get('pid'))),
                                         tray.Item('Stop', do=lambda pid=pid: app.stop_profile(pid))]) for pid in now[:25]]
    items += [tray.Item(f'{title(pid)} (starting)') for pid in starting[:5]]
    if len(now) > 1:
        items.append(tray.Item(f'Stop all {len(now)}', do=lambda: [app.stop_profile(pid) for pid in list(app.running_processes)]))
    if not now and not starting:
        items.append(tray.Item('No profile is open'))
    used = api._last_used()
    recent = sorted((pid for pid in names if pid not in app.running_processes and pid not in app._launching), key=lambda pid: -used.get(pid, 0))[:12]
    if recent:
        items.append(tray.Item('Start a profile', sub=[tray.Item(title(pid), do=lambda pid=pid: _start_from_icon(pid, title(pid))) for pid in recent]))
    if app.dash_lock.is_set():
        items += [tray.LINE, tray.Item('Lock the dashboard', do=api.lock_now)]
    return items + [tray.LINE, tray.Item('Show the log', do=lambda: os.startfile(app.LOG_FILE)), tray.Item('Exit GhostCore', do=_exit_from_icon)]


def icon_tip():
    return f'GhostCore: {len(app.running_processes)} open' if app.running_processes else 'GhostCore'


def serve_with_icon():
    """The server in a thread, and the icon in this one until GhostCore ends.  Without the icon the server still runs: the dashboard can end it too."""
    server = threading.Thread(target=web.SERVERS[0].serve_forever, daemon=True)
    server.start()
    icon = _icon['tray'] = tray.Tray('GhostCore', os.path.join(app.BASE_DIR, 'favicon.ico'), icon_menu, open_dashboard, icon_tip, app.activity.save, lambda text: logger.warning(f'[Icon] {text}'))
    if not app.settings.get('trayHint'):
        icon.say('GhostCore runs here', 'A click opens the dashboard. To end GhostCore: right-click, then Exit. Windows may hide the icon behind the small arrow beside the clock.')
        try:
            app.settings.change({'trayHint': True})
        except (ValueError, store_mod.StoreError):
            pass
    for handle in (1, 2):                                # what is said from now on is in ghostcore.log; the file of the start does not grow
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), handle)
        except OSError:
            pass
    try:
        icon.run()
        end_program(False)                               # (nothing new when the end came from us; when Windows or the Task Manager closed the icon, GhostCore must not run on unseen)
    except OSError as e:
        logger.error(f'[Icon] The icon beside the clock could not be shown: {e}. GhostCore runs on; you can end it on the Settings page of the dashboard.')
        _icon['tray'] = None
    server.join()
