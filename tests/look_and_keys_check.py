"""The light and the dark look: can every text be read on what lies behind it, on every page and in every window?  And the keys, and Ctrl+K.  The real page and the real server.
Run: python tests/look_and_keys_check.py [--chromium PATH] [--pictures FOLDER]        (needs Playwright and a Chromium)"""
import argparse
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
from playwright.sync_api import sync_playwright  # noqa: E402
import safekeeping_check as sc  # noqa: E402
import server_harness as h  # noqa: E402

expect, problems = sc.expect, sc.problems

# Every text on the page with too little contrast to what lies behind it (WCAG AA: 4.5, 3 for large letters)
CONTRAST = r"""() => {
  const parse = c => { const m = /rgba?\(([^)]+)\)/.exec(c); if (!m) return [0, 0, 0, 0]; const p = m[1].split(/[,\/ ]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; };
  const over = (a, b) => { const o = a[3] + b[3] * (1 - a[3]); return o ? [0, 1, 2].map(i => (a[i] * a[3] + b[i] * b[3] * (1 - a[3])) / o).concat(o) : [0, 0, 0, 0]; };
  const light = c => { const f = c.slice(0, 3).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }); return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2]; };
  const base = parse(getComputedStyle(document.body).backgroundColor), out = [];
  const top = Array.from(document.querySelectorAll('.gc-ask-shade:not([hidden])')).pop() || (document.querySelector('#gc-popup > *') ? document.querySelector('#gc-popup') : document.body);
  const walk = document.createTreeWalker(top, NodeFilter.SHOW_TEXT);
  for (let n; (n = walk.nextNode());) {
    const e = n.parentElement, text = n.textContent.trim();
    if (!text || !e.offsetParent || /^(SCRIPT|STYLE|OPTION)$/.test(e.tagName) || e.closest('.gc-wordmark, svg, #rabbit-companion, [disabled], :disabled')) continue;
    const box = e.getBoundingClientRect(), style = getComputedStyle(e);
    if (!box.width || !box.height || style.visibility === 'hidden') continue;
    let behind = [0, 0, 0, 0], opacity = 1, picture = false;
    for (let x = e; x; x = x.parentElement) {
      const s = getComputedStyle(x);
      if (s.backgroundImage !== 'none') picture = true;
      behind = over(behind, parse(s.backgroundColor));
      opacity *= Number(s.opacity);
      if (behind[3] > 0.995) break;
    }
    if (picture) continue;
    behind = over(behind, base);
    const front = parse(style.color); front[3] *= opacity;
    const a = light(over(front, behind)), b = light(behind), ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    const px = parseFloat(style.fontSize), large = px >= 24 || (px >= 18.6 && Number(style.fontWeight) >= 700);
    if (ratio < (large ? 3 : 4.5)) out.push([ratio.toFixed(2), text.slice(0, 50), style.color, 'on rgb(' + behind.slice(0, 3).map(Math.round) + ')', e.tagName + '.' + e.className]);
  }
  return out.filter((x, i) => out.findIndex(y => y[2] === x[2] && y[3] === x[3]) === i);
}"""


def proxy(n, **more):
    return dict({'id': f'px-{n}', 'type': 'HTTPS', 'ip': f'203.0.113.{n}', 'port': '1080', 'username': 'u', 'password': 'p', 'location': 'Berlin, Germany', 'countryCode': 'DE', 'country': 'Germany', 'latency': 90, 'network': 'Example Host', 'networkKind': 'hosting'}, **more)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_TEST_CHROMIUM') or h.CHROMIUM)
    ap.add_argument('--pictures', default='')
    args = ap.parse_args()
    use = {k: v for k, v in proxy(1).items() if k not in ('id', 'latency')}
    profiles = [h.profile('p-1', 'Alpha shop', dict(use, enabled=True, webrtc='Chrome'), group='Shops', notes='a note'), h.profile('p-2', 'Beta', throwAway=True), h.profile('p-3', 'Gamma mail', group='Mails', saver={'images': True}), h.profile('p-4', 'Delta', automationPort=True), h.profile('p-5', 'Settings', notes='Launch', group='Proxies')]
    with sync_playwright() as pw, h.Server(profiles, [proxy(1, label='Home', group='Homes', rotateUrl='https://seller.example/x', tlsOnly=True), proxy(2, type='SOCKS5', networkKind='isp')], browser=True) as s:
        browser = pw.chromium.launch(executable_path=args.chromium, args=['--no-sandbox'])
        before = next(x for x in s.call('GET', '/api/profiles')[1]['profiles'] if x['id'] == 'p-1')
        d = sc.Page(browser, s)
        p = d.page
        # one of everything that has a colour of its own
        p.route('**/api/profiles/active', lambda r: r.fulfill(json={'activePids': {'p-3': 'Active', 'p-4': 'Port 9222'}, 'launching': [], 'notes': {'p-3': ['Something to know.']}, 'revision': 0,
                                                                    'errors': {'p-1': {'text': 'The proxy does not answer.', 'at': 4000000000}, 'p-2': {'text': 'Another country.', 'at': 4000000000, 'ask': 'country'}}}))
        d.until(lambda: p.locator('.badge-failed').count() > 0)
        still = lambda: p.add_style_tag(content='*, *::before, *::after { transition: none !important; animation: none !important; }')     # (gone after every load of the page)
        still()

        def shot(name):
            if args.pictures:
                p.screenshot(path=os.path.join(args.pictures, name + '.png'))

        def readable(name):
            for look in ('light', 'dark'):
                p.evaluate(f"window.GC_LOOK.set('{look}')")
                p.wait_for_timeout(120)
                bad = p.evaluate(CONTRAST)
                expect(not bad, f'{name}, {look}' + (': ' + json.dumps(bad[:6]) if bad else ''))
                shot(f'{look}_{name.replace(" ", "_")}')

        def close():
            p.keyboard.press('Escape')
            expect(d.until(lambda: not p.locator('.gc-ask-shade').count() and p.locator('#gc-popup > *').count() == 0, 2000), 'Esc closes it')
        print('Can everything be read?')
        readable('profiles')
        p.click('#btn-more-menu')
        readable('menu')
        p.keyboard.press('Escape')
        for pid in ('p-1', 'p-3'):
            p.check(f'.profile-checkbox[data-id="{pid}"]')
        readable('selection')
        p.click('.btn-edit-prof[data-id="p-1"]')
        for step in ('basics', 'hardware', 'network', 'extras'):
            tab = p.locator(f'.gc-step-tab[data-step="{step}"]')
            if tab.count():
                tab.click()
            readable(f'editor {step}')
        close()
        for name, open_ in (('cookies', lambda: (p.locator('.btn-row-menu').nth(1).click(), p.click('.btn-cookies-prof'))), ('summary', lambda: (p.locator('.btn-row-menu').nth(0).click(), p.locator('#gc-row-menu .gc-menu-item').nth(0).click())),
                            ('templates', lambda: (p.click('#btn-more-menu'), p.click('#btn-templates'))), ('extensions', lambda: (p.click('#btn-more-menu'), p.click('#btn-extensions'))), ('create many', lambda: p.click('#btn-bulk-create-modal')),
                            ('delete', lambda: p.click('#bulk-delete-btn')), ('find', lambda: p.keyboard.press('Control+k')), ('command line', lambda: (p.locator('.btn-row-menu').nth(0).click(), p.click('.btn-export-cli'))),
                            ('check', lambda: (p.locator('.btn-row-menu').nth(1).click(), p.click('#gc-row-menu .btn-check-prof'))), ('timetable', lambda: (p.click('#btn-more-menu'), p.click('#btn-timetable'))), ('engine', lambda: p.click('#btn-install-chromium-sidebar'))):
            open_()
            p.wait_for_timeout(400)
            readable(name)
            close()
        p.click('.nav-btn[data-nav="proxies"]')
        readable('proxies')
        p.click('.btn-edit-px >> nth=0')
        readable('edit a proxy')
        close()
        p.click('.nav-btn[data-nav="settings"]')
        p.wait_for_timeout(500)
        readable('settings')

        print('The choice')
        p.select_option('#set-look', 'dark')
        expect(p.evaluate('document.documentElement.dataset.theme') == 'dark', 'dark at once')
        p.reload()
        p.wait_for_selector('.btn-row-menu')
        expect(p.evaluate('document.documentElement.dataset.theme') == 'dark', 'and after a reload')
        p.click('.nav-btn[data-nav="settings"]')
        p.select_option('#set-look', 'system')
        p.emulate_media(color_scheme='light')
        expect(p.evaluate('document.documentElement.dataset.theme') == 'light', 'as the system is set: light')
        p.emulate_media(color_scheme='dark')
        expect(d.until(lambda: p.evaluate('document.documentElement.dataset.theme') == 'dark'), 'and dark, without a reload')
        p.select_option('#set-look', 'light')

        print('The language')
        with p.expect_navigation():
            p.select_option('#set-language', 'hi')
        p.wait_for_selector('#set-language')
        still()
        nav = lambda: [t.split('\n')[0].strip() for t in p.locator('.nav-btn').all_inner_texts()]
        expect(d.until(lambda: nav() == ['प्रोफ़ाइलें', 'प्रॉक्सी', 'सेटिंग']), f'Hindi, and still on the page of the settings: {nav()}')
        expect(p.evaluate('document.documentElement.lang') == 'hi' and p.input_value('#set-language') == 'hi', 'the page says so itself (a screen reader needs it)')
        expect(p.input_value('#set-look') == 'light' and p.locator('#set-look option').all_inner_texts() == ['हल्का', 'गहरा', 'जैसा Windows में है'], 'choices are translated, what they stand for is not')
        for name in ('settings', 'proxies', 'profiles'):
            p.click(f'.nav-btn[data-nav="{name}"]')
            p.wait_for_timeout(300)
            readable(f'hindi {name}')
        texts = p.locator('table').first.inner_text()
        expect(all(name in texts for name in ('Alpha shop', 'Gamma mail', 'Delta', 'Settings', 'Launch')), 'names stay as they were typed, also a profile called "Settings" with the note "Launch"')
        expect('खोलें' in texts and 'चल रही है' in texts and 'Not started' not in texts, 'and the rest is Hindi')
        left = p.evaluate("""() => { const out = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
          for (let n; (n = walk.nextNode());) { const t = n.nodeValue.trim(), e = n.parentElement; if (/^[A-Z][a-z]+( [a-z]+)*…?$/.test(t) && !e.closest('[translate="no"], .gc-wordmark, script, style, code, #rabbit-companion')) out.push(t); }
          return out; }""")
        expect(not left, f'no short English text is left on the page of the profiles {left[:8]}')
        p.click('#btn-more-menu')
        expect('टेम्पलेट…' in p.locator('#gc-more-menu, .gc-menu').first.inner_text(), 'the menu too')
        p.keyboard.press('Escape')
        p.keyboard.press('Control+k')
        p.keyboard.type('सेटिंग')
        expect(d.until(lambda: 'सेटिंग पर जाएँ' in p.locator('.gc-ask-shade').last.inner_text()), 'a command is found by its Hindi name')
        p.keyboard.press('Escape')
        p.click('.btn-edit-prof[data-id="p-1"]')
        expect(p.locator('#modal-os option').all_inner_texts()[0].startswith('Windows 11') and p.input_value('#modal-name') == 'Alpha shop', 'the editor opens')
        p.click('text=प्रोफ़ाइल सेव करें')
        expect(d.until(lambda: p.locator('#modal-name').count() == 0), 'and saves')
        after = next(x for x in s.call('GET', '/api/profiles')[1]['profiles'] if x['id'] == 'p-1')
        expect((after['name'], after['os'], after['group'], after['proxy']['type'], after['proxy']['webrtc']) == ('Alpha shop', before['os'], 'Shops', 'HTTPS', 'Chrome'), 'what is stored is what it was: no Hindi in it')
        p.click('.nav-btn[data-nav="settings"]')
        with p.expect_navigation():
            p.select_option('#set-language', 'en')
        p.wait_for_selector('#set-language')
        expect(d.until(lambda: nav() == ['Profiles', 'Proxies', 'Settings']) and p.evaluate('document.documentElement.lang') == 'en', 'and back')

        print('Keys')
        press = p.keyboard.press
        p.evaluate('document.activeElement.blur()')
        press('1')
        expect(d.until(lambda: p.locator('#search-input').count() == 1), '1: the profiles')
        press('/')
        expect(p.evaluate('document.activeElement.id') == 'search-input', '/: the search')
        p.keyboard.type('n2')
        expect(p.input_value('#search-input') == 'n2' and p.locator('#modal-name').count() == 0, 'what is typed there is typed, and does nothing else')
        p.fill('#search-input', '')
        p.evaluate('document.activeElement.blur()')
        press('a')
        expect(p.evaluate('window.__GHOSTCORE_STATE__.selectedProfileIds.length') == 5, 'A: all of them')
        press('Escape')
        expect(p.evaluate('window.__GHOSTCORE_STATE__.selectedProfileIds.length') == 0, 'Esc: none')
        press('n')
        expect(p.locator('#modal-name').count() == 1, 'N: the editor')
        press('Escape')
        d.until(lambda: p.locator('#modal-name').count() == 0)
        press('?')
        expect('New profile' in p.inner_text('.gc-keys'), '?: the list of keys')
        press('Escape')
        sent = []
        p.route('**/api/profiles/windows', lambda r: (sent.append(json.loads(r.request.post_data)), r.fulfill(json={'success': True, 'windows': 2})))
        p.route('**/api/system/screens', lambda r: r.fulfill(json={'possible': True, 'screens': [{'x': 0, 'y': 0, 'width': 1920, 'height': 1040, 'main': True}, {'x': 1920, 'y': 0, 'width': 2560, 'height': 1400, 'main': False}]}))
        d.until(lambda: p.locator('.btn-show-window').count() == 2)           # (after the reload it takes a moment until the page knows what is open)
        press('w')
        expect(d.until(lambda: p.locator('.gc-ask select[name=screen]').count() == 1), 'W: the window for it')
        shot('arrange')
        p.check('.gc-ask input[value=cascade]')
        p.select_option('.gc-ask select[name=screen]', '1')
        p.click('#gc-ask-ok')
        expect(d.until(lambda: sent == [{'ids': ['p-3', 'p-4'], 'how': 'cascade', 'screen': 1}]), f'W: arranging the open windows {sent}')
        p.click('.btn-show-window[data-id="p-3"]')
        expect(d.until(lambda: sent[-1] == {'ids': ['p-3'], 'how': 'front', 'screen': 0}), '"Show window"')

        print('Ctrl+K')
        launched = []
        p.route('**/api/profiles/launch', lambda r: (launched.append(json.loads(r.request.post_data)['id']), r.fulfill(json={'success': True})))
        press('Control+k')
        p.keyboard.type('gamma')
        expect(p.inner_text('#gc-find-list li >> nth=0').startswith('Gamma mail'), 'finds a profile')
        press('Enter')
        expect(d.until(lambda: sent[-1] == {'ids': ['p-3'], 'how': 'front', 'screen': 0} and len(sent) == 3) and p.locator('#gc-find').count() == 0, 'an open one is shown')
        press('Control+k')
        p.keyboard.type('shops alp')
        press('Enter')
        expect(d.until(lambda: launched == ['p-1']), 'a closed one is launched; words are found in the group as well')
        press('Control+k')
        p.keyboard.type('go sett')
        press('Enter')
        expect(d.until(lambda: p.locator('#set-look').count() == 1), 'a command')
        press('Control+k')
        press('ArrowDown')
        press('ArrowUp')
        press('ArrowUp')
        expect(p.get_attribute('#gc-find-list li >> nth=-1', 'aria-selected') == 'true', 'the arrows go round')
        press('Escape')
        p.uncheck('#set-keys')
        p.evaluate('document.activeElement.blur()')
        press('1')
        p.wait_for_timeout(200)
        expect(p.locator('#set-look').count() == 1, 'switched off, single letters do nothing')
        press('Control+k')
        expect(p.locator('#gc-find').count() == 1, 'Ctrl+K still does')
        press('Escape')
        browser.close()
    print('problems:', len(problems), problems)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
