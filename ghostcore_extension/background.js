// GhostCore per-profile service worker: bridge login, search-engine resolver.
// It does NOT rewrite request headers any more (User-Agent, Sec-CH-UA*, Accept-Language): the browser's own DevTools emulation
// (cdp_supervisor.py) writes those natively, from one compiled profile spec.  A second writer produced a brand list that
// disagreed with navigator.userAgentData, and added client-hint headers to worker requests where real Chrome sends none.
try {
  importScripts('config.js');
} catch (e) {
  console.error('[GhostCore Service Worker] Failed to import config.js:', e);
}

const cfg = self.__GHOST_CONFIG || self.__OMNI_CONFIG || {};
const ua = cfg.userAgent || '';

// ---------------------------------------------------------------------------
// Local proxy bridge password. GhostCore's bridge on 127.0.0.1 refuses connections that do not present a per-launch
// password, so other programs on this PC cannot use the proxy account. Chromium answers the bridge's 407 challenge
// through this listener. proxy_auth.js is generated at launch, read only here (it is not a content script) and
// answers only for the bridge's own host and port.
// ---------------------------------------------------------------------------
try {
  importScripts('proxy_auth.js');
} catch (e) {
  // no bridge password for this launch
}
const proxyAuth = self.__GHOST_PROXY_AUTH || null;
if (proxyAuth && chrome.webRequest && chrome.webRequest.onAuthRequired) {
  const answered = new Set();
  chrome.webRequest.onAuthRequired.addListener((details, callback) => {
    const challenger = details.challenger || {};
    if (!details.isProxy || challenger.host !== proxyAuth.host || Number(challenger.port) !== Number(proxyAuth.port)) {
      callback({});
      return;
    }
    if (answered.has(details.requestId)) {      // the password was refused once: stop instead of looping
      callback({ cancel: true });
      return;
    }
    answered.add(details.requestId);
    if (answered.size > 500) answered.clear();
    callback({ authCredentials: { username: proxyAuth.username, password: proxyAuth.password } });
  }, { urls: ['<all_urls>'] }, ['asyncBlocking']);

  // Tell the bridge this listener is installed. Until it hears this, the bridge holds back its login challenge (up to a
  // few seconds) so that the very first page of the profile does not show a sign-in box. 127.0.0.1 is never proxied.
  const reportReady = (attempt) => {
    fetch(`http://${proxyAuth.host}:${proxyAuth.port}/ghostcore-ready`, {
      headers: { 'X-GhostCore-Token': proxyAuth.password }, cache: 'no-store'
    }).catch(() => { if (attempt < 40) setTimeout(() => reportReady(attempt + 1), 250); });
  };
  reportReady(0);
}

// Header rules saved in the profile by older versions are removed (see updateRules).

// Removes every dynamic rule an older version stored in this profile (old versions rewrote request headers).
function updateRules() {
  if (!chrome.declarativeNetRequest || !chrome.declarativeNetRequest.getDynamicRules) return;
  try {
    chrome.declarativeNetRequest.getDynamicRules(oldRules => {
      if (chrome.runtime.lastError) {
        console.warn('[GhostCore SW] getDynamicRules:', chrome.runtime.lastError.message);
        return;
      }
      const oldIds = (oldRules || []).map(r => r.id);
      chrome.declarativeNetRequest.updateDynamicRules({
        removeRuleIds: oldIds.length > 0 ? oldIds : [1],
        addRules: []
      }, () => {
        if (chrome.runtime.lastError) {
          console.warn('[GhostCore SW] updateDynamicRules:', chrome.runtime.lastError.message);
        }
      });
    });
  } catch (err) {
    console.warn('[GhostCore SW] Failed to update dynamic rules:', err);
  }
}

chrome.runtime.onInstalled.addListener(updateRules);
updateRules();

// =========================================================================
// GhostCore Smart Omnibox Search Engine Resolver
// =========================================================================
// In Ungoogled Chromium, address bar search queries without a scheme default
// to 'http://{searchTerms}/', causing queries to fail with DNS errors.
// This resolver intercepts omnibox search queries and routes them seamlessly
// to Google Search, restoring the natural, normal browser search experience.

const KNOWN_TLDS = new Set([
  'com', 'org', 'net', 'edu', 'gov', 'mil', 'int',
  'io', 'co', 'ai', 'dev', 'app', 'xyz', 'info', 'biz', 'me', 'tv', 'cc',
  'in', 'uk', 'us', 'ca', 'au', 'de', 'fr', 'jp', 'cn', 'ru', 'br', 'nl',
  'se', 'no', 'fi', 'es', 'it', 'ch', 'at', 'dk', 'pl', 'cz', 'eu', 'asia',
  'online', 'site', 'tech', 'store', 'shop', 'blog', 'live', 'club', 'space',
  'pro', 'guru', 'link', 'click', 'cloud', 'vip', 'fun', 'top', 'work',
  'agency', 'group', 'company', 'email', 'world', 'today', 'news', 'life',
  'sh', 'gg', 'to', 'ly', 'so', 'fm', 'ms', 'is', 'pw', 'ws', 'im', 'icu'
]);

function isOmniboxSearchQuery(urlStr) {
  if (!urlStr || !urlStr.startsWith('http://')) return { isSearch: false };

  try {
    const parsed = new URL(urlStr);
    const host = parsed.hostname;

    // 1. Never redirect localhost, local network IPs, or local automation domains (.test, .example, etc.)
    if (host === 'localhost' || host === '127.0.0.1' || host === '0.0.0.0' || host === '::1' ||
        host.endsWith('.local') || host.endsWith('.internal') || host.endsWith('.test') ||
        host.endsWith('.example') || host.endsWith('.invalid') || host.endsWith('.localhost')) {
      return { isSearch: false };
    }
    // IPv4 check
    if (/^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(host)) {
      return { isSearch: false };
    }
    // Explicit port specified (e.g. localhost:8080 or 192.168.1.1:8080)
    if (parsed.port && parsed.port !== '80') {
      return { isSearch: false };
    }

    // Only inspect requests with empty or root path
    if (parsed.pathname !== '/' && parsed.pathname !== '') {
      return { isSearch: false };
    }

    const rawHostAndPath = urlStr.replace(/^http:\/\//, '').replace(/\/$/, '');
    const decoded = decodeURIComponent(rawHostAndPath).trim();

    // 2. Spaces or search punctuation -> definitely a search query
    if (decoded.includes(' ') || decoded.includes('+') || decoded.includes('?') || decoded.includes('!') || decoded.includes('"') || decoded.includes("'")) {
      return { isSearch: true, query: decoded };
    }

    // 3. Single word without any dot -> definitely a search query (e.g. "cats", "weather", "cricket", "youtube")
    if (!host.includes('.')) {
      return { isSearch: true, query: decoded };
    }

    // 4. Contains dot: check if last part is a recognized TLD
    const parts = host.split('.');
    const tld = parts[parts.length - 1].toLowerCase();
    if (!KNOWN_TLDS.has(tld)) {
      return { isSearch: true, query: decoded };
    }

    return { isSearch: false };
  } catch (err) {
    const raw = urlStr.replace(/^http:\/\//, '').replace(/\/$/, '');
    return { isSearch: true, query: decodeURIComponent(raw) };
  }
}

function getSearchEngineUrl(query) {
  const engine = (cfg.searchEngine || 'duckduckgo').toLowerCase();
  const q = encodeURIComponent(query);
  if (engine === 'google') {
    return `https://www.google.com/search?q=${q}`;
  } else if (engine === 'bing') {
    return `https://www.bing.com/search?q=${q}`;
  } else {
    // DuckDuckGo: Privacy-first, zero CAPTCHAs, proxy-friendly!
    return `https://duckduckgo.com/?q=${q}`;
  }
}

if (chrome.webNavigation && chrome.webNavigation.onBeforeNavigate) {
  chrome.webNavigation.onBeforeNavigate.addListener((details) => {
    if (details.frameId !== 0) return; // Top-level tab navigation only

    // 1. Google "Unusual traffic" (google.com/sorry) Automatic CAPTCHA Bypass:
    // If Google flags the proxy/network IP and serves a reCAPTCHA block,
    // automatically extract the user's query and route to DuckDuckGo!
    if (details.url && details.url.includes('google.com/sorry/index')) {
      try {
        const parsed = new URL(details.url);
        const continueUrl = parsed.searchParams.get('continue');
        if (continueUrl) {
          const contParsed = new URL(continueUrl);
          const query = contParsed.searchParams.get('q');
          if (query) {
            console.log('[GhostCore] Google flagged IP with CAPTCHA block, auto-recovering to DuckDuckGo:', query);
            chrome.tabs.update(details.tabId, { url: `https://duckduckgo.com/?q=${encodeURIComponent(query)}` });
            return;
          }
        }
      } catch (e) { }
    }

    // 2. Natural Omnibox Search Queries:
    const { isSearch, query } = isOmniboxSearchQuery(details.url);
    if (isSearch && query) {
      console.log('[GhostCore] Seamlessly resolving search query:', query);
      const targetUrl = getSearchEngineUrl(query);
      chrome.tabs.update(details.tabId, { url: targetUrl });
    }
  });

  chrome.webNavigation.onErrorOccurred.addListener((details) => {
    if (details.frameId !== 0) return;
    if (details.url && details.url.startsWith('http://')) {
      if (details.error === 'net::ERR_NAME_NOT_RESOLVED') {
        const raw = details.url.replace(/^http:\/\//, '').replace(/\/$/, '');
        const query = decodeURIComponent(raw).trim();
        if (query && query !== 'localhost' && query !== '127.0.0.1' && !/^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(query)) {
          console.log('[GhostCore] DNS resolution fallback to Search:', query);
          const targetUrl = getSearchEngineUrl(query);
          chrome.tabs.update(details.tabId, { url: targetUrl });
        }
      }
    }
  });
}
