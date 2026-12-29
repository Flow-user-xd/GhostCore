"""The Proxies page: labels, groups, order, editing, a new address, and another proxy for a profile whose own does not work.  The real page and the real server.
Run: python tests/proxy_pool_check.py [--chromium PATH]        (needs Playwright and a Chromium)"""
import argparse
import http.server
import os
import sys
import threading

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
from playwright.sync_api import sync_playwright  # noqa: E402
import safekeeping_check as sc  # noqa: E402
import server_harness as h  # noqa: E402

expect, problems = sc.expect, sc.problems
EVIL = 'Phone <img src=x onerror="window.__evil=1">'


def pooled(n, code, place, latency, **more):
    return dict({'id': f'px-{n}', 'type': 'SOCKS5', 'ip': f'203.0.113.{n}', 'port': '1080', 'username': f'u{n}', 'password': f'pw-of-{n}', 'location': place, 'countryCode': code, 'country': place.split(', ')[-1],
                 'city': '', 'timezone': 'Europe/Berlin', 'exitIp': f'198.51.100.{n}', 'latency': latency}, **more)


POOL = [pooled(1, 'DE', 'Berlin, Germany', 300, label='Old home line', group='Homes'), pooled(2, 'FR', 'Paris, France', 90), pooled(3, 'DE', 'Munich, Germany', 120, label=EVIL, group='Phones'),
        pooled(4, 'DE', 'Hamburg, Germany', 60, group='Homes'), pooled(5, 'IN', 'Mumbai, India', 0)]


def of(n, **more):
    px = {k: v for k, v in POOL[n - 1].items() if k not in ('id', 'label', 'group')}
    return dict(px, enabled=True, **more)


def order(p):
    return [t.rsplit('.', 1)[1] for t in p.locator('.btn-test-px-row').evaluate_all('x => x.map(b => b.closest("tr").querySelector("strong[style*=mono]").textContent)')]


def the_list(browser, s):
    print('Labels, groups and order')
    d = sc.Page(browser, s)
    p = d.page
    p.click('.nav-btn[data-nav="proxies"]')
    expect(order(p) == ['1', '2', '3', '4', '5'], 'as they were added')
    p.select_option('#proxy-sort', 'speed')
    expect(order(p) == ['4', '2', '3', '1', '5'], f'the fastest first, the one nobody has tested last {order(p)}')
    p.select_option('#proxy-sort', 'place')
    expect(order(p) == ['2', '4', '3', '1', '5'], f'by country, and the fastest first in each {order(p)}')
    p.select_option('#proxy-sort', 'label')
    expect(order(p)[:2] == ['1', '3'], 'by label, those without one behind')
    p.click('.btn-show-px-group >> text=Homes')
    expect(sorted(order(p)) == ['1', '4'] and p.input_value('#proxy-group') == 'g:Homes', 'a click on a group shows it alone')
    p.reload()
    p.wait_for_selector('.btn-row-menu')
    p.click('.nav-btn[data-nav="proxies"]')
    expect(sorted(order(p)) == ['1', '4'] and p.input_value('#proxy-sort') == 'label', 'both choices are still there after a reload')
    p.select_option('#proxy-group', '')
    p.fill('#proxy-search-input', 'old home')
    expect(order(p) == ['1'], 'the search finds labels')
    p.fill('#proxy-search-input', '')
    expect(EVIL in p.inner_text('.gc-table') and not p.evaluate('window.__evil'), 'a label stays text')
    p.select_option('#proxy-sort', 'added')
    d.ctx.close()


def editing(browser, s):
    print('Editing a proxy')
    d = sc.Page(browser, s)
    p = d.page
    stored = lambda n: next(px for px in s.call('GET', '/api/proxies')[1]['proxies'] if px['id'] == f'px-{n}')
    p.route('**/api/proxy/test', lambda r: r.fulfill(json={'success': True, 'status': 'online', 'detectedType': 'SOCKS5', 'latency': 50, 'placeOf': 'unknown'}))
    p.click('.nav-btn[data-nav="proxies"]')
    p.click('.btn-edit-px[data-id="px-1"]')
    expect(p.get_attribute('.gc-ask input[name=password]', 'placeholder') == 'Saved, not shown' and 'pw-of' not in p.inner_html('.gc-ask'), 'the password is not in the window')
    expect('2 profiles that use it' in p.inner_text('.gc-ask') and 'Alpha' in p.inner_text('.gc-ask') and not p.is_visible('[data-only-https]'), 'it says which profiles use the proxy')
    p.fill('.gc-ask input[name=label]', 'New home line')
    p.fill('.gc-ask input[name=group]', 'phones')
    p.click('#gc-ask-ok')
    d.until(lambda: stored(1).get('label') == 'New home line')
    expect((stored(1)['group'], stored(1)['password'], stored(1)['location']) == ('Phones', 'pw-of-1', 'Berlin, Germany'), 'label and group are stored; the group is written as the one that exists; the password stays')
    p.click('.btn-edit-px[data-id="px-1"]')
    p.fill('.gc-ask input[name=port]', '99999')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: p.locator('.gc-ask').count() and 'not a usable address' in p.inner_text('.gc-ask-body')) and p.input_value('.gc-ask input[name=port]') == '99999', 'a wrong port is refused, and what was typed stays')
    p.fill('.gc-ask input[name=port]', '2080')
    p.fill('.gc-ask input[name=password]', 'renewed')
    p.select_option('.gc-ask select[name=type]', 'HTTPS')
    expect(p.is_visible('[data-only-https]'), '"Encrypted only" is offered for HTTPS')
    p.check('.gc-ask input[name=tlsOnly]')
    p.fill('.gc-ask input[name=rotateUrl]', 'seller.example/rotate')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: p.locator('.gc-ask').count() and 'whole web address' in p.inner_text('.gc-ask-body')), 'a link without http is refused')
    p.fill('.gc-ask input[name=rotateUrl]', f'http://127.0.0.1:{s.seller}/rotate?key=very-secret-key')
    p.click('#gc-ask-ok')
    expect(d.toast('2 profiles changed as well'), 'the profiles that use it are changed too')
    one = stored(1)
    expect((one['type'], one['port'], one['password'], one.get('tlsOnly'), 'location' in one and one['location']) == ('HTTPS', '2080', 'renewed', True, False), 'everything is stored; the place of the old address is forgotten')
    for pid in ('p-1', 'p-2'):
        px = d.stored(pid)['proxy']
        expect((px['type'], px['port'], px['password'], px.get('tlsOnly'), px.get('rotateUrl')) == ('HTTPS', '2080', 'renewed', True, None), f'{pid} has the new login')
    expect(d.stored('p-2')['proxy']['webrtc'] == 'Disabled' and d.stored('p-3')['proxy']['port'] == '1080', '... keeps its own choices, and the others stay as they are')
    p.click('.btn-edit-px[data-id="px-1"]')
    expect('very-secret-key' not in p.content() and p.get_attribute('.gc-ask input[name=rotateUrl]', 'placeholder') == 'Saved, not shown', 'the link is a secret as well')
    p.click('#gc-ask-cancel')
    # a new address
    p.click('.btn-rotate-px[data-id="px-1"]')
    expect(d.toast('Lookups are switched off') and s.asked == ['/rotate?key=very-secret-key'], '"New address" opens the link once')
    answers = [{'success': True, 'changed': True, 'before': '198.51.100.1', 'after': '198.51.100.77', 'location': 'Berlin, Germany', 'said': 'ok'}, {'success': True, 'changed': False, 'before': '198.51.100.77', 'after': '198.51.100.77', 'said': EVIL}]
    p.route('**/api/proxy/new-address', lambda r: r.fulfill(json=answers.pop(0)))
    d.clear_toasts()
    p.click('.btn-rotate-px[data-id="px-1"]')
    expect(d.toast('websites see 198.51.100.77 now (Berlin, Germany), before it was 198.51.100.1'), 'it says which address it is now')
    p.click('.nav-btn[data-nav="profiles"]')
    p.click('#btn-row-menu-p-1')
    p.click('#gc-row-menu .btn-rotate-of')
    expect(d.toast('after a minute it still comes out at 198.51.100.77') and not p.evaluate('window.__evil'), 'also from the menu of a profile; an old address is said, and what the seller answers stays text')
    p.click('.nav-btn[data-nav="proxies"]')
    p.click('.btn-edit-px[data-id="px-1"]')
    p.check('.gc-ask input[name=forget]')
    p.uncheck('.gc-ask input[name=profiles]')
    p.fill('.gc-ask input[name=username]', '')
    p.click('#gc-ask-ok')
    d.until(lambda: not stored(1).get('rotateUrl'))
    expect((stored(1).get('rotateUrl'), stored(1)['password'], d.stored('p-1')['proxy']['password']) == (None, '', 'renewed'), 'the link is forgotten; no user name, no password; the profiles stay as they are when that is wanted')
    # the editor of a profile keeps "Encrypted only"
    p.click('.nav-btn[data-nav="profiles"]')
    d.edit('p-1')
    expect(p.is_checked('#modal-tls-only') and p.is_visible('#modal-tls-row'), 'the editor of the profile shows it')
    d.save()
    expect(d.stored('p-1')['proxy'].get('tlsOnly') is True, '... and keeps it')
    d.edit('p-1')
    p.select_option('#modal-proxy-type', 'SOCKS5')
    expect(not p.is_visible('#modal-tls-row'), 'for another type it makes no sense')
    d.save()
    expect(d.stored('p-1')['proxy'].get('tlsOnly') is None, '... and goes')
    expect(not d.leaked(), 'no password reached the page')
    d.ctx.close()


def another_one(browser, s):
    print('Another proxy when one is down')
    d = sc.Page(browser, s)
    p = d.page
    news = {}

    def active(route):
        route.fulfill(json=dict(route.fetch().json(), **news))
    p.route('**/api/profiles/active', active)
    expect(p.locator('.btn-other-proxy').count() == 0, 'nothing is offered while everything works')
    news.update(activePids={'p-3': 'Active'}, notes={'p-3': ['Proxy problem: the proxy did not answer in time.']}, proxyTrouble=['p-3'])
    expect(d.until(lambda: p.locator('.btn-other-proxy').count() == 1), 'an open profile whose proxy fails offers another one')
    p.click('.btn-other-proxy')
    names = p.locator('.gc-ask-list label').all_inner_texts()
    expect(len(names) == 3 and '203.0.113.4' in names[0] and 'Munich' in names[1] and 'Paris' in names[2], f'the same country first, then by speed; not its own, and none that nobody has tested {names}')
    expect('comes out in Germany' in p.inner_text('.gc-ask') and 'closed and started again' in p.inner_text('.gc-ask'), 'it says what follows')
    p.click('#gc-ask-cancel')
    expect(d.stored('p-3')['proxy']['ip'] == '203.0.113.1', 'nothing changes without a yes')
    news.update(activePids={}, notes={}, proxyTrouble=[])
    d.until(lambda: p.locator('.btn-other-proxy').count() == 0)
    p.click('#btn-row-menu-p-3')
    p.click('#gc-row-menu .btn-other-proxy')
    p.click('.gc-ask-list label:has-text("Paris")')
    p.click('#gc-ask-ok')
    expect(d.toast('uses 203.0.113.2:1080 now') and (d.stored('p-3')['proxy']['ip'], d.stored('p-3')['proxy']['password'], d.stored('p-3')['proxy']['webrtc']) == ('203.0.113.2', 'pw-of-2', 'Chrome'), 'the chosen one is stored with its login; the profile keeps its own choices')
    d.ctx.close()


def saving_and_scripts(browser, s):
    print('What a profile leaves out, and tokens for scripts')
    d = sc.Page(browser, s)
    p = d.page
    d.edit('p-2', step=None)
    expect([p.is_checked(f'#modal-saver-{k}') for k in ('images', 'video', 'ads')] == [False] * 3, 'nothing is left out unless it is wanted')
    p.check('#modal-saver-images')
    p.check('#modal-saver-ads')
    d.save()
    expect(d.stored('p-2').get('saver') == {'images': True, 'ads': True} and d.until(lambda: 'Without pictures, advertising' in p.inner_text('.gc-table')), 'the choice is stored, and the list says so')
    p.click('#btn-row-menu-p-2')
    p.click('#gc-row-menu .btn-template-of')
    p.wait_for_selector('.gc-ask input[name=saver]')
    expect([x.input_value() for x in p.locator('.gc-ask input[name=saver]:checked').all()] == ['images', 'ads'], 'a template made of it has the same')
    p.uncheck('.gc-ask input[name=saver][value=ads]')
    p.click('#gc-ask-ok')
    d.until(lambda: s.call('GET', '/api/templates')[1]['templates'])
    expect(s.call('GET', '/api/templates')[1]['templates'][0]['saver'] == {'images': True}, '... and can be changed there')
    d.edit('p-2', step=None)
    p.uncheck('#modal-saver-images')
    p.uncheck('#modal-saver-ads')
    d.save()
    expect('saver' not in d.stored('p-2'), 'switched off again')
    p.click('.nav-btn[data-nav="settings"]')
    p.wait_for_selector('#btn-script-add:not([disabled])')
    p.click('#btn-script-add')
    p.fill('.gc-ask input[name=name]', EVIL)
    p.click('#gc-ask-ok')
    p.wait_for_selector('#gc-new-token')
    token = p.input_value('#gc-new-token')
    expect(token.startswith('gcs_') and s.call('GET', '/api/profiles', token=token)[0] == 200 and s.call('GET', '/api/proxies', token=token)[0] == 403, 'a token is made, shown once, and opens only what it may')
    p.click('#gc-ask-cancel')
    words = p.inner_text('#gc-scripts')
    expect(EVIL in words and 'See, start and stop profiles' in words and token not in p.content() and not p.evaluate('window.__evil'), 'the list says what it may, without the token itself')
    p.click('.btn-script-remove')
    p.click('#gc-ask-ok')
    expect(d.toast('opens nothing any more') and s.call('GET', '/api/profiles', token=token)[0] == 401, 'taken back: it opens nothing')
    d.ctx.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=h.CHROMIUM)
    args = ap.parse_args()
    asked = []

    class Seller(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(200)
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'ok')

        def log_message(self, *a):
            pass
    seller = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Seller)
    threading.Thread(target=seller.serve_forever, daemon=True).start()
    sc.WORDS.clear()
    sc.WORDS.update({f'px-{n}': f'pw-of-{n}' for n in range(1, 6)})
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chromium, headless=True, args=['--no-sandbox'])
        profiles = [h.profile('p-1', 'Alpha', of(1)), h.profile('p-2', 'Bravo', of(1, webrtc='Disabled')), h.profile('p-3', 'Charlie', of(1, port='1080', username='other', webrtc='Chrome'))]
        with h.Server(profiles=profiles, proxies=POOL, env={'NO_PROXY': '127.0.0.1', 'no_proxy': '127.0.0.1'}) as s:
            s.seller, s.asked = seller.server_address[1], asked
            for part in (the_list, editing, another_one, saving_and_scripts):
                part(browser, s)
        browser.close()
    print('problems:', len(problems), problems[:10])
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
