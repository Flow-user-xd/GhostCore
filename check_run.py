"""The check of a profile: opens it with a test page of its own and judges what the page saw (profile_check.py, check_rules.py), and the report that can be sent to somebody (report.py)."""
import logging
import os
import threading
import time

import activity as activity_mod
import app_settings
import check_rules
import erasing
import host_info
import profile_check
import proxy_tests
import report as report_mod
import shield
import stealth_engine
from errors import ApiError

logger = logging.getLogger('GhostCore')
app = None                     # server.py, what all parts share: it puts itself here when it is loaded


def _same_file(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


# ---------------------------------------------------------------------------------------------- checking a profile (profile_check.py)
# One check at a time: two would disturb each other's measurements.  The answer stays here until the next check, or until GhostCore ends; nothing of it is stored.
_check = {'state': 'none'}               # state: 'none', 'running', 'done', 'failed' (with `error`) or 'stopped'
_check_stop, _check_lock = threading.Event(), threading.Lock()


def checking():
    return _check['state'] == 'running'


def _real_proxy(profile, seen, notes):
    """What a check says about the profile's own proxy.  It is asked where it comes out, as at every start; the test pages go through the stand-in instead."""
    out = []

    def add(ok, name, detail=''):
        out.append(check_rules.Finding({True: 'PASS', False: 'FAIL', None: 'INFO'}[ok], name, '' if ok else str(detail), 'proxy'))
    tested = proxy_tests.test_single_proxy(profile['proxy'])
    add(tested['status'] == 'online', 'your proxy answers and opens websites', tested.get('error'))
    if tested['status'] == 'online':
        if seen and seen.get('exitIp'):
            add(True, 'the time zone belongs to the place where your proxy comes out')
            add(None, 'your proxy comes out in', f"{', '.join(t for t in (seen.get('city'), seen.get('country')) if t) or 'a place nobody knows'} (answers in {tested['latency']} ms)")
            if activity_mod.whose(seen) or seen.get('network'):
                add(None, 'its address belongs to', activity_mod.whose(seen) or seen['network'])
        elif notes:
            add(False, 'the time zone belongs to the place where your proxy comes out', ' '.join(notes))
        else:
            add(None, 'the place of your proxy', 'It could not be asked where it comes out right now, so the last known place, or the one of its own address, was used.')
    if app.settings.get('killSwitch'):
        problem = shield.kill_switch_problem()
        add(not problem, 'the kill switch is in place', problem)
    return out


def _claims(profile, arguments, place):
    """The profile in one line, for a report: what it says about itself, nothing that could name the person or the proxy."""
    proxy, languages = profile.get('proxy') or {}, stealth_engine.plain_language_list(place.get('accept_language') or '', place.get('locale') or '')
    return ', '.join([str(profile.get('os') or 'Windows'), arguments['webgl_renderer'], f"{arguments['cpu_cores']} threads", f"{arguments['memory_gb']} GB", f"{arguments['width']}x{arguments['height']}",
                      f"languages {' '.join(languages)}", f"time zone {place.get('timezone_id') or 'of this PC'}", f"WebRTC {arguments['webrtc']}",
                      f"proxy {proxy.get('type')}" if proxy.get('enabled') else 'no proxy', *(['more than this PC has allowed'] if arguments['beyond_pc'] else [])])


def _check_in_background(profile, stopped):
    now, t0, name, end = _check, time.time(), profile.get('name'), {'state': 'failed', 'error': 'The check was cut off.'}
    try:
        engine = app.engine_for(profile, app.QUESTIONS)              # (nothing leaves this PC, so a missing kill switch is only reported)
        arguments, left_out = app.launch_arguments(profile)
        proxied = bool((profile.get('proxy') or {}).get('enabled'))
        if proxied:
            now['steps'].append('Your proxy is asked where it comes out')
        place, notes, seen = app.place_for_launch(profile)
        about_proxy = _real_proxy(profile, seen, notes) if proxied else []
        now['claims'] = _claims(profile, arguments, place)
        found, report = profile_check.check(arguments, place, engine, now['steps'].append, stopped)
        result = profile_check.summary(found + about_proxy)
        result['choices'] = profile_check.choices(profile, host_info.current(app.CHROME_EXEC), report, place, seen)
        if arguments['custom_extensions']:
            left_out.append('Your own extensions were left out: what they change in pages is not part of this check.')
        result['left_out'] = left_out + [note for note in report['notes'] if note not in left_out]
        end = {'state': 'done', 'result': result}
        logger.info(f"[Check] '{name}': {result['passed']} checks passed, {result['failed']} failed ({time.time() - t0:.0f} s).")
        for bad in (b for g in result['groups'] for b in g['bad']):
            logger.warning(f"[Check] '{name}': FAILED {bad['text']} -> {bad['detail']}")
    except profile_check.Stopped:
        end = {'state': 'stopped'}
    except (profile_check.CheckError, stealth_engine.LaunchError) as e:
        end = {'state': 'failed', 'error': str(e)}
        logger.warning(f"[Check] '{name}': {e}")
    except Exception as e:
        end = {'state': 'failed', 'error': f'The check could not be finished ({type(e).__name__}). ghostcore.log has the details.'}
        logger.exception(f"[Check] '{name}'")
    finally:
        now.update(end, seconds=int(time.time() - t0))                         # (all at once: the dashboard looks at any moment)


def start_check(profile):
    """Check one profile in the background."""
    global _check, _check_stop
    with _check_lock:
        if checking():
            raise ApiError(409, 'Another profile is being checked right now. One check at a time, otherwise they disturb each other.')
        _check_stop = threading.Event()
        _check = {'state': 'running', 'id': profile['id'], 'name': str(profile.get('name') or ''), 'at': int(time.time()), 'steps': [], 'error': ''}
    threading.Thread(target=_check_in_background, args=(profile, _check_stop), daemon=True).start()


def report_text():
    """For "Copy a report": this GhostCore, this PC, the last check and the last warnings, without anything secret (report.py)."""
    engine, host = app.CHROME_EXEC, host_info.current(app.CHROME_EXEC)
    gpu = ((host.get('gpu') or {}).get('webgl') or {}).get('renderer') or 'unknown'
    screen = 'screen {}x{} at {} %'.format(*host['screen'], round((host.get('dpr') or 1) * 100)) if host.get('screen') else 'screen unknown'
    wanted, switch, profiles, proxies = app.settings.all(), shield.kill_switch(), app.load_profiles(), app.load_proxies()
    proxied = sum(1 for p in profiles if (p.get('proxy') or {}).get('enabled'))
    facts = [
        ('GhostCore', f'{app.BUILD}, {report_mod.system_line()}'),
        ('Browser engine', f'{stealth_engine.get_installed_chromium_version()[1]}, {os.path.basename(os.path.dirname(engine))}/{os.path.basename(engine)}' if engine else 'none'),
        ('This PC', f"{host.get('os') or 'not Windows'}, {host.get('threads')} threads, {host.get('deviceMemory')} GB, {screen}, {gpu} (read from the {host.get('source')})"),
        ('Profiles', f'{len(profiles)}, {proxied} with a proxy, {len(app.running_processes)} open; {len(proxies)} stored proxies'),
        ('Settings', ', '.join(f"{name} {'on' if wanted[name] else 'off'}" for name in app_settings.SWITCHES)),
        ('Kill switch', f"{'on' if switch['on'] else 'off'}, wanted {'on' if switch['wanted'] else 'off'}, last test {(switch['tested'] or {}).get('result', 'none')}{', ' + switch['why'] if switch['why'] else ''}"),
        ('Switches', ', '.join(f"{k}={v if v in ('0', '1') else '...'}" for k, v in sorted(os.environ.items()) if k.startswith('GHOSTCORE_')) or 'none'),
    ]
    known = report_mod.known_secrets(profiles + [e['profile'] for e in erasing.load_bin()], proxies, app.API_TOKEN)
    if _check.get('name'):
        known.setdefault(_check['name'], '[the profile]')               # (it may have another name by now, or be gone)
    mask = report_mod.Mask(known)
    return report_mod.text(facts, mask, _check if _check['state'] in ('done', 'failed') else None, report_mod.last_warnings(app.LOG_FILE))
