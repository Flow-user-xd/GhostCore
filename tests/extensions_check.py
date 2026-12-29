"""The extension library in the dashboard: adding from the Web Store and from this PC, what an extension may do, giving it to profiles, newer versions, removing.  The real page and the real server.
Run: python tests/extensions_check.py [--chromium PATH] [--pictures FOLDER]        (needs Playwright and a Chromium)"""
import argparse
import base64
import os
import sys
import tempfile
import json

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
from playwright.sync_api import sync_playwright  # noqa: E402
import crx  # noqa: E402
import safekeeping_check as sc  # noqa: E402
import server_harness as h  # noqa: E402

expect, problems = sc.expect, sc.problems
EVIL = 'Helper <img src=x onerror="window.__evil=1">'
DOT = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')
STORE = {'name': 'Price helper', 'description': 'Compares prices while you shop.', 'version': '2.4.1', 'permissions': ['storage', 'tabs', 'cookies', 'proxy'], 'host_permissions': ['<all_urls>'], 'icons': {'48': 'i.png'}}
pictures = ''


def shot(p, name):
    if pictures:
        p.screenshot(path=os.path.join(pictures, name + '.png'))


def stored(s, pid):
    return next(p for p in s.call('GET', '/api/profiles')[1]['profiles'] if p['id'] == pid).get('customExtensions') or []


def adding(browser, s, shop, folder):
    print('Adding extensions')
    d = sc.Page(browser, s)
    p = d.page
    p.click('#btn-more-menu')
    p.click('#btn-extensions')
    expect('No extensions yet' in p.inner_text('.glass-panel >> nth=-1'), 'an empty library says so')
    p.fill('#gc-ext-where', 'https://example.com/x')
    p.press('#gc-ext-where', 'Enter')
    expect(d.toast('not a link to an extension'), 'a wrong link gets a sentence')
    expect(p.input_value('#gc-ext-where') == 'https://example.com/x', 'and stays in the field')
    p.fill('#gc-ext-where', f'https://chromewebstore.google.com/detail/price-helper/{crx.ID}')
    p.click('#gc-ext-look')
    p.wait_for_selector('.gc-ask .gc-rights')
    text = p.inner_text('.gc-ask')
    expect('Price helper' in text and '2.4.1' in text and 'From the Chrome Web Store' in text and 'Compares prices' in text, 'the window says what it is')
    expect(p.locator('.gc-ask .gc-rights li.serious').count() == 3 and 'kill switch' in text and 'whoever has them is logged in as you' in text, 'and what it may do, the serious things marked')
    expect(p.locator('.gc-ask input[name=inPlace]').count() == 0 and p.locator('.gc-ask img.gc-ext-icon').count() == 1, 'with its icon')
    shot(p, 'ext_question')
    p.click('#gc-ask-cancel')
    expect(s.call('GET', '/api/extensions')[1]['extensions'] == [], 'a no adds nothing')
    p.click('#gc-ext-look')
    p.wait_for_selector('.gc-ask .gc-rights')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: p.locator(f'[data-extension="{crx.ID}"]').count() == 1), 'a yes does')
    p.fill('#gc-ext-where', folder)
    p.click('#gc-ext-look')
    p.wait_for_selector('.gc-ask input[name=inPlace]')
    expect('asks for nothing special' in p.inner_text('.gc-ask') and EVIL in p.inner_text('.gc-ask') and not p.evaluate('window.__evil'), 'one that wants nothing is said to want nothing; its name stays text')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: p.locator('[data-extension]').count() == 2), 'a folder of this PC is copied into the library')
    p.click(f'[data-extension="{crx.ID}"] summary')
    shot(p, 'ext_window')
    d.ctx.close()


def giving(browser, s):
    print('Giving them to profiles')
    d = sc.Page(browser, s)
    p = d.page
    ref, tool = f'lib:{crx.ID}', next(f"lib:{e['id']}" for e in s.call('GET', '/api/extensions')[1]['extensions'] if e['id'] != crx.ID)
    p.click('#btn-more-menu')
    p.click('#btn-extensions')
    p.click(f'.btn-ext-profiles[data-id="{crx.ID}"]')
    p.check('.gc-ask input[value="p-1"]')
    p.check('.gc-ask input[value="p-2"]')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: stored(s, 'p-1') == [ref] and stored(s, 'p-2') == ['C:\\old', ref]) and stored(s, 'p-3') == [], 'the ticked profiles have it, what they had before stays')
    expect(d.until(lambda: 'Used by Alpha, Beta' in p.inner_text(f'[data-extension="{crx.ID}"]')), 'the window says who uses it')
    p.click('#close-extensions')
    for pid in ('p-1', 'p-3'):
        p.check(f'.profile-checkbox[data-id="{pid}"]')
    p.click('#bulk-extensions-btn')
    expect('1 of 2 have it' in p.inner_text('.gc-ask') and 'None of them has it' in p.inner_text('.gc-ask'), 'many at once: it says how many have which')
    shot(p, 'ext_bulk')
    p.select_option(f'.gc-ask select[name="{crx.ID}"]', 'out')
    p.select_option(f'.gc-ask select[name="{tool[4:]}"]', 'in')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: stored(s, 'p-1') == [tool] and stored(s, 'p-3') == [tool]) and stored(s, 'p-2') == ['C:\\old', ref], 'only the selected ones change')
    d.ctx.close()


def in_the_editor(browser, s, folder):
    print('In the editor and in a template')
    d = sc.Page(browser, s)
    p = d.page
    ref = f'lib:{crx.ID}'
    p.click('.btn-edit-prof[data-id="p-2"]')
    p.click('.gc-step-tab[data-step="extras"]')
    expect(p.is_checked(f'.gc-ext-use[data-ref="{ref}"]') and 'Can replace the proxy' in p.inner_text('#modal-custom-exts-list') and 'C:\\old' in p.inner_text('#modal-custom-exts-list'), 'ticks for the library, the old folder below it')
    shot(p, 'ext_editor')
    p.uncheck(f'.gc-ext-use[data-ref="{ref}"]')
    p.fill('#modal-new-ext-path', folder)
    p.click('#btn-add-custom-ext')
    p.wait_for_selector('.gc-ask input[name=inPlace]')
    p.check('.gc-ask input[name=inPlace]')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: folder in p.inner_text('#modal-custom-exts-list')) and len(s.call('GET', '/api/extensions')[1]['extensions']) == 2, 'a folder can also be used where it lies')
    p.click('#save-modal-btn')
    expect(d.until(lambda: stored(s, 'p-2') == ['C:\\old', folder]), f'saved as shown {stored(s, "p-2")}')
    p.wait_for_selector('#modal-custom-exts-list', state='detached')
    p.click('#btn-more-menu')
    p.click('#btn-templates')
    p.click('#btn-tpl-add')
    p.fill('.gc-ask input[name=name]', 'Shops')
    p.check(f'.gc-ask input[name=library][value="{ref}"]')
    p.fill('.gc-ask textarea[name=extensions]', 'D:\\own')
    shot(p, 'ext_template')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: [t['extensions'] for t in s.call('GET', '/api/templates')[1]['templates']] == [[ref, 'D:\\own']]), 'a template holds both kinds')
    p.wait_for_selector('.gc-ask', state='detached')
    p.click('.btn-tpl-change')
    expect(p.is_checked(f'.gc-ask input[name=library][value="{ref}"]') and p.input_value('.gc-ask textarea[name=extensions]') == 'D:\\own', 'and shows both again')
    p.click('#gc-ask-cancel')
    d.ctx.close()


def newer(browser, s, shop):
    print('Newer versions, and removing')
    d = sc.Page(browser, s)
    p = d.page
    p.click('#btn-more-menu')
    p.click('#btn-extensions')
    p.click('.btn-ext-newer')
    expect(d.toast('This is the newest version'), 'nothing newer')
    shop.has[crx.ID] = crx.signed(crx.archive({**STORE, 'version': '2.5'}, {'i.png': DOT}))
    p.click('.btn-ext-newer')
    expect(d.until(lambda: '2.5' in p.inner_text(f'[data-extension="{crx.ID}"] strong')) and p.locator('.gc-ask').count() == 0, 'one that wants no more than before is taken at once')
    shop.has[crx.ID] = crx.signed(crx.archive({**STORE, 'version': '2.6', 'permissions': STORE['permissions'] + ['history']}, {'i.png': DOT}))
    p.click('.btn-ext-newer')
    p.wait_for_selector('.gc-ask')
    expect('New in this version' in p.inner_text('.gc-ask') and 'browsing history' in p.inner_text('.gc-ask .gc-rights >> nth=0'), 'one that wants more is asked for')
    shot(p, 'ext_newer')
    p.click('#gc-ask-cancel')
    expect(d.until(lambda: p.locator('.btn-ext-newer:not([disabled])').count() == 1) and '2.5' in p.inner_text(f'[data-extension="{crx.ID}"] strong'), 'and a no leaves the old one')
    p.click(f'.btn-ext-remove[data-id="{crx.ID}"]')
    expect('1 template' in p.inner_text('.gc-ask'), 'removing says who loses it')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: p.locator(f'[data-extension="{crx.ID}"]').count() == 0) and s.call('GET', '/api/templates')[1]['templates'][0]['extensions'] == ['D:\\own'], 'and takes it out everywhere')
    one = next(x for x in s.call('GET', '/api/profiles')[1]['profiles'] if x['id'] == 'p-3')
    s.call('POST', '/api/profiles/update', {'upsert': [dict(one, customExtensions=[f'lib:{crx.ID}'])]})
    p.reload()
    p.wait_for_selector('.btn-row-menu')
    p.click('#btn-more-menu')
    p.click('#btn-extensions')
    expect('Not in the library of this PC' in p.inner_text('[data-lost]') and 'Gamma' in p.inner_text('[data-lost]'), 'an extension that came with a backup and is not here is named')
    p.click('.btn-ext-get')
    p.wait_for_selector('.gc-ask .gc-rights')
    p.click('#gc-ask-ok')
    expect(d.until(lambda: p.locator(f'[data-extension="{crx.ID}"]').count() == 1 and p.locator('[data-lost]').count() == 0), 'and can be fetched with one click')
    d.ctx.close()


def main():
    global pictures
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_TEST_CHROMIUM') or h.CHROMIUM)
    ap.add_argument('--pictures', default='')
    args = ap.parse_args()
    pictures = args.pictures
    shop = crx.Store()
    shop.has[crx.ID] = crx.signed(crx.archive(STORE, {'i.png': DOT}))
    folder = tempfile.mkdtemp(prefix='gc_my_ext_')
    with open(os.path.join(folder, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump({'manifest_version': 3, 'version': '1', 'name': EVIL}, f)
    profiles = [h.profile('p-1', 'Alpha'), h.profile('p-2', 'Beta', customExtensions=['C:\\old']), h.profile('p-3', 'Gamma')]
    with sync_playwright() as pw, h.Server(profiles, env={'GHOSTCORE_EXTENSION_STORE_URL': shop.url}) as s:
        browser = pw.chromium.launch(executable_path=args.chromium, args=['--no-sandbox'])
        for part in ((adding, shop, folder), (giving,), (in_the_editor, folder), (newer, shop)):
            part[0](browser, s, *part[1:])
        browser.close()
    print('problems:', len(problems), problems)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
