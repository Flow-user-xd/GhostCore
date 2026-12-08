/* GhostCore fingerprint audit probe.
   Runs unchanged in a window, iframe or any kind of worker and returns:
     values - what a website would read (UA, timezone, WebGL, canvas, audio ...)
     shape  - the "shape" of the browser APIs (names, lengths, descriptors, native-ness)
     errors - the error text/stack produced when hooked APIs are misused
   The harness diffs `shape`/`errors` against an untouched browser: any difference is a tell. */
(function (g) {
  const HAS_DOC = typeof document !== 'undefined';

  function fnSig(f) {
    if (typeof f !== 'function') return null;
    let ts;
    try { ts = Function.prototype.toString.call(f); } catch (e) { ts = 'ERR:' + e.message; }
    return {
      name: f.name, length: f.length,
      native: /\{\s*\[native code\]\s*\}\s*$/.test(ts),
      tsOK: ts.indexOf(f.name) !== -1 || f.name === '',
      ownKeys: Reflect.ownKeys(f).map(String).join(','),
      protoIsFunction: Object.getPrototypeOf(f) === Function.prototype,
    };
  }
  function descSig(obj, key) {
    const d = Object.getOwnPropertyDescriptor(obj, key);
    if (!d) return null;
    return {
      kind: ('get' in d || 'set' in d) ? 'accessor' : 'data',
      enumerable: d.enumerable, configurable: d.configurable, writable: d.writable,
      get: fnSig(d.get), set: fnSig(d.set),
      value: typeof d.value === 'function' ? fnSig(d.value) : typeof d.value,
    };
  }
  function shapeOf(obj) {
    const keys = Reflect.ownKeys(obj);
    const desc = {};
    for (const k of keys) { try { desc[String(k)] = descSig(obj, k); } catch (e) { desc[String(k)] = 'ERR'; } }
    return { keys: keys.map(String), desc };
  }
  function get(path) {
    try { return path.split('.').reduce((o, k) => o[k], g); } catch (e) { return undefined; }
  }
  const SHAPE_TARGETS = [
    'Navigator.prototype', 'WorkerNavigator.prototype', 'Screen.prototype',
    'HTMLCanvasElement.prototype', 'CanvasRenderingContext2D.prototype',
    'OffscreenCanvas.prototype', 'OffscreenCanvasRenderingContext2D.prototype',
    'WebGLRenderingContext.prototype', 'WebGL2RenderingContext.prototype',
    'AudioBuffer.prototype', 'AnalyserNode.prototype', 'BaseAudioContext.prototype',
    'Intl.DateTimeFormat', 'Intl.DateTimeFormat.prototype', 'Intl.NumberFormat.prototype',
    'Date', 'Date.prototype', 'Function.prototype', 'Object', 'Error', 'Reflect', 'Proxy',
    'RTCPeerConnection.prototype', 'MediaDevices.prototype', 'Permissions.prototype',
    'HTMLIFrameElement.prototype', 'Element.prototype', 'Document.prototype',
    'Worker', 'SharedWorker', 'URL', 'Notification', 'PluginArray.prototype',
    'SpeechSynthesis.prototype', 'NetworkInformation.prototype', 'BatteryManager.prototype',
    'navigator', 'screen', 'performance', 'console', 'history', 'location',
  ];

  const PROBES = {
    'canvas.toDataURL':   () => HTMLCanvasElement.prototype.toDataURL.call({}),
    'canvas.toBlob':      () => HTMLCanvasElement.prototype.toBlob.call({}),
    'canvas.getContext':  () => HTMLCanvasElement.prototype.getContext.call({}),
    'ctx.getImageData':   () => CanvasRenderingContext2D.prototype.getImageData.call({}, 0, 0, 1, 1),
    'ctx.measureText':    () => CanvasRenderingContext2D.prototype.measureText.call({}, 'a'),
    'gl.getParameter':    () => WebGLRenderingContext.prototype.getParameter.call({}, 1),
    'gl2.getParameter':   () => WebGL2RenderingContext.prototype.getParameter.call({}, 1),
    'gl.readPixels':      () => WebGLRenderingContext.prototype.readPixels.call({}, 0, 0, 1, 1, 6408, 5121, new Uint8Array(4)),
    'gl.getExtension':    () => WebGLRenderingContext.prototype.getExtension.call({}, 'x'),
    'audio.getChannelData': () => AudioBuffer.prototype.getChannelData.call({}, 0),
    'analyser.getFloatFrequencyData': () => AnalyserNode.prototype.getFloatFrequencyData.call({}, new Float32Array(1)),
    'nav.hardwareConcurrency': () => Object.getOwnPropertyDescriptor((g.Navigator || g.WorkerNavigator).prototype, 'hardwareConcurrency').get.call({}),
    'nav.userAgent':      () => Object.getOwnPropertyDescriptor((g.Navigator || g.WorkerNavigator).prototype, 'userAgent').get.call({}),
    'nav.platform':       () => Object.getOwnPropertyDescriptor((g.Navigator || g.WorkerNavigator).prototype, 'platform').get.call({}),
    'nav.languages':      () => Object.getOwnPropertyDescriptor((g.Navigator || g.WorkerNavigator).prototype, 'languages').get.call({}),
    'screen.width':       () => Object.getOwnPropertyDescriptor(Screen.prototype, 'width').get.call({}),
    'date.getTimezoneOffset': () => Date.prototype.getTimezoneOffset.call({}),
    'date.toString':      () => Date.prototype.toString.call({}),
    'intl.resolvedOptions': () => Intl.DateTimeFormat.prototype.resolvedOptions.call({}),
    'intl.format':        () => Intl.DateTimeFormat.prototype.format,
    'fn.toString':        () => Function.prototype.toString.call({}),
  };

  function frames(stack) {
    // keep only "who called whom" - drop URLs, lines and columns, so only structure remains
    return String(stack || '').split('\n').slice(1).map(l => l.trim().replace(/\(.*\)$/, '').replace(/ ?(https?|chrome-extension|blob|file):\/\/\S+/g, ' <url>').replace(/:\d+:\d+/g, '')).join(' | ');
  }

  function hashStr(s) { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0).toString(16); }

  async function run(label) {
    const out = { label: label || 'ctx', context: HAS_DOC ? 'window' : (g.constructor && g.constructor.name) || 'worker', values: {}, shape: {}, errors: {}, leaks: [] };
    const V = out.values;
    const n = g.navigator;

    V.nav = {
      userAgent: n.userAgent, platform: n.platform, appVersion: n.appVersion, vendor: n.vendor,
      language: n.language, languages: Array.from(n.languages || []), hardwareConcurrency: n.hardwareConcurrency,
      deviceMemory: n.deviceMemory, maxTouchPoints: n.maxTouchPoints, webdriver: n.webdriver,
      product: n.product, productSub: n.productSub, cookieEnabled: n.cookieEnabled, ownNames: Object.getOwnPropertyNames(n),
    };
    try {
      if (n.userAgentData) {
        V.uaData = { brands: n.userAgentData.brands.map(b => b.brand + '/' + b.version), mobile: n.userAgentData.mobile, platform: n.userAgentData.platform };
        V.uaHigh = await n.userAgentData.getHighEntropyValues(['architecture', 'bitness', 'model', 'platformVersion', 'uaFullVersion', 'fullVersionList', 'wow64']);
        V.uaHigh.fullVersionList = (V.uaHigh.fullVersionList || []).map(b => b.brand + '/' + b.version);
        delete V.uaHigh.brands;
      }
    } catch (e) { V.uaDataErr = String(e); }

    // ---- time / locale
    try {
      const jan = new Date(2025, 0, 15, 12), jul = new Date(2025, 6, 15, 12);
      const utcJan = Date.UTC(2025, 0, 15, 12), utcJul = Date.UTC(2025, 6, 15, 12);
      V.time = {
        offsetNow: new Date().getTimezoneOffset(), offsetJan: jan.getTimezoneOffset(), offsetJul: jul.getTimezoneOffset(),
        toStringJul: new Date(utcJul).toString(), toStringJan: new Date(utcJan).toString(),
        toTimeString: new Date(utcJul).toTimeString(), toDateString: new Date(utcJul).toDateString(),
        intlTz: Intl.DateTimeFormat().resolvedOptions().timeZone, intlLocale: Intl.DateTimeFormat().resolvedOptions().locale,
        numberLocale: new Intl.NumberFormat().resolvedOptions().locale, collatorLocale: new Intl.Collator().resolvedOptions().locale,
        longNameJul: new Date(utcJul).toLocaleTimeString('en-US', { timeZoneName: 'long' }),
        shortNameJan: new Date(utcJan).toLocaleTimeString('en-US', { timeZoneName: 'short' }),
        localeString: new Date(utcJul).toLocaleString(), localeDate: new Date(utcJul).toLocaleDateString(),
        formatToParts: new Intl.DateTimeFormat(undefined, { timeStyle: 'long', dateStyle: 'short' }).formatToParts(new Date(utcJul)).map(p => p.value).join(''),
        explicitNY: new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', timeStyle: 'long' }).format(new Date(utcJul)),
        // internal consistency: local-time constructors must agree with the reported offset
        ctorMinusUtcJul: (jul.getTime() - utcJul) / 60000, ctorMinusUtcJan: (jan.getTime() - utcJan) / 60000,
        isoFromLocalJul: jul.toISOString(),
        parseLocal: (Date.parse('2025-07-15T12:00:00') - utcJul) / 60000,
        getHoursOfUtcJul: new Date(utcJul).getHours(), getUTCHours: new Date(utcJul).getUTCHours(),
        relative: new Intl.RelativeTimeFormat().resolvedOptions().locale,
        numberFmt: (1234567.891).toLocaleString(), listFmt: new Intl.ListFormat().format(['a', 'b', 'c']),
      };
    } catch (e) { V.timeErr = String(e); }

    // ---- WebGL / canvas / audio (works in window and in workers via OffscreenCanvas)
    const mkCanvas = (w, h) => HAS_DOC ? Object.assign(document.createElement('canvas'), { width: w, height: h }) : new OffscreenCanvas(w, h);
    try {
      for (const kind of ['webgl', 'webgl2']) {
        const c = mkCanvas(64, 64); const gl = c.getContext(kind);
        if (!gl) { V[kind] = null; continue; }
        const ext = gl.getExtension('WEBGL_debug_renderer_info');
        const exts = (gl.getSupportedExtensions() || []).sort();
        V[kind] = {
          vendor: gl.getParameter(gl.VENDOR), renderer: gl.getParameter(gl.RENDERER), version: gl.getParameter(gl.VERSION),
          glsl: gl.getParameter(gl.SHADING_LANGUAGE_VERSION),
          unmaskedVendor: ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : null, unmaskedRenderer: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : null,
          maxTex: gl.getParameter(gl.MAX_TEXTURE_SIZE), maxViewport: Array.from(gl.getParameter(gl.MAX_VIEWPORT_DIMS)),
          lineWidth: Array.from(gl.getParameter(gl.ALIASED_LINE_WIDTH_RANGE)), pointSize: Array.from(gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE)),
          extCount: exts.length, extHash: hashStr(exts.join(',')),
          precisionHighFloat: (p => [p.rangeMin, p.rangeMax, p.precision])(gl.getShaderPrecisionFormat(gl.FRAGMENT_SHADER, gl.HIGH_FLOAT)),
        };
      }
    } catch (e) { V.webglErr = String(e); }

    try {
      const draw = (c) => {
        const x = c.getContext('2d'); x.fillStyle = '#f60'; x.fillRect(10, 10, 100, 40);
        x.font = '16px Arial'; x.fillStyle = '#069'; x.fillText('GhostCore é中😀 1.234', 4, 30);
        const gr = x.createLinearGradient(0, 0, 120, 0); gr.addColorStop(0, 'red'); gr.addColorStop(1, 'blue'); x.fillStyle = gr; x.fillRect(0, 50, 120, 20);
        return x;
      };
      const c1 = mkCanvas(140, 80), c2 = mkCanvas(140, 80); draw(c1); draw(c2);
      const url = (c) => c.toDataURL ? c.toDataURL() : null;
      const px = (c) => { const d = c.getContext('2d').getImageData(0, 0, 140, 80).data; let s = 0; for (let i = 0; i < d.length; i++) s = (s * 31 + d[i]) >>> 0; return s.toString(16); };
      // exactness: flat colour must come back untouched if the hook is meant to be invisible on trivial content
      const flat = mkCanvas(16, 16), fx = flat.getContext('2d'); fx.fillStyle = 'rgb(10,20,30)'; fx.fillRect(0, 0, 16, 16);
      const fd = fx.getImageData(0, 0, 16, 16).data; const distinct = new Set(); for (let i = 0; i < fd.length; i += 4) distinct.add(fd[i] + ',' + fd[i + 1] + ',' + fd[i + 2] + ',' + fd[i + 3]);
      V.canvas = {
        hashUrl1: url(c1) ? hashStr(url(c1)) : null, hashUrl2: url(c2) ? hashStr(url(c2)) : null, hashUrlRepeat: url(c1) ? hashStr(url(c1)) : null,
        hashPx1: px(c1), hashPx2: px(c2), flatDistinct: Array.from(distinct).slice(0, 5), flatDistinctCount: distinct.size,
      };
      if (typeof OffscreenCanvas !== 'undefined' && HAS_DOC) {
        const oc = new OffscreenCanvas(140, 80); draw(oc); V.canvas.hashPxOffscreen = px(oc);
      }
    } catch (e) { V.canvasErr = String(e); }

    try {
      const Ctx = g.OfflineAudioContext || g.webkitOfflineAudioContext;
      if (Ctx) {
        const run1 = async () => {
          const ac = new Ctx(1, 44100, 44100); const o = ac.createOscillator(); o.type = 'triangle'; o.frequency.value = 10000;
          const comp = ac.createDynamicsCompressor(); o.connect(comp); comp.connect(ac.destination); o.start(0);
          const buf = await ac.startRendering(); const d = buf.getChannelData(0); let s = 0; for (let i = 4500; i < 5000; i++) s += Math.abs(d[i]);
          return { sum: s, hash: hashStr(Array.from(d.slice(4500, 4600)).join(',')) };
        };
        const a = await run1(), b = await run1(); V.audio = { first: a, repeat: b };
      }
    } catch (e) { V.audioErr = String(e); }

    // ---- window-only
    if (HAS_DOC) {
      V.screen = {
        width: screen.width, height: screen.height, availWidth: screen.availWidth, availHeight: screen.availHeight, colorDepth: screen.colorDepth,
        pixelDepth: screen.pixelDepth, dpr: devicePixelRatio, innerWidth, innerHeight, outerWidth, outerHeight, screenX, screenY,
        mqDeviceWidth: matchMedia(`(device-width: ${screen.width}px)`).matches, mqDeviceHeight: matchMedia(`(device-height: ${screen.height}px)`).matches,
        mqDppx: matchMedia(`(resolution: ${devicePixelRatio}dppx)`).matches, mqMinWidthInner: matchMedia(`(width: ${innerWidth}px)`).matches,
        orientationType: screen.orientation && screen.orientation.type,
      };
      V.misc = {
        plugins: n.plugins.length, mimeTypes: n.mimeTypes.length, hasChrome: typeof g.chrome, chromeKeys: g.chrome ? Object.keys(g.chrome).sort() : [],
        notification: typeof Notification !== 'undefined' ? Notification.permission : null,
        connection: n.connection ? { effectiveType: n.connection.effectiveType, rtt: n.connection.rtt, downlink: n.connection.downlink, saveData: n.connection.saveData } : null,
        voices: g.speechSynthesis ? g.speechSynthesis.getVoices().length : null,
        windowGhostKeys: Reflect.ownKeys(g).map(String).filter(k => /ghost|omni|stealth|__tmp|cfg__|spoof/i.test(k)),
        docGhostAttrs: Array.from(document.documentElement.attributes).map(a => a.name).filter(k => /ghost|omni|stealth/i.test(k)),
      };
      try { V.misc.permNotifications = (await n.permissions.query({ name: 'notifications' })).state; } catch (e) { V.misc.permNotifications = 'ERR'; }
      try { V.misc.devices = (await n.mediaDevices.enumerateDevices()).length; } catch (e) { V.misc.devices = 'ERR'; }
    }

    // ---- shape + error stacks (diffed against an untouched browser by the harness)
    for (const path of SHAPE_TARGETS) { const o = get(path); if (o && (typeof o === 'object' || typeof o === 'function')) out.shape[path] = shapeOf(o); }
    out.shape['globalKeys'] = { keys: Reflect.ownKeys(g).map(String), desc: {} };
    for (const [name, fn] of Object.entries(PROBES)) {
      try { const r = fn(); out.errors[name] = { threw: false, result: typeof r === 'function' ? fnSig(r) : String(r).slice(0, 60) }; }
      catch (e) { out.errors[name] = { threw: true, name: e && e.name, message: e && e.message, frames: frames(e && e.stack), raw: String(e && e.stack || '').slice(0, 600) }; }
    }
    for (const [k, v] of Object.entries(out.errors)) if (v.raw && /chrome-extension|inject\.js|config\.js|ghost|omni/i.test(v.raw)) out.leaks.push('stack leak in ' + k);
    return out;
  }
  g.__gcAudit = run;
})(typeof self !== 'undefined' ? self : this);
