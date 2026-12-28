// GhostCore per-profile service worker.  Two jobs: it answers the login question of GhostCore's own proxy bridge, and it turns words typed into the
// address bar into a search.  It reads no page and changes no request: User-Agent, client hints and Accept-Language are written by the browser itself, from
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
