/* GhostCore's test page. Runs like a website would: no automation attached, results POSTed to /report.
   Collects signals from the main page, same-origin iframe (appended and read synchronously), sandboxed iframe, srcdoc iframe,
   blob/data iframes, window.open popup, dedicated worker, shared worker and service worker, then a few coherence checks.
   In the address: key (goes back with the report), tz (the time zone the profile should have), place=1 (ask for the position), stun=1, close=1 (close the window at the end). */
(async function () {
  const asked = new URLSearchParams(location.search);
  const out = { main: {}, ctx: {}, canvas: {}, media: {}, geom: {}, net: {}, ch: {} };
  const T = (f, d) => { try { const v = f(); return v === undefined ? null : v; } catch (e) { return d === undefined ? 'ERR:' + e.message : d; } };
  // A question to a part of the system that never answers (a sound driver that hangs) must not hold up the rest.
  const late = () => new Promise((_, no) => setTimeout(() => no(new Error('no answer within 12 s')), 12000));
  const TA = async (f, d) => { try { const v = await Promise.race([f(), late()]); return v === undefined ? null : v; } catch (e) { return d === undefined ? 'ERR:' + e.message : d; } };
  // A picture from an address.  Not with decode(): that never answers while nobody can see the page, and another window may cover this one completely.
  const loaded = src => new Promise((yes, no) => { const i = new Image(); i.onload = () => yes(i); i.onerror = () => no(new Error('no picture')); i.src = src; });
  // Where the page is: GhostCore says so when it does not come to its end.
  const at = part => { fetch('/at?' + new URLSearchParams({ key: asked.get('key') || '', part, seen: document.visibilityState })).catch(() => 0); };

  // ---------- core identity as read from one window/worker global ----------
  function ident(g) {
    const n = g.navigator, r = {};
    r.ua = T(() => n.userAgent); r.platform = T(() => n.platform); r.vendor = T(() => n.vendor);
    r.lang = T(() => n.language); r.langs = T(() => Array.from(n.languages));
    r.cores = T(() => n.hardwareConcurrency); r.mem = T(() => n.deviceMemory);
    r.webdriver = T(() => n.webdriver);
    r.tz = T(() => new g.Intl.DateTimeFormat().resolvedOptions().timeZone);
    r.locale = T(() => new g.Intl.DateTimeFormat().resolvedOptions().locale);
    r.off = T(() => new g.Date(2026, 6, 1, 12).getTimezoneOffset());
    r.offW = T(() => new g.Date(2026, 0, 1, 12).getTimezoneOffset());
    r.touch = T(() => n.maxTouchPoints);
    r.uadBrands = T(() => n.userAgentData && n.userAgentData.brands.map(b => b.brand + '/' + b.version).join(', '));
    r.uadPlatform = T(() => n.userAgentData && n.userAgentData.platform);
    r.uadMobile = T(() => n.userAgentData && n.userAgentData.mobile);
    r.ownNavKeys = T(() => Object.getOwnPropertyNames(n).join(','));
    // how many WebRTC names (RTCPeerConnection, RTCDataChannel, ...) this global holds: 24 in a Chrome page, 5 in a worker, 0 when WebRTC is switched off
    r.rtcNames = T(() => Object.getOwnPropertyNames(g).filter(x => /^(webkitRTC|RTC)/.test(x)).length);
    return r;
  }
  at('names and numbers');
  out.main = ident(window);
  // A zone can have two names, and a browser prints the one it knows: 'Asia/Kolkata' comes out as 'Asia/Calcutta', in an ordinary Chrome too.
  if (asked.get('tz')) out.zoneAsPrinted = T(() => new Intl.DateTimeFormat('en', { timeZone: asked.get('tz') }).resolvedOptions().timeZone);

  // ---------- other contexts, read the moment they exist ----------
  at('other windows and workers');
  const ctx = {};
  try { const f = document.createElement('iframe'); document.body.appendChild(f); ctx.iframe_sync = ident(f.contentWindow); } catch (e) { ctx.iframe_sync = 'ERR:' + e.message; }
  try { const f = document.createElement('iframe'); f.setAttribute('sandbox', 'allow-scripts allow-same-origin'); f.srcdoc = '<p>x</p>'; document.body.appendChild(f);
        await new Promise(r => { f.onload = r; setTimeout(r, 1500); }); ctx.iframe_srcdoc_sandbox = ident(f.contentWindow); } catch (e) { ctx.iframe_srcdoc_sandbox = 'ERR:' + e.message; }
  try { const f = document.createElement('iframe'); f.setAttribute('sandbox', 'allow-scripts'); f.srcdoc = '<script>parent.postMessage({sb:(function(){const n=navigator;return {ua:n.userAgent,platform:n.platform,cores:n.hardwareConcurrency,tz:Intl.DateTimeFormat().resolvedOptions().timeZone,webdriver:n.webdriver,langs:Array.from(n.languages),lang:n.language,uadBrands:n.userAgentData&&n.userAgentData.brands.map(b=>b.brand+"/"+b.version).join(", "),ownNavKeys:Object.getOwnPropertyNames(n).join(","),vendor:n.vendor,mem:n.deviceMemory,rtcNames:Object.getOwnPropertyNames(window).filter(function(x){return /^(webkitRTC|RTC)/.test(x)}).length}})()},"*")<\/script>';
        const p = new Promise(r => { window.addEventListener('message', e => { if (e.data && e.data.sb) r(e.data.sb); }); setTimeout(() => r('timeout'), 3000); });
        document.body.appendChild(f); ctx.iframe_sandbox_opaque = await p; } catch (e) { ctx.iframe_sandbox_opaque = 'ERR:' + e.message; }
  try { const f = document.createElement('iframe'); f.src = 'about:blank'; document.body.appendChild(f); const w = f.contentWindow; w.document.open(); w.document.write('<b>x</b>'); w.document.close(); ctx.iframe_blank_written = ident(w); } catch (e) { ctx.iframe_blank_written = 'ERR:' + e.message; }
  try { const b = new Blob(['<script>parent.postMessage({bl:(function(){const n=navigator;return {ua:n.userAgent,platform:n.platform,cores:n.hardwareConcurrency,tz:Intl.DateTimeFormat().resolvedOptions().timeZone,webdriver:n.webdriver,langs:Array.from(n.languages),uadBrands:n.userAgentData&&n.userAgentData.brands.map(b=>b.brand+"/"+b.version).join(", "),rtcNames:Object.getOwnPropertyNames(window).filter(function(x){return /^(webkitRTC|RTC)/.test(x)}).length}})()},"*")<\/script>'], { type: 'text/html' });
        const f = document.createElement('iframe'); f.src = URL.createObjectURL(b); const p = new Promise(r => { window.addEventListener('message', e => { if (e.data && e.data.bl) r(e.data.bl); }); setTimeout(() => r('timeout'), 3000); });
        document.body.appendChild(f); ctx.iframe_blob = await p; } catch (e) { ctx.iframe_blob = 'ERR:' + e.message; }
  try { const w = window.open('about:blank', '_blank', 'width=300,height=200'); if (w) { ctx.popup_blank = ident(w); w.close(); } else ctx.popup_blank = 'blocked'; } catch (e) { ctx.popup_blank = 'ERR:' + e.message; }
  async function viaWorker(make) {
    return await new Promise(res => { let w; try { w = make(); } catch (e) { return res('ERR:' + e.message); } const to = setTimeout(() => res('timeout'), 4000);
      const h = e => { clearTimeout(to); res(e.data); }; (w.port || w).onmessage = h; (w.port || w).onerror = e => res('ERR'); if (w.port) w.port.start(); (w.port || w).postMessage('go'); });
  }
  const wsrc = `(${function () {
    function id(g) { const n = g.navigator, r = {}; const T = f => { try { return f(); } catch (e) { return 'ERR:' + e.message; } };
      r.ua = n.userAgent; r.platform = n.platform; r.cores = n.hardwareConcurrency; r.mem = n.deviceMemory; r.webdriver = n.webdriver; r.lang = n.language; r.langs = Array.from(n.languages);
      r.tz = Intl.DateTimeFormat().resolvedOptions().timeZone; r.locale = Intl.DateTimeFormat().resolvedOptions().locale; r.off = new Date(2026, 6, 1, 12).getTimezoneOffset();
      r.uadBrands = T(() => n.userAgentData && n.userAgentData.brands.map(b => b.brand + '/' + b.version).join(', '));
      r.uadPlatform = T(() => n.userAgentData && n.userAgentData.platform);
      r.ownNavKeys = Object.getOwnPropertyNames(n).join(',');
      r.rtcNames = Object.getOwnPropertyNames(g).filter(function (x) { return /^(webkitRTC|RTC)/.test(x); }).length;
      try { const oc = new OffscreenCanvas(200, 120), ox = oc.getContext('2d'); const g2 = ox.createLinearGradient(0, 0, 200, 0); g2.addColorStop(0, '#f60'); g2.addColorStop(1, '#09f'); ox.fillStyle = g2; ox.fillRect(0, 0, 200, 120); ox.font = '18px Arial'; ox.fillStyle = '#222'; ox.fillText('Cwm fjordbank glyphs vext quiz', 8, 40);
        r.canvasHash = Array.from(ox.getImageData(0, 0, 200, 120).data.slice(0, 4000)).reduce((a, b) => (a * 31 + b) >>> 0, 7);
        ox.font = '16px Arial'; r.mtWidth = ox.measureText('Cwm fjordbank glyphs vext quiz').width; r.mtOwnWidth = !!Object.getOwnPropertyDescriptor(ox.measureText('x'), 'width'); } catch (e) { r.canvasHash = 'ERR:' + e.message; }
      try { const g = typeof navigator.gpu !== 'undefined'; r.hasGpu = g; } catch (e) {}
      try { const c = new OffscreenCanvas(16, 16), gl = c.getContext('webgl'); const e = gl.getExtension('WEBGL_debug_renderer_info');
        r.glVendor = gl.getParameter(e.UNMASKED_VENDOR_WEBGL); r.glRenderer = gl.getParameter(e.UNMASKED_RENDERER_WEBGL);
        r.glMaxTex = gl.getParameter(gl.MAX_TEXTURE_SIZE); r.glExt = (gl.getSupportedExtensions() || []).length; } catch (e) { r.gl = 'ERR:' + e.message; }
      return r; }
    const h = async e => { try { const r = id(self); try { if (navigator.gpu) { const a = await navigator.gpu.requestAdapter(); if (a) { const i = a.info; r.gpuVendor = i.vendor; r.gpuArch = i.architecture; r.gpuDevice = i.device; } } } catch (x) { r.gpuErr = x.message; } postMessage(r); } catch (x) { postMessage('ERR:' + x.message); } };
    if (typeof onconnect !== 'undefined' || typeof SharedWorkerGlobalScope !== 'undefined') { self.onconnect = e => { const p = e.ports[0]; p.onmessage = () => p.postMessage(id(self)); p.start(); }; } else { self.onmessage = h; }
  }.toString()})()`;
  ctx.worker = await viaWorker(() => new Worker(URL.createObjectURL(new Blob([wsrc], { type: 'text/javascript' }))));
  ctx.worker_dataurl_module = await viaWorker(() => new Worker('data:text/javascript,' + encodeURIComponent(wsrc)));
  ctx.shared = await viaWorker(() => new SharedWorker(URL.createObjectURL(new Blob([wsrc], { type: 'text/javascript' }))));
  // Service worker, timed like the official CreepJS asks it (register, then wait for the first answer; CreepJS gives up after 4 s and falls back to a
  // shared worker).  `cold` = no worker of this scope existed before, i.e. this is a real first start.  (Fix 19, 2026-12-07: before it a service worker of a
  // profile started about 8 s late because the DevTools supervisor configured it before resuming it; `ready` has no time limit here, so only the timing shows it.)
  try { const known = await navigator.serviceWorker.getRegistration('/'); const cold = !(known && known.active); const t0 = performance.now();
        const reg = await navigator.serviceWorker.register('/sw.js'); const t1 = performance.now(); await navigator.serviceWorker.ready; const t2 = performance.now(); const sw = reg.active;
        ctx.service = await new Promise(res => { const to = setTimeout(() => res('timeout'), 4000); navigator.serviceWorker.onmessage = e => { clearTimeout(to); res(e.data); }; sw.postMessage('go'); });
        const t3 = performance.now(); out.serviceStart = { cold, registerMs: Math.round(t1 - t0), readyMs: Math.round(t2 - t0), replyMs: Math.round(t3 - t0), scope: ctx.service && ctx.service.scope }; } catch (e) { ctx.service = 'ERR:' + e.message; }
  out.ctx = ctx;

  // ---------- native-ness of things a patch tends to touch ----------
  out.seams = {
    webdriverDesc: T(() => { const d = Object.getOwnPropertyDescriptor(Navigator.prototype, 'webdriver'); return d ? { acc: !!d.get, enum: d.enumerable, cfg: d.configurable, getStr: Function.prototype.toString.call(d.get), getName: d.get.name } : null; }),
    hasChrome: T(() => typeof window.chrome), chromeKeys: T(() => Object.keys(window.chrome || {}).join(',')),
    plugins: T(() => Array.from(navigator.plugins).map(p => p.name).join('|')), pdf: T(() => navigator.pdfViewerEnabled),
    nativeToStringNav: T(() => Function.prototype.toString.call(Object.getOwnPropertyDescriptor(Navigator.prototype, 'userAgent').get)),
    // what a pristine toString (the one of an empty iframe, which is what CreepJS uses) prints for functions the page script replaced
    freshFrame: T(() => { const f = document.createElement('iframe'); document.body.appendChild(f); const p = f.contentWindow.Function.prototype.toString; const gg = (pr, n) => Object.getOwnPropertyDescriptor(pr, n).get;
      const subs = { toDataURL: HTMLCanvasElement.prototype.toDataURL, getImageData: CanvasRenderingContext2D.prototype.getImageData, getChannelData: AudioBuffer.prototype.getChannelData, copyToChannel: AudioBuffer.prototype.copyToChannel,
        hardwareConcurrency: gg(Navigator.prototype, 'hardwareConcurrency'), platform: gg(Navigator.prototype, 'platform'), userAgent: gg(Navigator.prototype, 'userAgent'), plugins: gg(Navigator.prototype, 'plugins'),
        screenWidth: gg(Screen.prototype, 'width'), toString: Function.prototype.toString, getParameter: WebGLRenderingContext.prototype.getParameter };
      const r = {}; for (const k in subs) r[k] = p.call(subs[k]); f.remove(); return r; }),
    pluginValuesOk: T(() => Array.from(navigator.plugins).every(pl => Object.values(pl).length > 0 && Object.values(pl).every(v => Object.getPrototypeOf(v).constructor.name === 'MimeType'))),
    mimeTypes: T(() => Array.from(navigator.mimeTypes).map(m => m.type).join('|')),
    stackHasExt: T(() => { try { null.x } catch (e) { return /chrome-extension:/.test(e.stack); } }),
    resEntriesExt: T(() => performance.getEntriesByType('resource').filter(e => e.name.startsWith('chrome-extension')).length),
  };

  // ---------- permissions and the property list of navigator (fix 23) ----------
  // What a page can compare: is the answer a real PermissionStatus (no own keys, the native getter works), does it come in turn, do
  // Notification.permission and the query agree.  /*notif:start*/
  out.seams.notif = await TA(async () => {
    const order = []; let st = null;
    await Promise.all(['geolocation', 'midi', 'notifications', 'persistent-storage'].map(name => navigator.permissions.query({ name }).then(s => { order.push(name); if (name === 'notifications') st = s; })));
    const g = Object.getOwnPropertyDescriptor(PermissionStatus.prototype, 'state').get;
    return { permission: Notification.permission, state: st.state, own: Object.getOwnPropertyNames(st).join(','), real: st instanceof PermissionStatus, getter: T(() => g.call(st)), order: order.join(',') };
  });
  /*notif:end*/
  out.seams.navNames = T(() => Object.getOwnPropertyNames(Navigator.prototype));
  out.seams.gpc = T(() => ('globalPrivacyControl' in navigator ? navigator.globalPrivacyControl : 'absent'));

  // ---------- canvas coherence ----------
  at('canvas');
  const cv = {};
  function mk(w, h) { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; }
  { // solid fill must read back exactly
    const c = mk(64, 64), x = c.getContext('2d'); x.fillStyle = 'rgb(100,150,200)'; x.fillRect(0, 0, 64, 64);
    const d = x.getImageData(0, 0, 64, 64).data; let bad = 0; for (let i = 0; i < d.length; i += 4) if (d[i] !== 100 || d[i + 1] !== 150 || d[i + 2] !== 200 || d[i + 3] !== 255) bad++;
    cv.solidBadPixels = bad; cv.solidTotal = 64 * 64;
  }
  { // Pixelscan's mandatory "canvas noise" test: 14 solid colour blocks (5x5) drawn, sent through toDataURL, loaded as an image, drawn on a
    // second canvas and read back; every pixel of every block must be the drawn colour (the same test is run twice and must agree).
    const cols = [[255,0,0],[0,255,0],[0,0,255],[255,255,0],[255,0,255],[0,255,255],[1,1,1],[254,254,254],[0,0,0],[51,51,51],[102,102,102],[153,153,153],[204,204,204],[255,255,255]];
    const run = async () => {
      const c = mk(70, 5), x = c.getContext('2d');
      cols.forEach((v, n) => { x.fillStyle = '#' + v.map(q => q.toString(16).padStart(2, '0')).join(''); x.fillRect(5 * n, 0, 5 * (n + 1), 5); });
      const url = c.toDataURL(), img = await loaded(url).catch(() => new Image());
      const c2 = mk(70, 5), x2 = c2.getContext('2d'); x2.drawImage(img, 0, 0); const d = x2.getImageData(0, 0, 70, 5).data; let bad = 0;
      cols.forEach((v, n) => { for (let yy = 0; yy < 5; yy++) for (let xx = 0; xx < 5; xx++) { const o = (yy * 70 + 5 * n + xx) * 4; if (d[o] !== v[0] || d[o + 1] !== v[1] || d[o + 2] !== v[2] || d[o + 3] !== 255) bad++; } });
      return { bad, url };
    };
    const a = await run(), b = await run(); cv.colourBlocksBad = a.bad + b.bad; cv.colourBlocksSame = a.url === b.url;
  }
  { // roi vs full read
    const c = mk(200, 120), x = c.getContext('2d'); const g = x.createLinearGradient(0, 0, 200, 0); g.addColorStop(0, '#f60'); g.addColorStop(1, '#09f'); x.fillStyle = g; x.fillRect(0, 0, 200, 120);
    x.font = '18px Arial'; x.fillStyle = '#222'; x.fillText('Cwm fjordbank glyphs vext quiz', 8, 40);
    const full = x.getImageData(0, 0, 200, 120).data, roi = x.getImageData(37, 21, 53, 29).data; let diff = 0, tot = 0;
    for (let yy = 0; yy < 29; yy++) for (let xx = 0; xx < 53; xx++) { const a = ((21 + yy) * 200 + 37 + xx) * 4, b = (yy * 53 + xx) * 4; tot++; if (full[a] !== roi[b] || full[a + 1] !== roi[b + 1] || full[a + 2] !== roi[b + 2]) diff++; }
    cv.roiDiffPixels = diff; cv.roiTotal = tot;
    const f2 = x.getImageData(0, 0, 200, 120).data; let rep = 0; for (let i = 0; i < full.length; i++) if (full[i] !== f2[i]) rep++; cv.repeatDiffBytes = rep;
    // toDataURL vs getImageData (decode the png in a clean canvas)
    const url = c.toDataURL('image/png'), img = await loaded(url).catch(() => new Image());
    const c2 = mk(200, 120), x2 = c2.getContext('2d'); x2.drawImage(img, 0, 0); const dec = x2.getImageData(0, 0, 200, 120).data; let dd = 0; for (let i = 0; i < full.length; i++) if (Math.abs(full[i] - dec[i]) > 0) dd++; cv.dataUrlVsGetImageDataBytes = dd;
    // toBlob vs toDataURL
    const blob = await new Promise(r => c.toBlob(r, 'image/png')); const bu = await new Promise(r => { const fr = new FileReader(); fr.onload = () => r(fr.result); fr.readAsDataURL(blob); }); cv.blobEqualsDataUrl = (bu === url);
    // offscreen canvas with the same drawing
    try { const oc = new OffscreenCanvas(200, 120), ox = oc.getContext('2d'); const g2 = ox.createLinearGradient(0, 0, 200, 0); g2.addColorStop(0, '#f60'); g2.addColorStop(1, '#09f'); ox.fillStyle = g2; ox.fillRect(0, 0, 200, 120); ox.font = '18px Arial'; ox.fillStyle = '#222'; ox.fillText('Cwm fjordbank glyphs vext quiz', 8, 40);
      const od = ox.getImageData(0, 0, 200, 120).data; let o = 0; for (let i = 0; i < full.length; i++) if (full[i] !== od[i]) o++; cv.offscreenVsMainBytes = o; } catch (e) { cv.offscreen = 'ERR:' + e.message; }
    cv.mainHash = Array.from(full.slice(0, 4000)).reduce((a, b) => (a * 31 + b) >>> 0, 7);
  }
  { // webgl solid clear + readPixels
    try { const c = mk(32, 32), gl = c.getContext('webgl'); gl.clearColor(0.4, 0.6, 0.8, 1); gl.clear(gl.COLOR_BUFFER_BIT); const px = new Uint8Array(32 * 32 * 4); gl.readPixels(0, 0, 32, 32, gl.RGBA, gl.UNSIGNED_BYTE, px);
      const set = new Set(); for (let i = 0; i < px.length; i += 4) set.add(px[i] + ',' + px[i + 1] + ',' + px[i + 2] + ',' + px[i + 3]); cv.glSolidDistinct = set.size; cv.glSolidSample = Array.from(set).slice(0, 3).join(' | ');
      const e = gl.getExtension('WEBGL_debug_renderer_info'); cv.glVendor = gl.getParameter(e.UNMASKED_VENDOR_WEBGL); cv.glRenderer = gl.getParameter(e.UNMASKED_RENDERER_WEBGL);
      cv.glMaxTex = gl.getParameter(gl.MAX_TEXTURE_SIZE); cv.glExt = (gl.getSupportedExtensions() || []).length; cv.glVendorPlain = gl.getParameter(gl.VENDOR); cv.glRendererPlain = gl.getParameter(gl.RENDERER); cv.glVersion = gl.getParameter(gl.VERSION);
      cv.glPrecision = (() => { const p = gl.getShaderPrecisionFormat(gl.FRAGMENT_SHADER, gl.HIGH_FLOAT); return p.rangeMin + '/' + p.rangeMax + '/' + p.precision; })();
      cv.glMaxVP = Array.from(gl.getParameter(gl.MAX_VIEWPORT_DIMS)).join('x'); cv.glLineW = Array.from(gl.getParameter(gl.ALIASED_LINE_WIDTH_RANGE)).join('-');
    } catch (e) { cv.gl = 'ERR:' + e.message; }
  }
  out.canvas = cv;

  // ---------- WebGPU ----------
  at('graphics card');
  out.gpu = await TA(async () => { if (!navigator.gpu) return 'no navigator.gpu'; const a = await navigator.gpu.requestAdapter(); if (!a) return 'no adapter'; const i = a.info || (a.requestAdapterInfo && await a.requestAdapterInfo()) || {};
    return { vendor: i.vendor, arch: i.architecture, device: i.device, desc: i.description, maxTex2D: a.limits.maxTextureDimension2D, maxBuf: String(a.limits.maxBufferSize), feats: a.features.size }; });

  // ---------- voices for reading aloud ----------
  at('voices');
  // The list comes a moment after the first question, and once more when Windows has told its part: it is read when it has stayed the same for a while.
  out.voices = await TA(async () => {
    const frame = document.createElement('iframe'); document.body.appendChild(frame);
    const list = () => speechSynthesis.getVoices(), inFrame = () => frame.contentWindow.speechSynthesis.getVoices(), names = l => l.map(v => v.name).join('|');
    let n = -1, calm = 0;
    for (const t = performance.now(); calm < 8 && performance.now() - t < (n > 0 ? 5000 : 2000); await new Promise(r => setTimeout(r, 100))) { const now = list().length + inFrame().length; calm = now && now === n ? calm + 1 : 0; n = now; }
    const own = v => { try { structuredClone(v); return false; } catch (e) { return e.name === 'DataCloneError' && v instanceof SpeechSynthesisVoice && !Object.getOwnPropertyNames(v).length; } };
    const r = { list: list().map(v => [v.name, v.lang, v.localService, v.default]), frame: names(inFrame()) === names(list()), real: list().every(own), online: navigator.onLine };
    frame.remove();
    return r;
  });

  // ---------- media / codecs / DRM ----------
  at('sound and video formats');
  const v = document.createElement('video'), au = document.createElement('audio');
  out.media = {
    h264: T(() => v.canPlayType('video/mp4; codecs="avc1.42E01E"')), aac: T(() => au.canPlayType('audio/mp4; codecs="mp4a.40.2"')), mp3: T(() => au.canPlayType('audio/mpeg')),
    vp9: T(() => v.canPlayType('video/webm; codecs="vp9"')), av1: T(() => v.canPlayType('video/mp4; codecs="av01.0.05M.08"')), hevc: T(() => v.canPlayType('video/mp4; codecs="hvc1.1.6.L93.B0"')),
    msH264: T(() => MediaSource.isTypeSupported('video/mp4; codecs="avc1.42E01E"')),
    widevine: await TA(async () => { try { await navigator.requestMediaKeySystemAccess('com.widevine.alpha', [{ initDataTypes: ['cenc'], videoCapabilities: [{ contentType: 'video/mp4; codecs="avc1.42E01E"' }] }]); return 'yes'; } catch (e) { return 'no:' + (e.name || e.message); } }),
    mediaDevices: await TA(async () => { const d = await navigator.mediaDevices.enumerateDevices(); return d.map(x => x.kind).join(','); }),
  };

  // ---------- geometry coherence ----------
  const mq = q => T(() => matchMedia(q).matches);
  out.geom = {
    screen: [screen.width, screen.height, screen.availWidth, screen.availHeight, screen.colorDepth, screen.pixelDepth].join('x'),
    inner: innerWidth + 'x' + innerHeight, outer: outerWidth + 'x' + outerHeight, dpr: devicePixelRatio, screenXY: screenX + ',' + screenY, screenLeftTop: [screen.availLeft, screen.availTop].join(','),
    vv: T(() => visualViewport.width + 'x' + visualViewport.height + '@' + visualViewport.scale), clientW: document.documentElement.clientWidth, scrollbarW: innerWidth - document.documentElement.clientWidth,
    mqDeviceW: mq(`(device-width: ${screen.width}px)`), mqDeviceH: mq(`(device-height: ${screen.height}px)`), mqRes: mq(`(resolution: ${devicePixelRatio}dppx)`), mqMinW: mq(`(min-width: ${innerWidth}px)`),
    mqHoverNone: mq('(hover: none)'), mqPointerCoarse: mq('(pointer: coarse)'), mqAnyPointerFine: mq('(any-pointer: fine)'), mqDark: mq('(prefers-color-scheme: dark)'), mqReduced: mq('(prefers-reduced-motion: reduce)'),
    orient: T(() => screen.orientation.type + ':' + screen.orientation.angle), touchEvt: T(() => 'ontouchstart' in window),
    dprFromMq: (() => { let lo = 0.5, hi = 4; for (let i = 0; i < 20; i++) { const m = (lo + hi) / 2; if (matchMedia(`(min-resolution: ${m}dppx)`).matches) lo = m; else hi = m; } return +lo.toFixed(3); })(),
    scrScrollbar: T(() => { const d = document.createElement('div'); d.style.cssText = 'width:100px;height:100px;overflow:scroll;position:absolute;left:-999px'; document.body.appendChild(d); const w = d.offsetWidth - d.clientWidth; d.remove(); return w; }),
  };

  // ---------- fonts (does the claimed OS have its own fonts?) ----------
  out.fonts = T(() => { const c = mk(10, 10).getContext('2d'); const txt = 'mmmmmmmmmmlli0Oq'; const base = ['monospace', 'sans-serif', 'serif']; const bw = {}; base.forEach(b => { c.font = '72px ' + b; bw[b] = c.measureText(txt).width; });
    const list = ['Segoe UI', 'Calibri', 'Cambria', 'Consolas', 'Tahoma', 'Arial', 'Times New Roman', 'Courier New', 'Helvetica Neue', 'SF Pro Text', 'Menlo', 'Monaco', 'Apple Color Emoji', 'Segoe UI Emoji', 'Roboto', 'Noto Sans', 'DejaVu Sans', 'Liberation Sans', 'Ubuntu', 'Cantarell', 'Arial Unicode MS', 'Lucida Grande'];
    return list.filter(f => base.some(b => { c.font = `72px '${f}', ${b}`; return c.measureText(txt).width !== bw[b]; })).join('|'); });

  // ---------- header echo (what the server saw) ----------
  at('headers');
  out.net.echo = await TA(async () => (await fetch('/echo')).json());
  out.net.echoWorkerFetch = await viaWorker(() => new Worker(URL.createObjectURL(new Blob(['onmessage=async()=>{try{postMessage(await (await fetch("' + location.origin + '/echo?w=1")).json())}catch(e){postMessage("ERR")}}'], { type: 'text/javascript' }))));
  out.net.echoHigh = await TA(async () => { const h = await navigator.userAgentData.getHighEntropyValues(['platformVersion', 'architecture', 'bitness', 'model', 'fullVersionList', 'uaFullVersion', 'wow64']); return h; });
  out.net.echoAfter = await TA(async () => (await fetch('/echo?x=2')).json());
  out.net.sw = await TA(async () => { const reg = await navigator.serviceWorker.getRegistration(); const sw = reg.active; return await new Promise(res => { const to = setTimeout(() => res('timeout'), 4000); navigator.serviceWorker.onmessage = e => { clearTimeout(to); res(e.data); }; sw.postMessage('fetch'); }); });


  // ---------- canvas evasion tests: the places where noise is NOT applied ----------
  const ev = {};
  function scene(c) { const x = c.getContext('2d'); const g = x.createLinearGradient(0, 0, 200, 0); g.addColorStop(0, '#f60'); g.addColorStop(1, '#09f'); x.fillStyle = g; x.fillRect(0, 0, 200, 120); x.font = '18px Arial'; x.fillStyle = '#222'; x.fillText('Cwm fjordbank glyphs vext quiz', 8, 40); x.beginPath(); x.arc(120, 80, 30, 0, 6.28); x.strokeStyle = '#a0f'; x.stroke(); return x; }
  const hash = d => Array.from(d).reduce((a, b) => (a * 31 + b) >>> 0, 7);
  { const c1 = mk(200, 120); const x1 = scene(c1); ev.detachedHash = hash(x1.getImageData(0, 0, 200, 120).data); ev.detachedUrlLen = c1.toDataURL().length;
    const c2 = mk(200, 120); document.body.appendChild(c2); const x2 = scene(c2); ev.connectedHash = hash(x2.getImageData(0, 0, 200, 120).data); ev.connectedUrlLen = c2.toDataURL().length; ev.connectedEqualsDetached = (ev.connectedHash === ev.detachedHash);
    // tiny read vs big read of the same pixels
    const big = x1.getImageData(0, 0, 200, 120).data; let d1 = 0, n1 = 0; for (let y = 0; y < 120; y += 3) for (let xx = 0; xx < 200; xx += 3) { const p = x1.getImageData(xx, y, 1, 1).data, b = (y * 200 + xx) * 4; n1++; if (p[0] !== big[b] || p[1] !== big[b + 1] || p[2] !== big[b + 2]) d1++; } ev.tinyVsBigDiff = d1; ev.tinyVsBigTotal = n1;
    const c3 = mk(200, 120); const x3 = scene(c3); const tmp = mk(10, 10); tmp.getContext('2d').drawImage(c3, 0, 0, 10, 10); ev.afterDrawImageHash = hash(x3.getImageData(0, 0, 200, 120).data); ev.drawImageTaintEqualsDetached = (ev.afterDrawImageHash === ev.detachedHash);
    const c4 = mk(200, 120); scene(c4); const once = c4.toDataURL(); ev.firstReadVsDataUrlStable = once === c4.toDataURL(); }
  out.evasion = ev;
  // ---------- what a page knows must stay exact, a copy shows the same picture, colours are rounded the way this machine does it (a small and a large canvas: Chrome may draw them with different renderers) ----------
  at('canvas, pixel by pixel');
  out.exact = await TA(async () => {
    const r = {}, same = (a, b) => { let n = 0; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) n++; return n; };
    // Differences that no ordinary Chrome shows.  A half-transparent colour is kept multiplied by its transparency.  The processor divides it again for small blocks and for
    // canvases that are read often, the graphics card for the rest.  Where the result is within an eighth of a half (127.6) they may go different ways, by one step.
    const close = (c, a) => Math.abs(510 * ((c * a + 127) / 255 | 0) % (2 * a) - a) * 4 <= a;
    const strange = (a, b) => { let n = 0; for (let i = 0; i < a.length; i += 4) { const t = a[i + 3]; if (t !== b[i + 3]) { n++; continue; } for (let k = i; k < i + 3; k++) if (a[k] !== b[k] && !(t && t < 255 && Math.abs(a[k] - b[k]) === 1 && (close(a[k], t) || close(b[k], t)))) n++; } return n; };
    // the pixels in a PNG file, unpacked without a canvas
    const unpack = async file => {
      const d = new Uint8Array(await file.arrayBuffer()), v = new DataView(d.buffer), packed = []; let w = 0, h = 0, size = 4;
      for (let p = 8; p < d.length;) { const n = v.getUint32(p), kind = v.getUint32(p + 4); if (kind === 0x49484452) { w = v.getUint32(p + 8); h = v.getUint32(p + 12); size = d[p + 17] === 6 ? 4 : 3; } else if (kind === 0x49444154) packed.push(d.subarray(p + 8, p + 8 + n)); p += n + 12; }
      const raw = new Uint8Array(await new Response(new Blob(packed).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer()), row = w * size, out = new Uint8Array(w * h * 4).fill(255), line = new Uint8Array(row), above = new Uint8Array(row);
      for (let y = 0; y < h; y++) {
        const o = y * (row + 1), filter = raw[o];
        for (let i = 0; i < row; i++) { const a = i < size ? 0 : line[i - size], b = above[i], c = i < size ? 0 : above[i - size], e = a + b - c, pa = Math.abs(e - a), pb = Math.abs(e - b), pc = Math.abs(e - c); line[i] = raw[o + 1 + i] + [0, a, b, a + b >> 1, pa <= pb && pa <= pc ? a : pb <= pc ? b : c][filter]; }
        for (let i = 0; i < row; i++) out[(y * w + (i / size | 0)) * 4 + i % size] = line[i];
        above.set(line);
      }
      return out;
    };
    for (const [kind, c] of [['page', mk(5, 5)], ['offscreen', new OffscreenCanvas(5, 5)]]) { const x = c.getContext('2d', { willReadFrequently: true }); for (let i = 0; i < 25; i++) { x.fillStyle = `rgb(${i * 4},${i * 4 + 1},${i * 4 + 2})`; x.fillRect(i % 5, i / 5 | 0, 1, 1); } let bad = 0; x.getImageData(0, 0, 5, 5).data.forEach((v, i) => { if (i % 4 !== 3 && v !== i) bad++; }); r['known_' + kind] = bad; }
    for (const [size, w, h] of [['small', 240, 60], ['large', 900, 500]]) {
      const draw = c => { const x = c.getContext('2d'); x.font = '26px Arial'; x.fillStyle = 'rgb(0, 102, 153)'; for (let y = 40; y < h; y += 46) x.fillText('Cwm fjordbank glyphs vext quiz', 6, y); return x; };
      const c = mk(w, h), x = draw(c), whole = x.getImageData(0, 0, w, h).data, byAlpha = {}; let solid = 0;
      for (let i = 0; i < whole.length; i += 4) { const a = whole[i + 3]; if (a === 255) { if (whole[i] !== 0 || whole[i + 1] !== 102 || whole[i + 2] !== 153) solid++; } else if (a) (byAlpha[a] = byAlpha[a] || {})[[whole[i], whole[i + 1], whole[i + 2]]] = 1; }
      const s = { hash: hash(whole), wrongSolid: solid, levels: Object.keys(byAlpha).length, levelsWithSeveralColours: Object.values(byAlpha).filter(o => Object.keys(o).length > 1).length };
      let parts = 0, odd = 0; for (const [bx, by, bw, bh] of [[3, 3, 60, 30], [100, 20, 9, 9], [w - 20, h - 20, 40, 40], [77, 31, 1, 1], [12, 30, 1, 1], [40, 25, 3, 7]]) { const b = x.getImageData(bx, by, bw, bh).data; for (let y = 0; y < bh; y++) for (let q = 0; q < bw; q++) if (bx + q < w && by + y < h) { const one = b.subarray((y * bw + q) * 4, (y * bw + q) * 4 + 4), other = whole.subarray(((by + y) * w + bx + q) * 4, ((by + y) * w + bx + q) * 4 + 4); parts += same(one, other); odd += strange(one, other); } } s.parts = parts;
      const k = mk(w, h), kx = k.getContext('2d'); kx.drawImage(c, 0, 0); s.copyHash = hash(kx.getImageData(0, 0, w, h).data);
      const m = mk(w, h), mx = m.getContext('2d'); mx.drawImage(await createImageBitmap(c), 0, 0); s.bitmapHash = hash(mx.getImageData(0, 0, w, h).data);
      const n = await loaded(c.toDataURL()), d = mk(w, h), dx = d.getContext('2d'); dx.drawImage(n, 0, 0); const read = dx.getImageData(0, 0, w, h).data; s.fromUrl = same(read, whole); odd += strange(read, whole);
      let last = x.getImageData(0, 0, w, h); for (let i = 0; i < 6; i++) { x.putImageData(last, 0, 0); last = x.getImageData(0, 0, w, h); } s.writtenBack = same(last.data, whole); s.strange = odd + strange(last.data, whole);
      const named = mk(w, h); named.id = 'captcha'; s.namedHash = hash(draw(named).getImageData(0, 0, w, h).data); r[size] = s;
    }
    { // a picture of many colours, some of them see-through
      const w = 500, h = 220, c = mk(w, h), x = c.getContext('2d'); x.font = 'bold 30px Arial';
      ['rgb(0,102,153)', 'rgba(102,204,0,0.7)', '#f60', 'rgba(200,30,90,0.35)', 'rgba(17,130,201,0.9)', '#222'].forEach((f, i) => { x.fillStyle = x.strokeStyle = f; x.fillText('Cwm fjordbank glyphs vext', 4 + i * 5, 34 + i * 34); x.beginPath(); x.arc(400 - i * 60, 110, 40 + i * 6, 0, 5); x.lineWidth = 1 + i; x.stroke(); });
      const whole = x.getImageData(0, 0, w, h).data, address = c.toDataURL(), n = await loaded(address), d = mk(w, h), dx = d.getContext('2d'); dx.drawImage(n, 0, 0);
      const all = [dx.getImageData(0, 0, w, h).data, await unpack(await (await fetch(address)).blob()), await unpack(await new Promise(ok => c.toBlob(ok)))], s = { hash: hash(whole) };
      const b = x.getImageData(30, 40, 60, 60).data; let parts = 0, odd = 0; for (let y = 0; y < 60; y++) { const o = ((40 + y) * w + 30) * 4, one = b.subarray(y * 240, y * 240 + 240), other = whole.subarray(o, o + 240); parts += same(one, other); odd += strange(one, other); }
      let last = x.getImageData(0, 0, w, h); for (let i = 0; i < 6; i++) { x.putImageData(last, 0, 0); last = x.getImageData(0, 0, w, h); } all.push(last.data);
      [s.fromUrl, s.urlFile, s.blobFile, s.writtenBack] = all.map(p => same(p, whole)); s.parts = parts; s.strange = all.reduce((k, p) => k + strange(p, whole), odd); r.colours = s; }
    { const c = mk(300, 80), x = c.getContext('2d'); x.fillStyle = '#f60'; x.fillRect(0, 0, 300, 80); x.fillStyle = '#069'; x.font = '20px Arial'; x.fillText('Cwm fjordbank glyphs', 6, 30); const d = x.getImageData(0, 45, 300, 35).data; let bad = 0; for (let i = 0; i < d.length; i += 4) if (d[i] !== 255 || d[i + 1] !== 102 || d[i + 2] !== 0) bad++; r.evenArea = bad; }
    return r;
  });
  // ---------- the text of functions, as the browser prints it in error messages; things older versions made up ----------
  out.nativeText = T(() => {
    const get = (P, k) => Object.getOwnPropertyDescriptor(P, k).get, msg = f => { try { f(); return ''; } catch (e) { return e.message; } };
    const fns = { getImageData: CanvasRenderingContext2D.prototype.getImageData, toDataURL: HTMLCanvasElement.prototype.toDataURL, fillText: CanvasRenderingContext2D.prototype.fillText, getParameter: WebGLRenderingContext.prototype.getParameter, getChannelData: AudioBuffer.prototype.getChannelData, width: get(Screen.prototype, 'width'), deviceMemory: get(Navigator.prototype, 'deviceMemory'), level: get(BatteryManager.prototype, 'level'), contentWindow: get(HTMLIFrameElement.prototype, 'contentWindow'), toString: Function.prototype.toString };
    const r = {}; for (const k in fns) r[k] = [Function.prototype.toString.call(fns[k]), msg(() => Reflect.construct(String, [], fns[k])), msg(() => { (class extends fns[k] {}); }), msg(() => structuredClone(fns[k]))].join(' | '); return r;
  });
  out.madeUp = await TA(async () => { const r = {}; const f = document.createElement('iframe'); f.style.display = 'none'; document.body.appendChild(f); r.hiddenFrame = T(() => [f.contentWindow.innerWidth, f.contentWindow.innerHeight].join('x')); f.remove();
    r.connection = navigator.connection ? Object.getOwnPropertyNames(navigator.connection).length : 'none'; r.keyboard = navigator.keyboard ? await navigator.keyboard.getLayoutMap().then(m => Object.prototype.toString.call(m), e => e.name) : 'none';
    const a = new OfflineAudioContext(1, 4096, 44100).createAnalyser(), b = new Uint8Array(1024); a.getByteTimeDomainData(b); r.silence = new Set(b).size; r.focus = Object.prototype.hasOwnProperty.call(document, 'hasFocus') || Object.prototype.hasOwnProperty.call(document, 'hidden'); return r; });
  // ---------- the sizes classic canvas tests draw at (240x60 is BrowserLeaks') must carry the noise too: no size is exempt ----------
  out.canvasSizes = T(() => { const r = {}; for (const [w, h] of [[240, 60], [21, 120], [300, 60]]) { const c = mk(w, h), x = c.getContext('2d'); x.textBaseline = 'alphabetic'; x.font = "14px 'Arial'"; x.fillStyle = '#f60'; x.fillRect(125, 1, 62, 20); x.fillStyle = '#069'; x.fillText('BrowserLeaks,com <canvas> 1.0', 2, 15); x.fillStyle = 'rgba(102, 204, 0, 0.7)'; x.fillText('BrowserLeaks,com <canvas> 1.0', 4, 17); r[w + 'x' + h] = Array.from(c.toDataURL()).reduce((a, ch) => (a * 31 + ch.charCodeAt(0)) >>> 0, 7); } return r; });
  // ---------- BrowserLeaks draws its canvas in a hidden <iframe sandbox="allow-same-origin">: scripts are forbidden there, so a script the browser injects never runs in it ----------
  out.scriptlessFrame = T(() => { const f = document.createElement('iframe'); f.setAttribute('sandbox', 'allow-same-origin'); document.body.appendChild(f); const w = f.contentWindow, doc = f.contentDocument; const r = {}; const draw = d => { const c = d.createElement('canvas'); c.width = 220; c.height = 30; const x = c.getContext('2d'); x.textBaseline = 'alphabetic'; x.font = "14px 'Arial'"; x.fillStyle = '#f60'; x.fillRect(125, 1, 62, 20); x.fillStyle = '#069'; x.fillText('BrowserLeaks,com <canvas> 1.0', 2, 15); x.fillStyle = 'rgba(102, 204, 0, 0.7)'; x.fillText('BrowserLeaks,com <canvas> 1.0', 4, 17); return Array.from(c.toDataURL()).reduce((a, ch) => (a * 31 + ch.charCodeAt(0)) >>> 0, 7); }; const gpu = d => { try { const g = d.createElement('canvas').getContext('webgl'), e = g.getExtension('WEBGL_debug_renderer_info'); return g.getParameter(e.UNMASKED_RENDERER_WEBGL); } catch (er) { return 'ERR:' + er.message; } }; r.canvasHash = draw(doc); r.mainCanvasHash = draw(document); r.glRenderer = gpu(doc); r.mainGlRenderer = gpu(document); r.cores = w.navigator.hardwareConcurrency; r.mainCores = navigator.hardwareConcurrency; return r; });
  // ---------- BrowserScan's canvas rules (isCanvasNative / isOSCCorrect / isCIDCorrect), ported from its bundle: one scene, read through every canvas function ----------
  out.canvasRules = await TA(async () => {
    const wait = () => new Promise(r => setTimeout(r, 0)), TXT = 'Cwm fjordbank gly \u{1F603}';
    const draw = async (x, t) => { x.width = 240; x.height = 60; t.textBaseline = 'alphabetic'; t.fillStyle = '#f60'; t.fillRect(100, 1, 62, 20); t.fillStyle = '#069'; t.font = '11pt "Times New Roman"'; t.fillText(TXT, 2, 15); await wait(); t.fillStyle = 'rgba(102, 204, 0, 0.2)'; t.font = '18pt Arial'; t.fillText(TXT, 4, 45); };
    const decode = u => new Promise(res => { const n = new Image; n.onload = () => { const c = document.createElement('canvas'); c.width = 240; c.height = 60; const x = c.getContext('2d'); x.drawImage(n, 0, 0); res(x.getImageData(0, 0, 240, 60).data); }; n.src = u; });
    const url = b => new Promise(r => { const f = new FileReader; f.onload = () => r(f.result); f.readAsDataURL(b); });
    const diff = (a, b) => { let n = 0; for (let i = 0; i < a.length; i += 4) if (a[i] !== b[i] || a[i + 1] !== b[i + 1] || a[i + 2] !== b[i + 2] || a[i + 3] !== b[i + 3]) n++; return n; };
    const html = document.createElement('canvas'), hx = html.getContext('2d'); await draw(html, hx);
    const off = new OffscreenCanvas(240, 60), ox = off.getContext('2d'); await draw(off, ox);
    const Hg = hx.getImageData(0, 0, 240, 60).data, hu = html.toDataURL(), Hu = await decode(hu), Hb = await decode(await url(await new Promise(r => html.toBlob(r))));
    const Og = ox.getImageData(0, 0, 240, 60).data, ou = await url(await off.convertToBlob()), Ou = await decode(ou);
    return { native: /native/i.test(document.createElement('canvas').toDataURL.toString()), osc: hu === ou, htmlGidVsUrl: diff(Hg, Hu), htmlGidVsBlob: diff(Hg, Hb), offGidVsBlob: diff(Og, Ou), htmlVsOffGid: diff(Hg, Og) };
  });
  // ---------- scrollbar measured three ways ----------
  out.scrollbar = T(() => { const d = document.createElement('div'); d.style.cssText = 'width:100px;height:100px;overflow:scroll;position:absolute;left:-999px'; const k = document.createElement('div'); k.style.cssText = 'width:100%;height:300px'; d.appendChild(k); document.body.appendChild(d);
    const r = { offsetMinusClient: d.offsetWidth - d.clientWidth, viaChildRect: 100 - k.getBoundingClientRect().width, viaChildOffset: 100 - k.offsetWidth, viaScrollbarEntry: 100 - (new DOMRect(0, 0, k.clientWidth, 1)).width }; d.remove(); return r; });
  out.webdriverNative = T(() => navigator.webdriver);

  // ---------- audio: repeat reads must be stable, copyFromChannel must match getChannelData ----------
  at('sound');
  out.audio = await TA(async () => {
    const oc = new OfflineAudioContext(1, 44100, 44100), o = oc.createOscillator(); o.type = 'triangle'; o.frequency.value = 10000;
    const comp = oc.createDynamicsCompressor(); o.connect(comp); comp.connect(oc.destination); o.start(0);
    const buf = await oc.startRendering(); const sum = a => { let s = 0; for (let i = 4500; i < 5000; i++) s += Math.abs(a[i]); return s; };
    const a1 = buf.getChannelData(0), s1 = sum(a1), a2 = buf.getChannelData(0), s2 = sum(a2), s3 = sum(buf.getChannelData(0));
    const dst = new Float32Array(1000); buf.copyFromChannel(dst, 0, 4500); let cd = 0; for (let i = 0; i < 500; i++) if (dst[i] !== a1[4500 + i]) cd++;
    const buf2 = await (async () => { const c2 = new OfflineAudioContext(1, 44100, 44100), o2 = c2.createOscillator(); o2.type = 'triangle'; o2.frequency.value = 10000; const k = c2.createDynamicsCompressor(); o2.connect(k); k.connect(c2.destination); o2.start(0); return c2.startRendering(); })();
    const dstFirst = new Float32Array(1000); buf2.copyFromChannel(dstFirst, 0, 4500); const viaGet = buf2.getChannelData(0); let cd2 = 0; for (let i = 0; i < 500; i++) if (dstFirst[i] !== viaGet[4500 + i]) cd2++;
    // the start of a rendered signal is exactly zero in the browser's own output, and samples the page wrote itself (copyToChannel) read back as written
    const zeroHead = Array.prototype.filter.call(a1.subarray(0, 100), x => x !== 0).length;
    const tb = new AudioBuffer({ length: 2000, sampleRate: 44100 }); tb.copyToChannel(new Float32Array(2000).fill(Math.random()), 0); const tf = tb.getChannelData(0)[0]; const trapDiff = Array.prototype.filter.call(tb.getChannelData(0), x => x !== tf).length;
    return { sum1: s1, sum2: s2, sum3: s3, stableReads: s1 === s2 && s2 === s3, copyVsGetDiff: cd, copyFirstThenGetDiff: cd2, sameAcrossRenders: s1 === sum(viaGet), zeroHead, trapDiff };
  });
  // ---------- webgl readPixels vs toDataURL of the same canvas, block vs whole reads, measureText ----------
  out.coherence = await TA(async () => {
    const r = {};
    const c = document.createElement('canvas'); c.width = 128; c.height = 96; const gl = c.getContext('webgl', { preserveDrawingBuffer: true });
    gl.enable(gl.SCISSOR_TEST); for (let i = 0; i < 12; i++) { gl.scissor(i * 10, i * 7, 40, 30); gl.clearColor(i / 12, 1 - i / 12, (i * 37 % 255) / 255, 1); gl.clear(gl.COLOR_BUFFER_BIT); }
    const px = new Uint8Array(128 * 96 * 4); gl.readPixels(0, 0, 128, 96, gl.RGBA, gl.UNSIGNED_BYTE, px);
    const img = await loaded(c.toDataURL('image/png')), c2 = document.createElement('canvas'); c2.width = 128; c2.height = 96; const x2 = c2.getContext('2d'); x2.drawImage(img, 0, 0); const dec = x2.getImageData(0, 0, 128, 96).data;
    let d = 0; for (let y = 0; y < 96; y++) for (let x = 0; x < 128; x++) { const a = ((95 - y) * 128 + x) * 4, b = (y * 128 + x) * 4; if (px[a] !== dec[b] || px[a + 1] !== dec[b + 1] || px[a + 2] !== dec[b + 2]) d++; }
    r.glReadVsUrlDiffPixels = d; r.glPixels = 128 * 96;
    const px2 = new Uint8Array(128 * 96 * 4); gl.readPixels(0, 0, 128, 96, gl.RGBA, gl.UNSIGNED_BYTE, px2); let rep = 0; for (let i = 0; i < px.length; i++) if (px[i] !== px2[i]) rep++; r.glRepeatDiffBytes = rep;
    const sub = new Uint8Array(20 * 20 * 4); gl.readPixels(30, 20, 20, 20, gl.RGBA, gl.UNSIGNED_BYTE, sub); let sd = 0; for (let y = 0; y < 20; y++) for (let x = 0; x < 20; x++) { const a = ((20 + y) * 128 + 30 + x) * 4, b = (y * 20 + x) * 4; if (px[a] !== sub[b] || px[a + 1] !== sub[b + 1] || px[a + 2] !== sub[b + 2]) sd++; } r.glSubVsWholeDiffPixels = sd;
    // 2d block vs whole, 8x8 block (the smallest block that is noised)
    const c3 = document.createElement('canvas'); c3.width = 200; c3.height = 120; const x3 = scene(c3); const big = x3.getImageData(0, 0, 200, 120).data; const blk = x3.getImageData(60, 30, 8, 8).data; let bd = 0; for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) { const a = ((30 + y) * 200 + 60 + x) * 4, b = (y * 8 + x) * 4; if (big[a] !== blk[b] || big[a + 1] !== blk[b + 1] || big[a + 2] !== blk[b + 2]) bd++; } r.block8VsWholeDiff = bd;
    // text metrics
    const m = c3.getContext('2d'); m.font = '16px Arial'; r.mtWidth = m.measureText('Cwm fjordbank glyphs vext quiz').width; r.mtOwnWidth = !!Object.getOwnPropertyDescriptor(m.measureText('x'), 'width');
    r.mtBoxMinusWidth = (() => { const t = m.measureText('Cwm fjordbank glyphs vext quiz'); return +(t.actualBoundingBoxRight + t.actualBoundingBoxLeft - t.width).toFixed(4); })();
    return r;
  });

  // ---------- a picture the graphics card calculates (slow and quick ramps), read into an array, into a buffer of the card (WebGL 2), and through toDataURL ----------
  out.glPicture = await TA(async () => {
    const c = document.createElement('canvas'), W = c.width = 96, H = c.height = 64, gl = c.getContext('webgl2', { preserveDrawingBuffer: true, antialias: false }), r = {};
    if (!gl) return null;
    const shader = (t, s) => { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); return x; }, p = gl.createProgram(), P = gl.PIXEL_PACK_BUFFER;
    gl.attachShader(p, shader(gl.VERTEX_SHADER, 'attribute vec2 a; varying vec2 v; void main() { v = a; gl_Position = vec4(a, 0., 1.); }'));
    gl.attachShader(p, shader(gl.FRAGMENT_SHADER, 'precision highp float; varying vec2 v; void main() { gl_FragColor = vec4(sin(v.x * 3.1) * .5 + .5, v.y * .5 + .5, cos(v.x * v.y * 7.) * .5 + .5, 1.); }'));
    gl.linkProgram(p); gl.useProgram(p); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0); gl.drawArrays(gl.TRIANGLES, 0, 3);
    const array = (x, y, w, h) => { const d = new Uint8Array(w * h * 4); gl.readPixels(x, y, w, h, gl.RGBA, gl.UNSIGNED_BYTE, d); return d; };
    const buffer = (x, y, w, h) => { const d = new Uint8Array(w * h * 4); gl.bindBuffer(P, gl.createBuffer()); gl.bufferData(P, d.length, gl.STREAM_READ); gl.readPixels(x, y, w, h, gl.RGBA, gl.UNSIGNED_BYTE, 0); gl.getBufferSubData(P, 0, d); gl.bindBuffer(P, null); return d; };
    const differ = (a, b) => { let n = 0; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) n++; return n; }, whole = array(0, 0, W, H);
    r.buffer = [differ(whole, buffer(0, 0, W, H)), differ(array(9, 5, 40, 30), buffer(9, 5, 40, 30))];
    const c2 = document.createElement('canvas'); c2.width = W; c2.height = H; const x2 = c2.getContext('2d', { willReadFrequently: true }); x2.drawImage(await loaded(c.toDataURL()), 0, 0); const url = x2.getImageData(0, 0, W, H).data;
    r.fromUrl = 0; for (let y = 0; y < H; y++) for (let i = 0; i < W * 4; i++) if (whole[(H - 1 - y) * W * 4 + i] !== url[y * W * 4 + i]) r.fromUrl++;
    r.strange = gl.getError(); r.hash = hash(whole); return r;
  });

  // How many threads can this browser really run at once?  This is what a website measures with parallel workers and compares with
  // navigator.hardwareConcurrency: one worker runs a fixed amount of work alone (T1), then k workers run it together (wall time W);
  // k * T1 / W is the real parallelism.  Nothing here is changed by GhostCore; it is reported next to the claim.
  at('processor');
  out.parallel = await TA(async () => {
    const claim = navigator.hardwareConcurrency, k = Math.min(Math.max(claim, 2), 32);
    const src = 'onmessage=e=>{if(e.data==="warm"){postMessage("ready");return}const t0=performance.now();let x=0;for(let i=0;i<3e7;i++){x+=Math.sqrt(i+x%7)}postMessage({t:performance.now()-t0,x:x>0})}';
    const url = URL.createObjectURL(new Blob([src], { type: 'text/javascript' }));
    const make = n => Promise.all(Array.from({ length: n }, () => new Promise(res => { const w = new Worker(url); w.onmessage = () => res(w); w.postMessage('warm'); })));
    const run = async n => { const ws = await make(n); const t0 = performance.now(); const times = await Promise.all(ws.map(w => new Promise(res => { w.onmessage = e => { res(e.data.t); w.terminate(); }; w.postMessage('go'); }))); return { wall: performance.now() - t0, each: times }; };
    await run(1);
    const alone = (await run(1)).each[0];
    const together = await run(k);
    return { claim, k, aloneMs: +alone.toFixed(1), wallMs: +together.wall.toFixed(1), parallelism: +((k * alone) / together.wall).toFixed(2) };
  });

  // ---------- WebRTC and global names ----------
  // Found by running a scanner in a profile and in an ordinary Chrome (2026-12-06): the profile gathered no ICE candidates at all and its
  // window held 4 more names.  Both are read here from the profile and from the untouched browser, so the difference (or its absence) is on record.
  // No STUN server is contacted unless run_probe.py --stun asks for it: host candidates only (Chrome shows them as .local names).
  at('calls');
  out.webrtc = await TA(async () => {
    // `type` / `webkitType` tell a switched-off WebRTC (mode "Disabled": both undefined) from a working one
    // `inWin` / `webkitIn`: the NAME exists even when its value is undefined (fix 16's "Disabled" left it there; a browser without WebRTC has no such name)
    const r = { type: typeof RTCPeerConnection, webkitType: typeof window.webkitRTCPeerConnection, inWin: 'RTCPeerConnection' in window, webkitIn: 'webkitRTCPeerConnection' in window };
    if (typeof RTCPeerConnection !== 'function') return r;
    Object.assign(r, { ctorNative: /\[native code\]/.test(Function.prototype.toString.call(RTCPeerConnection)), protoCtor: RTCPeerConnection.prototype.constructor === RTCPeerConnection,
                generateCertificate: typeof RTCPeerConnection.generateCertificate, webkitSame: window.webkitRTCPeerConnection === RTCPeerConnection });
    // the KIND of an address, never the address: an ordinary Chrome shows its LAN address as an mDNS name ("xxxx.local")
    const kindOf = (x) => {
      const a = x.split(' ')[4] || '', t = (/ typ (\w+)/.exec(x) || [])[1] || '?';
      const k = /\.local$/.test(a) ? 'mdns' : /^(10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.)/.test(a) ? 'ipv4-private' : /^\d+\.\d+\.\d+\.\d+$/.test(a) ? 'ipv4-public' : /^fe80:/i.test(a) ? 'ipv6-linklocal' : a.indexOf(':') >= 0 ? 'ipv6' : 'other';
      return t + '/' + k;
    };
    const gather = async (servers, ms) => {
      const pc = new RTCPeerConnection({ iceServers: servers });
      const c = []; pc.onicecandidate = e => { if (e.candidate) c.push(e.candidate.candidate); };
      pc.createDataChannel('x'); await pc.setLocalDescription(await pc.createOffer());
      await new Promise(res => setTimeout(res, ms));
      const kinds = {}; for (const x of c) { const k = kindOf(x); kinds[k] = (kinds[k] || 0) + 1; }
      const types = c.map(x => (/ typ (\w+)/.exec(x) || [])[1]).join(',');
      pc.close();
      return { n: c.length, types, kinds };
    };
    try {
      r.constructs = true;
      const g = await gather([], 1500);
      r.candidates = g.n; r.types = g.types; r.kinds = g.kinds;
    } catch (e) { r.constructs = false; r.error = String(e).slice(0, 120); }
    // only when the launcher asks for it (run_probe.py --stun): one request to Google's public STUN server, like any WebRTC test page
    if (r.constructs && asked.get('stun') === '1') {
      try { const g = await gather([{ urls: 'stun:stun.l.google.com:19302' }], 3500); r.stunCandidates = g.n; r.stunKinds = g.kinds; }
      catch (e) { r.stunError = String(e).slice(0, 120); }
    }
    return r;
  });
  out.windowNames = T(() => Object.getOwnPropertyNames(window).sort());
  // The battery (fix 21): getBattery() must answer the browser's own BatteryManager (instanceof, no own keys, native getters), and its state
  // must be one Windows can report and one that fits the claimed machine (a desktop-class GPU has no battery).
  out.battery = await TA(async () => {
    if (typeof navigator.getBattery !== 'function' || typeof BatteryManager !== 'function') return { present: false };
    const b = await navigator.getBattery();
    const d = Object.getOwnPropertyDescriptor(BatteryManager.prototype, 'level');
    const num = v => (v === Infinity ? 'Infinity' : v);
    return { present: true, inst: b instanceof BatteryManager, own: Object.getOwnPropertyNames(b).length, ctor: Object.getPrototypeOf(b).constructor.name,
             getter: d && d.get ? d.get.toString() : null, vals: [b.level, b.charging, b.chargingTime, b.dischargingTime].map(num) };
  });

  // The position a website gets once the person allows it.  Asked only when the profile has one of its own (the browser would ask the network for the real one).
  if (asked.get('place') === '1') out.position = await TA(() => new Promise(done => {
    const over = setTimeout(() => done({ error: 'no answer within 8 s' }), 8000), give = v => { clearTimeout(over); done(v); };
    navigator.geolocation.getCurrentPosition(p => give({ lat: p.coords.latitude, lng: p.coords.longitude, accuracy: p.coords.accuracy }), e => give({ error: ['', 'refused', 'not available', 'too slow'][e.code] || e.message }));
  }));

  // An ordinary link that opens a new tab (target="_blank", so without an opener), last because it takes the focus.  Chromium 158 gives such a page no renderer
  // before the DevTools supervisor lets it go; the supervisor waited for answers first, and the tab stayed empty for 50 s (found 27 Dec 2026).
  at('a new tab');
  out.newTab = await TA(() => new Promise(done => {
    const channel = new BroadcastChannel('probe-tab'), a = document.createElement('a'), t0 = Date.now();
    const give = v => { channel.close(); done(v); };
    channel.onmessage = e => give(Object.assign(e.data, { ms: Date.now() - t0 }));
    setTimeout(() => give('did not answer within 9 s'), 9000);
    a.href = '/tab.html'; a.target = '_blank'; document.body.appendChild(a); a.click();
  }));

  try { await fetch('/report?key=' + encodeURIComponent(asked.get('key') || ''), { method: 'POST', body: JSON.stringify(out) }); } catch (e) { /* GhostCore ended in the meantime */ }
  window.__done = true;
  if (asked.get('close') === '1') window.close();
})();
