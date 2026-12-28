#!/usr/bin/env python3
"""
GhostCore Browser - Fingerprint Testing Suite
================================================
Opens one of your profiles (or a throw-away one) exactly the way the dashboard does - same launch code, same proxy connection, same
protection - and loads fingerprint testing sites in separate tabs.

Usage:
  python test_fingerprint.py                      # Interactive selector
  python test_fingerprint.py --all                # Open all testing sites
  python test_fingerprint.py --site browserscan   # Open a specific testing site
  python test_fingerprint.py --profile 1          # Select profile by index, ID or name
  python test_fingerprint.py --fresh              # Use a fresh throw-away profile
  python test_fingerprint.py --proxy socks5://user:password@host:port
"""

import argparse
import os
import sys
import time
import urllib.parse

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import cdp_client  # noqa: E402
import server  # noqa: E402  (the dashboard's own code; importing it starts nothing)
import stealth_engine  # noqa: E402

FINGERPRINT_SITES = [
    ('browserscan', 'BrowserScan', 'https://www.browserscan.net', 'Kernel authenticity, version detection, bot scoring & proxy/DNS leaks'),
    ('creepjs', 'CreepJS', 'https://abrahamjuliot.github.io/creepjs/', 'Deep JavaScript prototype tampering, toString disguise & worker leaks'),
    ('pixelscan', 'Pixelscan', 'https://pixelscan.net', 'Browser fingerprint consistency, hardware heuristics & bot detection'),
    ('sannysoft', 'Sannysoft Bot Test', 'https://bot.sannysoft.com/', 'CDP automation flags, navigator.webdriver & Chrome runtime integrity'),
    ('webgl', 'BrowserLeaks (WebGL)', 'https://browserleaks.com/webgl', 'WebGL unmasked vendor/renderer strings, shader precision & extensions'),
    ('canvas', 'BrowserLeaks (Canvas)', 'https://browserleaks.com/canvas', 'Canvas 2D rendering entropy, noise delta & CRC32 signature verification'),
    ('webrtc', 'BrowserLeaks (IP / WebRTC)', 'https://browserleaks.com/ip', 'STUN/TURN candidate leaks, local/public IP isolation & DNS inspection'),
    ('geo', 'BrowserLeaks (Location)', 'https://browserleaks.com/geo', 'The position a website gets when you allow it'),
    ('coveryourtracks', 'EFF Cover Your Tracks', 'https://coveryourtracks.eff.org/', 'Tracker blocking, canvas fingerprinting & overall browser uniqueness'),
    ('deviceinfo', 'DeviceInfo', 'https://www.deviceinfo.me/', 'Comprehensive inspection of hardware, screen, audio & navigator APIs'),
]
ALL_URLS = [url for _id, _name, url, _desc in FINGERPRINT_SITES]


def fresh_profile():
    """A throw-away profile this PC can honestly be, made by the same rules as the dashboard's starter profiles."""
    p = server._default_profiles(server._host(wait=15.0))[0]
    p.update(id=f"prof-test-{int(time.time())}", name='Fingerprint test')
    return p


def proxy_from_url(text):
    """'socks5://user:password@host:port' -> the proxy part of a profile."""
    parts = urllib.parse.urlsplit(text if '://' in text else 'http://' + text)
    return {'enabled': True, 'type': parts.scheme.upper(), 'ip': parts.hostname or '', 'port': str(parts.port or ''),
            'username': urllib.parse.unquote(parts.username or ''), 'password': urllib.parse.unquote(parts.password or '')}


def ask(prompt, count, default):
    choice = input(prompt).strip()
    return int(choice) if choice.isdigit() and 0 <= int(choice) <= count else default


def choose_profile(args, profiles):
    if args.fresh or not profiles:
        return fresh_profile()
    if args.profile:
        if args.profile.isdigit() and 1 <= int(args.profile) <= len(profiles):
            return profiles[int(args.profile) - 1]
        wanted = args.profile.lower()
        found = next((p for p in profiles if p.get('id') == args.profile), None) or next((p for p in profiles if wanted in str(p.get('name', '')).lower()), None)
        if not found:
            sys.exit(f'[!] There is no profile "{args.profile}".')
        return found
    print('\nProfiles:')
    for i, p in enumerate(profiles, 1):
        print(f"  [{i}] {p.get('name')} ({p.get('browser', 'Chrome')})")
    print(f'  [{len(profiles) + 1}] A fresh throw-away profile')
    n = ask(f'\nSelect a profile [1-{len(profiles) + 1}] (Default: 1): ', len(profiles) + 1, 1)
    return fresh_profile() if n == len(profiles) + 1 else profiles[max(n, 1) - 1]


def choose_sites(args):
    if args.all:
        return ALL_URLS
    if args.site:
        wanted = args.site.lower()
        found = [url for i, name, url, _d in FINGERPRINT_SITES if i == wanted or wanted in name.lower()]
        if not found:
            sys.exit(f'[!] Unknown site "{args.site}". Known: {", ".join(i for i, *_ in FINGERPRINT_SITES)}.')
        return found[:1]
    print('\nTesting sites:\n  [ 0] ALL (each in its own tab)')
    for n, (_i, name, _u, desc) in enumerate(FINGERPRINT_SITES, 1):
        print(f'  [{n:2}] {name.ljust(28)} - {desc}')
    n = ask(f'\nEnter site choice [0-{len(FINGERPRINT_SITES)}] (Default: 0 for ALL): ', len(FINGERPRINT_SITES), 0)
    return [FINGERPRINT_SITES[n - 1][2]] if n else ALL_URLS


def main():
    parser = argparse.ArgumentParser(description='GhostCore Browser Fingerprint Test Suite')
    parser.add_argument('--all', action='store_true', help='Open all fingerprint testing sites in tabs')
    parser.add_argument('--site', help='One site: ' + ', '.join(i for i, *_ in FINGERPRINT_SITES))
    parser.add_argument('--profile', help='Profile ID, name or 1-based index')
    parser.add_argument('--fresh', action='store_true', help='Use a fresh throw-away profile')
    parser.add_argument('--proxy', help='Use this proxy instead of the profile\'s, e.g. socks5://user:password@host:port')
    parser.add_argument('--anyway', action='store_true', help='Start it also where the dashboard would ask you first (another country, a missing kill switch)')
    args = parser.parse_args()

    server.log_to_file()
    if not server.get_chrome_executable():
        sys.exit('[!] No browser engine found. Run: python setup_portable_chromium.py --interactive')
    major_v, full_v = stealth_engine.get_installed_chromium_version()
    print('=' * 72 + '\n   GHOSTCORE BROWSER - FINGERPRINT TESTING SUITE\n' + '=' * 72)
    print(f'[*] Browser engine : {server.CHROME_EXEC}\n[*] Version        : Chrome {major_v} ({full_v})')

    profile = choose_profile(args, server.load_profiles())
    urls = choose_sites(args)
    if args.proxy:
        profile['proxy'] = dict(proxy_from_url(args.proxy), webrtc=(profile.get('proxy') or {}).get('webrtc'))
    server._repair_profiles([profile], server._host(wait=15.0))
    fine, problem = server.validate_launch_inputs(profile)
    if not fine:
        sys.exit(f'[!] {problem}')
    folder = server.stealth_engine.resolve_user_data_dir(server.PROFILES_BASE_DIR, profile['id'], profile.get('name'))
    if os.path.isdir(folder) and cdp_client.find_running_browser(folder):
        sys.exit('[!] This profile is open already. Stop it first (or use --fresh).')

    hw, res, px = profile.get('hardware') or {}, profile.get('resolution') or {}, profile.get('proxy') or {}
    print('\n' + '-' * 72)
    print(f"  Profile    : {profile.get('name')} ({profile['id']})\n  Screen     : {res.get('width')}x{res.get('height')}\n  Graphics   : {hw.get('webGlRenderer')}")
    print(f"  Hardware   : {hw.get('cpuCores')} threads, {hw.get('memoryGb')} GB\n  Proxy      : {px.get('type') + ' ' + str(px.get('ip')) + ':' + str(px.get('port')) if px.get('enabled') else 'none (direct connection)'}")
    print('-' * 72 + '\n[*] Starting the browser...\n')

    server.activity = server.activity_mod.Activity(None)        # a running GhostCore keeps its counters in activity.json: leave them alone
    try:
        info = server.open_profile(profile, url='about:blank', accept=frozenset(server.QUESTIONS) if args.anyway else frozenset())
    except server.AskFirst as e:
        sys.exit(f'[!] {e}\n    To start it all the same, add --anyway.')
    except stealth_engine.LaunchError as e:
        sys.exit(f'[!] {e}')
    where = server.way_to(info)
    server.running_processes[profile['id']] = info
    for note in info['notes']:
        print(f'[!] {note}')
    try:
        for url in urls:
            stealth_engine.open_tab(where, url)
        print(f'\n[+] {len(urls)} tab(s) opened. Keep this window open while you test; it ends when you close the browser (or press Ctrl+C).')
        while cdp_client.is_there(where):
            time.sleep(1)
    except KeyboardInterrupt:
        print('\n[*] Closing the browser...')
        server.stop_profile(profile['id'])
    except cdp_client.CdpError as e:
        print(f'[!] The browser could not be controlled: {e}')
    finally:
        server._forget_process(profile['id'])           # the proxy connection and the supervisor end with this window


if __name__ == '__main__':
    main()
