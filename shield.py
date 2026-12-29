"""The kill switch: the rule in the Windows firewall that lets the profiles' browser reach nothing but this PC (firewall.py), its switch and its test."""
import logging
import os
import threading
import time

import check_run
import firewall
import setup_portable_chromium as setup
from errors import ApiError

logger = logging.getLogger('GhostCore')
app = None                     # server.py, what all parts share: it puts itself here when it is loaded


_shield = {'busy': '', 'error': '', 'tested': None}           # busy: 'asking' (Windows waits for the person) or 'testing'; tested: {'at', 'result'} (firewall.try_direct)
_shield_lock = threading.Lock()


def _own_engine():
    """The portable engine of GhostCore, or None.  The rule names a program: never the Chrome or Edge somebody uses for other things."""
    current = app.get_chrome_executable()
    return current if current and os.path.normcase(os.path.dirname(os.path.abspath(current))) == os.path.normcase(setup.ENGINE_DIR) else None


def kill_switch():
    """For the Settings page."""
    engine, wanted = _own_engine(), app.settings.get('killSwitch')
    why = firewall.problem_with(engine or '') or ('' if engine else "The kill switch needs GhostCore's own browser engine. Install it first.")
    return {"available": not why, "why": why, "on": bool(engine) and firewall.blocks(engine), "there": bool(firewall.own_rule(engine)), "wanted": wanted,
            "offFor": firewall.switched_off_for(), **_shield}


def kill_switch_problem():
    """What is wrong with the kill switch the person wants, in one sentence, or ''."""
    engine, off = _own_engine(), firewall.switched_off_for()
    if not engine or not firewall.blocks(engine):
        return 'The kill switch is meant to be on, but its rule is not in the Windows Firewall any more.'
    if off:
        return f'The kill switch is on, but the Windows Firewall is switched off for {" and ".join(off)} networks.'
    if (_shield['tested'] or {}).get('result') == 'open':
        return 'The rule of the kill switch is there, but Windows does not apply it (does another security program manage the firewall?).'
    return ''


def _test_kill_switch():
    _shield['busy'] = 'testing'
    _shield['tested'] = {'at': int(time.time()), 'result': firewall.try_direct(_own_engine())}
    logger.info(f"[Kill switch] a direct connection was tried: {_shield['tested']['result']}")


def _in_the_background(what, work):
    """Run one thing with the kill switch at a time.  (Windows may wait for the person's answer for minutes.)"""
    with _shield_lock:
        if _shield['busy']:
            raise ApiError(409, 'Windows is still waiting for your answer. Look for a window that asks about the firewall, perhaps behind this one or in the task bar.'
                                if _shield['busy'] == 'asking' else 'The kill switch is being tested right now.')
        _shield.update(busy=what, error='')

    def run():
        try:
            work()
        except firewall.FirewallError as e:
            _shield['error'] = str(e)
            logger.warning(f'[Kill switch] {e}' + (f' ({e.detail})' if e.detail else ''))
        except Exception as e:
            _shield['error'] = f'That did not work ({e}). ghostcore.log has the details.'
            logger.exception('[Kill switch]')
        finally:
            _shield['busy'] = ''
    threading.Thread(target=run, daemon=True).start()


def switch_kill_switch(on):
    engine = _own_engine()
    problem = firewall.problem_with(engine or '') or ('' if engine else "The kill switch needs GhostCore's own browser engine.")
    if problem:
        raise ApiError(409, problem)
    app.sweep_closed_browsers()
    cut_off = [str(i.get('name') or i['id']) for i in list(app.running_processes.values()) if i.get('bridge') is None and check_run._same_file(i.get('engine') or engine, engine)]
    if on and cut_off:
        raise ApiError(409, f'Close the open profiles without a proxy first ({", ".join(sorted(cut_off))[:200]}): the kill switch would cut their connection. They work again when you start them anew.')

    def work():
        firewall.switch_rule(engine, on)
        app.settings.change({'killSwitch': on})
        _shield['tested'] = None
        logger.info(f"[Kill switch] switched {'on' if on else 'off'}.")
        if on:
            _test_kill_switch()
    _in_the_background('asking', work)
