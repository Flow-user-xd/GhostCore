// One row of a list from another program -> what a profile needs of it.  The server reads the file (import_table.py) and guesses what each column is; the person can correct that.
//
//   rowOf({ name: 'Shop 1', proxyType: 'socks5', proxy: '203.0.113.5:1080:user:password', cookies: '...' })
//     -> { name, group, notes, url, proxy: null (none) or { type, ip, port, username, password, rotateUrl }, cookies: '' or text for the import, problem: '' or a sentence }
//
// Used by the dashboard (window.GCImport) and by the tests (node: require).
(function (root) {
  'use strict';
  const GCProxy = typeof module !== 'undefined' && module.exports ? require('./proxyLine.js') : root.GCProxy;
  const NONE = ['', 'none', 'no', 'noproxy', 'no proxy', 'direct', 'local', 'without', 'without proxy', 'system'];
  const TYPES = { http: 'HTTP', https: 'HTTPS', socks: 'SOCKS5', socks5: 'SOCKS5', socks5h: 'SOCKS5', socks4: 'SOCKS4', socks4a: 'SOCKS4', brightdata: 'HTTP', brightdatahttps: 'HTTPS', brightdatasocks5: 'SOCKS5', luminatihttp: 'HTTP', luminatihttps: 'HTTPS', luminatisocks5: 'SOCKS5' };
  const clean = v => String(v === undefined || v === null ? '' : v).replace(/^\uFEFF/, '').trim();
  const short = t => (t.length > 60 ? t.slice(0, 57) + '...' : t);
  const web = t => { const u = clean(t); return /^https?:\/\/[^\s/]+/i.test(u) ? u : /^[a-z0-9-]+(\.[a-z0-9-]+)+(\/\S*)?$/i.test(u) ? 'https://' + u : ''; };

  // The proxy of a row: { proxy } (null: none), or { problem }
  function proxyOf(row) {
    let type = clean(row.proxyType).toLowerCase(), text = clean(row.proxy), rotateUrl = clean(row.rotateUrl);
    const one = { host: clean(row.proxyHost), port: clean(row.proxyPort), user: clean(row.proxyUser), password: clean(row.proxyPassword) };
    if (text[0] === '{') {                                   // a whole object in one column
      try {
        const o = JSON.parse(text), pick = (...names) => clean(names.map(n => o[n]).find(v => v !== undefined && v !== null && v !== ''));
        type = pick('mode', 'type', 'protocol', 'proxy_type', 'proxyType').toLowerCase() || type;
        Object.assign(one, { host: pick('host', 'ip', 'server', 'proxy_host'), port: pick('port', 'proxy_port'), user: pick('username', 'user', 'login', 'proxy_user'), password: pick('password', 'pass', 'proxy_password') });
        rotateUrl = rotateUrl || pick('changeIpUrl', 'change_ip_url', 'rotateUrl', 'refreshUrl');
        text = '';
      } catch (e) { return { problem: 'its proxy cannot be read' }; }
    }
    text = text.replace(/\s*\{[^{}]*\}\s*$/, '');            // AdsPower: a remark in braces, and before it the link for a new address in brackets
    const link = /\s*\[(https?:\/\/[^\]]+)\]\s*$/i.exec(text);
    if (link) { rotateUrl = rotateUrl || link[1]; text = text.slice(0, link.index); }
    if (NONE.includes(text.toLowerCase())) text = '';
    if (!text && !one.host && NONE.includes(type)) return { proxy: null };
    if (['noproxy', 'none', 'direct'].includes(type)) return { proxy: null };
    if (type && !TYPES[type] && !NONE.includes(type)) return { problem: `GhostCore knows no proxies of the type "${short(type)}"` };
    if (!text && !one.host) return { problem: `it says "${type}", but no address of a proxy` };
    const v6 = (one.host.match(/:/g) || []).length > 1 && one.host[0] !== '[', whole = /^[^:]+:\d+$|\]:\d+$/.test(one.host);                  // (some write "address:port" into the address)
    let px = GCProxy.parse(text || (whole ? one.host : `${v6 ? `[${one.host}]` : one.host}:${one.port}`));
    if (!px) return { problem: `"${short(text || `${one.host}:${one.port}`)}" is no proxy` };
    px = { type: TYPES[type] || px.type, ip: px.ip, port: px.port, username: px.username || one.user, password: px.password || one.password };
    if (/^https?:\/\/\S+$/i.test(rotateUrl)) px.rotateUrl = rotateUrl;
    return { proxy: px };
  }

  // "a=1; b=2" says nothing about the website: that comes from another column
  function cookiesOf(row, site) {
    const text = clean(row.cookies);
    if (!text || text === '[]' || text === '{}') return '';
    if (text[0] === '[' || text[0] === '{' || text.includes('\t')) return text;
    const pairs = text.split(/;\s*/).map(p => /^([^=\s]+)=(.*)$/.exec(p.trim())).filter(Boolean);
    return pairs.length && site ? JSON.stringify(pairs.map(p => ({ name: p[1], value: p[2], domain: site.startsWith('www.') ? site.slice(3) : '.' + site, path: '/', secure: true }))) : text;
  }

  function rowOf(row) {
    const pages = clean(row.startUrl).split(/[\n,|]\s*(?=\S)/).map(web).filter(Boolean), site = web(row.site), url = pages[0] || site;
    const where = (/^https?:\/\/([^/:?#]+)/i.exec(site || url) || [])[1] || '', found = proxyOf(row);
    return { name: clean(row.name).replace(/\s+/g, ' ').slice(0, 120), group: clean(row.group).replace(/\s+/g, ' ').slice(0, 60), notes: clean(row.notes).slice(0, 4000), url, proxy: found.proxy || null,
      cookies: cookiesOf(row, where.toLowerCase()), problem: found.problem || '' };
  }

  const api = { rowOf };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.GCImport = api;
})(typeof window !== 'undefined' ? window : this);
