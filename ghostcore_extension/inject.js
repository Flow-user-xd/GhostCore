// GhostCore Anti-Detect Engine v3.0 (GoLogin/Multilogin Spec Anti-Fingerprinting)
// Covers: Canvas, WebGL parameters & extensions, AudioContext, Media Devices, Font Metrics,
// Speech Synthesis, Battery API, Screen & Orientation, Navigator Plugins, and WebRTC.
(function ghostMain() {
  const cfg = Object.assign({},
    (typeof window !== 'undefined' && (window.__ghost_tmp_cfg__ || window.__GHOST_CONFIG || window.__omni_tmp_cfg__ || window.__OMNI_CONFIG)) ||
    (typeof self !== 'undefined' && (self.__ghost_tmp_cfg__ || self.__GHOST_CONFIG || self.__omni_tmp_cfg__ || self.__OMNI_CONFIG)) ||
    {}
  );
  try {
    if (typeof window !== 'undefined') {
      delete window.__ghost_tmp_cfg__;
      delete window.__GHOST_CONFIG;
      delete window.__omni_tmp_cfg__;
      delete window.__OMNI_CONFIG;
    }
    if (typeof self !== 'undefined') {
      delete self.__ghost_tmp_cfg__;
      delete self.__GHOST_CONFIG;
      delete self.__omni_tmp_cfg__;
      delete self.__OMNI_CONFIG;
    }
  } catch(e) {}

  // Noise seeds & Hardware config
  const rShift = cfg.canvasR || 13;
  const gShift = cfg.canvasG || 17;
  const bShift = cfg.canvasB || 23;
  const pixelStride = cfg.canvasStride || 8;
  // Pixel noise.  Whether a pixel is touched, and whether it moves up or down, depends only on its POSITION in the
  // canvas (x, y) and on the profile's seed, never on where it sits inside the buffer that was read.  The same pixel
  // therefore gets the same change in getImageData of any region, toDataURL, toBlob, WebGL readPixels and inside workers
  // (stealth_engine.py carries a copy of this function), so reading a canvas in pieces and reading it whole agree.
  const noiseSalt = (cfg.canvasSalt | 0);
  const noisePhase = ((cfg.canvasPhase | 0) % pixelStride + pixelStride) % pixelStride;
  const rDelta = (rShift >= -1 && rShift <= 1) ? rShift : ((rShift % 3) - 1);
  const gDelta = (gShift >= -1 && gShift <= 1) ? gShift : ((gShift % 3) - 1);
  const bDelta = (bShift >= -1 && bShift <= 1) ? bShift : ((bShift % 3) - 1);
  function pixelNoise(x, y) {
    let h = Math.imul((((y & 0xFFFF) << 16) | (x & 0xFFFF)) ^ noiseSalt, 0x9E3779B1);
    h ^= h >>> 15; h = Math.imul(h, 0x85EBCA6B); h ^= h >>> 13; h ^= h >>> 16;
    if (((h >>> 1) % pixelStride) !== noisePhase) return 0;
    return (h & 1) ? 1 : -1;
  }
  // Trivial content carries no fingerprint and is left exactly as drawn: flat fills, QR codes, simple charts - and hard-edged blocks of
  // solid colour, which is what a noise detector draws (Pixelscan draws 14 solid colours, sends them through toDataURL and fails the
  // browser when ONE pixel comes back different).  What differs between machines is anti-aliasing: text edges, curves, gradients.  A
  // pixel of that kind differs from BOTH of its neighbours on a row or on a column; in flat or hard-edged content every pixel equals
  // one of them.  A picture is rich when it has 8 colours and at least 8 such pixels.  w = width of the block d holds.
  function isRichPixels(d, w) {
    const seen = new Set();
    const n = d.length >> 2;
    w = (w | 0) > 0 ? (w | 0) : n;
    const rows = Math.floor(n / w);
    const key = (o) => ((d[o] << 24) | (d[o + 1] << 16) | (d[o + 2] << 8) | d[o + 3]) >>> 0;
    let soft = 0;
    for (let i = 0, o = 0; i < n; i++, o += 4) {
      if (d[o + 3] === 0) continue;
      const k = key(o);
      if (seen.size < 8) seen.add(k);
      const x = i % w, y = (i / w) | 0;
      if ((x > 0 && x < w - 1 && k !== key(o - 4) && k !== key(o + 4)) ||
          (y > 0 && y < rows - 1 && k !== key(o - 4 * w) && k !== key(o + 4 * w))) {
        if (++soft >= 8 && seen.size >= 8) return true;
      }
    }
    return soft >= 8 && seen.size >= 8;
  }
  // d = RGBA bytes of a w*h block whose first pixel is at canvas position (x0, y0).  flipH > 0 means the rows run
  // bottom-to-top inside a framebuffer that is flipH pixels high (WebGL readPixels), so positions are mapped to the
  // same top-left coordinates a 2D canvas uses.
  // Only fully opaque pixels are changed.  A canvas keeps its pixels premultiplied by alpha, so a colour change on a
  // semi-transparent pixel (text edges, rgba() fills) does not survive being written back and read again: getImageData would
  // return one value and the picture decoded from toDataURL / toBlob / convertToBlob another.  Pages that compare the read
  // paths (BrowserScan's "Canvas Tampering" does) see that difference.  At alpha 255 the round trip is exact, so every way of
  // reading the same canvas gives the same pixels, and the noise still changes every picture that has solid colour in it.
  function noiseRegion(d, x0, y0, w, h, flipH) {
    for (let j = 0; j < h; j++) {
      const yy = flipH ? (flipH - 1 - (y0 + j)) : (y0 + j);
      let o = j * w * 4;
      for (let i = 0; i < w; i++, o += 4) {
        if (d[o + 3] !== 255) continue;
        const s = pixelNoise(x0 + i, yy);
        if (s === 0) continue;
        d[o]     = Math.max(0, Math.min(255, d[o]     + rDelta * s));
        d[o + 1] = Math.max(0, Math.min(255, d[o + 1] + gDelta * s));
        d[o + 2] = Math.max(0, Math.min(255, d[o + 2] + bDelta * s));
      }
    }
    return true;
  }
  // Smaller reads than this (single pixels, 7x7 blocks) are left alone on purpose: colour pickers and hit-testing
  // canvases read exact values from tiny regions and would break.
  const MIN_NOISE_PIXELS = 64;

  const webglVendor = cfg.webglVendor || 'Google Inc. (NVIDIA)';
  const webglRenderer = cfg.webglRenderer || 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3080 (0x00002206) Direct3D11 vs_5_0 ps_5_0, D3D11)';
  // stealth_engine.py has already turned the profile's claim into what this browser reports: the claimed thread count (never more
  // than this PC has) and this PC's own Chrome deviceMemory value (the Device-Memory request header is the real one).  Nothing is rounded here.
  const cpuCores = cfg.cpuCores || 8;
  const memoryGb = cfg.memoryGb || 8;
  const audioNoise = cfg.audioNoise || 0.00000005;

  // Helper for generating pseudo-random values based on seed
  function seedHash(key) {
    let str = (cfg.profileId || 'prof-default') + '_' + key;
    let hash = 0;
    for (let i = 0; i < str.length; i++) {
      hash = ((hash << 5) - hash) + str.charCodeAt(i);
      hash |= 0;
    }
    return Math.abs(hash);
  }

  // ---- Native-looking function infrastructure ------------------------------------------------
  // Every function this script installs is registered here so that Function.prototype.toString
  // prints "[native code]", and every error that passes through one of them is scrubbed of
  // frames that belong to this script (so stack traces look exactly like the browser's own).
  const nativeFnToString = Function.prototype.toString;
  const nativeMap = new WeakMap();
  // Source text of every function this script hands to the page.  Each frame runs its own copy of this script, so a function
  // made by the copy in the page is foreign to the copy in a fresh frame (an empty iframe a fingerprinting script creates only
  // to get the browser's pristine toString): that frame's toString would print the wrapper's real code.  The copies are
  // identical, so a source found here was made by this script wherever it ran, and prints as native too.
  const ownSources = new Set();
  function register(fn, name, exposed = true) {
    nativeMap.set(fn, name);
    if (!exposed) return;
    try { ownSources.add(nativeFnToString.call(fn)); } catch (e) {}
  }
  const EXT_FRAME = /^\s*at .*(?:chrome-extension:\/\/|\/inject\.js|\/config\.js)/;

  function scrub(e) {
    try {
      if (e && typeof e === 'object') {
        const st = e.stack;
        if (typeof st === 'string' && st.indexOf('\n') > -1) {
          const lines = st.split('\n');
          const kept = lines.filter(l => !EXT_FRAME.test(l));
          if (kept.length !== lines.length) {
            Object.defineProperty(e, 'stack', { value: kept.join('\n'), writable: true, configurable: true, enumerable: false });
          }
        }
      }
    } catch (_) {}
    return e;
  }

  function makeNative(fn, name, isConstructor = false) {
    const cleanName = name || fn.name || '';
    if (name) {
      try { Object.defineProperty(fn, 'name', { value: name, configurable: true }); } catch(e) {}
    }
    if (isConstructor || (fn.prototype && typeof fn.prototype === 'object' && fn.prototype.constructor === fn && Object.keys(fn.prototype).length > 0)) {
      register(fn, cleanName);
      return fn;
    }
    // Method shorthand yields a function without .prototype that cannot be constructed, like native methods and getters.
    const wrapper = {
      [cleanName](...args) {
        try { return Reflect.apply(fn, this, args); } catch (e) { throw scrub(e); }
      }
    }[cleanName];
    try { Object.defineProperty(wrapper, 'length', { value: fn.length, configurable: true }); } catch(e) {}
    register(wrapper, cleanName);
    register(fn, cleanName, false);               // the inner function never reaches the page
    return wrapper;
  }

  function installToString(win) {
    try {
      const FP = win.Function.prototype;
      const current = FP.toString;
      if (nativeMap.has(current)) return;
      const patched = {
        toString() {
          try {
            if (typeof this === 'function') {
              if (nativeMap.has(this)) return 'function ' + nativeMap.get(this) + '() { [native code] }';
              const src = Reflect.apply(current, this, []);
              // made by this script's copy in another realm: same text, and the name it was given
              if (ownSources.has(src)) { const n = this.name; if (typeof n === 'string') return 'function ' + n + '() { [native code] }'; }
              return src;
            }
            return Reflect.apply(current, this, []);
          } catch (e) { throw scrub(e); }
        }
      }.toString;
      register(patched, 'toString');
      Object.defineProperty(FP, 'toString', { value: patched, writable: true, configurable: true, enumerable: false });
    } catch (e) {}
  }
  installToString(window);

  // Snapshot of the browser's own API surface, taken before anything is changed. At the very end the
  // names, lengths and property flags of every function we replaced are restored to the originals.
  const API_SNAP = [];
  (function takeApiSnapshot() {
    const add = (o) => {
      if (!o || (typeof o !== 'object' && typeof o !== 'function')) return;
      let keys; try { keys = Reflect.ownKeys(o); } catch (e) { return; }
      for (const k of keys) {
        let d; try { d = Object.getOwnPropertyDescriptor(o, k); } catch (e) { continue; }
        if (d) API_SNAP.push([o, k, d]);
      }
    };
    try {
      for (const n of Object.getOwnPropertyNames(window)) {
        if (n.charCodeAt(0) < 65 || n.charCodeAt(0) > 90) continue;      // only Capitalised globals
        let c; try { c = window[n]; } catch (e) { continue; }
        if (typeof c === 'function') { add(c); if (c.prototype && typeof c.prototype === 'object') add(c.prototype); }
      }
      add(window); add(screen); add(document);
      if (typeof Intl === 'object') {
        for (const n of Object.getOwnPropertyNames(Intl)) { const c = Intl[n]; if (typeof c === 'function') { add(c); if (c.prototype) add(c.prototype); } }
      }
    } catch (e) {}
  })();

  function normalizeApi() {
    const fixFn = (f, o) => {
      try {
        if (typeof f !== 'function' || typeof o !== 'function' || f === o) return;
        Object.defineProperty(f, 'name', { value: o.name, configurable: true });
        Object.defineProperty(f, 'length', { value: o.length, configurable: true });
        register(f, o.name);
      } catch (e) {}
    };
    const BRAND = new Set([Navigator.prototype, Screen.prototype]);
    if (typeof BatteryManager === 'function') BRAND.add(BatteryManager.prototype);     // its getters refuse foreign receivers too
    for (let i = 0; i < API_SNAP.length; i++) {
      const [o, k, d] = API_SNAP[i];
      let c; try { c = Object.getOwnPropertyDescriptor(o, k); } catch (e) { continue; }
      if (!c) continue;
      try {
        if ('value' in d && 'value' in c) {
          if (c.value !== d.value) fixFn(c.value, d.value);
          if (c.writable !== d.writable || c.enumerable !== d.enumerable || c.configurable !== d.configurable) {
            Object.defineProperty(o, k, { writable: d.writable, enumerable: d.enumerable, configurable: d.configurable });
          }
        } else if (('get' in d || 'set' in d) && ('get' in c || 'set' in c)) {
          if (c.get && d.get && c.get !== d.get) {
            fixFn(c.get, d.get);
            if (BRAND.has(o) && typeof k === 'string') {
              // a native getter refuses foreign receivers ("Illegal invocation"); keep that behaviour
              const og = d.get, cg = c.get;
              const holder = { get [k]() { try { Reflect.apply(og, this, []); return Reflect.apply(cg, this, []); } catch (e) { throw scrub(e); } } };
              const ng = Object.getOwnPropertyDescriptor(holder, k).get;
              Object.defineProperty(ng, 'length', { value: og.length, configurable: true });
              register(ng, og.name);
              Object.defineProperty(o, k, { get: ng });
            }
          }
          if (c.set && d.set && c.set !== d.set) fixFn(c.set, d.set);
          if (c.enumerable !== d.enumerable || c.configurable !== d.configurable) {
            Object.defineProperty(o, k, { enumerable: d.enumerable, configurable: d.configurable });
          }
        }
      } catch (e) {}
    }
  }

  // Clean any existing own properties on navigator to ensure navigator.hasOwnProperty(p) === false
  const propsToClean = [
    'webdriver', 'platform', 'hardwareConcurrency', 'deviceMemory',
    'languages', 'userAgent', 'appVersion', 'maxTouchPoints',
    'pdfViewerEnabled', 'userAgentData', 'plugins', 'mimeTypes', 'getBattery'
  ];
  for (const p of propsToClean) {
    try { if (navigator.hasOwnProperty(p)) delete navigator[p]; } catch(e) {}
  }

  // OS & UA Parsing
  const ua = cfg.userAgent || navigator.userAgent || '';
  // GhostCore is Windows-only: these never change (no macOS / Linux / mobile claims).
  const targetPlatform = 'Win32';
  const targetOSName = 'Windows';
  const targetPlatformVersion = cfg.uaPlatformVersion || '10.0.0';   // what Windows reports to this browser (read by host_info)
  const targetArch = 'x86';
  const targetModel = '';
  const isMobile = false;

  const userLang = cfg.locale || 'en-US';
  const userLangs = cfg.acceptLanguage 
    ? cfg.acceptLanguage.split(',').map(l => l.split(';')[0].trim()).filter(Boolean) 
    : [userLang, 'en'];
  if (!userLangs.includes(userLang)) userLangs.unshift(userLang);

  // ==========================================
  // 1. AUTOMATION DETECTION STRIPPING
  // ==========================================
  try {
    if (navigator.hasOwnProperty('webdriver')) delete navigator.webdriver;
    // navigator.webdriver is already false in a browser started without --enable-automation (measured with and without the
    // remote-debugging port), so nothing is patched here: a patch would only add a detectable seam.
    const autoGlobals = [
      '__playwright', '__puppeteer_evaluation_script__',
      '$cdc_asdjflasutopfhvcZLmcfl_', '$chrome_asyncScriptInfo',
      'domAutomation', 'domAutomationController'
    ];
    for (const g of autoGlobals) {
      try {
        if (typeof window !== 'undefined' && g in window) {
          delete window[g];
        }
      } catch(e) {}
    }
  } catch (e) {}

  // ==========================================
  // 2. NAVIGATOR & PLATFORM SPOOFING (PROTOTYPE-ONLY DISGUISE)
  // ==========================================
  try {
    const clampedMemoryGb = memoryGb;
    const navProps = {
      platform: targetPlatform,
      hardwareConcurrency: cpuCores,
      deviceMemory: clampedMemoryGb,
      language: userLang,
      languages: Object.freeze(userLangs),
      userAgent: ua,
      appVersion: ua.replace(/^Mozilla\//, ''),
      vendor: 'Google Inc.',
      maxTouchPoints: 0,
      pdfViewerEnabled: true
    };

    // Values the browser already reports (set natively through DevTools) need no JavaScript override at all.
    const sameValue = (a, b) => {
      if (Array.isArray(b)) { try { return Array.isArray(a) && a.length === b.length && b.every((x, i) => x === a[i]); } catch (e) { return false; } }
      return a === b;
    };
    if (window.Navigator && window.Navigator.prototype) {
      for (const [p, v] of Object.entries(navProps)) {
        try {
          let nativeNow; try { nativeNow = navigator[p]; } catch (e) {}
          if (nativeNow !== undefined && sameValue(nativeNow, v)) continue;
          let getter = function() { return v; };
          getter = makeNative(getter, `get ${p}`);
          Object.defineProperty(window.Navigator.prototype, p, {
            get: getter,
            set: undefined,
            configurable: true,
            enumerable: true
          });
        } catch (e) {}
      }
    }

  } catch (e) {}

  // Client hints (navigator.userAgentData).  The brand list is compiled once in Python (client_hints.py, Chromium's own
  // algorithm) and handed in through cfg; DevTools normally installs it natively.  This JavaScript copy only runs when the
  // native value is missing or different, and it uses the very same list.
  let uaDataIsNative = false;
  try {
    const nu = navigator.userAgentData;
    const want = (cfg.uaBrands || []).map(b => b.brand + '/' + b.version).join(',');
    uaDataIsNative = !!nu && nu.platform === targetOSName && nu.mobile === isMobile &&
      nu.brands.map(b => b.brand + '/' + b.version).join(',') === want;
  } catch (e) {}
  if (!uaDataIsNative && cfg.uaBrands && cfg.uaBrands.length && (navigator.userAgentData || window.NavigatorUAData)) {
    try {
      const chromeFull = cfg.chromeFullVersion || (cfg.chromeMajorVersion + '.0.0.0');
      const brands = Object.freeze(cfg.uaBrands.map(b => Object.freeze({ brand: b.brand, version: b.version })));
      const fullList = Object.freeze((cfg.uaFullVersionList || []).map(b => Object.freeze({ brand: b.brand, version: b.version })));
      const highEntropy = {
        architecture: targetArch,
        bitness: '64',
        brands: brands,
        fullVersionList: fullList,
        mobile: isMobile,
        model: targetModel,
        platform: targetOSName,
        platformVersion: targetPlatformVersion,
        uaFullVersion: chromeFull,
        wow64: false
      };

      if (window.NavigatorUAData && window.NavigatorUAData.prototype) {
        const mockUAData = Object.create(window.NavigatorUAData.prototype);
        Object.defineProperty(mockUAData, 'brands', { get: makeNative(() => brands, 'get brands'), enumerable: true });
        Object.defineProperty(mockUAData, 'mobile', { get: makeNative(() => isMobile, 'get mobile'), enumerable: true });
        Object.defineProperty(mockUAData, 'platform', { get: makeNative(() => targetOSName, 'get platform'), enumerable: true });
        mockUAData.getHighEntropyValues = makeNative(async (hints = []) => {
          const res = {};
          hints.forEach(h => { if (h in highEntropy) res[h] = highEntropy[h]; });
          res.brands = highEntropy.brands;
          res.mobile = highEntropy.mobile;
          res.platform = highEntropy.platform;
          return res;
        }, 'getHighEntropyValues');
        mockUAData.toJSON = makeNative(function() {
          return { brands: brands, mobile: isMobile, platform: targetOSName };
        }, 'toJSON');
        Object.defineProperty(mockUAData, Symbol.toStringTag, { value: 'NavigatorUAData' });

        if (window.Navigator && window.Navigator.prototype) {
          let getUAData = function() { return mockUAData; };
          getUAData = makeNative(getUAData, 'get userAgentData');
          Object.defineProperty(window.Navigator.prototype, 'userAgentData', {
            get: getUAData,
            configurable: true,
            enumerable: true
          });
        }
      }
    } catch (e) {}
  }

  // ==========================================
  // 3. SCREEN & ORIENTATION SPOOFING
  // ==========================================
  try {
    const targetW = cfg.width || 1920;
    const targetH = cfg.height || 1080;
    const targetDpr = 1;
    const colDepth = 24;

    function makeScreenGetter(prop, val) {
      let g = function() { return val; };
      g = makeNative(g, `get ${prop}`);
      return { get: g, configurable: true, enumerable: true };
    }

    const screenDescriptors = {
      width: makeScreenGetter('width', targetW),
      height: makeScreenGetter('height', targetH),
      availWidth: makeScreenGetter('availWidth', targetW - (cfg.availInsetW || 0)),
      availHeight: makeScreenGetter('availHeight', targetH - (cfg.availInsetH === undefined ? 48 : cfg.availInsetH)),
      colorDepth: makeScreenGetter('colorDepth', colDepth),
      pixelDepth: makeScreenGetter('pixelDepth', colDepth),
      availLeft: makeScreenGetter('availLeft', 0),
      availTop: makeScreenGetter('availTop', 0)
    };

    if (window.Screen && window.Screen.prototype) {
      try { Object.defineProperties(window.Screen.prototype, screenDescriptors); } catch (e) {}
    }

    // Override inner/outer window dimensions and DPR on window (responsive to automation resizing)
    try {
      if (typeof window.innerWidth === 'number' && window.innerWidth === 0) {
        let getInnerW = function() { return window.innerWidth || targetW; };
        getInnerW = makeNative(getInnerW, 'get innerWidth');
        Object.defineProperty(window, 'innerWidth', { get: getInnerW, configurable: true });

        let getInnerH = function() { return window.innerHeight || (targetH - 85); };
        getInnerH = makeNative(getInnerH, 'get innerHeight');
        Object.defineProperty(window, 'innerHeight', { get: getInnerH, configurable: true });

        let getOuterW = function() { return window.outerWidth || targetW; };
        getOuterW = makeNative(getOuterW, 'get outerWidth');
        Object.defineProperty(window, 'outerWidth', { get: getOuterW, configurable: true });

        let getOuterH = function() { return window.outerHeight || (targetH - 40); };
        getOuterH = makeNative(getOuterH, 'get outerHeight');
        Object.defineProperty(window, 'outerHeight', { get: getOuterH, configurable: true });
      }

    } catch (e) {}

    const orientType = isMobile ? 'portrait-primary' : 'landscape-primary';
    const orientAngle = 0;

    if (window.ScreenOrientation && window.ScreenOrientation.prototype) {
      try {
        let getOType = function() { return orientType; };
        getOType = makeNative(getOType, 'get type');
        Object.defineProperty(window.ScreenOrientation.prototype, 'type', {
          get: getOType,
          configurable: true,
          enumerable: true
        });

        let getOAngle = function() { return orientAngle; };
        getOAngle = makeNative(getOAngle, 'get angle');
        Object.defineProperty(window.ScreenOrientation.prototype, 'angle', {
          get: getOAngle,
          configurable: true,
          enumerable: true
        });
      } catch(e) {}
    }
    if (screen.orientation) {
      try {
        if (screen.orientation.hasOwnProperty('type')) delete screen.orientation.type;
        if (screen.orientation.hasOwnProperty('angle')) delete screen.orientation.angle;
      } catch(e) {}
    }
  } catch (e) {}

  // ==========================================
  // 4. GEOLOCATION MOCKING
  // ==========================================
  // Media devices are NOT patched: enumerateDevices() answers with the real list (a browser without a granted permission lists the
  // kinds and counts of the real devices with empty labels).  A made-up list was one more seam: its 5 entries, with labels, differ
  // from what this browser says on its own, and a page can see the difference in the prototype chain and in the permission state.
  try {
    const proxyLat = (cfg.proxy && cfg.proxy.lat) || cfg.lat || null;
    const proxyLng = (cfg.proxy && cfg.proxy.lng) || cfg.lng || null;
    if (proxyLat !== null && proxyLng !== null && window.Geolocation && window.Geolocation.prototype) {
      const fakePos = {
        coords: {
          latitude: Number(proxyLat),
          longitude: Number(proxyLng),
          accuracy: 25.0,
          altitude: null,
          altitudeAccuracy: null,
          heading: null,
          speed: null
        },
        timestamp: Date.now()
      };
      let patchedGetPos = function(success) {
        if (typeof success === 'function') setTimeout(() => success(fakePos), 10);
      };
      patchedGetPos = makeNative(patchedGetPos, 'getCurrentPosition');
      window.Geolocation.prototype.getCurrentPosition = patchedGetPos;

      let patchedWatchPos = function(success) {
        if (typeof success === 'function') setTimeout(() => success(fakePos), 10);
        return 1;
      };
      patchedWatchPos = makeNative(patchedWatchPos, 'watchPosition');
      window.Geolocation.prototype.watchPosition = patchedWatchPos;

      if (navigator.geolocation) {
        if (navigator.geolocation.hasOwnProperty('getCurrentPosition')) delete navigator.geolocation.getCurrentPosition;
        if (navigator.geolocation.hasOwnProperty('watchPosition')) delete navigator.geolocation.watchPosition;
      }
    }
  } catch (e) {}

  // Document Focus & Visibility Alignment (prototype-only to prevent detection)
  try {
    if (typeof Document !== 'undefined' && Document.prototype) {
      if (Document.prototype.hasFocus) {
        Document.prototype.hasFocus = makeNative(function() { return true; }, 'hasFocus');
      }
      if ('hidden' in Document.prototype) {
        Object.defineProperty(Document.prototype, 'hidden', {
          get: makeNative(function() { return false; }, 'get hidden'),
          configurable: true,
          enumerable: true
        });
      }
      if ('visibilityState' in Document.prototype) {
        Object.defineProperty(Document.prototype, 'visibilityState', {
          get: makeNative(function() { return 'visible'; }, 'get visibilityState'),
          configurable: true,
          enumerable: true
        });
      }
    }
    if (typeof document !== 'undefined') {
      if (document.hasOwnProperty('hasFocus')) delete document.hasFocus;
      if (document.hasOwnProperty('hidden')) delete document.hidden;
      if (document.hasOwnProperty('visibilityState')) delete document.visibilityState;
    }
  } catch(e) {}


  // ==========================================
  // 5. WEBGL: UNMASKED VENDOR / RENDERER ONLY
  // ==========================================
  // The claimed GPU name is the only WebGL value changed.  Limits (MAX_TEXTURE_SIZE ...), extension lists and shader precision
  // stay exactly what the real GPU reports: faking them made WebGL1, WebGL2 and workers disagree with each other, and a page
  // can compare all of them.  Workers get the same two strings from the worker shim.
  try {
    const patchGetParameter = (proto) => {
      const orig = proto.getParameter;
      if (typeof orig !== 'function') return;
      let patched = function(param) {
        const res = orig.apply(this, arguments);
        if (typeof res === 'string') {
          if (param === 37445) return webglVendor;       // UNMASKED_VENDOR_WEBGL
          if (param === 37446) return webglRenderer;     // UNMASKED_RENDERER_WEBGL
        }
        return res;
      };
      proto.getParameter = makeNative(patched, 'getParameter');
    };
    patchGetParameter(WebGLRenderingContext.prototype);
    if (window.WebGL2RenderingContext) patchGetParameter(WebGL2RenderingContext.prototype);
  } catch (e) {}

  // ==========================================
  // 5. CANVAS 2D NOISE INJECTION (TOP WINDOW & IFRAME RECURSIVE)
  // ==========================================
  const hookedWins = new WeakSet();

  function hookCanvasWindow(targetWin) {
    if (!targetWin || typeof targetWin !== 'object' || hookedWins.has(targetWin)) return;
    try { hookedWins.add(targetWin); } catch(e) {}

    try {
      if (!targetWin.HTMLCanvasElement || !targetWin.CanvasRenderingContext2D) return;
      
      installToString(targetWin);

      const origToDataURL = targetWin.HTMLCanvasElement.prototype.toDataURL;
      const origGetImageData = targetWin.CanvasRenderingContext2D.prototype.getImageData;
      const origToBlob = targetWin.HTMLCanvasElement.prototype.toBlob;

      const canvasContextMap = new WeakMap();
      const drawnImageCanvases = new WeakSet();

      if (targetWin.HTMLCanvasElement.prototype.getContext) {
        const origGetCtx = targetWin.HTMLCanvasElement.prototype.getContext;
        let patchedGetCtx = function(type) {
          const res = origGetCtx.apply(this, arguments);
          if (res && typeof type === 'string') {
            canvasContextMap.set(this, type.toLowerCase());
          }
          return res;
        };
        patchedGetCtx = makeNative(patchedGetCtx, 'getContext');
        targetWin.HTMLCanvasElement.prototype.getContext = patchedGetCtx;
      }

      if (targetWin.CanvasRenderingContext2D.prototype.drawImage) {
        const origDrawImage = targetWin.CanvasRenderingContext2D.prototype.drawImage;
        let patchedDrawImage = function(...args) {
          if (this && this.canvas) {
            drawnImageCanvases.add(this.canvas);
          }
          return origDrawImage.apply(this, arguments);
        };
        patchedDrawImage = makeNative(patchedDrawImage, 'drawImage');
        targetWin.CanvasRenderingContext2D.prototype.drawImage = patchedDrawImage;
      }

      // d = RGBA bytes of a w*h block starting at canvas position (x0, y0).  True when the pixels were rich enough to alter.
      function applyCanvasNoise(d, x0, y0, w, h) {
        if (!d || !d.length || !(w > 0) || !(h > 0) || !isRichPixels(d, w)) return false;
        return noiseRegion(d, x0, y0, w, h, 0);
      }
      // Where a getImageData(sx, sy, sw, sh) block really starts (negative sizes are legal and flip the rectangle).
      function blockOrigin(s, size) { s = s | 0; size = size | 0; return size < 0 ? s + size : s; }

      function isFingerprintCanvas(canvas, w, h) {
        // No canvas size is exempt: a size-based exemption (240x60 and 21x120 used to be) hands back the machine's own hash to
        // every page that draws at that size - BrowserLeaks' canvas test is 240x60 - and the same hash in every profile.
        if (!canvas) return true;
        if (drawnImageCanvases.has(canvas)) return false;
        try {
          const id = (canvas.id || '').toLowerCase();
          const cls = (canvas.className || '').toLowerCase();
          if (id.includes('captcha') || cls.includes('captcha') || id.includes('cimage') || id.includes('captcha-img')) {
            return false;
          }
          // Attached canvases are covered too: BrowserLeaks-style pages draw on a visible canvas, and skipping those
          // returned the real, machine-wide hash.  Flat and hard-edged content (UI, QR codes, colour blocks) is already exempt via isRichPixels.
        } catch (e) {}
        return true;
      }

      // A noisy copy of an HTML canvas (null = leave the canvas alone).
      function noisyCopy(canvas) {
        try {
          if (!isFingerprintCanvas(canvas, canvas.width, canvas.height)) return null;
          if (canvas.width * canvas.height < MIN_NOISE_PIXELS) return null;
          const ctxType = canvasContextMap.get(canvas);
          if (!(ctxType === '2d' || (ctxType && ctxType.includes('webgl')))) return null;
          const off = targetWin.document.createElement('canvas');
          off.width = canvas.width;
          off.height = canvas.height;
          const offCtx = off.getContext('2d');
          offCtx.drawImage(canvas, 0, 0);
          const imgData = origGetImageData.call(offCtx, 0, 0, canvas.width, canvas.height);
          if (!imgData || !imgData.data || !applyCanvasNoise(imgData.data, 0, 0, canvas.width, canvas.height)) return null;
          offCtx.putImageData(imgData, 0, 0);
          return off;
        } catch (err) { return null; }
      }

      const patchedToDataURL = function(type) {
        const off = noisyCopy(this);
        return Reflect.apply(origToDataURL, off || this, arguments);
      };
      targetWin.HTMLCanvasElement.prototype.toDataURL = makeNative(patchedToDataURL, 'toDataURL');

      const patchedGetImageData = function(sx, sy, sw, sh) {
        const res = origGetImageData.apply(this, arguments);
        if (!isFingerprintCanvas(this.canvas, sw, sh)) return res;
        try {
          if (res && res.data && Math.abs(sw * sh) >= MIN_NOISE_PIXELS) {
            applyCanvasNoise(res.data, blockOrigin(sx, sw), blockOrigin(sy, sh), res.width, res.height);
          }
        } catch (e) {}
        return res;
      };
      targetWin.CanvasRenderingContext2D.prototype.getImageData = makeNative(patchedGetImageData, 'getImageData');

      const patchedToBlob = function(callback) {
        const off = noisyCopy(this);
        return Reflect.apply(origToBlob, off || this, arguments);
      };
      targetWin.HTMLCanvasElement.prototype.toBlob = makeNative(patchedToBlob, 'toBlob');

      // OffscreenCanvas & OffscreenCanvasRenderingContext2D Hooking
      const origOffGetImageData = targetWin.OffscreenCanvasRenderingContext2D && targetWin.OffscreenCanvasRenderingContext2D.prototype.getImageData;
      if (targetWin.OffscreenCanvas && targetWin.OffscreenCanvas.prototype.convertToBlob) {
        const origConvertToBlob = targetWin.OffscreenCanvas.prototype.convertToBlob;
        const patchedConvertToBlob = async function(options) {
          try {
            // Every OffscreenCanvas of a useful size: the context type is not tracked for them (only HTML canvases record it), and
            // gating on it left convertToBlob without noise while getImageData and toDataURL had it - the same picture then read
            // differently through different functions.  Flat or empty content is left alone by applyCanvasNoise.
            if (this.width * this.height >= MIN_NOISE_PIXELS) {
              const off = new targetWin.OffscreenCanvas(this.width, this.height);
              const offCtx = off.getContext('2d');
              offCtx.drawImage(this, 0, 0);
              // the browser's own getImageData: the patched one would add the noise a second time
              const imgData = origOffGetImageData ? Reflect.apply(origOffGetImageData, offCtx, [0, 0, this.width, this.height]) : offCtx.getImageData(0, 0, this.width, this.height);
              if (imgData && imgData.data && applyCanvasNoise(imgData.data, 0, 0, this.width, this.height)) {
                offCtx.putImageData(imgData, 0, 0);
                return Reflect.apply(origConvertToBlob, off, arguments);
              }
            }
          } catch(e) {}
          return Reflect.apply(origConvertToBlob, this, arguments);
        };
        targetWin.OffscreenCanvas.prototype.convertToBlob = makeNative(patchedConvertToBlob, 'convertToBlob');
      }

      if (targetWin.OffscreenCanvasRenderingContext2D && targetWin.OffscreenCanvasRenderingContext2D.prototype.getImageData) {
        const patchedOffGetImageData = function(x, y, w, h) {
          const res = origOffGetImageData.apply(this, arguments);
          try {
            if (res && res.data && Math.abs(w * h) >= MIN_NOISE_PIXELS) {
              applyCanvasNoise(res.data, blockOrigin(x, w), blockOrigin(y, h), res.width, res.height);
            }
          } catch(e) {}
          return res;
        };
        targetWin.OffscreenCanvasRenderingContext2D.prototype.getImageData = makeNative(patchedOffGetImageData, 'getImageData');
      }

      // Path-tracing rasterization micro-jitter (isPointInPath & isPointInStroke)
      const pointJitter = ((seedHash('canvas_point') % 5) - 2) * 0.00005;
      if (targetWin.CanvasRenderingContext2D && targetWin.CanvasRenderingContext2D.prototype.isPointInPath) {
        const origIsPoint = targetWin.CanvasRenderingContext2D.prototype.isPointInPath;
        let patchedIsPoint = function(a, b, c, d) {
          if (typeof a === 'number' && typeof b === 'number') {
            return origIsPoint.call(this, a + pointJitter, b + pointJitter, c);
          } else if (a instanceof Path2D && typeof b === 'number' && typeof c === 'number') {
            return origIsPoint.call(this, a, b + pointJitter, c + pointJitter, d);
          }
          return origIsPoint.apply(this, arguments);
        };
        patchedIsPoint = makeNative(patchedIsPoint, 'isPointInPath');
        targetWin.CanvasRenderingContext2D.prototype.isPointInPath = patchedIsPoint;

        const origIsStroke = targetWin.CanvasRenderingContext2D.prototype.isPointInStroke;
        let patchedIsStroke = function(a, b, c, d) {
          if (typeof a === 'number' && typeof b === 'number') {
            return origIsStroke.call(this, a + pointJitter, b + pointJitter, c);
          } else if (a instanceof Path2D && typeof b === 'number' && typeof c === 'number') {
            return origIsStroke.call(this, a, b + pointJitter, c + pointJitter, d);
          }
          return origIsStroke.apply(this, arguments);
        };
        patchedIsStroke = makeNative(patchedIsStroke, 'isPointInStroke');
        targetWin.CanvasRenderingContext2D.prototype.isPointInStroke = patchedIsStroke;
      }

      if (targetWin.OffscreenCanvasRenderingContext2D && targetWin.OffscreenCanvasRenderingContext2D.prototype.isPointInPath) {
        const origOffIsPoint = targetWin.OffscreenCanvasRenderingContext2D.prototype.isPointInPath;
        let patchedOffIsPoint = function(a, b, c, d) {
          if (typeof a === 'number' && typeof b === 'number') {
            return origOffIsPoint.call(this, a + pointJitter, b + pointJitter, c);
          } else if (a instanceof Path2D && typeof b === 'number' && typeof c === 'number') {
            return origOffIsPoint.call(this, a, b + pointJitter, c + pointJitter, d);
          }
          return origOffIsPoint.apply(this, arguments);
        };
        patchedOffIsPoint = makeNative(patchedOffIsPoint, 'isPointInPath');
        targetWin.OffscreenCanvasRenderingContext2D.prototype.isPointInPath = patchedOffIsPoint;
      }
    } catch (e) {}
  }

  hookCanvasWindow(window);

  // ---- Frames that cannot run this script themselves ------------------------------------------------------------------------
  // The browser injects this script into every frame, except into a same-origin frame whose sandbox forbids scripts
  // (<iframe sandbox="allow-same-origin">).  BrowserLeaks' canvas test draws in exactly such a frame (iframe.contentDocument
  // .createElement('canvas')), so it got the browser's own, un-noised canvas - the same signature in every profile - and the same
  // trick would show the real GPU through WebGL.  A page can still reach that frame's window through iframe.contentWindow /
  // contentDocument, and a parent may run code in a script-less same-origin frame, so when the page does, this whole script
  // runs once inside that window too (with the same settings).  Frames that are not sandboxed that way got the script from the
  // browser already and are left alone, so nothing is applied twice.
  try {
    const frameSrc = nativeFnToString.call(ghostMain);
    const seenRealms = new WeakSet();                       // one key per JavaScript realm: it changes when a frame navigates
    const scriptless = f => { try { return f.hasAttribute('sandbox') && !f.sandbox.contains('allow-scripts'); } catch (e) { return false; } };
    const iframeProto = window.HTMLIFrameElement && window.HTMLIFrameElement.prototype;
    const cwDesc = iframeProto && Object.getOwnPropertyDescriptor(iframeProto, 'contentWindow');
    const cdDesc = iframeProto && Object.getOwnPropertyDescriptor(iframeProto, 'contentDocument');
    const adopt = f => {
      try {
        if (!f || !scriptless(f)) return;
        const w = Reflect.apply(cwDesc.get, f, []);
        const key = w && w.Function && w.Function.prototype;
        if (!key || seenRealms.has(key)) return;
        seenRealms.add(key);
        try {
          w.__ghost_tmp_cfg__ = Object.assign({}, cfg);
          w.eval('(' + frameSrc + ')()');
        } catch (e) {
          // a strict page policy can forbid eval inside the frame: at least the canvas is covered without it
          try { delete w.__ghost_tmp_cfg__; } catch (e2) {}
          installToString(w);
          hookCanvasWindow(w);
        }
      } catch (e) {}
    };
    const hookFrameGetter = (name, desc) => {
      if (!desc || !desc.get) return;
      const original = desc.get;
      let patched = function () { adopt(this); return Reflect.apply(original, this, []); };
      patched = makeNative(patched, 'get ' + name);
      Object.defineProperty(iframeProto, name, { get: patched, set: desc.set, enumerable: desc.enumerable, configurable: desc.configurable });
    };
    if (cwDesc && cdDesc) {
      hookFrameGetter('contentWindow', cwDesc);
      hookFrameGetter('contentDocument', cdDesc);
      // a frame that navigates gets a new realm: cover it before the page's own load handler can use it
      window.addEventListener('load', ev => { try { if (ev.target && ev.target.nodeName === 'IFRAME') adopt(ev.target); } catch (e) {} }, true);
      // ...and a frame added to the page is covered as soon as it exists, so window.frames[i] / window[i] work too once the adding script yields
      new MutationObserver(list => {
        try { for (const m of list) for (const n of m.addedNodes) { if (n.nodeName === 'IFRAME') adopt(n); else if (n.querySelectorAll) for (const f of n.querySelectorAll('iframe[sandbox]')) adopt(f); } } catch (e) {}
      }).observe(document, { childList: true, subtree: true });
    }
  } catch (e) {}

  // ==========================================
  // 6. (removed) measureText width offset
  // ==========================================
  // The tiny offset was applied through an own accessor on every TextMetrics object (a property real browsers do not have),
  // left the bounding-box values untouched so width disagreed with them, and was not applied in workers.  Text metrics are
  // now the browser's own in every context; canvas text pixels are still covered by the pixel noise above.

  // ==========================================
  // 7. AUDIOCONTEXT FINGERPRINT NOISE (AudioBuffer)
  // ==========================================
  // The noise is added to a channel exactly once, at positions that depend only on the sample index, so reading the
  // same buffer twice, through getChannelData or copyFromChannel, from any offset, always shows the same samples.
  // (The old code added it again on every call, so the data drifted with each read.)
  try {
    const audioPhase = seedHash('audio') % 100;
    const origGetChannelData = AudioBuffer.prototype.getChannelData;
    const origCopyFromChannel = AudioBuffer.prototype.copyFromChannel;
    const audioState = new WeakMap();       // AudioBuffer -> { channel: 'fresh' | 'silent' | 'noisy' }
    function channelState(buf, ch, data) {
      let m = audioState.get(buf);
      if (!m) { m = Object.create(null); audioState.set(buf, m); }
      if (!m[ch]) {
        let silent = true;
        const lim = Math.min(data.length, 500);
        for (let i = 0; i < lim; i++) { if (Math.abs(data[i]) > 1e-6) { silent = false; break; } }
        m[ch] = silent ? 'silent' : 'fresh';
      }
      return m;
    }
    let patchedGetChannelData = function(channel) {
      const data = origGetChannelData.apply(this, arguments);
      try {
        if (data && data.length) {
          const m = channelState(this, channel, data);
          if (m[channel] === 'fresh') {
            // exact zeros stay zeros: the start of a rendered signal is silent in the browser's own output, and a tiny value
            // there is something no real browser produces
            for (let i = audioPhase; i < data.length; i += 100) if (data[i] !== 0) data[i] = data[i] + audioNoise;
            m[channel] = 'noisy';
          }
        }
      } catch (e) {}
      return data;
    };
    AudioBuffer.prototype.getChannelData = makeNative(patchedGetChannelData, 'getChannelData');

    // A buffer the page fills itself (copyToChannel) holds the page's own samples, not rendered audio: they must read back exactly.
    // (CreepJS writes a value this way and sees any difference as proof that the audio is tampered with.)
    const origCopyToChannel = AudioBuffer.prototype.copyToChannel;
    if (origCopyToChannel) {
      let patchedCopyTo = function(source, channelNumber, bufferOffset) {
        const r = origCopyToChannel.apply(this, arguments);
        try {
          let m = audioState.get(this);
          if (!m) { m = Object.create(null); audioState.set(this, m); }
          if (!m[channelNumber]) m[channelNumber] = 'silent';       // 'silent' = never touched by the noise
        } catch (e) {}
        return r;
      };
      AudioBuffer.prototype.copyToChannel = makeNative(patchedCopyTo, 'copyToChannel');
    }

    if (origCopyFromChannel) {
      let patchedCopy = function(destination, channelNumber, startInChannel) {
        origCopyFromChannel.apply(this, arguments);
        try {
          if (destination && destination.length) {
            const src = origGetChannelData.call(this, channelNumber);
            const m = channelState(this, channelNumber, src);
            if (m[channelNumber] === 'fresh') {          // a channel already noised in place needs nothing more
              const start = startInChannel >>> 0;
              let i = (audioPhase - (start % 100) + 100) % 100;
              for (; i < destination.length && start + i < src.length; i += 100) if (destination[i] !== 0) destination[i] = destination[i] + audioNoise;
            }
          }
        } catch (e) {}
      };
      AudioBuffer.prototype.copyFromChannel = makeNative(patchedCopy, 'copyFromChannel');
    }
  } catch (e) {}

  // ==========================================
  // 8. (removed) speech voices
  // ==========================================
  // The invented voice list is gone: on Windows the browser's own voices are the right answer in every context.

  // ==========================================
  // 10. BATTERY STATUS API
  // ==========================================
  // Fix 21.  The browser's own BatteryManager stays as it is: only the four state getters on BatteryManager.prototype (where the
  // browser keeps them) report another state.  So `getBattery()` is the browser's function, `instanceof BatteryManager` is true, the
  // object has no own keys, the events are the browser's, and a foreign receiver gets the browser's "Illegal invocation" (normalizeApi
  // wraps these getters like the Navigator ones).  Until fix 20 a plain object replaced it: not a BatteryManager, 11 own keys, and a
  // discharging battery with the same time left in every profile, on one that claims a desktop.
  //   desktop-class claim   what Chrome on Windows prints on a PC without a battery: level 1, charging, 0, Infinity
  //   laptop-class claim    one steady state per profile: on AC and full (level 1, charging, 0, Infinity), on AC and charging (Windows
  //                         gives no charging time: Infinity), or on battery with a time left that fits the level (whole seconds)
  try {
    if (typeof BatteryManager === 'function' && BatteryManager.prototype) {
      const batState = (function () {
        const full = { level: 1, charging: true, chargingTime: 0, dischargingTime: Infinity };
        if (cfg.machineClass !== 'laptop') return full;
        const roll = seedHash('batstate') % 100;
        if (roll < 35) return full;
        const level = ((seedHash('bat') % 85) + 12) / 100;                   // 12 - 96 %, a whole percent like Windows reports it
        if (roll < 55) return { level: level, charging: true, chargingTime: Infinity, dischargingTime: Infinity };
        const hours = 3.5 + (seedHash('bathours') % 56) / 10;                // 3.5 - 9.0 hours of battery at a full charge
        const drain = 0.92 + (seedHash('batdrain') % 17) / 100;              // how hard this profile's imaginary laptop works
        return { level: level, charging: false, chargingTime: Infinity, dischargingTime: Math.round(level * hours * 3600 * drain) };
      })();
      for (const p of ['level', 'charging', 'chargingTime', 'dischargingTime']) {
        try {
          const d = Object.getOwnPropertyDescriptor(BatteryManager.prototype, p);
          if (!d || typeof d.get !== 'function') continue;
          const v = batState[p];
          let getter = function () { return v; };
          getter = makeNative(getter, 'get ' + p);
          Object.defineProperty(BatteryManager.prototype, p, { get: getter, set: d.set, configurable: d.configurable, enumerable: d.enumerable });
        } catch (e) {}
      }
    }
  } catch (e) {}

  // ==========================================
  // 11. NAVIGATOR PLUGINS & MIMETYPES SPOOFING
  // ==========================================
  try {
    function buildPluginsAndMimes() {
      const pluginsData = [
        { name: 'PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'Chrome PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'Chromium PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'Microsoft Edge PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'WebKit built-in PDF', filename: 'internal-pdf-viewer', description: 'Portable Document Format' }
      ];

      const mimesData = [
        { type: 'application/pdf', suffixes: 'pdf', description: 'Portable Document Format' },
        { type: 'text/pdf', suffixes: 'pdf', description: 'Portable Document Format' }
      ];

      const pArr = Object.create(PluginArray.prototype);
      const mArr = Object.create(MimeTypeArray.prototype);

      const mimeObjs = mimesData.map(m => {
        const obj = Object.create(MimeType.prototype);
        Object.defineProperty(obj, 'type', { value: m.type, enumerable: true, configurable: true });
        Object.defineProperty(obj, 'suffixes', { value: m.suffixes, enumerable: true, configurable: true });
        Object.defineProperty(obj, 'description', { value: m.description, enumerable: true, configurable: true });
        Object.defineProperty(obj, Symbol.toStringTag, { value: 'MimeType' });
        return obj;
      });

      const pluginObjs = pluginsData.map(p => {
        const obj = Object.create(Plugin.prototype);
        // On a real Plugin only the numbered MimeType entries are enumerable (a page that lists Object.values(plugin) must
        // get MimeType objects); name, filename, description, length, the named entries and the methods are not.
        const hidden = (k, v) => Object.defineProperty(obj, k, { value: v, enumerable: false, configurable: true, writable: true });
        hidden('name', p.name);
        hidden('filename', p.filename);
        hidden('description', p.description);
        hidden('length', mimeObjs.length);
        Object.defineProperty(obj, Symbol.toStringTag, { value: 'Plugin' });

        mimeObjs.forEach((m, mIdx) => {
          Object.defineProperty(obj, mIdx, { value: m, enumerable: true, configurable: true, writable: true });
          hidden(m.type, m);
        });

        hidden('item', makeNative(function(i) { return this[i] || null; }, 'item'));
        hidden('namedItem', makeNative(function(name) { return this[name] || null; }, 'namedItem'));
        return obj;
      });

      // Point each mimeType's enabledPlugin to the primary PDF Viewer plugin
      mimeObjs.forEach(m => {
        Object.defineProperty(m, 'enabledPlugin', { value: pluginObjs[0], enumerable: true, configurable: true });
      });

      pluginObjs.forEach((p, idx) => {
        pArr[idx] = p;
        pArr[p.name] = p;
      });
      Object.defineProperty(pArr, 'length', { value: pluginObjs.length });
      pArr.item = makeNative(function(i) { return this[i] || null; }, 'item');
      pArr.namedItem = makeNative(function(name) { return this[name] || null; }, 'namedItem');
      pArr.refresh = makeNative(function() {}, 'refresh');
      Object.defineProperty(pArr, Symbol.toStringTag, { value: 'PluginArray' });

      mimeObjs.forEach((m, idx) => {
        mArr[idx] = m;
        mArr[m.type] = m;
      });
      Object.defineProperty(mArr, 'length', { value: mimeObjs.length });
      mArr.item = makeNative(function(i) { return this[i] || null; }, 'item');
      mArr.namedItem = makeNative(function(name) { return this[name] || null; }, 'namedItem');
      Object.defineProperty(mArr, Symbol.toStringTag, { value: 'MimeTypeArray' });

      return { pluginArr: pArr, mimeArr: mArr };
    }

    // The browser already lists its built-in PDF viewer the way Chrome does (five plugins, two MIME types), with real
    // PluginArray / Plugin / MimeType objects.  Those are used as they are; the stand-ins below exist only for an engine
    // that reports none.
    let nativeListOk = false;
    try {
      nativeListOk = navigator.plugins.length > 0 && navigator.mimeTypes.length > 0 &&
        Object.getPrototypeOf(navigator.plugins) === PluginArray.prototype &&
        Object.getPrototypeOf(navigator.plugins[0]) === Plugin.prototype &&
        Object.getPrototypeOf(navigator.mimeTypes[0]) === MimeType.prototype &&
        navigator.mimeTypes['application/pdf'] !== undefined;
    } catch (e) {}
    const { pluginArr, mimeArr } = nativeListOk ? { pluginArr: null, mimeArr: null } : buildPluginsAndMimes();

    if (!nativeListOk && window.Navigator && window.Navigator.prototype) {
      let getPlugins = function() { return pluginArr; };
      getPlugins = makeNative(getPlugins, 'get plugins');
      Object.defineProperty(window.Navigator.prototype, 'plugins', {
        get: getPlugins,
        configurable: true,
        enumerable: true
      });

      let getMimes = function() { return mimeArr; };
      getMimes = makeNative(getMimes, 'get mimeTypes');
      Object.defineProperty(window.Navigator.prototype, 'mimeTypes', {
        get: getMimes,
        configurable: true,
        enumerable: true
      });
    }
    if (navigator.hasOwnProperty('plugins')) {
      delete navigator.plugins;
    }
    if (navigator.hasOwnProperty('mimeTypes')) {
      delete navigator.mimeTypes;
    }

    // Permissions API alignment on Permissions.prototype
    if (window.Permissions && window.Permissions.prototype && window.Permissions.prototype.query) {
      try {
        const origPermQuery = window.Permissions.prototype.query;
        let patchedPermQuery = function(parameters) {
          if (parameters && parameters.name === 'notifications') {
            const notifPerm = (window.Notification && window.Notification.permission) || 'default';
            const notifState = (notifPerm === 'granted') ? 'granted' : ((notifPerm === 'denied') ? 'denied' : 'prompt');
            const mockStatus = {
              state: notifState,
              name: 'notifications',
              onchange: null,
              addEventListener: makeNative(function() {}, 'addEventListener'),
              removeEventListener: makeNative(function() {}, 'removeEventListener'),
              dispatchEvent: makeNative(function() { return true; }, 'dispatchEvent'),
              [Symbol.toStringTag]: 'PermissionStatus'
            };
            if (window.PermissionStatus && window.PermissionStatus.prototype) {
              Object.setPrototypeOf(mockStatus, window.PermissionStatus.prototype);
            }
            return Promise.resolve(mockStatus);
          }
          return origPermQuery.apply(this, arguments);
        };
        patchedPermQuery = makeNative(patchedPermQuery, 'query');
        window.Permissions.prototype.query = patchedPermQuery;
        if (navigator.permissions && navigator.permissions.hasOwnProperty('query')) {
          delete navigator.permissions.query;
        }
      } catch (e) {}
    }

    // Notification.permission & requestPermission alignment (non-enumerable matching native V8)
    if (typeof window !== 'undefined' && window.Notification) {
      try {
        let getNotifPerm = function() { return 'default'; };
        getNotifPerm = makeNative(getNotifPerm, 'get permission');
        Object.defineProperty(window.Notification, 'permission', {
          get: getNotifPerm,
          configurable: true,
          enumerable: false
        });

        if (window.Notification.requestPermission) {
          let patchedReqPerm = function(callback) {
            const res = Promise.resolve('default');
            if (typeof callback === 'function') {
              try { callback('default'); } catch(e) {}
            }
            return res;
          };
          patchedReqPerm = makeNative(patchedReqPerm, 'requestPermission');
          window.Notification.requestPermission = patchedReqPerm;
        }
      } catch (e) {}
    }
  } catch (e) {}

  // ==========================================
  // 12. WEBGL READPIXELS NOISE
  // ==========================================
  // Same pixel function as the 2D canvas, with positions mapped to top-left coordinates, so readPixels and toDataURL of one
  // WebGL canvas describe the same noisy picture.  Flat results (a cleared colour) are returned exactly as rendered.
  try {
    const noiseReadPixels = (gl, args) => {
      // readPixels(x, y, width, height, format, type, pixels[, dstOffset])
      const x = args[0] | 0, y = args[1] | 0, w = args[2] | 0, h = args[3] | 0, pixels = args[6];
      if (args[4] !== 6408 || args[5] !== 5121) return;                           // RGBA / UNSIGNED_BYTE only
      if (!(pixels instanceof Uint8Array || pixels instanceof Uint8ClampedArray)) return;
      if (w <= 0 || h <= 0 || w * h < MIN_NOISE_PIXELS) return;
      const off = args.length > 7 ? (args[7] >>> 0) : 0;
      const view = pixels.subarray(off, off + w * h * 4);
      if (view.length < w * h * 4 || !isRichPixels(view, w)) return;
      noiseRegion(view, x, y, w, h, gl.drawingBufferHeight | 0);
    };
    const patchReadPixels = (proto) => {
      const orig = proto.readPixels;
      if (typeof orig !== 'function') return;
      let patched = function() {
        const res = orig.apply(this, arguments);
        try { noiseReadPixels(this, arguments); } catch (e) {}
        return res;
      };
      proto.readPixels = makeNative(patched, 'readPixels');
    };
    patchReadPixels(WebGLRenderingContext.prototype);
    if (window.WebGL2RenderingContext) patchReadPixels(WebGL2RenderingContext.prototype);
  } catch (e) {}

  // ==========================================
  // 13. TIMEZONE & LOCALE SPOOFING
  // ==========================================
  const tzLegacyMap = {
    'Asia/Calcutta': 'Asia/Kolkata',
    'Asia/Katmandu': 'Asia/Kathmandu',
    'Asia/Saigon': 'Asia/Ho_Chi_Minh',
    'US/Eastern': 'America/New_York',
    'US/Central': 'America/Chicago',
    'US/Mountain': 'America/Denver',
    'US/Pacific': 'America/Los_Angeles'
  };

  let tzPatchNeeded = false;
  try {
    const targetLoc = (cfg.locale && cfg.locale.trim()) || userLang;
    const targetTz = (cfg.timezone && cfg.timezone.trim()) || '';
    const canonTz = (z) => tzLegacyMap[z] || z;

    // With the DevTools supervisor the browser already runs on the profile's timezone and locale natively; then nothing needs patching.
    let nativeTz = '', nativeLoc = '';
    try { const ro = new Intl.DateTimeFormat().resolvedOptions(); nativeTz = ro.timeZone; nativeLoc = ro.locale; } catch (e) {}
    const tzIsNative = !targetTz || canonTz(nativeTz) === canonTz(targetTz);
    const locIsNative = !targetLoc || nativeLoc === targetLoc;
    tzPatchNeeded = !tzIsNative;

    if (!tzIsNative || !locIsNative) {
      const intlConstructors = [
        Intl.DateTimeFormat,
        Intl.NumberFormat,
        Intl.Collator,
        Intl.PluralRules,
        Intl.RelativeTimeFormat,
        Intl.ListFormat,
        Intl.Segmenter,
        Intl.DisplayNames
      ].filter(Boolean);

      for (const ctor of intlConstructors) {
        if (ctor && ctor.prototype && ctor.prototype.resolvedOptions) {
          const origRes = ctor.prototype.resolvedOptions;
          const patchedRes = function() {
            const res = origRes.apply(this, arguments);
            if (res) {
              // only replace the browser's own default - an explicitly requested locale / zone is reported as asked
              if (!locIsNative && res.locale === nativeLoc) res.locale = targetLoc;
              if (!tzIsNative && ctor === Intl.DateTimeFormat && 'timeZone' in res && res.timeZone === nativeTz) {
                res.timeZone = targetTz;
              }
            }
            return res;
          };
          ctor.prototype.resolvedOptions = makeNative(patchedRes, 'resolvedOptions');
        }
      }
    }
  } catch (e) {}

  if (cfg.timezone && cfg.timezone.trim()) {
    try {
      const targetTz = cfg.timezone.trim();
      if (tzPatchNeeded) {
        const origGetTimezoneOffset = Date.prototype.getTimezoneOffset;
        const tzFormatter = new Intl.DateTimeFormat('en-US', { timeZone: targetTz, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric' });
        const origGetTime = Date.prototype.getTime;
        const patchedGetTimezoneOffset = function() {
          const t = Reflect.apply(origGetTimezoneOffset, this, arguments);   // keeps the native brand check / NaN handling
          try {
            const ms = Reflect.apply(origGetTime, this, []);
            if (isNaN(ms)) return t;
            const sec = Math.floor(ms / 1000) * 1000;
            const parts = {};
            for (const p of tzFormatter.formatToParts(new Date(sec))) parts[p.type] = p.value;
            const wall = Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour % 24, +parts.minute, +parts.second);
            const diff = Math.round((sec - wall) / 60000);
            if (!isNaN(diff)) return diff;
          } catch(e) {}
          return t;
        };
        Date.prototype.getTimezoneOffset = makeNative(patchedGetTimezoneOffset, 'getTimezoneOffset');
      }
    } catch (e) {}
  }

  if (cfg.locale || cfg.acceptLanguage) {
    try {
      const userLang = cfg.locale || 'en-US';
      const userLangs = cfg.acceptLanguage ? cfg.acceptLanguage.split(',').map(l => l.split(';')[0].trim()) : [userLang, 'en'];
      
      let getLang = function() { return userLang; };
      getLang = makeNative(getLang, 'get language');
      Object.defineProperty(Navigator.prototype, 'language', { get: getLang, configurable: true, enumerable: true });

      let getLangs = function() { return Object.freeze(userLangs); };
      getLangs = makeNative(getLangs, 'get languages');
      Object.defineProperty(Navigator.prototype, 'languages', { get: getLangs, configurable: true, enumerable: true });

      if (navigator.hasOwnProperty('language')) delete navigator.language;
      if (navigator.hasOwnProperty('languages')) delete navigator.languages;
    } catch (e) {}
  }

  // ==========================================
  // 14. WEBRTC
  // ==========================================
  // Only the mode "Disabled" acts here.  "Engine" and "Chrome" are native settings (the launch policy, see profile_rules.webrtc_policy):
  // nothing is injected for them, so RTCPeerConnection stays the browser's own function.  (An earlier "Proxy IP" block that wrapped the
  // constructor never ran - it reassigned a const - and was removed in fix 14.)
  // "Disabled" removes the whole WebRTC family of global names (RTCPeerConnection, RTCSessionDescription, RTCIceCandidate, RTCDataChannel ...,
  // webkitRTCPeerConnection): a browser without WebRTC has none of them.  Fix 16 only set the two constructors to undefined, so
  // 'RTCPeerConnection' in window stayed true and the other constructors stayed functions - a page could tell WebRTC had been switched off
  // afterwards.  The names are found by pattern, so the list follows the browser's own; the worker shim does the same inside workers.
  try {
    if (cfg.webrtc === 'Disabled') {
      Object.getOwnPropertyNames(window).forEach(function (n) {
        if (/^(webkitRTC|RTC)/.test(n)) { try { delete window[n]; } catch (e) {} }
      });
    }
  } catch (e) {}

  // ==========================================
  // 15. (removed) fonts
  // ==========================================
  // The former "cross-OS font shield" hid Windows fonts on macOS / Linux profiles and added +-2 px noise to the size of
  // elements that looked like font probes.  Those operating systems are gone, and the noise made offsetWidth,
  // getBoundingClientRect, clientWidth and canvas measureText disagree with each other (and changed the size of ordinary
  // off-screen elements pages measure).  Fonts are now the machine's real fonts, the same in every context.

  // ==========================================
  // 16. ADVANCED AUDIO FINGERPRINTING SPOOFING
  // ==========================================
  try {
    // (OfflineAudioContext.startRendering used to add noise here as well, on top of section 7: every rendered buffer
    // carried it twice and then once more per getChannelData call.  Section 7 now noises each buffer exactly once.)
    if (window.AnalyserNode) {
      const origGetFloatFreq = AnalyserNode.prototype.getFloatFrequencyData;
      let patchedGetFloatFreq = function(array) {
        origGetFloatFreq.apply(this, arguments);
        if (array && array.length) {
          for (let i = 0; i < array.length; i += 50) {
            array[i] = array[i] + (audioNoise * 1000);
          }
        }
      };
      patchedGetFloatFreq = makeNative(patchedGetFloatFreq, 'getFloatFrequencyData');
      AnalyserNode.prototype.getFloatFrequencyData = patchedGetFloatFreq;

      const origGetByteFreq = AnalyserNode.prototype.getByteFrequencyData;
      let patchedGetByteFreq = function(array) {
        origGetByteFreq.apply(this, arguments);
        if (array && array.length) {
          const delta = (seedHash('bytefreq') % 3) - 1;
          for (let i = 0; i < array.length; i += 50) {
            if (array[i] > 0 && array[i] < 255) {
              array[i] = Math.max(0, Math.min(255, array[i] + delta));
            }
          }
        }
      };
      patchedGetByteFreq = makeNative(patchedGetByteFreq, 'getByteFrequencyData');
      AnalyserNode.prototype.getByteFrequencyData = patchedGetByteFreq;

      const origGetByteTime = AnalyserNode.prototype.getByteTimeDomainData;
      let patchedGetByteTime = function(array) {
        origGetByteTime.apply(this, arguments);
        if (array && array.length) {
          const delta = (seedHash('bytetimed') % 3) - 1;
          for (let i = 0; i < array.length; i += 50) {
            if (array[i] > 0 && array[i] < 255) {
              array[i] = Math.max(0, Math.min(255, array[i] + delta));
            }
          }
        }
      };
      patchedGetByteTime = makeNative(patchedGetByteTime, 'getByteTimeDomainData');
      AnalyserNode.prototype.getByteTimeDomainData = patchedGetByteTime;
    }
  } catch (e) {}

  // ==========================================
  // 17. WEB WORKER GLOBAL SCOPE (fallback only)
  // ==========================================
  // With the DevTools supervisor every worker (dedicated, shared, service) receives its overrides natively
  // before it starts, so nothing is done here. Without it, JavaScript workers built from a Blob get the
  // same shim prepended (workers loaded from a URL cannot be reached this way).
  try {
    if (!cfg.cdpWorkers && cfg.workerShim && window.URL && window.URL.createObjectURL) {
      const origCreateObjectURL = window.URL.createObjectURL;
      const shimSource = String(cfg.workerShim);
      const patchedCreateObjectURL = function(obj) {
        try {
          if (obj instanceof Blob && obj.type && (obj.type === 'application/javascript' || obj.type === 'text/javascript')) {
            return Reflect.apply(origCreateObjectURL, this, [new Blob([shimSource, '\n', obj], { type: obj.type })]);
          }
        } catch(e) {}
        return Reflect.apply(origCreateObjectURL, this, arguments);
      };
      window.URL.createObjectURL = makeNative(patchedCreateObjectURL, 'createObjectURL');
    }
  } catch(e) {}
  // ==========================================
  // 18. WEBGPU ADAPTER INFO (vendor + architecture only)
  // ==========================================
  // The two values come from stealth_engine.py (gpu_strings.webgpu_adapter): lower-case vendor and Dawn's architecture name
  // for the PCI id inside the claimed WebGL renderer, so WebGL and WebGPU name the same GPU.  Chrome leaves device and
  // description empty unless the "WebGPU developer features" flag is on, so they are not touched (the old code filled
  // them with the renderer string, which no real Chrome does).
  try {
    if (cfg.webgpuVendor && window.GPUAdapterInfo && window.GPUAdapterInfo.prototype) {
      const infoProto = window.GPUAdapterInfo.prototype;
      const claimed = { vendor: cfg.webgpuVendor, architecture: cfg.webgpuArch || '' };
      ['vendor', 'architecture'].forEach(prop => {
        const desc = Object.getOwnPropertyDescriptor(infoProto, prop);
        if (!desc || !desc.get) return;
        const origGet = desc.get;
        const patchedGet = makeNative(function() {
          Reflect.apply(origGet, this, []);          // keeps the native "Illegal invocation" for foreign receivers
          return claimed[prop];
        }, `get ${prop}`);
        Object.defineProperty(infoProto, prop, { get: patchedGet, enumerable: desc.enumerable, configurable: desc.configurable });
      });
    }
  } catch(e) {}

  // ==========================================
  // 19. WINDOW.CHROME OBJECT INTEGRITY DISGUISE
  // ==========================================
  try {
    if (typeof window !== 'undefined') {
      if (!window.chrome) {
        window.chrome = {};
      }
      if (!window.chrome.app) {
        window.chrome.app = {
          isInstalled: false,
          InstallState: { DISABLED: 'disabled', INSTALLED: 'installed', NOT_INSTALLED: 'not_installed' },
          RunningState: { CANNOT_RUN: 'cannot_run', READY_TO_RUN: 'ready_to_run', RUNNING: 'running' },
          getIsInstalled: makeNative(function() { return false; }, 'getIsInstalled'),
          getDetails: makeNative(function() { return null; }, 'getDetails'),
          installState: makeNative(function() {}, 'installState')
        };
      }
      if (!window.chrome.csi) {
        let csiFn = function() {
          return {
            startE: Math.floor(performance.timeOrigin || (performance.timing ? performance.timing.navigationStart : Date.now())),
            onloadT: Math.floor((performance.timing ? performance.timing.loadEventEnd : Date.now())),
            pageT: (performance.now ? performance.now() : 0),
            tran: 15
          };
        };
        csiFn = makeNative(csiFn, 'csi');
        window.chrome.csi = csiFn;
      }
      if (!window.chrome.loadTimes) {
        let loadTimesFn = function() {
          const t = performance.timing || {};
          const origin = performance.timeOrigin || t.navigationStart || Date.now();
          return {
            requestTime: origin / 1000,
            startLoadTime: origin / 1000,
            commitLoadTime: (origin + 45) / 1000,
            finishDocumentLoadTime: (origin + 120) / 1000,
            finishLoadTime: (origin + 180) / 1000,
            firstPaintTime: (origin + 70) / 1000,
            firstPaintAfterLoadTime: 0,
            navigationType: 'Other',
            wasFetchedViaSpdy: true,
            wasNpnNegotiated: true,
            npnNegotiatedProtocol: 'h2',
            wasAlternateProtocolAvailable: false,
            connectionInfo: 'h2'
          };
        };
        loadTimesFn = makeNative(loadTimesFn, 'loadTimes');
        window.chrome.loadTimes = loadTimesFn;
      }
    }
  } catch(e) {}

  // 20. (error stacks are scrubbed inside every wrapper created by makeNative)

  // ==========================================
  // 21. PERFORMANCE TIMELINE SANITIZER (EXTENSION SHIELD)
  // ==========================================
  try {
    if (typeof Performance !== 'undefined' && Performance.prototype) {
      function sanitizePerfEntries(entries) {
        if (!entries || !entries.length) return entries;
        return entries.filter(e => {
          const n = (e && e.name) ? String(e.name) : '';
          return !n.includes('inject.js') && !n.includes('config.js');
        });
      }

      if (Performance.prototype.getEntries) {
        const origGetEntries = Performance.prototype.getEntries;
        let patchedGetEntries = function() {
          return sanitizePerfEntries(origGetEntries.apply(this, arguments));
        };
        patchedGetEntries = makeNative(patchedGetEntries, 'getEntries');
        Performance.prototype.getEntries = patchedGetEntries;
      }

      if (Performance.prototype.getEntriesByType) {
        const origGetEntriesByType = Performance.prototype.getEntriesByType;
        let patchedGetEntriesByType = function(type) {
          return sanitizePerfEntries(origGetEntriesByType.apply(this, arguments));
        };
        patchedGetEntriesByType = makeNative(patchedGetEntriesByType, 'getEntriesByType');
        Performance.prototype.getEntriesByType = patchedGetEntriesByType;
      }

      if (Performance.prototype.getEntriesByName) {
        const origGetEntriesByName = Performance.prototype.getEntriesByName;
        let patchedGetEntriesByName = function(name, type) {
          if (typeof name === 'string' && (name.includes('inject.js') || name.includes('config.js'))) {
            return [];
          }
          return sanitizePerfEntries(origGetEntriesByName.apply(this, arguments));
        };
        patchedGetEntriesByName = makeNative(patchedGetEntriesByName, 'getEntriesByName');
        Performance.prototype.getEntriesByName = patchedGetEntriesByName;
      }
    }
  } catch(e) {}

  // ==========================================
  // 22. NETWORK INFORMATION API (NAVIGATOR.CONNECTION)
  // ==========================================
  try {
    {
      const netInfo = {
        downlink: 10,
        effectiveType: '4g',
        rtt: 50,
        saveData: false,
        onchange: null,
        addEventListener: makeNative(function() {}, 'addEventListener'),
        removeEventListener: makeNative(function() {}, 'removeEventListener'),
        dispatchEvent: makeNative(function() { return true; }, 'dispatchEvent'),
        [Symbol.toStringTag]: 'NetworkInformation'
      };

      if (window.NetworkInformation && window.NetworkInformation.prototype) {
        Object.setPrototypeOf(netInfo, window.NetworkInformation.prototype);
        const defNetGetter = (p, v) => {
          let g = function() { return v; };
          g = makeNative(g, `get ${p}`);
          try {
            Object.defineProperty(window.NetworkInformation.prototype, p, {
              get: g,
              configurable: true,
              enumerable: true
            });
          } catch(e) {}
        };
        defNetGetter('downlink', 10);
        defNetGetter('effectiveType', '4g');
        defNetGetter('rtt', 50);
        defNetGetter('saveData', false);
      }

      if (window.Navigator && window.Navigator.prototype) {
        let getConn = function() { return netInfo; };
        getConn = makeNative(getConn, 'get connection');
        Object.defineProperty(window.Navigator.prototype, 'connection', {
          get: getConn,
          configurable: true,
          enumerable: true
        });
      }
      if (navigator.hasOwnProperty('connection')) {
        delete navigator.connection;
      }
    }
  } catch(e) {}

  // ==========================================
  // 23. KEYBOARD LAYOUT MAP ALIGNMENT
  // ==========================================
  try {
    if (userLang.startsWith('en') && navigator.keyboard && navigator.keyboard.getLayoutMap) {
      const qwertyMap = new Map([
        ['KeyA', 'a'], ['KeyB', 'b'], ['KeyC', 'c'], ['KeyD', 'd'], ['KeyE', 'e'],
        ['KeyF', 'f'], ['KeyG', 'g'], ['KeyH', 'h'], ['KeyI', 'i'], ['KeyJ', 'j'],
        ['KeyK', 'k'], ['KeyL', 'l'], ['KeyM', 'm'], ['KeyN', 'n'], ['KeyO', 'o'],
        ['KeyP', 'p'], ['KeyQ', 'q'], ['KeyR', 'r'], ['KeyS', 's'], ['KeyT', 't'],
        ['KeyU', 'u'], ['KeyV', 'v'], ['KeyW', 'w'], ['KeyX', 'x'], ['KeyY', 'y'],
        ['KeyZ', 'z'], ['Digit1', '1'], ['Digit2', '2'], ['Digit3', '3'],
        ['Digit4', '4'], ['Digit5', '5'], ['Digit6', '6'], ['Digit7', '7'],
        ['Digit8', '8'], ['Digit9', '9'], ['Digit0', '0'], ['Minus', '-'],
        ['Equal', '='], ['BracketLeft', '['], ['BracketRight', ']'],
        ['Backquote', '`'], ['Semicolon', ';'], ['Quote', "'"], ['Comma', ','],
        ['Period', '.'], ['Slash', '/'], ['Backslash', '\\']
      ]);
      let patchedGetLayoutMap = async function() {
        return qwertyMap;
      };
      patchedGetLayoutMap = makeNative(patchedGetLayoutMap, 'getLayoutMap');
      if (window.Keyboard && window.Keyboard.prototype) {
        window.Keyboard.prototype.getLayoutMap = patchedGetLayoutMap;
      } else {
        navigator.keyboard.getLayoutMap = patchedGetLayoutMap;
      }
    }
  } catch(e) {}

  normalizeApi();

})();
