"""Real-browser check of the WebRTC choice in the dashboard (needs Playwright + a Chromium; not part of the unit-test run).  Fix 14.

Starts the real server from a throw-away copy, opens the dashboard and checks, the way a person would use it:
  * the editor offers exactly "Engine default", "Public IP only" and "Disable WebRTC" (the old "Proxy IP (Spoofed)" is gone),
  * a profile saved before fix 14 ("Proxy IP", or no value at all) opens as "Engine default", a stored "Chrome" / "Disabled" opens as itself,
  * saving stores one of the three canonical values (an old "Proxy IP" becomes "Engine" on the next save, nothing else changes),
  * the command the dashboard shows under "Command line (CLI)" carries the switch the server uses for a normal start,
  * (fix 18) every row of the profile list carries a "WebRTC · <mode>" chip with the same words as the editor, no row shows a "#Chrome" tag,
    the search finds profiles by those words, and the chip follows a changed choice.

    python tests/webrtc_editor_check.py [--chromium /path/to/chrome]
Exit code 0 = everything held.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import profile_rules as pr  # noqa: E402
import profile_editor_check as pe  # noqa: E402  (its server / API helpers)

GPU = ('Google Inc. (NVIDIA)', 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002503) Direct3D11 vs_5_0 ps_5_0, D3D11)')
LABELS = {'Engine': 'Engine default', 'Chrome': 'Public IP only', 'Disabled': 'Disable WebRTC'}
failures = pe.failures


def make(pid, stored, proxy):
    p = {'id': pid, 'name': pid, 'os': 'Windows 11', 'browser': 'Chrome 158', 'tags': ['Randomized', 'Chrome'],
         'useragent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36',
         'resolution': {'width': 1920, 'height': 1080, 'dpr': 1},
         'hardware': {'cpuCores': 8, 'memoryGb': 16, 'webGlVendor': GPU[0], 'webGlRenderer': GPU[1], 'canvasNoise': 'Noise'},
         'proxy': {'enabled': bool(proxy), 'type': 'SOCKS5', 'ip': '1.2.3.4' if proxy else '', 'port': '1080' if proxy else ''}}
    if stored is not None:
        p['proxy']['webrtc'] = stored
    return p


def row_chips(page, pid):
    """the chips printed under the profile name in the list: [(text, data-webrtc, title)]"""
    return page.evaluate("""(pid) => { const b = document.querySelector('.btn-edit-prof[data-id="' + pid + '"]'); const tr = b && b.closest('tr'); if (!tr) return null;
        return Array.from(tr.querySelectorAll('.gc-chip')).map(c => [c.textContent.trim(), c.getAttribute('data-webrtc'), c.getAttribute('title')]); }""", pid)


def check_rows(page, cases, label):
    for pid, _stored, proxy, shown in cases:
        chips = row_chips(page, pid)
        pe.check(chips is not None, f'{label}: no row for {pid}')
        if chips is None:
            continue
        texts = [c[0] for c in chips]
        want = 'WebRTC · ' + LABELS[shown]
        pe.check(texts == ['#Randomized', want], f'{label}: {pid} chips {texts}, expected [\'#Randomized\', {want!r}]')
        pe.check(not [t for t in texts if t.lower() == '#chrome'], f'{label}: {pid} still shows a #Chrome tag')
        rtc = [c for c in chips if c[1]]
        pe.check(len(rtc) == 1 and rtc[0][1] == shown, f'{label}: {pid} data-webrtc {[c[1] for c in rtc]}, expected {shown}')
        title = (rtc[0][2] or '') if rtc else ''
        pe.check(title.startswith('WebRTC: ' + LABELS[shown] + '.'), f'{label}: {pid} hover text {title!r}')
        pe.check(('skip the proxy' in title) == bool(proxy), f'{label}: {pid} proxy note in hover text is {"skip the proxy" in title}, proxy={proxy}')


def shown_names(page):
    return sorted(page.evaluate("() => Array.from(document.querySelectorAll('.btn-edit-prof')).map(b => b.getAttribute('data-id'))"))


def run(args):
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp(prefix='gc_webrtc_')
    proc, port = pe.start_server(tmp, pe.HOSTS['this-pc'])
    base = f'http://127.0.0.1:{port}'
    errors = []
    try:
        cases = [('legacy', 'Proxy IP', False, 'Engine'), ('nothing', None, False, 'Engine'), ('chrome', 'Chrome', False, 'Chrome'),
                 ('off', 'Disabled', False, 'Disabled'), ('proxied-chrome', 'Chrome', True, 'Chrome'), ('proxied-engine', 'Engine', True, 'Engine')]
        pe.api(port, 'POST', '/api/profiles/save', {'profiles': [make(*c[:3]) for c in cases]})
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
            page = browser.new_page(viewport={'width': 1500, 'height': 1000})
            page.add_init_script("document.addEventListener('DOMContentLoaded', () => { const s = document.createElement('style'); s.textContent = 'html .gc-step[hidden] { display: flex !important; }'; document.head.appendChild(s); });")
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('dialog', lambda d: d.accept())
            page.goto(f'{base}/?gc_token={pe.TOKEN}', wait_until='networkidle')
            page.wait_for_function('window.GC_HOST && window.GCRules')

            # the list: one WebRTC chip per row, the words of the editor, no "#Chrome" tag
            check_rows(page, cases, 'list')
            page.screenshot(path=os.path.join(tempfile.gettempdir(), 'gc_webrtc_list.png'))
            names = [c[0] for c in cases]
            for query, want in [('webrtc', names), ('public ip', ['chrome', 'proxied-chrome']), ('disable webrtc', ['off']),
                                ('engine default', ['legacy', 'nothing', 'proxied-engine']), ('nomatch', [])]:
                page.fill('#search-input', query)
                page.wait_for_timeout(300)
                got = shown_names(page)
                pe.check(got == sorted(want), f'search {query!r}: shows {got}, expected {sorted(want)}')
            page.fill('#search-input', '')
            page.wait_for_timeout(300)
            pe.check(shown_names(page) == sorted(names), 'clearing the search did not bring every row back')

            for pid, stored, proxy, shown in cases:
                page.locator(f'.btn-edit-prof[data-id="{pid}"]').click()
                page.wait_for_selector('#modal-proxy-webrtc')
                got = page.evaluate("() => { const s = document.getElementById('modal-proxy-webrtc'); return { value: s.value, options: Array.from(s.options).map(o => [o.value, o.textContent.trim()]) }; }")
                pe.check(got['options'] == [[k, LABELS[k]] for k in ('Engine', 'Chrome', 'Disabled')], f'{pid}: options {got["options"]}')
                pe.check(got['value'] == shown, f'{pid}: stored {stored!r} opens as {got["value"]!r}, expected {shown!r}')
                page.click('#save-modal-btn')
                page.wait_for_timeout(600)
                saved = next(p for p in pe.stored_profiles(port) if p['id'] == pid)
                pe.check(saved['proxy'].get('webrtc') == shown, f'{pid}: saved as {saved["proxy"].get("webrtc")!r}, expected {shown!r}')
                pe.check(saved['proxy'].get('enabled') == proxy, f'{pid}: saving changed the proxy ({saved["proxy"]})')
                print(f'  {pid:15s} stored {str(stored):9s} -> opens as {got["value"]:8s} -> saved {saved["proxy"].get("webrtc")}')

            # changing the choice is stored
            page.locator('.btn-edit-prof[data-id="legacy"]').click()
            page.wait_for_selector('#modal-proxy-webrtc')
            page.select_option('#modal-proxy-webrtc', 'Chrome')
            page.click('#save-modal-btn')
            page.wait_for_timeout(600)
            pe.check(next(p for p in pe.stored_profiles(port) if p['id'] == 'legacy')['proxy']['webrtc'] == 'Chrome', 'a changed choice was not stored')
            page.reload(wait_until='networkidle')
            page.wait_for_function('window.GC_HOST && window.GCRules')
            # the list follows the changed choice (legacy was saved as Public IP only), the others are unchanged
            check_rows(page, [(c[0], c[1], c[2], 'Chrome' if c[0] == 'legacy' else c[3]) for c in cases], 'list after saving')

            # the CLI command
            for pid, _stored, proxy, shown in [(c[0], c[1], c[2], c[3]) for c in cases if c[0] != 'legacy'] + [('legacy', 'Chrome', False, 'Chrome')]:
                page.locator(f'#btn-row-menu-{pid}').click()
                page.locator('.btn-export-cli').first.click()
                page.wait_for_selector('#cli-cmd-textarea')
                cmd = page.evaluate("() => document.getElementById('cli-cmd-textarea').value")
                want = pr.webrtc_flag(shown, proxy)
                found = [w for w in cmd.split() if 'webrtc-ip-handling-policy' in w]
                pe.check(found == ([want] if want else []), f'{pid}: CLI command has {found}, expected {[want] if want else []}')
                pe.check('--force-webrtc' not in cmd, f'{pid}: the old switch is in the CLI command')
                pe.check([w for w in cmd.split() if w.startswith('--enable-features=')] == ['--enable-features=GlobalPrivacyControlApi'], f'{pid}: unexpected --enable-features switches in the CLI command')
                page.click('#close-cli-modal')
                page.wait_for_timeout(200)
            browser.close()
        pe.check(not errors, f'page errors: {errors[:3]}')
    finally:
        proc.terminate()
        shutil.rmtree(tmp, ignore_errors=True)
    print('FAILED: %d' % len(failures) if failures else 'all held')
    return 1 if failures else 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome'))
    sys.exit(run(ap.parse_args()))
