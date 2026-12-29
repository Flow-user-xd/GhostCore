// Which hardware a GhostCore profile may claim: the dashboard side of profile_rules.py (same rules, same data -
// src/data/deviceCatalog.js is generated from the Python file).  tests/test_profile_rules_js_parity.py runs both with the same
// choices and compares the results, so the two cannot drift apart.
//
// `host` is what /api/host returns for this PC ({threads, deviceMemory, screen:[w,h] (CSS px), dpr, os, source}) or null.
(function (root) {
  'use strict';
  var D = (typeof module !== 'undefined' && module.exports && typeof require === 'function') ? require('./deviceCatalog.js') : root.GC_HW_DATA;
  if (!D) { return; }

  var KIND_ORDER = ['laptop-igpu', 'laptop-dgpu', 'desktop-dgpu', 'desktop-igpu'];

  function pyRound(x) {                 // Python's round(): halves go to the even number
    var f = Math.floor(x), d = x - f;
    if (d < 0.5) return f;
    if (d > 0.5) return f + 1;
    return f % 2 === 0 ? f : f + 1;
  }
  function num(v, dflt) {
    var n = (typeof v === 'string' && v.trim() === '') ? NaN : Number(v);
    if (v === null || v === undefined || isNaN(n)) return dflt === undefined ? null : dflt;
    return pyRound(n);
  }
  function contains(list, v) { return list.indexOf(v) !== -1; }

  var GPU_BY_KEY = {}, GPU_BY_RENDERER = {}, GPU_BY_NAME = {}, PRESET_BY_ID = {};
  D.gpus.forEach(function (g) { GPU_BY_KEY[g.key] = g; GPU_BY_RENDERER[g.renderer] = g; if (!GPU_BY_NAME[g.token + '|' + g.name]) GPU_BY_NAME[g.token + '|' + g.name] = g; });   // a name shared by several chips: the first row (the old shapes carry no id)
  D.presets.forEach(function (p) { PRESET_BY_ID[p.id] = p; });
  var ALIAS = {}, FAMILY = {};
  (D.nameAliases || []).forEach(function (a) { ALIAS[a[0] + '|' + a[1]] = a[2]; });
  D.familyNames.forEach(function (f) { FAMILY[f[0] + '|' + f[1]] = f[2]; });

  function deviceMemory(ram) {
    var r = Number(ram);
    if (isNaN(r)) return 8;
    if (r <= D.minDeviceMemory) return D.minDeviceMemory;
    var lo = 1;
    while (lo * 2 <= r) lo *= 2;
    var hi = lo * 2;
    var v = (r - lo) <= (hi - r) ? lo : hi;
    return Math.max(D.minDeviceMemory, Math.min(D.maxDeviceMemory, v));
  }
  function css(w, h, dpr) { var d = dpr || 1.0; return [pyRound(w / d), pyRound(h / d)]; }
  function scaleOk(scales, dpr) {
    if (dpr === null || dpr === undefined) return true;
    return scales.some(function (s) { return Math.abs(s - dpr) < 0.011; });
  }

  function hostThreads(h) { return h ? num(h.threads) : null; }
  function hostMemory(h) { return h ? num(h.deviceMemory) : null; }
  // A profile with hardware.beyondPc === true is checked against this PC without the limits (threads, memory, screen).
  function limitsOff(h) {
    if (!h) return h;
    var c = {};
    Object.keys(h).forEach(function (k) { c[k] = h[k]; });
    c.threads = null; c.deviceMemory = null; c.screen = null;
    return c;
  }
  function effectiveHost(p, host) { var hw = p && p.hardware; return host && hw && typeof hw === 'object' && hw.beyondPc === true ? limitsOff(host) : host; }
  // what a website could catch because the profile claims more (or other) than this PC has: [[code, text]] (`host` is the real one)
  function hostDifferences(profile, host) {
    var out = [];
    if (!host || (profile.hardware || {}).beyondPc !== true) return out;
    var hw = profile.hardware || {}, res = profile.resolution || {};
    var ht = hostThreads(host), hm = hostMemory(host), hs = host.screen, dpr = host.dpr;
    var cores = num(hw.cpuCores), ram = num(hw.memoryGb);
    if (ht !== null && cores !== null && cores > ht) out.push(['threads', 'claims ' + cores + ' threads, this PC has ' + ht + ': a website can count the real threads with parallel workers']);
    if (hm !== null && ram !== null && deviceMemory(ram) !== hm) out.push(['memory', 'navigator.deviceMemory says ' + deviceMemory(ram) + ' GB, the Device-Memory request header (the real RAM) says ' + hm + ' GB: one header check shows it']);
    var w = num(res.width), h = num(res.height);
    if (hs && w && h) { var c = css(w, h, dpr); if (c[0] < hs[0] || c[1] < hs[1]) out.push(['screen', 'screen ' + c[0] + 'x' + c[1] + " is smaller than this PC's: a maximised window would be bigger than it"]); }
    return out;
  }
  function hostOs(h) { return h && contains(D.osChoices, h.os) ? h.os : null; }
  function hostWindowsNumber(h) { var o = hostOs(h); return o ? parseInt(o.split(' ').pop(), 10) : null; }

  function gpuByKey(key) { return GPU_BY_KEY[key] || null; }
  function gpuSpec(vendor, renderer) {
    var g = GPU_BY_RENDERER[String(renderer || '')];
    if (g && g.vendor === vendor) return g;
    var m = /^ANGLE \((?<v>[^,()]+), (?<name>.+?)(?: \(0x[0-9A-Fa-f]{8}\))? Direct3D11/.exec(String(renderer || ''));
    if (m) {
      var alias = ALIAS[m.groups.v + '|' + m.groups.name];
      var byName = GPU_BY_NAME[m.groups.v + '|' + (alias || m.groups.name)];
      if (byName) return byName;
    }
    return g || null;
  }

  function allowedThreads(gpu, host) {
    var cap = hostThreads(host);
    return gpu.threads.filter(function (t) { return cap === null || t <= cap; });
  }
  function allowedRam(gpu, host) {
    var cap = hostMemory(host);
    return gpu.ram.filter(function (r) { return cap === null || deviceMemory(r) === cap; });
  }
  function allowedPanels(gpu, host) {
    var dpr = host ? host.dpr : null, hs = host ? host.screen : null;
    function collect(strict) {
      var out = [];
      D.panels[gpu.kind].forEach(function (p) {
        var w = p[0], h = p[1], scales = p[2];
        if (gpu.maxPixels && w * h > gpu.maxPixels) return;
        if (strict && !scaleOk(scales, dpr)) return;
        var c = css(w, h, dpr);
        if (hs && (c[0] < hs[0] || c[1] < hs[1])) return;
        out.push({ w: w, h: h, scale: dpr || 1.0, css: c });
      });
      return out;
    }
    var a = collect(true);
    return a.length ? a : collect(false);
  }
  function gpuWindowsOk(gpu, host) { var n = hostWindowsNumber(host); return n === null || contains(gpu.windows, n); }

  function presetFitProblems(preset, host) {
    var g = GPU_BY_KEY[preset.gpu], out = [];
    var ht = hostThreads(host), hm = hostMemory(host);
    if (ht !== null && preset.threads > ht) out.push('needs ' + preset.threads + ' threads, this PC has ' + ht);
    if (hm !== null && deviceMemory(preset.ram) !== hm && !allowedRam(g, host).some(function (r) { return r >= g.usualRam; })) out.push('is not sold with the memory this PC has (' + hm + ' GB)');      // (another usual memory size of this machine is as real)
    if (!gpuWindowsOk(g, host)) out.push('is not sold with ' + hostOs(host));
    var okPanel = allowedPanels(g, host).some(function (p) { return p.w === preset.panel[0] && p.h === preset.panel[1]; });
    if (!okPanel) out.push('has a ' + preset.panel[0] + 'x' + preset.panel[1] + " screen that does not fit this PC's screen and scale");
    return out;
  }
  function fittingPresets(host) { return D.presets.filter(function (p) { return presetFitProblems(p, host).length === 0; }); }
  // The memory this machine has when it is claimed on `host`, and its name with it (profile_rules.py preset_ram, preset_name).
  function presetRam(preset, host) {
    var g = GPU_BY_KEY[preset.gpu], fits = allowedRam(g, host);
    return contains(fits, preset.ram) || !fits.length ? preset.ram : usualFirst(fits, g.usualRam)[0];
  }
  function presetName(preset, host) { return preset.cpu + ' \u00b7 ' + GPU_BY_KEY[preset.gpu].short + ' \u00b7 ' + presetRam(preset, host) + ' GB \u00b7 ' + preset.panel[0] + '\u00d7' + preset.panel[1]; }

  function vendorToken() {
    var blob = Array.prototype.slice.call(arguments).map(function (t) { return String(t || ''); }).join(' ').toLowerCase();
    var words = [['NVIDIA', ['nvidia', 'geforce', 'rtx', 'gtx']], ['AMD', ['amd', 'radeon', 'ati']], ['Intel', ['intel', 'uhd', 'iris', 'arc']]];
    for (var i = 0; i < words.length; i++) {
      if (words[i][1].some(function (w) { return blob.indexOf(w) !== -1; })) return words[i][0];
    }
    return '';
  }
  function fallbackGpu(vendor, renderer, host) {
    var token = vendorToken(vendor, renderer), fits = fittingPresets(host);
    if (!fits.length) fits = D.presets;
    for (var i = 0; i < fits.length; i++) {
      if (!token || GPU_BY_KEY[fits[i].gpu].token === token) return GPU_BY_KEY[fits[i].gpu];
    }
    return GPU_BY_KEY[fits[0].gpu];
  }
  function usualFirst(values, floor) {
    var u = values.filter(function (v) { return v >= floor; });
    return u.length ? u : values.slice();
  }
  function nearest(value, options) {
    if (!options.length) return value;
    var best = options[0];
    options.forEach(function (o) {
      var a = Math.abs(o - value), b = Math.abs(best - value);
      if (a < b || (a === b && o < best)) best = o;
    });
    return best;
  }

  function normalizeProfile(p, host) {
    var notes = [];
    if (!p || typeof p !== 'object') return notes;
    if (!p.hardware || typeof p.hardware !== 'object') p.hardware = {};
    if (!p.resolution || typeof p.resolution !== 'object') p.resolution = {};
    var hw = p.hardware, res = p.resolution;
    if ('beyondPc' in hw) hw.beyondPc = hw.beyondPc === true;
    if (hw.canvasNoise !== 'Real') hw.canvasNoise = 'Noise';
    host = effectiveHost(p, host);

    var g = gpuSpec(hw.webGlVendor, hw.webGlRenderer);
    if (!g) {
      g = fallbackGpu(hw.webGlVendor, hw.webGlRenderer, host);
      notes.push('GPU "' + String(hw.webGlRenderer || '').slice(0, 60) + '" is not a string a real Chrome prints; now ' + g.name);
    } else if (hw.webGlVendor !== g.vendor || hw.webGlRenderer !== g.renderer) {
      notes.push('GPU written the way Chrome prints it (' + g.name + ')');
    }
    hw.webGlVendor = g.vendor; hw.webGlRenderer = g.renderer;

    var cores = num(hw.cpuCores), oldC = cores, cap = hostThreads(host);
    if (cores === null || cores < 1) { var at = allowedThreads(g, host); cores = usualFirst(at.length ? at : g.threads, g.usualThreads)[0]; }
    else if (!contains(D.threadChoices, cores)) cores = nearest(cores, D.threadChoices);
    if (cap !== null && cores > cap) cores = cap;
    if (cores !== oldC) notes.push('CPU threads ' + oldC + ' -> ' + cores);
    hw.cpuCores = cores;

    var ram = num(hw.memoryGb), oldR = ram, mcap = hostMemory(host);
    if (ram === null || ram < 1) { var ar = allowedRam(g, host); ram = usualFirst(ar.length ? ar : g.ram, g.usualRam)[0]; }
    else if (!contains(D.ramChoices, ram)) ram = nearest(ram, D.ramChoices);
    if (mcap !== null && deviceMemory(ram) !== mcap) ram = mcap;
    if (ram !== oldR) notes.push('memory ' + oldR + ' GB -> ' + ram + ' GB');
    hw.memoryGb = ram;

    var w = num(res.width), h = num(res.height);
    if (!w || !h || !(w >= 100 && w <= 7680 && h >= 100 && h <= 4320)) {
      var panels = allowedPanels(g, host);
      w = panels.length ? panels[0].w : 1920; h = panels.length ? panels[0].h : 1080;
      notes.push('screen set to ' + w + 'x' + h);
    }
    var hs = host ? host.screen : null, dpr = host ? host.dpr : null;
    if (hs) {
      var c = css(w, h, dpr);
      if (c[0] < hs[0] || c[1] < hs[1]) {
        var nw = pyRound(hs[0] * (dpr || 1.0)), nh = pyRound(hs[1] * (dpr || 1.0));
        notes.push('screen ' + w + 'x' + h + " is smaller than this PC's screen, now " + nw + 'x' + nh);
        w = nw; h = nh;
      }
    }
    res.width = w; res.height = h; res.dpr = 1;

    var cur = contains(D.osChoices, p.os) ? p.os : null;
    var target = hostOs(host) || cur || 'Windows 11';
    if (p.os !== target) notes.push('system ' + p.os + ' -> ' + target);
    p.os = target;
    return notes;
  }

  function issues(p, host) {
    var out = [], hw = p.hardware || {}, res = p.resolution || {};
    var realHost = host;
    host = effectiveHost(p, host);
    var g = gpuSpec(hw.webGlVendor, hw.webGlRenderer);
    if (!g) return [['gpu', 'GPU string is not one a real Chrome prints']];
    if (hw.webGlVendor !== g.vendor || hw.webGlRenderer !== g.renderer) out.push(['gpu', 'GPU vendor / renderer are not written the way Chrome prints them']);
    var cores = num(hw.cpuCores), ram = num(hw.memoryGb);
    if (!contains(D.threadChoices, cores) && !(hostThreads(host) === cores)) out.push(['threads', 'CPU threads ' + cores + ' is not a value real machines report']);
    if (!contains(D.ramChoices, ram) && !(hostMemory(host) === ram)) out.push(['ram', 'memory ' + ram + ' GB is not a value real machines have']);
    if (hostThreads(host) !== null && cores !== null && cores > hostThreads(host)) out.push(['above-host-threads', 'claims ' + cores + ' threads, this PC has ' + hostThreads(host)]);
    if (hostMemory(host) !== null && ram !== null && deviceMemory(ram) !== hostMemory(host)) out.push(['host-memory', 'claims ' + deviceMemory(ram) + ' GB, this PC reports ' + hostMemory(host) + ' (the Device-Memory header would contradict it)']);
    if (hostOs(host) && p.os !== hostOs(host)) out.push(['os', 'claims ' + p.os + ', this PC runs ' + hostOs(host)]);
    if (!contains(D.osChoices, p.os)) out.push(['os', 'unknown system ' + p.os]);
    var hs = host ? host.screen : null, dpr = host ? host.dpr : null;
    var w = num(res.width), h = num(res.height);
    if (!w || !h) out.push(['screen', 'no screen size']);
    else if (hs) { var c = css(w, h, dpr); if (c[0] < hs[0] || c[1] < hs[1]) out.push(['screen-smaller-than-host', "screen is smaller than this PC's"]); }
    if (cores !== null && !contains(g.threads, cores)) {
      if (cores === hostThreads(host)) out.push(['soft:threads-capped', g.name + ' usually comes with ' + Math.min.apply(null, g.threads) + '+ threads; this PC has ' + cores + ', the most a profile can claim']);
      else out.push(['soft:threads-class', cores + ' threads does not go with ' + g.name + ' (' + g.threads.join('/') + ')']);
    }
    if (cores !== null && contains(g.threads, cores) && cores < g.usualThreads) out.push(['soft:threads-rare', cores + ' threads with ' + g.name + ' is an uncommon pairing (it usually comes with ' + g.usualThreads + '+): possible, for example a budget CPU with a high-end card']);
    if (ram !== null && contains(g.ram, ram) && ram < g.usualRam) out.push(['soft:ram-rare', ram + ' GB with ' + g.name + ' is an uncommon pairing (it usually comes with ' + g.usualRam + ' GB or more): possible, for example a card upgraded first']);
    if (ram !== null && !contains(g.ram, ram)) {
      if (ram === hostMemory(host)) out.push(['soft:ram-capped', g.name + ' usually comes with ' + Math.min.apply(null, g.ram) + ' GB or more; this PC reports ' + ram + ' GB, the only size that matches the Device-Memory header']);
      else out.push(['soft:ram-class', ram + ' GB does not go with ' + g.name]);
    }
    if (contains(D.osChoices, p.os) && !contains(g.windows, parseInt(p.os.split(' ').pop(), 10))) out.push(['soft:os-generation', g.name + ' is not sold with ' + p.os]);
    if (w && h && !D.panels[g.kind].some(function (pn) { return pn[0] === w && pn[1] === h; })) out.push(['soft:panel-class', w + 'x' + h + ' is not a screen that comes with ' + D.kindLabel[g.kind].toLowerCase()]);
    if (hw.beyondPc === true) hostDifferences(p, realHost).forEach(function (d) { out.push(['soft:beyond-' + d[0], 'beyond this PC: ' + d[1]]); });
    return out;
  }
  function hardIssues(p, host) { return issues(p, host).filter(function (i) { return i[0].indexOf('soft:') !== 0; }); }

  function profileFromPreset(preset, host, ram, panel) {
    if (typeof preset === 'string') preset = PRESET_BY_ID[preset];
    var g = GPU_BY_KEY[preset.gpu];
    var ramOk = allowedRam(g, host);
    var useRam = contains(ramOk, ram) ? ram : presetRam(preset, host);
    var panOk = allowedPanels(g, host), usePanel = null;
    var cands = (panel ? [panel] : []).concat([preset.panel]);
    for (var i = 0; i < cands.length && !usePanel; i++) {
      var c = cands[i];
      if (c && panOk.some(function (p) { return p.w === c[0] && p.h === c[1]; })) usePanel = [c[0], c[1]];
    }
    if (!usePanel && panOk.length) usePanel = [panOk[0].w, panOk[0].h];
    if (!usePanel) usePanel = [preset.panel[0], preset.panel[1]];
    var out = {
      os: hostOs(host) || 'Windows 11',
      resolution: { width: usePanel[0], height: usePanel[1], dpr: 1 },
      hardware: { cpuCores: preset.threads, memoryGb: useRam, webGlVendor: g.vendor, webGlRenderer: g.renderer, canvasNoise: 'Noise' }
    };
    normalizeProfile(out, host);        // a no-op for a preset that fits; caps a preset on a PC too small for any of them
    return out;
  }
  // rng: any object with choice(list) (tests pass a scripted one; the dashboard uses jsRng below)
  // The catalog GPU of this PC's own graphics card (the real WebGL strings in the host snapshot), or null (profile_rules.py host_gpu).
  function hostGpu(host) {
    var gl = host && host.gpu && host.gpu.webgl;
    return gl && gl.renderer ? gpuSpec(gl.vendor, gl.renderer) : null;
  }
  // True when claiming `p` would describe this very PC: its own graphics card with its own thread count and memory (profile_rules.py
  // is_this_machine).  A random profile never does, a profile made by hand may.
  function isThisMachine(p, host) {
    var g = hostGpu(host);
    return !!g && p.gpu === g.key && p.threads === hostThreads(host) && deviceMemory(presetRam(p, host)) === hostMemory(host);
  }
  // Relatives of this PC's own card (profile_rules.py says why).  host.family is [maker, generation], worked out by the server (host_family).
  function hostFamily(host) { return host && host.family && host.family[0] ? host.family : ['', '']; }
  function familyName(family) { return FAMILY[family[0] + '|' + family[1]] || ((D.makerNames[family[0]] || '') + (family[1] ? ' ' + family[1] : '')).trim(); }
  function kinship(gpu, host) {
    var own = hostFamily(host);
    if (!own[0]) return '';
    return gpu.family[0] !== own[0] ? 'other' : own[1] && gpu.family[1] === own[1] ? 'same' : 'maker';
  }
  function relatedPresets(host, presets) {
    var rings = [['same', ['same']], ['maker', ['same', 'maker']]];
    presets = presets || fittingPresets(host);
    for (var i = 0; i < rings.length; i++) {
      var found = presets.filter(function (p) { return contains(rings[i][1], kinship(GPU_BY_KEY[p.gpu], host)) && !isThisMachine(p, host); }), machines = {};
      found.forEach(function (p) { machines[p.cpu + '|' + p.gpu] = 1; });
      if (Object.keys(machines).length >= D.minRelatives) return [found, rings[i][0]];
    }
    return [presets.slice(), ''];
  }
  function pickPreset(rng, host, category, strict) {
    var fits = fittingPresets(host);
    if (!fits.length) fits = D.presets;
    if (strict) fits = relatedPresets(host, fits)[0];
    var pool = fits.filter(function (p) { return !category || p.category === category; });
    if (!pool.length) pool = fits;
    var others = pool.filter(function (p) { return !isThisMachine(p, host); });     // fix 20: never this PC's own CPU / GPU tuple (unless it is all there is)
    return rng.choice(others.length ? others : pool);
  }
  // The list randomHardware draws a screen from: each allowed panel repeated by its pick weight (profile_rules.py PANEL_PICK_WEIGHT): the
  // preset's own screen is four times as likely as a normal screen of its class, an ultrawide far less likely.
  function panelPool(panels, ownPanel) {
    var pick = D.panelPick, pool = [];
    panels.forEach(function (x) {
      var n = (x.w === ownPanel[0] && x.h === ownPanel[1]) ? pick.own : pick.normal;
      if (!(x.w === ownPanel[0] && x.h === ownPanel[1])) pick.rare.forEach(function (r) { if (r[0] === x.w && r[1] === x.h) n = r[2]; });
      for (var i = 0; i < n; i++) pool.push(x);
    });
    return pool;
  }
  function randomHardware(rng, host, category, strict) {
    var pre = pickPreset(rng, host, category, strict), g = GPU_BY_KEY[pre.gpu];
    var ramList = allowedRam(g, host); if (!ramList.length) ramList = [pre.ram];
    var ram = rng.choice(usualFirst(ramList, g.usualRam));
    var panList = allowedPanels(g, host); if (!panList.length) panList = [{ w: pre.panel[0], h: pre.panel[1] }];
    var pan = rng.choice(panelPool(panList, pre.panel));
    var out = profileFromPreset(pre, host, ram, [pan.w, pan.h]);
    out.presetId = pre.id; out.presetName = pre.cpu + ' \u00b7 ' + g.short;
    return out;
  }
  var jsRng = { choice: function (list) { return list[Math.floor(Math.random() * list.length)]; } };

  function cssScreen(profile, host) {
    var res = profile.resolution || {};
    return css(num(res.width, 1920), num(res.height, 1080), (host && host.dpr) || 1.0);
  }
  function reportedThreads(profile, host) { var c = num((profile.hardware || {}).cpuCores, 8), cap = hostThreads(effectiveHost(profile, host)); return cap !== null ? Math.min(c, cap) : c; }
  function reportedDeviceMemory(profile, host) { var cap = hostMemory(effectiveHost(profile, host)); if (cap !== null) return cap; return deviceMemory(num((profile.hardware || {}).memoryGb, 16)); }

  // The reduced desktop User-Agent every current Chrome sends (the Chrome version is the installed browser's).
  function userAgent(major) {
    return 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/' + (major || '153') + '.0.0.0 Safari/537.36';
  }

  // WebRTC mode of a profile (profile.proxy.webrtc): the same two rules as profile_rules.py (webrtc_mode, webrtc_policy).
  //   Engine = the portable engine as it comes, Chrome (label "Public IP only") = a direct launch works through the public address and shows no local one, Disabled = the whole WebRTC API removed (every RTC* / webkitRTC* name, fix 17).
  //   "Proxy IP" (the old label) and anything unknown mean Engine.  A profile with a proxy always blocks UDP that skips the proxy.
  var WEBRTC_MODES = ['Engine', 'Chrome', 'Disabled'];
  function webrtcMode(value) { return WEBRTC_MODES.indexOf(value) >= 0 ? value : 'Engine'; }
  function webrtcPolicy(mode, hasProxy) {
    mode = webrtcMode(mode);
    if (hasProxy || mode === 'Disabled') return 'disable_non_proxied_udp';
    if (mode === 'Chrome') return 'default_public_interface_only';
    return '';
  }
  function webrtcFlag(mode, hasProxy) { var p = webrtcPolicy(mode, hasProxy); return p ? '--webrtc-ip-handling-policy=' + p : ''; }
  // Every launch switch of the mode (profile_rules.webrtc_args): the policy switch only (fix 15's mDNS feature switch is gone again, fix 16).
  function webrtcArgs(mode, hasProxy) { var flag = webrtcFlag(mode, hasProxy); return flag ? [flag] : []; }

  var api = {
    webrtcMode: webrtcMode, webrtcPolicy: webrtcPolicy, webrtcFlag: webrtcFlag, webrtcArgs: webrtcArgs, webrtcModes: WEBRTC_MODES,
    data: D, pyRound: pyRound, deviceMemory: deviceMemory, gpuByKey: gpuByKey, gpuSpec: gpuSpec, presetById: function (id) { return PRESET_BY_ID[id] || null; },
    allowedThreads: allowedThreads, allowedRam: allowedRam, allowedPanels: allowedPanels, gpuWindowsOk: gpuWindowsOk,
    presetFitProblems: presetFitProblems, fittingPresets: fittingPresets, normalizeProfile: normalizeProfile, issues: issues,
    presetRam: presetRam, presetName: presetName, hostFamily: hostFamily, familyName: familyName, kinship: kinship, relatedPresets: relatedPresets,
    hardIssues: hardIssues, profileFromPreset: profileFromPreset, hostGpu: hostGpu, isThisMachine: isThisMachine, pickPreset: pickPreset, panelPool: panelPool, randomHardware: randomHardware,
    cssScreen: cssScreen, reportedThreads: reportedThreads, reportedDeviceMemory: reportedDeviceMemory, userAgent: userAgent,
    limitsOff: limitsOff, effectiveHost: effectiveHost, hostDifferences: hostDifferences,
    rng: jsRng, kindOrder: KIND_ORDER
  };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
  if (root) { root.GCRules = api; }
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));
