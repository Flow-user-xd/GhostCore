// GhostCore per-profile service worker.  Three jobs: it answers the login question of GhostCore's own proxy bridge, it turns words typed into the address bar into
// a search, and it speaks for the voices the profile shows besides those of this PC.  It reads no page and changes no request: User-Agent, client hints and Accept-Language are written by the browser itself, from
// one profile spec (cdp_supervisor.py).
for (const file of ['config.js', 'proxy_auth.js']) {
  try { importScripts(file); } catch (e) { console.warn('[GhostCore] ' + file + ' was not loaded:', e); }
}
const cfg = self.__GHOST_CONFIG || {};

// ---- The bridge's password -------------------------------------------------------------------------------------------------------------------------------
// The bridge on 127.0.0.1 refuses connections that do not present a password made for this launch, so that other programs on this PC cannot use the proxy
// account.  The browser asks for it here.  proxy_auth.js is written at launch and read only by this file; the answer goes to the bridge's own host and port only.
const bridge = self.__GHOST_PROXY_AUTH || null;
if (bridge) {
  const answered = new Set();
  chrome.webRequest.onAuthRequired.addListener((details, callback) => {
    const from = details.challenger || {};
    if (!details.isProxy || from.host !== bridge.host || Number(from.port) !== Number(bridge.port)) { callback({}); return; }
    if (answered.has(details.requestId)) { callback({ cancel: true }); return; }          // refused once: stop instead of asking for ever
    if (answered.size > 500) answered.clear();
    answered.add(details.requestId);
    callback({ authCredentials: { username: bridge.username, password: bridge.password } });
  }, { urls: ['<all_urls>'] }, ['asyncBlocking']);

  // Tell the bridge that this listener is there.  Until it hears that, it holds its question back (a few seconds at most), so that the first page of the profile
  // does not open with a sign-in box.  127.0.0.1 never goes through a proxy.
  const report = attempt => {
    fetch(`http://${bridge.host}:${bridge.port}/ghostcore-ready`, { headers: { 'X-GhostCore-Token': bridge.password }, cache: 'no-store' })
      .catch(() => { if (attempt < 40) setTimeout(() => report(attempt + 1), 250); });
  };
  report(0);
}

// ---- Words in the address bar --------------------------------------------------------------------------------------------------------------------------------
// The portable engine comes without a search engine: it turns typed words into the address http://words/.  GhostCore writes one into its settings, which the
// browser takes over from the second start on; this covers the first.  A site is never touched: every name with a dot may be one, whatever its ending, except for
// endings no domain has (node.js, report.pdf).  Nothing is searched that failed to open: a mistyped address can hold private things.
const NOT_A_DOMAIN = new Set(['js', 'ts', 'jsx', 'tsx', 'css', 'html', 'htm', 'php', 'asp', 'aspx', 'jsp', 'json', 'xml', 'yml', 'yaml', 'csv', 'sql', 'txt', 'log', 'ini', 'cfg',
  'exe', 'dll', 'msi', 'bat', 'cmd', 'jar', 'apk', 'iso', 'rar', 'pdf', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'jpg', 'jpeg', 'png', 'gif', 'bmp', 'svg', 'webp', 'mkv', 'avi', 'cpp', 'vb']);

// "xn--hllo-bpa" without its "xn--" -> "héllo" (RFC 3492): the browser writes words in other scripts this way.
function fromPunycode(text) {
  const cut = text.lastIndexOf('-'), out = Array.from(text.slice(0, Math.max(cut, 0)), c => c.codePointAt(0));
  let code = 128, i = 0, bias = 72, at = cut > 0 ? cut + 1 : 0;
  while (at < text.length) {
    const start = i;
    for (let weight = 1, k = 36; ; k += 36) {
      const c = text.charCodeAt(at++), digit = c >= 97 && c <= 122 ? c - 97 : c >= 48 && c <= 57 ? c - 22 : -1;
      if (digit < 0) throw new Error('not punycode');
      i += digit * weight;
      const t = k <= bias ? 1 : k >= bias + 26 ? 26 : k - bias;
      if (digit < t) break;
      weight *= 36 - t;
    }
    const size = out.length + 1;
    let delta = start === 0 ? Math.floor(i / 700) : (i - start) >> 1, k = 0;
    delta += Math.floor(delta / size);
    for (; delta > 455; k += 36) delta = Math.floor(delta / 35);
    bias = k + Math.floor(36 * delta / (delta + 38));
    code += Math.floor(i / size);
    i %= size;
    out.splice(i++, 0, code);
  }
  return String.fromCodePoint(...out);
}

// The words, when an address can only be words, else ''.
function typedWords(address) {
  const m = /^http:\/\/([^\/?#]+)([^?#]*)$/i.exec(address);
  if (!m || /[@:\[]/.test(m[1])) return '';                                            // a user name, a port, an IPv6 address
  const host = m[1], path = m[2], labels = host.split('.');
  if (/^[a-z0-9._-]+$/i.test(host)) {                                                  // it could be a name
    if (path !== '/' && path !== '') return '';
    if (host.toLowerCase() === 'localhost') return '';
    if (labels.length > 1 && !NOT_A_DOMAIN.has(labels[labels.length - 1].toLowerCase())) return '';
  }
  const text = labels.map(l => { if (!/^xn--/i.test(l)) return l; try { return fromPunycode(l.slice(4).toLowerCase()); } catch (e) { return l; } }).join('.') + path.replace(/\/$/, '');
  try { return decodeURIComponent(text).trim(); } catch (e) { return text.trim(); }
}

chrome.webNavigation.onBeforeNavigate.addListener(details => {
  if (details.frameId !== 0 || details.documentLifecycle === 'prerender') return;       // only what a tab itself opens
  const words = typedWords(details.url), search = cfg.searchUrl || 'https://www.google.com/search?q={searchTerms}';
  if (words) chrome.tabs.update(details.tabId, { url: search.split('{searchTerms}').join(encodeURIComponent(words)) }).catch(() => {});     // the tab may be gone
}, { url: [{ schemes: ['http'] }] });

// ---- Reading aloud -------------------------------------------------------------------------------------------------------------------------------------------
// The manifest offers voices this PC does not have ("tts_engine", see voices.py): Chrome's 19 network voices, and the Windows voices of the profile's language.  When a page
// uses one of them, a voice of this PC reads the text.  Nothing is sent to Google.
// The browser speaks one text at a time, and ours would have to wait for the page's.  So the page's text ends first, and is then heard.  A text without volume is not
// spoken: it only takes the time it would take.
if (chrome.ttsEngine && chrome.tts) {
  let quiet = null, heard = null;                                                      // a text without volume: { timer, left, since, end }; one that is heard right now: { tab }
  const count = q => { q.since = Date.now(); q.timer = setTimeout(() => { quiet = null; q.end(); }, q.left); };
  const drop = () => { if (quiet) clearTimeout(quiet.timer); quiet = null; };
  const language = v => String(v || '').toLowerCase(), base = v => language(v).split(/[-_]/)[0];

  chrome.ttsEngine.onSpeak.addListener((text, options, send) => {
    const end = () => send({ type: 'end', charIndex: text.length });
    drop();
    send({ type: 'start', charIndex: 0 });
    chrome.tts.getVoices(all => {
      const own = (all || []).filter(v => !v.extensionId);
      const voice = own.find(v => language(v.lang) === language(options.lang)) || own.find(v => base(v.lang) === base(options.lang)) || own[0];
      if (!text.trim() || options.volume === 0 || !voice) {
        quiet = { end, left: Math.min(25000, 200 + text.length * 65 / (options.rate || 1)) };
        count(quiet);
        return;
      }
      end();
      const reading = heard = { tab: null };
      chrome.tabs.query({ active: true, lastFocusedWindow: true }, tabs => { if (tabs && tabs[0]) reading.tab = tabs[0].id; });
      const number = (v, usual) => (typeof v === 'number' ? v : usual);
      chrome.tts.speak(text, { voiceName: voice.voiceName, rate: number(options.rate, 1), pitch: number(options.pitch, 1), volume: number(options.volume, 1), enqueue: true,
        onEvent: e => { if (heard === reading && ['end', 'interrupted', 'cancelled', 'error'].includes(e.type)) heard = null; } }, () => void chrome.runtime.lastError);
    });
  });
  chrome.ttsEngine.onStop.addListener(drop);
  // (both or none: with one of the two the browser looks for a page of the extension that would write a warning, and there is none)
  chrome.ttsEngine.onPause.addListener(() => { if (quiet) { clearTimeout(quiet.timer); quiet.left = Math.max(0, quiet.left - (Date.now() - quiet.since)); } });
  chrome.ttsEngine.onResume.addListener(() => { if (quiet) { clearTimeout(quiet.timer); count(quiet); } });
  // The supervisor holds the first page until the browser lists our voices (cdp_supervisor.py).  Without a network it leaves the network voices out.
  const look = left => chrome.tts.getVoices(all => {
    if (!left || !navigator.onLine || (all || []).some(v => v.extensionId === chrome.runtime.id)) self.voicesAreThere = true; else setTimeout(look, 10, left - 1);
  });
  look(300);
  // The browser silences a page that is closed or left.  It does not know that this text belonged to one.
  const left = tab => { if (heard && heard.tab === tab) { heard = null; chrome.tts.stop(); } };
  chrome.tabs.onRemoved.addListener(tab => left(tab));
  chrome.webNavigation.onCommitted.addListener(details => { if (details.frameId === 0) left(details.tabId); });
}
