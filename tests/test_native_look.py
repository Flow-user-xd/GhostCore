"""A page must not be able to tell a replaced function from the browser's own one.

The page script replaces about 40 functions and getters.  Instead of listing them, this test takes EVERY function and getter of every interface the script touches, does to each what
scanners do (CreepJS' "lies" and more: print it, construct it, extend it, call it on the wrong object, look at its keys, provoke errors and read their stacks), and compares all
answers with those of an untouched browser.  The page is a real http page once on a secure address and once on an ordinary one, where Chrome has fewer interfaces.
"""
import http.server
import json
import threading
import unittest

from tests.page_script import launch, need_browser, page_of, profile

LOOK = r"""async () => {
  const frame = document.createElement('iframe'); document.body.appendChild(frame);
  const pristine = frame.contentWindow.Function.prototype.toString, out = {};
  const interfaces = ['Navigator', 'NavigatorUAData', 'Screen', 'ScreenOrientation', 'HTMLCanvasElement', 'CanvasRenderingContext2D', 'OffscreenCanvas', 'OffscreenCanvasRenderingContext2D', 'WebGLRenderingContext',
    'WebGL2RenderingContext', 'AudioBuffer', 'AnalyserNode', 'BatteryManager', 'GPUAdapterInfo', 'HTMLIFrameElement', 'Function', 'ImageData', 'ImageBitmap', 'OfflineAudioContext', 'Document', 'Performance', 'NetworkInformation', 'Date', 'URL', 'Element', 'Error', 'Promise', 'WeakMap', 'Reflect'];
  const place = text => String(text).replace(/blob:[^\s)]+|https?:\/\/[^\s)]+/g, 'PAGE');
  const error = f => { try { const v = f(); return ['no error', typeof v]; } catch (e) { const d = Object.getOwnPropertyDescriptor(e, 'stack'); return [e.name, e.message, place(e.stack), e.constructor === window[e.name] || e instanceof DOMException, d ? Object.keys(d).join() : 'none']; } };
  const shape = d => d && Object.keys(d).map(k => k + ':' + (typeof d[k] === 'function' ? 'function' : String(d[k]))).join();
  const look = (fn, owner, key) => {
    const r = { type: typeof fn, text: fn.toString(), textFromFrame: pristine.call(fn), textOfToString: pristine.call(fn.toString), name: shape(Object.getOwnPropertyDescriptor(fn, 'name')), length: shape(Object.getOwnPropertyDescriptor(fn, 'length')),
      keys: Reflect.ownKeys(fn).map(String).join(), hasPrototype: 'prototype' in fn, proto: Object.getPrototypeOf(fn) === Function.prototype, instance: fn instanceof Function, extensible: Object.isExtensible(fn), tag: Object.prototype.toString.call(fn) };
    r.construct = error(() => new fn()); r.asNewTarget = error(() => Reflect.construct(String, [], fn)); r.extend = error(() => { class X extends fn {} return X; }); r.instanceofIt = error(() => ({}) instanceof fn);
    r.caller = error(() => fn.caller); r.arguments = error(() => fn.arguments); r.create = error(() => Object.create(fn).toString()); r.jsonOf = JSON.stringify(fn) === undefined;
    r.cycle = error(() => { const before = Object.getPrototypeOf(fn); try { Object.setPrototypeOf(fn, Object.create(fn)); } finally { Object.setPrototypeOf(fn, before); } });
    r.deep = error(() => { let o = fn; for (let i = 0; i < 50; i++) o = Object.create(o); return o.toString(); });
    if (key !== 'constructor' && !['then', 'catch', 'finally', 'write', 'writeln', 'open', 'close', 'clear'].includes(key)) for (const [n, self] of [['undefined', undefined], ['null', null], ['object', {}], ['number', 7], ['string', 'x'], ['function', function f() {}], ['empty', Object.create(owner)], ['prototype', owner]]) {
      let v; r['on ' + n] = error(() => { v = fn.call(self); return v; }); if (v && typeof v.then === 'function') out.waiting = (out.waiting || []).concat([[owner, key, n, v]]);
    }
    return r;
  };
  for (const name of interfaces) {
    const C = window[name]; if (!C) { out[name] = 'missing'; continue; }
    const P = C.prototype || C; out[name + ' order'] = Reflect.ownKeys(P).map(String).join();
    for (const key of Object.getOwnPropertyNames(P)) {
      const d = Object.getOwnPropertyDescriptor(P, key), at = name + '.' + key; out[at + ' descriptor'] = shape(d);
      if (typeof d.value === 'function') out[at] = look(d.value, P, key);
      if (d.get) out['get ' + at] = look(d.get, P, key);
    }
  }
  out['window.createImageBitmap'] = look(window.createImageBitmap, window, 'createImageBitmap');
  // functions that answer with a promise: their errors come later
  const late = out.waiting || []; delete out.waiting;
  for (const [owner, key, n, v] of late) { try { await Promise.race([v, new Promise((ok, no) => setTimeout(() => no(new Error('still waiting')), 1500))]); out['later ' + key + ' on ' + n] = 'fine'; } catch (e) { out['later ' + key + ' on ' + n] = [e.name, e.message, place(e.stack)]; } }
  // ordinary mistakes of a page
  const c = document.createElement('canvas'), x = c.getContext('2d');
  for (const [n, f] of Object.entries({ 'getImageData()': () => x.getImageData(), 'getImageData(0,0,0,0)': () => x.getImageData(0, 0, 0, 0), 'getImageData(NaN)': () => x.getImageData(NaN, 0, 1, 1), 'getImageData(1n)': () => x.getImageData(1n, 0, 1, 1), 'getImageData(symbol)': () => x.getImageData(Symbol('s'), 0, 1, 1),
    'getImageData(throws)': () => x.getImageData({ valueOf() { throw new RangeError('mine'); } }, 0, 1, 1), 'drawImage()': () => x.drawImage(), 'drawImage({})': () => x.drawImage({}, 0, 0), 'fillText()': () => x.fillText(), 'toBlob()': () => c.toBlob(), 'toBlob(1)': () => c.toBlob(1), 'getContext()': () => c.getContext(), 'fill(7)': () => x.fill(7) })) out['mistake ' + n] = error(f);
  for (const [n, f] of Object.entries({ 'createImageBitmap()': () => createImageBitmap(), 'createImageBitmap({})': () => createImageBitmap({}), 'createImageBitmap(empty canvas)': () => createImageBitmap(Object.assign(document.createElement('canvas'), { width: 0 })), 'convertToBlob(type)': () => new OffscreenCanvas(0, 0).convertToBlob() })) { try { await f(); out['mistake ' + n] = 'fine'; } catch (e) { out['mistake ' + n] = [e.name, e.message, place(e.stack)]; } }
  // a page that watches the language itself: none of the script's work may pass by
  const watched = [], spy = (o, k) => { const f = o[k]; o[k] = function (...a) { watched.push(k); return f.apply(this, a); }; return () => { o[k] = f; }; };
  const undo = [spy(WeakMap.prototype, 'get'), spy(WeakMap.prototype, 'has'), spy(WeakMap.prototype, 'set'), spy(WeakSet.prototype, 'has'), spy(WeakSet.prototype, 'add'), spy(Set.prototype, 'has'), spy(Reflect, 'apply'), spy(Math, 'imul'), spy(Object, 'defineProperty'), spy(Object, 'getOwnPropertyDescriptor'), spy(String.prototype, 'includes'), spy(String.prototype, 'split'), spy(String.prototype, 'toLowerCase'),
    spy(document, 'createElement'), spy(Document.prototype, 'createElementNS'), spy(OffscreenCanvas.prototype, 'getContext'), spy(CanvasRenderingContext2D.prototype, 'putImageData'), spy(OffscreenCanvasRenderingContext2D.prototype, 'putImageData')];
  c.width = 120; x.font = '16px Arial'; x.fillText('watch', 3, 20); x.getImageData(0, 0, 120, 30); x.getImageData(5, 5, 9, 9); c.toDataURL(); fn: { String(x.fillText); try { x.getImageData(0, 0, 0, 0); } catch (e) {} }
  const seen = watched.slice(); undo.forEach(f => f()); out['what a watching page sees'] = seen.join();
  out['names on window'] = Object.getOwnPropertyNames(window).filter(k => k !== '__report').sort().join();
  frame.remove(); out.report = window.__report || [];
  return JSON.stringify(out);
}"""

SITUATIONS = r"""async () => {
  const out = {};
  const frame = html => { const f = document.createElement('iframe'); Object.assign(f, html); document.body.appendChild(f); return f; };
  const hidden = document.createElement('iframe'); hidden.style.display = 'none'; document.body.appendChild(hidden);
  try { out.hiddenFrame = [hidden.contentWindow.innerWidth, hidden.contentWindow.innerHeight, hidden.contentWindow.outerWidth === outerWidth]; } catch (e) { out.hiddenFrame = String(e); }
  out.connection = navigator.connection ? [Object.getOwnPropertyNames(navigator.connection).length, Object.prototype.toString.call(navigator.connection), navigator.connection instanceof EventTarget] : 'none';
  out.keyboard = navigator.keyboard ? await navigator.keyboard.getLayoutMap().then(m => Object.prototype.toString.call(m), e => e.name) : 'none';
  out.hiddenGetter = Object.prototype.hasOwnProperty.call(document, 'hidden') || Object.prototype.hasOwnProperty.call(document, 'visibilityState') || Object.prototype.hasOwnProperty.call(document, 'hasFocus');
  await new Promise(ok => { const s = document.createElement('script'); s.src = '/js/config.js'; s.onload = s.onerror = ok; document.head.appendChild(s); });
  await new Promise(ok => { const s = document.createElement('script'); s.src = '/js/inject.js'; s.onload = s.onerror = ok; document.head.appendChild(s); });
  out.ownFilesInTheList = performance.getEntriesByType('resource').map(e => new URL(e.name).pathname).filter(p => p.startsWith('/js/')).join();
  out.ownFileInAStack = window.siteCheck ? window.siteCheck() : 'no script';
  const a = new OfflineAudioContext(1, 4096, 44100), an = a.createAnalyser(), b = new Uint8Array(1024); an.getByteTimeDomainData(b); out.silence = new Set(b).size;
  out.secure = isSecureContext; out.interfaces = ['BatteryManager', 'NavigatorUAData', 'GPUAdapterInfo'].filter(n => n in window).join(); out.memory = 'deviceMemory' in navigator;
  out.plugins = [navigator.plugins.length, navigator.mimeTypes.length, Array.from(navigator.plugins).map(p => p.name).join(), Object.values(navigator.plugins[0] || {}).every(v => v instanceof MimeType)];
  out.point = (() => { const x = document.createElement('canvas').getContext('2d'); x.rect(10, 10, 20, 20); return [x.isPointInPath(10, 10), x.isPointInPath(30, 30), x.isPointInPath(9.99999, 10), x.isPointInStroke(10, 10)]; })();
  return out;
}"""

SITE_SCRIPT = b"window.siteCheck = function () { try { document.createElement('canvas').getContext('2d').getImageData(0, 0, 0, 0); } catch (e) { return e.stack.split('\\n').filter(l => /\\/js\\/(config|inject)\\.js/.test(l)).length; } };"


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body, kind = (SITE_SCRIPT, 'text/javascript') if self.path.startswith('/js/') else (b'<!doctype html><title>t</title><body><p>text', 'text/html')
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class LooksLikeTheBrowsersOwn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sync_playwright = need_browser()
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]
        settings = profile('look-A', cpuCores=6, memoryGb=4, width=1600, height=900, availInsetH=48, machineClass='laptop', webgpuVendor='nvidia', webgpuArch='ada-lovelace', languages=['de-DE', 'de', 'en'],
                           userAgent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36')
        cls.look, cls.situation = {}, {}
        try:
            with sync_playwright() as pw:
                browser = launch(pw, '--host-resolver-rules=MAP ordinary.test 127.0.0.1')
                try:
                    for host in ('127.0.0.1', 'ordinary.test'):
                        for who, cfg in (('plain', None), ('profile', settings)):
                            page = page_of(browser, cfg, 'http://%s:%d/' % (host, port))
                            cls.look[host, who] = json.loads(page.evaluate(LOOK))
                            page = page_of(browser, cfg, 'http://%s:%d/' % (host, port))
                            cls.situation[host, who] = page.evaluate(SITUATIONS)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()

    def test_every_function_answers_like_the_browsers_own(self):
        for host in ('127.0.0.1', 'ordinary.test'):
            plain, mine = self.look[host, 'plain'], self.look[host, 'profile']
            self.assertEqual(mine.pop('report'), [], 'errors inside the script')
            plain.pop('report')
            self.assertGreater(len(plain), 900)
            different = []
            for key in sorted(set(plain) | set(mine)):
                a, b = plain.get(key), mine.get(key)
                if a == b:
                    continue
                if isinstance(a, dict) and isinstance(b, dict):
                    different += ['%s, %s: %s | untouched: %s' % (key, k, b.get(k), a.get(k)) for k in a if a.get(k) != b.get(k)]
                else:
                    different.append('%s: %s | untouched: %s' % (key, b, a))
            self.assertEqual(different, [], '%s: %d differences' % (host, len(different)))

    def test_situations_older_versions_gave_themselves_away_in(self):
        """a frame of width 0, a made-up connection and keyboard, the site's own config.js missing from lists and stacks, silence that was not silent"""
        for host in ('127.0.0.1', 'ordinary.test'):
            self.assertEqual(self.situation[host, 'profile'], self.situation[host, 'plain'], host)
        here = self.situation['ordinary.test', 'plain']
        self.assertEqual((here['ownFilesInTheList'], here['ownFileInAStack'], here['silence'], here['memory']), ('/js/config.js,/js/inject.js', 1, 1, False))


if __name__ == '__main__':
    unittest.main()
