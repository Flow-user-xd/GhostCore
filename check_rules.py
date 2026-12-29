"""What the two reports of a check mean: the same page opened by the PC's own browser ("native") and by a profile ("ghost").

Every check is written as something that must be TRUE for a convincing profile, not as "it differs":
  * every context (iframes, popup, workers, shared worker, service worker) tells the same story as the main page,
  * the story is the profile that was configured (Windows, the claimed time zone / language / GPU / brand list),
  * headers and JavaScript agree,
  * canvas / audio / WebGL readbacks are internally consistent while still differing from the real machine,
  * things that are not supposed to change (GPU limits, text metrics, scrollbars, WebGPU device strings) equal the real browser's.
INFO lines are measurements that are expected, by design, to look different (they are listed so nothing is hidden).

judge() is for the button "Check this profile" (profile_check.py), which shows the checks in GROUPS; evaluate() gives the same without the groups, for
tests/mismatch_probe/run_probe.py and the tests.
"""
import collections
import re

import client_hints
import profile_rules
import voices

# What the person reads: the heading, what a website does with it, and what it means when something in the group is wrong.
GROUPS = collections.OrderedDict((
    ('browser', ('Browser and system', 'the version, Windows and the request headers of an ordinary Chrome')),
    ('place', ('Time zone, language and place', 'clock, languages and position belong together')),
    ('hardware', ('Processor, memory, screen, battery', 'a machine this PC can really be')),
    ('graphics', ('Graphics card', 'the claimed card in every place that names it, real limits')),
    ('canvas', ('Canvas, sound, fonts', 'a picture and a sound of this profile\'s own, the same at every look')),
    ('everywhere', ('The same story everywhere', 'pages, frames, workers and new tabs say the same')),
    ('traces', ('No trace of GhostCore', 'nothing in the page tells that something was changed')),
    ('calls', ('Calls (WebRTC)', 'what a website learns from the part of the browser that makes calls')),
    ('proxy', ('Proxy', 'everything goes through it, nothing goes around it')),
))
Finding = collections.namedtuple('Finding', 'status name detail group')

CTX_KEYS = ('ua', 'platform', 'cores', 'mem', 'tz', 'locale', 'off', 'lang', 'langs', 'webdriver', 'uadBrands', 'uadPlatform')
CONTEXTS = ('iframe_sync', 'iframe_srcdoc_sandbox', 'iframe_sandbox_opaque', 'iframe_blank_written', 'iframe_blob', 'popup_blank',
            'worker', 'worker_dataurl_module', 'shared', 'service')


NEW_TAB_LIMIT_MS = 3000                # allowed on top of the untouched browser's time (a profile that waited for answers took 50 s)
SERVICE_START_LIMIT_MS = 3000          # an untouched browser answers in 20 - 1400 ms; the late start of fix 19's bug was about 8000 ms
SERVICE_START_EXTRA_MS = 1000          # ... and this much more than the untouched browser of the same PC: a wait of 2000 ms passed the first limit for a day (29 Dec 2026)


RTC_NAME = re.compile(r'^(webkitRTC|RTC)')


def _rtc_counts(rep):
    """{context: number of RTC* / webkitRTC* global names} for the page and every context that reported them
    (a Chrome page holds 24, a worker 5, a browser without WebRTC none)."""
    out = {}
    m = rep.get('main')
    if isinstance(m, dict) and isinstance(m.get('rtcNames'), int):
        out['main'] = m['rtcNames']
    for name, c in (rep.get('ctx') or {}).items():
        if isinstance(c, dict) and isinstance(c.get('rtcNames'), int):
            out[name] = c['rtcNames']
    return out


def _battery_state_ok(vals):
    """True when [level, charging, chargingTime, dischargingTime] ('Infinity' for Infinity) is a state Chrome on Windows can print: a whole
    percent; charging means no time left and a charging time of 0 only when full (Windows has no charging time, Chrome prints Infinity);
    discharging means no charging time and a time left in whole seconds."""
    try:
        level, charging, ct, dt = vals
        if not (isinstance(level, (int, float)) and not isinstance(level, bool) and 0 <= level <= 1 and abs(level * 100 - round(level * 100)) < 1e-9):
            return False
        if charging is True:
            return dt == 'Infinity' and ct == (0 if level == 1 else 'Infinity')
        return charging is False and ct == 'Infinity' and isinstance(dt, int) and not isinstance(dt, bool) and dt > 0
    except (TypeError, ValueError):
        return False


def _claims_a_desktop(exp):
    """True when the profile's claimed GPU is one that comes in desktops (or one the catalog does not know)."""
    try:
        g = profile_rules.gpu_spec(exp['vendor'], exp['renderer'])
    except Exception:
        g = None
    return not (g is not None and str(g.get('kind', '')).startswith('laptop'))


# The parts of a report that are lists of values.  A part the page could not finish is a text that says why ("ERR: ..."): here it is an empty list then.
_LISTS = ('main', 'ctx', 'net', 'seams', 'canvas', 'evasion', 'coherence', 'canvasSizes', 'scriptlessFrame', 'canvasRules', 'media', 'geom', 'webrtc', 'scrollbar')


def _parts(report):
    return {name: {} if name in _LISTS and not isinstance(value, dict) else value for name, value in report.items()}


def _language(tag):
    return str(tag or '').split('-')[0].lower()


def evaluate(native, ghost, exp):
    """[(status, name, detail)]  status: PASS / FAIL / INFO.  See judge()."""
    return [tuple(f[:3]) for f in judge(native, ghost, exp)]


def judge(native, ghost, exp):
    """[Finding]  status: PASS / FAIL / INFO.  `exp` describes the configured profile."""
    out, group = [], ['browser']

    def about(name):
        group[0] = name

    def ck(name, cond, detail='', of=None):
        out.append(Finding('PASS' if cond else 'FAIL', name, '' if cond else str(detail)[:300], of or group[0]))

    def info(name, detail, of=None):
        out.append(Finding('INFO', name, str(detail)[:300], of or group[0]))

    ghost, native = _parts(ghost), _parts(native)
    gm, nm = ghost.get('main', {}), native.get('main', {})
    ctx = ghost.get('ctx', {})
    major = str(exp['chrome_major'])

    # ---- identity of the main page equals the configured profile
    ck('user agent is Chrome %s on Windows' % major, 'Chrome/%s.0.0.0' % major in str(gm.get('ua')) and 'Windows NT 10.0' in str(gm.get('ua')), gm.get('ua'))
    # The profile's Chrome version must be the one of the browser that is really running (the untouched run): a wrong reading of the engine
    # version would otherwise pass every line above, because the expected value is read the same way.
    real_major = re.search(r'Chrome/(\d+)\.', str(nm.get('ua') or ''))
    ck('the Chrome version in the user agent is the real browser\'s (%s)' % (real_major.group(1) if real_major else '?'),
       bool(real_major) and 'Chrome/%s.0.0.0' % real_major.group(1) in str(gm.get('ua')), (gm.get('ua'), nm.get('ua')))
    ck('platform is Win32', gm.get('platform') == 'Win32', gm.get('platform'))
    want_tz = ghost.get('zoneAsPrinted') or exp['tz'] or nm.get('tz')            # (the name this browser has for the profile's zone, see probe.js)
    ck('time zone is the profile\'s', gm.get('tz') == want_tz, (gm.get('tz'), want_tz), of='place')
    ck('dates and numbers are written in the profile\'s first language', _language(gm.get('locale')) == _language(gm.get('lang')), (gm.get('locale'), gm.get('lang')), of='place')
    ck('language list is the profile\'s', gm.get('langs') == exp['langs'], (gm.get('langs'), exp['langs']), of='place')
    ck('cores / memory are the profile\'s', (gm.get('cores'), gm.get('mem')) == (exp['cores'], exp['mem']), (gm.get('cores'), gm.get('mem'), exp['cores'], exp['mem']), of='hardware')
    ck('userAgentData says Windows, not mobile', gm.get('uadPlatform') == 'Windows' and gm.get('uadMobile') is False, (gm.get('uadPlatform'), gm.get('uadMobile')))
    ck('navigator has no own properties added (same as untouched)', gm.get('ownNavKeys') == nm.get('ownNavKeys'), (gm.get('ownNavKeys'), nm.get('ownNavKeys')), of='traces')
    ck('navigator.webdriver is false', gm.get('webdriver') is False, gm.get('webdriver'), of='traces')

    # ---- brand list: Chromium's algorithm, identical in JavaScript and in the Sec-CH-UA header
    brands, _full = client_hints.brand_lists(major, google_chrome=True)
    want_js = ', '.join('%s/%s' % (b['brand'], b['version']) for b in brands)
    ck('JavaScript brand list is the one real Chrome %s builds' % major, gm.get('uadBrands') == want_js, (gm.get('uadBrands'), want_js))
    echo = (ghost.get('net') or {}).get('echo') or {}
    ck('Sec-CH-UA header equals the JavaScript brand list', echo.get('sec-ch-ua') == client_hints.sec_ch_ua(brands), (echo.get('sec-ch-ua'), client_hints.sec_ch_ua(brands)))
    ck('Sec-CH-UA-Platform header is "Windows"', echo.get('sec-ch-ua-platform') == '"Windows"', echo.get('sec-ch-ua-platform'))
    ck('User-Agent header equals navigator.userAgent', echo.get('user-agent') == gm.get('ua'), (echo.get('user-agent'), gm.get('ua')))
    ck('Accept-Language header starts with the profile language', str(echo.get('accept-language', '')).startswith(exp['langs'][0]), echo.get('accept-language'), of='place')
    # Fix 22: Chrome builds this header itself from its own language setting (the profile's list is written there), so it is exactly the profile's
    # list in Chrome's own format ("de-DE,de;q=0.9").  Sent through the DevTools override it was the same text, but in the wrong place of the request.
    want_al = profile_rules.accept_language_header(exp['langs'])
    ck('Accept-Language header is the profile\'s language list in Chrome\'s own format', echo.get('accept-language') == want_al, (echo.get('accept-language'), want_al), of='place')
    high = (ghost.get('net') or {}).get('echoHigh') or {}
    if isinstance(high, dict):
        ck('high-entropy values: Windows, x86, 64-bit', (high.get('architecture'), high.get('bitness')) == ('x86', '64'), (high.get('architecture'), high.get('bitness')))
        # platformVersion comes from the PC itself (host_info reads it from the real browser): on a Windows host the profile must report
        # exactly what the untouched browser reports; on any other host only its shape can be checked.
        pv = high.get('platformVersion')
        pv_native = (((native.get('net') or {}).get('echoHigh')) or {}).get('platformVersion') if isinstance((native.get('net') or {}).get('echoHigh'), dict) else None
        if nm.get('uadPlatform') == 'Windows' and pv_native:
            ck('platformVersion is the real Windows build\'s (%s)' % pv_native, pv == pv_native, (pv, pv_native))
        else:
            ck('platformVersion has the Windows shape (host is not Windows, real value not comparable)', bool(re.match(r'^\d+\.\d+\.\d+$', str(pv))), pv)
        info('platformVersion reported', '%s (untouched browser: %s)' % (pv, pv_native))

    # ---- the position, for a profile that has one of its own (the page asks only then)
    got, want = ghost.get('position'), exp.get('position')
    if want and isinstance(got, dict):
        about('place')
        if want.get('unavailable'):
            ck('a website that asks for the position gets none, because the place of the proxy is not known', got.get('error') == 'not available', got)
        elif 'error' in got:
            info('a website that you allow to see the position gets none', '%s (Windows can forbid it for all programs: Settings, Privacy, Location)' % got['error'])
        else:
            ck('the position a website gets is the profile\'s', abs(got['lat'] - want['lat']) < 0.001 and abs(got['lng'] - want['lng']) < 0.001, (got, want))

    # ---- what host_info read from the real browser equals what the untouched browser reports now
    about('hardware')
    host = exp.get('host')
    if isinstance(host, dict) and host.get('source') == 'browser':
        ng = native.get('geom') or {}
        ck('host snapshot: threads and memory are the untouched browser\'s', (host.get('threads'), host.get('deviceMemory')) == (nm.get('cores'), nm.get('mem')), (host.get('threads'), host.get('deviceMemory'), nm.get('cores'), nm.get('mem')))
        ck('host snapshot: screen size and scale are the untouched browser\'s', str(ng.get('screen', '')).startswith('%dx%d' % tuple(host.get('screen') or (0, 0))) and float(ng.get('dpr') or 0) == float(host.get('dpr') or -1), (host.get('screen'), host.get('dpr'), ng.get('screen'), ng.get('dpr')))
        ck('profile screen is the claimed panel divided by this PC\'s scale', str(ghost.get('geom', {}).get('screen', '')).startswith('%dx%d' % tuple(exp.get('css_screen') or (0, 0))), (ghost.get('geom', {}).get('screen'), exp.get('css_screen')))

    # ---- media devices are not faked: the profile lists what the untouched browser lists
    gmd, nmd = (ghost.get('media') or {}).get('mediaDevices'), (native.get('media') or {}).get('mediaDevices')
    ck('media device list is the untouched browser\'s', gmd == nmd, (gmd, nmd))

    # ---- deviceMemory: JavaScript and the Sec-CH-Device-Memory request header agree (the header comes from the real RAM)
    for label, rep in (('profile', ghost), ('untouched browser', native)):
        hdr = ((rep.get('net') or {}).get('echo') or {}).get('sec-ch-device-memory')
        mem = (rep.get('main') or {}).get('mem')
        if hdr is None or mem is None:
            info('Sec-CH-Device-Memory header (%s)' % label, 'not sent / not read: %s / %s' % (hdr, mem))
            continue
        try:
            same = float(hdr) == float(mem)
        except ValueError:
            same = False
        if not same and label == 'profile' and exp.get('beyond'):
            info('Sec-CH-Device-Memory header differs from navigator.deviceMemory (profile): the switch "allow claims this PC cannot really have" is on',
                 'header %s (the real RAM), JavaScript %s (the claim): one header check shows it' % (hdr, mem))
        else:
            ck('Sec-CH-Device-Memory header equals navigator.deviceMemory (%s)' % label, same, (hdr, mem))

    # ---- threads: what parallel workers measure, next to what the browser claims (INFO: it depends on how busy the PC is)
    for label, rep in (('profile', ghost), ('untouched browser', native)):
        par = rep.get('parallel')
        if isinstance(par, dict):
            claim, real = par.get('claim'), par.get('parallelism')
            short = claim is not None and real is not None and real < 0.6 * claim
            info('parallel workers (%s)' % label, 'claims %s threads, %s workers ran %s at a time%s' % (claim, par.get('k'), real,
                 ': a website sees the claim is more than this PC can run' if short else ''))
        else:
            info('parallel workers (%s)' % label, par)

    # ---- every other context tells the same story as the main page
    about('everywhere')
    for name in CONTEXTS:
        c = ctx.get(name)
        if not isinstance(c, dict):
            if name in ('worker', 'shared', 'service', 'iframe_sync'):
                ck('context "%s" answered' % name, False, c)
            else:
                info('context "%s" did not answer' % name, c)
            continue
        bad = [k for k in CTX_KEYS if c.get(k) is not None and gm.get(k) is not None and c.get(k) != gm.get(k)]
        ck('context "%s" agrees with the main page' % name, not bad, {k: (c.get(k), gm.get(k)) for k in bad})
    # ---- an ordinary link that opens a new tab: it loads at once, and its first script already sees the profile
    tab, tab_native = ghost.get('newTab'), native.get('newTab')
    if isinstance(tab_native, dict):
        ck('a link that opens a new tab loads as fast as in the untouched browser (within 3 s)', isinstance(tab, dict) and tab.get('ms', 1e9) < NEW_TAB_LIMIT_MS + tab_native.get('ms', 0),
           '%s (untouched browser: %s ms)' % ('%s ms' % tab.get('ms') if isinstance(tab, dict) else tab, tab_native.get('ms')))
        if isinstance(tab, dict):
            bad = [k for k in CTX_KEYS if tab.get(k) != gm.get(k)]
            ck('the first script in a new tab already sees the profile', not bad, {k: (tab.get(k), gm.get(k)) for k in bad})
    elif tab is not None:
        info('a link that opens a new tab was not measured (the untouched browser did not open it either)', tab_native)
    # ---- a profile with a proxy, started twice (wave 5).  From the second start on, the extension had the password of the first one: it never reported in, the first page
    # waited three seconds for it, and a tab opened by a script did not load at all.
    if 'starts' in ghost:
        starts = ghost['starts']
        about('proxy')
        ck('a profile with a proxy starts the second time as well as the first (extension reports in, page and tab load within 3 s)',
           len(starts) == 2 and all(isinstance(one.get(k), (int, float)) and one[k] < limit for one in starts for k, limit in (('page', 3.0), ('tab', 3.0), ('extension', 8.0))),
           '; '.join('start %d: page %s s, tab %s s, extension %s s' % (i, one.get('page'), one.get('tab'), one.get('extension')) for i, one in enumerate(starts, 1)) or 'it was not started')
    # ---- a profile with a proxy, seen from the proxy and from this PC (profile_check.py, or the short form of tests/leak_audit)
    if 'leaks' in ghost:
        about('proxy')
        for one in ghost['leaks']:
            if one['ok'] is None:                                                # it could not be looked at on this PC
                info(one['check'], one.get('detail') or '')
            else:
                ck(one['check'], one['ok'], one.get('detail') or '')
        if not ghost['leaks']:
            ck('the leak audit ran', False, 'no result; run tests/leak_audit/run.py by itself to see why')
    # ---- a new service worker starts and answers in about the time an untouched browser needs (fix 19, 2026-12-07)
    # Chromium 158 holds a service worker at start like a dedicated / shared worker, but a held service worker answers no command until it is
    # resumed; the supervisor used to configure first, so the worker started about 8 s late and a page that asks it something (the official CreepJS
    # gives up after 4 s and falls back to a shared worker) saw a Chrome whose service worker does not answer.  An untouched browser answers in 0.2 - 1.4 s.
    about('everywhere')
    ss, sn = ghost.get('serviceStart'), native.get('serviceStart')
    if isinstance(ss, dict) and isinstance(ss.get('replyMs'), (int, float)):
        nat = ('untouched browser: %s ms%s' % (sn.get('replyMs'), '' if sn.get('cold') else ' (not a first start)')) if isinstance(sn, dict) and sn.get('replyMs') is not None else 'untouched browser: not measured'
        if ss.get('cold'):
            ordinary = sn['replyMs'] if isinstance(sn, dict) and sn.get('cold') and isinstance(sn.get('replyMs'), (int, float)) else None
            ck('a new service worker answers about as soon as in an ordinary browser (a page can measure it, and CreepJS gives up after 4 s)',
               ss['replyMs'] < (SERVICE_START_LIMIT_MS if ordinary is None else min(SERVICE_START_LIMIT_MS, ordinary + SERVICE_START_EXTRA_MS)), 'took %s ms (%s)' % (ss['replyMs'], nat))
        else:
            info('service worker timing (the worker existed already, so this is not a first start)', '%s ms, %s' % (ss['replyMs'], nat))
        ck('the service worker that answers is a ServiceWorkerGlobalScope (not a shared-worker fallback)', 'ServiceWorkerGlobalScope' in str(ss.get('scope')), ss.get('scope'))
        info('service worker: register / active / first answer', '%s / %s / %s ms, %s' % (ss.get('registerMs'), ss.get('readyMs'), ss.get('replyMs'), nat))
    else:
        info('service worker timing was not measured', ss)
    # Fix 22: the ORDER of the request headers is part of what a bot manager measures (an ordinary Chrome always sends them in the same order, and
    # HTTP/2 keeps it).  The DevTools user-agent override with acceptLanguage moved Accept-Language to the place right after User-Agent; it must
    # sit where the untouched browser puts it.  Compared by name, for every request the page can make or have made for it.
    about('browser')
    for key, label in (('echo', 'a request from the page'), ('echoWorkerFetch', 'a request from a worker'), ('echoAfter', 'a second request from the page'), ('sw', 'a request from the service worker')):
        if not ghost.get('net'):
            break                                           # the page gathered no request echoes at all: nothing to compare
        g_e, n_e = (ghost.get('net') or {}).get(key), (native.get('net') or {}).get(key)
        if isinstance(g_e, dict) and isinstance(n_e, dict):
            common = [k for k in n_e if k in g_e]
            g_order, n_order = [k for k in g_e if k in n_e], list(common)
            ck('the request headers of %s come in the untouched browser\'s order' % label, g_order == n_order, (list(g_e), list(n_e)))
        else:
            info('header order of %s was not compared' % label, 'no echo from %s' % ('the profile' if not isinstance(g_e, dict) else 'the untouched browser'))
    for key in ('echoWorkerFetch', 'echoAfter', 'sw'):
        e2 = (ghost.get('net') or {}).get(key)
        if isinstance(e2, dict):
            ck('request headers from "%s" carry the same user agent' % key, e2.get('user-agent') == gm.get('ua'), e2.get('user-agent'))
            ck('request headers from "%s" carry the same Accept-Language' % key, e2.get('accept-language') == echo.get('accept-language'), (e2.get('accept-language'), echo.get('accept-language')))
            n2 = (native.get('net') or {}).get(key)
            if isinstance(n2, dict):
                gs = sorted(k for k in e2 if k.startswith('sec-ch-'))
                ns = sorted(k for k in n2 if k.startswith('sec-ch-'))
                ck('"%s" sends the same client-hint headers as an untouched browser' % key, gs == ns, (gs, ns))

    # ---- WebRTC and global names (a scanner showed both differ from an ordinary Chrome, 2026-12-06)
    about('calls')
    rg, rn = ghost.get('webrtc') or {}, native.get('webrtc') or {}
    rtc_mode = exp.get('webrtc') or 'Engine'        # the profile's WebRTC mode: Engine (as the engine comes), Chrome (like an ordinary Chrome), Disabled
    cg, cn = _rtc_counts(ghost), _rtc_counts(native)
    if rtc_mode == 'Disabled':
        # fix 17: the NAMES are gone, not only the values (fix 16 left 'RTCPeerConnection' in window with the value undefined and kept the other
        # constructors, so a page could tell that WebRTC had been switched off)
        ck('WebRTC is switched off: neither RTCPeerConnection nor webkitRTCPeerConnection exists (not even as a name)',
           rg.get('type') == 'undefined' and rg.get('webkitType') == 'undefined' and rg.get('inWin') is False and rg.get('webkitIn') is False, rg)
        left = {k: v for k, v in cg.items() if v}
        ck('WebRTC is switched off everywhere: no RTC* name is left in the page, in frames or in workers', 'main' in cg and not left,
           left or 'this probe report carries no WebRTC name counts')
    else:
        ck('RTCPeerConnection can be constructed and still prints [native code]', rg.get('constructs') is True and rg.get('ctorNative') is True, rg)
        if exp.get('proxied'):
            # Whatever the mode: UDP that would skip the proxy is off, so a page gets no address at all, neither the one of this PC nor the one in its network.
            shown = sorted(k for k in (rg.get('kinds') or {}) if not k.endswith('/mdns'))
            ck('a call shows no address of this PC, because the profile has a proxy', isinstance(rg.get('kinds'), dict) and not shown, (rg.get('kinds'), rg.get('error')))
        elif rtc_mode == 'Chrome':
            # label "Public IP only" (fix 16): WebRTC works through the public address and no local address is shown.  An ordinary Chrome hides the LAN
            # address behind an mDNS name; this engine is built without mDNS, so a raw address in a host candidate would be this PC's LAN address.
            kinds = rg.get('kinds')
            if isinstance(kinds, dict):
                raw_host = sorted(k for k in kinds if k.startswith('host/') and k != 'host/mdns')
                ck('no raw local address is shown in a host candidate (WebRTC mode "public IP only")', not raw_host,
                   (kinds, 'the page saw this PC\'s local address: the engine did not follow --webrtc-ip-handling-policy=default_public_interface_only; tests\\mismatch_probe\\webrtc_flags.py shows which policy it honours'))
            else:
                ck('no raw local address is shown in a host candidate (WebRTC mode "public IP only")', False, (rg, 'this probe report carries no candidate kinds'))
            if 'stunKinds' in rg:
                ck('WebRTC finds the public address through STUN (a server-reflexive candidate arrives)',
                   any(k.startswith('srflx/') for k in (rg.get('stunKinds') or {})), (rg.get('stunKinds'), 'UDP to the Internet blocked, or the policy is not applied'))
                info('candidates with a STUN server (profile / untouched browser)', '%s / %s' % (rg.get('stunCandidates'), rn.get('stunCandidates')))
            else:
                info('STUN was not asked: run with --stun to check that the public address arrives', 'one request to Google\'s public STUN server')
        else:
            ck('WebRTC gathers ICE candidates when the untouched browser does (host candidates, no STUN server contacted)',
               isinstance(rg.get('candidates'), int) and isinstance(rn.get('candidates'), int) and (rg['candidates'] > 0) == (rn['candidates'] > 0), (rg, rn))
    if rtc_mode != 'Disabled':
        diff = {k: (cg.get(k), cn.get(k)) for k in cg if k in cn and cg[k] != cn[k]}
        ck('the page, its frames and its workers hold the same WebRTC names as the untouched browser', 'main' in cg and 'main' in cn and not diff,
           diff or 'this probe report carries no WebRTC name counts')
    info('ICE candidates gathered (profile, mode %s / untouched browser)' % rtc_mode, '%s (%s) / %s (%s)' % (rg.get('candidates'), rg.get('types'), rn.get('candidates'), rn.get('types')))
    if isinstance(rg.get('kinds'), dict) and rg.get('candidates'):
        info('kinds of the profile\'s candidates (no address is recorded)', ', '.join('%s:%d' % (k, v) for k, v in sorted(rg['kinds'].items())))
    about('traces')
    wg, wn = ghost.get('windowNames'), native.get('windowNames')
    if isinstance(wg, list) and isinstance(wn, list):
        added, missing = sorted(set(wg) - set(wn)), sorted(set(wn) - set(wg))
        if rtc_mode == 'Disabled':
            # exactly the untouched browser's WebRTC names are gone, nothing else
            family = sorted(n for n in wn if RTC_NAME.match(n))
            ck('window holds the same names as the untouched browser, minus its WebRTC family (mode Disabled)', not added and missing == family,
               'added: %s; missing besides the family: %s; family not removed: %s' % (added[:12], [n for n in missing if n not in family][:12], [n for n in family if n not in missing][:12]))
        else:
            ck('window holds the same names as the untouched browser (none added, none missing)', not added and not missing, 'added: %s; missing: %s' % (added[:12], missing[:12]))
    else:
        ck('window holds the same names as the untouched browser (none added, none missing)', False, (wg, wn))
    # ---- seams
    sg, sn = ghost.get('seams', {}), native.get('seams', {})
    # ---- notification permission and navigator's property list (bot.incolumitas.com, 2026-12-08; fix 23)
    if sg.get('notif') is not None and sn.get('notif') is not None:
        ck('the notifications permission answers exactly like the untouched browser\'s (real object, native getter, in turn)', sg['notif'] == sn['notif'], (sg['notif'], sn['notif']))
    if isinstance(sg.get('navNames'), list) and isinstance(sn.get('navNames'), list):
        extra = 'globalPrivacyControl'
        ck('navigator has the untouched browser\'s properties in the same order (plus %s, which the portable engine leaves out)' % extra,
           [n for n in sg['navNames'] if n != extra] == [n for n in sn['navNames'] if n != extra],
           sorted(set(sg['navNames']) ^ set(sn['navNames'])))
        if int(major) >= 158:
            ck('navigator.globalPrivacyControl is there and false, as in an ordinary Chrome', sg.get('gpc') is False, sg.get('gpc'))
            ck('no Sec-GPC header is sent', 'sec-gpc' not in echo, sorted(echo), of='browser')
    ck('navigator.userAgent getter prints [native code]', 'native code' in str(sg.get('nativeToStringNav')), sg.get('nativeToStringNav'))
    ck('webdriver descriptor equals the untouched browser\'s', sg.get('webdriverDesc') == sn.get('webdriverDesc'), (sg.get('webdriverDesc'), sn.get('webdriverDesc')))
    ck('error stacks show no extension frames', sg.get('stackHasExt') is False, sg.get('stackHasExt'))
    ck('a fresh frame (CreepJS\'s pristine toString) prints every replaced function as the untouched browser does', sg.get('freshFrame') == sn.get('freshFrame'), (sg.get('freshFrame'), sn.get('freshFrame')))
    ck('every plugin holds MimeType objects only, and the MIME types are the untouched browser\'s', sg.get('pluginValuesOk') is True and sg.get('mimeTypes') == sn.get('mimeTypes'), (sg.get('pluginValuesOk'), sg.get('mimeTypes'), sn.get('mimeTypes')))
    ck('performance timeline shows no extension files', sg.get('resEntriesExt') == 0, sg.get('resEntriesExt'))

    # ---- canvas: consistent inside; different from the real machine, or (a profile without noise) exactly like it
    about('canvas')
    noise = exp.get('noise', True)

    def own(what, mine, plain):
        name = what + (' is the profile\'s own, not this PC\'s' if noise else ' is this PC\'s own, untouched: this profile has no noise')
        ck(name, mine is not None and (mine != plain) == noise, (mine, plain))
    cg, cn = ghost.get('canvas', {}), native.get('canvas', {})
    ev, co = ghost.get('evasion', {}), ghost.get('coherence', {})
    ck('a solid fill reads back exactly', cg.get('solidBadPixels') == 0, cg.get('solidBadPixels'))
    ck('hard-edged colour blocks come back exact through toDataURL (Pixelscan\'s canvas noise test)', cg.get('colourBlocksBad') == 0 and cg.get('colourBlocksSame') is True, (cg.get('colourBlocksBad'), cg.get('colourBlocksSame')))
    own('the picture on a canvas', cg.get('mainHash'), cn.get('mainHash'))
    ck('reading a region equals reading the whole canvas', cg.get('roiDiffPixels') == 0, cg.get('roiDiffPixels'))
    ck('reading twice gives the same bytes', cg.get('repeatDiffBytes') == 0, cg.get('repeatDiffBytes'))
    ck('toDataURL matches getImageData', cg.get('dataUrlVsGetImageDataBytes') == 0, cg.get('dataUrlVsGetImageDataBytes'))
    ck('toBlob equals toDataURL', cg.get('blobEqualsDataUrl') is True, cg.get('blobEqualsDataUrl'))
    ck('an OffscreenCanvas draws the same picture', cg.get('offscreenVsMainBytes') == 0, cg.get('offscreenVsMainBytes'))
    ck('a canvas in the page shows the same picture as one outside it', ev.get('connectedEqualsDetached') is True, ev.get('connectedEqualsDetached'))
    own('the picture on a canvas in the page', ev.get('connectedHash'), native.get('evasion', {}).get('connectedHash'))
    ck('copying a canvas does not change it', ev.get('drawImageTaintEqualsDetached') is True, ev.get('drawImageTaintEqualsDetached'))
    ex, exn = (r.get('exact') if isinstance(r.get('exact'), dict) else {} for r in (ghost, native))

    def alike(what, mine, plain, *names):
        ways = [tuple(r.get(k) for k in (*names, 'strange')) for r in (mine, plain)]
        ck(what + ' at least as well as in the untouched browser', None not in ways[0] + ways[1] and all(a <= b for a, b in zip(*ways)),
           'bytes that differ, profile / untouched: ' + ', '.join('%s %s / %s' % row for row in zip((*names, 'not explained by rounding'), *ways)))

    if exn:                                        # wave 4; reports of an older probe do not have it
        ck('pixels a page knows stay exact (MapLibre\'s test of a tampered canvas)', (ex.get('known_page'), ex.get('known_offscreen')) == (0, 0), (ex.get('known_page'), ex.get('known_offscreen')))
        ck('an even area next to text keeps its exact colour', ex.get('evenArea') == 0, ex.get('evenArea'))
        for size, what in (('small', 'small canvas'), ('large', 'large canvas')):
            g, n = ex.get(size) or {}, exn.get(size) or {}
            own(f'{what}: the picture', g.get('hash'), n.get('hash'))
            ck(f'{what}: a copy, an ImageBitmap and a canvas called "captcha" show the same picture', g.get('hash') == g.get('copyHash') == g.get('bitmapHash') == g.get('namedHash') is not None, (g.get('hash'), g.get('copyHash'), g.get('bitmapHash'), g.get('namedHash')))
            # Graphics card and processor round half-transparent colours differently, and Chrome changes from one to the other while a page reads: that much the untouched
            # browser differs too.
            alike(f'{what}: parts, toDataURL and a picture written back and read again agree', g, n, 'parts', 'fromUrl', 'writtenBack')
            ck(f'{what}: the solid parts of letters keep their exact colour', g.get('wrongSolid') == n.get('wrongSolid'), (g.get('wrongSolid'), n.get('wrongSolid')))
            ck(f'{what}: half-transparent colours are rounded the way this PC does it', (g.get('levelsWithSeveralColours') or 0) <= (n.get('levelsWithSeveralColours') or 0) + 6, ('levels with several colours, profile / untouched', g.get('levelsWithSeveralColours'), n.get('levelsWithSeveralColours'), 'of', g.get('levels')))
        if exn.get('colours'):                       # wave 5, after round 3
            alike('a picture of many see-through colours: parts, toDataURL, the numbers in the files of toDataURL and toBlob, and the picture written back agree', ex.get('colours') or {}, exn['colours'],
                  'parts', 'fromUrl', 'urlFile', 'blobFile', 'writtenBack')
        ck('functions print [native code] in every error message too', isinstance(ghost.get('nativeText'), dict) and ghost.get('nativeText') == native.get('nativeText'), ghost.get('nativeText') if ghost.get('nativeText') != native.get('nativeText') else 'same as the untouched browser', of='traces')
        ck('a hidden frame, the connection, the keyboard and silence answer as in the untouched browser', ghost.get('madeUp') == native.get('madeUp'), (ghost.get('madeUp'), native.get('madeUp')), of='traces')
    sg, sn = ghost.get('canvasSizes') or {}, native.get('canvasSizes') or {}
    for size in ('240x60', '21x120', '300x60'):
        own(f'the picture on a {size} canvas (classic tests such as BrowserLeaks draw at these sizes)', sg.get(size), sn.get(size))
    sf, sfn = ghost.get('scriptlessFrame') or {}, native.get('scriptlessFrame') or {}
    own('a picture drawn in a <iframe sandbox="allow-same-origin"> (BrowserLeaks)', sf.get('canvasHash'), sfn.get('canvasHash'))
    ck('...and is the same picture the page itself gets for that drawing', sf.get('canvasHash') is not None and sf.get('canvasHash') == sf.get('mainCanvasHash'), (sf.get('canvasHash'), sf.get('mainCanvasHash')))
    ck('that frame reports the same GPU and core count as the page', sf.get('glRenderer') == sf.get('mainGlRenderer') and sf.get('cores') == sf.get('mainCores'), (sf.get('glRenderer'), sf.get('mainGlRenderer'), sf.get('cores'), sf.get('mainCores')), of='everywhere')
    cr, crn = ghost.get('canvasRules') or {}, native.get('canvasRules') or {}
    ck('canvas.toDataURL still prints [native code] (BrowserScan isCanvasNative)', cr.get('native') is True, cr.get('native'), of='traces')
    ck('getImageData equals the picture decoded from toDataURL and from toBlob, semi-transparent text edges included (BrowserScan isCIDCorrect)', cr.get('htmlGidVsUrl') == 0 and cr.get('htmlGidVsBlob') == 0, (cr.get('htmlGidVsUrl'), cr.get('htmlGidVsBlob')))
    ck('OffscreenCanvas: getImageData equals the picture convertToBlob encodes', cr.get('offGidVsBlob') == 0, cr.get('offGidVsBlob'))
    ck('toDataURL equals OffscreenCanvas.convertToBlob wherever the untouched browser has them equal (BrowserScan isOSCCorrect)', cr.get('osc') is True or crn.get('osc') is False, (cr.get('osc'), crn.get('osc')))
    info('canvas element vs OffscreenCanvas, same scene: pixels that differ (profile / untouched browser; the untouched browser may differ by GPU path)', '%s / %s' % (cr.get('htmlVsOffGid'), crn.get('htmlVsOffGid')))
    ck('an 8x8 block equals the same pixels of a whole read', co.get('block8VsWholeDiff') == 0, co.get('block8VsWholeDiff'))
    ck('WebGL readPixels equals toDataURL of the same canvas', co.get('glReadVsUrlDiffPixels') == 0, co.get('glReadVsUrlDiffPixels'))
    ck('WebGL readPixels twice gives the same bytes', co.get('glRepeatDiffBytes') == 0, co.get('glRepeatDiffBytes'))
    ck('a flat WebGL clear colour reads back exactly', cg.get('glSolidDistinct') == 1 and cg.get('glSolidSample') == cn.get('glSolidSample'), (cg.get('glSolidDistinct'), cg.get('glSolidSample')))
    gp, gpn = ({} if not isinstance(r.get('glPicture'), dict) else r['glPicture'] for r in (ghost, native))
    if gpn.get('hash'):                               # wave 5, round 6; not without WebGL 2
        own('a picture the graphics card calculates (WebGL 2)', gp.get('hash'), gpn['hash'])
        ck('it is the same picture when it is read into a buffer of the graphics card, whole and in part', gp.get('buffer') == [0, 0], (gp.get('buffer'), gpn.get('buffer')))
        alike('it is the same picture through toDataURL', gp, gpn, 'fromUrl')
    wk = ctx.get('worker') if isinstance(ctx.get('worker'), dict) else {}
    ck('a worker draws the same picture as the page', wk.get('canvasHash') == cg.get('mainHash'), (wk.get('canvasHash'), cg.get('mainHash')))
    ck('reads of 1x1 to 7x7 pixels equal the same pixels of a whole read', ev.get('tinyVsBigDiff') == 0, '%s of %s' % (ev.get('tinyVsBigDiff'), ev.get('tinyVsBigTotal')))
    ck('a part of a WebGL picture equals the same pixels of a whole read', co.get('glSubVsWholeDiffPixels') == 0, co.get('glSubVsWholeDiffPixels'))

    # ---- audio
    au = ghost.get('audio')
    if isinstance(au, dict):
        ck('audio: reading the same buffer repeatedly is stable', au.get('stableReads') is True, au)
        ck('audio: copyFromChannel equals getChannelData', au.get('copyVsGetDiff') == 0 and au.get('copyFirstThenGetDiff') == 0, au)
        nau = native['audio'] if isinstance(native.get('audio'), dict) else {}
        own('audio: a rendered sound', au.get('sum1'), nau.get('sum1'))
        ck('audio: the silent start of a rendered signal stays exactly zero, as in the untouched browser', au.get('zeroHead') == nau.get('zeroHead'), (au.get('zeroHead'), nau.get('zeroHead')))
        ck('audio: samples the page wrote itself read back exactly', au.get('trapDiff') == 0, au.get('trapDiff'))
    else:
        ck('audio probe ran', False, au)

    # ---- WebGL / WebGPU: claimed names, everything else real
    about('graphics')
    ck('WebGL unmasked vendor / renderer are the claimed GPU', (cg.get('glVendor'), cg.get('glRenderer')) == (exp['vendor'], exp['renderer']), (cg.get('glVendor'), cg.get('glRenderer')))
    for name in ('worker', 'worker_dataurl_module', 'shared'):
        c = ctx.get(name) if isinstance(ctx.get(name), dict) else {}
        ck('WebGL strings in "%s" equal the page\'s' % name, (c.get('glVendor'), c.get('glRenderer')) == (cg.get('glVendor'), cg.get('glRenderer')), (c.get('glVendor'), c.get('glRenderer')))
    for k in ('glMaxTex', 'glExt', 'glPrecision', 'glMaxVP', 'glLineW', 'glVersion'):
        ck('WebGL %s is the real GPU\'s (not faked)' % k, cg.get(k) == cn.get(k), (cg.get(k), cn.get(k)))
    gg, gn = ghost.get('gpu'), native.get('gpu')
    if isinstance(gn, dict) and isinstance(gg, dict):
        ck('WebGPU vendor / architecture are the claimed GPU\'s (Dawn table)', (gg.get('vendor'), gg.get('arch')) == (exp['webgpu_vendor'], exp['webgpu_arch']), (gg.get('vendor'), gg.get('arch')))
        ck('WebGPU device / description / limits are the real ones (empty in Chrome)', all(gg.get(k) == gn.get(k) for k in ('device', 'desc', 'maxTex2D', 'maxBuf', 'feats')), (gg, gn))
        if isinstance(wk, dict) and wk.get('gpuVendor') is not None:
            ck('WebGPU in a worker equals the page\'s', (wk.get('gpuVendor'), wk.get('gpuArch')) == (gg.get('vendor'), gg.get('arch')), (wk.get('gpuVendor'), wk.get('gpuArch')))
    else:
        info('WebGPU not available in this browser', (gn, gg))
    ck('WebGL and WebGPU name the same vendor', not isinstance(gg, dict) or exp['vendor'].lower().find(str(gg.get('vendor'))) >= 0, (exp['vendor'], gg))

    # ---- text, geometry, fonts: real, and the same everywhere
    about('canvas')
    ck('text metrics: no own accessor on TextMetrics', co.get('mtOwnWidth') is False, co.get('mtOwnWidth'))
    ck('text metrics: measureText width equals the untouched browser\'s', co.get('mtWidth') == (native.get('coherence') or {}).get('mtWidth'), (co.get('mtWidth'), (native.get('coherence') or {}).get('mtWidth')))
    ck('text metrics: width agrees with the bounding box exactly as in the untouched browser', co.get('mtBoxMinusWidth') == (native.get('coherence') or {}).get('mtBoxMinusWidth'), co.get('mtBoxMinusWidth'))
    ck('text metrics: a worker measures the same width as the page', wk.get('mtWidth') == co.get('mtWidth'), (wk.get('mtWidth'), co.get('mtWidth')))
    sb, sbn = ghost.get('scrollbar') or {}, native.get('scrollbar') or {}
    # at a fractional Windows scale (125 %) the untouched browser itself reads 15.2 through getBoundingClientRect: compare with it, and whole pixels among themselves
    ck('scrollbar width equals the real one, measured four ways', sb == sbn and len({round(v) for v in sb.values()}) == 1, (sb, sbn))
    about('hardware')
    geo = ghost.get('geom', {})
    # when the profile claims the real screen size the taskbar must be the real one too (screen.avail* come from the PC itself)
    gs, ns = str(geo.get('screen', '')).split('x'), str((native.get('geom') or {}).get('screen', '')).split('x')
    if len(gs) >= 4 and len(ns) >= 4 and gs[:2] == ns[:2]:
        if nm.get('uadPlatform') == 'Windows':
            ck('screen.availWidth / availHeight equal the untouched browser\'s', gs[2:4] == ns[2:4], (gs[:4], ns[:4]))
        else:
            info('screen.avail* (host is not Windows, the real taskbar is not comparable)', '%s vs untouched %s' % (gs[2:4], ns[2:4]))
    ck('media queries agree with the reported screen', all(geo.get(k) is True for k in ('mqDeviceW', 'mqDeviceH', 'mqRes')), {k: geo.get(k) for k in ('mqDeviceW', 'mqDeviceH', 'mqRes')})
    ck('devicePixelRatio equals the one media queries imply', abs(float(geo.get('dprFromMq') or 0) - float(geo.get('dpr') or 0)) < 0.01, (geo.get('dprFromMq'), geo.get('dpr')))
    # The mouse and the touch screen are this PC's own; nothing of it is changed.
    hands, own_hands = ({k: (r.get('geom') or {}).get(k) for k in ('mqHoverNone', 'mqPointerCoarse', 'mqAnyPointerFine', 'touchEvt')} for r in (ghost, native))
    ck('mouse and touch answer as in the untouched browser', hands == own_hands, (hands, own_hands))
    if own_hands['touchEvt']:
        info('this PC has a touch screen, and websites see that in every profile', own_hands)
    ck('fonts are the real machine\'s (identical to the untouched browser)', ghost.get('fonts') == native.get('fonts'), (ghost.get('fonts'), native.get('fonts')), of='canvas')
    info('codecs / DRM are the real browser\'s (not faked): h264, widevine', '%s | %s' % ((ghost.get('media') or {}).get('h264'), (ghost.get('media') or {}).get('widevine')))
    _voices(ghost.get('voices'), native.get('voices'), exp, ck, info)
    # ---- battery (fix 21): the browser's own BatteryManager, in a state that fits the claimed machine
    gb, nb = ghost.get('battery'), native.get('battery')
    if isinstance(gb, dict) and gb.get('present') and isinstance(nb, dict) and nb.get('present'):
        ck('navigator.getBattery() answers the browser\'s own BatteryManager (same shape as untouched: instanceof, no own keys, native getters)',
           (gb.get('inst'), gb.get('own'), gb.get('ctor'), gb.get('getter')) == (nb.get('inst'), nb.get('own'), nb.get('ctor'), nb.get('getter')), (gb, nb))
        ck('the battery state is one Chrome on Windows can print', _battery_state_ok(gb.get('vals')), gb.get('vals'))
        if _claims_a_desktop(exp):
            ck('a desktop-class GPU claim reports no battery (level 1, charging, 0, Infinity)', gb.get('vals') == [1, True, 0, 'Infinity'], gb.get('vals'))
        else:
            ck('a laptop-class GPU claim reports a battery state that fits its level', _battery_state_ok(gb.get('vals')), gb.get('vals'))
        info('battery: profile / untouched browser', '%s / %s' % (gb.get('vals'), nb.get('vals')))
    else:
        info('battery', 'not measured (getBattery is missing in one of the browsers): ghost %s, native %s' % (gb, nb))

    return out


def _voices(seen, plain, exp, ck, info):
    """The voices for reading aloud: this PC's own or the ones Windows has for the profile's language, then Chrome's network voices (voices.py)."""
    told = [isinstance(r, dict) and isinstance(r.get('list'), list) for r in (seen, plain)]
    if told != [True, True]:
        return ck('the voices for reading aloud can be read', False, seen, of='browser') if told[1] else info('the voices for reading aloud were not compared', '%s / %s' % (seen, plain), of='browser')
    offered, shown = exp.get('voices') or ([], None)
    names, own = [v[0] for v in seen['list']], [v[0] for v in plain['list']]
    network = [] if seen.get('online') is False else [name for name, _language_of_it in voices.GOOGLE]                # (Chrome leaves them out while the PC is offline)
    here = shown if shown is not None else own + [name for name, _language_of_it, is_network in offered if not is_network]
    ck('the voices for reading aloud are the ones of Windows, then Chrome\'s %d network voices' % len(network), names == here + network, (names[:6], len(names), here), of='browser')
    ck('the first of these voices is the default one, and no other', [v[3] for v in seen['list']] == [True] + [False] * (len(names) - 1), [v[0] for v in seen['list'] if v[3]], of='browser')
    ck('they are the browser\'s own objects, and a frame has the same list', bool(seen.get('real')) and bool(seen.get('frame')), (seen.get('real'), seen.get('frame')), of='traces')
    languages, known = exp.get('langs') or [''], exp.get('pc_voices')
    if here and names and voices.windows_voices(languages[0]):
        ck('the default voice speaks the profile\'s language', _language(seen['list'][0][1]) == _language(languages[0]), (seen['list'][0][:2], languages), of='place')
    if known and own:
        ck('GhostCore knows this PC\'s voices as the browser lists them', sorted(own) == sorted(name for name, _language_of_it in known) and own[0] == known[0][0], (own, known), of='hardware')


# What to do about a check that failed.  The first text that fits the name counts; everything else is a fault of GhostCore or of this version of the engine, and says so.
_ADVICE = (
    ('knows this PC\'s voices', 'GhostCore reads the voices from the registry of Windows. Were voices added or removed in the Windows settings a moment ago? Then check once more.'),
    ('your proxy answers', 'Test this proxy on the Proxies page. If it stays silent there too, ask its seller or give the profile another one. The other checks were done without it.'),
    ('time zone belongs to the place', 'Websites see a clock that does not fit the address. Test the proxy on the Proxies page and check once more.'),
    ('kill switch is in place', 'The first box on the Settings page says what is wrong with it and how to put it right.'),
    ('media device list', 'Was a microphone, a camera or a headset plugged in or out in the meantime? Then check once more.'),
    ('host snapshot', 'The picture GhostCore had of this PC was out of date and has been taken again. Stop the profile, start it again and check once more.'),
    ('loads as fast as', 'This PC may have been very busy. Close other programs and check once more.'),
    ('answers within 3 s', 'This PC may have been very busy. Close other programs and check once more.'),
    ('dates and numbers are written', 'The languages of this profile do not begin with the language of its dates. In the editor, "Network and location", switch "Match to the proxy automatically" off and type the languages you want.'),
)
_ADVICE_OF = {
    'proxy': 'Do not use this profile for anything that must not show your own address until this is solved. It is not one of your settings: copy the report and show it to whoever helps you with GhostCore.',
    'calls': 'A website may see more of this PC than it should. It is not one of your settings: copy the report and show it to whoever helps you with GhostCore.',
}


# What was seen once has happened: something that went around the proxy, or an address that was shown.  (Everything else has to be wrong in both looks, see profile_check.)
_ONCE_IS_ENOUGH = ('is not asked for the address of any website', 'gets no contact with a program', 'goes around the proxy', 'shows no address of this PC', 'never reaches the proxy', 'no raw local address')


def once_is_enough(finding):
    return any(part in finding.name for part in _ONCE_IS_ENOUGH)


def advice(finding):
    """One or two sentences for the person about a check that failed."""
    for part, text in _ADVICE:
        if part in finding.name:
            return text
    return _ADVICE_OF.get(finding.group, 'This is not one of your settings. GhostCore or this version of the browser engine does something here that websites can notice: '
                                         'copy the report and show it to whoever helps you with GhostCore.')


def summarize(results):
    fails = [r for r in results if r[0] == 'FAIL']
    return len([r for r in results if r[0] == 'PASS']), len(fails)
