"""The button "Check this profile": what does a website that looks closely find out about this profile?

  1. This PC's own browser engine, with nothing of GhostCore in it, opens a test page that reads everything such websites read.  (Its answers are good for ten minutes.)
  2. The profile opens the same page.  It is started the way it always is, but in an empty folder of its own: its cookies, logins and tabs are not touched, and it may be open meanwhile.
  3. A profile with a proxy talks to a stand-in inside GhostCore instead of its proxy (check_proxy.py).  The stand-in sees what would have reached the proxy, while the browser's own log
     and the system's list of connections say whether anything went another way.
  4. check_rules.py compares.  What is wrong is looked at a second time, because a busy PC or a headset that was just plugged in is not the profile's fault.

All pages come from this PC, and nothing found out here is sent anywhere.  tests/mismatch_probe/run_probe.py does steps 1, 2 and 4 from the command line, with a profile of its own.
"""
import json
import math
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler

import activity
import cdp_client
import check_proxy
import check_rules
import data_saver
import gpu_strings
import host_info
import profile_rules
import stealth_engine
import voices

PAGES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'check_page')
FOLDER = 'gc_check_'                    # what the temporary folders are called
PAGE_SECONDS = 75                       # how long the test page may take (about ten seconds on an ordinary PC)
OUTSIDE_SECONDS = 40                    # ... and the page behind the stand-in proxy
KEEP_SECONDS = 600                      # how long the answers of the PC's own browser are good for
REPORT_LIMIT = 4 << 20
# A window that lies completely behind another one stops drawing, and its page is told that it is hidden: Chromium's way to save power.  The windows of the check open wherever
# Windows puts them, often behind the dashboard, so there (and only there) they are treated as if they could be seen.
IN_VIEW = '--disable-backgrounding-occluded-windows'
ACCEPT_CH = ('Sec-CH-UA-Full-Version-List, Sec-CH-UA-Platform-Version, Sec-CH-UA-Arch, Sec-CH-UA-Bitness, Sec-CH-UA-Model, Sec-CH-UA-WoW64, Sec-CH-UA-Full-Version, '
             'Sec-CH-Device-Memory')


class CheckError(Exception):
    """The check could not be done.  The text is a sentence for the person."""


class Stopped(Exception):
    """The person ended the check."""


# ---------------------------------------------------------------------------------------------- the website of the check
class _Pages(BaseHTTPRequestHandler):
    FILES = {'/': ('probe.html', 'text/html'), '/probe.js': ('probe.js', 'text/javascript'), '/sw.js': ('sw.js', 'text/javascript'), '/tab.html': ('tab.html', 'text/html')}

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype, **more):
        self.send_response(code)
        for name, value in {'Content-Type': ctype, 'Content-Length': str(len(body)), **{k.replace('_', '-'): v for k, v in more.items()}}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split('?')[0]
        if path == '/at':                                                   # where the page is just now
            asked = {k: v[0][:60] for k, v in urllib.parse.parse_qs(self.path.partition('?')[2]).items()}
            if asked.get('key') == self.server.site.key:
                self.server.site.at = (asked.get('part', ''), asked.get('seen', ''))
            return self._send(204, b'', 'text/plain')
        if path == '/echo':                                                 # what the browser sent, in the order it was sent
            return self._send(200, json.dumps({k.lower(): v for k, v in self.headers.items()}).encode(), 'application/json', Accept_CH=ACCEPT_CH)
        if path not in self.FILES:
            return self._send(404, b'', 'text/plain')
        name, ctype = self.FILES[path]
        with open(os.path.join(PAGES, name), 'rb') as f:
            body = f.read()
        return self._send(200, body, ctype, **({'Accept_CH': ACCEPT_CH} if ctype == 'text/html' else {'Service_Worker_Allowed': '/'} if name == 'sw.js' else {}))

    def do_POST(self):
        site, asked = self.server.site, urllib.parse.urlsplit(self.path)
        length = int(self.headers.get('Content-Length', 0) or 0)
        body = self.rfile.read(max(0, min(length, REPORT_LIMIT)))       # (also when it is refused: Windows resets a connection that is closed with something unread, and the answer is lost)
        if asked.path != '/report' or urllib.parse.parse_qs(asked.query).get('key') != [site.key] or not 0 < length <= REPORT_LIMIT:
            return self._send(404, b'', 'text/plain')
        report = json.loads(body)
        self._send(200, b'ok', 'text/plain')
        if isinstance(report, dict):
            site.report = report
            site.arrived.set()


class Site:
    """Serves the test page on 127.0.0.1 until it is closed.  `report`: what the page found out, `arrived` is set when it is there.  `at`: (the part it is at, 'visible' or 'hidden')."""

    def __init__(self):
        self.at = None
        self.key, self.report, self.arrived = secrets.token_urlsafe(12), None, threading.Event()       # (nobody else on this PC can hand in a report)
        self._server = host_info.PageServer(('127.0.0.1', 0), _Pages)
        self._server.site = self
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def address(self, **asked):
        return 'http://127.0.0.1:%d/?%s' % (self._server.server_address[1], urllib.parse.urlencode(dict(asked, key=self.key)))

    def close(self):
        self._server.shutdown()
        self._server.server_close()


# ---------------------------------------------------------------------------------------------- opening the browsers
def _unfinished(who, site):
    """The sentence for a test page that did not come to its end."""
    if site.at is None:
        return f'{who} did not open the test page. Close other programs that keep the PC busy and try again.'
    if site.at[1] == 'hidden':
        return f'{who} did not finish the test page: its window was minimised or covered (it stopped at "{site.at[0]}"). Leave the windows of the check open and try again.'
    return f'{who} did not finish the test page within {PAGE_SECONDS} seconds (it was at "{site.at[0]}"). Close other programs that keep the PC busy and try again.'


def _wait(event, seconds, stopped, gone=None):
    """True as soon as `event` is set; False when the time is over or the browser is gone."""
    end = time.time() + seconds
    while not event.wait(0.2):
        if stopped.is_set():
            raise Stopped()
        if time.time() > end or (gone is not None and gone()):
            return event.is_set()
    return True


def _allow(user_data_dir, *what):
    """The test page opens a tab without a real click and may ask for the position: allowed in this empty folder, the way a person does it in the browser's settings."""
    folder = os.path.join(user_data_dir, 'Default')
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, 'Preferences'), 'w', encoding='utf-8') as f:
        json.dump({'profile': {'default_content_setting_values': {name: 1 for name in ('popups',) + what}}}, f)


def _remove(folder):
    for pause in (0, 0.3, 0.7, 2):                      # Windows keeps the files of a program that just ended for a moment
        time.sleep(pause)
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return


def sweep(older_than=3600):
    """Folders of checks that were cut off (GhostCore or the PC was switched off in the middle)."""
    base = tempfile.gettempdir()
    try:
        names = [n for n in os.listdir(base) if n.startswith(FOLDER)]
    except OSError:
        return
    for path in (os.path.join(base, n) for n in names):
        try:
            if time.time() - os.path.getmtime(path) > older_than:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


def open_untouched(engine, stopped=None, **asked):
    """The report of the PC's own browser: this engine as it comes, in an empty folder."""
    stopped = stopped or threading.Event()
    folder, site, process, ended = tempfile.mkdtemp(prefix=FOLDER), Site(), None, []

    def gone():
        # Started "as administrator" the first process ends at once, and a second one is the browser: give the page some time then.
        if process.poll() is not None:
            ended.append(time.time())
        return bool(ended) and time.time() - ended[0] > (PAGE_SECONDS if stealth_engine.starts_itself_again() else 1)
    try:
        data = os.path.join(folder, 'untouched')
        _allow(data)
        try:
            process = subprocess.Popen([engine, '--user-data-dir=' + data, '--no-first-run', '--no-default-browser-check', '--disable-sync', '--disable-background-networking',
                                        '--window-size=1280,900', IN_VIEW, site.address(close=1, **asked)], env=stealth_engine.browser_environment(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            raise CheckError(f'The browser could not be started ({e.strerror or e}).') from e
        if not _wait(site.arrived, PAGE_SECONDS, stopped, gone):
            raise CheckError('A window of the check was closed before it was finished. Start the check again and leave its windows alone.' if ended
                             else _unfinished("This PC's own browser", site))
        return site.report
    finally:
        site.close()
        if process is not None:
            try:
                if site.report is not None:
                    process.wait(3)                    # the page closes its window by itself
            except subprocess.TimeoutExpired:
                pass
            if process.poll() is None:
                cdp_client.kill_process_tree(process.pid)
        _remove(folder)


def open_profile(arguments, place, engine, stopped=None, **asked):
    """The report of the test page in the profile; a profile with a proxy also gets `leaks`, the list of what happened around its proxy.
    `arguments`, `place`: for stealth_engine.launch_stealth_profile, as at every start."""
    stopped = stopped or threading.Event()
    folder, site, details = tempfile.mkdtemp(prefix=FOLDER), Site(), {}
    stand_in = ear = watch = bridge = pid = None
    given, log, switches = dict(arguments, custom_extensions=[], saver=None, **place), os.path.join(folder, 'network.json'), [IN_VIEW]
    if place.get('timezone_id'):
        asked['tz'] = place['timezone_id']
    if place.get('geolocation'):
        asked['place'] = 1
    first = test_page = site.address(**asked)
    try:
        if arguments.get('proxy_str'):
            ear = check_proxy.Ear(own=True)
            stand_in = check_proxy.StandIn('socks5' if stealth_engine.bridge_type_of(arguments['proxy_str']).upper().startswith('SOCKS') else 'http', ear.port)
            given.update(proxy_str=stand_in.address, proxy_user=check_proxy.USER, proxy_pass=check_proxy.PASSWORD, private_network=False, tls_only=False)
            switches, first = [IN_VIEW, '--log-net-log=' + log], 'http://leak.test/page'
            watch = check_proxy.Connections(lambda: details.get('pid')).start()             # from the browser's first moment on
        _allow(stealth_engine.resolve_user_data_dir(folder, given['profile_id'], given['name']), *(['geolocation'] if place.get('geolocation') else []))
        try:
            pid, _port, bridge = stealth_engine.launch_stealth_profile(url=first, engine=engine, profiles_dir=folder, more_switches=switches, keep_open=False, wait=True, details=details, **given)
        except stealth_engine.LaunchError as e:
            raise CheckError(str(e)) from e
        where = details['where']

        def gone():
            return not cdp_client.is_there(where)
        if stand_in is not None:
            _wait(stand_in.reported, OUTSIDE_SECONDS, stopped, gone)
            if not gone():
                stealth_engine.open_tab(where, test_page)
        if not _wait(site.arrived, PAGE_SECONDS, stopped, gone):
            raise CheckError('A window of the check was closed before it was finished. Start the check again and leave its windows alone.' if gone()
                             else _unfinished('The profile started, but it', site))
        report = dict(site.report, notes=details.get('notes') or [])
        if stand_in is not None:
            said = bridge.diagnostics()
            watch.stop()
            _close(where, pid)                          # the browser's log is complete once it is closed
            report['leaks'] = _around_the_proxy(stand_in, ear, watch, said, log, arguments.get('webrtc') == 'Disabled')
        return report
    except cdp_client.CdpError as e:
        raise CheckError(f'The browser of the check could not be controlled ({e}).') from e
    finally:
        if watch is not None:
            watch.stop()
        if details.get('where') is not None:
            _close(details['where'], pid)
        for one in (bridge, stand_in, ear, site):
            if one is not None:
                try:
                    one.stop() if one is bridge else one.close()
                except Exception:
                    pass
        _remove(folder)


def _close(where, pid):
    stealth_engine.stop_supervisor(where)
    try:
        if cdp_client.is_there(where) and not cdp_client.close_browser(where, pid, timeout=8.0) and pid:
            cdp_client.kill_process_tree(pid)
    except cdp_client.CdpError:
        if pid:
            cdp_client.kill_process_tree(pid)


def _around_the_proxy(stand_in, ear, watch, line, log, no_calls):
    """What happened around the proxy: [{'check', 'ok', 'detail'}].  `line`: what the bridge says about itself; `no_calls`: WebRTC is switched off in this profile."""
    hosts, said, out = stand_in.hosts(), stand_in.results, []

    def found(check, ok, detail=''):
        out.append({'check': check, 'ok': bool(ok), 'detail': '' if ok else str(detail)[:300]})
    found('the first page after the start comes through the proxy, without a question for a login', 'leak.test' in hosts, f'the proxy was asked for {sorted(set(hosts))[:8]}')
    if line.get('authEnabled'):
        found("the browser can log in to GhostCore's own proxy line", line.get('extensionReady') and line.get('loginHandlerReady'), line)
    if said is None:
        found('the page behind the proxy ran to its end', False, 'it reported nothing')
        return out
    by_name = {'a picture': 'img.leak.test', 'an image element': 'pixel.leak.test', 'a worker': 'worker.leak.test', 'a WebSocket': 'ws.leak.test'}
    found('the proxy gets the names of websites, so nobody else has to look them up', not [n for n in by_name.values() if n not in hosts], f'missing: {[k for k, n in by_name.items() if n not in hosts]}')
    found('an IPv6 address goes through the proxy', '2001:db8::1' in hosts, said.get('ipv6'))
    try:
        names = check_proxy.names_looked_up(log)
    except (OSError, ValueError, KeyError, TypeError) as e:
        out.append({'check': "the browser's own log could not be read", 'ok': None, 'detail': str(e)})
    else:
        found('this PC is not asked for the address of any website', not names, f'it was asked for {names[:8]}')
    if ear.ip:
        found('a website gets no contact with a program on this PC', ear.hits == 0, f'{ear.hits} contact(s)')
    else:
        out.append({'check': 'whether a website gets contact with programs on this PC was not checked', 'ok': None, 'detail': 'no program could listen'})
    if watch.works:
        found('the browser has no connection that goes around the proxy', not watch.seen, watch.seen[:4])
    else:
        out.append({'check': 'the connections of the browser were not compared', 'ok': None, 'detail': 'this system does not show them'})
    if not no_calls:
        shown = [c for c in said.get('candidates') or [] if check_proxy.has_address(c)] + [c for c in said.get('sdp') or [] if not c.startswith(('c=IN IP4 0.0.0.0', 'c=IN IP6 ::'))]
        found('a call (WebRTC) shows no address of this PC', 'rtcError' not in said and not shown, said.get('rtcError') or f'{len(shown)} address(es) in the offer')
        found('a call server that a website names is reached through the proxy only', 'turn.leak.test' in hosts, 'the proxy was not asked for it')
    found("the login of GhostCore's own proxy line never reaches the proxy", not stand_in.strange_logins(), f'{len(stand_in.strange_logins())} strange login(s)')
    return out


# ---------------------------------------------------------------------------------------------- the PC's own browser, kept for a while
_kept, _kept_lock = {}, threading.Lock()


def untouched(engine, stopped=None, again=False):
    """(report of the PC's own browser, was it opened just now).  `again`: do not take a report from before."""
    try:
        key = (engine, os.path.getmtime(engine), host_info.desktop_key())
    except OSError:
        key = (engine, None, None)
    with _kept_lock:
        if not again and _kept.get('key') == key and time.time() - _kept['at'] < KEEP_SECONDS:
            return _kept['report'], False
    report = open_untouched(engine, stopped)
    with _kept_lock:
        _kept.update(key=key, at=time.time(), report=report)
    return report, True


# ---------------------------------------------------------------------------------------------- comparing
def expected(arguments, place, host, native):
    """What the profile has to say (check_rules.judge).  Threads and memory are worked out from what the untouched browser said, not with GhostCore's own code."""
    real, beyond = native.get('main') or {}, bool(arguments.get('beyond_pc'))
    vendor, renderer, _note = gpu_strings.normalize(arguments['webgl_vendor'], arguments['webgl_renderer'], arguments.get('useragent') or '')
    webgpu_vendor, webgpu_arch = gpu_strings.webgpu_adapter(renderer)
    cores, memory = int(arguments['cpu_cores']), profile_rules.device_memory(int(arguments['memory_gb']))
    languages, own_voices = stealth_engine.plain_language_list(place.get('accept_language') or '', place.get('locale') or ''), host_info.installed_voices()
    return dict(chrome_major=stealth_engine.get_installed_chromium_version()[0], webrtc=profile_rules.webrtc_mode(arguments.get('webrtc')), beyond=beyond, proxied=bool(arguments.get('proxy_str')), noise=arguments.get('noise') is not False,
                tz=place.get('timezone_id') or real.get('tz'), langs=languages, pc_voices=own_voices, voices=voices.for_profile(languages[0] if languages else '', own_voices),
                position=place.get('geolocation'), vendor=vendor, renderer=renderer, webgpu_vendor=webgpu_vendor, webgpu_arch=webgpu_arch, host=host,
                cores=cores if beyond else min(cores, real.get('cores') or cores), mem=memory if beyond or real.get('mem') is None else real['mem'],
                css_screen=profile_rules.css_screen({'resolution': {'width': arguments['width'], 'height': arguments['height']}}, host))


def _twice(first, second):
    """What two looks found, as one list.  Something counts as wrong when both saw it; what one of them saw is mentioned.  A leak counts at once."""
    before = {f.name: f for f in first}
    out = []
    for f in second:
        other = before.get(f.name)
        if {f.status, other.status if other else 'PASS'} == {'PASS', 'FAIL'}:
            seen = f if f.status == 'FAIL' else other
            f = seen if check_rules.once_is_enough(seen) else seen._replace(status='INFO', name=f.name + ' (not so in one of two looks)')
        out.append(f)
    return out


def check(arguments, place, engine, say=None, stopped=None):
    """Open both browsers and compare them: (findings, the profile's report).  `say(text)` is told what happens now.  Raises CheckError or Stopped."""
    say, stopped = say or (lambda text: None), stopped or threading.Event()

    def look(again):
        nonlocal report
        if stopped.is_set():
            raise Stopped()
        if not again:
            say("This PC's own browser opens the test page")
        native, fresh = untouched(engine, stopped, again=again)
        host = host_info.refresh(engine) if again else host_info.current(engine, wait=15.0)
        if stopped.is_set():
            raise Stopped()
        if not again:
            say('The profile opens it, in an empty folder of its own')
        report = open_profile(arguments, place, engine, stopped)
        return check_rules.judge(native, report, expected(arguments, place, host, native))
    report = None
    found = look(False)
    if any(f.status == 'FAIL' for f in found):
        say('Something did not fit. Both look again, to be sure')
        found = _twice(found, look(True))
    return found, report


# ---------------------------------------------------------------------------------------------- what the person has chosen
def _distance_km(a, b):
    lat1, lng1, lat2, lng2 = (math.radians(x) for x in (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(min(1.0, math.sqrt(h)))


def choices(profile, host, report, place, seen=None):
    """What a website can notice because the profile is set up that way, as sentences.  Nothing here is a fault.
    `place`: for the launch; `seen`: where the proxy comes out (places.resolve_exit_geo), or None."""
    proxy, out = profile.get('proxy') or {}, []
    proxied, calls = bool(proxy.get('enabled')), profile_rules.webrtc_mode(proxy.get('webrtc'))
    if not proxied:
        out.append('There is no proxy, so websites see the real address of this PC, the same one in every profile without a proxy.')
        if calls != 'Disabled' and any(k.startswith('host/') and k != 'host/mdns' for k in (((report or {}).get('webrtc') or {}).get('kinds') or {})):
            out.append('A website can read the address this PC has in your home network (WebRTC). An ordinary Chrome hides it. "Public IP only" in the editor hides it here.')
    if (profile.get('hardware') or {}).get('canvasNoise') == 'Real':
        out.append('Canvas and sound are this PC\'s own, without noise. A website finds no trace of a change, but it gets the same picture from every profile that is set like this, and from your ordinary browser.')
    if calls == 'Disabled':
        out.append('WebRTC is switched off. Websites can tell, and hardly any ordinary Chrome is like that.')
    out += [f'You allowed more than this PC has. {text[0].upper() + text[1:]}.' if text[:9] != 'navigator' else f'You allowed more than this PC has: {text}.'
            for _code, text in profile_rules.host_differences(profile, host)]
    hw = profile.get('hardware') or {}
    card = profile_rules.gpu_spec(hw.get('webGlVendor'), hw.get('webGlRenderer'))
    kin, family = profile_rules.kinship(card, host) if card else '', profile_rules.host_family(host)
    if kin in ('maker', 'other'):
        real = profile_rules.family_name(family)
        out.append(f'The profile says it has a graphics card called {card.name}. The real card is {"of another generation" if kin == "maker" else "from " + profile_rules.MAKER_NAMES[family[0]]} ({real}). '
                   'Only the name is changed: what the card can do and the pictures it draws are those of the real one, and a website that knows the cards well can notice.')
    if data_saver.clean(profile.get('saver')):
        out.append(f"It leaves out {data_saver.words(profile['saver'])} to save traffic. A website can notice that these are never loaded.")
    if profile.get('automationPort') is True:
        out.append('The automation port is open while this profile runs: any program on this PC can use it to control the browser and read its cookies.')
    if proxied and proxy.get('privateNetwork') is True:
        out.append('Pages may open private addresses (localhost, 192.168.x.x ...) through this proxy.')
    if proxied and (seen or {}).get('networkKind') == 'hosting':
        out.append(f"The proxy comes out at an address of {activity.whose(seen)}. Websites can look that up, and many are stricter with such addresses than with those of an internet provider.")
    if proxied and seen:
        spoken = {l.split('-')[0].lower() for l in stealth_engine.plain_language_list(place.get('accept_language') or '', place.get('locale') or '')[:1]}
        usual = {l.split('-')[0].lower() for l in stealth_engine.plain_language_list(seen.get('acceptLanguage') or '', seen.get('locale') or '')}
        if spoken and usual and not spoken & usual:
            out.append(f'The language comes from you and is an unusual one for {seen.get("country") or "the country"} where the proxy comes out.')
        at = place.get('geolocation') or {}
        if at.get('source') == 'manual' and (seen.get('lat') or seen.get('lng')):
            far = _distance_km((at['lat'], at['lng']), (seen['lat'], seen['lng']))
            if far > 300:
                out.append(f'The location you typed in is about {int(round(far, -2))} km away from the place where the proxy comes out.')
    return out


# ---------------------------------------------------------------------------------------------- for the dashboard
def summary(findings):
    """{'ok', 'passed', 'failed', 'groups': [{'key', 'title', 'about', 'passed', 'failed', 'bad': [{'text', 'detail', 'advice'}], 'good': [names], 'notes': [{'text', 'detail'}]}]}"""
    groups = []
    for key, (title, about) in check_rules.GROUPS.items():
        mine = [f for f in findings if f.group == key]
        bad, good = [f for f in mine if f.status == 'FAIL'], [f for f in mine if f.status == 'PASS']
        if not bad and not good:
            continue
        groups.append({'key': key, 'title': title, 'about': about, 'passed': len(good), 'failed': len(bad), 'good': [f.name for f in good],
                       'bad': [{'text': f.name, 'detail': f.detail, 'advice': check_rules.advice(f)} for f in bad],
                       'notes': [{'text': f.name, 'detail': f.detail} for f in mine if f.status == 'INFO']})
    passed, failed = sum(g['passed'] for g in groups), sum(g['failed'] for g in groups)
    return {'ok': failed == 0, 'passed': passed, 'failed': failed, 'groups': groups}
