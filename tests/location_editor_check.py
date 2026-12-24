"""Real-browser check of "Location and language" in Edit profile (needs Playwright + a Chromium; not part of the unit-test run).  Fix 23.

Starts the real server from a throw-away copy and uses the editor like a person: which fields are open for typing, what is refused, what is stored,
what survives a clone and a proxy change in the list, and that the controls that did nothing are gone.

    python tests/location_editor_check.py [--chromium /path/to/chrome] [--shots FOLDER]
Exit code 0 = everything held."""
import argparse
import os
import shutil
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import profile_editor_check as pe  # noqa: E402  (its server / API helpers)
from webrtc_editor_check import make  # noqa: E402


def run(args):
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp(prefix='gc_loced_')
    proc, port = pe.start_server(tmp, pe.HOSTS['this-pc'])
    errors, alerts = [], []
    try:
        pe.api(port, 'POST', '/api/proxies/save', {'proxies': [{'id': 'px-a', 'type': 'SOCKS5', 'ip': '1.2.3.4', 'port': '1080'}, {'id': 'px-b', 'type': 'HTTP', 'ip': '5.6.7.8', 'port': '8080'}]})
        pe.api(port, 'POST', '/api/profiles/save', {'profiles': [make('direct', 'Disabled', False), make('proxied', 'Engine', True)]})
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
            page = browser.new_page(viewport={'width': 1500, 'height': 1000})
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('dialog', lambda d: (alerts.append(d.message), d.accept()))
            page.goto(f'http://127.0.0.1:{port}/?gc_token={pe.TOKEN}', wait_until='networkidle')
            page.wait_for_function('window.GC_HOST && window.GCRules')

            def stored(pid):
                return next(p for p in pe.stored_profiles(port) if p['id'] == pid)

            def edit(pid):
                page.locator(f'.btn-edit-prof[data-id="{pid}"]').click()
                page.click('.gc-step-tab[data-step="network"]')

            def fields():
                return page.evaluate("() => ['modal-lat','modal-lng','modal-languages'].map(i => !document.getElementById(i).disabled)")

            def save():
                page.click('#save-modal-btn')
                page.wait_for_timeout(500)

            def shot(name):
                if args.shots:
                    page.screenshot(path=os.path.join(args.shots, name + '.png'))

            edit('proxied')
            pe.check(page.locator('#modal-proxy-session').count() == 0, 'the Session Mode box is still there')
            pe.check('provider' in page.inner_text('#modal-session-note'), 'no note about sticky / rotating')
            pe.check('Use first working proxy' in page.inner_text('#btn-auto-match-proxy'), 'the first-proxy button still promises a match')
            pe.check(fields() == [False, False, False], f'box on + proxy: fields open {fields()}')
            shot('location_on')
            page.uncheck('#modal-auto-match-geo')
            pe.check(fields() == [True, True, True], f'box off: fields open {fields()}')
            pe.check('exactly what you type' in page.inner_text('#modal-geo-hint'), 'hint for the box off')
            # refused input: one coordinate only, out of range, not a language
            for lat, lng, langs, word in (('48.85', '', 'fr-FR', 'both'), ('95', '2', 'fr-FR', 'Latitude'), ('48', '190', 'fr-FR', 'Longitude'), ('48.85', '2.35', 'french language', 'language code')):
                page.fill('#modal-lat', lat)
                page.fill('#modal-lng', lng)
                page.fill('#modal-languages', langs)
                page.click('.gc-step-tab[data-step="start"]')
                save()
                pe.check(page.locator('#modal-geo-error').is_visible() and word in page.inner_text('#modal-geo-error'), f'{lat}/{lng}/{langs}: not refused with "{word}"')
            shot('location_error')
            page.fill('#modal-languages', 'fr-FR, fr')
            pe.check(not page.locator('#modal-geo-error').is_visible(), 'the message stays after typing')
            shot('location_off')
            save()
            p = stored('proxied')['proxy']
            pe.check((p.get('autoGeo'), p.get('lat'), p.get('lng'), p.get('acceptLanguage')) == (False, 48.85, 2.35, 'fr-FR,fr;q=0.9'), f'stored: {p}')
            pe.check('sessionMode' not in p, 'sessionMode is still stored')
            edit('proxied')
            pe.check(page.input_value('#modal-lat') == '48.85' and not page.is_checked('#modal-auto-match-geo') and fields() == [True] * 3, 'the editor does not reopen with the typed values')
            # 0 is a real coordinate
            page.fill('#modal-lat', '0')
            page.fill('#modal-lng', '0')
            save()
            pe.check((stored('proxied')['proxy']['lat'], stored('proxied')['proxy']['lng']) == (0, 0), 'zero coordinates were dropped')
            edit('proxied')
            pe.check((page.input_value('#modal-lat'), page.input_value('#modal-lng')) == ('0', '0'), 'zero coordinates are not shown')
            # clone from the editor keeps location and WebRTC
            page.select_option('#modal-proxy-webrtc', 'Disabled')
            page.click('#clone-modal-btn')
            page.wait_for_timeout(600)
            copies = [q for q in pe.stored_profiles(port) if '(Copy)' in q['name']]
            pe.check(len(copies) == 1 and copies[0]['proxy'].get('webrtc') == 'Disabled' and copies[0]['proxy'].get('autoGeo') is False and copies[0]['proxy'].get('lat') == 0, f'clone: {copies and copies[0]["proxy"]}')
            page.reload(wait_until='networkidle')
            page.wait_for_function('window.GC_HOST && window.GCRules')
            # another proxy in the list: WebRTC and typed location stay
            for pid, value in (('proxied', 'px-b'), ('direct', 'px-a')):
                page.select_option(f'.dash-proxy-select[data-id="{pid}"]', value)
                page.wait_for_timeout(500)
            a, b = stored('proxied')['proxy'], stored('direct')['proxy']
            pe.check(a['ip'] == '5.6.7.8' and a.get('autoGeo') is False and a.get('acceptLanguage') == 'fr-FR,fr;q=0.9', f'proxy change lost the typed location: {a}')
            pe.check(b['ip'] == '1.2.3.4' and b.get('webrtc') == 'Disabled', f'proxy change reset WebRTC: {b}')
            pe.check('Mumbai' not in str(a) + str(b), 'a proxy without a known place is still called Mumbai')
            page.select_option('.dash-proxy-select[data-id="direct"]', 'direct')
            page.wait_for_timeout(500)
            edit('direct')
            pe.check(fields() == [False, False, True], f'box on, no proxy: fields open {fields()}')
            page.fill('#modal-proxy-ip', '9.9.9.9')
            pe.check(fields() == [False, False, False], 'typing a proxy address does not close the languages')
            page.click('.gc-step-tab[data-step="extras"]')
            extras = page.inner_text('.gc-step[data-step="extras"]')
            pe.check('Spoofed' not in extras and 'not changed' in extras, 'the audio / webcam label is still wrong')
            shot('extras')
            browser.close()
        pe.check(not errors, f'page errors: {errors[:3]}')
    finally:
        proc.terminate()
        shutil.rmtree(tmp, ignore_errors=True)
    print('FAILED: %d' % len(pe.failures) if pe.failures else 'all held')
    return 1 if pe.failures else 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome'))
    ap.add_argument('--shots', default='')
    sys.exit(run(ap.parse_args()))
