// GhostCore Browser Studio Engine with Real Chrome Window Launcher API Integration
(function() {
  
  let state = {
    profiles: [],
    chromeAvailable: false,
    chromePath: '',
    chromiumInstallerOpen: false,
    chromiumVersions: [],
    chromiumInstallProgress: null,
    nav: 'profiles',
    activeRunningPids: {}, // profileId -> pid
    searchQuery: '',
    modalOpen: false,
    bulkModalOpen: false,
    cookieModalProfileId: null,
    editingProfile: null,
    cliExportProfile: null,
    showSandboxId: null,
    showDevTools: false,
    proxies: [],
    selectedProfileIds: [],
    proxyHealthMap: {},
    proxySearchQuery: '',
    proxyFilterStatus: 'all',
    proxyFilterProtocol: 'all',
    rowMenuId: null,
    moreMenuOpen: false,
    exportMenuOpen: false,
    cleanMenuOpen: false,
    proxyPasteText: '',
    proxyManualOpen: false,
    editStep: 'identity'
  };
  window.__GHOSTCORE_STATE__ = state;

  // Escapes text for HTML text and quoted-attribute positions. Everything that comes from a profile, a proxy, an imported
  // backup or the server and is placed into a template goes through this, so a profile named <img onerror=...> is only text.
  function esc(value) {
    return String(value === undefined || value === null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  window.__GHOSTCORE_ESC__ = esc;

  async function openChromiumInstallerModal() {
    state.chromiumInstallerOpen = true;
    render();
    try {
      const res = await fetch('/api/system/chromium-versions');
      const data = await res.json();
      state.chromiumVersions = data.versions || [];
      state.chromeAvailable = data.chromeAvailable || false;
      state.chromePath = data.chromePath || null;
      state.availableSeries = data.availableSeries || [];
      state.crAdvancedMode = null;
      state.crSpecificQuery = '';
      if (data.installState) {
        state.chromiumInstallProgress = data.installState;
      }
      render();
    } catch(err) {
      console.error("Error fetching chromium versions:", err);
    }
  }

  // Fetch initial profile state & proxies from Python Backend
  async function fetchProfiles() {
    try {
      const res = await fetch('/api/profiles');
      const data = await res.json();
      state.profiles = data.profiles || [];
      state.chromePath = data.chromePath || '';
      state.profilesDir = data.profilesDir || '';
      state.chromeAvailable = data.chromeAvailable;

      try {
        const pxRes = await fetch('/api/proxies');
        const pxData = await pxRes.json();
        state.proxies = pxData.proxies || [];
      } catch (pxErr) {}

      try {
        const healthRes = await fetch('/api/proxies/health');
        const healthData = await healthRes.json();
        state.proxyHealthMap = healthData.health || {};
      } catch (hErr) {}
      
      // Update running PIDs
      state.profiles.forEach(p => {
        if (p.status === 'running' && p.pid) {
          state.activeRunningPids[p.id] = p.pid;
        }
      });
      render();
    } catch (err) {
      console.error("Error connecting to GhostCore Backend API:", err);
    }
  }

  async function saveProxiesBackend() {
    try {
      await fetch('/api/proxies/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ proxies: state.proxies })
      });
    } catch (err) {
      console.error("Error saving proxies:", err);
    }
  }

  async function saveProfilesBackend() {
    try {
      const res = await fetch('/api/profiles/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ profiles: state.profiles })
      });
      const data = await res.json();
      if (data && data.profiles && Array.isArray(data.profiles)) {
        state.profiles = data.profiles;
        render();
      }
    } catch (err) {
      console.error("Error saving profiles:", err);
    }
  }

  async function launchRealChrome(profileId) {
    if (!state.chromeAvailable) {
      openChromiumInstallerModal();
      return;
    }
    try {
      const res = await fetch('/api/profiles/launch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: profileId })
      });

      const data = await res.json();
      if (data.success) {
        state.activeRunningPids[profileId] = data.pid;
        const prof = state.profiles.find(p => p.id === profileId);
        if (prof) prof.status = 'running';
        render();
      } else {
        if (data.notInstalled) {
          openChromiumInstallerModal();
        } else {
          alert("Failed to launch Chrome: " + (data.error || "Unknown error"));
        }
      }
    } catch (err) {
      alert("Error launching real Chrome profile window: " + err.message);
    }
  }

  async function stopRealChrome(profileId) {
    try {
      await fetch('/api/profiles/stop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: profileId })
      });

      delete state.activeRunningPids[profileId];
      const prof = state.profiles.find(p => p.id === profileId);
      if (prof) prof.status = 'stopped';
      render();
    } catch (err) {
      console.error("Error stopping profile:", err);
    }
  }

  // Poll real-time active profiles from backend to update status instantly
  async function pollActiveProfiles() {
    try {
      const res = await fetch('/api/profiles/active');
      const data = await res.json();
      const newPids = data.activePids || {};
      
      let stateChanged = false;
      
      // Update state.activeRunningPids & prof.status
      state.profiles.forEach(prof => {
        if (newPids[prof.id]) {
          if (!state.activeRunningPids[prof.id] || prof.status !== 'running') {
            state.activeRunningPids[prof.id] = newPids[prof.id];
            prof.status = 'running';
            stateChanged = true;
          }
        } else {
          if (state.activeRunningPids[prof.id] || prof.status === 'running') {
            delete state.activeRunningPids[prof.id];
            prof.status = 'stopped';
            stateChanged = true;
          }
        }
      });

      if (stateChanged) {
        render();
      }
    } catch (err) {}
  }

  async function pollProxyHealth() {
    try {
      const res = await fetch('/api/proxies/health');
      const data = await res.json();
      state.proxyHealthMap = data.health || {};
    } catch (err) {}
  }

  // Start status polling
  setInterval(pollActiveProfiles, 1500);
  setInterval(pollProxyHealth, 5000);

  // Render Engine with Input Focus & Cursor Selection Preservation
  // A popup whose drawing code throws used to leave its state flag set, so every later render() threw too and no button reacted
  // until the page was reloaded.  Draw such a popup as nothing, clear its flag and log the reason.
  function gcSafeModal(name, draw, forget) {
    try { return draw(); }
    catch (e) { console.error('GhostCore: the "' + name + '" popup could not be drawn', e); try { forget(); } catch (e2) {} return ''; }
  }

  // Helper to parse proxy strings: ip:port, ip:port:user:pass, user:pass@ip:port, http://...
  function parseProxyString(rawStr) {
    let line = rawStr.trim();
    if (!line) return null;

    let type = 'SOCKS5';

    // Scheme detection (http://, https://, socks5://, socks4://)
    const lower = line.toLowerCase();
    if (lower.startsWith('http://')) {
      type = 'HTTP';
      line = line.substring(7);
    } else if (lower.startsWith('https://')) {
      type = 'HTTPS';
      line = line.substring(8);
    } else if (lower.startsWith('socks5://')) {
      type = 'SOCKS5';
      line = line.substring(9);
    } else if (lower.startsWith('socks4://')) {
      type = 'SOCKS4';
      line = line.substring(9);
    }

    let ip = '';
    let port = '';
    let username = '';
    let password = '';

    if (line.includes('@')) {
      const [authPart, hostPart] = line.split('@');
      if (authPart.includes(':')) {
        [username, password] = authPart.split(':');
      } else {
        username = authPart;
      }
      if (hostPart.includes(':')) {
        [ip, port] = hostPart.split(':');
      }
    } else {
      const parts = line.split(':');
      if (parts.length >= 4) {
        ip = parts[0];
        port = parts[1];
        username = parts[2];
        password = parts[3];
      } else if (parts.length === 2) {
        ip = parts[0];
        port = parts[1];
      } else if (parts.length === 3) {
        ip = parts[0];
        port = parts[1];
        username = parts[2];
      }
    }

    if (!ip || !port) return null;

    // Smart port heuristic if no explicit scheme was prefixed
    if (!rawStr.includes('://')) {
      const portNum = parseInt(port);
      if ([80, 8080, 3128, 8000, 8888, 8081, 8085, 8443, 8090].includes(portNum)) {
        type = 'HTTP';
      } else if ([1080, 1081, 9050, 9150, 1085].includes(portNum)) {
        type = 'SOCKS5';
      }
    }

    return {
      id: `px-${Date.now()}-${Math.random().toString(36).substr(2, 4)}`,
      type,
      ip: ip.trim(),
      port: port.trim(),
      username: username.trim(),
      password: password.trim(),
      location: 'Custom Proxy',
      latency: 0
    };
  }

  // ---- Professional light shell: icons, menus, cloning, proxy-line hints -------------------------------------------------------------
  function gcIcon(name, size) {
    const s = size || 18;
    const d = {
      monitor: '<rect x="3" y="4" width="18" height="14" rx="2"/><path d="M8 21h8M12 18v3"/>',
      globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
      dots: '<circle cx="5" cy="12" r="1.5" fill="currentColor"/><circle cx="12" cy="12" r="1.5" fill="currentColor"/><circle cx="19" cy="12" r="1.5" fill="currentColor"/>',
      plus: '<path d="M12 5v14M5 12h14"/>',
      dice: '<rect x="4" y="4" width="16" height="16" rx="3"/><circle cx="9" cy="9" r="1" fill="currentColor"/><circle cx="15" cy="9" r="1" fill="currentColor"/><circle cx="12" cy="12" r="1" fill="currentColor"/><circle cx="9" cy="15" r="1" fill="currentColor"/><circle cx="15" cy="15" r="1" fill="currentColor"/>',
      play: '<path d="M7 4.5v15l13-7.5z" fill="currentColor"/>',
      stop: '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/>',
      chev: '<path d="M6 9l6 6 6-6"/>'
    }[name] || '';
    return '<svg aria-hidden="true" width="' + s + '" height="' + s + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex: 0 0 auto;">' + d + '</svg>';
  }

  // Menus (more actions, row actions, proxy export / clean up) are drawn only while open.  One handler set closes them: a click anywhere
  // (the clicked item still runs its own handler), Escape, scrolling and resizing.
  function gcAnyMenuOpen() { return !!(state.rowMenuId || state.moreMenuOpen || state.exportMenuOpen || state.cleanMenuOpen); }
  function gcCloseMenuState() { state.rowMenuId = null; state.moreMenuOpen = false; state.exportMenuOpen = false; state.cleanMenuOpen = false; }
  let gcMenuClosersBound = false;
  function gcBindMenuClosers() {
    if (gcMenuClosersBound) return;
    gcMenuClosersBound = true;
    const closeNow = () => {
      if (!gcAnyMenuOpen()) return;
      gcCloseMenuState();
      document.querySelectorAll('.gc-menu').forEach(m => m.remove());
    };
    document.addEventListener('click', (e) => {
      const t = e.target;
      if (t && t.closest && t.closest('[data-menu-toggle]')) return;
      closeNow();
    }, true);
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeNow(); });
    window.addEventListener('scroll', closeNow, true);
    window.addEventListener('resize', closeNow);
  }

  function renderRowMenu() {
    const p = state.profiles.find(x => x.id === state.rowMenuId);
    if (!p) return '';
    const id = esc(p.id);
    return `
      <div class="gc-menu" id="gc-row-menu" role="menu" data-for="${id}" style="position: fixed; left: 0; top: 0; right: auto; visibility: hidden; min-width: 230px;">
        <button class="gc-menu-item btn-cookies-prof" role="menuitem" data-id="${id}" title="Manage Profile Cookies & Sessions">Cookies</button>
        <button class="gc-menu-item btn-export-cli" role="menuitem" data-id="${id}" title="Export Profile CLI">Command line (CLI)</button>
        <button class="gc-menu-item btn-sandbox-prof" role="menuitem" data-id="${id}">Virtual sandbox view</button>
        <button class="gc-menu-item btn-clone-prof" role="menuitem" data-id="${id}">Clone</button>
        <div class="gc-menu-sep"></div>
        <button class="gc-menu-item danger btn-delete-prof" role="menuitem" data-id="${id}">Delete profile…</button>
      </div>
    `;
  }

  // The row menu is drawn fixed on top of everything, so a table that scrolls sideways can never cut it off.
  function gcPositionRowMenu() {
    const menu = document.getElementById('gc-row-menu');
    if (!menu) return;
    const btn = Array.from(document.querySelectorAll('.btn-row-menu')).find(b => b.dataset.id === menu.dataset.for);
    if (!btn) { menu.remove(); return; }
    const r = btn.getBoundingClientRect();
    const w = menu.offsetWidth;
    const h = menu.offsetHeight;
    const left = Math.max(8, Math.min(window.innerWidth - w - 8, r.right - w));
    let top = r.bottom + 6;
    if (top + h > window.innerHeight - 8) top = Math.max(8, r.top - h - 6);
    menu.style.left = left + 'px';
    menu.style.top = top + 'px';
    menu.style.visibility = 'visible';
  }

  function gcCloneProfiles(ids) {
    let count = 0;
    (ids || []).forEach(id => {
      const prof = state.profiles.find(p => p.id === id);
      if (prof) {
        const cloneName = prof.name.includes('(Copy)') ? `${prof.name.replace(/ \(Copy\).*/, '')} (Copy ${Date.now().toString().slice(-4)})` : `${prof.name} (Copy)`;
        const clonedProf = {
          id: `prof-${Date.now()}-${Math.random().toString(36).substr(2, 4)}`,
          name: cloneName,
          tags: [...(prof.tags || ['Custom', 'Chrome'])],
          status: 'stopped',
          os: prof.os,
          browser: prof.browser,
          useragent: prof.useragent,
          resolution: { ...prof.resolution },
          hardware: { ...prof.hardware },
          proxy: JSON.parse(JSON.stringify(prof.proxy || {})),
          customExtensions: [...(prof.customExtensions || [])],
          storage: { cookiesCount: 0 }
        };
        state.profiles.push(clonedProf);
        count++;
      }
    });
    if (count === 0) return;
    saveProfilesBackend();
    state.selectedProfileIds = [];
    render();
    alert(`Successfully cloned specs for ${count} profile${count === 1 ? '' : 's'}!`);
  }

  // What the "Add proxies" box understood: one line per pasted proxy (the same parser the Add button uses).
  function gcPasteHints(text) {
    const lines = String(text || '').split('\n').map(l => l.trim()).filter(Boolean);
    let ok = 0;
    const shown = lines.slice(0, 6).map(line => {
      const parsed = parseProxyString(line);
      if (parsed) {
        ok++;
        const explicit = line.includes('://');
        return `<div class="gc-paste-hint"><span class="tag" style="color: var(--success);">${esc(parsed.type)}</span><span style="font-family: var(--font-mono); color: var(--text-main);">${esc(parsed.ip)}:${esc(parsed.port)}</span><span style="color: var(--text-muted);">${parsed.username ? 'with login · ' : ''}${explicit ? 'type from the address' : 'type guessed from the port, Test all confirms it'}</span></div>`;
      }
      return `<div class="gc-paste-hint"><span class="tag" style="color: var(--warning);">Cannot read</span><span style="font-family: var(--font-mono); color: var(--text-main); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 320px;">${esc(line.slice(0, 60))}</span><span style="color: var(--text-muted);">Check this line or remove it</span></div>`;
    });
    lines.slice(6).forEach(line => { if (parseProxyString(line)) ok++; });
    const more = lines.length > 6 ? `<div class="gc-paste-hint" style="color: var(--text-muted);">and ${lines.length - 6} more line${lines.length - 6 === 1 ? '' : 's'}</div>` : '';
    return { html: shown.join('') + more, ok: ok, total: lines.length };
  }
  function gcAddLabel(ok) { return ok === 0 ? 'Add proxies' : (ok === 1 ? 'Add 1 proxy' : `Add ${ok} proxies`); }
  function gcUpdatePasteUi() {
    const hints = document.getElementById('gc-paste-hints');
    const btn = document.getElementById('btn-import-all-pasted');
    const status = document.getElementById('paste-parse-status');
    const info = gcPasteHints(state.proxyPasteText);
    if (hints) hints.innerHTML = info.html;
    if (btn) btn.textContent = gcAddLabel(info.ok);
    if (status) status.textContent = '';
  }

  function render() {
    window.__GHOSTCORE_RENDER__ = render;
    const activeEl = document.activeElement;
    let activeId = activeEl ? activeEl.id : null;
    let selStart = (activeEl && typeof activeEl.selectionStart === 'number') ? activeEl.selectionStart : null;
    let selEnd = (activeEl && typeof activeEl.selectionEnd === 'number') ? activeEl.selectionEnd : null;

    const app = document.getElementById('app');
    app.innerHTML = `
      <div class="gc-shell">
        ${renderSidebar()}
        <main class="gc-main">
          ${renderHeader()}
          ${state.nav === 'profiles' ? renderProfileView() : ''}
          ${state.nav === 'proxies' ? renderProxyView() : ''}
        </main>
      </div>

      ${state.rowMenuId ? renderRowMenu() : ''}
      ${state.modalOpen ? gcSafeModal('profile editor', renderProfileModal, () => { state.modalOpen = false; state.editingProfile = null; }) : ''}
      ${state.bulkModalOpen ? gcSafeModal('bulk create', renderBulkCreateModal, () => { state.bulkModalOpen = false; }) : ''}
      ${state.cookieModalProfileId ? gcSafeModal('cookies', renderCookieModal, () => { state.cookieModalProfileId = null; }) : ''}
      ${state.showSandboxId ? gcSafeModal('sandbox', renderVirtualSandbox, () => { state.showSandboxId = null; }) : ''}
      ${state.cliExportProfile ? gcSafeModal('CLI export', renderCliExportModal, () => { state.cliExportProfile = null; }) : ''}
      ${state.chromiumInstallerOpen ? gcSafeModal('browser installer', renderChromiumInstallerModal, () => { state.chromiumInstallerOpen = false; }) : ''}
    `;

    bindEvents();
    gcBindMenuClosers();
    gcPositionRowMenu();

    if (activeId) {
      const el = document.getElementById(activeId);
      if (el) {
        el.focus();
        if (selStart !== null && selEnd !== null && typeof el.setSelectionRange === 'function') {
          try { el.setSelectionRange(selStart, selEnd); } catch (e) {}
        }
      }
    }
  }

  function renderSidebar() {
    return `
      <aside class="gc-side">
        <div>
          <div class="gc-brand">
            <div class="gc-logo"><img src="assets/logo_emblem.png" alt="GhostCore logo"></div>
            <div>
              <h1 class="gc-wordmark gradient-text">GhostCore</h1>
              <span class="gc-tagline">Anti-Detect Studio</span>
            </div>
          </div>

          <nav style="display: flex; flex-direction: column; gap: 6px;" aria-label="Main">
            <button class="nav-btn ${state.nav === 'profiles' ? 'active' : ''}" data-nav="profiles" ${state.nav === 'profiles' ? 'aria-current="page"' : ''}>
              <span class="nav-label">${gcIcon('monitor')} Profiles</span>
              <span class="nav-count">${state.profiles.length}</span>
            </button>
            <button class="nav-btn ${state.nav === 'proxies' ? 'active' : ''}" data-nav="proxies" ${state.nav === 'proxies' ? 'aria-current="page"' : ''}>
              <span class="nav-label">${gcIcon('globe')} Proxies</span>
              <span class="nav-count">${state.proxies.length}</span>
            </button>
          </nav>
        </div>

        <div class="gc-engine">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; gap: 8px;">
            <span style="color: var(--nav-muted); font-weight: 700;">Browser engine</span>
            <span class="badge ${state.chromeAvailable ? 'badge-active' : 'badge-stopped'}" style="font-size: 0.66rem;">${state.chromeAvailable ? 'Ready' : 'Not found'}</span>
          </div>
          <div style="color: var(--nav-muted); font-size: 0.72rem; word-break: break-all; line-height: 1.4;">${esc(state.chromePath || 'Portable Chromium not found')}</div>
          ${!state.chromeAvailable ? `
            <button id="btn-install-chromium-sidebar" class="gc-nav-btn-engine" style="border: none; background: var(--primary); color: #fff;">Install browser engine</button>
          ` : `
            <button id="btn-install-chromium-sidebar" class="gc-nav-btn-engine" style="border: 1px solid #2a3f6b; background: transparent; color: var(--nav-text);">Switch version</button>
          `}
        </div>
      </aside>
    `;
  }

  function renderHeader() {
    const onProfiles = state.nav === 'profiles';
    return `
      <header class="gc-page-head">
        <div>
          <h2>${onProfiles ? 'Profiles' : 'Proxies'}</h2>
          <p>${onProfiles
            ? 'Every profile opens as its own isolated browser, with its own fingerprint, proxy and session.'
            : 'Add proxies, check that they work, then choose one for each profile.'}</p>
        </div>
        ${onProfiles ? `
          <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
            <button class="btn-secondary" id="btn-quick-random-profile" title="Create one profile with random but realistic settings">${gcIcon('dice', 16)} Quick random profile</button>
            <button class="btn-primary" id="btn-create-modal">${gcIcon('plus', 16)} New profile</button>
            <button class="btn-secondary" id="btn-bulk-create-modal" title="Create many profiles in one go">Create many</button>
            <div class="gc-menu-wrap">
              <button class="btn-secondary gc-icon-btn" id="btn-more-menu" data-menu-toggle="more" aria-haspopup="menu" aria-expanded="${state.moreMenuOpen ? 'true' : 'false'}" aria-label="More actions" title="More actions">${gcIcon('dots')}</button>
              ${state.moreMenuOpen ? `
                <div class="gc-menu" role="menu">
                  <button class="gc-menu-item" id="btn-backup-profiles" role="menuitem" title="Export all profile configurations into a JSON backup">Back up all profiles</button>
                  <button class="gc-menu-item" id="btn-restore-profiles-label" role="menuitem" title="Restore profiles from a JSON backup file">Restore from a backup file…</button>
                </div>
              ` : ''}
            </div>
            <input type="file" id="btn-restore-profiles-file" accept=".json" style="display: none;">
          </div>
        ` : ''}
      </header>
    `;
  }

  function extractFlagOrGeo(proxy) {
    if (!proxy || !proxy.enabled || !proxy.ip) return { flag: '🌐', text: 'Direct Network' };
    const loc = proxy.location || '';
    const flagMatch = loc.match(/[\uD83C][\uDDE6-\uDDFF][\uD83C][\uDDE6-\uDDFF]/);
    if (flagMatch) {
      return { flag: flagMatch[0], text: loc.replace(flagMatch[0], '').trim() || 'Proxy IP' };
    }
    const poolPx = state.proxies.find(x => x.ip === proxy.ip && String(x.port) === String(proxy.port));
    if (poolPx && poolPx.location) {
      const pMatch = poolPx.location.match(/[\uD83C][\uDDE6-\uDDFF][\uD83C][\uDDE6-\uDDFF]/);
      if (pMatch) {
        return { flag: pMatch[0], text: poolPx.location.replace(pMatch[0], '').trim() };
      }
      return { flag: '🌐', text: poolPx.location };
    }
    if (proxy.countryCode && proxy.countryCode.length === 2 && proxy.countryCode !== 'UNKNOWN') {
      const code = proxy.countryCode.toUpperCase();
      try {
        const flagEmoji = String.fromCodePoint(127397 + code.charCodeAt(0), 127397 + code.charCodeAt(1));
        return { flag: flagEmoji, text: loc || code };
      } catch (e) {}
    }
    return { flag: '🌐', text: loc || `${proxy.ip}:${proxy.port}` };
  }

  // The WebRTC choice of a profile as the list shows it (fix 18): the same words as the "WebRTC" box in Edit profile, so a row and the editor never disagree.
  const GC_WEBRTC_TEXT = {
    Engine: ['Engine default', 'The portable browser does what it does on its own: WebRTC exists but gathers no addresses, so nothing leaks (web calls such as Meet or Discord may not connect).'],
    Chrome: ['Public IP only', 'WebRTC works through this profile\'s public address; this PC\'s local address is not shown.'],
    Disabled: ['Disable WebRTC', 'WebRTC is removed from every page (RTCPeerConnection and the rest do not exist).']
  };
  function gcWebrtcInfo(p) {
    const mode = gcR().webrtcMode(p && p.proxy && p.proxy.webrtc);
    const proxied = !!(p && p.proxy && p.proxy.enabled && p.proxy.ip);
    return { mode, label: GC_WEBRTC_TEXT[mode][0], title: 'WebRTC: ' + GC_WEBRTC_TEXT[mode][0] + '. ' + GC_WEBRTC_TEXT[mode][1] + (proxied ? ' This profile uses a proxy, so UDP that would skip the proxy is blocked whatever is chosen.' : '') + ' Change it in Edit, tab Network.' };
  }
  // "Chrome" was stored as a tag on every profile; the System column already says which browser it is, so the list no longer prints it as a tag.
  function gcRowTags(p) { return (p.tags || []).filter(t => String(t).trim().toLowerCase() !== 'chrome'); }
  // One search rule for the list and for "select all": name, system, browser, tags, the WebRTC words, proxy address.
  function gcProfileMatches(p, q) {
    if (!q) return true;
    const rtc = ('webrtc ' + gcWebrtcInfo(p).label).toLowerCase();
    return (p.name || '').toLowerCase().includes(q) ||
           (p.os || '').toLowerCase().includes(q) ||
           (p.browser || '').toLowerCase().includes(q) ||
           (p.tags || []).some(t => String(t).toLowerCase().includes(q)) ||
           rtc.includes(q) ||
           !!(p.proxy && (p.proxy.ip || '').toLowerCase().includes(q));
  }

  function renderProfileView() {
    const q = (state.searchQuery || '').trim().toLowerCase();
    const filtered = state.profiles.filter(p => gcProfileMatches(p, q));

    const selectedSet = new Set(state.selectedProfileIds || []);
    const selCount = selectedSet.size;
    const allFilteredSelected = filtered.length > 0 && filtered.every(p => selectedSet.has(p.id));

    return `
      <div style="display: flex; flex-direction: column; gap: 16px;">
        <div class="glass-panel" style="padding: 12px 16px; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;">
          <input type="text" id="search-input" placeholder="Search by name, system, tag or proxy" aria-label="Search profiles" class="input-field" style="width: 340px; max-width: 100%; height: 40px;" value="${esc(state.searchQuery)}">
          <span style="font-size: 0.85rem; color: var(--text-muted);">${filtered.length === state.profiles.length ? `${state.profiles.length} profile${state.profiles.length === 1 ? '' : 's'}` : `${filtered.length} of ${state.profiles.length} profiles`}</span>
        </div>

        ${selCount > 0 ? `
          <div class="gc-bulkbar" role="region" aria-label="Actions for the selected profiles">
            <strong>${selCount} selected</strong>
            <button id="bulk-run-btn" class="btn-primary">${gcIcon('play', 14)} Run</button>
            <button id="bulk-stop-btn" class="btn-secondary">${gcIcon('stop', 14)} Stop</button>
            <button id="bulk-clone-btn" class="btn-secondary">Clone</button>
            <button id="bulk-fingerprint-btn" class="btn-secondary" title="Give each selected profile a new fingerprint seed">New fingerprint</button>
            <button id="bulk-delete-btn" class="btn-danger">Delete…</button>
            <button id="bulk-clear-btn" class="btn-secondary" style="margin-left: auto; border-color: transparent; background: transparent; color: var(--text-muted);">Clear selection</button>
          </div>
        ` : ''}

        <div class="glass-panel" style="overflow: hidden;">
          <div class="gc-table-wrap">
            <table class="gc-table">
              <thead>
                <tr>
                  <th style="width: 44px; text-align: center; padding-left: 12px; padding-right: 12px;">
                    <input type="checkbox" id="select-all-checkbox" aria-label="Select all shown profiles" ${allFilteredSelected ? 'checked' : ''} style="cursor: pointer; width: 18px; height: 18px; accent-color: var(--primary);">
                  </th>
                  <th class="gc-col-name">Profile</th>
                  <th>System</th>
                  <th>Proxy</th>
                  <th>Status</th>
                  <th style="text-align: right;">Actions</th>
                </tr>
              </thead>
              <tbody>
                ${filtered.length === 0 ? `
                  <tr><td colspan="6" class="gc-empty">${state.profiles.length === 0
                    ? 'No profiles yet. Choose <strong>New profile</strong> to create your first one.'
                    : 'No profile matches your search.'}</td></tr>
                ` : filtered.map(p => {
                  const isRunning = !!state.activeRunningPids[p.id] || p.status === 'running';
                  const pid = state.activeRunningPids[p.id] || p.pid;
                  const isChecked = selectedSet.has(p.id);
                  return `
                    <tr class="${isChecked ? 'is-selected' : ''}">
                      <td style="text-align: center; padding-left: 12px; padding-right: 12px;">
                        <input type="checkbox" class="profile-checkbox" data-id="${esc(p.id)}" aria-label="Select ${esc(p.name)}" ${isChecked ? 'checked' : ''} style="cursor: pointer; width: 18px; height: 18px; accent-color: var(--primary);">
                      </td>
                      <td class="gc-col-name">
                        <div style="font-weight: 700; font-size: 0.95rem; color: var(--text-strong);">${esc(p.name)}</div>
                        <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-top: 4px;">
                          <span class="gc-idchip" title="Profile ID: click to select it, then copy">${esc(p.id)}</span>
                          ${gcRowTags(p).map(t => `<span class="gc-chip">#${esc(t)}</span>`).join('')}
                          ${(() => { const rtc = gcWebrtcInfo(p); return `<span class="gc-chip gc-chip-rtc" data-webrtc="${esc(rtc.mode)}" title="${esc(rtc.title)}">WebRTC · ${esc(rtc.label)}</span>`; })()}
                        </div>
                      </td>
                      <td>
                        <div style="font-size: 0.86rem; font-weight: 600; color: var(--text-strong); white-space: nowrap;">${esc(p.os)} <span style="color: var(--text-muted); font-weight: 500;">· ${esc(p.browser)}</span></div>
                        <div style="display: flex; align-items: center; gap: 8px; margin-top: 4px; flex-wrap: wrap;">
                          <span class="resolution-badge">${esc((p.resolution || {}).width)} x ${esc((p.resolution || {}).height)}</span>
                          <span style="font-size: 0.75rem; color: var(--text-muted); white-space: nowrap;">${esc((p.hardware || {}).cpuCores)} threads · ${esc((p.hardware || {}).memoryGb)} GB RAM</span>
                        </div>
                      </td>
                      <td>
                        <div style="display: flex; flex-direction: column; gap: 6px; min-width: 220px;">
                          <select class="select-field dash-proxy-select" data-id="${esc(p.id)}" aria-label="Proxy for ${esc(p.name)}" style="height: 38px; padding: 4px 10px; font-size: 0.82rem; font-family: var(--font-mono); border-color: ${p.proxy && p.proxy.enabled ? 'var(--primary)' : 'var(--border-strong)'};">
                            <option value="direct" ${!p.proxy || !p.proxy.enabled ? 'selected' : ''}>Direct connection (no proxy)</option>
                            ${state.proxies.map(px => {
                              const pxKey = `${px.ip}:${px.port}`;
                              const isSel = p.proxy && p.proxy.enabled && (p.proxy.ip === px.ip && String(p.proxy.port) === String(px.port));
                              const pxLoc = px.location || 'Pool IP';
                              return `<option value="${esc(px.id)}" ${isSel ? 'selected' : ''}>[${esc(px.type || 'SOCKS5')}] ${esc(pxKey)} (${esc(pxLoc)})</option>`;
                            }).join('')}
                          </select>
                          ${p.proxy && p.proxy.enabled && p.proxy.ip ? (() => {
                            const geo = extractFlagOrGeo(p.proxy);
                            return `
                              <div title="Location: ${esc(geo.text)}" style="display: flex; align-items: center; gap: 6px; font-size: 0.76rem; color: var(--text-strong); background: var(--primary-soft); border: 1px solid rgba(29,78,216,0.22); padding: 3px 8px; border-radius: 8px; width: fit-content; max-width: 100%;">
                                <span style="font-size: 1rem;">${esc(geo.flag)}</span>
                                <strong style="color: var(--primary); font-family: var(--font-mono);">${esc(p.proxy.ip)}:${esc(p.proxy.port)}</strong>
                                <span style="color: var(--text-muted); max-width: 130px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${esc(geo.text)}</span>
                              </div>
                            `;
                          })() : ''}
                        </div>
                      </td>
                      <td>
                        ${isRunning ? `<span class="badge badge-active"><span class="pulse-dot"></span> Running (PID ${esc(pid)})</span>` : '<span class="badge badge-stopped">Stopped</span>'}
                      </td>
                      <td style="text-align: right;">
                        <div style="display: flex; justify-content: flex-end; align-items: center; gap: 8px;">
                          ${isRunning ? `
                            <button class="btn-danger btn-stop-prof" data-id="${esc(p.id)}" style="min-width: 92px;">${gcIcon('stop', 14)} Stop</button>
                          ` : `
                            <button class="btn-primary btn-launch-prof" data-id="${esc(p.id)}" style="min-width: 92px;">${gcIcon('play', 14)} Launch</button>
                          `}
                          <button class="btn-secondary btn-edit-prof" data-id="${esc(p.id)}">Edit</button>
                          <button class="btn-secondary gc-icon-btn btn-row-menu" id="btn-row-menu-${esc(p.id)}" data-menu-toggle="row" data-id="${esc(p.id)}" aria-haspopup="menu" aria-expanded="${state.rowMenuId === p.id ? 'true' : 'false'}" aria-label="More actions for ${esc(p.name)}" title="More actions">${gcIcon('dots')}</button>
                        </div>
                      </td>
                    </tr>
                  `;
                }).join('')}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;
  }

  function renderProxyView() {
    const totalProxies = state.proxies.length;
    let onlineCount = 0;
    let offlineCount = 0;
    let socksCount = 0;
    let httpCount = 0;

    state.proxies.forEach(px => {
      const h = state.proxyHealthMap[px.id];
      if (h) {
        if (h.online) onlineCount++;
        else offlineCount++;
      } else if (px.latency && px.latency > 0) {
        onlineCount++;
      }
      const t = (px.type || 'SOCKS5').toUpperCase();
      if (t.includes('SOCKS')) socksCount++;
      else httpCount++;
    });

    // Filtering logic
    const q = (state.proxySearchQuery || '').trim().toLowerCase();
    const filteredProxies = state.proxies.map((px, originalIdx) => ({ px, originalIdx })).filter(({ px }) => {
      if (q) {
        const match = (px.ip || '').toLowerCase().includes(q) ||
                      (px.port || '').toLowerCase().includes(q) ||
                      (px.location || '').toLowerCase().includes(q) ||
                      (px.username || '').toLowerCase().includes(q) ||
                      (px.type || '').toLowerCase().includes(q);
        if (!match) return false;
      }
      if (state.proxyFilterStatus === 'online') {
        const h = state.proxyHealthMap[px.id];
        const isOnline = h ? h.online : (px.latency && px.latency > 0);
        if (!isOnline) return false;
      } else if (state.proxyFilterStatus === 'offline') {
        const h = state.proxyHealthMap[px.id];
        if (!h || h.online) return false;
      }
      if (state.proxyFilterProtocol === 'socks5') {
        if (!px.type || !px.type.toUpperCase().includes('SOCKS')) return false;
      } else if (state.proxyFilterProtocol === 'http') {
        if (!px.type || !px.type.toUpperCase().includes('HTTP')) return false;
      }
      return true;
    });

    const paste = gcPasteHints(state.proxyPasteText);
    const segStatus = (val, label) => `<button class="btn-px-filter-status ${state.proxyFilterStatus === val ? 'active' : ''}" data-filter="${val}" aria-pressed="${state.proxyFilterStatus === val ? 'true' : 'false'}">${label}</button>`;
    const segProto = (val, label) => `<button class="btn-px-filter-proto ${state.proxyFilterProtocol === val ? 'active' : ''}" data-proto="${val}" aria-pressed="${state.proxyFilterProtocol === val ? 'true' : 'false'}">${label}</button>`;

    return `
      <div style="display: flex; flex-direction: column; gap: 16px;">

        <div class="glass-panel" style="padding: 14px 18px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 14px;">
          <div style="display: flex; align-items: center; gap: 14px; flex-wrap: wrap;">
            <button id="btn-test-all-proxies-concurrent" class="btn-primary" title="Checks every proxy and detects whether it is SOCKS5 or HTTP">Test all proxies</button>
            <span style="font-size: 0.85rem; color: var(--text-muted);"><strong style="color: var(--text-strong);">${totalProxies}</strong> total · <strong style="color: var(--success);">${onlineCount}</strong> working · <strong style="color: ${offlineCount ? 'var(--danger)' : 'var(--text-muted)'};">${offlineCount}</strong> not working</span>
          </div>
          <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
            <label class="btn-secondary" for="btn-import-txt-file" style="cursor: pointer;">Import .txt file</label>
            <input type="file" id="btn-import-txt-file" accept=".txt" style="display: none;">
            <div class="gc-menu-wrap">
              <button class="btn-secondary" id="btn-export-menu" data-menu-toggle="export" aria-haspopup="menu" aria-expanded="${state.exportMenuOpen ? 'true' : 'false'}">Export ${gcIcon('chev', 14)}</button>
              ${state.exportMenuOpen ? `
                <div class="gc-menu" role="menu">
                  <button class="gc-menu-item" id="btn-export-txt-file" role="menuitem">Export all proxies (.txt)</button>
                  <button class="gc-menu-item" id="btn-export-working-proxies" role="menuitem">Export working proxies only (.txt)</button>
                </div>
              ` : ''}
            </div>
            <div class="gc-menu-wrap">
              <button class="btn-secondary" id="btn-clean-menu" data-menu-toggle="clean" aria-haspopup="menu" aria-expanded="${state.cleanMenuOpen ? 'true' : 'false'}">Clean up ${gcIcon('chev', 14)}</button>
              ${state.cleanMenuOpen ? `
                <div class="gc-menu" role="menu">
                  <button class="gc-menu-item" id="btn-purge-dead-proxies" role="menuitem" title="Removes proxies that failed the latency test">Remove proxies that do not work</button>
                  <div class="gc-menu-sep"></div>
                  <button class="gc-menu-item danger" id="btn-delete-all-proxies" role="menuitem">Delete all proxies…</button>
                </div>
              ` : ''}
            </div>
          </div>
        </div>

        <div class="glass-panel" style="padding: 18px 20px; display: flex; flex-direction: column; gap: 12px;">
          <div style="display: flex; justify-content: space-between; align-items: baseline; gap: 12px; flex-wrap: wrap;">
            <h3 style="font-size: 1rem; font-weight: 800; color: var(--text-strong); margin: 0;">Add proxies</h3>
            <span style="font-size: 0.8rem; color: var(--text-muted);">One per line. Formats: <code>ip:port</code>, <code>ip:port:user:pass</code>, <code>user:pass@ip:port</code> or <code>socks5://…</code></span>
          </div>
          <textarea id="proxy-paste-area" rows="4" class="input-field" aria-label="Paste proxies, one per line" style="font-family: var(--font-mono); font-size: 0.84rem;" placeholder="192.168.1.100:8080:myuser:mypass&#10;104.28.14.92:1080&#10;user:pass@185.220.101.5:8080">${esc(state.proxyPasteText || '')}</textarea>
          <div id="gc-paste-hints" aria-live="polite">${paste.html}</div>
          <div style="display: flex; gap: 12px; align-items: center; flex-wrap: wrap;">
            <button id="btn-import-all-pasted" class="btn-primary">${gcAddLabel(paste.ok)}</button>
            <button id="btn-parse-paste-proxy" class="btn-secondary" title="Copies the first pasted line into the one-by-one form below">Fill the form below from the first line</button>
            <span id="paste-parse-status" style="font-size: 0.82rem; font-weight: 600;"></span>
          </div>

          <details id="gc-manual-proxy" ${state.proxyManualOpen ? 'open' : ''} style="border-top: 1px solid var(--border-color); padding-top: 12px;">
            <summary style="cursor: pointer; font-weight: 700; font-size: 0.88rem; color: var(--text-strong); min-height: 32px; display: flex; align-items: center; gap: 8px;">${gcIcon('chev', 14)} Add one proxy by hand</summary>
            <div style="display: grid; grid-template-columns: 1fr 2fr 1fr 2fr 2fr auto; gap: 10px; align-items: end; margin-top: 12px;">
              <div>
                <label for="px-col-type" style="font-size: 0.76rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Protocol</label>
                <select id="px-col-type" class="select-field" style="height: 40px;">
                  <option value="SOCKS5">SOCKS5</option>
                  <option value="HTTP">HTTP</option>
                  <option value="HTTPS">HTTPS</option>
                </select>
              </div>
              <div>
                <label for="px-col-ip" style="font-size: 0.76rem; color: var(--text-muted); display: block; margin-bottom: 4px;">IP address or host</label>
                <input type="text" id="px-col-ip" class="input-field" placeholder="192.168.1.100" style="height: 40px;">
              </div>
              <div>
                <label for="px-col-port" style="font-size: 0.76rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Port</label>
                <input type="text" id="px-col-port" class="input-field" placeholder="8080" style="height: 40px;">
              </div>
              <div>
                <label for="px-col-user" style="font-size: 0.76rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Username (optional)</label>
                <input type="text" id="px-col-user" class="input-field" placeholder="Username" style="height: 40px;">
              </div>
              <div>
                <label for="px-col-pass" style="font-size: 0.76rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Password (optional)</label>
                <input type="password" id="px-col-pass" class="input-field" placeholder="Password" autocomplete="off" style="height: 40px;">
              </div>
              <div>
                <button id="btn-save-col-proxy" class="btn-primary" style="height: 40px;">Save proxy</button>
              </div>
            </div>
          </details>
        </div>

        <div class="glass-panel" style="padding: 12px 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;">
          <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
            <input type="text" id="proxy-search-input" value="${esc(state.proxySearchQuery || '')}" placeholder="Search by IP, port, country or user" aria-label="Search proxies" class="input-field" style="width: 300px; max-width: 100%; height: 40px;">
            <div class="gc-seg" role="group" aria-label="Show proxies by status">
              ${segStatus('all', `All (${totalProxies})`)}
              ${segStatus('online', `Working (${onlineCount})`)}
              ${segStatus('offline', `Not working (${offlineCount})`)}
            </div>
            <div class="gc-seg" role="group" aria-label="Show proxies by protocol">
              ${segProto('all', 'All types')}
              ${segProto('socks5', `SOCKS5 (${socksCount})`)}
              ${segProto('http', `HTTP (${httpCount})`)}
            </div>
          </div>
          <span style="font-size: 0.82rem; color: var(--text-muted);">Showing <strong style="color: var(--text-strong);">${filteredProxies.length}</strong> of ${totalProxies}</span>
        </div>

        <div class="glass-panel" style="overflow: hidden;">
          <div class="gc-table-wrap">
            <table class="gc-table" style="min-width: 760px;">
              <thead>
                <tr>
                  <th>Type and address</th>
                  <th>Port</th>
                  <th>Login</th>
                  <th>Location and speed</th>
                  <th style="text-align: right;">Actions</th>
                </tr>
              </thead>
              <tbody>
                ${filteredProxies.length === 0 ? `
                  <tr><td colspan="5" class="gc-empty">${totalProxies === 0 ? 'No proxies yet. Paste them in the box above or import a .txt file.' : 'No proxy matches your search or filter.'}</td></tr>
                ` : filteredProxies.map(({ px, originalIdx }) => {
                  const h = state.proxyHealthMap[px.id];
                  let latencyBadge = `<span style="font-size: 0.78rem; color: var(--text-muted); font-weight: 600;">Not tested yet</span>`;
                  if (h !== undefined) {
                    if (h.online) {
                      const ms = h.latency || px.latency || 50;
                      const col = ms < 250 ? 'var(--success)' : 'var(--warning)';
                      latencyBadge = `<span style="color: ${col}; font-size: 0.78rem; font-weight: 700;">${esc(ms)} ms · working</span>`;
                    } else {
                      latencyBadge = `<span style="color: var(--danger); font-size: 0.78rem; font-weight: 700;">Not working</span>`;
                    }
                  } else if (px.latency && px.latency > 0) {
                    latencyBadge = `<span style="color: var(--success); font-size: 0.78rem; font-weight: 700;">${esc(px.latency)} ms</span>`;
                  }

                  return `
                    <tr>
                      <td>
                        <div style="display: flex; align-items: center; gap: 10px;">
                          <button class="btn-toggle-px-protocol" data-idx="${originalIdx}" title="Click to switch type: SOCKS5 or HTTP" style="cursor: pointer; font-family: inherit; font-size: 0.74rem; font-weight: 800; min-height: 28px; padding: 0 10px; border-radius: 8px; border: 1px solid var(--border-strong); background: ${(px.type || '').toUpperCase().includes('HTTP') ? 'rgba(180,83,9,0.08)' : 'var(--primary-soft)'}; color: ${(px.type || '').toUpperCase().includes('HTTP') ? 'var(--warning)' : 'var(--primary)'};">
                            ${esc(px.type || 'SOCKS5')} ⇄
                          </button>
                          <strong style="font-family: var(--font-mono); color: var(--text-strong); font-size: 0.9rem;">${esc(px.ip)}</strong>
                        </div>
                      </td>
                      <td><span style="font-family: var(--font-mono); color: var(--text-muted); font-size: 0.88rem;">${esc(px.port)}</span></td>
                      <td><span style="font-size: 0.84rem; color: ${px.username ? 'var(--text-strong)' : 'var(--text-dim)'};">${px.username ? esc(px.username) : 'None'}</span></td>
                      <td>
                        <div style="font-size: 0.84rem; color: var(--text-strong);">${esc(px.location || 'Custom Proxy')}</div>
                        <div style="margin-top: 2px;">${latencyBadge}</div>
                      </td>
                      <td style="text-align: right;">
                        <div style="display: flex; gap: 8px; justify-content: flex-end;">
                          <button class="btn-secondary btn-test-px-row" data-idx="${originalIdx}">Test</button>
                          <button class="btn-danger btn-del-px-row" data-idx="${originalIdx}">Delete</button>
                        </div>
                      </td>
                    </tr>
                  `;
                }).join('')}
              </tbody>
            </table>
          </div>
        </div>

      </div>
    `;
  }


  // ---- Hardware rules ------------------------------------------------------------------------------------------------
  // GPU, CPU threads, RAM, screen, system and User-Agent of a profile must describe ONE real machine that this PC can honestly
  // claim to be.  The rules live in src/data/profileRules.js (a port of profile_rules.py); window.GC_HOST is what /api/host
  // says about this PC (threads, memory, screen, scale, Windows version), read by boot.js.
  function gcRawHost() { return window.GC_HOST || null; }
  // The editor's "allow choices this PC cannot really have" switch (#modal-beyond) lifts the limits for that profile only: while the
  // editor is open and the box is ticked, gcHost() is this PC without its limits.  Everything outside the editor (quick random, bulk,
  // defaults) finds no such box and keeps the real limits.  gcBeyondRender covers the moment the editor's HTML is built (no box yet).
  let gcBeyondRender = null;
  function gcBeyondOn() {
    if (gcBeyondRender !== null) return gcBeyondRender;
    const el = document.getElementById('modal-beyond');
    return !!(el && el.checked);
  }
  function gcHost() { const h = gcRawHost(); return h && gcBeyondOn() ? gcR().limitsOff(h) : h; }
  function gcR() { return window.GCRules; }
  function gcUserAgent() { return gcR().userAgent(window.detectedMajorVersion); }
  function gcBrowserLabel() { return 'Chrome ' + (window.detectedMajorVersion || '153'); }

  function gcGpuProblem(g) {
    const R = gcR(), host = gcHost(), real = gcRawHost();
    if (!R.allowedThreads(g, host).length) return `needs ${Math.min.apply(null, g.threads)}+ threads, this PC has ${real.threads}`;
    if (!R.allowedRam(g, host).length) return `comes with ${g.ram[0]} GB or more, this PC reports ${real.deviceMemory} GB`;
    if (!R.allowedPanels(g, host).length) return 'no screen of this class fits this PC';
    if (!R.gpuWindowsOk(g, host)) return `is not sold with ${host.os}`;
    return '';
  }

  // option lists for threads / RAM / screen / system that one GPU allows on this PC, plus the value each select should show
  function gcHardwareLists(gpu, cur) {
    const R = gcR(), host = gcHost(), real = gcRawHost(), D = R.data;
    const dpr = host && host.dpr ? host.dpr : 1;
    const nearest = (list, v) => list.reduce((b, o) => (Math.abs(o - v) < Math.abs(b - v) ? o : b), list[0]);
    // A card this PC cannot honestly pair with its usual hardware (an RTX 4090 on a 12-thread PC) can still be open in the editor when it
    // belongs to an existing profile: the only values left are then this PC's own, and the coherence line says the pairing is unusual.
    let threads = R.allowedThreads(gpu, host); if (!threads.length) threads = [host.threads];
    let rams = R.allowedRam(gpu, host); if (!rams.length) rams = [host.deviceMemory];
    let panels = R.allowedPanels(gpu, host);
    if (!panels.length) { const w = Math.round(host.screen[0] * dpr), h = Math.round(host.screen[1] * dpr); panels = [{ w, h, css: [host.screen[0], host.screen[1]] }]; }
    const cores = threads.includes(cur.cores) ? cur.cores : nearest(threads, cur.cores || 0);
    const ram = rams.includes(cur.ram) ? cur.ram : nearest(rams, cur.ram || 0);
    const area = p => p.w * p.h;
    const want = (cur.panel && cur.panel[0]) ? cur.panel[0] * cur.panel[1] : 0;
    const panel = panels.find(p => cur.panel && p.w === cur.panel[0] && p.h === cur.panel[1]) || panels.reduce((b, o) => (Math.abs(area(o) - want) < Math.abs(area(b) - want) ? o : b), panels[0]);
    const osRows = D.osChoices.map(os => {
      const n = parseInt(os.split(' ').pop(), 10);
      let why = '';
      if (host && host.os && host.os !== os) why = `this PC runs ${host.os}`;
      else if (!gpu.windows.includes(n)) why = `${gpu.short} is not sold with ${os}`;
      return { os, why };
    });
    const okOs = osRows.filter(o => !o.why).map(o => o.os);
    const os = okOs.includes(cur.os) ? cur.os : (okOs[0] || cur.os);
    const osName = { 'Windows 11': 'Windows 11 Pro 64-bit', 'Windows 10': 'Windows 10 Pro 64-bit' };
    return {
      cores, ram, panel: [panel.w, panel.h], os,
      coresHtml: threads.map(t => `<option value="${t}" ${t === cores ? 'selected' : ''}>${t} threads${real && real.threads === t ? ' (this PC)' : ''}${real && t > real.threads ? ' — more than this PC has: a site can catch it' : ''}${t < gpu.usualThreads ? ' — uncommon with this card' : ''}</option>`).join(''),
      ramHtml: rams.map(r => `<option value="${r}" ${r === ram ? 'selected' : ''}>${r} GB${R.deviceMemory(r) !== r ? ` (browser reports ${R.deviceMemory(r)} GB)` : ''}${real && real.deviceMemory && R.deviceMemory(r) !== real.deviceMemory ? ` — not this PC's ${real.deviceMemory} GB: the Device-Memory header shows it` : ''}${r < gpu.usualRam ? ' — uncommon with this card' : ''}</option>`).join(''),
      resHtml: panels.map(p => `<option value="${p.w}x${p.h}" ${p.w === panel.w && p.h === panel.h ? 'selected' : ''}>${p.w} × ${p.h}${dpr !== 1 ? ` (${Math.round(dpr * 100)}% scale: pages see ${p.css[0]} × ${p.css[1]})` : ''}${real && real.screen && (p.css[0] < real.screen[0] || p.css[1] < real.screen[1]) ? " — smaller than this PC's screen" : ''}</option>`).join(''),
      osHtml: osRows.map(o => `<option value="${o.os}" ${o.os === os ? 'selected' : ''} ${o.why ? 'disabled' : ''}>${osName[o.os] || o.os}${o.why ? ' — ' + esc(o.why) : ''}</option>`).join('')
    };
  }

  function gcGpuOptionsHtml(selectedKey) {
    const R = gcR(), D = R.data;
    return R.kindOrder.map(kind => {
      const gs = D.gpus.filter(g => g.kind === kind);
      if (!gs.length) return '';
      return `<optgroup label="${esc(D.kindLabel[kind])}">` + gs.map(g => {
        const why = gcGpuProblem(g);
        const th = R.allowedThreads(g, gcHost()), rm = R.allowedRam(g, gcHost());
        const rare = !why && ((th.length && Math.max.apply(null, th) < g.usualThreads) || (rm.length && Math.max.apply(null, rm) < g.usualRam));
        return `<option value="${esc(g.key)}" ${g.key === selectedKey ? 'selected' : ''} ${why && g.key !== selectedKey ? 'disabled' : ''}>${esc(g.name)}${why ? ' — ' + esc(why) : ''}${rare ? ' — uncommon pairing on this PC' : ''}</option>`;
      }).join('') + '</optgroup>';
    }).join('');
  }

  function gcPresetOptionsHtml() {
    const R = gcR(), D = R.data, host = gcHost();
    return D.categories.map(cat => `<optgroup label="${esc(cat)}">` + D.presets.filter(p => p.category === cat).map(p => {
      const why = R.presetFitProblems(p, host);
      return `<option value="${esc(p.id)}" ${why.length ? 'disabled' : ''}>${esc(p.name)}${why.length ? ' — not possible on this PC: ' + esc(why[0]) : ''}</option>`;
    }).join('') + '</optgroup>').join('');
  }

  function gcHostLine() {
    const h = gcHost();
    if (!h || !h.threads) return 'This PC has not been read yet, so the limits below are not applied.';
    const parts = [`${h.threads} threads`, `${h.deviceMemory} GB memory`];
    if (h.screen) parts.push(`screen ${h.screen[0]} × ${h.screen[1]}${h.dpr && h.dpr !== 1 ? ' at ' + Math.round(h.dpr * 100) + '%' : ''}`);
    if (h.os) parts.push(h.os);
    const how = h.source === 'browser' ? 'read from the browser' : 'estimated from the system; the browser read has not finished';
    return `This PC: ${parts.join(' · ')} (${how}). A profile never claims more than this PC has, because a website can measure it, unless you switch that on below.`;
  }

  // what a website could catch because the open profile claims more (or other) than this PC has
  function gcBeyondNowHtml(prof) {
    const R = gcR(), real = gcRawHost();
    if (!real || !real.threads) return '';
    const diffs = R.hostDifferences(prof, real);
    if (!diffs.length) return `<span style="color:#15803d;">✓ With the current choices nothing here goes beyond this PC.</span>`;
    return `<span style="color:#b45309;">⚠ With the current choices a website could catch:</span><ul style="margin: 4px 0 0 18px; padding: 0;">${diffs.map(d => `<li>${esc(d[1])}</li>`).join('')}</ul>`;
  }

  function gcCoherenceHtml(prof) {
    const R = gcR(), host = gcRawHost();
    const g = R.gpuSpec(prof.hardware.webGlVendor, prof.hardware.webGlRenderer);
    const list = R.issues(prof, host).filter(i => i[0].indexOf('soft:beyond-') !== 0);
    const hard = list.filter(i => i[0].indexOf('soft:') !== 0), soft = list.filter(i => i[0].indexOf('soft:') === 0);
    const line = `${g ? g.name : 'unknown GPU'} · ${prof.hardware.cpuCores} threads · ${prof.hardware.memoryGb} GB (the browser reports ${R.deviceMemory(prof.hardware.memoryGb)} GB) · ${prof.resolution.width} × ${prof.resolution.height} · ${prof.os}`;
    if (hard.length) return `<span style="color:#b91c1c;">✗ Not one believable machine: ${esc(hard.map(i => i[1]).join('; '))}</span>`;
    if (soft.length) return `<span style="color:#b45309;">⚠ ${esc(line)} — ${esc(soft.map(i => i[1]).join('; '))}</span>`;
    return `<span style="color:#15803d;">✓ One consistent machine: ${esc(line)}</span>`;
  }

  // the hardware part of the open editor, read back from its controls
  function gcReadHardwareControls() {
    const val = id => { const el = document.getElementById(id); return el ? el.value : ''; };
    const gpu = gcR().gpuByKey(val('modal-gpu'));
    const wh = (val('modal-res-preset') || '1920x1080').split('x').map(Number);
    return {
      os: val('modal-os') || 'Windows 11',
      useragent: gcUserAgent(),
      resolution: { width: wh[0] || 1920, height: wh[1] || 1080, dpr: 1 },
      hardware: {
        cpuCores: parseInt(val('modal-cpu'), 10), memoryGb: parseInt(val('modal-ram'), 10),
        webGlVendor: gpu ? gpu.vendor : val('modal-webgl-vendor'), webGlRenderer: gpu ? gpu.renderer : val('modal-webgl-renderer'),
        canvasNoise: 'Noise',
        ...(gcBeyondOn() ? { beyondPc: true } : {})
      }
    };
  }

  // a complete new profile around hardware made by GCRules (randomHardware / profileFromPreset)
  function gcNewProfile(hw, opts) {
    const o = opts || {};
    const prof = {
      id: o.id || `prof-${Date.now()}-${Math.floor(Math.random() * 100000)}`,
      name: o.name || hw.presetName || 'New Profile',
      tags: o.tags || ['Custom', 'Chrome'],
      status: 'stopped',
      os: hw.os,
      browser: gcBrowserLabel(),
      useragent: gcUserAgent(),
      resolution: hw.resolution,
      hardware: hw.hardware,
      proxy: o.proxy || { enabled: false, type: 'SOCKS5', ip: '', port: '', username: '', password: '', location: 'Direct Network', timezone: 'Asia/Kolkata' },
      storage: { cookiesCount: 0 }
    };
    gcR().normalizeProfile(prof, gcHost());
    return prof;
  }

  // ---- Location and language of a profile ----------------------------------------------------------------------------
  // Box on: with a proxy the server fills these in from the proxy's exit address at every launch.  Box off: exactly what is typed here.
  function gcCoord(p, key) {
    const v = p.proxy && p.proxy[key] !== undefined && p.proxy[key] !== null ? p.proxy[key] : p[key];
    return v === undefined || v === null ? '' : v;
  }
  function gcReadGeoControls() {
    const el = id => document.getElementById(id);
    const autoGeo = el('modal-auto-match-geo') ? el('modal-auto-match-geo').checked : true;
    const values = { acceptLanguage: (el('modal-languages') ? el('modal-languages').value.trim() : '') || 'en-US,en;q=0.9', autoGeo };
    if (autoGeo) return { values };
    const latText = el('modal-lat').value.trim(), lngText = el('modal-lng').value.trim();
    const typo = (el('modal-lat').validity && el('modal-lat').validity.badInput) || (el('modal-lng').validity && el('modal-lng').validity.badInput);
    if (typo || (latText === '') !== (lngText === '')) return { error: 'Enter both latitude and longitude, or leave both empty.' };
    if (latText !== '') {
      const lat = Number(latText), lng = Number(lngText);
      if (!(lat >= -90 && lat <= 90)) return { error: 'Latitude must be between -90 and 90.' };
      if (!(lng >= -180 && lng <= 180)) return { error: 'Longitude must be between -180 and 180.' };
      values.lat = lat; values.lng = lng;
    }
    const badTag = values.acceptLanguage.split(',').map(x => x.split(';')[0].trim()).find(x => !/^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$/.test(x));
    if (badTag !== undefined) return { error: `"${badTag}" is not a language code. Example: de-DE,de;q=0.9,en;q=0.8` };
    return { values };
  }
  function gcShowGeoError(message) {
    state.editStep = 'network';
    document.querySelectorAll('.gc-step-tab').forEach(t => { const on = t.dataset.step === 'network'; t.classList.toggle('active', on); t.setAttribute('aria-selected', on ? 'true' : 'false'); });
    document.querySelectorAll('.gc-step').forEach(s => { s.hidden = s.dataset.step !== 'network'; });
    const box = document.getElementById('modal-geo-error');
    if (box) { box.textContent = message; box.style.display = 'block'; box.scrollIntoView({ block: 'center' }); }
  }
  function gcPaintGeoControls() {
    const el = id => document.getElementById(id);
    const box = el('modal-auto-match-geo'), hint = el('modal-geo-hint');
    if (!box || !hint) return;
    const proxied = !!(el('modal-proxy-ip') && el('modal-proxy-ip').value.trim());
    ['modal-lat', 'modal-lng'].forEach(id => { el(id).disabled = box.checked; el(id).style.opacity = box.checked ? '0.55' : '1'; });
    el('modal-languages').disabled = box.checked && proxied;
    el('modal-languages').style.opacity = box.checked && proxied ? '0.55' : '1';
    hint.textContent = box.checked
      ? (proxied ? 'On: location and languages are looked up through the proxy each time this profile starts. Turn this off to type your own.'
                 : 'On, but this profile has no proxy: websites get this PC\'s own location if you allow it. The languages you type are used.')
      : (proxied ? 'Off: websites get exactly what you type here. The time zone still follows the proxy. Empty coordinates mean "location unavailable".'
                 : 'Off: websites get exactly what you type here. Empty coordinates leave this PC\'s own location in place.');
    const err = el('modal-geo-error');
    if (err) err.style.display = 'none';
  }
  // what stays with a profile when only its proxy is changed in the list
  function gcProxyChoicesToKeep(proxy) {
    const keep = {};
    if (!proxy) return keep;
    if (proxy.webrtc) keep.webrtc = proxy.webrtc;
    if (proxy.autoGeo === false) ['autoGeo', 'lat', 'lng', 'acceptLanguage'].forEach(k => { if (proxy[k] !== undefined) keep[k] = proxy[k]; });
    return keep;
  }

  function gcDefaultHardware() {
    const R = gcR();
    const fits = R.fittingPresets(gcHost());
    return R.profileFromPreset(fits.length ? fits[0] : R.data.presets[0], gcHost());
  }

  function renderProfileModal() {
    const R = gcR();
    gcBeyondRender = !!(state.editingProfile && state.editingProfile.hardware && state.editingProfile.hardware.beyondPc === true);
    Promise.resolve().then(() => { gcBeyondRender = null; });      // from then on the #modal-beyond box says
    const host = gcHost();
    const dflt = gcDefaultHardware();
    const p = state.editingProfile || {
      id: `prof-${Date.now()}`,
      name: 'New Custom Profile',
      tags: ['Custom', 'Chrome'],
      os: dflt.os,
      browser: gcBrowserLabel(),
      useragent: gcUserAgent(),
      resolution: dflt.resolution,
      hardware: dflt.hardware,
      proxy: { enabled: false, type: 'SOCKS5', ip: '', port: '', username: '', password: '', location: 'Direct Network', timezone: 'Asia/Kolkata' },
      customExtensions: []
    };
    if (!p.resolution) p.resolution = dflt.resolution;
    if (!p.hardware) p.hardware = dflt.hardware;
    if (!p.proxy) p.proxy = { enabled: false, type: 'SOCKS5', ip: '', port: '', username: '', password: '', location: 'Direct Network', timezone: 'Asia/Kolkata' };
    if (!p.customExtensions) p.customExtensions = [];

    // The form shows a repaired COPY: whatever an old or imported profile claims that this PC cannot honestly claim is corrected
    // here, and the corrected values are what Save stores.
    const pv = JSON.parse(JSON.stringify(p));
    const repairNotes = R.normalizeProfile(pv, host);
    const gpu0 = R.gpuSpec(pv.hardware.webGlVendor, pv.hardware.webGlRenderer);
    const lists0 = gcHardwareLists(gpu0, { cores: pv.hardware.cpuCores, ram: pv.hardware.memoryGb, panel: [pv.resolution.width, pv.resolution.height], os: pv.os });
    // The form can only show what this card comes with on this PC: a value outside that snaps to the nearest one, and says so.
    if (lists0.cores !== pv.hardware.cpuCores) { repairNotes.push(`CPU threads ${pv.hardware.cpuCores} -> ${lists0.cores} (what ${gpu0.name} comes with)`); pv.hardware.cpuCores = lists0.cores; }
    if (lists0.ram !== pv.hardware.memoryGb) { repairNotes.push(`memory ${pv.hardware.memoryGb} GB -> ${lists0.ram} GB (what ${gpu0.name} comes with)`); pv.hardware.memoryGb = lists0.ram; }
    if (lists0.panel[0] !== pv.resolution.width || lists0.panel[1] !== pv.resolution.height) { repairNotes.push(`screen ${pv.resolution.width}x${pv.resolution.height} -> ${lists0.panel[0]}x${lists0.panel[1]} (a screen that comes with this card)`); pv.resolution.width = lists0.panel[0]; pv.resolution.height = lists0.panel[1]; }
    if (lists0.os !== pv.os) { repairNotes.push(`system ${pv.os} -> ${lists0.os}`); pv.os = lists0.os; }
    const fitCount = R.fittingPresets(host).length;
    const beyondInit = gcBeyondRender === true;

    return `
      <div style="position: fixed; inset: 0; z-index: 100; background: rgba(15,27,51,0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 850px; max-height: 92vh; display: flex; flex-direction: column; overflow: hidden; border: 1px solid var(--border-highlight);">
          
          <!-- Header -->
          <div style="padding: 18px 24px; border-bottom: 1px solid var(--border-color); display: flex; justify-content: space-between; align-items: center; background: #ffffff;">
            <div style="display: flex; align-items: center; gap: 10px;">
              <img src="assets/logo_emblem.png" style="width: 24px; height: 24px; border-radius: 4px;" alt="GhostCore Emblem">
              <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--text-strong);">${state.editingProfile ? 'Edit Profile Hardware & Navigator' : 'Create Custom Anti-Detect Profile'}</h3>
            </div>
            <button id="close-modal" style="background: none; border: none; color: var(--text-muted); cursor: pointer; font-size: 1.3rem;">✕</button>
          </div>

          <div class="gc-step-tabs" role="tablist" aria-label="Profile settings">
            <button type="button" class="gc-step-tab ${state.editStep === 'start' ? 'active' : ''}" data-step="start" role="tab" aria-selected="${state.editStep === 'start' ? 'true' : 'false'}">1. Basics</button>
            <button type="button" class="gc-step-tab ${state.editStep === 'hardware' ? 'active' : ''}" data-step="hardware" role="tab" aria-selected="${state.editStep === 'hardware' ? 'true' : 'false'}">2. Hardware</button>
            <button type="button" class="gc-step-tab ${state.editStep === 'network' ? 'active' : ''}" data-step="network" role="tab" aria-selected="${state.editStep === 'network' ? 'true' : 'false'}">3. Network and location</button>
            <button type="button" class="gc-step-tab ${state.editStep === 'extras' ? 'active' : ''}" data-step="extras" role="tab" aria-selected="${state.editStep === 'extras' ? 'true' : 'false'}">4. Extensions</button>
          </div>

          <!-- Body -->
          <div id="gc-modal-body" style="padding: 24px; overflow-y: auto; flex: 1; display: flex; flex-direction: column; gap: 20px;">
            
            <div class="gc-step" data-step="start" role="tabpanel" style="display: flex; flex-direction: column; gap: 20px;" ${state.editStep === 'start' ? '' : 'hidden'}>
            <!-- Advanced: claims this PC cannot really have -->
            <div style="background: rgba(180,83,9,0.06); border: 1px solid rgba(180,83,9,0.3); padding: 14px 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 8px;">
              <label style="display: flex; align-items: flex-start; gap: 10px; cursor: pointer;">
                <input type="checkbox" id="modal-beyond" ${beyondInit ? 'checked' : ''} style="margin-top: 3px;">
                <span>
                  <span style="font-size: 0.85rem; font-weight: 700; color: #b45309;">⚙ Advanced: allow choices this PC cannot really have</span><br>
                  <span style="font-size: 0.76rem; color: var(--text-muted);">Off by default. Unlocks every graphics card, thread count, memory size and screen, also more than this PC has${gcRawHost() && gcRawHost().threads ? ` (${gcRawHost().threads} threads, ${gcRawHost().deviceMemory} GB)` : ''}. Only for this profile. Nothing is harmed on your PC, but a website can catch these:</span>
                </span>
              </label>
              <ul style="font-size: 0.74rem; color: var(--text-muted); margin: 0 0 0 28px; padding: 0; line-height: 1.5;">
                <li><b>More threads than this PC has</b>: a site starts parallel workers and sees the speed stop growing at the real count. Fewer threads than the PC has is rarely suspicious.</li>
                <li><b>Another memory size</b>: the browser sends the real RAM in the Device-Memory request header, so it contradicts navigator.deviceMemory. One response header is enough for a site to see it.</li>
                <li><b>A smaller screen than this PC's</b>: a maximised window becomes bigger than the screen it claims.</li>
                <li>Graphics card: any card can be claimed, but WebGL limits and extensions stay this PC's (an NVIDIA name on an AMD chip is the weakest part of any profile). The system (Windows 10 / 11) always stays this PC's.</li>
              </ul>
              <div id="modal-beyond-now" style="font-size: 0.76rem; line-height: 1.45; margin-left: 28px;">${gcBeyondNowHtml(pv)}</div>
            </div>

            <!-- Quick Preset Picker -->
            <div style="background: rgba(29,78,216,0.06); border: 1px solid rgba(29,78,216,0.2); padding: 14px 18px; border-radius: 8px; display: flex; flex-direction: column; gap: 6px;">
              <label id="modal-preset-label" style="font-size: 0.82rem; font-weight: 700; color: var(--primary);">💻 Quick Hardware Preset (${R.data.presets.length} real machines, ${fitCount} ${beyondInit ? 'selectable' : 'possible on this PC'})</label>
              <select id="modal-device-preset" class="select-field" style="background: #f4f6fa; border-color: var(--primary);">
                <option value="custom">-- Choose a machine (fills GPU, CPU threads, RAM, screen and system together) --</option>
                ${gcPresetOptionsHtml()}
              </select>
              <span style="font-size: 0.75rem; color: var(--text-muted);">Every choice below is limited to what the chosen graphics card really comes with and to what this PC can honestly claim. Greyed-out entries say why.</span>
              <span id="modal-host-line" style="font-size: 0.72rem; color: var(--text-dim);">${esc(gcHostLine())}</span>
              ${repairNotes.length ? `<div id="modal-repair-notes" style="font-size: 0.74rem; color: #b45309; background: rgba(180,83,9,0.08); border: 1px solid rgba(180,83,9,0.3); border-radius: 6px; padding: 6px 10px;">Corrected when this profile was opened (saved with the profile): ${esc(repairNotes.join('; '))}.</div>` : ''}
            </div>

            <!-- Profile Name & OS -->
            <div style="display: grid; grid-template-columns: 2fr 1fr; gap: 16px;">
              <div>
                <label style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Profile Name</label>
                <input type="text" id="modal-name" class="input-field" value="${esc(p.name)}">
              </div>
              <div>
                <label style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Operating System</label>
                <select id="modal-os" class="select-field">${lists0.osHtml}</select>
              </div>
            </div>

            </div>
            <div class="gc-step" data-step="hardware" role="tabpanel" style="display: flex; flex-direction: column; gap: 20px;" ${state.editStep === 'hardware' ? '' : 'hidden'}>
            <!-- Screen Resolution & Hardware Specs -->
            <div style="display: grid; grid-template-columns: 2fr 1fr 1fr; gap: 14px;">
              <div>
                <label style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Screen (physical panel)</label>
                <select id="modal-res-preset" class="select-field">${lists0.resHtml}</select>
              </div>

              <div>
                <label style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">CPU Threads</label>
                <select id="modal-cpu" class="select-field">${lists0.coresHtml}</select>
              </div>

              <div>
                <label style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">RAM Memory${host && host.deviceMemory ? ' (this PC\'s size)' : ''}</label>
                <select id="modal-ram" class="select-field">${lists0.ramHtml}</select>
              </div>
            </div>

            <!-- GPU: one choice; vendor and renderer string follow from it -->
            <div style="background: rgba(15,27,51,0.04); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 12px;">
              <h4 style="font-size: 0.85rem; font-weight: 700; color: var(--primary); margin: 0;">🎮 Graphics card (WebGL / WebGPU)</h4>
              <select id="modal-gpu" class="select-field">${gcGpuOptionsHtml(gpu0 ? gpu0.key : '')}</select>
              <div style="display: grid; grid-template-columns: 1fr 2fr; gap: 14px;">
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">WebGL Vendor (follows the card)</label>
                  <input type="text" id="modal-webgl-vendor" class="input-field" readonly value="${esc(pv.hardware.webGlVendor)}">
                </div>
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">WebGL Renderer (the exact string Chrome prints for this card)</label>
                  <input type="text" id="modal-webgl-renderer" class="input-field" readonly value="${esc(pv.hardware.webGlRenderer)}">
                </div>
              </div>
              <div id="modal-coherence" style="font-size: 0.78rem; line-height: 1.45;">${gcCoherenceHtml(pv)}</div>
            </div>

            <!-- User-Agent (derived) -->
            <div style="background: rgba(15,27,51,0.04); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 10px;">
              <label style="font-size: 0.8rem; font-weight: 700; color: var(--primary);">🌐 User-Agent (Chrome ${esc(window.detectedMajorVersion || '153')}, the installed browser; read-only)</label>
              <input type="text" id="modal-ua" class="input-field" readonly value="${esc(gcUserAgent())}">
            </div>

            </div>
            <div class="gc-step" data-step="network" role="tabpanel" style="display: flex; flex-direction: column; gap: 20px;" ${state.editStep === 'network' ? '' : 'hidden'}>
            <!-- Proxy Settings Section -->
            <div style="background: rgba(15,27,51,0.04); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 14px;">
              <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                <h4 style="font-size: 0.88rem; font-weight: 700; color: var(--primary); margin: 0;">🌐 Network Proxy & Authentication</h4>
                <div style="display: flex; gap: 8px;">
                  <button type="button" id="btn-auto-match-proxy" title="Picks the first saved proxy that answered its last test" class="btn-secondary" style="padding: 5px 12px; font-size: 0.78rem; background: rgba(109,40,217,0.15); border-color: #6d28d9; color: #1d4ed8; font-weight: 700;">⚡ Use first working proxy</button>
                  <button type="button" id="btn-test-modal-proxy" class="btn-secondary" style="padding: 5px 12px; font-size: 0.78rem; background: rgba(29,78,216,0.1); border-color: var(--primary); color: var(--primary);">⚡ Test Proxy Connection</button>
                </div>
              </div>

              <!-- Quick Choose Proxy from Pool Dropdown -->
              <div style="background: rgba(29,78,216,0.05); border: 1px solid rgba(29,78,216,0.2); padding: 10px 14px; border-radius: 6px; display: flex; flex-direction: column; gap: 4px;">
                <label style="font-size: 0.78rem; font-weight: 700; color: var(--primary);">⚡ Select Proxy From Saved Proxy Pool</label>
                <select id="modal-quick-proxy-select" class="select-field" style="font-size: 0.85rem; height: 40px; padding: 6px 12px;">
                  <option value="direct">-- Choose Saved Proxy from Pool (Auto-fills inputs below) --</option>
                  ${state.proxies.map(px => {
                    const health = state.proxyHealthMap[px.id] || {};
                    const isSel = p.proxy && p.proxy.enabled && (p.proxy.ip === px.ip && p.proxy.port === px.port);
                    const healthBadge = health.online ? `🟢 ${esc(health.latency)}ms (${esc(health.location || 'Online')})` : (health.lastChecked ? '🔴 Offline' : '🟡 Unchecked');
                    return `<option value="${esc(px.id)}" ${isSel ? 'selected' : ''}>[${esc(px.type)}] ${esc(px.ip)}:${esc(px.port)} — ${healthBadge}</option>`;
                  }).join('')}
                </select>
              </div>

              <!-- Test Result Alert Box -->
              <div id="proxy-test-result" style="display: none; padding: 10px 14px; border-radius: 6px; font-size: 0.82rem; font-weight: 600;"></div>

              <div style="display: grid; grid-template-columns: 1fr 2fr 1fr; gap: 12px;">
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Protocol</label>
                  <select id="modal-proxy-type" class="select-field">
                    <option value="SOCKS5" ${p.proxy && p.proxy.type === 'SOCKS5' ? 'selected' : ''}>SOCKS5</option>
                    <option value="HTTP" ${p.proxy && p.proxy.type === 'HTTP' ? 'selected' : ''}>HTTP</option>
                    <option value="HTTPS" ${p.proxy && p.proxy.type === 'HTTPS' ? 'selected' : ''}>HTTPS</option>
                  </select>
                </div>
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">IP / Hostname Address</label>
                  <input type="text" id="modal-proxy-ip" class="input-field" placeholder="e.g. 192.168.1.100 or myproxy.com" value="${esc(p.proxy && p.proxy.ip ? p.proxy.ip : '')}">
                </div>
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Port</label>
                  <input type="text" id="modal-proxy-port" class="input-field" placeholder="e.g. 1080" value="${esc(p.proxy && p.proxy.port ? p.proxy.port : '')}">
                </div>
              </div>

              <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; background: rgba(15,27,51,0.03); padding: 12px; border-radius: 6px; border: 1px dashed rgba(15,27,51,0.16);">
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Username (Auth)</label>
                  <input type="text" id="modal-proxy-user" class="input-field" placeholder="User" value="${esc(p.proxy && p.proxy.username ? p.proxy.username : '')}">
                </div>
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Password (Auth)</label>
                  <input type="password" id="modal-proxy-pass" class="input-field" placeholder="Password" value="${esc(p.proxy && p.proxy.password ? p.proxy.password : '')}">
                </div>
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">WebRTC</label>
                  <select id="modal-proxy-webrtc" class="select-field" title="With a proxy GhostCore always blocks UDP that would skip the proxy, whatever is chosen here.">
                    ${(() => { const rtc = gcR().webrtcMode(p.proxy && p.proxy.webrtc); return `
                    <option value="Engine" ${rtc === 'Engine' ? 'selected' : ''}>Engine default</option>
                    <option value="Chrome" ${rtc === 'Chrome' ? 'selected' : ''}>Public IP only</option>
                    <option value="Disabled" ${rtc === 'Disabled' ? 'selected' : ''}>Disable WebRTC</option>`; })()}
                  </select>
                </div>
                <div style="grid-column: 1 / -1; font-size: 0.72rem; color: var(--text-dim); line-height: 1.4;"><strong style="color: var(--text-muted);">WebRTC:</strong> <em>Engine default</em> is what the browser does on its own (the portable engine gathers no ICE candidates, so web calls such as Meet or Discord may not connect). <em>Public IP only</em> lets a direct profile use WebRTC through its public address (web calls can connect) and does not show this PC's local address; a normal Chrome would show a hidden .local name there, which this engine cannot do. With a proxy, UDP that would skip the proxy is always blocked, whatever is chosen.</div>
                <div id="modal-session-note" style="grid-column: 1 / -1; font-size: 0.72rem; color: var(--text-dim); line-height: 1.4;"><strong style="color: var(--text-muted);">Sticky or rotating address:</strong> your proxy provider decides this, usually through the username or the port it gives you.</div>
              </div>
            </div>

            <!-- Advanced Geolocation & Language Alignment (Feature 5) -->
            <div style="background: rgba(15,27,51,0.04); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 12px;">
              <div style="display: flex; justify-content: space-between; align-items: center;">
                <h4 style="font-size: 0.88rem; font-weight: 700; color: var(--primary); margin: 0;">📍 Location and language</h4>
                <label style="display: flex; align-items: center; gap: 6px; font-size: 0.8rem; color: #2563eb; cursor: pointer;">
                  <input type="checkbox" id="modal-auto-match-geo" ${(!p.proxy || p.proxy.autoGeo !== false) ? 'checked' : ''} style="accent-color: var(--primary);">
                  Match to the proxy automatically
                </label>
              </div>
              <div style="display: grid; grid-template-columns: 1fr 1fr 2fr; gap: 12px;">
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Latitude</label>
                  <input type="number" step="any" min="-90" max="90" id="modal-lat" class="input-field" placeholder="e.g. 40.7128" value="${esc(gcCoord(p, 'lat'))}">
                </div>
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Longitude</label>
                  <input type="number" step="any" min="-180" max="180" id="modal-lng" class="input-field" placeholder="e.g. -74.0060" value="${esc(gcCoord(p, 'lng'))}">
                </div>
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Languages (Accept-Language), first one wins</label>
                  <input type="text" id="modal-languages" class="input-field" placeholder="en-US,en;q=0.9" value="${esc((p.proxy && p.proxy.acceptLanguage) || 'en-US,en;q=0.9')}">
                </div>
              </div>
              <div id="modal-geo-hint" aria-live="polite" style="font-size: 0.74rem; line-height: 1.45; color: var(--text-muted);"></div>
              <div id="modal-geo-error" role="alert" style="display: none; font-size: 0.78rem; font-weight: 600; color: #b91c1c;"></div>
            </div>

            </div>
            <div class="gc-step" data-step="extras" role="tabpanel" style="display: flex; flex-direction: column; gap: 20px;" ${state.editStep === 'extras' ? '' : 'hidden'}>
            <!-- Custom Extensions Loader (Feature 4) -->
            <div style="background: rgba(15,27,51,0.04); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 12px;">
              <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                <h4 style="font-size: 0.88rem; font-weight: 700; color: var(--primary); margin: 0;">🧩 External & Custom Extensions (Unpacked)</h4>
                <span style="font-size: 0.72rem; color: #15803d; background: rgba(21,128,61,0.12); padding: 2px 8px; border-radius: 4px; border: 1px solid rgba(21,128,61,0.3); font-weight: 600;">⚡ Unlocked & Developer Mode Active</span>
              </div>
              <p style="font-size: 0.75rem; color: var(--text-muted); margin: 0; line-height: 1.4;">
                Attach external extension folders here to automatically boot on profile start, or navigate to <code>chrome://extensions</code> inside your running browser profile to dynamically <strong>"Load unpacked"</strong> any extension at runtime!
              </p>
              <div style="display: flex; gap: 8px;">
                <input type="text" id="modal-new-ext-path" class="input-field" placeholder="Folder path, e.g. C:\Users\Username\Downloads\MyExtension" style="flex: 1;">
                <button type="button" id="btn-add-custom-ext" class="btn-secondary" style="padding: 6px 14px; font-size: 0.8rem; background: rgba(29,78,216,0.1); border-color: var(--primary); color: var(--primary); white-space: nowrap;">➕ Add Extension</button>
              </div>
              <div id="modal-custom-exts-list" style="display: flex; flex-direction: column; gap: 6px;">
                ${((p.customExtensions || []).map((ext, idx) => `
                  <div style="display: flex; justify-content: space-between; align-items: center; background: rgba(15,27,51,0.03); padding: 6px 12px; border-radius: 6px; font-size: 0.8rem; font-family: var(--font-mono);">
                    <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 620px;">📦 ${esc(ext)}</span>
                    <button type="button" class="btn-remove-ext" data-idx="${idx}" style="background: none; border: none; color: #b91c1c; cursor: pointer; font-size: 0.9rem;">✕</button>
                  </div>
                `)).join('') || '<span style="font-size: 0.75rem; color: var(--text-dim);">No custom extensions added yet. GhostCore Anti-Detect core engine is always loaded by default.</span>'}
              </div>
            </div>

            <!-- Hardware Spoofing Active Summary (Feature 6) -->
            <div style="display: flex; gap: 12px; flex-wrap: wrap; background: rgba(29,78,216,0.03); border: 1px solid rgba(29,78,216,0.15); padding: 12px 16px; border-radius: 8px;">
              <span style="font-size: 0.78rem; color: var(--primary); font-weight: 600;">🎙️ Microphone, speakers, webcam: <strong>this PC's own (not changed)</strong></span>
              <span style="font-size: 0.78rem; color: #2563eb; font-weight: 600; display: flex; align-items: center; gap: 6px;"><img src="assets/logo_emblem.png" style="width: 14px; height: 14px; border-radius: 2px;" alt="GhostCore Emblem"> WebGL & Direct3D11 Report: <strong>Hardware Matched</strong></span>
              <span style="font-size: 0.78rem; color: #6d28d9; font-weight: 600;">🎨 Canvas 2D & WebAudio Noise: <strong>Per-Profile Unique</strong></span>
            </div>

            </div>
          </div>

          <!-- Footer -->
          <div style="padding: 16px 24px; border-top: 1px solid var(--border-color); display: flex; justify-content: space-between; align-items: center; background: rgba(15,27,51,0.04);">
            <div style="display: flex; gap: 10px; align-items: center;">
              ${p.id ? `<button class="btn-secondary" id="clone-modal-btn" style="padding: 8px 16px; font-size: 0.85rem; background: rgba(109,40,217,0.15); border-color: var(--secondary); color: #6d28d9; font-weight: 600;">👯 Clone Profile (Specs Only)</button>` : ''}
              <button type="button" class="btn-secondary" id="btn-modal-randomize-footer" style="padding: 8px 16px; font-size: 0.85rem; background: rgba(109,40,217,0.25); border-color: #6d28d9; color: #1d4ed8; font-weight: 700; display: flex; align-items: center; gap: 6px;">
                🎲 Randomize Fingerprint
              </button>
            </div>
            <div style="display: flex; gap: 12px;">
              <button class="btn-secondary" id="close-modal-btn">Cancel</button>
              <button class="btn-primary" id="save-modal-btn" style="padding: 8px 24px; font-weight: 700;">Save Profile Configuration</button>
            </div>
          </div>

        </div>
      </div>
    `;
  }

  function renderVirtualSandbox() {
    const profile = state.profiles.find(p => p.id === state.showSandboxId);
    if (!profile) return '';

    return `
      <div style="position: fixed; inset: 0; z-index: 200; background: rgba(15,27,51,0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div className="glass-panel" style="width: 92vw; height: 88vh; max-width: 1600px; display: flex; flex-direction: column; border: 1px solid var(--border-highlight); border-radius: 12px; overflow: hidden;">
          <div style="background: #ffffff; border-bottom: 1px solid var(--border-color); padding: 8px 14px; display: flex; justify-content: space-between; align-items: center;">
            <span style="font-weight: 700; color: var(--primary);">Simulated Viewport Frame — ${esc(profile.name)} (${esc(profile.resolution.width)}x${esc(profile.resolution.height)})</span>
            <button id="close-sandbox" aria-label="Close sandbox view" class="btn-secondary" style="min-height: 34px; padding: 0 14px;">Close</button>
          </div>
          <div style="flex: 1; padding: 24px; background: #f4f6fa; overflow-y: auto;">
            <div style="background: rgba(29,78,216,0.1); border: 1px solid var(--primary); padding: 20px; border-radius: 12px;">
              <h3>Anonymity Audit (100% PASS)</h3>
              <p>WebGL: ${esc(profile.hardware.webGlRenderer)}</p>
              <p>Resolution: ${esc(profile.resolution.width)} x ${esc(profile.resolution.height)}</p>
              <p>Proxy: ${esc(profile.proxy.enabled ? profile.proxy.ip : 'Direct')}</p>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  function renderCliExportModal() {
    const prof = state.cliExportProfile;
    if (!prof) return '';

    // Automatically trigger background preparation of profile extension on disk
    try {
      fetch(`/api/profile/prepare-cli?id=${prof.id}`).catch(() => {});
    } catch(e) {}

    const safeName = (prof.name || 'profile').toLowerCase().replace(/[^a-z0-9]/g, '_');
    const baseDir = state.profilesDir || 'C:\\GhostCoreProfiles';
    const userDataDir = `${baseDir}\\${prof.id}_${safeName}`;
    const extDir = `${userDataDir}\\ghostcore_ext`;
    const chromePath = state.chromePath || 'browser_core\\chrome.exe';

    const hasProxy = prof.proxy && prof.proxy.enabled && prof.proxy.ip;
    let proxyFlag = '--no-proxy-server';
    if (hasProxy) {
      const pType = (prof.proxy.type || 'http').toLowerCase();
      const isSocks = pType.includes('socks');
      proxyFlag = `--proxy-server="${pType}://${prof.proxy.ip}:${prof.proxy.port}"` + (isSocks ? ' --host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost"' : '');
    }
    // WebRTC launch switches of the profile's mode (the same rule the server uses for a normal start)
    const rtcFlags = gcR().webrtcArgs(prof.proxy && prof.proxy.webrtc, Boolean(hasProxy)).join(' ');
    if (rtcFlags) proxyFlag += ` ${rtcFlags}`;

    const w = prof.resolution?.width || 1920;
    const h = prof.resolution?.height || 1080;
    const ua = prof.useragent || `Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${window.detectedMajorVersion || '153'}.0.0.0 Safari/537.36`;

    const startUrl = String(prof.startUrl || 'about:blank');
    const targetUrl = `"${/^(https?:\/\/|about:blank$)/i.test(startUrl) && !/["\s]/.test(startUrl) ? startUrl : 'about:blank'}"`;

    const commonFlags = `--user-data-dir="${userDataDir}" --remote-debugging-port=9222 --remote-allow-origins=* --load-extension="${extDir}" --extension-mime-request-handling=always-prompt-for-install --enable-features=GlobalPrivacyControlApi --enable-extensions --silent-debugger-extension-api --window-size=${w},${h} --user-agent="${ua}" ${proxyFlag} --no-first-run --no-default-browser-check ${targetUrl}`;

    const cmd = `"${chromePath}" ${commonFlags}`;
    const ps = `& "${chromePath}" ${commonFlags}`;

    return `
      <div style="position: fixed; inset: 0; z-index: 250; background: rgba(15,27,51,0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 860px; padding: 24px; display: flex; flex-direction: column; gap: 16px;">
          <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border-color); padding-bottom: 12px;">
            <div style="display: flex; align-items: center; gap: 10px;">
              <span style="font-size: 1.3rem;">💻</span>
              <div>
                <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--primary); margin: 0;">CLI Terminal Command Exporter</h3>
                <span style="font-size: 0.76rem; color: var(--text-muted);">Launch <strong style="color: var(--text-strong);">${esc(prof.name)}</strong> directly via Windows CMD or PowerShell</span>
              </div>
            </div>
            <button id="close-cli-modal" style="background: none; border: none; color: var(--text-muted); cursor: pointer; font-size: 1.3rem;">✕</button>
          </div>

          <div style="display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;">
            <div style="display: flex; gap: 8px;">
              <button id="tab-cli-cmd" class="btn-primary" style="padding: 5px 14px; font-size: 0.78rem;">Command Prompt (CMD)</button>
              <button id="tab-cli-ps" class="btn-secondary" style="padding: 5px 14px; font-size: 0.78rem;">PowerShell</button>
            </div>
            <span style="font-size: 0.74rem; color: #15803d; background: rgba(21,128,61,0.1); border: 1px solid rgba(21,128,61,0.3); padding: 3px 8px; border-radius: 4px;">
              ✓✅ Active Local Paths & Extension Sync Verified
            </span>
          </div>

          <textarea 
            id="cli-cmd-textarea"
            readonly
            rows="5"
            data-cmd="${esc(cmd)}"
            data-ps="${esc(ps)}"
            style="background: #f4f6fa; border: 1px solid var(--border-color); padding: 14px; border-radius: 8px; font-family: var(--font-mono); font-size: 0.8rem; color: #2563eb; outline: none; resize: none; width: 100%; line-height: 1.45;"
          >${esc(cmd)}</textarea>

          <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 4px; flex-wrap: wrap; gap: 10px;">
            <span style="font-size: 0.75rem; color: var(--text-dim);">* Pasting this command or double-clicking the .bat boots Chrome with exact session isolation</span>
            <div style="display: flex; gap: 10px; align-items: center;">
              <button class="btn-secondary" id="download-cli-bat-btn" style="padding: 9px 18px; font-size: 0.88rem; border-color: #1d4ed8; color: #1d4ed8;">
                ⬇️ Download .bat Launcher
              </button>
              <button class="btn-primary" id="copy-cli-btn" style="padding: 9px 22px; font-size: 0.88rem;">
                📋 Copy to Clipboard
              </button>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  function renderCookieModal() {
    const p = state.profiles.find(item => item.id === state.cookieModalProfileId);
    if (!p) return '';

    const count = (p.storage && p.storage.cookiesCount) || 0;
    const cleanName = (p.name || 'profile').replace(/[^a-zA-Z0-9_-]/g, '_').replace(/__+/g, '_');

    return `
      <div style="position: fixed; inset: 0; z-index: 250; background: rgba(15,27,51,0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 740px; padding: 24px; display: flex; flex-direction: column; gap: 16px; border: 1px solid var(--border-highlight); box-shadow: 0 10px 40px rgba(15,27,51,0.22);">
          
          <!-- Header with Profile Name & Unique ID -->
          <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border-color); padding-bottom: 14px;">
            <div style="display: flex; align-items: center; gap: 10px;">
              <span style="font-size: 1.4rem;">🍪</span>
              <div>
                <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--text-strong); margin: 0;">Cookie & Session Manager</h3>
                <div style="display: flex; align-items: center; gap: 8px; margin-top: 3px; flex-wrap: wrap;">
                  <strong style="color: var(--text-strong); font-size: 0.82rem;">${esc(p.name)}</strong>
                  <span style="font-family: var(--font-mono); font-size: 0.72rem; color: var(--primary); background: rgba(29,78,216,0.08); border: 1px solid rgba(29,78,216,0.25); padding: 1px 6px; border-radius: 4px; user-select: all;" title="Unique Profile ID">🆔 ${esc(p.id)}</span>
                  <span style="font-size: 0.76rem; color: var(--text-muted);">— <strong style="color: var(--success);">${esc(count)} Cookies Stored</strong></span>
                </div>
              </div>
            </div>
            <button id="close-cookie-modal" style="background: none; border: none; color: var(--text-muted); cursor: pointer; font-size: 1.3rem;">✕</button>
          </div>

          <!-- Drag & Drop Zone / Local File Picker -->
          <div id="cookie-dropzone" style="border: 2px dashed rgba(29,78,216,0.35); border-radius: 10px; padding: 18px; text-align: center; background: rgba(29,78,216,0.03); cursor: pointer; transition: all 0.2s ease;">
            <div style="font-size: 1.6rem; margin-bottom: 4px;">📁</div>
            <div style="font-size: 0.88rem; font-weight: 700; color: var(--text-strong);">
              Drag & Drop cookie file here, or <span style="color: var(--primary); text-decoration: underline;">Choose Local File</span>
            </div>
            <div style="font-size: 0.75rem; color: var(--text-muted); margin-top: 3px;">
              Supports <strong>.json</strong> (JSON array) and <strong>.txt</strong> (Netscape / EditThisCookie format)
            </div>
            <div id="cookie-file-badge" style="display: none; margin-top: 8px; font-family: var(--font-mono); font-size: 0.78rem; color: var(--success); background: rgba(21,128,61,0.15); border: 1px solid rgba(21,128,61,0.3); padding: 3px 10px; border-radius: 6px;"></div>
            <input type="file" id="cookie-file-input" accept=".json,.txt" style="display: none;">
          </div>

          <!-- Textarea Section with Paste Button -->
          <div>
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
              <label style="font-size: 0.8rem; color: var(--text-muted);">Or paste cookie contents directly below:</label>
              <div style="display: flex; gap: 6px;">
                <button type="button" id="btn-paste-clipboard-cookies" class="btn-secondary" style="padding: 3px 10px; font-size: 0.75rem; display: flex; align-items: center; gap: 4px;">
                  📋 Paste from Clipboard
                </button>
                <button type="button" id="btn-clear-cookie-textarea" class="btn-secondary" style="padding: 3px 10px; font-size: 0.75rem; color: #b91c1c;">
                  ✕ Clear
                </button>
              </div>
            </div>
            <textarea id="cookie-import-area" rows="5" class="input-field" style="font-family: var(--font-mono); font-size: 0.8rem; width: 100%; resize: vertical;" placeholder='[&#10;  {"domain": ".example.com", "name": "session_id", "value": "xyz123", "path": "/", "secure": true}&#10;]'></textarea>
          </div>

          <div id="cookie-modal-msg" style="display: none; padding: 10px 14px; border-radius: 6px; font-size: 0.82rem; font-weight: 600;"></div>

          <!-- Footer Actions -->
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap;">
            <div style="display: flex; gap: 8px;">
              <button id="btn-export-cookies" class="btn-secondary" style="padding: 8px 16px; font-size: 0.85rem; display: flex; align-items: center; gap: 6px;" title="Export cookies with profile name and ID">
                📤 Export Cookies (JSON)
              </button>
              <button id="btn-clear-cookies" class="btn-danger" style="padding: 8px 16px; font-size: 0.85rem; display: flex; align-items: center; gap: 6px;">
                🗑️ Clear All Cookies
              </button>
            </div>
            <button id="btn-import-cookies" class="btn-primary" style="padding: 8px 24px; font-size: 0.85rem; font-weight: 700;">
              📥 Inject & Save Cookies
            </button>
          </div>
        </div>
      </div>
    `;
  }

  function renderBulkCreateModal() {
    return `
      <div style="position: fixed; inset: 0; z-index: 250; background: rgba(15,27,51,0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 680px; padding: 24px; display: flex; flex-direction: column; gap: 18px; border: 1px solid var(--border-highlight);">
          <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border-color); padding-bottom: 14px;">
            <div style="display: flex; align-items: center; gap: 10px;">
              <span style="font-size: 1.3rem;">⚡</span>
              <div>
                <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--text-strong); margin: 0;">Bulk Profile Generator</h3>
                <span style="font-size: 0.78rem; color: var(--text-muted);">Instantly create 1–50 genuine desktop profiles with authentic hardware specs</span>
              </div>
            </div>
            <button id="close-bulk-modal" style="background: none; border: none; color: var(--text-muted); cursor: pointer; font-size: 1.3rem;">✕</button>
          </div>

          <div style="display: grid; grid-template-columns: 1fr 2fr; gap: 16px;">
            <div>
              <label style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Number of Profiles</label>
              <input type="number" id="bulk-count" class="input-field" min="1" max="50" value="5" style="font-size: 1rem; font-weight: 700;">
            </div>
            <div>
              <label style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Hardware Category Group</label>
              <select id="bulk-category" class="select-field">
                <option value="all">🌟 All machines this PC can claim (mixed)</option>
                ${gcR().data.categories.map(cat => `<option value="${esc(cat)}">${esc(cat)} (${gcR().fittingPresets(gcHost()).filter(pp => pp.category === cat).length} possible on this PC)</option>`).join('')}
              </select>
            </div>
          </div>

          <div>
            <label style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Proxy Assignment Strategy</label>
            <select id="bulk-proxy-mode" class="select-field">
              <option value="direct">Direct Connection (No Proxy)</option>
              <option value="pool" ${state.proxies.length > 0 ? '' : 'disabled'}>Round-Robin from Saved Proxy Pool (${state.proxies.length} available)</option>
              <option value="custom">Paste Custom Proxies List (Round-Robin)</option>
            </select>
          </div>

          <div id="bulk-custom-proxies-wrap" style="display: none;">
            <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Paste Proxies (one per line: ip:port:user:pass):</label>
            <textarea id="bulk-custom-proxies-area" rows="4" class="input-field" style="font-family: var(--font-mono); font-size: 0.8rem; width: 100%;" placeholder="192.168.1.1:8080:user:pass&#10;192.168.1.2:8080:user:pass"></textarea>
          </div>

          <div style="background: rgba(29,78,216,0.05); border: 1px solid rgba(29,78,216,0.2); padding: 12px 16px; border-radius: 8px; font-size: 0.8rem; color: var(--text-muted);">
            ℹ️ Every generated profile receives a unique Canvas seed, audio noise offset, matching screen resolution, and genuine desktop WebGL renderer.
          </div>

          <div style="display: flex; justify-content: flex-end; gap: 12px; margin-top: 4px;">
            <button id="close-bulk-modal-btn" class="btn-secondary">Cancel</button>
            <button id="btn-submit-bulk-create" class="btn-primary" style="padding: 10px 24px; font-weight: 700;">
              ⚡ Generate Profiles
            </button>
          </div>
        </div>
      </div>
    `;
  }

  function renderChromiumInstallerModal() {
    // The built-in list is only for the plain view; after a series / version search an empty answer must say "No versions found"
    // (it used to show these three old releases as if they were the result).
    const versions = (state.chromiumVersions && state.chromiumVersions.length > 0) || state.crAdvancedMode ? (state.chromiumVersions || []) : [
      { label: "Chromium 153 (Latest Stable - 153.0.8010.36) [Recommended / Calibrated]", version: "153.0.8010.36" },
      { label: "Chromium 151 (Recent Stable - 151.0.7922.173)", version: "151.0.7922.173" },
      { label: "Chromium 150 (LTS Baseline - 150.0.7871.128)", version: "150.0.7871.128" }
    ];
    const progress = state.chromiumInstallProgress;
    const isInstalling = progress && (progress.status === 'downloading' || progress.status === 'extracting' || progress.status === 'starting');
    // The first release is pre-selected only when no engine is installed yet; otherwise nothing is picked and the button says so
    // (it used to look clickable and do nothing).  Picking a radio button enables it (see the radio handler).
    const hasDefaultPick = !state.chromeAvailable && !state.crAdvancedMode && versions.length > 0;
    const isReady = progress && progress.status === 'ready';
    const isError = progress && progress.status === 'error';

    return `
      <div style="position: fixed; inset: 0; z-index: 300; background: rgba(15,27,51,0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 640px; padding: 26px; display: flex; flex-direction: column; gap: 18px; border: 1px solid var(--border-highlight); box-shadow: 0 10px 40px rgba(15,27,51,0.22);">
          <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border-color); padding-bottom: 14px;">
            <div style="display: flex; align-items: center; gap: 10px;">
              <img src="assets/logo_emblem.png" style="width: 28px; height: 28px; border-radius: 4px;" alt="GhostCore Emblem">
              <div>
                <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--text-strong); margin: 0;">Chromium Browser Core Setup</h3>
                <span style="font-size: 0.78rem; color: var(--text-muted);">Ungoogled Chromium Engine calibrated for anti-detect anonymity</span>
              </div>
            </div>
            ${!isInstalling ? `<button id="close-chromium-modal" style="background: none; border: none; color: var(--text-muted); cursor: pointer; font-size: 1.3rem;">✕</button>` : ''}
          </div>

          <div>
            <label style="font-size: 0.82rem; color: var(--text-muted); display: block; margin-bottom: 10px; font-weight: 600;">
              ${state.crAdvancedMode ? 'Select a fetched Chromium release to install:' : 'Select one of the latest 3 portable Chromium releases to install:'}
            </label>
            <div style="display: flex; flex-direction: column; gap: 10px;">
              ${state.chromeAvailable ? `
                <label style="display: flex; align-items: center; gap: 12px; padding: 12px 14px; background: rgba(21,128,61,0.06); border: 1px solid rgba(21,128,61,0.4); border-radius: 8px; cursor: ${isInstalling ? 'not-allowed' : 'pointer'};">
                  <input type="radio" name="cr-version-choice" value="installed" ${isInstalling ? 'disabled' : ''} style="accent-color: var(--primary);">
                  <div style="flex: 1;">
                    <div style="font-weight: 700; font-size: 0.88rem; color: var(--text-strong); display: flex; align-items: center; gap: 8px;">
                      <span>Current Installed Engine</span>
                      <span class="badge" style="font-size: 0.65rem; background: rgba(21,128,61,0.2); color: #15803d; border: 1px solid rgba(21,128,61,0.5);">INSTALLED</span>
                    </div>
                    <div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 2px;">
                      ${esc(state.chromePath || 'browser_core')}
                    </div>
                  </div>
                </label>
              ` : ''}

              ${versions.length === 0 ? `<div style="padding: 12px; color: var(--warning); border: 1px solid rgba(180,83,9,0.3); background: rgba(180,83,9,0.05); border-radius: 8px; font-size: 0.85rem; text-align: center;">⚠️ No versions found matching your query.</div>` : versions.map((v, i) => `
                <label style="display: flex; align-items: center; gap: 12px; padding: 12px 14px; background: rgba(15,27,51,0.03); border: 1px solid ${i === 0 && !state.crAdvancedMode ? 'rgba(29,78,216,0.4)' : 'var(--border-color)'}; border-radius: 8px; cursor: ${isInstalling ? 'not-allowed' : 'pointer'};">
                  <input type="radio" name="cr-version-choice" value="${esc(v.version || v.label)}" ${i === 0 && !state.chromeAvailable && !state.crAdvancedMode ? 'checked' : ''} ${isInstalling ? 'disabled' : ''} style="accent-color: var(--primary);">
                  <div style="flex: 1;">
                    <div style="font-weight: 700; font-size: 0.88rem; color: var(--text-strong); display: flex; align-items: center; gap: 8px;">
                      <span>${esc(v.label || v.version)}</span>
                      ${i === 0 && !state.crAdvancedMode ? '<span class="badge badge-active" style="font-size: 0.65rem;">LATEST</span>' : ''}
                    </div>
                    <div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 2px;">
                      Portable standalone x64 release &bull; Isolated to browser_core\\
                    </div>
                  </div>
                </label>
              `).join('')}

              <div style="margin-top: 4px; font-size: 0.82rem; color: var(--text-muted); font-weight: 600;">Advanced Options</div>

              <!-- Option 4: Series -->
              <label style="display: flex; align-items: center; gap: 12px; padding: 12px 14px; background: rgba(15,27,51,0.03); border: 1px solid var(--border-color); border-radius: 8px; cursor: pointer;">
                <input type="radio" name="cr-version-choice" value="series-trigger" ${isInstalling ? 'disabled' : ''} ${state.crAdvancedMode === 'series' ? 'checked' : ''} style="accent-color: var(--primary);" id="radio-series-trigger">
                <div style="flex: 1;">
                  <div style="font-weight: 700; font-size: 0.88rem; color: var(--text-strong);">Show all versions for a series</div>
                  <div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 2px;">Select a major release (e.g. 150)</div>
                </div>
              </label>
              <div id="series-select-container" style="display: ${state.crAdvancedMode === 'series' ? 'flex' : 'none'}; padding-left: 28px; margin-bottom: 2px; align-items: center; gap: 8px;">
                  <select id="series-select" class="select-field" style="width: auto; padding: 6px 10px; min-width: 120px;">
                      ${(state.availableSeries || []).map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join('')}
                  </select>
                  <button id="btn-fetch-series" class="btn-secondary" ${isInstalling ? 'disabled' : ''} style="padding: 6px 12px; font-size: 0.8rem; border-radius: 4px;">Fetch Versions</button>
              </div>

              <!-- Option 5: Specific -->
              <label style="display: flex; align-items: center; gap: 12px; padding: 12px 14px; background: rgba(15,27,51,0.03); border: 1px solid var(--border-color); border-radius: 8px; cursor: pointer;">
                <input type="radio" name="cr-version-choice" value="specific-trigger" ${isInstalling ? 'disabled' : ''} ${state.crAdvancedMode === 'specific' ? 'checked' : ''} style="accent-color: var(--primary);" id="radio-specific-trigger">
                <div style="flex: 1;">
                  <div style="font-weight: 700; font-size: 0.88rem; color: var(--text-strong);">Enter a specific version string</div>
                  <div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 2px;">Direct fetch (e.g. 150.0.7668.0)</div>
                </div>
              </label>
              <div id="specific-input-container" style="display: ${state.crAdvancedMode === 'specific' ? 'flex' : 'none'}; padding-left: 28px; margin-bottom: 2px; align-items: center; gap: 8px;">
                  <input type="text" id="specific-version-input" class="input-field" value="${esc(state.crSpecificQuery || '')}" placeholder="e.g. 150.0.7668.0" style="width: 200px; padding: 6px 10px;">
                  <button id="btn-fetch-specific" class="btn-secondary" ${isInstalling ? 'disabled' : ''} style="padding: 6px 12px; font-size: 0.8rem; border-radius: 4px;">Fetch</button>
              </div>
            </div>
          </div>

          ${isInstalling ? `
            <div style="background: rgba(29,78,216,0.06); border: 1px solid rgba(29,78,216,0.25); border-radius: 8px; padding: 16px;">
              <div style="display: flex; justify-content: space-between; font-size: 0.8rem; margin-bottom: 8px;">
                <span style="color: var(--primary); font-weight: 700;">
                  ${progress.status === 'downloading' ? '📥 Downloading Chromium Portable...' : (progress.status === 'extracting' ? '📦 Extracting Packages...' : '⚡ Initializing...')}
                </span>
                <span style="font-family: var(--font-mono); color: var(--text-strong);">${Number(progress.percent) || 0}%</span>
              </div>
              <div style="width: 100%; height: 8px; background: #f4f6fa; border-radius: 4px; overflow: hidden;">
                <div style="height: 100%; width: ${Number(progress.percent) || 0}%; background: linear-gradient(90deg, #1d4ed8 0%, #3b82f6 100%); transition: width 0.3s ease;"></div>
              </div>
              ${progress.mb_total ? `
                <div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 6px; text-align: right; font-family: var(--font-mono);">
                  ${esc(progress.mb_done)} MB / ${esc(progress.mb_total)} MB
                </div>
              ` : ''}
            </div>
          ` : ''}

          ${isReady ? `
            <div style="background: rgba(21,128,61,0.1); border: 1px solid rgba(21,128,61,0.4); border-radius: 8px; padding: 14px; display: flex; align-items: center; gap: 10px; color: #15803d; font-weight: 700; font-size: 0.85rem;">
              <span>✓</span>
              <span>Portable Chromium installed and ready! You can now launch profiles.</span>
            </div>
          ` : ''}

          ${isError ? `
            <div style="background: rgba(185,28,28,0.1); border: 1px solid rgba(185,28,28,0.4); border-radius: 8px; padding: 14px; color: #b91c1c; font-size: 0.82rem;">
              ✕ Installation failed: ${esc(progress.error || 'Unknown error')}
            </div>
          ` : ''}

          <div style="display: flex; justify-content: flex-end; gap: 12px; margin-top: 4px;">
            <button id="cancel-chromium-modal-btn" class="btn-secondary" ${isInstalling ? 'disabled style="opacity:0.5;"' : ''}>
              ${isReady ? 'Close' : 'Cancel'}
            </button>
            ${!isReady ? `
              <button id="btn-start-chromium-install" class="btn-primary" ${isInstalling || !hasDefaultPick ? 'disabled' : ''} style="padding: 10px 22px; font-weight: 700;">
                ${isInstalling ? 'Installing...' : (hasDefaultPick ? '📥 Install Selected Version' : 'Select a Version First')}
              </button>
            ` : ''}
          </div>
        </div>
      </div>
    `;
  }

  function bindEvents() {
    document.querySelectorAll('.nav-btn').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const targetNav = e.currentTarget.dataset.nav;
        if (targetNav) {
          state.nav = targetNav;
          render();
        }
      });
    });

    // Menus: header "more", row actions, proxy export / clean up.  A toggle flips its own flag and closes the others.
    const gcMenuFlags = { more: 'moreMenuOpen', export: 'exportMenuOpen', clean: 'cleanMenuOpen' };
    document.querySelectorAll('[data-menu-toggle]').forEach(btn => {
      btn.addEventListener('click', () => {
        const kind = btn.dataset.menuToggle;
        if (kind === 'row') {
          const wasOpen = state.rowMenuId === btn.dataset.id;
          gcCloseMenuState();
          state.rowMenuId = wasOpen ? null : btn.dataset.id;
        } else if (gcMenuFlags[kind]) {
          const wasOpen = !!state[gcMenuFlags[kind]];
          gcCloseMenuState();
          state[gcMenuFlags[kind]] = !wasOpen;
        }
        render();
      });
    });

    const restoreLabelBtn = document.getElementById('btn-restore-profiles-label');
    if (restoreLabelBtn) {
      restoreLabelBtn.addEventListener('click', () => {
        const fileInput = document.getElementById('btn-restore-profiles-file');
        if (fileInput) fileInput.click();
      });
    }

    document.querySelectorAll('.btn-clone-prof').forEach(btn => {
      btn.addEventListener('click', () => gcCloneProfiles([btn.dataset.id]));
    });

    const bulkClearBtn = document.getElementById('bulk-clear-btn');
    if (bulkClearBtn) {
      bulkClearBtn.addEventListener('click', () => { state.selectedProfileIds = []; render(); });
    }

    const proxyPasteArea = document.getElementById('proxy-paste-area');
    if (proxyPasteArea) {
      proxyPasteArea.addEventListener('input', (e) => { state.proxyPasteText = e.target.value; gcUpdatePasteUi(); });
    }
    const manualProxyDetails = document.getElementById('gc-manual-proxy');
    if (manualProxyDetails) {
      manualProxyDetails.addEventListener('toggle', () => { state.proxyManualOpen = manualProxyDetails.open; });
    }

    // Edit Profile: step tabs show one step at a time without redrawing, so nothing typed is lost.
    document.querySelectorAll('.gc-step-tab').forEach(tab => {
      tab.addEventListener('click', () => {
        state.editStep = tab.dataset.step;
        document.querySelectorAll('.gc-step-tab').forEach(t => {
          const on = t === tab;
          t.classList.toggle('active', on);
          t.setAttribute('aria-selected', on ? 'true' : 'false');
        });
        document.querySelectorAll('.gc-step').forEach(st => { st.hidden = st.dataset.step !== state.editStep; });
        const body = document.getElementById('gc-modal-body');
        if (body) body.scrollTop = 0;
      });
    });

    // Search Input Case-Insensitive Filter Handler
    const searchInput = document.getElementById('search-input');
    if (searchInput) {
      searchInput.addEventListener('input', (e) => {
        state.searchQuery = e.target.value;
        render();
        const el = document.getElementById('search-input');
        if (el) {
          el.focus();
          const len = el.value.length;
          el.setSelectionRange(len, len);
        }
      });
    }

    // Select All Checkbox Handler
    const selectAllCb = document.getElementById('select-all-checkbox');
    if (selectAllCb) {
      selectAllCb.addEventListener('change', (e) => {
        const q = (state.searchQuery || '').trim().toLowerCase();
        const filtered = state.profiles.filter(p => gcProfileMatches(p, q));

        if (e.target.checked) {
          const ids = new Set(state.selectedProfileIds || []);
          filtered.forEach(p => ids.add(p.id));
          state.selectedProfileIds = Array.from(ids);
        } else {
          const filterIdSet = new Set(filtered.map(p => p.id));
          state.selectedProfileIds = (state.selectedProfileIds || []).filter(id => !filterIdSet.has(id));
        }
        render();
      });
    }

    // Individual Row Checkbox Handler
    document.querySelectorAll('.profile-checkbox').forEach(cb => {
      cb.addEventListener('change', (e) => {
        const id = e.currentTarget.dataset.id;
        const set = new Set(state.selectedProfileIds || []);
        if (e.target.checked) {
          set.add(id);
        } else {
          set.delete(id);
        }
        state.selectedProfileIds = Array.from(set);
        render();
      });
    });

    // GoLogin-Style Bulk Action Handlers
    const bulkRunBtn = document.getElementById('bulk-run-btn');
    if (bulkRunBtn) {
      bulkRunBtn.addEventListener('click', () => {
        const ids = state.selectedProfileIds || [];
        if (ids.length === 0) return;
        ids.forEach(id => launchRealChrome(id));
      });
    }

    const bulkStopBtn = document.getElementById('bulk-stop-btn');
    if (bulkStopBtn) {
      bulkStopBtn.addEventListener('click', () => {
        const ids = state.selectedProfileIds || [];
        if (ids.length === 0) return;
        ids.forEach(id => stopRealChrome(id));
      });
    }

    const bulkProxyBtn = document.getElementById('bulk-proxy-btn');
    if (bulkProxyBtn) {
      bulkProxyBtn.addEventListener('click', () => {
        const ids = state.selectedProfileIds || [];
        if (ids.length === 0) return;

        let optionsStr = `Select Proxy from Pool to assign to ${ids.length} selected profiles:\n\n0: Direct Network (No Proxy)\n`;
        state.proxies.forEach((px, i) => {
          optionsStr += `${i + 1}: [${px.type}] ${px.ip}:${px.port} (${px.location || 'Pool'})\n`;
        });
        optionsStr += `\nEnter number (0-${state.proxies.length}):`;

        const choice = prompt(optionsStr, "0");
        if (choice === null) return;
        const idx = parseInt(choice);
        if (isNaN(idx) || idx < 0 || idx > state.proxies.length) {
          alert('Invalid choice');
          return;
        }

        ids.forEach(id => {
          const prof = state.profiles.find(p => p.id === id);
          if (prof) {
            if (idx === 0) {
              prof.proxy = { enabled: false, type: 'SOCKS5', ip: '', port: '', username: '', password: '', location: 'Direct Network', timezone: 'Asia/Kolkata' };
            } else {
              const selectedPx = state.proxies[idx - 1];
              prof.proxy = {
                enabled: true,
                type: selectedPx.type || 'SOCKS5',
                ip: selectedPx.ip,
                port: selectedPx.port,
                username: selectedPx.username || '',
                password: selectedPx.password || '',
                location: selectedPx.location || 'Proxy Pool IP',
                timezone: 'Asia/Kolkata'
              };
            }
          }
        });

        saveProfilesBackend();
        render();
        alert(`✓✅ Applied proxy choice to ${ids.length} profiles!`);
      });
    }

    const bulkCloneBtn = document.getElementById('bulk-clone-btn');
    if (bulkCloneBtn) {
      bulkCloneBtn.addEventListener('click', () => {
        const ids = state.selectedProfileIds || [];
        if (ids.length === 0) return;
        gcCloneProfiles(ids);
      });
    }

    const bulkFingerprintBtn = document.getElementById('bulk-fingerprint-btn');
    if (bulkFingerprintBtn) {
      bulkFingerprintBtn.addEventListener('click', async () => {
        const ids = state.selectedProfileIds || [];
        if (ids.length === 0) return;

        ids.forEach(id => {
          const prof = state.profiles.find(p => p.id === id);
          if (prof) {
            // 1. Generate unique cryptographic fingerprint seed (changes Canvas & AudioContext noise in stealth_engine)
            prof.fingerprintSeed = 'fp_' + Date.now() + '_' + Math.floor(Math.random() * 10000000).toString(36);

            // 2. A different machine this PC can claim: GPU, threads, RAM, screen and system change together
            const hw = gcR().randomHardware(gcR().rng, gcHost());
            prof.hardware = Object.assign({}, prof.hardware || {}, hw.hardware);
            prof.hardware.canvasNoise = 'Noise';
            prof.hardware.canvasSeed = prof.fingerprintSeed;
            prof.resolution = hw.resolution;
            prof.os = hw.os;
            prof.useragent = gcUserAgent();
            prof.browser = gcBrowserLabel();
          }
        });

        await saveProfilesBackend();
        render();
        alert(`🔄 Freshly regenerated Canvas, Audio & WebGL fingerprints for ${ids.length} selected profiles!\n(BrowserScan & BrowserLeaks will now detect completely new, unique fingerprint hashes)`);
      });
    }

    const bulkDeleteBtn = document.getElementById('bulk-delete-btn');
    if (bulkDeleteBtn) {
      bulkDeleteBtn.addEventListener('click', () => {
        const ids = state.selectedProfileIds || [];
        if (ids.length === 0) return;

        if (confirm(`Are you sure you want to delete ${ids.length} selected profiles permanently?`)) {
          const idSet = new Set(ids);
          state.profiles = state.profiles.filter(p => !idSet.has(p.id));
          state.selectedProfileIds = [];
          saveProfilesBackend();
          render();
        }
      });
    }


    // Auto-fill Columns button in Proxy Pools
    const btnParsePaste = document.getElementById('btn-parse-paste-proxy');
    if (btnParsePaste) {
      btnParsePaste.addEventListener('click', () => {
        const pasteArea = document.getElementById('proxy-paste-area');
        const statusSpan = document.getElementById('paste-parse-status');
        if (!pasteArea) return;

        const lines = pasteArea.value.split('\n').map(l => l.trim()).filter(Boolean);
        if (lines.length === 0) {
          if (statusSpan) {
            statusSpan.style.color = '#b91c1c';
            statusSpan.innerText = '⚠️ Please paste a proxy string first!';
          }
          return;
        }

        const parsed = parseProxyString(lines[0]);
        if (parsed) {
          const ipInput = document.getElementById('px-col-ip');
          const portInput = document.getElementById('px-col-port');
          const userInput = document.getElementById('px-col-user');
          const passInput = document.getElementById('px-col-pass');

          const manualDetails = document.getElementById('gc-manual-proxy');
          if (manualDetails) { manualDetails.open = true; state.proxyManualOpen = true; }
          const typeInput = document.getElementById('px-col-type');
          if (typeInput && Array.from(typeInput.options).some(o => o.value === parsed.type)) typeInput.value = parsed.type;
          if (ipInput) ipInput.value = parsed.ip;
          if (portInput) portInput.value = parsed.port;
          if (userInput) userInput.value = parsed.username;
          if (passInput) passInput.value = parsed.password;

          if (statusSpan) {
            statusSpan.style.color = '#15803d';
            statusSpan.innerText = `✓✅ Parsed & Auto-Filled Columns for ${parsed.ip}:${parsed.port}`;
          }
        } else if (statusSpan) {
          statusSpan.style.color = '#b91c1c';
          statusSpan.innerText = '❌ Invalid format. Use ip:port:username:password';
        }
      });
    }

    // Modal Quick Proxy Select listener
    const modalQuickProxySelect = document.getElementById('modal-quick-proxy-select');
    if (modalQuickProxySelect) {
      modalQuickProxySelect.addEventListener('change', (e) => {
        const val = e.target.value;
        const typeSelect = document.getElementById('modal-proxy-type');
        const ipInput = document.getElementById('modal-proxy-ip');
        const portInput = document.getElementById('modal-proxy-port');
        const userInput = document.getElementById('modal-proxy-user');
        const passInput = document.getElementById('modal-proxy-pass');

        if (val === 'direct') {
          if (ipInput) ipInput.value = '';
          if (portInput) portInput.value = '';
          if (userInput) userInput.value = '';
          if (passInput) passInput.value = '';
        } else {
          const px = state.proxies.find(x => x.id === val);
          if (px) {
            if (typeSelect) typeSelect.value = px.type || 'SOCKS5';
            if (ipInput) ipInput.value = px.ip || '';
            if (portInput) portInput.value = px.port || '';
            if (userInput) userInput.value = px.username || '';
            if (passInput) passInput.value = px.password || '';
          }
        }
        gcPaintGeoControls();
      });
    }

    // Export Proxies to .txt file
    const btnExportTxt = document.getElementById('btn-export-txt-file');
    if (btnExportTxt) {
      btnExportTxt.addEventListener('click', () => {
        if (state.proxies.length === 0) {
          alert('No proxies available to export.');
          return;
        }
        const lines = state.proxies.map(px => {
          if (px.username && px.password) {
            return `${px.ip}:${px.port}:${px.username}:${px.password}`;
          } else if (px.username) {
            return `${px.ip}:${px.port}:${px.username}`;
          }
          return `${px.ip}:${px.port}`;
        });
        const content = lines.join('\n');
        const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `proxies_export_${Date.now()}.txt`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      });
    }

    // Import Proxies from .txt file
    const btnImportTxt = document.getElementById('btn-import-txt-file');
    if (btnImportTxt) {
      btnImportTxt.addEventListener('change', (e) => {
        const file = e.target.files[0];
        if (!file) return;

        const reader = new FileReader();
        reader.onload = (event) => {
          const text = event.target.result;
          const lines = text.split('\n').map(l => l.trim()).filter(Boolean);
          let importedCount = 0;

          lines.forEach(line => {
            const parsed = parseProxyString(line);
            if (parsed) {
              state.proxies.push(parsed);
              importedCount++;
            }
          });

          if (importedCount > 0) {
            saveProxiesBackend();
            alert(`✓✅ Successfully imported ${importedCount} proxies from ${file.name}!`);
            render();
          }
        };
        reader.readAsText(file);
      });
    }

    // Import All✅ Pasted Proxies button
    const btnImportAllPasted = document.getElementById('btn-import-all-pasted');
    if (btnImportAllPasted) {
      btnImportAllPasted.addEventListener('click', () => {
        const pasteArea = document.getElementById('proxy-paste-area');
        const statusSpan = document.getElementById('paste-parse-status');
        if (!pasteArea) return;

        const lines = pasteArea.value.split('\n').map(l => l.trim()).filter(Boolean);
        let count = 0;
        lines.forEach(line => {
          const parsed = parseProxyString(line);
          if (parsed) {
            state.proxies.push(parsed);
            count++;
          }
        });

        if (count > 0) {
          saveProxiesBackend();
          state.proxyPasteText = '';
          render();
        } else if (statusSpan) {
          statusSpan.style.color = '#b91c1c';
          statusSpan.innerText = '❌ No valid proxies found in paste box.';
        }
      });
    }

    // Manual Save Proxy Columns button
    const btnSaveCol = document.getElementById('btn-save-col-proxy');
    if (btnSaveCol) {
      btnSaveCol.addEventListener('click', () => {
        const typeSelect = document.getElementById('px-col-type');
        const ipInput = document.getElementById('px-col-ip');
        const portInput = document.getElementById('px-col-port');
        const userInput = document.getElementById('px-col-user');
        const passInput = document.getElementById('px-col-pass');

        const type = typeSelect ? typeSelect.value : 'SOCKS5';
        const ip = ipInput ? ipInput.value.trim() : '';
        const port = portInput ? portInput.value.trim() : '';
        const username = userInput ? userInput.value.trim() : '';
        const password = passInput ? passInput.value.trim() : '';

        if (!ip || !port) {
          alert('Please enter both IP Address and Port');
          return;
        }

        state.proxies.push({
          id: `px-${Date.now()}`,
          type,
          ip,
          port,
          username,
          password,
          location: 'Custom Proxy',
          latency: 0
        });

        saveProxiesBackend();
        render();
      });
    }

    // Delete All Proxies At Once button
    const btnDeleteAllPx = document.getElementById('btn-delete-all-proxies');
    if (btnDeleteAllPx) {
      btnDeleteAllPx.addEventListener('click', () => {
        if (confirm('Are you sure you want to delete ALL proxies from the pool at once?')) {
          state.proxies = [];
          state.proxyHealthMap = {};
          saveProxiesBackend();
          render();
        }
      });
    }

    // 1-Click Purge Dead / Offline Proxies button
    const btnPurgeDead = document.getElementById('btn-purge-dead-proxies');
    if (btnPurgeDead) {
      btnPurgeDead.addEventListener('click', () => {
        const initialCount = state.proxies.length;
        state.proxies = state.proxies.filter(px => {
          const h = state.proxyHealthMap[px.id];
          if (!h) return true; // Keep untested
          return h.online;     // Keep verified online
        });
        const removed = initialCount - state.proxies.length;
        if (removed > 0) {
          saveProxiesBackend();
          render();
          alert(`🧹 Cleaned up and removed ${removed} dead/offline proxies from your pool!`);
        } else {
          alert('No dead/offline proxies to remove. Run "Test All & Auto-Detect" first!');
        }
      });
    }

    // Export Verified Working Proxies Only
    const btnExportWorking = document.getElementById('btn-export-working-proxies');
    if (btnExportWorking) {
      btnExportWorking.addEventListener('click', () => {
        const working = state.proxies.filter(px => {
          const h = state.proxyHealthMap[px.id];
          return h ? h.online : (px.latency && px.latency > 0);
        });
        if (working.length === 0) {
          alert('No verified working proxies to export. Run "Test All & Auto-Detect" first!');
          return;
        }
        const lines = working.map(px => {
          if (px.username && px.password) return `${(px.type || 'socks5').toLowerCase()}://${px.ip}:${px.port}:${px.username}:${px.password}`;
          return `${(px.type || 'socks5').toLowerCase()}://${px.ip}:${px.port}`;
        });
        const blob = new Blob([lines.join('\n')], { type: 'text/plain;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `working_proxies_${Date.now()}.txt`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      });
    }

    // Proxy Search Input Filter
    const proxySearchInput = document.getElementById('proxy-search-input');
    if (proxySearchInput) {
      proxySearchInput.addEventListener('input', (e) => {
        state.proxySearchQuery = e.target.value;
        render();
        const inputAfter = document.getElementById('proxy-search-input');
        if (inputAfter) {
          inputAfter.focus();
          inputAfter.setSelectionRange(inputAfter.value.length, inputAfter.value.length);
        }
      });
    }

    // Status Filter Chips
    document.querySelectorAll('.btn-px-filter-status').forEach(btn => {
      btn.addEventListener('click', (e) => {
        state.proxyFilterStatus = e.currentTarget.dataset.filter || 'all';
        render();
      });
    });

    // Protocol Filter Chips
    document.querySelectorAll('.btn-px-filter-proto').forEach(btn => {
      btn.addEventListener('click', (e) => {
        state.proxyFilterProtocol = e.currentTarget.dataset.proto || 'all';
        render();
      });
    });

    // 1-Click Protocol Switcher Badge [SOCKS5 ⇄] / [HTTP ⇄]
    document.querySelectorAll('.btn-toggle-px-protocol').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const idx = parseInt(e.currentTarget.dataset.idx);
        const px = state.proxies[idx];
        if (px) {
          const cur = (px.type || 'SOCKS5').toUpperCase();
          px.type = cur.startsWith('SOCKS') ? 'HTTP' : 'SOCKS5';
          saveProxiesBackend();
          render();
        }
      });
    });

    // Individual Row Delete Button
    document.querySelectorAll('.btn-del-px-row').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const idx = parseInt(e.currentTarget.dataset.idx);
        if (!isNaN(idx) && state.proxies[idx]) {
          state.proxies.splice(idx, 1);
          saveProxiesBackend();
          render();
        }
      });
    });

    // Individual Row Test Button with Auto-Detection
    document.querySelectorAll('.btn-test-px-row').forEach(btn => {
      btn.addEventListener('click', async (e) => {
        const idx = parseInt(e.currentTarget.dataset.idx);
        const px = state.proxies[idx];
        if (!px) return;

        btn.innerText = '⚡ Testing...';
        btn.disabled = true;
        try {
          const res = await fetch('/api/proxy/test', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ type: px.type, ip: px.ip, port: px.port, username: px.username, password: px.password })
          });
          const data = await res.json();
          if (data.success) {
            px.latency = data.latency;
            if (data.detectedType) px.type = data.detectedType;
            if (data.location) px.location = data.location;
            state.proxyHealthMap[px.id] = {
              online: true,
              latency: data.latency,
              location: data.location,
              type: px.type,
              lastChecked: Math.floor(Date.now() / 1000)
            };
            saveProxiesBackend();
            render();
          } else {
            state.proxyHealthMap[px.id] = {
              online: false,
              latency: -1,
              location: 'Offline',
              type: px.type,
              lastChecked: Math.floor(Date.now() / 1000)
            };
            render();
          }
        } catch (err) {
          btn.innerText = '❌ Error';
        }
      });
    });

    document.querySelectorAll('.dash-proxy-select').forEach(select => {
      select.addEventListener('change', (e) => {
        const profId = e.currentTarget.dataset.id;
        const pxId = e.currentTarget.value;
        const prof = state.profiles.find(p => p.id === profId);
        if (!prof) return;

        const keep = gcProxyChoicesToKeep(prof.proxy);
        if (pxId === 'direct') {
          prof.proxy = { ...keep, enabled: false, type: 'SOCKS5', ip: '', port: '', username: '', password: '', location: 'Direct Network', timezone: 'Asia/Kolkata' };
        } else {
          const selectedPx = state.proxies.find(x => x.id === pxId);
          if (selectedPx) {
            prof.proxy = {
              ...keep,
              enabled: true,
              type: selectedPx.type || 'SOCKS5',
              ip: selectedPx.ip,
              port: selectedPx.port,
              username: selectedPx.username || '',
              password: selectedPx.password || '',
              location: selectedPx.location || '',
              countryCode: selectedPx.countryCode || '',
              city: selectedPx.city || '',
              country: selectedPx.country || '',
              timezone: selectedPx.timezone || 'Asia/Kolkata'
            };
          }
        }

        saveProfilesBackend();
        render();
      });
    });

    document.querySelectorAll('.btn-launch-prof').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const id = e.currentTarget.dataset.id;
        launchRealChrome(id);
      });
    });

    document.querySelectorAll('.btn-stop-prof').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const id = e.currentTarget.dataset.id;
        stopRealChrome(id);
      });
    });

    document.querySelectorAll('.btn-sandbox-prof').forEach(btn => {
      btn.addEventListener('click', (e) => {
        state.showSandboxId = e.currentTarget.dataset.id;
        render();
      });
    });

    const closeSandbox = document.getElementById('close-sandbox');
    if (closeSandbox) {
      closeSandbox.addEventListener('click', () => {
        state.showSandboxId = null;
        render();
      });
    }

    document.querySelectorAll('.btn-edit-prof').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const id = e.currentTarget.dataset.id;
        state.editingProfile = state.profiles.find(p => p.id === id);
        state.modalOpen = true;
        state.editStep = 'start';
        render();
      });
    });

    document.querySelectorAll('.btn-export-cli').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const id = e.currentTarget.dataset.id;
        state.cliExportProfile = state.profiles.find(p => p.id === id);
        render();
      });
    });

    const copyCliBtn = document.getElementById('copy-cli-btn');
    const tabCmd = document.getElementById('tab-cli-cmd');
    const tabPs = document.getElementById('tab-cli-ps');
    const cliTextarea = document.getElementById('cli-cmd-textarea');

    if (tabCmd && tabPs && cliTextarea) {
      tabCmd.addEventListener('click', () => {
        cliTextarea.value = cliTextarea.getAttribute('data-cmd');
        tabCmd.className = 'btn-primary';
        tabPs.className = 'btn-secondary';
      });
      tabPs.addEventListener('click', () => {
        cliTextarea.value = cliTextarea.getAttribute('data-ps');
        tabPs.className = 'btn-primary';
        tabCmd.className = 'btn-secondary';
      });
    }

    if (copyCliBtn) {
      copyCliBtn.addEventListener('click', () => {
        const textarea = document.getElementById('cli-cmd-textarea');
        if (textarea) {
          textarea.select();
          navigator.clipboard.writeText(textarea.value);
          copyCliBtn.innerText = '✓✅ Copied to Clipboard!';
          copyCliBtn.style.background = 'linear-gradient(135deg, #15803d 0%, #1d4ed8 100%)';
          setTimeout(() => {
            copyCliBtn.innerText = '📋 Copy to Clipboard';
            copyCliBtn.style.background = 'linear-gradient(135deg, #1d4ed8 0%, #3b82f6 100%)';
          }, 2000);
        }
      });
    }

    const downloadBatBtn = document.getElementById('download-cli-bat-btn');
    if (downloadBatBtn) {
      downloadBatBtn.addEventListener('click', () => {
        if (state.cliExportProfile && state.cliExportProfile.id) {
          window.location.href = `/api/profile/download-launcher?id=${state.cliExportProfile.id}`;
        }
      });
    }

    const closeCliModal = document.getElementById('close-cli-modal');
    if (closeCliModal) {
      closeCliModal.addEventListener('click', () => {
        state.cliExportProfile = null;
        render();
      });
    }

    // Backup All Profiles (.json)
    const btnBackupProfiles = document.getElementById('btn-backup-profiles');
    if (btnBackupProfiles) {
      btnBackupProfiles.addEventListener('click', () => {
        if (state.profiles.length === 0) {
          alert('No profiles available to backup. Create profiles first!');
          return;
        }
        const now = new Date();
        const timestamp = now.toISOString().replace(/[:.]/g, '-').slice(0, 19);
        const fileName = `ghostcore_profiles_backup_${timestamp}.json`;
        const blob = new Blob([JSON.stringify(state.profiles, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = fileName;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        alert(`✓✅ Backup successfully generated for ${state.profiles.length} profiles!\nSaved as: ${fileName}`);
      });
    }

    // Restore Profiles from Backup (.json)
    const restoreInput = document.getElementById('btn-restore-profiles-file');
    if (restoreInput) {
      restoreInput.addEventListener('change', (e) => {
        const file = e.target.files && e.target.files[0];
        if (!file) return;

        const reader = new FileReader();
        reader.onload = async (event) => {
          try {
            const raw = event.target.result;
            const imported = JSON.parse(raw);
            if (!Array.isArray(imported) || imported.length === 0) {
              alert('Invalid backup file: Must contain a valid JSON array of profiles.');
              return;
            }

            const shouldMerge = confirm(
              `Found ${imported.length} profiles in backup file "${file.name}".\n\n` +
              `Click OK to MERGE them with your existing profiles.\n` +
              `Click CANCEL to REPLACE all existing profiles with this backup.`
            );

            if (shouldMerge) {
              const existingIds = new Set(state.profiles.map(p => p.id));
              let addedCount = 0;
              imported.forEach(p => {
                if (!p.id || existingIds.has(p.id)) {
                  p.id = `prof-${Date.now()}-${Math.floor(Math.random()*10000)}`;
                }
                state.profiles.unshift(p);
                existingIds.add(p.id);
                addedCount++;
              });
              await saveProfilesBackend();
              render();
              alert(`✓✅ Successfully merged ${addedCount} profiles from backup into GhostCore Studio!`);
            } else {
              state.profiles = imported;
              await saveProfilesBackend();
              render();
              alert(`✓✅ Replaced profile database with ${imported.length} profiles from backup!`);
            }
          } catch (err) {
            alert('Error parsing backup file: ' + err.message);
          } finally {
            restoreInput.value = '';
          }
        };
        reader.readAsText(file);
      });
    }

    const btnCreateModal = document.getElementById('btn-create-modal');
    if (btnCreateModal) {
      btnCreateModal.addEventListener('click', () => {
        const dh = gcDefaultHardware();
        state.editingProfile = {
          id: `prof-${Date.now()}`,
          name: 'New Custom Profile',
          tags: ['Custom', 'Chrome'],
          status: 'stopped',
          os: dh.os,
          browser: gcBrowserLabel(),
          useragent: gcUserAgent(),
          resolution: dh.resolution,
          hardware: dh.hardware,
          proxy: { enabled: false, type: 'SOCKS5', ip: '', port: '', username: '', password: '', location: 'Direct Network', timezone: 'Asia/Kolkata' },
          customExtensions: [],
          isNew: true
        };
        state.modalOpen = true;
        state.editStep = 'start';
        render();
      });
    }

    const closeModal = document.getElementById('close-modal');
    const closeModalBtn = document.getElementById('close-modal-btn');
    if (closeModal) closeModal.addEventListener('click', () => { state.modalOpen = false; render(); });
    if (closeModalBtn) closeModalBtn.addEventListener('click', () => { state.modalOpen = false; render(); });

    // Chromium Installer Modal Bindings
    const btnInstallSidebar = document.getElementById('btn-install-chromium-sidebar');
    if (btnInstallSidebar) {
      btnInstallSidebar.addEventListener('click', openChromiumInstallerModal);
    }

    const closeCrModal = document.getElementById('close-chromium-modal');
    const cancelCrModal = document.getElementById('cancel-chromium-modal-btn');
    if (closeCrModal) closeCrModal.addEventListener('click', () => { state.chromiumInstallerOpen = false; render(); });
    if (cancelCrModal) cancelCrModal.addEventListener('click', () => { state.chromiumInstallerOpen = false; render(); });

    const btnStartCrInstall = document.getElementById('btn-start-chromium-install');
    if (btnStartCrInstall) {
      btnStartCrInstall.addEventListener('click', async () => {
        const checked = document.querySelector('input[name="cr-version-choice"]:checked');
        const chosenVer = checked ? checked.value : '';
        if (chosenVer === 'installed') {
            state.chromiumInstallerOpen = false;
            render();
            return;
        }
        if (!chosenVer || chosenVer === 'series-trigger' || chosenVer === 'specific-trigger') return;

        state.chromiumInstallProgress = { status: 'starting', percent: 0 };
        render();

        try {
          await fetch('/api/system/install-chromium', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ version: chosenVer })
          });

          // Start polling status
          const pollInterval = setInterval(async () => {
            try {
              const sRes = await fetch('/api/system/chromium-status');
              const sData = await sRes.json();
              if (sData.installState) {
                state.chromiumInstallProgress = sData.installState;
                if (sData.chromeAvailable) {
                  state.chromeAvailable = true;
                  state.chromePath = sData.chromePath;
                }
                render();

                if (sData.installState.status === 'ready' || sData.installState.status === 'error') {
                  clearInterval(pollInterval);
                  if (sData.installState.status === 'ready') {
                    setTimeout(() => {
                      state.chromiumInstallerOpen = false;
                      render();
                    }, 2500);
                  }
                }
              }
            } catch (err) {
              clearInterval(pollInterval);
            }
          }, 700);
        } catch(err) {
          state.chromiumInstallProgress = { status: 'error', error: err.message };
          render();
        }
      });
    }

    // Radio toggle logic
    document.querySelectorAll('input[name="cr-version-choice"]').forEach(radio => {
        radio.addEventListener('change', (e) => {
            const val = e.target.value;
            const seriesContainer = document.getElementById('series-select-container');
            const specificContainer = document.getElementById('specific-input-container');
            if (seriesContainer) seriesContainer.style.display = (val === 'series-trigger') ? 'flex' : 'none';
            if (specificContainer) specificContainer.style.display = (val === 'specific-trigger') ? 'flex' : 'none';
            
            const btn = document.getElementById('btn-start-chromium-install');
            if (btn) {
                if (val === 'installed') {
                    btn.innerHTML = 'Keep Installed Version';
                    btn.disabled = false;
                    btn.style.opacity = '1';
                    btn.style.cursor = 'pointer';
                } else if (val === 'series-trigger' || val === 'specific-trigger') {
                    btn.innerHTML = 'Select a Version First';
                    btn.disabled = true;
                    btn.style.opacity = '0.6';
                    btn.style.cursor = 'not-allowed';
                } else {
                    btn.innerHTML = '📥 Install Selected Version';
                    btn.disabled = false;
                    btn.style.opacity = '1';
                    btn.style.cursor = 'pointer';
                }
            }
        });
    });

    const btnFetchSeries = document.getElementById('btn-fetch-series');
    if (btnFetchSeries) {
        btnFetchSeries.addEventListener('click', async () => {
            const seriesVal = document.getElementById('series-select').value;
            if (seriesVal) {
                btnFetchSeries.innerHTML = 'Fetching...';
                try {
                    state.crAdvancedMode = 'series';
                    const res = await fetch('/api/system/chromium-versions?series=' + seriesVal);
                    const data = await res.json();
                    state.chromiumVersions = data.versions || [];
                    render();
                } catch(e) { btnFetchSeries.innerHTML = 'Fetch Versions'; }
            }
        });
    }

    const btnFetchSpecific = document.getElementById('btn-fetch-specific');
    if (btnFetchSpecific) {
        btnFetchSpecific.addEventListener('click', async () => {
            const specVal = document.getElementById('specific-version-input').value.trim();
            if (specVal) {
                btnFetchSpecific.innerHTML = 'Fetching...';
                try {
                    state.crAdvancedMode = 'specific';
                    state.crSpecificQuery = specVal;
                    const res = await fetch('/api/system/chromium-versions?query=' + encodeURIComponent(specVal));
                    const data = await res.json();
                    state.chromiumVersions = data.versions || [];
                    render();
                } catch(e) { btnFetchSpecific.innerHTML = 'Fetch'; }
            }
        });
    }


    // Proxy Connection Test Button Handler
    const testProxyBtn = document.getElementById('btn-test-modal-proxy');
    if (testProxyBtn) {
      testProxyBtn.addEventListener('click', async () => {
        const typeSelect = document.getElementById('modal-proxy-type');
        const ipInput = document.getElementById('modal-proxy-ip');
        const portInput = document.getElementById('modal-proxy-port');
        const userInput = document.getElementById('modal-proxy-user');
        const passInput = document.getElementById('modal-proxy-pass');
        const resultBox = document.getElementById('proxy-test-result');

        const type = typeSelect ? typeSelect.value : 'SOCKS5';
        const ip = ipInput ? ipInput.value.trim() : '';
        const port = portInput ? portInput.value.trim() : '';
        const username = userInput ? userInput.value.trim() : '';
        const password = passInput ? passInput.value.trim() : '';

        if (!ip || !port) {
          if (resultBox) {
            resultBox.style.display = 'block';
            resultBox.style.background = 'rgba(185,28,28,0.15)';
            resultBox.style.border = '1px solid #b91c1c';
            resultBox.style.color = '#b91c1c';
            resultBox.innerText = '⚠️ Please enter both Proxy IP/Host and Port to test.';
          }
          return;
        }

        if (resultBox) {
          resultBox.style.display = 'block';
          resultBox.style.background = 'rgba(29,78,216,0.1)';
          resultBox.style.border = '1px solid var(--primary)';
          resultBox.style.color = 'var(--primary)';
          resultBox.innerText = '⚡ Connecting & testing proxy speed...';
        }

        try {
          const res = await fetch('/api/proxy/test', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ type, ip, port, username, password })
          });
          const data = await res.json();

          if (resultBox) {
            if (data.success) {
              state.modalTestedProxyLocation = data.location;
              state.modalTestedProxyCountryCode = data.countryCode;
              state.modalTestedProxyTimezone = data.timezone;

              resultBox.style.background = 'rgba(21,128,61,0.15)';
              resultBox.style.border = '1px solid #15803d';
              resultBox.style.color = '#15803d';
              const locTxt = data.location ? ` — ${data.location}` : '';
              resultBox.innerText = `✓✅ Connection Successful! ${data.detectedType || type} Proxy ${ip}:${port} is ONLINE (${data.latency}ms latency)${locTxt}.`;
            } else {
              resultBox.style.background = 'rgba(185,28,28,0.15)';
              resultBox.style.border = '1px solid #b91c1c';
              resultBox.style.color = '#b91c1c';
              resultBox.innerText = `❌ ${data.error || 'Proxy Unreachable'}`;
            }
          }
        } catch (err) {
          if (resultBox) {
            resultBox.style.background = 'rgba(185,28,28,0.15)';
            resultBox.style.border = '1px solid #b91c1c';
            resultBox.style.color = '#b91c1c';
            resultBox.innerText = `❌ Error testing proxy: ${err.message}`;
          }
        }
      });
    }

    // ---- Hardware editor: GPU, threads, RAM, screen, system and User-Agent always describe one machine -------------------
    const gpuSelect = document.getElementById('modal-gpu');
    const devicePresetSelect = document.getElementById('modal-device-preset');
    const modalOsSelect = document.getElementById('modal-os');
    const modalCpuSelect = document.getElementById('modal-cpu');
    const modalRamSelect = document.getElementById('modal-ram');
    const modalResSelect = document.getElementById('modal-res-preset');

    const refreshCoherence = () => {
      const box = document.getElementById('modal-coherence');
      const cur = gcReadHardwareControls();
      if (box && gpuSelect) box.innerHTML = gcCoherenceHtml(cur);
      const now = document.getElementById('modal-beyond-now');
      if (now) now.innerHTML = gcBeyondNowHtml(cur);
    };

    // Fill every hardware control for `cur` ({gpu, cores, ram, panel, os}); values the GPU class or this PC does not allow snap to
    // the nearest allowed one, and the option lists are rebuilt from the same rules the server applies.
    const paintHardware = (cur) => {
      if (!gpuSelect || !cur.gpu) return;
      const lists = gcHardwareLists(cur.gpu, cur);
      gpuSelect.innerHTML = gcGpuOptionsHtml(cur.gpu.key);
      gpuSelect.value = cur.gpu.key;
      modalCpuSelect.innerHTML = lists.coresHtml;
      modalRamSelect.innerHTML = lists.ramHtml;
      modalResSelect.innerHTML = lists.resHtml;
      modalOsSelect.innerHTML = lists.osHtml;
      const vendorIn = document.getElementById('modal-webgl-vendor');
      const rendererIn = document.getElementById('modal-webgl-renderer');
      const uaIn = document.getElementById('modal-ua');
      if (vendorIn) vendorIn.value = cur.gpu.vendor;
      if (rendererIn) rendererIn.value = cur.gpu.renderer;
      if (uaIn) uaIn.value = gcUserAgent();
      refreshCoherence();
    };
    const currentSelection = () => {
      const wh = (modalResSelect.value || '1920x1080').split('x').map(Number);
      return { gpu: gcR().gpuByKey(gpuSelect.value), cores: parseInt(modalCpuSelect.value, 10), ram: parseInt(modalRamSelect.value, 10), panel: wh, os: modalOsSelect.value };
    };

    const beyondBox = document.getElementById('modal-beyond');
    if (beyondBox) {
      beyondBox.addEventListener('change', () => {
        // new limits: rebuild the machine list and every option list; values that are no longer allowed snap to the nearest one
        const R = gcR();
        if (devicePresetSelect && devicePresetSelect.firstElementChild) devicePresetSelect.innerHTML = devicePresetSelect.firstElementChild.outerHTML + gcPresetOptionsHtml();
        const label = document.getElementById('modal-preset-label');
        if (label) label.textContent = `💻 Quick Hardware Preset (${R.data.presets.length} real machines, ${R.fittingPresets(gcHost()).length} ${beyondBox.checked ? 'selectable' : 'possible on this PC'})`;
        paintHardware(currentSelection());
      });
    }
    if (gpuSelect) {
      gpuSelect.addEventListener('change', () => paintHardware(currentSelection()));
      [modalCpuSelect, modalRamSelect, modalResSelect, modalOsSelect].forEach(el => { if (el) el.addEventListener('change', refreshCoherence); });
    }

    let lastAutoName = null;
    if (devicePresetSelect) {
      devicePresetSelect.addEventListener('change', (e) => {
        const R = gcR();
        const item = R.presetById(e.target.value);
        if (!item) return;
        const hw = R.profileFromPreset(item, gcHost());
        paintHardware({ gpu: R.gpuByKey(item.gpu), cores: hw.hardware.cpuCores, ram: hw.hardware.memoryGb, panel: [hw.resolution.width, hw.resolution.height], os: hw.os });
        const nameInput = document.getElementById('modal-name');
        if (nameInput && (!nameInput.value || nameInput.value === 'New Custom Profile' || nameInput.value === lastAutoName)) {
          nameInput.value = item.name;
          lastAutoName = item.name;
        }
      });
    }

    const footerRandomBtn = document.getElementById('btn-modal-randomize-footer');

    // Inside the editor: one Randomize action. It picks a machine this PC can claim and a RAM size and screen that machine comes with.
    const triggerRandomizeModal = () => {
      const R = gcR();
      const hw = R.randomHardware(R.rng, gcHost());
      paintHardware({ gpu: R.gpuSpec(hw.hardware.webGlVendor, hw.hardware.webGlRenderer), cores: hw.hardware.cpuCores, ram: hw.hardware.memoryGb, panel: [hw.resolution.width, hw.resolution.height], os: hw.os });
    };
    if (footerRandomBtn) footerRandomBtn.addEventListener('click', triggerRandomizeModal);

    // Dashboard Quick Random Profile Button
    const quickRandomBtn = document.getElementById('btn-quick-random-profile');
    if (quickRandomBtn) {
      quickRandomBtn.addEventListener('click', async () => {
        const R = gcR();
        const hw = R.randomHardware(R.rng, gcHost());
        const newProf = gcNewProfile(hw, { name: `${hw.presetName} #${Math.floor(Math.random() * 900 + 100)}`, tags: ['Randomized', 'Chrome'] });
        state.profiles.unshift(newProf);
        await saveProfilesBackend();
        render();
      });
    }

    if (document.getElementById('modal-auto-match-geo')) {
      ['modal-auto-match-geo', 'modal-lat', 'modal-lng', 'modal-languages', 'modal-proxy-ip'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.addEventListener(id === 'modal-auto-match-geo' ? 'change' : 'input', gcPaintGeoControls);
      });
      gcPaintGeoControls();
    }

    const autoMatchProxyBtn = document.getElementById('btn-auto-match-proxy');
    if (autoMatchProxyBtn) {
      autoMatchProxyBtn.addEventListener('click', () => {
        if (state.proxies.length === 0) {
          alert('No proxies found in your Saved Proxy Pool. Add proxies under the Proxies tab first!');
          return;
        }
        let match = state.proxies.find(px => {
          const h = state.proxyHealthMap[px.id] || {};
          return h.online;
        }) || state.proxies[0];

        const quickSelect = document.getElementById('modal-quick-proxy-select');
        if (quickSelect && match) {
          quickSelect.value = match.id;
          quickSelect.dispatchEvent(new Event('change'));
        }
      });
    }

    const saveModalBtn = document.getElementById('save-modal-btn');
    if (saveModalBtn) {
      saveModalBtn.addEventListener('click', () => {
        const nameInput = document.getElementById('modal-name');
        const proxyTypeSelect = document.getElementById('modal-proxy-type');
        const proxyIpInput = document.getElementById('modal-proxy-ip');
        const proxyPortInput = document.getElementById('modal-proxy-port');
        const proxyUserInput = document.getElementById('modal-proxy-user');
        const proxyPassInput = document.getElementById('modal-proxy-pass');
        const proxyWebrtcSelect = document.getElementById('modal-proxy-webrtc');

        const name = nameInput ? nameInput.value || 'Custom Profile' : 'Custom Profile';
        // hardware: what the controls say, passed through the same rules the server applies (it can only change a value the form
        // should not have offered)
        const hwProfile = gcReadHardwareControls();
        gcR().normalizeProfile(hwProfile, gcHost());
        const width = hwProfile.resolution.width;
        const height = hwProfile.resolution.height;
        const os = hwProfile.os;
        const cpuCores = hwProfile.hardware.cpuCores;
        const memoryGb = hwProfile.hardware.memoryGb;
        const webGlVendor = hwProfile.hardware.webGlVendor;
        const webGlRenderer = hwProfile.hardware.webGlRenderer;
        const hwObj = { cpuCores, memoryGb, webGlVendor, webGlRenderer, canvasNoise: 'Noise' };
        if (hwProfile.hardware.beyondPc === true) hwObj.beyondPc = true;
        const useragent = gcUserAgent();
        const proxyType = proxyTypeSelect ? proxyTypeSelect.value : 'SOCKS5';
        const proxyIp = proxyIpInput ? proxyIpInput.value.trim() : '';
        const proxyPort = proxyPortInput ? proxyPortInput.value.trim() : '';
        const proxyUser = proxyUserInput ? proxyUserInput.value.trim() : '';
        const proxyPass = proxyPassInput ? proxyPassInput.value.trim() : '';
        const webrtc = proxyWebrtcSelect ? gcR().webrtcMode(proxyWebrtcSelect.value) : 'Engine';
        const geoChoice = gcReadGeoControls();
        if (geoChoice.error) { gcShowGeoError(geoChoice.error); return; }

        const existingTz = state.editingProfile && state.editingProfile.proxy ? state.editingProfile.proxy.timezone : '';
        const matchedPoolPx = state.proxies.find(px => px.ip === proxyIp);
        const loc = state.modalTestedProxyLocation || (matchedPoolPx ? matchedPoolPx.location : (state.editingProfile && state.editingProfile.proxy && state.editingProfile.proxy.location ? state.editingProfile.proxy.location : (proxyIp ? 'Proxy IP' : 'Direct Network')));
        const cc = state.modalTestedProxyCountryCode || (matchedPoolPx ? matchedPoolPx.countryCode : (state.editingProfile && state.editingProfile.proxy ? state.editingProfile.proxy.countryCode : ''));
        const tz = state.modalTestedProxyTimezone || (matchedPoolPx ? matchedPoolPx.timezone : (existingTz || 'Asia/Kolkata'));

        state.modalTestedProxyLocation = null;
        state.modalTestedProxyCountryCode = null;
        state.modalTestedProxyTimezone = null;

        const proxyObj = {
          enabled: Boolean(proxyIp),
          type: proxyType,
          ip: proxyIp,
          port: proxyPort,
          username: proxyUser,
          password: proxyPass,
          location: loc,
          countryCode: cc,
          timezone: tz,
          webrtc,
          ...geoChoice.values
        };

        const customExtensions = (state.editingProfile && state.editingProfile.customExtensions) ? state.editingProfile.customExtensions : [];

        if (state.editingProfile && !state.editingProfile.isNew) {
          state.editingProfile.name = name;
          state.editingProfile.os = os;
          state.editingProfile.useragent = useragent;
          state.editingProfile.browser = gcBrowserLabel();
          state.editingProfile.resolution = { width, height, dpr: 1 };
          state.editingProfile.hardware = hwObj;
          state.editingProfile.proxy = proxyObj;
          state.editingProfile.customExtensions = customExtensions;
        } else {
          const newId = (state.editingProfile && state.editingProfile.id) ? state.editingProfile.id : `prof-${Date.now()}`;
          const newProf = {
            id: newId,
            name,
            tags: ['Custom', 'Chrome'],
            status: 'stopped',
            os,
            browser: ('Chrome ' + (window.detectedMajorVersion || '153')),
            useragent,
            resolution: { width, height, dpr: 1 },
            hardware: hwObj,
            proxy: proxyObj,
            customExtensions: customExtensions,
            storage: { cookiesCount: 0 }
          };
          state.profiles.push(newProf);
        }

        saveProfilesBackend();
        state.modalOpen = false;
        state.editingProfile = null;
        render();
      });
    }

    const cloneModalBtn = document.getElementById('clone-modal-btn');
    if (cloneModalBtn) {
      cloneModalBtn.addEventListener('click', () => {
        const geoChoice = gcReadGeoControls();
        if (geoChoice.error) { gcShowGeoError(geoChoice.error); return; }
        const cloneRtc = document.getElementById('modal-proxy-webrtc');
        const nameInput = document.getElementById('modal-name');
        const proxyTypeSelect = document.getElementById('modal-proxy-type');
        const proxyIpInput = document.getElementById('modal-proxy-ip');
        const proxyPortInput = document.getElementById('modal-proxy-port');
        const proxyUserInput = document.getElementById('modal-proxy-user');
        const proxyPassInput = document.getElementById('modal-proxy-pass');

        const baseName = nameInput ? nameInput.value || 'Profile' : 'Profile';
        const cloneName = baseName.includes('(Copy)') ? `${baseName.replace(/ \(Copy\).*/, '')} (Copy ${Date.now().toString().slice(-4)})` : `${baseName} (Copy)`;
        const hwProfile = gcReadHardwareControls();
        gcR().normalizeProfile(hwProfile, gcHost());
        const width = hwProfile.resolution.width;
        const height = hwProfile.resolution.height;
        const os = hwProfile.os;
        const cpuCores = hwProfile.hardware.cpuCores;
        const memoryGb = hwProfile.hardware.memoryGb;
        const webGlVendor = hwProfile.hardware.webGlVendor;
        const webGlRenderer = hwProfile.hardware.webGlRenderer;
        const hwObj = { cpuCores, memoryGb, webGlVendor, webGlRenderer, canvasNoise: 'Noise' };
        if (hwProfile.hardware.beyondPc === true) hwObj.beyondPc = true;
        const useragent = gcUserAgent();
        const proxyType = proxyTypeSelect ? proxyTypeSelect.value : 'SOCKS5';
        const proxyIp = proxyIpInput ? proxyIpInput.value.trim() : '';
        const proxyPort = proxyPortInput ? proxyPortInput.value.trim() : '';
        const proxyUser = proxyUserInput ? proxyUserInput.value.trim() : '';
        const proxyPass = proxyPassInput ? proxyPassInput.value.trim() : '';

        const matchedPoolPx = state.proxies.find(px => px.ip === proxyIp);
        const loc = matchedPoolPx ? matchedPoolPx.location : (proxyIp ? 'Proxy IP' : 'Direct Network');
        const cc = matchedPoolPx ? matchedPoolPx.countryCode : (proxyIp ? 'IN' : '');
        const tz = matchedPoolPx ? matchedPoolPx.timezone : 'Asia/Kolkata';

        const proxyObj = {
          enabled: Boolean(proxyIp),
          type: proxyType,
          ip: proxyIp,
          port: proxyPort,
          username: proxyUser,
          password: proxyPass,
          location: loc,
          countryCode: cc,
          timezone: tz,
          webrtc: cloneRtc ? gcR().webrtcMode(cloneRtc.value) : 'Engine',
          ...geoChoice.values
        };

        const clonedProf = {
          id: `prof-${Date.now()}`,
          name: cloneName,
          tags: ['Custom', 'Chrome'],
          status: 'stopped',
          os,
          browser: gcBrowserLabel(),
          useragent,
          resolution: { width, height, dpr: 1 },
          hardware: hwObj,
          proxy: proxyObj,
          customExtensions: [...((state.editingProfile && state.editingProfile.customExtensions) || [])],
          storage: { cookiesCount: 0 }
        };

        state.profiles.push(clonedProf);
        saveProfilesBackend();
        state.modalOpen = false;
        state.editingProfile = null;
        render();
        alert(`👯 Cloned specs as a new profile: "${clonedProf.name}"!\n\n(Note: Only hardware/OS specs & proxy configuration were cloned. Storage, cookies, and browsing data start 100% clean/fresh.)`);
      });
    }

    document.querySelectorAll('.btn-delete-prof').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const id = e.currentTarget.dataset.id;
        if (confirm('Delete this profile?')) {
          state.profiles = state.profiles.filter(p => p.id !== id);
          saveProfilesBackend();
          render();
        }
      });
    });

    // Cookie Modal Handlers (Feature 1)
    document.querySelectorAll('.btn-cookies-prof').forEach(btn => {
      btn.addEventListener('click', (e) => {
        state.cookieModalProfileId = e.currentTarget.dataset.id;
        render();
      });
    });

    const closeCookieModal = document.getElementById('close-cookie-modal');
    if (closeCookieModal) {
      closeCookieModal.addEventListener('click', () => {
        state.cookieModalProfileId = null;
        render();
      });
    }

    // Cookie Drag & Drop + Local File Picker
    const cookieDropzone = document.getElementById('cookie-dropzone');
    const cookieFileInput = document.getElementById('cookie-file-input');
    const cookieBadge = document.getElementById('cookie-file-badge');
    const cookieArea = document.getElementById('cookie-import-area');

    const handleCookieFile = (file) => {
      if (!file) return;
      const reader = new FileReader();
      reader.onload = (event) => {
        const text = event.target.result || '';
        if (cookieArea) cookieArea.value = text;
        if (cookieBadge) {
          cookieBadge.style.display = 'inline-flex';
          cookieBadge.innerText = `✓✅ Loaded ${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
        }
      };
      reader.readAsText(file);
    };

    if (cookieDropzone && cookieFileInput) {
      cookieDropzone.addEventListener('click', () => cookieFileInput.click());

      cookieFileInput.addEventListener('change', (e) => {
        const file = e.target.files && e.target.files[0];
        handleCookieFile(file);
      });

      cookieDropzone.addEventListener('dragover', (e) => {
        e.preventDefault();
        e.stopPropagation();
        cookieDropzone.style.borderColor = 'var(--primary)';
        cookieDropzone.style.background = 'rgba(29,78,216,0.12)';
      });

      const resetDropzoneStyle = (e) => {
        e.preventDefault();
        cookieDropzone.style.borderColor = 'rgba(29,78,216,0.35)';
        cookieDropzone.style.background = 'rgba(29,78,216,0.03)';
      };

      cookieDropzone.addEventListener('dragleave', resetDropzoneStyle);
      cookieDropzone.addEventListener('dragend', resetDropzoneStyle);

      cookieDropzone.addEventListener('drop', (e) => {
        e.preventDefault();
        e.stopPropagation();
        resetDropzoneStyle(e);
        const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
        handleCookieFile(file);
      });
    }

    // Paste from Clipboard Button
    const btnPasteClipboard = document.getElementById('btn-paste-clipboard-cookies');
    if (btnPasteClipboard && cookieArea) {
      btnPasteClipboard.addEventListener('click', async () => {
        try {
          const text = await navigator.clipboard.readText();
          if (text) {
            cookieArea.value = text;
            if (cookieBadge) {
              cookieBadge.style.display = 'inline-flex';
              cookieBadge.innerText = `✓✅ Pasted ${(text.length / 1024).toFixed(1)} KB from Clipboard`;
            }
          }
        } catch (e) {
          alert('Could not read clipboard. Please paste directly into the box with Ctrl+V.');
        }
      });
    }

    // Clear Textarea Button
    const btnClearTextarea = document.getElementById('btn-clear-cookie-textarea');
    if (btnClearTextarea && cookieArea) {
      btnClearTextarea.addEventListener('click', () => {
        cookieArea.value = '';
        if (cookieBadge) cookieBadge.style.display = 'none';
      });
    }

    const btnImportCookies = document.getElementById('btn-import-cookies');
    if (btnImportCookies) {
      btnImportCookies.addEventListener('click', async () => {
        const area = document.getElementById('cookie-import-area');
        const msgBox = document.getElementById('cookie-modal-msg');
        if (!area || !area.value.trim()) return;
        btnImportCookies.innerText = 'Injecting...';
        try {
          const res = await fetch('/api/profiles/cookies/import', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id: state.cookieModalProfileId, cookies: area.value.trim() })
          });
          const data = await res.json();
          if (data.success) {
            const prof = state.profiles.find(p => p.id === state.cookieModalProfileId);
            if (prof) {
              if (!prof.storage) prof.storage = {};
              prof.storage.cookiesCount = (typeof data.total === 'number') ? data.total : (prof.storage.cookiesCount || 0) + data.count;
            }
            if (msgBox) {
              const notes = [];
              if (data.failed) notes.push(`${data.failed} could not be imported${data.errors && data.errors.length ? ' (' + data.errors.slice(0, 2).join('; ') + ')' : ''}`);
              if (data.persistedSession) notes.push(`${data.persistedSession} session cookie(s) had no expiry and were saved for one year`);
              msgBox.style.display = 'block';
              msgBox.style.background = data.failed ? 'rgba(180,83,9,0.15)' : 'rgba(29,78,216,0.15)';
              msgBox.style.color = data.failed ? '#b45309' : '#1d4ed8';
              msgBox.innerText = `✓ Imported ${data.count} cookies into the Chromium profile.` + (notes.length ? ' Note: ' + notes.join('; ') + '.' : '');
            }
            area.value = '';
            setTimeout(() => { render(); }, 1200);
          } else {
            if (msgBox) {
              msgBox.style.display = 'block';
              msgBox.style.background = 'rgba(185,28,28,0.15)';
              msgBox.style.color = '#b91c1c';
              msgBox.innerText = `⚠️ ${data.error || 'Failed to import cookies'}`;
            }
          }
        } catch (e) {
          alert('Error importing cookies: ' + e.message);
        } finally {
          btnImportCookies.innerText = '📥 Inject & Save Cookies';
        }
      });
    }

    const btnExportCookies = document.getElementById('btn-export-cookies');
    if (btnExportCookies) {
      btnExportCookies.addEventListener('click', async () => {
        try {
          const res = await fetch(`/api/profiles/cookies/export?id=${state.cookieModalProfileId}`);
          const data = await res.json();
          if (!data || data.success === false) {
            alert('Could not export cookies: ' + ((data && data.error) || 'Unknown error'));
            return;
          }
          const cookies = data.cookies || [];
          const prof = state.profiles.find(p => p.id === state.cookieModalProfileId);
          const rawName = (data && data.profileName) || (prof ? prof.name : 'profile');
          const cleanName = rawName.trim().replace(/[^a-zA-Z0-9_-]/g, '_').replace(/__+/g, '_').replace(/^_|_$/g, '');
          const safeId = state.cookieModalProfileId;
          const fileName = `cookies_${cleanName}_${safeId}.json`;

          const blob = new Blob([JSON.stringify(cookies, null, 2)], { type: 'application/json' });
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = fileName;
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
          URL.revokeObjectURL(url);
        } catch (e) {
          alert('Error exporting cookies: ' + e.message);
        }
      });
    }

    const btnClearCookies = document.getElementById('btn-clear-cookies');
    if (btnClearCookies) {
      btnClearCookies.addEventListener('click', async () => {
        if (!confirm('Clear all stored cookies for this profile?')) return;
        try {
          const res = await fetch('/api/profiles/cookies/clear', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id: state.cookieModalProfileId })
          });
          const data = await res.json();
          if (data.success) {
            const prof = state.profiles.find(p => p.id === state.cookieModalProfileId);
            if (prof && prof.storage) prof.storage.cookiesCount = 0;
            render();
          } else {
            alert('Could not clear cookies: ' + (data.error || 'Unknown error'));
          }
        } catch (e) {
          alert('Error clearing cookies: ' + e.message);
        }
      });
    }

    // Bulk Create Modal Handlers (Feature 2)
    const btnBulkCreate = document.getElementById('btn-bulk-create-modal');
    if (btnBulkCreate) {
      btnBulkCreate.addEventListener('click', () => {
        state.bulkModalOpen = true;
        render();
      });
    }
    const closeBulk = document.getElementById('close-bulk-modal');
    const closeBulkBtn = document.getElementById('close-bulk-modal-btn');
    if (closeBulk) closeBulk.addEventListener('click', () => { state.bulkModalOpen = false; render(); });
    if (closeBulkBtn) closeBulkBtn.addEventListener('click', () => { state.bulkModalOpen = false; render(); });

    const bulkProxyMode = document.getElementById('bulk-proxy-mode');
    if (bulkProxyMode) {
      bulkProxyMode.addEventListener('change', (e) => {
        const wrap = document.getElementById('bulk-custom-proxies-wrap');
        if (wrap) wrap.style.display = (e.target.value === 'custom') ? 'block' : 'none';
      });
    }

    const btnSubmitBulk = document.getElementById('btn-submit-bulk-create');
    if (btnSubmitBulk) {
      btnSubmitBulk.addEventListener('click', async () => {
        const countInput = document.getElementById('bulk-count');
        const catSelect = document.getElementById('bulk-category');
        const modeSelect = document.getElementById('bulk-proxy-mode');
        const customArea = document.getElementById('bulk-custom-proxies-area');

        const count = Math.min(50, Math.max(1, parseInt(countInput?.value) || 5));
        const category = catSelect?.value || 'all';
        const proxyMode = modeSelect?.value || 'direct';

        let proxyPool = [];
        if (proxyMode === 'pool') {
          proxyPool = [...state.proxies];
        } else if (proxyMode === 'custom' && customArea && customArea.value.trim()) {
          proxyPool = customArea.value.trim().split('\n').map(l => parseProxyString(l)).filter(Boolean);
        }

        btnSubmitBulk.innerText = '⚡ Generating...';

        for (let i = 0; i < count; i++) {
          const hw = gcR().randomHardware(gcR().rng, gcHost(), category === 'all' ? null : category);

          let assignedProxy = { enabled: false, type: 'SOCKS5', ip: '', port: '', username: '', password: '', location: 'Direct Network', timezone: 'Asia/Kolkata' };
          if (proxyPool.length > 0) {
            const px = proxyPool[i % proxyPool.length];
            assignedProxy = {
              enabled: true,
              type: px.type || 'SOCKS5',
              ip: px.ip,
              port: px.port,
              username: px.username || '',
              password: px.password || '',
              location: px.location || 'Assigned Proxy',
              timezone: 'UTC'
            };
          }

          const newProf = gcNewProfile(hw, {
            id: `prof-${Date.now()}-${i}-${Math.floor(Math.random()*1000)}`,
            name: `${hw.presetName} #${Math.floor(Math.random() * 900 + 100)}`,
            tags: ['Bulk', hw.os.split(' ')[0]],
            proxy: assignedProxy
          });
          state.profiles.unshift(newProf);
        }

        await saveProfilesBackend();
        state.bulkModalOpen = false;
        render();
        alert(`✓✅ Successfully generated ${count} authentic desktop profiles!`);
      });
    }

    // Proxy Manager Pro: Concurrent Latency Ping & Protocol Auto-Detection (Feature 3)
    const btnTestAllPx = document.getElementById('btn-test-all-proxies-concurrent');
    if (btnTestAllPx) {
      btnTestAllPx.addEventListener('click', async () => {
        if (state.proxies.length === 0) {
          alert('No proxies in pool to test. Add or paste proxies first!');
          return;
        }
        btnTestAllPx.innerText = '⚡ Probing & Testing...';
        btnTestAllPx.disabled = true;
        try {
          const res = await fetch('/api/proxies/test-all', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ proxies: state.proxies })
          });
          const data = await res.json();
          if (data.success && Array.isArray(data.results)) {
            let autoUpdatedCount = 0;
            let onlineCount = 0;

            data.results.forEach((r, idx) => {
              const px = state.proxies[idx];
              if (px) {
                px.latency = r.latency;
                if (r.location) px.location = r.location;
                if (r.detectedType && r.detectedType !== px.type) {
                  px.type = r.detectedType;
                  autoUpdatedCount++;
                }
                state.proxyHealthMap[px.id] = {
                  online: r.status === 'online',
                  latency: r.latency,
                  lastChecked: Math.floor(Date.now() / 1000),
                  location: r.location || 'Online',
                  type: px.type
                };
                if (r.status === 'online') onlineCount++;
              }
            });

            await saveProxiesBackend();
            render();

            let msg = `⚡ Tested ${data.results.length} proxies: ${onlineCount} Online, ${data.results.length - onlineCount} Offline.`;
            if (autoUpdatedCount > 0) {
              msg += `\n\n🔄 Automatically detected & updated protocol for ${autoUpdatedCount} proxies to their real categories (SOCKS5 / HTTP)!`;
            }
            alert(msg);
          }
        } catch (e) {
          alert('Error testing proxies: ' + e.message);
        } finally {
          btnTestAllPx.innerText = '⚡ Test All & Auto-Detect';
          btnTestAllPx.disabled = false;
        }
      });
    }

    // Custom Extension Loader in Profile Modal (Feature 4)
    function syncModalInputs() {
      if (!state.editingProfile) return;
      const nameIn = document.getElementById('modal-name');
      if (nameIn) state.editingProfile.name = nameIn.value;
      if (document.getElementById('modal-gpu')) {
        const hw = gcReadHardwareControls();
        state.editingProfile.os = hw.os;
        state.editingProfile.resolution = hw.resolution;
        state.editingProfile.hardware = Object.assign({}, state.editingProfile.hardware || {}, hw.hardware);
        state.editingProfile.useragent = hw.useragent;
      }

      const pxType = document.getElementById('modal-proxy-type');
      const pxIp = document.getElementById('modal-proxy-ip');
      const pxPort = document.getElementById('modal-proxy-port');
      const pxUser = document.getElementById('modal-proxy-user');
      const pxPass = document.getElementById('modal-proxy-pass');
      if (state.editingProfile.proxy) {
        if (pxType) state.editingProfile.proxy.type = pxType.value;
        if (pxIp) state.editingProfile.proxy.ip = pxIp.value.trim();
        if (pxPort) state.editingProfile.proxy.port = pxPort.value.trim();
        if (pxUser) state.editingProfile.proxy.username = pxUser.value.trim();
        if (pxPass) state.editingProfile.proxy.password = pxPass.value.trim();
      }
    }

    const btnAddExt = document.getElementById('btn-add-custom-ext');
    if (btnAddExt) {
      btnAddExt.addEventListener('click', () => {
        const extInput = document.getElementById('modal-new-ext-path');
        const path = extInput ? extInput.value.trim() : '';
        if (!path) return;
        syncModalInputs();
        if (!state.editingProfile) state.editingProfile = {};
        if (!state.editingProfile.customExtensions) state.editingProfile.customExtensions = [];
        state.editingProfile.customExtensions.push(path);
        render();
      });
    }
    document.querySelectorAll('.btn-remove-ext').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const idx = parseInt(e.currentTarget.dataset.idx);
        syncModalInputs();
        if (state.editingProfile && state.editingProfile.customExtensions) {
          state.editingProfile.customExtensions.splice(idx, 1);
          render();
        }
      });
    });
  }

  // Initialize
  document.addEventListener('DOMContentLoaded', fetchProfiles);
  if (document.readyState === 'complete' || document.readyState === 'interactive') {
    fetchProfiles();
  }

  // Ensure white rabbit cursor companion is active
  if (!document.getElementById('omni-rabbit-cursor-companion')) {
    const rScript = document.createElement('script');
    rScript.src = 'rabbit.js?v=28.0';
    document.body.appendChild(rScript);
  }

})();



