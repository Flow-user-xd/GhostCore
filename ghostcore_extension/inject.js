// GhostCore page script.
//
// The browser runs this file in every frame before the page's own scripts (manifest.json: world MAIN, document_start).  Whatever DevTools can set
// natively is set natively by cdp_supervisor.py: user agent and client hints, time zone, locale, core count, screen, location.  This file covers what is
// left (GPU names, device memory, canvas and audio noise, battery) and stands in for DevTools when that is switched off.
//
// Three rules for everything in here:
//   * What is already right stays the browser's own.  Every replaced function is one more thing a page can look at.
//   * A replaced function calls the browser's own one, so its checks, its errors and its side effects stay the browser's.
//   * Nothing is answered that looks different from another side: in a worker, in a request header, through a second way of reading the same thing.
//
// What this file no longer does, and why, is written down at the end.
(function ghostMain() {
  const cfg = window.__ghost_tmp_cfg__ || {};
  try { delete window.__ghost_tmp_cfg__; } catch (e) {}

  // Errors inside this script never reach the page.  A test that puts an array into the settings as `report` gets to see them.
  const fail = cfg.report ? e => { cfg.report.push(String((e && e.stack) || e)); } : () => {};

  // How this script's own lines look in an error stack: "chrome-extension://<id>/".  A page may have files called config.js or inject.js of its own.
  const OWN = (() => {
    const text = String(new Error().stack), i = text.indexOf('chrome-extension://');
    return i < 0 ? '' : text.slice(i, text.indexOf('/', i + 19) + 1);
  })();

  // >>> shared with workers.  stealth_engine.build_worker_shim copies the lines from here to "<<< shared with workers" into the script that every worker gets before
  // it starts, so a page and its workers run the same code.  From outside this part it uses only OWN and fail.
  //
  // The browser's own functions, taken before the page runs: a page that replaces Reflect.apply or WeakMap.prototype.get later does not see this script at work.
  const apply = Reflect.apply, descriptor = Object.getOwnPropertyDescriptor, define = Object.defineProperty, protoOf = Object.getPrototypeOf, setProto = Object.setPrototypeOf;
  const imul = Math.imul, toTag = Object.prototype.toString, then = Promise.prototype.then;
  const includes = String.prototype.includes, indexOf = String.prototype.indexOf, slice = String.prototype.slice, split = String.prototype.split, lower = String.prototype.toLowerCase;
  const MapOf = WeakMap, SetOf = WeakSet, mapGet = MapOf.prototype.get, mapSet = MapOf.prototype.set, mapHas = MapOf.prototype.has, setAdd = SetOf.prototype.add, setHas = SetOf.prototype.has;
  const pin = (o, key, value) => { define(o, key, { __proto__: null, value }); return o; };
  const weakMap = () => pin(pin(pin(new MapOf(), 'get', mapGet), 'set', mapSet), 'has', mapHas);
  const weakSet = () => pin(pin(new SetOf(), 'add', setAdd), 'has', setHas);
  const tag = o => apply(slice, apply(toTag, o, []), [8, -1]);                                             // 'HTMLCanvasElement', 'ImageBitmap', ...
  // An object as an argument is turned into its number here, once, the way the browser would do it: asking it a second time would be visible (valueOf).
  const plain = v => ((typeof v === 'object' && v !== null) || typeof v === 'function' ? +v : v);

  let realm = null;                         // the global object that is being covered (a page covers script-less frames of its own as well)

  // FUNCTIONS THAT PRINT AS THE BROWSER'S OWN.  A page can make the browser print the real text of a function, and not only with toString: the messages of some errors hold
  // it (class X extends f, Reflect.construct(String, [], f), structuredClone(f)), and those cannot be changed.  But V8 prints "function f() { [native code] }"
  // by itself when it could not note down how far a function's name is from its bracket, and that is so from 65536 characters on.  So every function that takes the place
  // of one of the browser's is made from a literal of its own, with its real name, and for /*far*/ stealth_engine.page_script puts that many spaces into the
  // copy a profile gets.  Nothing else has to be hidden: Function.prototype.toString is the browser's own.
  const getterIn = (o, key) => descriptor(o, key).get;
  const METHOD = {
    getContext: f => ({ getContext/*far*/(...args) { return f(this, args); } }).getContext,
    convertToBlob: f => ({ convertToBlob/*far*/(...args) { return f(this, args); } }).convertToBlob,
    transferToImageBitmap: f => ({ transferToImageBitmap/*far*/(...args) { return f(this, args); } }).transferToImageBitmap,
    createImageBitmap: f => ({ createImageBitmap/*far*/(...args) { return f(this, args); } }).createImageBitmap,
    getImageData: f => ({ getImageData/*far*/(...args) { return f(this, args); } }).getImageData,
    drawImage: f => ({ drawImage/*far*/(...args) { return f(this, args); } }).drawImage,
    fillText: f => ({ fillText/*far*/(...args) { return f(this, args); } }).fillText,
    strokeText: f => ({ strokeText/*far*/(...args) { return f(this, args); } }).strokeText,
    fill: f => ({ fill/*far*/(...args) { return f(this, args); } }).fill,
    stroke: f => ({ stroke/*far*/(...args) { return f(this, args); } }).stroke,
    getParameter: f => ({ getParameter/*far*/(...args) { return f(this, args); } }).getParameter,
    readPixels: f => ({ readPixels/*far*/(...args) { return f(this, args); } }).readPixels
  };
  // A line that ends in "without DevTools" is left out while the DevTools supervisor is on: the browser then has these values itself.  One that ends in "for voices" is only
  // there in a profile that needs it (coverVoices).
  const GETTER = {
    platform: f => getterIn({ get platform/*far*/() { return f(this); } }, 'platform'),
    hardwareConcurrency: f => getterIn({ get hardwareConcurrency/*far*/() { return f(this); } }, 'hardwareConcurrency'),
    deviceMemory: f => getterIn({ get deviceMemory/*far*/() { return f(this); } }, 'deviceMemory'),
    vendor: f => getterIn({ get vendor/*far*/() { return f(this); } }, 'vendor'),
    architecture: f => getterIn({ get architecture/*far*/() { return f(this); } }, 'architecture'),
    userAgent: f => getterIn({ get userAgent/*far*/() { return f(this); } }, 'userAgent'),                     // without DevTools
    appVersion: f => getterIn({ get appVersion/*far*/() { return f(this); } }, 'appVersion'),                   // without DevTools
    language: f => getterIn({ get language/*far*/() { return f(this); } }, 'language'),                         // without DevTools
    languages: f => getterIn({ get languages/*far*/() { return f(this); } }, 'languages')                       // without DevTools
  };

  // Takes this script's lines out of an error's stack.  Assigning keeps the property what it is in the browser (an accessor since Chrome 154, a value before).
  function scrub(e) {
    try {
      const text = OWN && e !== null && typeof e === 'object' ? e.stack : '';
      if (typeof text === 'string' && apply(includes, text, [OWN])) {
        const lines = apply(split, text, ['\n']);
        let kept = lines[0];
        for (let i = 1; i < lines.length; i++) if (!apply(includes, lines[i], [OWN])) kept += '\n' + lines[i];
        e.stack = kept;
      }
    } catch (x) {}
    return e;
  }

  // Puts a function in the place of P[key].  work(original, self, args) does the job.
  function hook(P, key, work) {
    const d = P && descriptor(P, key);
    if (!d || typeof d.value !== 'function' || !METHOD[key]) return;
    const original = d.value;
    const fn = METHOD[key]((self, args) => { try { return work(original, self, args); } catch (e) { throw scrub(e); } });
    define(P, key, { __proto__: null, value: likeNative(fn, original), writable: d.writable, enumerable: d.enumerable, configurable: d.configurable });
  }

  // The same for a getter.  The browser's own getter runs first and refuses a foreign receiver ("Illegal invocation"); answer(value, self) says what the page gets.
  // A property the browser does not have is never added: on plain http pages there is no navigator.deviceMemory, for example.
  function hookGetter(P, key, answer) {
    const d = P && descriptor(P, key);
    if (!d || typeof d.get !== 'function' || !GETTER[key]) return;
    const original = d.get;
    const fn = GETTER[key](self => { try { return answer(apply(original, self, []), self); } catch (e) { throw scrub(e); } });
    define(P, key, { __proto__: null, get: likeNative(fn, original), set: d.set, enumerable: d.enumerable, configurable: d.configurable });
  }
  const fixedGetter = (P, key, value) => hookGetter(P, key, () => value);

  function likeNative(fn, original) {
    define(fn, 'length', { __proto__: null, value: original.length, configurable: true });
    const home = realm.Function.prototype;                                                 // a function for another frame belongs to that frame
    if (protoOf(fn) !== home) setProto(fn, home);
    return fn;
  }

  // ---- Canvas and WebGL ------------------------------------------------------------------------------------------------------------------------------------
  // G: the global object.  N: the profile's noise settings.  gpu: the names WebGL reports, or null.  bitmapLevel: what to think of an ImageBitmap that nobody here
  // has seen being made (see levels below): 1 in a page, which may have got it from a worker that drew text; 0 in a worker, which mostly gets decoded pictures,
  // such as map tiles, whose pixels are numbers that must stay exact.
  //
  // WHAT GETS NOISE.  Two machines draw text and curves differently at their soft edges, and two graphics cards calculate the colours of a WebGL picture differently.
  // Nowhere else: a filled rectangle, a crisp line, a picture that was decoded and pixels that the page wrote itself are the same everywhere, and a page knows
  // what they have to be.  So the noise goes
  //   1. only into canvases on which text, a shape, or another canvas of that kind was drawn, and into canvases that are not 2D (WebGL ...);
  //   2. there only to pixels that lie on a ramp: their value is strictly between those of their two neighbours in the row or in the column; in WebGL pictures
  //      also on a slow ramp, where neighbours are one or two steps apart;
  //   3. of those only to some, chosen by their position and the profile's salt.
  // At a chosen pixel the last bit of the colour (for a half-transparent pixel: of the transparency) is set to a value that depends on the position alone: one step
  // at most, and two pixels that are two steps apart never change places.
  // Whether a pixel is on a ramp is decided without looking at last bits.  So the answer is the same whichever function reads the canvas, whichever part of
  // it is read, and however often a picture is read, written back and read again.
  function coverGraphics(G, N, gpu, bitmapLevel) {
    const proto = name => { const C = G[name]; return C && C.prototype; };
    const method = (P, key) => { const d = P && descriptor(P, key); return d && d.value; };
    const getter = (P, key) => { const d = P && descriptor(P, key); return d && d.get; };

    for (const P of [proto('WebGLRenderingContext'), proto('WebGL2RenderingContext')]) {
      const getParameter = method(P, 'getParameter');
      if (!getParameter) continue;
      const isTwo = P === proto('WebGL2RenderingContext');
      const readPixels = method(P, 'readPixels'), bufferWidth = getter(P, 'drawingBufferWidth'), bufferHeight = getter(P, 'drawingBufferHeight');
      if (gpu && gpu.vendor && gpu.renderer) {
        hook(P, 'getParameter', (original, self, args) => {
          if (args.length) args[0] = plain(args[0]);
          const answer = apply(original, self, args);
          if (typeof answer !== 'string') return answer;
          const name = +args[0] >>> 0;                             // '37446' and 37446.5 mean the same to the browser
          return name === 37445 ? gpu.vendor : name === 37446 ? gpu.renderer : answer;      // UNMASKED_VENDOR_WEBGL, UNMASKED_RENDERER_WEBGL
        });
      }
      if (!N) continue;
      const bind = method(P, 'bindBuffer'), about = method(P, 'getBufferParameter'), load = method(P, 'getBufferSubData'), store = method(P, 'bufferSubData');
      // Only the picture on the canvas itself: a program that draws into a buffer of its own reads numbers from it (object picking, calculations), and so does one that
      // reads a handful of pixels.
      hook(P, 'readPixels', (original, self, args) => {
        for (let i = 0; i < 4 && i < args.length; i++) args[i] = plain(args[i]);
        const answer = apply(original, self, args);
        try {
          const x = args[0] | 0, y = args[1] | 0, w = args[2] | 0, h = args[3] | 0, into = args[6], kind = into && tag(into), packed = isTwo && typeof into === 'number';
          if (w < 1 || h < 1 || w * h < 64 || +args[4] !== 6408 || +args[5] !== 5121 || (kind !== 'Uint8Array' && kind !== 'Uint8ClampedArray' && !packed)) return answer;
          if (apply(getParameter, self, [isTwo ? 0x8CAA : 0x8CA6]) !== null) return answer;                                   // READ_FRAMEBUFFER_BINDING, FRAMEBUFFER_BINDING
          if (isTwo && (apply(getParameter, self, [0x0D02]) || apply(getParameter, self, [0x0D03]) || apply(getParameter, self, [0x0D04]))) return answer;   // rows laid out in
          if (w % 2 && apply(getParameter, self, [0x0D05]) === 8) return answer;                                                                            // a way of its own
          const W = apply(bufferWidth, self, []), H = apply(bufferHeight, self, []);
          const change = view => {
            if (x === 0 && y === 0 && w === W && h === H) return alter(view, w, h, 0, 0, 0, H, 0, true);
            const wide = w + 2 * RIM, high = h + 2 * RIM, around = new Uint8Array(wide * high * 4);
            apply(readPixels, self, [x - RIM, y - RIM, wide, high, 6408, 5121, around]);
            const hits = alter(around, wide, high, x - RIM, y - RIM, RIM, H, 0, true);
            for (let i = 0; i < hits.length; i++) { const o = hits[i], t = inner(o, wide, w); for (let c = 0; c < 3; c++) view[t + c] = around[o + c]; }
            return hits;
          };
          if (!packed) { change(new Uint8Array(into.buffer, into.byteOffset + (args.length > 7 ? args[7] >>> 0 : 0), w * h * 4)); return answer; }
          // WebGL 2 can also read into a buffer of the graphics card (PIXEL_PACK_BUFFER), which the page looks at later.  The picture is taken out, gets its noise and goes
          // back, so both ways show the same.  Nothing is done where the browser has refused.
          const buffer = apply(getParameter, self, [0x88ED]), start = into - into % 1, view = new Uint8Array(w * h * 4);
          if (!buffer || !(start >= 0) || start + view.length > apply(about, self, [0x88EB, 0x8764])) return answer;
          apply(load, self, [0x88EB, start, view]);
          let hits;
          apply(bind, self, [0x88EB, null]);
          try { hits = change(view); } finally { apply(bind, self, [0x88EB, buffer]); }
          if (hits.length) apply(store, self, [0x88EB, start, view]);
        } catch (e) { fail(e); }
        return answer;
      });
    }
    if (!N) return;

    const STRIDE = N.stride > 0 ? N.stride : 4, SALT = N.salt | 0, PHASE = ((N.phase | 0) % STRIDE + STRIDE) % STRIDE;
    const pixels = getter(proto('ImageData'), 'data'), dataWidth = getter(proto('ImageData'), 'width'), dataHeight = getter(proto('ImageData'), 'height'), dataSpace = getter(proto('ImageData'), 'colorSpace');
    const ImageDataOf = G.ImageData, Offscreen = G.OffscreenCanvas;

    // Where byte o of a block with a rim lies in the block without it.
    const inner = (o, wide, w) => { const p = o >> 2; return (((p / wide | 0) - RIM) * w + p % wide - RIM) * 4; };

    // Is v on a ramp from a to b?  Compared without the last bit.  An even area, a hard edge and the middle of a crisp line are not on one.
    function ramp(a, v, b, slow) {
      a >>= 1; v >>= 1; b >>= 1;
      if (a > b) { const t = a; a = b; b = t; }
      return (v > a && v < b) || (slow && a !== b && b - a < 3 && v >= a && v <= b);
    }

    // What belongs to a pixel: a number made of its position and the profile's salt.  It says to which last bits the noise sets the pixel, and for a solid pixel (chosen)
    // whether at all.  Half-transparent pixels are changed on the squares of one colour of a chess board only: the four beside such a pixel then stay as they are.
    function mark(x, y) {
      let p = imul((((y & 0xFFFF) << 16) | (x & 0xFFFF)) ^ SALT, 0x9E3779B1);
      p ^= p >>> 15; p = imul(p, 0x85EBCA6B); p ^= p >>> 13;
      return p ^ p >>> 16;
    }
    const chosen = p => (p >>> 4) % STRIDE === PHASE;
    const square = (x, y) => (x + y + SALT) & 1;

    // d: RGBA bytes of a block, w pixels wide and h high, whose first pixel is at (x0, y0) of the canvas.  rim > 0: that many pixels on every side are there only to be
    // looked at.  flip > 0: the rows run from bottom to top in a picture of that height (WebGL).  soft: how the canvas keeps the colour of half-transparent pixels
    // (BYTES, NUMBERS), or 0 to leave those alone.  slow: slow ramps count too.  Changes d and returns where (byte offsets); was, if given, collects the bytes that stood there.
    function alter(d, w, h, x0, y0, rim, flip, soft, slow, was) {
      const hits = [], next = [], row = w * 4;
      let n = 0;
      // First only look, so that every pixel is judged by the neighbours the canvas has: the answer must not depend on where a block begins.
      for (let j = rim; j < h - rim; j++) {
        const y = flip ? flip - 1 - (y0 + j) : y0 + j;
        for (let i = rim, o = (j * w + rim) * 4; i < w - rim; i++, o += 4) {
          const alpha = d[o + 3];
          if (alpha === 0) continue;
          if (alpha !== 255 && !(soft && square(x0 + i, y))) continue;
          const p = mark(x0 + i, y);
          if (alpha === 255 && !chosen(p)) continue;
          // the neighbours; outside the canvas there is nothing (transparent)
          const L = i > 0 ? o - 4 : -1, R = i < w - 1 ? o + 4 : -1, U = j > 0 ? o - row : -1, D = j < h - 1 ? o + row : -1;
          let r = d[o], g = d[o + 1], b = d[o + 2], a = alpha;
          if (alpha === 255) {
            const across = L >= 0 && R >= 0 && d[L + 3] === 255 && d[R + 3] === 255, down = U >= 0 && D >= 0 && d[U + 3] === 255 && d[D + 3] === 255;
            if ((across && ramp(d[L], r, d[R], slow)) || (down && ramp(d[U], r, d[D], slow))) r = (r & 254) | (p & 1);
            if ((across && ramp(d[L + 1], g, d[R + 1], slow)) || (down && ramp(d[U + 1], g, d[D + 1], slow))) g = (g & 254) | (p >>> 1 & 1);
            if ((across && ramp(d[L + 2], b, d[R + 2], slow)) || (down && ramp(d[U + 2], b, d[D + 2], slow))) b = (b & 254) | (p >>> 2 & 1);
          } else if (alpha > 1 && alpha < 254) {
            const l = L < 0 ? 0 : d[L + 3], e = R < 0 ? 0 : d[R + 3], u = U < 0 ? 0 : d[U + 3], t = D < 0 ? 0 : d[D + 3];
            if (ramp(l, alpha, e, slow) || ramp(u, alpha, t, slow)) a = (alpha & 254) | (p >>> 3 & 1);
            if (a !== alpha && soft === BYTES) {
              const colour = recolour(d, w, h, i, j, x0, y0, a, slow);
              if (colour) { r = colour[0]; g = colour[1]; b = colour[2]; } else a = alpha;
            }
          }
          if (r === d[o] && g === d[o + 1] && b === d[o + 2] && a === alpha) continue;
          hits[n] = o; next[n * 4] = r; next[n * 4 + 1] = g; next[n * 4 + 2] = b; next[n * 4 + 3] = a;
          n++;
        }
      }
      for (let i = 0; i < n; i++) for (let c = 0; c < 4; c++) { const o = hits[i] + c; if (was) was[i * 4 + c] = d[o]; d[o] = next[i * 4 + c]; }
      return hits;
    }

    // The colour of the half-transparent pixel (i, j) at another transparency, or null to leave the pixel alone.  A canvas keeps colours multiplied by their
    // transparency and rounded, and a renderer always rounds the same way: in a word of one colour a page finds exactly one colour for every transparency.  So the new
    // colour is calculated the way the renderer did it, from the full colour of the letter.  That colour stands in a solid pixel next to this one; in thin
    // letters without any solid pixel it is the one that explains most of the soft pixels around.  Rounding is to the nearest (graphics cards) or as Chrome's own renderer
    // does it, whichever fits the pixels around.  Where they do not tell, the pixel stays as it is.
    //
    // WHO DIVIDES.  To hand a pixel to the page the browser divides the kept colour by the transparency again: the processor does it for a small block and for a canvas
    // that is read often, the graphics card for the rest, and one page sees both.  They agree unless the result is close to a half: the processor makes 128 of 127.6, a
    // Radeon cuts the number to 16 bits first and makes it 127, and Direct3D allows a tenth to either side.  Of the 32,639 pairs of colour and transparency 6,600 are
    // that close, all of them within an eighth.  The untouched pixels are as they are; a changed one never gets such a pair, so everybody reads the same.
    //
    // WHAT IS LOOKED AT.  Whether a pixel is left alone must not depend on who divided, nor on the noise itself (else a picture that is written back would be read
    // differently).  So only pixels count that the noise never changes, and of those only where the byte tells for certain what the canvas keeps.
    const BYTES = 1, NUMBERS = 2;
    const RIM = 5;                                                             // so far away are the pixels that are looked at
    const nearest = (c, a) => (c * a + 127) / 255 | 0, shifted = (c, a) => c * (a + 1) >> 8;
    const cut = (c, a) => { const over = 2 * (c * a % 255) - 255; return over > 0 && over * 512 < c * a; };      // a Radeon may have rounded this one down as well
    const handed = (kept, a) => (510 * kept + a) / (2 * a) | 0, near = (kept, a) => Math.abs(510 * kept % (2 * a) - a) * 4 <= a;       // near: at most an eighth from a half
    const told = (d, o) => { const a = d[o + 3]; return a < 204 || a === 255 || !(near(nearest(d[o], a), a) || near(nearest(d[o + 1], a), a) || near(nearest(d[o + 2], a), a)); };
    // Does the solid pixel (x, y), which stands at o, lie on a ramp of colours?  The same question as in alter.
    function sloping(d, w, h, x, y, o, slow) {
      const row = w * 4, across = x > 0 && x < w - 1 && d[o - 1] === 255 && d[o + 7] === 255, down = y > 0 && y < h - 1 && d[o - row + 3] === 255 && d[o + row + 3] === 255;
      for (let c = o; c < o + 3; c++) if ((across && ramp(d[c - 4], d[c], d[c + 4], slow)) || (down && ramp(d[c - row], d[c], d[c + row], slow))) return true;
      return false;
    }
    function recolour(d, w, h, i, j, x0, y0, to, slow) {
      const o = (j * w + i) * 4, alpha = d[o + 3], kept = [0, 0, 0];
      // Where the pixel (x, y) stands if it counts, or -1; and the least transparent one that counts beside it.
      const firm = (x, y) => {
        if (x < 0 || y < 0 || x >= w || y >= h) return -1;
        const q = (y * w + x) * 4, a = d[q + 3];
        if (a === 255) return chosen(mark(x0 + x, y0 + y)) && sloping(d, w, h, x, y, q, slow) ? -1 : q;
        return a < 2 || square(x0 + x, y0 + y) || !told(d, q) ? -1 : q;
      };
      const beside = (x, y) => { let best = -1; for (let s = 0; s < 4; s++) { const q = firm(x + (s === 0 ? -1 : s === 1 ? 1 : 0), y + (s === 2 ? -1 : s === 3 ? 1 : 0)); if (q >= 0 && (best < 0 || d[q + 3] > d[best + 3])) best = q; } return best; };
      const from = told(d, o) ? beside(i, j) : -1;
      if (from < 0 || d[from + 3] < 8) return null;
      if (d[from + 3] === 255) {
        const colour = [d[from], d[from + 1], d[from + 2]];
        let another = false, unsure = false, votes = 0;
        for (let c = 0; c < 3; c++) { const is = nearest(d[o + c], alpha); if (is < shifted(colour[c], alpha) - 1 || is > nearest(colour[c], alpha) + 1) another = true; }
        if (another) for (let c = 0; c < 3; c++) colour[c] = handed(nearest(d[o + c], alpha), alpha);           // a neighbour of another colour: go by the pixel's own
        for (let c = 0; c < 3; c++) if (nearest(colour[c], to) !== shifted(colour[c], to) || cut(colour[c], to)) unsure = true;
        if (unsure) {
          // It matters which way this renderer rounds.  Ask the soft pixels around that have a solid one beside them.
          for (let y = j - 3; y <= j + 3; y++) for (let x = i - 3; x <= i + 3; x++) {
            const q = firm(x, y), a = q < 0 ? 255 : d[q + 3], next = a === 255 ? -1 : beside(x, y);
            if (next < 0 || d[next + 3] !== 255) continue;
            for (let c = 0; c < 3; c++) { const n = nearest(d[next + c], a), s = shifted(d[next + c], a), is = nearest(d[q + c], a); if (n !== s && !cut(d[next + c], a)) votes += is === n ? 1 : is === s ? -1 : 0; }
          }
          if (votes === 0) return null;
          if (votes > 0) for (let c = 0; c < 3; c++) if (cut(colour[c], to)) return null;
        }
        for (let c = 0; c < 3; c++) kept[c] = votes < 0 ? shifted(colour[c], to) : nearest(colour[c], to);
      } else {
        const around = [];                                                       // of every pixel around: its transparency and the three colours that are kept
        for (let y = Math.max(0, j - 3); y <= j + 3 && y < h; y++) for (let x = Math.max(0, i - 3); x <= i + 3 && x < w; x++) {
          if (d[(y * w + x) * 4 + 3] === 255) return null;                       // the solid colour is near but not next to it: which one it is stays a guess
          const q = firm(x, y);
          if (q < 0) continue;
          const t = around.length, a = around[t] = d[q + 3];
          for (let c = 0; c < 3; c++) around[t + 1 + c] = nearest(d[q + c], a);
        }
        // Which full colours explain these pixels best?  They all have to give the same pixel, else it stays a guess too.  Looked for from the middle to both sides:
        // the right one is mostly near the middle, and every other one is dropped as soon as it has missed more pixels.
        const reach = 256 / d[from + 3] + 2 | 0;                                   // so far may the full colour be from the one that this neighbour shows
        let best = 1 / 0, sure = false;
        for (let way = 0; way < 2; way++) {
          const found = [0, 0, 0];
          let missed = 0, one = true;
          for (let c = 0; c < 3; c++) {
            const middle = handed(nearest(d[from + c], d[from + 3]), d[from + 3]);
            let least = 1 / 0, same = true;
            for (let n = 0; n <= 2 * reach; n++) {
              const k = middle + (n & 1 ? -(n + 1 >> 1) : n >> 1);
              if (k < 0 || k > 255) continue;
              let misses = 0;
              for (let t = 0; t < around.length && misses <= least; t += 4) {
                const a = around[t], more = (way ? shifted(k, a) : nearest(k, a)) - around[t + 1 + c];
                if (more !== 0 && !(more === 1 && !way && cut(k, a))) misses++;
              }
              if (misses > least) continue;
              const gives = way ? shifted(k, to) : nearest(k, to);
              if (misses < least) { least = misses; found[c] = gives; same = true; }
              if (gives !== found[c] || (!way && cut(k, to))) same = false;
            }
            if (!same) one = false;
            missed += least;
          }
          if (missed < best) { best = missed; sure = one; for (let c = 0; c < 3; c++) kept[c] = found[c]; }
          else if (missed === best && !(one && found[0] === kept[0] && found[1] === kept[1] && found[2] === kept[2])) sure = false;
        }
        if (!sure) return null;
      }
      for (let c = 0; c < 3; c++) if (near(kept[c], to)) return null;
      return [handed(kept[0], to), handed(kept[1], to), handed(kept[2], to)];
    }

    // How far a canvas or a picture depends on the machine: 0 not at all, 1 soft edges (text, shapes), 2 also slow ramps (WebGL and other kinds that are not 2D).
    const known = weakSet();             // 2D contexts that were made through this copy of the script
    const levels = weakMap();            // 2D context -> level, once something above 0 was drawn
    const contextOf = weakMap();         // canvas -> its 2D context, null when it has another kind
    const bitmaps = weakMap();           // ImageBitmap -> level
    // A stranger counts as 1: a page can take getImageData from another frame and use it on a canvas of its own.
    const levelOf = ctx => levels.get(ctx) || (known.has(ctx) ? 0 : 1);
    const canvasLevel = canvas => { const ctx = contextOf.get(canvas); return ctx ? levelOf(ctx) : ctx === null ? 2 : 1; };
    const raise = (ctx, level) => { if (level > (levels.get(ctx) || 0)) levels.set(ctx, level); };

    // Can this picture hold text or shapes that the browser draws itself?  An SVG can; for a blob: address nobody here knows.
    function vector(address) {
      const start = apply(lower, apply(slice, String(address || ''), [0, 2048]), []);
      return apply(indexOf, start, ['data:image/svg']) === 0 || apply(indexOf, start, ['blob:']) === 0 || (apply(indexOf, start, ['data:']) !== 0 && apply(indexOf, start, ['.svg']) > 0);
    }
    function sourceLevel(source) {
      switch (tag(source)) {
        case 'HTMLCanvasElement': case 'OffscreenCanvas': return canvasLevel(source);
        case 'ImageBitmap': return bitmaps.has(source) ? bitmaps.get(source) : bitmapLevel;
        case 'VideoFrame': return bitmapLevel;
        case 'HTMLImageElement': return vector(source.currentSrc || source.src) ? 1 : 0;
        case 'SVGImageElement': return vector(source.href.baseVal) ? 1 : 0;
        default: return 0;                                 // Blob, ImageData, HTMLVideoElement
      }
    }

    const off = kindOf('OffscreenCanvas', 'OffscreenCanvasRenderingContext2D');
    const page = kindOf('HTMLCanvasElement', 'CanvasRenderingContext2D');
    if (page) {
      const createElement = method(proto('Document'), 'createElementNS'), doc = G.document;
      const setWidth = descriptor(page.C, 'width').set, setHeight = descriptor(page.C, 'height').set;
      page.make = (w, h) => { const c = apply(createElement, doc, ['http://www.w3.org/1999/xhtml', 'canvas']); apply(setWidth, c, [w]); apply(setHeight, c, [h]); return c; };
    }
    if (off) off.make = (w, h) => new Offscreen(w, h);

    function kindOf(canvasName, contextName) {
      const C = proto(canvasName), X = proto(contextName);
      return C && X ? { C, X, getContext: method(C, 'getContext'), width: getter(C, 'width'), height: getter(C, 'height'), canvas: getter(X, 'canvas'),
        settings: method(X, 'getContextAttributes'), read: method(X, 'getImageData'), write: method(X, 'putImageData'), draw: method(X, 'drawImage'),
        mix: descriptor(X, 'globalCompositeOperation').set } : null;
    }
    const settingsOf = (kind, ctx) => (ctx && kind.settings ? apply(kind.settings, ctx, []) : { __proto__: null });
    const keeps = set => (set.colorType === 'float16' ? NUMBERS : BYTES);              // a canvas of 16-bit numbers does not round the colours of half-transparent pixels

    // What the encoders get: a copy of the canvas with the noise in it, or null when there is nothing to change.  A canvas that holds a picture from another
    // site throws here, as it does for the page; the caller then lets the browser's own function say so.  Chrome keeps the copy of a canvas on the graphics card on the
    // card too, so whoever divides for getImageData also divides for toDataURL.
    function noisyCopy(kind, canvas) {
      const level = canvasLevel(canvas);
      if (!level) return null;
      const w = apply(kind.width, canvas, []), h = apply(kind.height, canvas, []);
      if (!(w > 0 && h > 0)) return null;
      const set = settingsOf(kind, contextOf.get(canvas)), space = set.colorSpace || 'srgb';
      const copy = kind.make(w, h);
      const ctx = apply(kind.getContext, copy, ['2d', { __proto__: null, alpha: set.alpha !== false, colorSpace: space, colorType: set.colorType || 'unorm8', willReadFrequently: true }]);
      apply(kind.draw, ctx, [canvas, 0, 0]);
      const image = apply(kind.read, ctx, [0, 0, w, h]), soft = keeps(set), hits = alter(apply(pixels, image, []), w, h, 0, 0, 0, 0, soft, level === 2);
      if (!hits.length) return null;
      if (soft === BYTES) {
        const d = apply(pixels, image, []);
        let glass = false;
        for (let i = 3; i < d.length && !glass; i += 4) glass = d[i] !== 0 && d[i] !== 255;
        if (glass) swap(kind, ctx, d, w, hits, space); else apply(kind.write, ctx, [image, 0, 0]);
      } else for (let i = 0; i < hits.length; i++) { const p = hits[i] >> 2; apply(kind.write, ctx, [image, 0, 0, p % w, p / w | 0, 1, 1]); }       // the other pixels keep their 16 bits
      return copy;
    }

    // Puts the changed pixels of a picture with half-transparent ones into a canvas and leaves all others as they are kept.  Writing the whole picture would multiply every
    // colour once more, and not every colour that a graphics card has divided comes back as it was.  So holes are cut where a pixel changes, and the new ones added there.
    function swap(kind, ctx, d, w, hits, space) {
      let left = w, right = 0;
      for (let i = 0; i < hits.length; i++) { const x = (hits[i] >> 2) % w; if (x < left) left = x; if (x > right) right = x; }
      const top = (hits[0] >> 2) / w | 0, wide = right - left + 1, high = ((hits[hits.length - 1] >> 2) / w | 0) - top + 1;
      const sheet = kind.make(wide, high), on = apply(kind.getContext, sheet, ['2d', { __proto__: null, colorSpace: space, willReadFrequently: true }]);
      for (const step of ['destination-out', 'lighter']) {
        const part = new ImageDataOf(wide, high, { __proto__: null, colorSpace: space }), to = apply(pixels, part, []);
        for (let i = 0; i < hits.length; i++) {
          const o = hits[i], p = o >> 2, t = (((p / w | 0) - top) * wide + p % w - left) * 4;
          if (step === 'lighter') for (let c = 0; c < 4; c++) to[t + c] = d[o + c]; else to[t + 3] = 255;
        }
        apply(kind.write, on, [part, 0, 0]);
        apply(kind.mix, ctx, [step]);
        apply(kind.draw, ctx, [sheet, left, top]);
      }
    }

    // The block that getImageData(x, y, w, h) returned, with the noise in it.
    function noisyBlock(kind, ctx, answer, args, slow) {
      const canvas = apply(kind.canvas, ctx, []), w = apply(dataWidth, answer, []), h = apply(dataHeight, answer, []), out = apply(pixels, answer, []);
      let x = args[0] | 0, y = args[1] | 0;                                // a negative size is legal: the block then lies on the other side of the point
      if ((args[2] | 0) < 0) x += args[2] | 0;
      if ((args[3] | 0) < 0) y += args[3] | 0;
      const set = settingsOf(kind, ctx), soft = keeps(set);
      const asStored = tag(out) === 'Uint8ClampedArray' && apply(dataSpace, answer, []) === (set.colorSpace || 'srgb');
      if (asStored && x === 0 && y === 0 && w === apply(kind.width, canvas, []) && h === apply(kind.height, canvas, [])) { alter(out, w, h, 0, 0, 0, 0, soft, slow); return; }
      // Part of a canvas: a few more pixels on every side are needed to decide at its edges.
      const wide = w + 2 * RIM, d = apply(pixels, apply(kind.read, ctx, [x - RIM, y - RIM, wide, h + 2 * RIM]), []), was = asStored ? null : [];
      const hits = alter(d, wide, h + 2 * RIM, x - RIM, y - RIM, RIM, 0, soft, slow, was);
      const full = tag(out) === 'Uint8ClampedArray' ? 1 : 255;             // numbers from 0 to 1 when the page asked for them
      for (let i = 0; i < hits.length; i++) {
        const o = hits[i], t = inner(o, wide, w);
        for (let c = 0; c < 4; c++) out[t + c] = asStored ? d[o + c] : out[t + c] + (d[o + c] - was[i * 4 + c]) / full;
      }
    }

    for (const kind of [page, off]) {
      if (!kind) continue;
      hook(kind.C, 'getContext', (original, self, args) => {
        const ctx = apply(original, self, args);
        if (ctx && !contextOf.has(self)) {
          let flat = true;
          try { apply(kind.canvas, ctx, []); } catch (e) { flat = false; }         // only a 2D context has this getter
          contextOf.set(self, flat ? ctx : null);
          if (flat) known.add(ctx);
        }
        return ctx;
      });
      for (const name of ['fillText', 'strokeText', 'fill', 'stroke']) {
        hook(kind.X, name, (original, self, args) => { const answer = apply(original, self, args); if (!levels.has(self)) levels.set(self, 1); return answer; });
      }
      hook(kind.X, 'drawImage', (original, self, args) => {
        const answer = apply(original, self, args);
        try { raise(self, sourceLevel(args[0])); } catch (e) { fail(e); }
        return answer;
      });
      hook(kind.X, 'getImageData', (original, self, args) => {
        for (let i = 0; i < 4 && i < args.length; i++) args[i] = plain(args[i]);
        const answer = apply(original, self, args);
        const level = levelOf(self);
        if (level) { try { noisyBlock(kind, self, answer, args, level === 2); } catch (e) { fail(e); } }
        return answer;
      });
      for (const name of ['toDataURL', 'toBlob', 'convertToBlob']) {
        hook(kind.C, name, (original, self, args) => {
          let copy = null;
          try { copy = noisyCopy(kind, self); } catch (e) {}                 // the browser's own function says what is wrong
          const answer = apply(original, copy || self, args);
          if (name === 'convertToBlob') apply(then, answer, [() => {}, scrub]);                // its errors come inside a promise
          return answer;
        });
      }
    }
    if (off) {
      hook(off.C, 'transferToImageBitmap', (original, self, args) => { const answer = apply(original, self, args); bitmaps.set(answer, canvasLevel(self)); return answer; });
    }
    let owner = G;                          // a window has createImageBitmap itself, a worker inherits it
    while (owner && !descriptor(owner, 'createImageBitmap')) owner = protoOf(owner);
    hook(owner, 'createImageBitmap', (original, self, args) => {
      const answer = apply(original, self, args), source = args[0];
      let level = bitmapLevel;
      try { level = sourceLevel(source); } catch (e) {}
      apply(then, answer, [bitmap => { bitmaps.set(bitmap, level); }, scrub]);              // runs before anything the page attaches to the promise
      return answer;
    });
  }
  // <<< shared with workers

  Object.assign(METHOD, {
    toDataURL: f => ({ toDataURL/*far*/(...args) { return f(this, args); } }).toDataURL,
    toBlob: f => ({ toBlob/*far*/(...args) { return f(this, args); } }).toBlob,
    getChannelData: f => ({ getChannelData/*far*/(...args) { return f(this, args); } }).getChannelData,
    copyFromChannel: f => ({ copyFromChannel/*far*/(...args) { return f(this, args); } }).copyFromChannel,
    copyToChannel: f => ({ copyToChannel/*far*/(...args) { return f(this, args); } }).copyToChannel,
    getVoices: f => ({ getVoices/*far*/(...args) { return f(this, args); } }).getVoices,                                        // for voices
    getFloatFrequencyData: f => ({ getFloatFrequencyData/*far*/(...args) { return f(this, args); } }).getFloatFrequencyData,
    getHighEntropyValues: f => ({ getHighEntropyValues/*far*/(...args) { return f(this, args); } }).getHighEntropyValues,       // without DevTools
    toJSON: f => ({ toJSON/*far*/(...args) { return f(this, args); } }).toJSON,                                                 // without DevTools
    resolvedOptions: f => ({ resolvedOptions/*far*/(...args) { return f(this, args); } }).resolvedOptions,                      // without DevTools
    getTimezoneOffset: f => ({ getTimezoneOffset/*far*/(...args) { return f(this, args); } }).getTimezoneOffset,                // without DevTools
    createObjectURL: f => ({ createObjectURL/*far*/(...args) { return f(this, args); } }).createObjectURL                       // without DevTools
  });
  Object.assign(GETTER, {
    width: f => getterIn({ get width/*far*/() { return f(this); } }, 'width'),
    height: f => getterIn({ get height/*far*/() { return f(this); } }, 'height'),
    availWidth: f => getterIn({ get availWidth/*far*/() { return f(this); } }, 'availWidth'),
    availHeight: f => getterIn({ get availHeight/*far*/() { return f(this); } }, 'availHeight'),
    availLeft: f => getterIn({ get availLeft/*far*/() { return f(this); } }, 'availLeft'),
    availTop: f => getterIn({ get availTop/*far*/() { return f(this); } }, 'availTop'),
    colorDepth: f => getterIn({ get colorDepth/*far*/() { return f(this); } }, 'colorDepth'),
    pixelDepth: f => getterIn({ get pixelDepth/*far*/() { return f(this); } }, 'pixelDepth'),
    type: f => getterIn({ get type/*far*/() { return f(this); } }, 'type'),
    angle: f => getterIn({ get angle/*far*/() { return f(this); } }, 'angle'),
    level: f => getterIn({ get level/*far*/() { return f(this); } }, 'level'),
    charging: f => getterIn({ get charging/*far*/() { return f(this); } }, 'charging'),
    chargingTime: f => getterIn({ get chargingTime/*far*/() { return f(this); } }, 'chargingTime'),
    dischargingTime: f => getterIn({ get dischargingTime/*far*/() { return f(this); } }, 'dischargingTime'),
    contentWindow: f => getterIn({ get contentWindow/*far*/() { return f(this); } }, 'contentWindow'),
    contentDocument: f => getterIn({ get contentDocument/*far*/() { return f(this); } }, 'contentDocument'),
    default: f => getterIn({ get default/*far*/() { return f(this); } }, 'default'),                            // for voices
    brands: f => getterIn({ get brands/*far*/() { return f(this); } }, 'brands'),                               // without DevTools
    mobile: f => getterIn({ get mobile/*far*/() { return f(this); } }, 'mobile')                                // without DevTools
  });

  // A number that belongs to this profile and this purpose.
  function seedHash(purpose) {
    const text = (cfg.seedKey || cfg.profileId || 'default') + '_' + purpose;
    let h = 0;
    for (let i = 0; i < text.length; i++) h = ((h << 5) - h + text.charCodeAt(i)) | 0;
    return Math.abs(h);
  }

  const same = (a, b) => {
    if (!Array.isArray(b)) return a === b;
    if (!Array.isArray(a) || a.length !== b.length) return false;
    for (let i = 0; i < b.length; i++) if (a[i] !== b[i]) return false;
    return true;
  };

  function coverNavigator(W) {
    const P = W.Navigator.prototype, languages = cfg.languages && cfg.languages.length ? Object.freeze(cfg.languages.slice()) : undefined;
    const claim = {
      platform: 'Win32',                                      // GhostCore is Windows only: no profile claims anything else
      hardwareConcurrency: cfg.cpuCores,                      // stealth_engine.py has turned both numbers into what a browser on this PC may report
      deviceMemory: cfg.memoryGb,
      userAgent: cfg.userAgent || undefined,
      appVersion: cfg.userAgent ? cfg.userAgent.replace(/^Mozilla\//, '') : undefined,
      vendor: 'Google Inc.',
      languages,
      language: languages && languages[0]
    };
    for (const key in claim) if (claim[key] !== undefined && !same(W.navigator[key], claim[key])) fixedGetter(P, key, claim[key]);
  }

  // navigator.userAgentData.  The brand list is made once, in Python, with Chromium's own algorithm (client_hints.py).  DevTools installs it natively; this
  // stands in when it did not, with the same list.
  function coverClientHints(W) {
    const P = W.NavigatorUAData && W.NavigatorUAData.prototype, now = P && W.navigator.userAgentData;
    if (!now || !cfg.uaBrands || !cfg.uaBrands.length) return;
    const text = list => list.map(b => b.brand + '/' + b.version).join();
    if (now.platform === 'Windows' && now.mobile === false && text(now.brands) === text(cfg.uaBrands)) return;
    const copy = list => list.map(b => ({ brand: b.brand, version: b.version }));
    const brands = Object.freeze(copy(cfg.uaBrands).map(Object.freeze));
    const answers = { architecture: 'x86', bitness: '64', brands, fullVersionList: copy(cfg.uaFullVersionList || []), mobile: false, model: '', platform: 'Windows',
      platformVersion: cfg.uaPlatformVersion || '10.0.0', uaFullVersion: cfg.chromeFullVersion || cfg.chromeMajorVersion + '.0.0.0', wow64: false };
    const put = given => { for (const key in given) if (key in answers) given[key] = answers[key]; return given; };
    fixedGetter(P, 'brands', brands);
    fixedGetter(P, 'mobile', false);
    fixedGetter(P, 'platform', 'Windows');
    hook(P, 'getHighEntropyValues', (original, self, args) => apply(then, apply(original, self, args), [put]));
    hook(P, 'toJSON', (original, self, args) => put(apply(original, self, args)));
  }

  function coverScreen(W) {
    const w = cfg.width, h = cfg.height;
    if (!w || !h) return;
    const P = W.Screen.prototype;
    const claim = { width: w, height: h, availWidth: w - (cfg.availInsetW || 0), availHeight: h - (cfg.availInsetH === undefined ? 48 : cfg.availInsetH),
      colorDepth: 24, pixelDepth: 24, availLeft: 0, availTop: 0 };
    for (const key in claim) fixedGetter(P, key, claim[key]);
    const O = W.ScreenOrientation && W.ScreenOrientation.prototype, way = w >= h ? 'landscape-primary' : 'portrait-primary';
    if (O && W.screen.orientation.type !== way) { fixedGetter(O, 'type', way); fixedGetter(O, 'angle', 0); }
  }

  // Audio.  Two machines calculate a sound differently in the last digits.  A few samples get their last bits from the profile, chosen by position: reading the same
  // sound twice, through either function, in any frame, gives the same samples.  Silence stays exact (no machine makes noise there), and so do samples the page wrote.
  function coverAudio(W) {
    const P = W.AudioBuffer && W.AudioBuffer.prototype;
    if (!P || !cfg.audioNoise) return;
    const read = descriptor(P, 'getChannelData').value;
    const step = 20, phase = seedHash('audio') % step, salt = seedHash('audiobits') ^ (cfg.canvasSalt | 0), BITS = 0xFF;
    const exact = weakMap();                                   // AudioBuffer -> channels that hold the page's own samples
    const mark = (buffer, channel) => { if (!exact.has(buffer)) exact.set(buffer, { __proto__: null }); exact.get(buffer)[channel] = true; };
    const settle = (buffer, channel) => {
      const own = exact.get(buffer);
      if (own && own[channel]) return;
      const d = apply(read, buffer, [channel]);
      let i = 0;
      while (i < d.length && Math.abs(d[i]) <= 1e-6) i++;
      if (i === d.length) { mark(buffer, channel); return; }       // empty: a buffer the page has just made and is going to fill
      const bits = new Int32Array(d.buffer, d.byteOffset, d.length);
      for (i = phase; i < bits.length; i += step) {
        if (d[i] === 0) continue;
        let p = imul(i ^ salt, 0x9E3779B1); p ^= p >>> 15; p = imul(p, 0x85EBCA6B); p ^= p >>> 13;
        bits[i] = (bits[i] & ~BITS) | (p & BITS);
      }
    };
    for (const [name, at] of [['getChannelData', 0], ['copyFromChannel', 1]]) {
      hook(P, name, (original, self, args) => {
        if (args.length > at) { args[at] = plain(args[at]); try { settle(self, args[at] >>> 0); } catch (e) {} }
        return apply(original, self, args);
      });
    }
    hook(P, 'copyToChannel', (original, self, args) => {
      if (args.length > 1) args[1] = plain(args[1]);
      const answer = apply(original, self, args);
      try { mark(self, args[1] >>> 0); } catch (e) {}
      return answer;
    });
    hook(W.AnalyserNode && W.AnalyserNode.prototype, 'getFloatFrequencyData', (original, self, args) => {
      const answer = apply(original, self, args), a = args[0];
      for (let i = phase; i < a.length; i += 50) a[i] += cfg.audioNoise * 1000;                // decibels; silence is -Infinity and stays that
      return answer;
    });
  }

  // Battery.  The browser's own object, events and errors; only the four values change.
  //   a claim of the desktop class: what Chrome on Windows says on a PC without a battery (1, charging, 0, Infinity)
  //   a laptop: one steady state per profile - plugged in and full, plugged in and charging (Windows gives no time for that), or on battery with a time that fits
  function coverBattery(W) {
    const P = W.BatteryManager && W.BatteryManager.prototype;
    if (!P) return;
    let state = { level: 1, charging: true, chargingTime: 0, dischargingTime: Infinity };
    const roll = seedHash('batstate') % 100;
    if (cfg.machineClass === 'laptop' && roll >= 35) {
      const level = (seedHash('bat') % 85 + 12) / 100;                                    // 12 - 96 %, whole percents as Windows reports them
      const hours = (3.5 + seedHash('bathours') % 56 / 10) * (0.92 + seedHash('batdrain') % 17 / 100);
      state = { level, charging: roll < 55, chargingTime: Infinity, dischargingTime: roll < 55 ? Infinity : Math.round(level * hours * 3600) };
    }
    for (const key in state) fixedGetter(P, key, state[key]);
  }

  // Time zone and locale: only when DevTools did not set them.
  function coverTime(W) {
    const wantZone = (cfg.timezone || '').trim(), wantLocale = (cfg.locale || '').trim();
    const now = new W.Intl.DateTimeFormat().resolvedOptions(), zone = now.timeZone, locale = now.locale;
    const old = { 'Asia/Calcutta': 'Asia/Kolkata', 'Asia/Katmandu': 'Asia/Kathmandu', 'Asia/Saigon': 'Asia/Ho_Chi_Minh', 'US/Eastern': 'America/New_York',
      'US/Central': 'America/Chicago', 'US/Mountain': 'America/Denver', 'US/Pacific': 'America/Los_Angeles' };
    const zoneIsRight = !wantZone || (old[zone] || zone) === (old[wantZone] || wantZone), localeIsRight = !wantLocale || locale === wantLocale;
    if (!zoneIsRight || !localeIsRight) {
      for (const name of ['DateTimeFormat', 'NumberFormat', 'Collator', 'PluralRules', 'RelativeTimeFormat', 'ListFormat', 'Segmenter', 'DisplayNames']) {
        hook(W.Intl[name] && W.Intl[name].prototype, 'resolvedOptions', (original, self, args) => {
          const answer = apply(original, self, args);
          if (!localeIsRight && answer.locale === locale) answer.locale = wantLocale;     // what the page asked for by name is reported as asked
          if (!zoneIsRight && name === 'DateTimeFormat' && answer.timeZone === zone) answer.timeZone = wantZone;
          return answer;
        });
      }
    }
    if (!zoneIsRight) {
      const inZone = new W.Intl.DateTimeFormat('en-US', { timeZone: wantZone, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric' });
      const timeOf = W.Date.prototype.getTime;
      hook(W.Date.prototype, 'getTimezoneOffset', (original, self, args) => {
        const answer = apply(original, self, args), ms = apply(timeOf, self, []);
        if (isNaN(ms)) return answer;
        const whole = Math.floor(ms / 1000) * 1000, part = {};
        for (const p of inZone.formatToParts(whole)) part[p.type] = +p.value;
        const minutes = Math.round((whole - Date.UTC(part.year, part.month - 1, part.day, part.hour % 24, part.minute, part.second)) / 60000);
        return isNaN(minutes) ? answer : minutes;
      });
    }
  }

  // WebRTC mode "Disabled": the names are taken away, as in a browser that was built without it (workers lose theirs in the worker script).  The other modes are
  // the browser's own setting (profile_rules.webrtc_policy) and need nothing here.
  function coverWebRtc(W) {
    if (cfg.webrtc !== 'Disabled') return;
    for (const name of Object.getOwnPropertyNames(W)) if (/^(webkitRTC|RTC)/.test(name)) { try { delete W[name]; } catch (e) {} }
  }

  // WebGPU names the same GPU as WebGL.  Chrome leaves device and description empty, so they stay as they are.
  function coverWebGpu(W) {
    const P = W.GPUAdapterInfo && W.GPUAdapterInfo.prototype;
    if (!P || !cfg.webgpuVendor) return;
    fixedGetter(P, 'vendor', cfg.webgpuVendor);
    fixedGetter(P, 'architecture', cfg.webgpuArch || '');
  }

  // The voices for reading aloud, only in a profile whose language does not fit the voices of this PC: cfg.voices names the Windows voices a page may see (voices.py).  Those
  // are real voices as well, offered by GhostCore's extension; here this PC's own are left out and the others stand in Windows' order.  The default voice is the first one, as
  // in every Chrome.  The list a page gets is the browser's own array, and what is in it are the browser's own objects.
  function coverVoices(W) {
    const names = cfg.voices, V = W.SpeechSynthesisVoice && W.SpeechSynthesisVoice.prototype;
    if (!names || !names.length || !V || !W.SpeechSynthesis) return;
    const nameOf = descriptor(V, 'name').get, isLocal = descriptor(V, 'localService').get;
    hook(W.SpeechSynthesis.prototype, 'getVoices', (original, self, args) => {
      const list = apply(original, self, args), local = { __proto__: null }, network = { __proto__: null };
      let count = 0, n = 0;
      for (let i = 0; i < list.length; i++) {
        if (!apply(isLocal, list[i], [])) { network[count++] = list[i]; continue; }
        const name = apply(nameOf, list[i], []);
        if (!local[name]) local[name] = list[i];
      }
      for (let i = 0; i < names.length; i++) if (local[names[i]]) list[n++] = local[names[i]];
      for (let i = 0; i < count; i++) list[n++] = network[i];
      list.length = n;
      return list;
    });
    hookGetter(V, 'default', (value, self) => apply(nameOf, self, []) === names[0]);
  }

  // Without DevTools nothing reaches a worker from outside; one that is made from a Blob gets the worker script in front of its own code.
  function coverBlobWorkers(W) {
    if (cfg.cdpWorkers || !cfg.workerShim) return;
    const BlobOf = W.Blob, shim = cfg.workerShim.split('/*far*/').join(' '.repeat(65536));
    hook(W.URL, 'createObjectURL', (original, self, args) => {
      const given = args[0];
      if (given instanceof BlobOf && /^(application|text)\/javascript$/.test(given.type)) args[0] = new BlobOf([shim, '\n', given], { type: given.type });
      return apply(original, self, args);
    });
  }

  // Frames that cannot run this script themselves.  The browser puts it into every frame except into one of the page's own origin whose sandbox forbids scripts
  // (<iframe sandbox="allow-same-origin">).  A page can still reach into such a frame and draw there - BrowserLeaks' canvas test does - so the page's copy covers
  // the frame as soon as the page touches it.  Nothing is evaluated in the frame: pages with a strict policy forbid that, and the frame then showed this PC.
  const covered = weakSet();                                    // one entry per realm: a frame that navigates gets a new one
  function coverFrames(W) {
    const P = W.HTMLIFrameElement.prototype, windowOf = descriptor(P, 'contentWindow').get;
    const adopt = frame => {
      try {
        if (!frame.hasAttribute('sandbox') || frame.sandbox.contains('allow-scripts')) return;
        const inside = apply(windowOf, frame, []), key = inside && inside.Function && inside.Function.prototype;
        if (key && !covered.has(key)) cover(inside);
      } catch (e) {}                                                   // another site's frame
    };
    const hookFrameGetter = name => hookGetter(P, name, (value, frame) => { adopt(frame); return value; });
    hookFrameGetter('contentWindow');
    hookFrameGetter('contentDocument');
    // a frame that navigates: before the page's own load handler can use it
    W.addEventListener('load', event => { try { if (event.target.nodeName === 'IFRAME') adopt(event.target); } catch (e) {} }, true);
    // a frame that is added: window.frames[i] reaches it without the two getters
    new W.MutationObserver(list => {
      try {
        for (const change of list) for (const node of change.addedNodes) {
          if (node.nodeName === 'IFRAME') adopt(node);
          else if (node.querySelectorAll) for (const frame of node.querySelectorAll('iframe[sandbox]')) adopt(frame);
        }
      } catch (e) { fail(e); }
    }).observe(W.document, { childList: true, subtree: true });
  }

  function cover(W) {
    const before = realm;
    realm = W;
    covered.add(W.Function.prototype);
    const noise = cfg.canvasSalt === undefined ? null : { stride: cfg.canvasStride, salt: cfg.canvasSalt, phase: cfg.canvasPhase };
    const gpu = cfg.webglVendor && cfg.webglRenderer ? { vendor: cfg.webglVendor, renderer: cfg.webglRenderer } : null;
    for (const part of [coverNavigator, coverClientHints, coverScreen, w => coverGraphics(w, noise, gpu, 1), coverAudio, coverBattery, coverTime,
      coverWebRtc, coverWebGpu, coverVoices, coverBlobWorkers, coverFrames]) {
      try { part(W); } catch (e) { fail(e); }                          // one part that does not fit this browser must not take the others with it
    }
    realm = before;
  }
  cover(window);
})();

// Not done any more, each because a page could tell or was harmed (wave 4):
//   * navigator.connection, the keyboard layout and the media devices were made up.  The browser's own answers agree with its workers and with themselves.
//   * document.hidden / visibilityState / hasFocus always said "visible".  Pages in the background now pause as they do in Chrome.
//   * performance.getEntries hid every address with config.js or inject.js in it, also the site's own files.  This script is not in that list anyway.
//   * innerWidth and three others were replaced in frames of width 0 by functions that called themselves without end.
//   * The bytes of an AnalyserNode and the coordinates of isPointInPath were shifted: silence was not silent, and both can be compared with another source.
//   * A canvas was left alone when it was called "captcha" or when any picture was drawn on it: copying a canvas once showed the PC's own picture.
//   * maxTouchPoints, the plugin list and window.chrome are the engine's own; the stand-ins for engines without them are gone.
//   * Function.prototype.toString was replaced to print "[native code]" for the functions made here.  The browser now does that by itself (see METHOD).
