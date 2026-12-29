"""The timetable in the dashboard: a new entry, changing it, switching it off, deleting it with "Undo", and what a restored backup brings.  The real page and the real server.
Run: python tests/timetable_check.py [--chromium PATH] [--pictures FOLDER]        (needs Playwright and a Chromium)"""
import argparse
import json
import os
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
from playwright.sync_api import sync_playwright  # noqa: E402
import safekeeping_check as sc  # noqa: E402
import server_harness as h  # noqa: E402

expect, problems = sc.expect, sc.problems
EVIL = 'Morning <img src=x onerror="window.__evil=1">'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chromium', default=os.environ.get('GHOSTCORE_TEST_CHROMIUM') or h.CHROMIUM)
    ap.add_argument('--pictures', default='')
    args = ap.parse_args()
    with sync_playwright() as pw, h.Server([h.profile('p-1', 'Alpha', group='Shops'), h.profile('p-2', 'Beta', group='Shops'), h.profile('p-3', 'Gamma')]) as s:
        browser = pw.chromium.launch(executable_path=args.chromium, args=['--no-sandbox'])
        d = sc.Page(browser, s)
        p = d.page
        stored = lambda: s.call('GET', '/api/timetable')[1]['entries']

        def shot(name):
            if args.pictures:
                p.screenshot(path=os.path.join(args.pictures, name + '.png'))
        p.click('#btn-more-menu')
        p.click('#btn-timetable')
        p.wait_for_selector('#btn-time-add')
        expect('No entries yet' in p.inner_text('#gc-popup'), 'an empty timetable says so')
        p.click('#btn-time-add')
        p.click('#gc-ask-ok')
        expect(d.until(lambda: p.locator('.gc-ask-body .gc-ask-error').count() == 1) and 'at least one profile' in p.inner_text('.gc-ask-body .gc-ask-error'), 'without a profile it is not saved, and says why')
        p.fill('.gc-ask input[name=start]', '08:15')
        p.fill('.gc-ask input[name=stop]', '')
        p.fill('.gc-ask input[name=name]', EVIL)
        p.check('.gc-ask input[name=profiles][value="p-3"]')
        p.check('.gc-ask input[name=days][value="6"]')
        shot('time_entry')
        p.click('#gc-ask-ok')
        expect(d.until(lambda: len(stored()) == 1) and (stored()[0]['start'], stored()[0]['stop'], stored()[0]['days'], stored()[0]['profiles'], stored()[0]['name']) == ('08:15', '', [0, 1, 2, 3, 4, 6], ['p-3'], EVIL), 'what was typed after the no is saved')
        text = p.inner_text('[data-time]')
        expect('08:15' in text and 'Mon, Tue, Wed, Thu, Fri, Sun' in text and EVIL in text and 'Gamma' in text and 'Next: ' in text and not p.evaluate('window.__evil'), 'the list says all of it')
        p.click('.btn-time-change')
        p.select_option('.gc-ask select[name=which]', 'Shops')
        expect(not p.is_visible('.gc-ask [data-ticked]'), 'a group needs no ticks')
        p.uncheck('.gc-ask input[name=days][value="6"]')
        p.fill('.gc-ask input[name=stop]', '18:00')
        p.click('#gc-ask-ok')
        expect(d.until(lambda: stored()[0]['group'] == 'Shops' and 'Mon to Fri' in p.inner_text('[data-time]') and 'Alpha, Beta' in p.inner_text('[data-time]')), 'changed: a whole group, from Monday to Friday')
        shot('time_window')
        p.uncheck('.gc-time-on')
        expect(d.until(lambda: stored()[0]['on'] is False) and d.until(lambda: 'Switched off' in p.inner_text('[data-time]')), 'switched off')
        p.click('.btn-time-delete')
        expect(d.until(lambda: stored() == []), 'deleted')
        p.click('.gc-toast-do')
        expect(d.until(lambda: len(stored()) == 1) and stored()[0]['group'] == 'Shops', 'and back with "Undo"')
        p.click('#close-timetable')

        print('A backup')
        entry = dict(stored()[0], on=True)
        file = os.path.join(tempfile.mkdtemp(prefix='gc_time_'), 'b.json')
        with open(file, 'w', encoding='utf-8') as f:
            json.dump({'ghostcoreBackup': 2, 'profiles': [h.profile('p-9', 'Restored', customExtensions=['lib:' + 'a' * 32])], 'proxies': [], 'templates': [], 'timetable': [dict(entry, id='time-other', profiles=['p-9'], group='')]}, f)
        p.set_input_files('#btn-restore-profiles-file', file)
        p.click('#gc-restore-ok')
        expect(d.until(lambda: len(stored()) == 2) and [e['on'] for e in stored() if e['id'] == 'time-other'] == [False], 'its entries come back switched off')
        expect(d.toast('1 extension is not on this PC yet') and d.toast('1 entry of the timetable is there, switched off'), 'and it says so')
        browser.close()
    print('problems:', len(problems), problems)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
