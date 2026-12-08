self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(clients.claim()));
function id() { const n = self.navigator, r = {}; const T = f => { try { return f(); } catch (e) { return 'ERR:' + e.message; } };
  r.ua = n.userAgent; r.platform = n.platform; r.cores = n.hardwareConcurrency; r.mem = n.deviceMemory; r.webdriver = n.webdriver; r.lang = n.language; r.langs = Array.from(n.languages);
  r.tz = Intl.DateTimeFormat().resolvedOptions().timeZone; r.locale = Intl.DateTimeFormat().resolvedOptions().locale; r.off = new Date(2026, 6, 1, 12).getTimezoneOffset();
  r.scope = Object.prototype.toString.call(self); r.uadBrands = T(() => n.userAgentData && n.userAgentData.brands.map(b => b.brand + '/' + b.version).join(', ')); r.ownNavKeys = Object.getOwnPropertyNames(n).join(',');
  return r; }
self.addEventListener('message', async e => {
  if (e.data === 'go') e.source.postMessage(id());
  else if (e.data === 'fetch') { try { e.source.postMessage(await (await fetch('/echo?sw=1')).json()); } catch (x) { e.source.postMessage('ERR'); } }
});
