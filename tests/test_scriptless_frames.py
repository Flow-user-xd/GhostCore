"""A page can draw in a frame the browser will not inject GhostCore's script into - and must still see the profile.

BrowserLeaks' canvas test draws in a hidden <iframe sandbox="allow-same-origin"> (iframe.contentDocument.createElement('canvas')).
Scripts are forbidden in that frame, so the script the browser injects into every frame never runs there, and for a long time that
test saw the machine's own canvas (the same signature in every profile and in an untouched browser) and its real GPU and core count.
The page's own copy of the script covers such a frame as soon as the page reaches it (iframe.contentWindow / contentDocument,
window.frames[i], a frame that navigated, a frame nested in another).  It used to do that by evaluating itself in the frame, which a page with a strict policy forbids:
there the frame showed this PC's own graphics card and core count.  Now nothing is evaluated.

The Playwright harness below injects the script into every frame over the debugging protocol, which would hide the very problem.
So it skips frames that forbid scripts, the way the browser's own content-script injection does, and the page-side hook has to do the
work.  Runs when Playwright and a Chromium are available; the source checks always run.
"""
import hashlib
import unittest

from tests.page_script import RENDERER as GL_RENDERER, launch, need_browser, page_script, profile, read

# What the browser does: inject everywhere except into a frame whose sandbox forbids scripts.
GUARD_HEAD = ("(function(){ try { var fe = window.frameElement; "
              "if (fe && fe.hasAttribute('sandbox') && !fe.sandbox.contains('allow-scripts')) return; } catch (e) {}\n")
GUARD_TAIL = "\n})();"

PAGE_JS = """async () => {
  const draw = (doc) => { const c = doc.createElement('canvas'); c.width = 220; c.height = 30; const x = c.getContext('2d');
    x.textBaseline = 'alphabetic'; x.font = "14px 'Arial'"; x.fillStyle = '#f60'; x.fillRect(125, 1, 62, 20);
    x.fillStyle = '#069'; x.fillText('BrowserLeaks,com <canvas> 1.0', 2, 15);
    x.fillStyle = 'rgba(102, 204, 0, 0.7)'; x.fillText('BrowserLeaks,com <canvas> 1.0', 4, 17); return c.toDataURL(); };
  const gpu = (doc) => { try { const g = doc.createElement('canvas').getContext('webgl'); return g.getParameter(g.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL); } catch (e) { return 'ERR ' + e.message; } };
  const mk = (a) => { const f = document.createElement('iframe'); for (const [k, v] of Object.entries(a)) f.setAttribute(k, v); return f; };
  const out = { main: draw(document), mainGpu: gpu(document), mainCores: navigator.hardwareConcurrency };

  const f1 = mk({ sandbox: 'allow-same-origin' }); document.body.appendChild(f1);       // exactly what BrowserLeaks does
  out.frame = draw(f1.contentDocument); out.frameGpu = gpu(f1.contentDocument); out.frameCores = f1.contentWindow.navigator.hardwareConcurrency;

  const f2 = mk({ sandbox: 'allow-same-origin' }); document.body.appendChild(f2); await Promise.resolve();
  out.viaFramesIndex = draw(window.frames[window.frames.length - 1].document);          // window.frames[i]

  const f3 = mk({ sandbox: 'allow-same-origin' }); f3.srcdoc = '<p>x</p>'; document.body.appendChild(f3);
  await new Promise(r => { f3.onload = r; setTimeout(r, 1500); }); out.srcdoc = draw(f3.contentDocument);

  const f4 = mk({ sandbox: 'allow-same-origin' }); document.body.appendChild(f4); draw(f4.contentDocument);
  f4.srcdoc = '<p>y</p>'; await new Promise(r => { f4.onload = r; setTimeout(r, 1500); }); out.secondRealm = draw(f4.contentDocument);

  const f5 = mk({}); document.body.appendChild(f5); const inner = f5.contentDocument.createElement('iframe');
  inner.setAttribute('sandbox', 'allow-same-origin'); f5.contentDocument.body.appendChild(inner); out.nested = draw(inner.contentDocument);

  const d = Object.getOwnPropertyDescriptor(HTMLIFrameElement.prototype, 'contentWindow');
  out.getter = [Function.prototype.toString.call(d.get), d.get.name, d.get.length];
  try { d.get.call({}); out.misuse = 'no error'; } catch (e) { out.misuse = e.constructor.name + ': ' + e.message; }
  const W = f1.contentWindow, fn = W.HTMLCanvasElement.prototype.toDataURL;
  out.belongs = [fn instanceof W.Function, Object.getPrototypeOf(fn) === W.Function.prototype, fn !== HTMLCanvasElement.prototype.toDataURL, W.Function.prototype.toString.call(fn), Function.prototype.toString.call(fn)];
  await new Promise(r => setTimeout(r, 50));
  out.reports = window.__policy || []; out.policyWorks = await (async () => { try { eval('1'); return false; } catch (e) { return true; } })();
  return out;
}"""
HASHED = ('main', 'frame', 'viaFramesIndex', 'srcdoc', 'secondRealm', 'nested')


POLICY = "default-src 'none'; script-src 'self'; img-src data:; style-src 'unsafe-inline'"
WATCH = "window.__policy = []; addEventListener('securitypolicyviolation', e => { window.__policy.push([e.violatedDirective, e.blockedURI, e.sourceFile].join(' ')); });\n"


def _run(playwright, cfg, policy=None):
    browser = launch(playwright)
    try:
        ctx = browser.new_context()
        if policy:
            ctx.add_init_script(WATCH)
            ctx.route('**/*', lambda route: route.fulfill(status=200, content_type='text/html', headers={'Content-Security-Policy': policy}, body='<!doctype html><title>t</title><body>'))
        if cfg is not None:
            ctx.add_init_script(GUARD_HEAD + page_script(cfg).replace('\n//# sourceURL=', '\n// ') + GUARD_TAIL)
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto('http://strict.test/' if policy else 'about:blank')
        out = page.evaluate(PAGE_JS)
        out['_errors'] = errors
        for k in HASHED:
            out[k] = hashlib.md5(out[k].encode()).hexdigest()
        return out
    finally:
        browser.close()


class ScriptlessFramesGetTheProfile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        more = dict(cpuCores=8, memoryGb=8, width=1920, height=1080)
        with need_browser()() as pw:
            cls.plain = _run(pw, None)
            cls.a = _run(pw, profile('frame-profile-A', **more))
            cls.b = _run(pw, profile('frame-profile-B', **more))
            cls.strict_plain = _run(pw, None, POLICY)
            cls.strict = _run(pw, profile('frame-profile-A', **more), POLICY)

    def test_a_strict_page_policy_changes_nothing_and_has_nothing_to_report(self):
        self.assertTrue(self.strict['policyWorks'], 'the policy of this test does not forbid eval')
        for key in (*HASHED, 'frameGpu', 'frameCores'):
            self.assertEqual(self.strict[key], self.a[key], key)
        self.assertEqual(self.strict['reports'], self.strict_plain['reports'], 'the site was told about the script')

    def test_the_functions_in_the_frame_belong_to_the_frame(self):
        self.assertEqual(self.a['belongs'], self.plain['belongs'])
        self.assertEqual(self.a['belongs'][:3], [True] * 3)

    def test_nothing_is_evaluated_in_a_frame(self):
        js = read('ghostcore_extension', 'inject.js')
        self.assertNotIn('.eval', js)
        self.assertNotIn('new Function', js)

    def test_no_page_errors(self):
        self.assertEqual(self.a['_errors'], [])
        self.assertEqual(self.b['_errors'], [])

    def test_every_way_into_such_a_frame_gets_the_pages_own_picture(self):
        for key in ('frame', 'viaFramesIndex', 'srcdoc', 'secondRealm', 'nested'):
            self.assertEqual(self.a[key], self.a['main'], key + ' (profile A) is not what the page itself draws')
            self.assertEqual(self.b[key], self.b['main'], key + ' (profile B) is not what the page itself draws')

    def test_the_picture_is_not_the_machines_own_and_differs_per_profile(self):
        self.assertNotEqual(self.a['frame'], self.plain['frame'])
        self.assertNotEqual(self.b['frame'], self.plain['frame'])
        self.assertNotEqual(self.a['frame'], self.b['frame'])

    def test_the_frame_shows_the_claimed_gpu_and_cores_not_the_real_ones(self):
        self.assertEqual(self.a['frameGpu'], self.a['mainGpu'])
        self.assertEqual(self.a['frameGpu'], GL_RENDERER)
        self.assertEqual(self.a['frameCores'], self.a['mainCores'])
        self.assertEqual(self.a['frameCores'], 8)
        self.assertNotEqual(self.a['frameGpu'], self.plain['frameGpu'])

    def test_the_hooked_getter_looks_native(self):
        self.assertEqual(self.a['getter'], self.plain['getter'])
        self.assertEqual(self.a['misuse'], self.plain['misuse'])


if __name__ == '__main__':
    unittest.main()
