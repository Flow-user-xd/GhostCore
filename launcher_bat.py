"""The .bat file that starts one profile without GhostCore."""
import os
import re

import firewall
import places
import profile_rules
import stealth_engine
from errors import ApiError
from proxy_bridge import is_local_address

app = None                     # server.py, what all parts share: it puts itself here when it is loaded


def _one_line(value):
    """Text for a command line: no line breaks, no quotes (nothing in a browser switch needs one)."""
    return re.sub(r'[\x00-\x1f\x7f"\u201c\u201d]', '', '' if value is None else str(value)).strip()


def _bat_safe(value, default=''):
    """Strip characters that cmd.exe would treat as syntax from text placed in a .bat file."""
    text = re.sub(r'[&|<>^%`!]', '', _one_line(value)).strip()
    return text or default


def _safe_start_url(value):
    url = _one_line(value)
    return url if re.match(r'^(https?://\S+|about:blank)$', url, re.I) else 'about:blank'


def build_launcher(prof):
    """How to start this profile without GhostCore: the .bat file, and the same line for the Command Prompt and PowerShell.
    One place makes all three, from cleaned values and the profile's real folder.  Returns a dict with 'notes': what is missing this way."""
    px_cfg = prof.get('proxy') or {}
    hardware, res = prof.get('hardware') or {}, prof.get('resolution') or {}
    user_data_dir = app.get_profile_user_data_dir(prof['id'])
    os.makedirs(user_data_dir, exist_ok=True)
    stealth_engine.remember_folder_owner(user_data_dir, prof['id'])
    has_proxy = bool(px_cfg.get('enabled'))
    if has_proxy and app.proxy_address_problem(px_cfg.get('ip'), px_cfg.get('port')):
        raise ApiError(400, app.proxy_address_problem(px_cfg.get('ip'), px_cfg.get('port')))
    px_locale = _one_line(px_cfg.get('locale') or prof.get('locale') or '')
    px_webrtc = profile_rules.webrtc_mode(px_cfg.get('webrtc'))
    px_tz = str(px_cfg.get('timezone') or '') if has_proxy else ''
    px_tz = px_tz if places._TZ_RE.match(px_tz) else ''
    useragent = _one_line(stealth_engine.sanitize_user_agent(str(prof.get('useragent') or '')))
    if prof['id'] in app.running_processes:
        ext_dir = os.path.join(user_data_dir, 'ghostcore_ext')          # in use right now: leave its files alone
    else:
        ext_dir = stealth_engine.prepare_profile_extension(
            profile_id=prof['id'], user_data_dir=user_data_dir,
            webgl_vendor=hardware.get('webGlVendor', 'Google Inc. (NVIDIA)'),
            webgl_renderer=hardware.get('webGlRenderer', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4090 (0x00002684) Direct3D11 vs_5_0 ps_5_0, D3D11)'),
            cpu_cores=hardware.get('cpuCores', 8), memory_gb=hardware.get('memoryGb', 16), beyond_pc=hardware.get('beyondPc') is True,
            timezone_id=px_tz, width=res.get('width', 1920), height=res.get('height', 1080), useragent=useragent,
            fingerprint_seed=prof.get('fingerprintSeed') or prof.get('canvasSeed') or prof['id'], locale=px_locale,
            accept_language=px_cfg.get('acceptLanguage') or prof.get('acceptLanguage') or '', webrtc=px_webrtc, cdp_workers=False, os_name=prof.get('os'), proxied=has_proxy, noise=hardware.get('canvasNoise') != 'Real')
    custom, notes = stealth_engine.usable_extensions(prof.get('customExtensions'), user_data_dir, renew=prof['id'] not in app.running_processes)

    args = [f'--user-data-dir={user_data_dir}']
    if prof.get('automationPort') is True:
        args += ['--remote-debugging-port=9222', f'--remote-allow-origins={stealth_engine.get_cdp_allowed_origins(9222)}']
    args += [f'--load-extension={",".join([ext_dir] + custom)}', '--extension-mime-request-handling=always-prompt-for-install', stealth_engine.ENGINE_FEATURES_ARG,
             '--enable-extensions', '--silent-debugger-extension-api', '--window-size=%d,%d' % stealth_engine.claimed_screen(int(res.get('width', 1920)), int(res.get('height', 1080))),
             f'--user-agent={useragent}', '--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--disable-breakpad']
    if re.match(r'^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$', px_locale):
        args.append(f'--lang={px_locale}')
    if has_proxy:
        kind = stealth_engine.bridge_type_of(f"{px_cfg.get('type') or 'socks5'}://").lower()
        ip = str(px_cfg['ip']).strip().strip('[]')
        address = f"{'[' + ip + ']' if ':' in ip else ip}:{str(px_cfg['port']).strip()}"
        args.append(f"--proxy-server={kind}://{address}")
        if is_local_address(ip) and re.match(r'^[0-9a-fA-F.:]+$', ip):
            args.append(f'--ip-address-space-overrides={address}=public')          # (see stealth_engine.bridge_switches)
        notes.append('Started this way, web pages can still make this PC look up a name (with the address of a WebRTC call server). GhostCore prevents that.')
        if px_cfg.get('username') or px_cfg.get('password'):
            notes.append('This proxy needs a login. Started this way the browser cannot log in to a SOCKS proxy at all, so no page will load. Start the profile from GhostCore instead.'
                         if kind.startswith('socks') else
                         'This proxy needs a login. Started this way the browser asks for the user name and password in a window.')
    else:
        args.append('--no-proxy-server')
    args += profile_rules.webrtc_args(px_webrtc, bool(has_proxy))
    args.append(_safe_start_url(prof.get('startUrl')))
    notes.append("Started this way, the browser's own time zone, language and location settings are not covered (GhostCore sets them while it runs); only the page protection is active.")

    chrome = app.CHROME_EXEC or os.path.join(app.BASE_DIR, 'browser_core', 'chrome.exe')
    if firewall.in_the_way(chrome) and not (has_proxy and re.match(r'(127\.[\d.]+|::1|localhost)$', ip, re.I)):     # without the bridge even a profile with a proxy has to leave this PC by itself
        try:
            chrome = app._direct_engine(chrome)
        except stealth_engine.LaunchError as e:
            raise ApiError(409, str(e)) from e
        if has_proxy:
            notes.append('The kill switch does not cover a profile that is started this way.')
    quoted = lambda a: f'"{a}"' if re.search(r'[\s&|<>^(),;!%\']', a) or not a else a
    for_bat = lambda a: quoted(a).replace('%', '%%')
    for_ps = lambda a: "'" + a.replace("'", "''") + "'"
    title = _bat_safe(prof.get('name'), 'profile')
    bat = ['@echo off', 'chcp 65001 >nul', f'title GhostCore - {title}', f'echo Starting GhostCore profile: {title}']
    if px_tz:
        bat.append(f'set "TZ={px_tz}"')
    bat.append(f'start "" "{chrome.replace("%", "%%")}" ' + ' '.join(map(for_bat, args)))
    return {"userDataDir": user_data_dir, "extensionDir": ext_dir, "chromePath": chrome, "notes": notes, "bat": '\r\n'.join(bat) + '\r\n',
            "cmd": f'"{chrome}" ' + ' '.join(map(quoted, args)), "powershell": '& ' + ' '.join(map(for_ps, [chrome] + args))}
