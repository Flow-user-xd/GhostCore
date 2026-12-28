// Reads one line with a proxy in it, however its seller writes it, and writes proxies in one format that keeps everything.
//
//   ip:port                      ip:port:user:password        user:password:ip:port
//   user:password@ip:port        ip:port@user:password        socks5://user:password@ip:port      [2001:db8::1]:1080:user:password
//   the same with spaces, tabs, | or ; between the parts
//
// Used by the dashboard (window.GCProxy) and by the tests (node: require).
(function (root) {
  'use strict';
  const TYPES = { http: 'HTTP', https: 'HTTPS', socks: 'SOCKS5', socks5: 'SOCKS5', socks5h: 'SOCKS5', socks4: 'SOCKS4', socks4a: 'SOCKS4' };
  const HTTP_PORTS = [80, 3128, 8000, 8080, 8081, 8085, 8090, 8443, 8888];

  const isPort = t => /^\d{1,5}$/.test(t || '') && Number(t) >= 1 && Number(t) <= 65535;
  const isName = t => /^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9_-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9_-]*[A-Za-z0-9])?)*$/.test(t || '');
  const isV6 = t => /^[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*$/.test(t || '');
  const isAddress = t => isName(t) && (t.includes('.') || t.toLowerCase() === 'localhost');       // "bob" could be a name in the network, "bob.example" looks like one
  const decode = t => { try { return decodeURIComponent(t); } catch (e) { return t; } };

  // "host:port" (and nothing else) -> [host, port] or null
  function hostPort(text) {
    const t = text.trim().replace(/\/.*$/, '');
    const v6 = /^\[([^\]]+)\]:(\d+)$/.exec(t);
    if (v6) return isV6(v6[1]) && isPort(v6[2]) ? [v6[1], v6[2]] : null;
    const at = t.split(':');
    return at.length === 2 && isName(at[0]) && isPort(at[1]) ? at : null;
  }
  // "user:password": the first colon separates, a password may hold more of them
  function login(text) {
    const at = text.indexOf(':');
    return at < 0 ? [text, ''] : [text.slice(0, at), text.slice(at + 1)];
  }
  // the parts of a line without @ -> [host, port, user, password] or null
  function fromParts(parts, glue) {
    const p = parts.map(x => x.trim()), n = p.length;
    if (n < 2) return null;
    const front = (isName(p[0]) || isV6(p[0])) && isPort(p[1]) ? [p[0], p[1], p[2] || '', p.slice(3).join(glue)] : null;
    const back = n >= 3 && (isName(p[n - 2]) || isV6(p[n - 2])) && isPort(p[n - 1]) ? [p[n - 2], p[n - 1], p[0], p.slice(1, n - 2).join(glue)] : null;
    if (front && back) return !isAddress(p[0]) && isAddress(p[n - 2]) ? back : front;
    return front || back;
  }

  function parse(raw) {
    let line = String(raw === undefined || raw === null ? '' : raw).replace(/^\uFEFF/, '').trim().replace(/^["'`]+|["'`,]+$/g, '').trim();
    if (!line || line[0] === '#') return null;
    let type = null;
    const scheme = /^([A-Za-z][A-Za-z0-9]*):\/\//.exec(line);
    if (scheme) {
      type = TYPES[scheme[1].toLowerCase()];
      if (!type) return null;
      line = line.slice(scheme[0].length);
    }
    let found = null;
    const last = line.lastIndexOf('@'), first = line.indexOf('@');
    if (last > 0 && hostPort(line.slice(last + 1))) {
      const who = login(line.slice(0, last));
      found = hostPort(line.slice(last + 1)).concat(scheme ? who.map(decode) : who);      // in an address %40 stands for @
    } else if (first > 0 && hostPort(line.slice(0, first))) {
      found = hostPort(line.slice(0, first)).concat(login(line.slice(first + 1)));
    } else {
      const v6 = /^\[([^\]]+)\]:(.*)$/.exec(line);
      const plain = line.replace(/\/$/, '');
      found = v6 ? fromParts([v6[1]].concat(v6[2].split(':')), ':') : fromParts(plain.split(':'), ':');
      if (!found && /[\s|;,]/.test(line)) {
        const parts = line.split(/\s*[|;,]\s*|\s+/).filter(Boolean);
        const address = hostPort(parts[0]);
        found = address ? address.concat([parts[1] || '', parts.slice(2).join(' ')]) : fromParts(parts, ' ');
        if (address && parts.length === 2 && parts[1].includes(':')) found = address.concat(login(parts[1]));
      }
    }
    if (!found) return null;
    const guessed = !type;
    return { type: type || (HTTP_PORTS.includes(Number(found[1])) ? 'HTTP' : 'SOCKS5'), ip: found[0], port: String(Number(found[1])), username: found[2], password: found[3], guessed };
  }

  // One line that says everything: type, login (also with : and @ in it), address.  parse() reads it back unchanged.
  function format(px) {
    const who = px.username || px.password ? encodeURIComponent(px.username || '') + (px.password ? ':' + encodeURIComponent(px.password) : '') + '@' : '';
    const host = String(px.ip || '');
    return `${String(px.type || 'SOCKS5').toLowerCase()}://${who}${host.includes(':') ? '[' + host + ']' : host}:${px.port}`;
  }

  // The same proxy for the same customer: a second import of a list changes it instead of adding it again.
  const key = px => `${String(px.ip || '').trim().toLowerCase()}|${String(px.port || '').trim()}|${px.username || ''}`;
  const address = px => `${String(px.ip || '').trim()}:${String(px.port || '').trim()}`;

  const api = { parse, format, key, address, isPort };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.GCProxy = api;
})(typeof window !== 'undefined' ? window : this);
