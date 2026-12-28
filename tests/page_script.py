"""What the browser tests of the page script share: which Chromium, the settings of a test profile, and the script in the form the extension runs it."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import stealth_engine as se  # noqa: E402

CHROMIUM = os.environ.get('GHOSTCORE_TEST_CHROMIUM', '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome')
ARGS = ['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']
VENDOR = 'Google Inc. (NVIDIA)'
RENDERER = 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Ti (0x00002803) Direct3D11 vs_5_0 ps_5_0, D3D11)'
ADDRESS = 'chrome-extension://aaaabbbbccccddddeeeeffffgggghhhh/inject.js'          # how the extension's script looks in an error stack


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read().replace('\r\n', '\n')


def config_of_file(ext):
    """The settings in an extension folder's config.js."""
    with open(os.path.join(ext, 'config.js'), encoding='utf-8') as f:
        text = f.read()
    return json.loads(text[text.index('const cfg = ') + len('const cfg = '):text.index(';\n  const name = ')])


def need_browser():
    """Playwright's starter; skips the test when Playwright or a Chromium is missing."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise unittest.SkipTest('Playwright is not installed')
    if not os.path.exists(CHROMIUM):
        raise unittest.SkipTest('no Chromium at %s (set GHOSTCORE_TEST_CHROMIUM)' % CHROMIUM)
    return sync_playwright


def profile(seed, **more):
    """The settings config.js would carry for a profile with this fingerprint seed (only what a test needs)."""
    return {'profileId': seed, 'seedKey': seed, 'webglVendor': VENDOR, 'webglRenderer': RENDERER, 'cdpWorkers': True,
            **se.compute_profile_fingerprint_seeds(seed), **more}


def page_script(cfg):
    """The page script with its settings, as one script.  Errors that it keeps to itself are collected in window.__report."""
    return ('window.__ghost_tmp_cfg__ = %s;\nwindow.__ghost_tmp_cfg__.report = window.__report = [];\n%s\n//# sourceURL=%s\n'
            % (json.dumps(cfg), se.page_script(with_devtools=cfg.get('cdpWorkers', True)), ADDRESS))


def worker_script(seed, **more):
    """The worker script as text to put in front of a blob worker (without DevTools)."""
    return se.build_worker_shim(8, VENDOR, RENDERER, 'Win32', canvas=se._canvas_seed_dict(seed), **more).replace('/*far*/', se.FAR)


def launch(playwright, *args, **more):
    return playwright.chromium.launch(executable_path=CHROMIUM, headless=True, args=ARGS + list(args), **more)


def page_of(browser, cfg=None, url='about:blank', before='', **context):
    """A page in a context of its own; cfg None: an untouched browser.  before: a script that makes the browser behave like another one, for both alike."""
    ctx = browser.new_context(**context)
    if before:
        ctx.add_init_script(before)
    if cfg is not None:
        ctx.add_init_script(page_script(cfg))
    page = ctx.new_page()
    page.goto(url)
    return page
