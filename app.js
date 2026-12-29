// GhostCore dashboard: everything the browser window shows.
//
// How it is built: `state` holds the data, renderPage() draws the page (list, proxies), renderPopup() the window on top of it (editor, cookies ...).
// News from the server redraws the page only, never an open window, so nothing that is being typed is lost.  Changes are sent one profile at a
// time (/api/profiles/update): a second tab, or a save that is still on its way, never writes an old list over new profiles.
(function() {

  let state = {
    profiles: [],
    chromeAvailable: false,
    chromePath: '',
    chromiumInstallerOpen: false,
    chromiumVersions: [],
    chromiumListState: '',          // '' | 'loading' | an error text
    chromiumInstallProgress: null,
    nav: 'profiles',
    activeRunningPids: {},          // profileId -> "Active", or "Port 9222" with the automation port switched on
    launching: [],                  // ids of profiles that are starting right now
    encrypting: [],                 // ids of profiles with a password whose data is being encrypted after they were closed
    launchErrors: {},               // profileId -> { text, at }: why the last start failed
    notes: {},                      // profileId -> [sentences]: what is not right in an open browser
    activity: null,                 // traffic of profiles and proxies, and where each profile came out the last time
    settings: null,                 // the switches of the Settings page
    killSwitch: null,               // the rule in the Windows Firewall, as /api/system/kill-switch says
    engineNews: null,               // is there a newer browser engine?
    newer: false,                   // a newer GhostCore lies in the folder than the one that is running
    restarting: false,
    binned: 0,                      // how many profiles lie in the recycle bin
    hasPassword: false,             // the dashboard has a password
    autoBackup: null,               // where the automatic backup goes, and how the last one went (Settings page)
    noBackup: '',                   // why there was none for days
    scripts: null,                  // the tokens with limited rights (Settings page)
    engineLook: 0,                  // when the server looked for one
    revision: 0,                    // the server's change counter this window has seen
    templates: [],                  // what new profiles can start from (see "Templates, and profiles for one visit")
    templatesOpen: false,
    extensions: [],                 // the library (extension_library.py)
    extensionsOpen: false,
    extensionsBusy: '',             // what is being fetched or looked for just now
    timetable: null,                // null: not loaded yet
    timetableOpen: false,
    bulkTemplate: '',
    searchQuery: '',
    listGroup: 'all',               // which profiles the list shows: 'all', 'none' (without a group) or 'g:' and the name of a group
    listSort: 'added',              // and in which order, see GC_SORTS
    modalOpen: false,
    bulkModalOpen: false,
    cookieModalProfileId: null,
    editingProfile: null,           // a COPY of the profile that is open in the editor
    cliExportProfile: null,
    cli: null,                      // what the server made for the command line window
    showSandboxId: null,
    checkId: null,                  // the profile whose check window is open
    check: null,                    // the check that runs, or the last one, as /api/profiles/check says
    proxies: [],
    selectedProfileIds: [],
    proxyHealthMap: {},
    proxySearchQuery: '',
    proxyFilterStatus: 'all',
    proxyFilterProtocol: 'all',
    proxyGroup: '',                 // '' all of them, 'none' the ones without a group, 'g:NAME' one group
    proxySort: 'added',
    rotating: [],                   // proxies that are getting a new address right now
    proxyTrouble: [],               // open profiles whose proxy does not let them through
    testingProxies: [],
    testingAll: false,
    rowMenuId: null,
    moreMenuOpen: false,
    exportMenuOpen: false,
    cleanMenuOpen: false,
    proxyPasteText: '',
    proxyManualOpen: false,
    editStep: 'start'
  };
  try {                                                                     // (another language was chosen: the page loaded once more, and goes on where it was)
    if (sessionStorage.getItem('ghostcore-page') === 'settings') state.nav = 'settings';
    sessionStorage.removeItem('ghostcore-page');
  } catch (e) { /* it opens with the profiles, then */ }
  window.__GHOSTCORE_STATE__ = state;

  // Escapes text for HTML text and quoted-attribute positions. Everything that comes from a profile, a proxy, an imported
  // backup or the server and is placed into a template goes through this, so a profile named <img onerror=...> is only text.
  function esc(value) {
    return String(value === undefined || value === null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  window.__GHOSTCORE_ESC__ = esc;
  const el = id => document.getElementById(id);
  const many = (n, one, more) => `${n} ${n === 1 ? one : (more || one + 's')}`;
  const gcDay = seconds => new Date(seconds * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  // 1 GB = 1000 MB, as sellers of traffic count
  const gcSize = n => n >= 1e9 ? (n / 1e9).toFixed(2) + ' GB' : n >= 1e8 ? Math.round(n / 1e6) + ' MB' : n >= 1e6 ? (n / 1e6).toFixed(1) + ' MB' : n >= 1000 ? Math.round(n / 1000) + ' KB' : n + ' bytes';
  const copyOf = v => JSON.parse(JSON.stringify(v));

  // ---- Messages and questions ----------------------------------------------------------------------------------------
  // Short messages in a corner instead of windows that stop everything.  kind: ok, info, warn, bad (the last two stay longer).  `more`: { label, do } for a button in it.
  function gcToast(text, kind, more) {
    let box = el('gc-toasts');
    if (!box) {
      box = document.createElement('div');
      box.id = 'gc-toasts';
      document.body.appendChild(box);
    }
    const t = document.createElement('div');
    t.className = `gc-toast gc-toast-${kind || 'ok'}`;
    t.setAttribute('role', kind === 'bad' ? 'alert' : 'status');
    const words = document.createElement('span');
    words.textContent = text;
    const close = document.createElement('button');
    close.type = 'button';
    close.textContent = '✕';
    close.setAttribute('aria-label', 'Close this message');
    close.addEventListener('click', () => t.remove());
    t.append(words);
    if (more) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'gc-toast-do';
      button.textContent = more.label;
      button.addEventListener('click', () => { t.remove(); more.do(); });
      t.append(button);
    }
    t.append(close);
    while (box.children.length >= 4) box.firstElementChild.remove();
    box.appendChild(t);
    setTimeout(() => t.remove(), kind === 'bad' || kind === 'warn' ? 25000 : Math.max(more ? 12000 : 5000, text.length * 70));
    return t;
  }

  // A question with buttons that say what they do (the browser's own confirm() only knows OK and Cancel).
  // `body` is HTML (escape what is not ours).  buttons: [{ value, label, kind, id }].  Resolves to { value, form } or null (closed, Escape).
  // `check(form)` may return a sentence to keep the window open and show it.  `ready(form element)`: called once it is on the page.
  function gcAsk({ title, body, buttons, check, wide, ready }) {
    return new Promise(resolve => {
      const before = document.activeElement;
      const shade = document.createElement('div');
      shade.className = 'gc-ask-shade';
      shade.innerHTML = `
        <form class="gc-ask glass-panel" role="dialog" aria-modal="true" aria-label="${esc(title)}" tabindex="-1" style="${wide ? 'max-width: 720px;' : ''}">
          <h3>${esc(title)}</h3>
          <div class="gc-ask-body">${body || ''}</div>
          <div class="gc-ask-error" role="alert" hidden></div>
          <div class="gc-ask-buttons">
            ${buttons.map(b => `<button type="button" class="${b.kind === 'danger' ? 'btn-danger' : b.kind === 'primary' ? 'btn-primary' : 'btn-secondary'}" id="${esc(b.id || 'gc-ask-' + b.value)}" data-value="${esc(b.value)}">${esc(b.label)}</button>`).join('')}
          </div>
        </form>`;
      const form = shade.querySelector('form');
      const read = () => {
        const out = {};
        form.querySelectorAll('input[name], select[name], textarea[name]').forEach(i => {
          if (i.type === 'checkbox') { if (i.value === 'on') out[i.name] = i.checked; else { out[i.name] = out[i.name] || []; if (i.checked) out[i.name].push(i.value); } }
          else if (i.type === 'radio') { if (i.checked) out[i.name] = i.value; }
          else out[i.name] = i.value;
        });
        return out;
      };
      const done = value => {
        document.removeEventListener('keydown', keys, true);
        shade.remove();
        if (before && before.isConnected && before.focus) before.focus();
        resolve(value);
      };
      const press = value => {
        const answer = read(), wrong = value !== 'cancel' && check ? check(answer, value) : '';
        if (wrong) {
          const box = form.querySelector('.gc-ask-error');
          box.textContent = wrong; box.hidden = false;
          return;
        }
        done(value === 'cancel' ? null : { value, form: answer });
      };
      const keys = e => {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(null); }
        if (e.key === 'Tab') {                         // the keyboard stays inside the window
          const all = Array.from(form.querySelectorAll('button, input, select, textarea')).filter(x => !x.disabled && x.offsetParent);
          if (!all.length) return;
          const at = all.indexOf(document.activeElement);
          if (e.shiftKey ? at <= 0 : at === all.length - 1) { e.preventDefault(); all[e.shiftKey ? all.length - 1 : 0].focus(); }
        }
      };
      form.querySelectorAll('.gc-ask-buttons button').forEach(b => b.addEventListener('click', () => press(b.dataset.value)));
      form.addEventListener('submit', e => { e.preventDefault(); const main = buttons.find(b => b.kind === 'primary'); if (main) press(main.value); });
      document.addEventListener('keydown', keys, true);
      document.body.appendChild(shade);
      if (ready) ready(form);
      (Array.from(form.querySelectorAll('.gc-ask-body input:not([type=checkbox]):not([type=radio]), .gc-ask-body select')).find(x => x.offsetParent) || form.querySelector('.gc-ask-buttons button') || form).focus();
    });
  }

  function gcDownload(name, text, type) {
    const url = URL.createObjectURL(new Blob([text], { type: type || 'text/plain;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }
  const gcStamp = () => new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);

  // ---- Talking to the server -----------------------------------------------------------------------------------------
  // One place for every call: returns the answer, or throws an Error whose message is a sentence for the person.
  async function gcApi(path, body, headers) {
    let res, data = null;
    try {
      res = await fetch(path, body === undefined ? { headers: headers || {} } : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    } catch (e) {
      throw new Error('GhostCore does not answer. Does it still run?');
    }
    try { data = await res.json(); } catch (e) {}
    if (res.status === 403 && data && data.ask === 'password' && await gcTypeAgain()) return gcApi(path, body, headers);
    if (!res.ok || !data) {
      const problem = new Error((data && data.error) || `GhostCore answered with an error (${res.status}).`);
      problem.status = res.status;
      problem.data = data || {};
      throw problem;
    }
    return data;
  }

  // ---- The password of the dashboard (dashboard_lock.py) ---------------------------------------------------------------
  // It is asked for again before a password or a cookie leaves GhostCore, unless it was typed in just now.  True: it was right.
  async function gcTypeAgain() {
    for (let wrong = ''; ;) {
      const answer = await gcAsk({
        title: 'Type the password of the dashboard',
        body: `<p>GhostCore asks again before it gives out something secret.</p><label class="gc-ask-field">Password<input type="password" name="entered" class="input-field" autocomplete="current-password"></label>${wrong ? `<p class="gc-ask-error">${esc(wrong)}</p>` : ''}`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Go on', kind: 'primary' }]
      });
      if (!answer) return false;
      try { await gcApi('/api/lock/confirm', { entered: answer.form.entered }); return true; } catch (e) { if (e.status !== 400) throw e; wrong = e.message; }
    }
  }
  async function gcLockNow() {
    try { await gcApi('/api/lock/now', {}); location.reload(); } catch (e) { gcToast(e.message, 'bad'); }
  }
  async function gcSetDashboardPassword(what) {          // 'set', 'change' or 'remove'
    const old = what !== 'set', fresh = what !== 'remove';
    for (let wrong = ''; ;) {
      const answer = await gcAsk({
        title: { set: 'Set a password for the dashboard', change: 'Change the password of the dashboard', remove: 'Remove the password of the dashboard?' }[what],
        body: `${what === 'set' ? '<p>GhostCore asks for it when it was started, and after some minutes without use. Open profiles run on.</p>' : what === 'remove' ? '<p>Then everybody who sits at this PC can open the dashboard again.</p>' : ''}
          ${old ? '<label class="gc-ask-field">The password now<input type="password" name="old" class="input-field" autocomplete="current-password"></label>' : ''}
          ${fresh ? `<label class="gc-ask-field">${old ? 'New password' : 'Password'}<input type="password" name="new" class="input-field" autocomplete="new-password"></label>
          <label class="gc-ask-field">The same again<input type="password" name="again" class="input-field" autocomplete="new-password"></label>` : ''}
          ${what === 'set' ? '<p class="gc-ask-hint">It keeps out somebody who sits down at this PC. It does not protect the files on the disk: whoever can open your folders gets past it. That is also how you get in when you forget it (README.md, Password and lock).</p>' : ''}
          ${wrong ? `<p class="gc-ask-error">${esc(wrong)}</p>` : ''}`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: { set: 'Set the password', change: 'Change it', remove: 'Remove it' }[what], kind: what === 'remove' ? 'danger' : 'primary' }],
        check: f => fresh && f.new.length < 6 ? 'Use at least 6 characters.' : fresh && f.new !== f.again ? 'The two passwords are not the same.' : ''
      });
      if (!answer) return;
      try {
        state.hasPassword = (await gcApi('/api/lock/password', { old: answer.form.old, new: fresh ? answer.form.new : '' })).hasPassword;
        renderPage();
        gcToast({ set: 'The dashboard has a password now.', change: 'The password was changed. Other browsers have to type it in again.', remove: 'The dashboard has no password any more.' }[what]);
        return;
      } catch (e) { if (e.status !== 400) { gcToast(e.message, 'bad'); return; } wrong = e.message; }
    }
  }
  // How long nobody has touched this page: the server puts it together with what other windows say, and locks the dashboard when the time is over.
  let gcTouched = Date.now();
  ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart'].forEach(what => window.addEventListener(what, () => { gcTouched = Date.now(); const bar = el('gc-locks-soon'); if (bar) bar.remove(); }, { passive: true, capture: true }));
  const gcIdleSeconds = () => el('gc-work') ? 0 : Math.floor((Date.now() - gcTouched) / 1000);      // (packing a big profile takes a while, and must not be cut off)
  function gcLocksSoon(seconds) {
    let bar = el('gc-locks-soon');
    if (typeof seconds !== 'number' || seconds > 60 || gcIdleSeconds() < 3) { if (bar) bar.remove(); return; }
    if (!bar) {
      bar = document.createElement('div');
      bar.id = 'gc-locks-soon';
      bar.setAttribute('role', 'alert');
      document.body.appendChild(bar);
    }
    bar.textContent = `Nobody is using the dashboard. It locks itself in ${seconds} seconds; what you have not saved here is lost then. Move the mouse to stay.`;
  }

  // Profiles this window has changed and is still saving: they are shown as changed, whatever list arrives in between.
  const gcPending = new Map();
  function gcWithPending(list) {
    if (!gcPending.size) return list;
    const out = list.map(p => gcPending.get(p.id) || p);
    const known = new Set(out.map(p => p.id));
    gcPending.forEach((p, id) => { if (!known.has(id)) out.unshift(p); });
    return out;
  }
  const gcDeleting = new Set();                         // profiles this window is deleting right now: nothing has to be said about them twice
  // Take over a list from the server; false when it is older than what this window has seen already.
  function gcTakeProfiles(list, revision) {
    if (typeof revision === 'number') {
      if (revision < state.revision) return false;
      state.revision = revision;
    }
    const before = state.profiles;
    state.profiles = gcWithPending(list);
    const ids = new Set(state.profiles.map(p => p.id)), gone = before.filter(p => p.throwAway === true && !ids.has(p.id) && !gcDeleting.has(p.id));
    if (gone.length) gcToast(gone.length === 1 ? `"${gone[0].name}" was closed and is erased.` : `${gone.length} throw-away profiles were closed and are erased.`, 'info');
    state.selectedProfileIds = (state.selectedProfileIds || []).filter(id => ids.has(id));
    return true;
  }

  // Fetch profiles, proxies and proxy health
  async function fetchProfiles() {
    try {
      const [data, pool, health, templates, library] = await Promise.all([gcApi('/api/profiles'), gcApi('/api/proxies').catch(() => null), gcApi('/api/proxies/health').catch(() => null),
        gcApi('/api/templates').catch(() => null), gcApi('/api/extensions').catch(() => null)]);
      state.revision = 0;
      gcTakeProfiles(data.profiles || [], data.revision);
      if (pool) {
        state.proxies = pool.proxies || [];
        if (typeof pool.revision === 'number' && typeof data.revision === 'number') state.revision = Math.min(pool.revision, data.revision);     // the older one: the next look then notices what changed in between
      }
      if (health) state.proxyHealthMap = health.health || {};
      if (templates) state.templates = templates.templates || [];
      if (library) state.extensions = library.extensions || [];
      state.chromePath = data.chromePath || '';
      state.profilesDir = data.profilesDir || '';
      state.chromeAvailable = data.chromeAvailable;
      state.binned = data.binned || 0;
      state.hasPassword = data.hasPassword === true;
      state.profiles.forEach(p => { if (p.status === 'running' && p.pid) state.activeRunningPids[p.id] = p.pid; });
      gcRefreshPage();
      pollActivity();
      return true;
    } catch (err) {
      console.error('GhostCore: the profiles could not be loaded:', err.message);
      if (err.status !== 401 && !state.profiles.length) gcToast('The profiles could not be loaded: ' + err.message, 'bad');
      return false;
    }
  }

  // Save these profiles (complete records) and leave all others alone.  They are shown at once; when the server refuses, the list goes back to
  // what is really stored and the reason is shown.  Returns '' or the reason.
  async function gcSaveProfiles(changed, options) {
    changed.forEach(p => gcPending.set(p.id, p));
    state.profiles = gcWithPending(state.profiles);
    renderPage();
    const forget = () => changed.forEach(p => { if (gcPending.get(p.id) === p) gcPending.delete(p.id); });
    try {
      const data = await gcApi('/api/profiles/update', { upsert: changed, position: (options && options.position) || 'start' });
      forget();
      if (!gcTakeProfiles(data.profiles, data.revision)) await fetchProfiles();
      gcRefreshPage();
      return '';
    } catch (e) {
      forget();
      await fetchProfiles();
      if (!options || !options.quiet) gcToast('Not saved: ' + e.message, 'bad');
      return e.message;
    }
  }

  async function gcSaveProxies(change, path) {
    try {
      const data = await gcApi(path || '/api/proxies/update', change);
      state.proxies = data.proxies || [];
      if (typeof data.revision === 'number') state.revision = Math.max(state.revision, data.revision);
      renderPage();
      return data;
    } catch (e) {
      gcToast('Not saved: ' + e.message, 'bad');
      await fetchProfiles();
      return null;
    }
  }

  // Add proxies to the pool; one that is there already (same address, port and user name) is updated instead of added again.  Says how many: { fresh, same, updated }.
  const gcAddProxies = found => gcSaveProxies({ proxies: found }, '/api/proxies/add');

  // Proxy passwords stay in the server.  What this page gets is a stand-in for each of them ("gckept:..."): good for saving, testing and comparing, but no password.
  // A password field with a stored one is empty and says so; typing replaces it.
  const gcIsKept = v => String(v || '').startsWith('gckept:');
  const gcPasswordHint = v => gcIsKept(v) ? 'Saved, not shown' : 'Password';
  function gcSetPassword(id, value) {
    const x = el(id);
    if (!x) return;
    x.type = 'password';
    x.value = gcIsKept(value) ? '' : value || '';
    x.placeholder = gcPasswordHint(value);
    if (gcIsKept(value)) x.dataset.kept = value; else delete x.dataset.kept;
    gcPaintEye(x);
  }
  const gcPassword = id => { const x = el(id); return x ? x.value || x.dataset.kept || '' : ''; };
  function gcPaintEye(x) {
    const eye = document.querySelector(`[data-shows="${x.id}"]`);
    if (eye) { eye.textContent = x.type === 'text' ? 'Hide' : 'Show'; eye.hidden = !x.value && !x.dataset.kept; }
  }
  function gcBindPassword(id, userId) {
    const x = el(id), eye = document.querySelector(`[data-shows="${id}"]`), user = el(userId);
    x.addEventListener('input', () => gcPaintEye(x));
    user.addEventListener('input', () => { if (!user.value.trim() && x.dataset.kept) gcSetPassword(id, ''); });        // no user name any more: then its password goes too
    eye.addEventListener('click', async () => {
      if (x.type === 'text') { x.type = 'password'; gcPaintEye(x); return; }
      if (!x.value && x.dataset.kept) {
        try { const { plain } = await gcApi('/api/proxy/password', { password: x.dataset.kept }); gcSetPassword(id, plain); } catch (e) { gcToast(e.message, 'bad'); return; }
      }
      x.type = 'text';
      gcPaintEye(x);
    });
  }
  let gcIdCount = 0;
  const gcNewId = kind => `${kind}-${Date.now()}-${(++gcIdCount).toString(36)}${Math.random().toString(36).slice(2, 6)}`;

  // ---- Starting and stopping -----------------------------------------------------------------------------------------
  function gcIsRunning(p) { return !!state.activeRunningPids[p.id]; }

  // The password of one profile, asked for when it is opened.  `wrong`: what the server said to the last one.  Returns '' after a no.
  async function gcAskProfilePassword(id, wrong) {
    const answer = await gcAsk({
      title: `Password of "${gcNameOf(id)}"`,
      body: `<label class="gc-ask-field">Password<input type="password" name="entered" class="input-field" autocomplete="off"></label>${wrong ? `<p class="gc-ask-error">${esc(wrong)}</p>` : ''}
        <p class="gc-ask-hint">Its cookies and logins are encrypted while it is closed. GhostCore cannot open them without the password.</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Open it', kind: 'primary' }],
      check: f => f.entered ? '' : 'Type the password.'
    });
    return answer ? answer.form.entered : '';
  }
  // Give a profile a password, another one, or none.
  async function gcProfilePassword(id) {
    const p = state.profiles.find(x => x.id === id);
    if (!p) return;
    for (let wrong = ''; ;) {
      const old = p.locked === true, answer = await gcAsk({
        title: old ? `The password of "${p.name}"` : `A password for "${p.name}"`,
        body: `${old ? '<label class="gc-ask-field">The password now<input type="password" name="old" class="input-field" autocomplete="off"></label>'
            : '<p>Everything this profile stores (cookies, logins, history, open tabs) is then encrypted whenever it is closed, and GhostCore asks for the password when you open it.</p>'}
          <label class="gc-ask-field">${old ? 'New password' : 'Password'}<input type="password" name="new" class="input-field" autocomplete="new-password"></label>
          <label class="gc-ask-field">The same again<input type="password" name="again" class="input-field" autocomplete="new-password"></label>
          ${old ? '' : `<p><strong>Forgotten means lost:</strong> nobody can open the profile without its password, GhostCore neither.</p>
          <p class="gc-ask-hint">While it is open, its data lies on the disk as in any browser. The timetable cannot open it, and pages it loaded are not kept for the next time.</p>`}
          ${wrong ? `<p class="gc-ask-error">${esc(wrong)}</p>` : ''}`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, ...(old ? [{ value: 'remove', label: 'No password any more', kind: 'danger' }] : []), { value: 'ok', label: old ? 'Change it' : 'Set the password', kind: 'primary' }],
        check: (f, value) => value === 'remove' ? (f.old ? '' : 'Type the password it has now.') : f.new.length < 8 ? 'Use at least 8 characters.' : f.new !== f.again ? 'The two passwords are not the same.' : ''
      });
      if (!answer) return;
      const gone = answer.value === 'remove';
      try {
        const data = await gcApi('/api/profiles/password', { id, ...(old ? { old: answer.form.old } : {}), ...(gone ? {} : { new: answer.form.new }) });
        if (data.locked) p.locked = true; else delete p.locked;
        renderPage();
        gcToast(gone ? `"${p.name}" has no password any more.` : old ? `"${p.name}" has another password now.` : `"${p.name}" has a password now.${gcIsRunning(p) ? ' It is encrypted when you close it.' : ''}`);
        return;
      } catch (e) { if (e.status !== 423) { gcToast(e.message, 'bad'); return; } wrong = e.message; }
    }
  }

  // `accept`: what the person said yes to after a start that waited for an answer (a list: 'country', 'killswitch').  `password`: of a profile that has one.
  // `typed`: the passwords that were typed for a whole selection, tried before anybody is asked again.
  async function launchRealChrome(profileId, accept, password, typed) {
    if (!state.chromeAvailable) {
      openChromiumInstallerModal();
      return false;
    }
    delete state.launchErrors[profileId];
    if (!state.launching.includes(profileId)) state.launching = state.launching.concat(profileId);
    renderPage();
    try {
      await gcApi('/api/profiles/launch', { id: profileId, front: true, ...(accept ? { accept } : {}), ...(password ? { password } : {}) });
      return true;                                       // it is starting; the next look at the server says how it went
    } catch (e) {
      state.launching = state.launching.filter(id => id !== profileId);
      if (e.data && e.data.ask === 'password') {
        renderPage();
        const known = typed && typed.untried.length, next = known ? typed.untried.shift() : await gcAskProfilePassword(profileId, e.data.wrong && (!typed || typed.asked) ? e.message : '');
        if (typed && !known) { typed.asked = true; if (next && !typed.all.includes(next)) typed.all.push(next); }
        return next ? launchRealChrome(profileId, accept, next, typed) : false;
      }
      if (e.data && e.data.notInstalled) {
        openChromiumInstallerModal();
      } else {
        state.launchErrors[profileId] = { text: e.message, at: Math.floor(Date.now() / 1000) };
        gcSeenErrors[profileId] = state.launchErrors[profileId].at;
        gcToast(`"${gcNameOf(profileId)}" was not started: ${e.message}`, 'bad');
      }
      renderPage();
      return false;
    }
  }

  // Several profiles: three at a time.  All at once would make every one of them slow (each start asks the proxy for its place first).
  async function gcLaunchMany(ids) {
    const todo = ids.filter(id => !state.activeRunningPids[id] && !state.launching.includes(id));
    if (!todo.length) { gcToast('The selected profiles are running already.', 'info'); return; }
    if (!state.chromeAvailable) { openChromiumInstallerModal(); return; }
    const locked = todo.filter(id => (state.profiles.find(p => p.id === id) || {}).locked), free = todo.filter(id => !locked.includes(id)), passwords = [];
    const started = async id => { for (let i = 0; i < 200 && state.launching.includes(id); i++) await new Promise(r => setTimeout(r, 300)); };
    const worker = async () => {
      while (free.length) {
        const id = free.shift();
        if (await launchRealChrome(id)) await started(id);
      }
    };
    for (const id of locked) {                           // these first, one after the other: they may ask, and the same password often opens several
      const typed = { all: passwords, untried: passwords.slice() };
      if (await launchRealChrome(id, undefined, undefined, typed)) await started(id);
    }
    await Promise.all([worker(), worker(), worker()]);
  }

  async function stopRealChrome(profileId) {
    try {
      await gcApi('/api/profiles/stop', { id: profileId });
      delete state.activeRunningPids[profileId];
      delete state.notes[profileId];
      gcRefreshPage();
    } catch (e) {
      gcToast(`"${gcNameOf(profileId)}" could not be stopped: ${e.message}`, 'bad');
    }
  }
  const gcNameOf = id => (state.profiles.find(p => p.id === id) || {}).name || id;

  // ---- Looking at the server -----------------------------------------------------------------------------------------
  const gcOpenedAt = Math.floor(Date.now() / 1000);
  const gcSeenErrors = {}, gcSeenWarnings = {};          // which failed starts, and which warnings, have been announced
  let gcPollBusy = false, gcMisses = 0;
  const gcLook = () => JSON.stringify([state.activeRunningPids, state.launching, state.encrypting, state.notes, state.launchErrors, state.newer, state.noBackup, state.proxyTrouble]);

  function gcConnectionLost(lost) {
    let bar = el('gc-offline');
    if (!lost) { if (bar) bar.remove(); return; }
    if (bar) return;
    bar = document.createElement('div');
    bar.id = 'gc-offline';
    bar.setAttribute('role', 'alert');
    bar.textContent = 'GhostCore has stopped. Start it again with start.bat; this page then goes on by itself. Open windows load nothing new until then.';
    document.body.appendChild(bar);
  }

  async function pollActiveProfiles() {
    if (gcPollBusy) return;
    gcPollBusy = true;
    try {
      const data = await gcApi('/api/profiles/active', undefined, { 'X-GhostCore-Idle': String(gcIdleSeconds()) });
      gcLocksSoon(data.locksIn);
      const wasAway = gcMisses >= 3;
      gcMisses = 0;
      gcConnectionLost(false);
      const before = gcLook(), wasOpen = Object.keys(state.activeRunningPids).sort().join();
      state.activeRunningPids = data.activePids || {};
      if (Object.keys(state.activeRunningPids).sort().join() !== wasOpen) setTimeout(pollActivity, 0);     // "last used" is different now
      state.launching = data.launching || [];
      state.encrypting = data.encrypting || [];
      state.notes = data.notes || {};
      state.launchErrors = data.errors || {};
      state.newer = data.newer === true;
      state.proxyTrouble = data.proxyTrouble || [];
      state.noBackup = data.noBackup || '';
      Object.keys(state.launchErrors).forEach(id => {
        const e = state.launchErrors[id];
        if (gcSeenErrors[id] === e.at) return;
        gcSeenErrors[id] = e.at;
        if (e.at >= gcOpenedAt - 2) gcToast(e.erase || e.encrypt ? `"${gcNameOf(id)}": ${e.text}` : e.ask ? `"${gcNameOf(id)}" waits for your yes. ${e.text}` : `"${gcNameOf(id)}" was not started: ${e.text}`, e.ask || e.erase || e.encrypt ? 'warn' : 'bad');
      });
      Object.entries(data.warnings || {}).forEach(([id, w]) => {      // another country, an address two profiles share
        if (gcSeenWarnings[id] === w.at) return;
        gcSeenWarnings[id] = w.at;
        if (w.at >= gcOpenedAt - 2) gcToast(`"${gcNameOf(id)}": ${w.text}`, 'warn');
      });
      if (data.engineLook && data.engineLook !== state.engineLook) gcLoadEngineNews(data.engineLook);
      state.profiles.forEach(p => { p.status = state.activeRunningPids[p.id] ? 'running' : 'stopped'; });
      if (wasAway || (typeof data.revision === 'number' && data.revision !== state.revision && !gcPending.size)) {
        await fetchProfiles();                           // changed in another tab, by a test, or while this page was away
      } else if (gcLook() !== before) {
        gcRefreshPage();
      }
    } catch (e) {
      if (e.status === undefined && !state.restarting && ++gcMisses === 3) gcConnectionLost(true);
    } finally {
      gcPollBusy = false;
    }
  }

  async function pollProxyHealth() {
    if (state.nav !== 'proxies' && !state.modalOpen) return;
    try {
      const data = await gcApi('/api/proxies/health');
      const news = JSON.stringify(data.health || {});
      if (news !== JSON.stringify(state.proxyHealthMap)) {
        state.proxyHealthMap = data.health || {};
        gcRefreshPage();
      }
    } catch (err) {}
  }

  // ---- Traffic -------------------------------------------------------------------------------------------------------
  // The numbers change all the time while a browser is open, so only their text is replaced, never the page around them.
  const gcSum = pair => (pair ? pair[0] + pair[1] : 0);
  function gcTraffic(kind, id) { return ((state.activity || {}).traffic || {})[kind] && state.activity.traffic[kind][id] || null; }
  function gcTrafficText(kind, id) {
    const t = gcTraffic(kind, id);
    return t && gcSum(t.total) ? `${gcSize(gcSum(t.month))} this month` : '';
  }
  function gcTrafficMore(kind, id) {
    const t = gcTraffic(kind, id);
    return t && gcSum(t.total) ? `This month ${gcSize(t.month[0])} received and ${gcSize(t.month[1])} sent. ${gcSize(gcSum(t.total))} in all since ${gcDay(t.since)}. Counted between this PC and the proxy.` : '';
  }
  const gcTrafficSpan = (kind, id) => `<span class="gc-traffic" data-traffic="${kind}" data-of="${esc(id)}" title="${esc(gcTrafficMore(kind, id))}">${esc(gcTrafficText(kind, id))}</span>`;
  function gcPaintTraffic() {
    document.querySelectorAll('[data-traffic]').forEach(x => {
      const text = gcTrafficText(x.dataset.traffic, x.dataset.of);
      if (x.textContent !== text) x.textContent = text;
      x.title = gcTrafficMore(x.dataset.traffic, x.dataset.of);
    });
    document.querySelectorAll('[data-traffic-total]').forEach(x => {
      const t = gcTraffic(x.dataset.trafficTotal, x.dataset.of), text = t && gcSum(t.total) ? `${gcSize(gcSum(t.total))} since ${gcDay(t.since)}` : '';
      if (x.textContent !== text) x.textContent = text;
    });
    const all = el('gc-traffic-all');
    if (all) all.textContent = gcTrafficAll();
  }
  function gcTrafficAll() {
    const t = ((state.activity || {}).traffic || {}).all;
    return t && gcSum(t.total) ? `This month: ${gcSize(gcSum(t.month))}. In all: ${gcSize(gcSum(t.total))} since ${gcDay(t.since)}.` : 'Nothing has been counted yet.';
  }
  async function pollActivity() {
    if (document.hidden) return;
    try {
      const order = () => state.nav === 'profiles' && state.listSort === 'used' ? gcShownProfiles().map(p => p.id).join() : '', before = order();
      state.activity = await gcApi('/api/activity');
      if (order() !== before) gcRefreshPage(); else { gcPaintTraffic(); gcPaintUsed(); }
    } catch (e) {}
  }
  async function gcResetTraffic(what, title, body) {
    const answer = await gcAsk({ title, body, buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Set to zero', kind: 'primary' }] });
    if (!answer) return;
    try { state.activity = await gcApi('/api/activity/reset', what); gcPaintTraffic(); renderPage(); } catch (e) { gcToast(e.message, 'bad'); }
  }

  setInterval(pollActiveProfiles, 1500);
  setInterval(pollProxyHealth, 5000);
  setInterval(pollActivity, 10000);

  // A popup whose drawing code throws used to leave its state flag set, so every later render() threw too and no button reacted
  // until the page was reloaded.  Draw such a popup as nothing, clear its flag and log the reason.
  function gcSafeModal(name, draw, forget) {
    try { return draw(); }
    catch (e) { console.error('GhostCore: the "' + name + '" popup could not be drawn', e); try { forget(); } catch (e2) {} return ''; }
  }

  // ---- Browser engine window -----------------------------------------------------------------------------------------
  async function openChromiumInstallerModal() {
    state.chromiumInstallerOpen = true;
    state.crAdvancedMode = null;
    state.crSpecificQuery = '';
    state.chromiumVersions = [];
    await gcLoadVersions('');
  }

  async function gcLoadVersions(query) {
    state.chromiumListState = 'loading';
    renderPopup();
    try {
      const data = await gcApi('/api/system/chromium-versions' + query);
      state.chromiumVersions = data.versions || [];
      state.chromiumListState = '';
      state.chromiumListFrom = data.listFrom || '';
      state.previousEngine = data.previousEngine === true;
      state.chromeAvailable = data.chromeAvailable || false;
      state.chromePath = data.chromePath || '';
      if (data.availableSeries) state.availableSeries = data.availableSeries;
      // (an update that has just been clicked: this answer can be from the moment before)
      if (data.installState && !(gcInstalling() && !GC_BUSY.includes(data.installState.status))) state.chromiumInstallProgress = data.installState;
    } catch (err) {
      state.chromiumListState = err.message;
    }
    if (state.chromiumInstallerOpen) renderPopup();
    if (gcInstalling()) gcWatchInstall();
  }
  const GC_BUSY = ['starting', 'downloading', 'extracting'];
  function gcInstalling() { return GC_BUSY.includes((state.chromiumInstallProgress || {}).status); }

  // ---- A newer GhostCore ---------------------------------------------------------------------------------------------
  // After an update this page is the new one already (it is read from the folder), but the program behind it is the old one until it starts again.
  function renderNewer() {
    if (state.restarting) return '<div class="gc-news" id="gc-newer" role="status"><div><strong>GhostCore starts again...</strong><p>This page goes on by itself in a few seconds.</p></div></div>';
    if (!state.newer && window.GC_BUILD !== 'old') return '';
    const open = Object.keys(state.activeRunningPids).length, byItself = window.GC_ICON && window.GC_BUILD !== 'old';
    return `
      <div class="gc-news" id="gc-newer" role="status">
        <div>
          <strong>GhostCore was updated. Start it again to use the new version.</strong>
          <p>Until then some of what is new on this page does not work.${byItself ? '' : ` ${open ? 'Stop the open profiles first, then' : 'To do that,'} start it once more with start.bat${window.GC_ICON ? '' : ', after you have closed its window'}.`}</p>
        </div>
        ${byItself ? '<div class="gc-news-buttons"><button class="btn-primary" id="btn-start-again">Start again</button></div>' : ''}
      </div>`;
  }
  async function gcStartAgain() {
    const open = Object.keys(state.activeRunningPids);
    if (open.length || state.launching.length) {
      const answer = await gcAsk({
        title: 'Start GhostCore again?',
        body: `<p>${open.length === 1 ? 'One profile is open' : `${open.length || state.launching.length} profiles are open`}. ${open.length === 1 ? 'It is' : 'They are'} closed first, as with a click on the X. Cookies and logins stay.</p>`,
        buttons: [{ value: 'cancel', label: 'Not now' }, { value: 'ok', label: 'Close them and start again', kind: 'primary' }]
      });
      if (!answer) return;
      await Promise.all(open.map(stopRealChrome));
    }
    try { await gcApi('/api/system/restart', {}); } catch (e) { gcToast(e.message, 'bad'); return; }
    state.restarting = true;
    renderPage();
    for (let i = 0; i < 180; i++) {
      await new Promise(r => setTimeout(r, 500));
      try {
        const res = await fetch('/api/version');
        if (res.status === 401 || (res.ok && (await res.json()).build !== window.GC_BUILD)) { location.reload(); return; }
      } catch (e) {}
    }
    state.restarting = false;
    renderPage();
    gcToast('GhostCore did not start again. Start it with start.bat; ghostcore.log says more.', 'bad');
  }

  // ---- A newer engine ------------------------------------------------------------------------------------------------
  async function gcLoadEngineNews(look) {
    if (look) state.engineLook = look;                   // (set first: the next look at the server must not ask again meanwhile)
    try { state.engineNews = await gcApi('/api/system/engine-news'); } catch (e) { return; }
    gcRefreshPage();
  }
  function renderEngineNews() {
    const n = state.engineNews;
    if (!n || !n.newer || n.later || gcInstalling() || !state.chromeAvailable) return '';
    return `
      <div class="gc-news" id="gc-engine-news" role="status">
        <div>
          <strong>There is a newer browser engine: Chromium ${esc(n.newest.version)}</strong>
          <p>You have ${esc(n.installed)}. New versions close security holes, and an old version number stands out a little more every week. Your engine is kept, so you can go back with one click.</p>
          ${n.tested ? '' : `<p class="gc-news-warn">GhostCore was not tested with series ${esc(n.newest.major)} yet, only up to ${esc(n.testedMajor)}. ${n.safe ? `The safe choice today is ${esc(n.safe.version)}. ` : ''}You can also try ${esc(n.newest.version)}, run tests\\mismatch_probe\\run_probe.py, and go back if something is wrong.</p>`}
        </div>
        <div class="gc-news-buttons">
          <button class="btn-primary btn-engine-update" data-tag="${esc((n.safe || n.newest).tag)}" data-version="${esc((n.safe || n.newest).version)}">${n.tested ? 'Update now' : n.safe ? `Update to ${esc(n.safe.version)}` : `Try ${esc(n.newest.version)}`}</button>
          ${n.safe ? `<button class="btn-secondary btn-engine-update" data-tag="${esc(n.newest.tag)}" data-version="${esc(n.newest.version)}">Try ${esc(n.newest.version)}</button>` : ''}
          <button class="btn-secondary" id="btn-engine-later" title="Hides this notice for three days">Later</button>
        </div>
      </div>`;
  }
  async function gcUpdateEngine(tag, version) {
    const open = Object.keys(state.activeRunningPids);
    if (open.length || state.launching.length) {
      const answer = await gcAsk({
        title: `Update the browser engine to ${version}?`,
        body: `<p>${open.length === 1 ? 'One profile is open' : `${open.length || state.launching.length} profiles are open`}. The engine cannot be replaced while it is in use, so ${open.length === 1 ? 'it is' : 'they are'} closed first. Cookies and logins stay.</p>`,
        buttons: [{ value: 'cancel', label: 'Not now' }, { value: 'ok', label: 'Close them and update', kind: 'primary' }]
      });
      if (!answer) return;
      await Promise.all(open.map(stopRealChrome));
    }
    openChromiumInstallerModal();
    await gcInstallEngine(tag);
  }
  async function gcInstallEngine(version) {
    state.chromiumInstallProgress = { status: 'starting', percent: 0 };
    render();
    try {
      await gcApi('/api/system/install-chromium', { version });
      gcWatchInstall();
    } catch (err) {
      state.chromiumInstallProgress = { status: 'error', error: err.message };
      renderPopup();
    }
  }

  // The version the pages and the profiles show belongs to the installed engine: read it again after a change.
  async function gcEngineChanged() {
    try {
      const v = await gcApi('/api/version');
      window.detectedMajorVersion = v.major;
      window.detectedFullVersion = v.full;
    } catch (e) {}
    await Promise.all([fetchProfiles(), gcLoadEngineNews()]);
  }

  let gcWatching = false;
  async function gcWatchInstall() {
    if (gcWatching) return;
    gcWatching = true;
    let misses = 0;
    while (misses < 20) {
      await new Promise(r => setTimeout(r, 700));
      let data;
      try { data = await gcApi('/api/system/chromium-status'); misses = 0; } catch (e) { misses++; continue; }
      state.chromiumInstallProgress = data.installState || null;
      state.chromeAvailable = data.chromeAvailable;
      state.chromePath = data.chromePath || '';
      if (state.chromiumInstallerOpen) renderPopup();
      if (gcInstalling()) continue;
      renderPage();
      const how = data.installState || {};
      if (how.status === 'ready') {
        await gcEngineChanged();
        gcToast(`The browser engine${how.version ? ' ' + how.version : ''} is installed.`);
        setTimeout(() => { if (state.chromiumInstallerOpen && !gcInstalling()) { state.chromiumInstallerOpen = false; renderPopup(); } }, 2500);
      } else if (how.status === 'error' && !state.chromiumInstallerOpen) {
        gcToast('The browser engine was not installed: ' + (how.error || 'unknown reason'), 'bad');
      }
      break;
    }
    gcWatching = false;
  }

  // ---- Professional light shell: icons, menus, cloning, proxy-line hints -------------------------------------------------------------
  function gcIcon(name, size) {
    const s = size || 18;
    const d = {
      monitor: '<rect x="3" y="4" width="18" height="14" rx="2"/><path d="M8 21h8M12 18v3"/>',
      globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
      gear: '<circle cx="12" cy="12" r="3.2"/><path d="M12 2.8v3M12 18.2v3M2.8 12h3M18.2 12h3M5.5 5.5l2.1 2.1M16.4 16.4l2.1 2.1M5.5 18.5l2.1-2.1M16.4 7.6l2.1-2.1"/>',
      dots: '<circle cx="5" cy="12" r="1.5" fill="currentColor"/><circle cx="12" cy="12" r="1.5" fill="currentColor"/><circle cx="19" cy="12" r="1.5" fill="currentColor"/>',
      plus: '<path d="M12 5v14M5 12h14"/>',
      dice: '<rect x="4" y="4" width="16" height="16" rx="3"/><circle cx="9" cy="9" r="1" fill="currentColor"/><circle cx="15" cy="9" r="1" fill="currentColor"/><circle cx="12" cy="12" r="1" fill="currentColor"/><circle cx="9" cy="15" r="1" fill="currentColor"/><circle cx="15" cy="15" r="1" fill="currentColor"/>',
      play: '<path d="M7 4.5v15l13-7.5z" fill="currentColor"/>',
      stop: '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/>',
      folder: '<path d="M3 7.5V18a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V9.5a2 2 0 0 0-2-2h-7.2L9.6 5H5a2 2 0 0 0-2 2z"/>',
      note: '<path d="M6 3h12a1.5 1.5 0 0 1 1.5 1.5V15L14 21H6a1.5 1.5 0 0 1-1.5-1.5v-15A1.5 1.5 0 0 1 6 3zM8.5 8.5h7M8.5 12.5h7"/>',
      lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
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
      document.querySelectorAll('[data-menu-toggle]').forEach(b => b.setAttribute('aria-expanded', 'false'));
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
    const id = esc(p.id), once = p.throwAway === true;
    return `
      <div class="gc-menu" id="gc-row-menu" role="menu" data-for="${id}" style="position: fixed; left: 0; top: 0; right: auto; visibility: hidden; min-width: 230px;">
        ${once ? `<button class="gc-menu-item btn-keep-prof" role="menuitem" data-id="${id}" title="It becomes an ordinary profile and is not erased any more">Keep this profile</button><div class="gc-menu-sep"></div>` : ''}
        <button class="gc-menu-item btn-cookies-prof" role="menuitem" data-id="${id}" title="Manage Profile Cookies & Sessions">Cookies</button>
        ${once ? '' : `<button class="gc-menu-item btn-export-cli" role="menuitem" data-id="${id}" title="Export Profile CLI">Command line (CLI)</button>`}
        <button class="gc-menu-item btn-sandbox-prof" role="menuitem" data-id="${id}" title="What this profile tells websites about itself">Profile summary</button>
        <button class="gc-menu-item btn-check-prof" role="menuitem" data-id="${id}" title="What a website that looks closely finds out about it">Check this profile…</button>
        <button class="gc-menu-item btn-memo-prof" role="menuitem" data-id="${id}">Group and note…</button>
        ${p.proxy && p.proxy.enabled ? `${(px => px && px.rotateUrl ? `<button class="gc-menu-item btn-rotate-of" role="menuitem" data-id="${esc(px.id)}" ${state.rotating.includes(px.id) ? 'disabled' : ''}>New address of its proxy</button>` : '')(gcPoolOf(p))}
        <button class="gc-menu-item btn-other-proxy" role="menuitem" data-id="${id}" title="Another working one, from the same country if there is one">Use another proxy…</button>` : ''}
        ${once ? '' : `<button class="gc-menu-item btn-password-prof" role="menuitem" data-id="${id}" title="Its cookies and logins are encrypted whenever it is closed">${p.locked ? 'Its password…' : 'Set a password…'}</button>`}
        <button class="gc-menu-item btn-clone-prof" role="menuitem" data-id="${id}">Clone</button>
        <button class="gc-menu-item btn-template-of" role="menuitem" data-id="${id}" title="For new profiles that have the same start page, extensions, group and so on">Make a template of it…</button>
        ${once ? '' : `<button class="gc-menu-item btn-move-prof" role="menuitem" data-id="${id}" title="The whole profile in one encrypted file, with cookies and logins">Take to another PC…</button>`}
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

  // ---- Things done with profiles -------------------------------------------------------------------------------------
  const gcDirect = () => ({ enabled: false, type: 'SOCKS5', ip: '', port: '', username: '', password: '', location: 'Direct Network', timezone: '' });

  // The proxy part of a profile for a proxy from the pool.  `keep`: the profile's own choices (WebRTC, typed location) that stay.
  function gcProxyFrom(px, keep) {
    return {
      ...(keep || {}), enabled: true, type: px.type || 'SOCKS5', ip: px.ip, port: String(px.port), username: px.username || '', password: px.password || '', ...(px.tlsOnly ? { tlsOnly: true } : {}),
      ...(px.location ? { location: px.location, countryCode: px.countryCode || '', country: px.country || '', city: px.city || '', timezone: px.timezone || '', geoFor: GCProxy.address(px) } : {})
    };
  }

  function gcCloneOf(prof, name) {
    const c = copyOf(prof);
    ['fingerprintSeed', 'canvasSeed', 'pid', 'isNew', 'notes'].forEach(k => delete c[k]);       // its own canvas and audio noise, not the original's; and a note is about the original
    if (c.hardware) delete c.hardware.canvasSeed;
    c.id = gcNewId('prof');
    c.status = 'stopped';
    c.storage = { cookiesCount: 0 };
    const base = String(name || prof.name || 'Profile').replace(/ \(Copy(?: \d+)?\)$/, '');
    const names = new Set(state.profiles.map(p => p.name));
    let n = 1;
    c.name = `${base} (Copy)`;
    while (names.has(c.name)) c.name = `${base} (Copy ${++n})`;
    return c;
  }
  async function gcCloneProfiles(ids) {
    const clones = [];
    (ids || []).forEach(id => {
      const prof = state.profiles.find(p => p.id === id);
      if (prof) clones.push(gcCloneOf(prof));
    });
    if (!clones.length) return;
    state.selectedProfileIds = [];
    if (!await gcSaveProfiles(clones, { position: 'end' })) gcToast(`${many(clones.length, 'profile')} cloned: same settings and proxy, but no cookies${clones.some(gcNoise) ? ' and a canvas pattern of its own' : ''}.`);
  }

  async function gcDeleteProfiles(ids) {
    const list = ids.map(id => state.profiles.find(p => p.id === id)).filter(Boolean);
    if (!list.length) return;
    const running = list.filter(gcIsRunning).length;
    const names = list.slice(0, 5).map(p => `<strong>${esc(p.name)}</strong>`).join(', ') + (list.length > 5 ? ` and ${list.length - 5} more` : '');
    const once = list.filter(p => p.throwAway === true).length;
    const answer = await gcAsk({
      title: list.length === 1 ? 'Delete this profile?' : `Delete ${list.length} profiles?`,
      body: `<p>${names}${running ? `<br>${running === 1 ? 'One browser is' : running + ' browsers are'} open and will be closed.` : ''}</p>
        ${once === list.length ? `<p>${once === 1 ? 'It is a throw-away profile: what its browser' : 'They are throw-away profiles: what their browsers'} stored is erased with ${once === 1 ? 'it' : 'them'}.</p>` : `
        <p>${list.length === 1 ? 'It goes' : 'They go'} into the recycle bin with everything: settings, cookies and logins. For 30 days you can bring ${list.length === 1 ? 'it' : 'them'} back (⋯, Recycle bin).${once ? ' Throw-away profiles are erased in any case.' : ''}</p>
        <label class="gc-ask-check"><input type="checkbox" name="erase"> <span>Erase ${list.length === 1 ? 'it' : 'them'} for good now, with everything ${list.length === 1 ? 'its browser' : 'their browsers'} stored: cookies, logins, history. This cannot be undone.</span></label>`}`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Delete', kind: 'danger' }]
    });
    if (!answer) return;
    const erase = answer.form.erase || once === list.length;
    list.forEach(p => gcDeleting.add(p.id));
    try {
      const data = await gcApi('/api/profiles/delete', { ids: list.map(p => p.id), erase });
      state.binned = data.binned || 0;
      if (!gcTakeProfiles(data.profiles, data.revision)) await fetchProfiles();
      renderPage();
      const left = data.notErased || [], back = erase ? [] : list.filter(p => p.throwAway !== true).map(p => p.id);
      if (left.length) gcToast(`Deleted, but the browser data of ${many(left.length, 'profile')} could not be erased (${left[0].error}). You find it under ⋯, Left-over browser data.`, 'bad');
      else if (erase) gcToast(`${many(list.length, 'profile')} erased for good.`);
      else gcToast(`${list.length === 1 ? `"${list[0].name}" is` : `${list.length} profiles are`} in the recycle bin for 30 days.`, 'ok', { label: 'Undo', do: () => gcBringBack(back) });
    } catch (e) {
      gcToast('Not deleted: ' + e.message, 'bad');
      fetchProfiles();
    } finally {
      list.forEach(p => gcDeleting.delete(p.id));
    }
  }

  // ---- The recycle bin: deleted profiles wait there for 30 days, with their browser data -------------------------------
  async function gcBringBack(ids) {
    try {
      const data = await gcApi('/api/profiles/bin/restore', { ids });
      state.binned = data.binned || 0;
      if (!gcTakeProfiles(data.profiles, data.revision)) await fetchProfiles();
      renderPage();
      pollActivity();
      const names = state.profiles.filter(p => data.restored.includes(p.id)).map(p => p.name);
      gcToast(names.length === 1 ? `"${names[0]}" is back, with its cookies and logins.` : `${data.restored.length} profiles are back, with their cookies and logins.`);
    } catch (e) { gcToast(e.message, 'bad'); }
  }
  async function gcShowBin() {
    let found;
    try { found = (await gcApi('/api/profiles/bin')).profiles; } catch (e) { gcToast(e.message, 'bad'); return; }
    state.binned = found.length;
    renderPage();
    if (!found.length) { gcToast('The recycle bin is empty.', 'info'); return; }
    const day = at => new Date(at * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
    const answer = await gcAsk({
      title: 'Recycle bin', wide: true,
      body: `<p>${found.length === 1 ? 'This profile was' : 'These profiles were'} deleted. You can bring ${found.length === 1 ? 'it' : 'them'} back until the day shown here, with cookies and logins.</p>
        ${found.length > 1 ? '<label class="gc-ask-check"><input type="checkbox" data-all> <span>All</span></label>' : ''}
        <div class="gc-ask-list">${found.map(p => `<label class="gc-ask-check"><input type="checkbox" name="ids" value="${esc(p.id)}" ${found.length === 1 ? 'checked' : ''}> <span><strong>${esc(p.name)}</strong>${p.group ? ` <span class="gc-chip">${esc(p.group)}</span>` : ''}<br>deleted ${esc(day(p.deletedAt))}, ${p.megabytes ? gcSize(p.megabytes * 1048576) : 'nothing stored by a browser'}, erased for good on ${esc(day(p.erasedAt))}</span></label>`).join('')}</div>`,
      buttons: [{ value: 'cancel', label: 'Close' }, { value: 'erase', label: 'Erase for good…', kind: 'danger' }, { value: 'back', label: 'Bring back', kind: 'primary' }],
      check: form => (form.ids || []).length ? '' : 'Tick at least one profile.',
      ready: form => { const all = form.querySelector('[data-all]'); if (all) all.addEventListener('change', () => form.querySelectorAll('input[name=ids]').forEach(x => { x.checked = all.checked; })); }
    });
    if (!answer) return;
    const ids = answer.form.ids;
    if (answer.value === 'back') { gcBringBack(ids); return; }
    const sure = await gcAsk({
      title: `Erase ${ids.length === 1 ? 'this profile' : `${ids.length} profiles`} for good?`,
      body: `<p>${found.filter(p => ids.includes(p.id)).slice(0, 5).map(p => `<strong>${esc(p.name)}</strong>`).join(', ')}${ids.length > 5 ? ` and ${ids.length - 5} more` : ''}</p><p>Settings, cookies, logins and history are gone then. This cannot be undone.</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Erase for good', kind: 'danger' }]
    });
    if (!sure) return;
    try {
      const data = await gcApi('/api/profiles/bin/erase', { ids });
      state.binned = data.binned || 0;
      renderPage();
      const left = data.notErased;
      if (left.length) gcToast(`${left.length === 1 ? `"${left[0].name}" could` : `${left.length} profiles could`} not be erased (${left[0].error}).`, 'bad');
      if (ids.length > left.length) gcToast(`${many(ids.length - left.length, 'profile')} erased for good.`);
    } catch (e) { gcToast(e.message, 'bad'); }
  }

  // Browser folders on the disk that no profile uses any more
  async function gcShowLeftovers() {
    let found;
    try { found = (await gcApi('/api/profiles/leftovers')).folders; } catch (e) { gcToast(e.message, 'bad'); return; }
    if (!found.length) { gcToast('There is no left-over browser data on this PC.', 'info'); return; }
    const size = mb => mb >= 1024 ? (mb / 1024).toFixed(1) + ' GB' : Math.round(mb) + ' MB';
    const answer = await gcAsk({
      title: 'Left-over browser data', wide: true,
      body: `<p>These folders belong to no profile, and none in the recycle bin either. They still hold cookies, logins and history.</p>
        <div class="gc-ask-list">${found.map(f => `<label class="gc-ask-check"><input type="checkbox" name="folders" value="${esc(f.folder)}" checked> <span><strong>${esc(f.folder)}</strong><br>${size(f.megabytes)}, last used ${esc(new Date(f.lastUsed * 1000).toLocaleDateString())}</span></label>`).join('')}</div>
        <p class="gc-ask-hint">Erasing cannot be undone. Total: ${size(found.reduce((n, f) => n + f.megabytes, 0))}.</p>`,
      buttons: [{ value: 'cancel', label: 'Keep everything' }, { value: 'ok', label: 'Erase the ticked folders', kind: 'danger' }],
      check: form => (form.folders || []).length ? '' : 'Tick at least one folder.'
    });
    if (!answer) return;
    try {
      const data = await gcApi('/api/profiles/leftovers/erase', { folders: answer.form.folders });
      if (data.notErased.length) gcToast(`${many(data.notErased.length, 'folder')} could not be erased: ${data.notErased[0].error}`, 'bad');
      if (data.erased.length) gcToast(`${many(data.erased.length, 'folder')} erased.`);
    } catch (e) { gcToast(e.message, 'bad'); }
  }

  async function gcAssignProxies(ids) {
    const option = px => `<option value="${esc(px.id)}">[${esc(px.type)}] ${esc(GCProxy.address(px))}${px.location ? ' (' + esc(px.location) + ')' : ''}</option>`;
    const answer = await gcAsk({
      title: `Proxy for ${many(ids.length, 'profile')}`,
      body: `<label class="gc-ask-field">Use<select name="proxy" class="select-field">
          <option value="spread" ${state.proxies.length ? '' : 'disabled'}>The saved proxies in turn, one after the other (${state.proxies.length})</option>
          <option value="direct" ${state.proxies.length ? '' : 'selected'}>No proxy (direct connection)</option>
          ${state.proxies.length ? `<optgroup label="The same proxy for all">${state.proxies.map(option).join('')}</optgroup>` : ''}</select></label>
        <label class="gc-ask-check"><input type="checkbox" name="working" checked> <span>In turn: leave out proxies that did not work in their last test</span></label>
        <p class="gc-ask-hint">Browsers that are open now keep their old proxy until they are stopped and started again.</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Assign', kind: 'primary' }]
    });
    if (!answer) return;
    const how = answer.form.proxy;
    let pool = how === 'direct' ? [] : how === 'spread' ? state.proxies.filter(px => !answer.form.working || (state.proxyHealthMap[px.id] || { online: true }).online) : state.proxies.filter(px => px.id === how);
    if (how !== 'direct' && !pool.length) { gcToast('None of the saved proxies worked in its last test. Test them on the Proxies page first.', 'bad'); return; }
    const changed = ids.map(id => state.profiles.find(p => p.id === id)).filter(Boolean).map((p, i) => {
      const c = copyOf(p), keep = gcProxyChoicesToKeep(p.proxy);
      c.proxy = pool.length ? gcProxyFrom(pool[i % pool.length], keep) : { ...keep, ...gcDirect() };
      return c;
    });
    if (!await gcSaveProfiles(changed)) gcToast(how === 'direct' ? `${many(changed.length, 'profile')} set to a direct connection.` : `Proxies assigned to ${many(changed.length, 'profile')}.`);
  }

  async function gcNewFingerprints(ids) {
    const answer = await gcAsk({
      title: `New fingerprint for ${many(ids.length, 'profile')}?`,
      body: '<p>Each one becomes another machine this PC can honestly claim to be: graphics card, threads, memory, screen, and new canvas and audio noise.</p><p class="gc-ask-hint">Websites where such a profile is logged in will see a different computer with the same login.</p>',
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Change them', kind: 'primary' }]
    });
    if (!answer) return;
    const changed = ids.map(id => state.profiles.find(p => p.id === id)).filter(Boolean).map(p => {
      const c = copyOf(p), hw = gcRandomHardware();
      c.fingerprintSeed = 'fp_' + Array.from(crypto.getRandomValues(new Uint32Array(4))).map(n => n.toString(36)).join('');
      c.hardware = Object.assign({}, c.hardware || {}, hw.hardware, { canvasNoise: gcNoise(c) ? 'Noise' : 'Real' });
      c.resolution = hw.resolution;
      c.os = hw.os;
      c.useragent = gcUserAgent();
      c.browser = gcBrowserLabel();
      return c;
    });
    if (!await gcSaveProfiles(changed)) gcToast(`${many(changed.length, 'profile')} got a new fingerprint. Open browsers keep the old one until they are started again.`);
  }

  // ---- Groups, notes and the order of the list -------------------------------------------------------------------------
  const GC_SORTS = { added: 'New ones on top', used: 'Last used first', name: 'By name', group: 'By group' };
  const gcCompare = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' }).compare;
  const gcOrder = (a, b) => gcCompare(a, b) || (a < b ? -1 : a > b ? 1 : 0);          // "#9" before "#10"; never "the same" for two different names
  const gcGroupOf = p => String(p.group || '');
  function gcGroups() {                                  // [[name, how many profiles], ...] in alphabetical order
    const n = new Map();
    state.profiles.forEach(p => { const g = gcGroupOf(p); if (g) n.set(g, (n.get(g) || 0) + 1); });
    return Array.from(n).sort((a, b) => gcOrder(a[0], b[0]));
  }
  // The group the list shows alone, or ''.  A group is only a name in its profiles: when the last one leaves it, the list shows everything again.
  function gcShownGroup() {
    const g = state.listGroup.startsWith('g:') ? state.listGroup.slice(2) : '';
    return g && state.profiles.some(p => gcGroupOf(p) === g) ? g : '';
  }
  function gcShownProfiles() {
    const q = (state.searchQuery || '').trim().toLowerCase(), group = gcShownGroup(), none = state.listGroup === 'none' && gcGroups().length > 0;
    const list = state.profiles.filter(p => (group ? gcGroupOf(p) === group : !none || !gcGroupOf(p)) && gcProfileMatches(p, q));
    if (state.listSort === 'name') list.sort((a, b) => gcOrder(String(a.name || ''), String(b.name || '')));
    if (state.listSort === 'used') list.sort((a, b) => gcUsed(b.id) - gcUsed(a.id));
    if (state.listSort === 'group') list.sort((a, b) => !gcGroupOf(a) - !gcGroupOf(b) || gcOrder(gcGroupOf(a), gcGroupOf(b)));
    return list;
  }
  // The choice stays for the next time the dashboard is opened (in this browser only; without its storage nothing is lost but that).
  function gcRememberList() { try { localStorage.setItem('ghostcore-list', JSON.stringify({ group: state.listGroup, sort: state.listSort })); } catch (e) {} }
  try {
    const kept = JSON.parse(localStorage.getItem('ghostcore-list')) || {};
    if (typeof kept.group === 'string') state.listGroup = kept.group;
    if (GC_SORTS[kept.sort]) state.listSort = kept.sort;
  } catch (e) {}

  // The name as it is spelled already ("shop" joins "Shop").  `ids`: the profiles that are about to get it; a group that only they are in may be spelled anew.
  function gcGroupName(text, ids) {
    const name = String(text || '').trim().replace(/\s+/g, ' ').slice(0, 60).trim();
    const other = state.profiles.find(p => !(ids || []).includes(p.id) && gcGroupOf(p) && gcGroupOf(p).toLowerCase() === name.toLowerCase());
    return other ? gcGroupOf(other) : name;
  }
  const gcGroupList = id => `<datalist id="${id}">${gcGroups().map(([g]) => `<option value="${esc(g)}"></option>`).join('')}</datalist>`;
  const gcGroupField = (value, hint) => `<label class="gc-ask-field">Group<input type="text" name="group" class="input-field" list="gc-ask-groups" maxlength="60" autocomplete="off" value="${esc(value)}" placeholder="${esc(hint)}">${gcGroupList('gc-ask-groups')}</label>`;
  function gcSetMemo(p, group, notes) {
    const c = copyOf(p);
    if (group) c.group = group; else delete c.group;
    if (notes !== undefined) { if (notes.trim()) c.notes = notes.trim(); else delete c.notes; }
    return c;
  }
  async function gcEditMemo(id) {
    const p = state.profiles.find(x => x.id === id);
    if (!p) return;
    const answer = await gcAsk({
      title: `Group and note: ${p.name}`,
      body: `${gcGroupField(gcGroupOf(p), 'For example a customer or a shop; empty: no group')}
        <label class="gc-ask-field">Note<textarea name="notes" class="input-field" rows="6" maxlength="4000">${esc(p.notes || '')}</textarea></label>
        <p class="gc-ask-hint">Only for you. Websites never see it. It is stored as readable text, so it is no place for passwords.</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Save', kind: 'primary' }]
    });
    const now = state.profiles.find(x => x.id === id);
    if (answer && now) gcSaveProfiles([gcSetMemo(now, gcGroupName(answer.form.group, [id]), answer.form.notes)]);
  }
  async function gcAssignGroup(ids) {
    const list = ids.map(id => state.profiles.find(p => p.id === id)).filter(Boolean);
    if (!list.length) return;
    const now = Array.from(new Set(list.map(gcGroupOf))), same = now.length === 1 ? now[0] : '';
    const answer = await gcAsk({
      title: `Group for ${many(list.length, 'profile')}`,
      body: `${now.length > 1 ? `<p>They are in different groups now: ${now.sort(gcOrder).map(g => `<strong>${esc(g || 'no group')}</strong>`).join(', ')}.</p>` : ''}
        ${gcGroupField(same, 'A new name, or one from the list; empty: no group')}
        <p class="gc-ask-hint">To rename a group, select all its profiles and type the new name.</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Save', kind: 'primary' }]
    });
    if (!answer) return;
    const group = gcGroupName(answer.form.group, ids), shown = gcShownGroup();
    const changed = ids.map(id => state.profiles.find(p => p.id === id)).filter(p => p && gcGroupOf(p) !== group).map(p => gcSetMemo(p, group));
    if (!changed.length) return;
    if (await gcSaveProfiles(changed)) return;
    if (shown && !gcShownGroup() && group) { state.listGroup = 'g:' + group; gcRememberList(); renderPage(); }       // the group that is shown got a new name
    gcToast(group ? `${many(changed.length, 'profile')} moved to the group "${group}".` : `${many(changed.length, 'profile')} taken out of ${changed.length === 1 ? 'its group' : 'their groups'}.`);
  }

  // When a profile was used the last time: seconds since 1970, 0 when it never was (or nobody knows yet)
  const gcUsed = id => ((state.activity || {}).used || {})[id] || 0;
  function gcUsedText(id) {
    const at = gcUsed(id), ago = Date.now() / 1000 - at;
    if (!state.activity || state.activeRunningPids[id]) return '';
    if (!at) return 'never used';
    if (ago < 90) return 'used just now';
    if (ago < 3600) return `used ${Math.round(ago / 60)} min ago`;
    const day = d => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime(), days = Math.round((day(new Date()) - day(new Date(at * 1000))) / 86400000);
    if (days <= 0) return `used at ${new Date(at * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}`;
    return days === 1 ? 'used yesterday' : days < 31 ? `used ${days} days ago` : `used ${gcDay(at)}`;
  }
  const gcUsedMore = id => (gcUsed(id) ? 'Last used ' + new Date(gcUsed(id) * 1000).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '');
  const gcUsedSpan = id => `<div class="gc-port gc-used" data-used="${esc(id)}" title="${esc(gcUsedMore(id))}">${esc(gcUsedText(id))}</div>`;
  function gcPaintUsed() {
    document.querySelectorAll('[data-used]').forEach(x => {
      const text = gcUsedText(x.dataset.used);
      if (x.textContent !== text) x.textContent = text;
      x.title = gcUsedMore(x.dataset.used);
    });
  }

  // ---- Backup and restore --------------------------------------------------------------------------------------------
  // The file holds the settings of all profiles and the proxy pool; cookies and logins stay in the browser folders.  Proxy passwords are left
  // out, or everything is encrypted with a password of the person's choice.  The server makes and opens the file (sealed_file.py): this page does not know the proxy passwords.
  async function gcBackup() {
    const kept = state.profiles.filter(p => p.throwAway !== true), once = state.profiles.length - kept.length;
    if (!kept.length && !state.proxies.length) { gcToast('There is nothing to back up yet.', 'info'); return; }
    const answer = await gcAsk({
      title: 'Back up all profiles',
      body: `<p>${many(kept.length, 'profile')}${state.templates.length ? `, ${many(state.templates.length, 'template')}` : ''} and ${many(state.proxies.length, 'proxy', 'proxies')} go into one file. Cookies and logins are not in it: they stay in the browser folders on this PC.${once ? ` Throw-away profiles are left out.` : ''}</p>
        <label class="gc-ask-check"><input type="radio" name="how" value="plain" checked> <span><strong>Without proxy passwords</strong><br>Whoever has the file can read the rest, your notes too. You type the passwords in again after a restore on another PC.</span></label>
        <label class="gc-ask-check"><input type="radio" name="how" value="secret"> <span><strong>With proxy passwords, encrypted</strong><br>Choose a password for the file. Without it nobody can open the backup, also not you.</span></label>
        <label class="gc-ask-field gc-ask-secret">Password for the file<input type="password" name="password" class="input-field" autocomplete="new-password"></label>
        <label class="gc-ask-field gc-ask-secret">The same password again<input type="password" name="again" class="input-field" autocomplete="new-password"></label>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Save the file', kind: 'primary' }],
      check: f => f.how !== 'secret' ? '' : f.password.length < 8 ? 'Use at least 8 characters for the password.' : f.password !== f.again ? 'The two passwords are not the same.' : ''
    });
    if (!answer) return;
    const secret = answer.form.how === 'secret';
    try {
      const { file } = await gcApi('/api/backup', { filePassword: secret ? answer.form.password : '' });
      gcDownload(`ghostcore_backup_${gcStamp()}${secret ? '_encrypted' : ''}.json`, file, 'application/json');
    } catch (e) { gcToast(e.message, 'bad'); return; }
    gcToast(secret ? 'Encrypted backup saved. Keep its password in a safe place.' : 'Backup saved without proxy passwords.');
  }

  // What is in a backup file: { profiles, proxies, passwords } or an Error with a sentence.
  async function gcReadBackup(text) {
    let file;
    try { file = JSON.parse(text); } catch (e) { throw new Error('This file is not a GhostCore backup.'); }
    if (file && file.encrypted) {
      const answer = await gcAsk({
        title: 'This backup is encrypted',
        body: '<label class="gc-ask-field">Password of the file<input type="password" name="password" class="input-field" autocomplete="off"></label>',
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Open', kind: 'primary' }], check: f => f.password ? '' : 'Type the password.'
      });
      if (!answer) return null;
      file = (await gcApi('/api/backup/open', { file, filePassword: answer.form.password })).content;
    }
    const listOf = v => (Array.isArray(v) ? v : []).filter(x => x && typeof x === 'object' && !Array.isArray(x));
    const profiles = listOf(Array.isArray(file) ? file : file && file.profiles), proxies = listOf(file && file.proxies).filter(p => p.ip);
    if (!profiles.length && !proxies.length) throw new Error('There are no profiles in this file.');
    const seen = new Set();
    profiles.forEach(p => {
      if (typeof p.id !== 'string' || !/^[A-Za-z0-9._-]{1,64}$/.test(p.id) || p.id.includes('..') || seen.has(p.id)) p.id = gcNewId('prof');
      seen.add(p.id);
      ['resolution', 'hardware', 'proxy', 'storage'].forEach(k => { if (p[k] !== undefined && (typeof p[k] !== 'object' || p[k] === null || Array.isArray(p[k]))) delete p[k]; });
      delete p.status; delete p.pid; delete p.throwAway;           // (a file never makes a profile erase itself)
    });
    return { profiles, proxies, templates: listOf(file && file.templates).filter(t => typeof t.name === 'string'), timetable: listOf(file && file.timetable) };
  }

  async function gcRestore(file) {
    let found;
    try { found = await gcReadBackup(await file.text()); } catch (e) { gcToast(`"${file.name}": ${e.message}`, 'bad'); return; }
    if (!found) return;
    const have = new Map(state.profiles.map(p => [p.id, p]));
    const fresh = found.profiles.filter(p => !have.has(p.id)), known = found.profiles.filter(p => have.has(p.id));
    const lost = state.profiles.filter(p => !found.profiles.some(q => q.id === p.id));
    const answer = await gcAsk({
      title: 'Restore from a backup', wide: true,
      body: `<p><strong>${esc(file.name)}</strong> holds ${many(found.profiles.length, 'profile')}${found.proxies.length ? ` and ${many(found.proxies.length, 'proxy', 'proxies')}` : ''}. ${fresh.length} of the profiles ${fresh.length === 1 ? 'is' : 'are'} not in your list, ${known.length} ${known.length === 1 ? 'is' : 'are'} there already.</p>
        <label class="gc-ask-check"><input type="radio" name="how" value="add" checked> <span><strong>Add what is missing</strong><br>The ${many(fresh.length, 'missing profile')} ${fresh.length === 1 ? 'is' : 'are'} added. Your ${many(have.size, 'profile')} stay exactly as they are.</span></label>
        <label class="gc-ask-check"><input type="radio" name="how" value="merge" ${known.length ? '' : 'disabled'}> <span><strong>Add, and set the known ones back</strong><br>${known.length ? `${many(known.length, 'profile')} you have now ${known.length === 1 ? 'gets' : 'get'} the settings from the backup.` : 'None of them is in your list.'}</span></label>
        <label class="gc-ask-check"><input type="radio" name="how" value="replace"> <span><strong>Replace everything</strong><br>${lost.length ? `${many(lost.length, 'profile')} that ${lost.length === 1 ? 'is' : 'are'} not in the backup ${lost.length === 1 ? 'goes' : 'go'} into the recycle bin.` : 'Your list becomes the list in the backup.'}</span></label>`,
      buttons: [{ value: 'cancel', label: 'Cancel', id: 'gc-restore-cancel' }, { value: 'ok', label: 'Restore', kind: 'primary', id: 'gc-restore-ok' }],
      check: f => f.how === 'replace' && lost.some(gcIsRunning) ? 'A profile that would be removed is running. Stop it first.' : ''
    });
    if (!answer) return;
    const how = answer.form.how, use = how === 'add' ? fresh : found.profiles;
    // a backup without passwords does not wipe out the ones that are stored here for the same login
    let missing = 0;
    use.forEach(p => {
      if (!p.proxy || !p.proxy.enabled || p.proxy.password || !p.proxy.username) return;
      const same = x => x && x.password && GCProxy.key(x) === GCProxy.key(p.proxy);
      const source = [(have.get(p.id) || {}).proxy].concat(state.proxies).find(same);
      if (source) p.proxy.password = source.password; else missing++;
    });
    // a file opens no door by itself: an automation port or private addresses stay closed unless this very profile has them open here already
    const doors = use.filter(p => {
      const mine = have.get(p.id) || {}, port = p.automationPort === true && mine.automationPort !== true, net = !!p.proxy && p.proxy.privateNetwork === true && (mine.proxy || {}).privateNetwork !== true;
      if (port) delete p.automationPort;
      if (net) delete p.proxy.privateNetwork;
      return port || net;
    }).length;
    try {
      let data;
      if (how === 'replace') data = await gcApi('/api/profiles/save', { profiles: use });
      else if (use.length) data = await gcApi('/api/profiles/update', { upsert: use, position: 'end' });
      if (data && data.binned !== undefined) state.binned = data.binned;
      if (data && !gcTakeProfiles(data.profiles, data.revision)) await fetchProfiles();
      const pool = found.proxies.length ? await gcAddProxies(found.proxies.filter(px => GCProxy.isPort(String(px.port))).map(px => ({ type: String(px.type || 'SOCKS5').toUpperCase(), ip: String(px.ip), port: String(px.port), username: String(px.username || ''), password: String(px.password || ''), guessed: false, label: px.label, group: px.group, rotateUrl: px.rotateUrl, tlsOnly: px.tlsOnly }))) : null;
      let templates = 0;
      for (const t of found.templates.filter(t => !state.templates.some(o => o.name.toLowerCase() === t.name.trim().toLowerCase()))) {
        try { state.templates = (await gcApi('/api/templates/save', { template: { ...t, id: undefined } })).templates; templates++; } catch (e) {}
      }
      let times = 0;                                         // (switched off: a restored file opens nothing by itself, and the other PC may still do it)
      const known = found.timetable.length ? ((await gcApi('/api/timetable').catch(() => ({}))).entries || []).map(e => e.id) : [];
      for (const t of found.timetable.filter(t => !known.includes(t.id))) {
        try { await gcApi('/api/timetable/save', { entry: { ...t, on: false } }); times++; } catch (e) {}
      }
      const extensions = new Set(use.flatMap(p => (Array.isArray(p.customExtensions) ? p.customExtensions : [])).filter(r => String(r).startsWith(GC_LIB) && !gcExtensionOf(r))).size;
      renderPage();
      gcToast(`Restored: ${many(use.length, 'profile')}${pool && pool.fresh ? `, ${many(pool.fresh, 'proxy', 'proxies')} added to the pool` : ''}${templates ? `, ${many(templates, 'template')}` : ''}.${missing ? ` ${many(missing, 'proxy password')} ${missing === 1 ? 'is' : 'are'} not in the file: type ${missing === 1 ? 'it' : 'them'} in again.` : ''}${doors ? ` In ${many(doors, 'profile')} the automation port or private addresses were allowed; that is switched off now, switch it on again where you need it.` : ''}${times ? ` ${many(times, 'entry', 'entries')} of the timetable ${times === 1 ? 'is' : 'are'} there, switched off.` : ''}${extensions ? ` ${many(extensions, 'extension')} ${extensions === 1 ? 'is' : 'are'} not on this PC yet: ⋯, "Extensions…" gets ${extensions === 1 ? 'it' : 'them'}.` : ''}`, missing || doors || times || extensions ? 'info' : 'ok');
    } catch (e) {
      gcToast('Not restored: ' + e.message, 'bad');
      fetchProfiles();
    }
  }

  // ---- The automatic backup (auto_backup.py): an encrypted file in a folder of the person's choice, whenever something changed --
  function renderNoBackup() {
    return !state.noBackup || state.nav === 'settings' ? '' : `
      <div class="gc-news" id="gc-no-backup" role="status">
        <div><strong>The automatic backup has not worked for some days</strong><p>${esc(state.noBackup)}</p></div>
        <div class="gc-news-buttons"><button class="btn-secondary" id="btn-backup-settings">Open the settings</button></div>
      </div>`;
  }
  function renderAutoBackup() {
    const b = state.autoBackup, last = b && b.last;
    return `
      <section class="glass-panel" id="gc-auto-backup">
        <h3>Automatic backup</h3>
        ${!b || !b.set ? `<p>GhostCore keeps copies of your lists for two weeks, but on the same disk. With this it also puts an encrypted copy into a folder you choose, whenever something has changed: on a USB drive, on another disk, or in a folder that OneDrive keeps in step. ${esc(GC_BACKUP_HOLDS)}</p>`
          : `<p>Goes to <strong style="word-break: break-all;">${esc(b.place)}</strong> whenever something has changed, one file for each day. The newest ${esc(b.keeps)} are kept. ${esc(GC_BACKUP_HOLDS)}</p>
             <p id="gc-backup-state">${last ? `Last backup: ${esc(new Date(last.at * 1000).toLocaleString())}, ${many(last.profiles, 'profile')} and ${many(last.proxies, 'proxy', 'proxies')}, ${esc(last.file)}.` : 'There is no backup yet.'}${b.problem ? ` <strong style="color: var(--danger);">${esc(b.problem.text)}</strong>` : ''}</p>`}
        <div class="gc-settings-foot">${b && b.set ? '<button class="btn-secondary" id="btn-auto-backup-now">Back up now</button><button class="btn-secondary" id="btn-auto-backup-set">Change…</button><button class="btn-secondary" id="btn-auto-backup-off">Switch it off</button>'
          : `<button class="btn-secondary" id="btn-auto-backup-set" ${b ? '' : 'disabled'}>Set it up…</button>`}</div>
      </section>`;
  }
  const GC_BACKUP_HOLDS = 'The file holds your profiles, proxies with their passwords, and templates. Cookies and logins are not in it.';
  async function gcSetAutoBackup() {
    const b = state.autoBackup || {}, places = b.suggestions || [];
    for (let form = { folder: b.folder || (places[0] || {}).folder || '' }, wrong = ''; ;) {
      const answer = await gcAsk({
        title: b.set ? 'Change the automatic backup' : 'Set up the automatic backup', wide: true,
        body: `<label class="gc-ask-field">Folder<input type="text" name="folder" class="input-field" list="gc-backup-places" autocomplete="off" spellcheck="false" value="${esc(form.folder)}" placeholder="D:\\Backups"></label>
          <datalist id="gc-backup-places">${places.map(x => `<option value="${esc(x.folder)}">${esc(x.what)}</option>`).join('')}</datalist>
          ${places.length ? `<p class="gc-ask-hint">Good places on this PC: ${places.map(x => `<button type="button" class="gc-link" data-place="${esc(x.folder)}">${esc(x.folder)}</button> (${esc(x.what)})`).join(', ')}</p>` : ''}
          <label class="gc-ask-field">Password for the files${b.set ? ' (empty: the one you chose before)' : ''}<input type="password" name="filePassword" class="input-field" autocomplete="new-password"></label>
          <label class="gc-ask-field">The same password again<input type="password" name="again" class="input-field" autocomplete="new-password"></label>
          <p class="gc-ask-hint">Write it down somewhere else than on this PC. Without it nobody can open the files, also not you. GhostCore does not store it.${b.set ? ' Older files keep the password they were made with.' : ''}</p>
          ${wrong ? `<p class="gc-ask-error">${esc(wrong)}</p>` : ''}`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Save, and back up now', kind: 'primary' }],
        ready: f => f.querySelectorAll('[data-place]').forEach(x => x.addEventListener('click', () => { f.querySelector('[name=folder]').value = x.dataset.place; })),
        check: f => !f.folder.trim() ? 'Choose a folder.' : !(b.set && !f.filePassword) && f.filePassword.length < 8 ? 'Use at least 8 characters for the password.' : f.filePassword !== f.again ? 'The two passwords are not the same.' : ''
      });
      if (!answer) return;
      form = answer.form;
      try {
        const data = await gcApi('/api/auto-backup', { folder: form.folder, filePassword: form.filePassword });
        state.autoBackup = { ...state.autoBackup, ...data };
        renderPage();
        gcToast(`The first backup is in ${data.place}.`);
        return;
      } catch (e) { if (e.status !== 400) { gcToast(e.message, 'bad'); return; } wrong = e.message; }
    }
  }
  async function gcAutoBackupDo(what) {
    try {
      state.autoBackup = { ...state.autoBackup, ...await gcApi('/api/auto-backup/' + what, {}) };
      gcToast(what === 'now' ? 'The backup is written.' : 'The automatic backup is off. The files that are there stay.', what === 'now' ? 'ok' : 'info');
    } catch (e) { gcToast(e.message, 'bad'); try { state.autoBackup = await gcApi('/api/auto-backup'); } catch (x) {} }
    renderPage();
  }

  // ---- Access for scripts (script_access.py) ---------------------------------------------------------------------------
  const GC_RIGHTS = { run: ['See, start and stop profiles', 'It gets names and what is open. No cookies, no proxy logins, no settings.'],
    drive: ['The same, and control the browser', 'It may open an automation port for a profile it starts (Playwright, Puppeteer). Then it can read the cookies of that profile.'] };
  function renderScripts() {
    const list = state.scripts || [];
    return `
      <section class="glass-panel" id="gc-scripts">
        <h3>Access for scripts</h3>
        <p>The text in <code>ghostcore.token</code> opens everything. For a script that only starts and stops profiles, make a token of its own: it can do no more than that, and you can take it back.</p>
        ${list.length ? `<div class="gc-ask-list" style="max-height: none;">${list.map(t => `<div class="gc-script"><span><strong>${esc(t.name)}</strong><br>${esc((GC_RIGHTS[t.right] || [''])[0])}, made ${esc(gcDay(t.created))}, ${t.used ? `last used ${esc(gcDay(t.used))}` : 'not used yet'}</span>
          <button class="btn-secondary btn-script-remove" data-id="${esc(t.id)}">Take back…</button></div>`).join('')}</div>` : ''}
        <div class="gc-settings-foot"><button class="btn-secondary" id="btn-script-add" ${state.scripts ? '' : 'disabled'}>New token…</button><span>How to use one: README.md, "The API".</span></div>
      </section>`;
  }
  async function gcAddScript() {
    for (let f = { name: '', right: 'run' }, wrong = ''; ;) {
      const answer = await gcAsk({
        title: 'A token for a script',
        body: `<label class="gc-ask-field">Name (which script gets it)<input type="text" name="name" class="input-field" maxlength="60" autocomplete="off" value="${esc(f.name)}" placeholder="Morning start"></label>
          ${Object.keys(GC_RIGHTS).map(k => `<label class="gc-ask-check"><input type="radio" name="right" value="${k}" ${f.right === k ? 'checked' : ''}> <span><strong>${GC_RIGHTS[k][0]}</strong><br>${GC_RIGHTS[k][1]}</span></label>`).join('')}
          ${wrong ? `<p class="gc-ask-error">${esc(wrong)}</p>` : ''}`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Make it', kind: 'primary' }], check: x => x.name.trim() ? '' : 'Give it a name.'
      });
      if (!answer) return;
      f = answer.form;
      try {
        const data = await gcApi('/api/scripts/add', f);
        state.scripts = data.tokens;
        renderPage();
        const copy = await gcAsk({
          title: `Token for "${f.name.trim()}"`,
          body: `<p>Copy it now: GhostCore does not store it and cannot show it again.</p><input type="text" class="input-field" id="gc-new-token" readonly value="${esc(data.token)}" style="font-family: var(--font-mono); font-size: 0.8rem;">
            <p class="gc-ask-hint">The script sends it in the header <code>X-GhostCore-Token</code>.</p>`,
          buttons: [{ value: 'cancel', label: 'Close' }, { value: 'ok', label: 'Copy it', kind: 'primary' }], ready: form => form.querySelector('#gc-new-token').addEventListener('focus', e => e.target.select())
        });
        if (copy) { try { await navigator.clipboard.writeText(data.token); gcToast('The token was copied.'); } catch (e) { gcToast('The browser did not allow copying. Take the token back and make a new one, then select it by hand.', 'warn'); } }
        return;
      } catch (e) { if (e.status !== 400) { gcToast(e.message, 'bad'); return; } wrong = e.message; }
    }
  }
  async function gcRemoveScript(id) {
    const t = (state.scripts || []).find(x => x.id === id);
    if (!t || !await gcAsk({ title: `Take back "${t.name}"?`, body: '<p>A script that uses this token gets in no more. The other tokens stay.</p>', buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Take it back', kind: 'danger' }] })) return;
    try { state.scripts = (await gcApi('/api/scripts/remove', { id })).tokens; renderPage(); gcToast(`"${t.name}" opens nothing any more.`); } catch (e) { gcToast(e.message, 'bad'); gcLoadSettings(); }
  }

  // ---- Templates, and profiles for one visit -------------------------------------------------------------------------
  // A template is what a group of new profiles has in common, typed once.  Every profile made from it still becomes a PC of its own, with its own canvas and audio noise.
  const gcTemplate = id => state.templates.find(t => t.id === id) || null;
  let gcRegions = null;
  function gcCountryName(code) {
    try { gcRegions = gcRegions || new Intl.DisplayNames(['en'], { type: 'region' }); return gcRegions.of(code) || code; } catch (e) { return code; }
  }
  // Saved proxies that no profile uses and that did not fail their last test.
  function gcFreeProxies(country) {
    const used = new Set(state.profiles.filter(p => p.proxy && p.proxy.enabled).map(p => GCProxy.key(p.proxy)));
    return state.proxies.filter(px => !used.has(GCProxy.key(px)) && (!country || px.countryCode === country) && (state.proxyHealthMap[px.id] || { online: true }).online);
  }
  // "A free one of the saved proxies", of any country or of one, as <option>s with the values "free:" and "free:DE".  `offer`: also those of which none is left.
  function gcFreeOptions(chosen, offer) {
    const option = (code, name) => {
      const n = gcFreeProxies(code).length, value = `free:${code}`;
      return `<option value="${esc(value)}" ${value === chosen ? 'selected' : ''} ${n || offer ? '' : 'disabled'}>${esc(name)} (${n} free)</option>`;
    };
    const codes = Array.from(new Set(state.proxies.map(px => px.countryCode).concat(String(chosen || '').slice(5)))).filter(c => /^[A-Z]{2}$/.test(c || ''));
    codes.sort((a, b) => gcCompare(gcCountryName(a), gcCountryName(b)));
    return option('', 'A free one of the saved proxies') + (codes.length ? `<optgroup label="A free one from one country">${codes.map(c => option(c, gcCountryName(c))).join('')}</optgroup>` : '');
  }
  // Chooses one of these.  When none is free any more it stays chosen all the same and is refused when the window is confirmed: a profile that was to have a proxy
  // must not go out from this PC's own address because nobody looked.
  function gcChooseFree(select, value) {
    let option = Array.from(select.options).find(o => o.value === value);
    if (!option) select.add(option = new Option(`${value.slice(5) ? gcCountryName(value.slice(5)) : 'A free one of the saved proxies'} (0 free)`, value));
    option.disabled = false;
    select.value = value;
  }
  const gcNoFree = country => `No free proxy${country ? ` from ${gcCountryName(country)}` : ''} is left: every saved one${country ? ' from there' : ''} is used by a profile or did not work in its last test.`;
  // "Shops 1", "Shops 2" ...: names no profile has yet
  function gcFreeNames(base, count) {
    const taken = new Set(state.profiles.map(p => p.name)), out = [];
    for (let n = 1; out.length < count; n++) if (!taken.has(`${base} ${n}`)) out.push(`${base} ${n}`);
    return out;
  }

  // What a profile leaves out to save paid traffic (data_saver.py)
  const GC_SAVER = { images: 'Pictures', video: 'Video', ads: 'Advertising' };
  const gcSaverWords = saver => Object.keys(GC_SAVER).filter(k => (saver || {})[k]).map(k => GC_SAVER[k].toLowerCase()).join(', ');
  const gcSaverBoxes = (saver, attribute) => `<div class="gc-saver"><strong>Leave out, to save paid traffic</strong>
      <div>${Object.keys(GC_SAVER).map(k => `<label><input type="checkbox" ${attribute(k)} ${(saver || {})[k] ? 'checked' : ''}> ${GC_SAVER[k]}</label>`).join('')}</div>
      <span>What is left out is never asked for. A website can notice that, and without pictures many captchas cannot be solved.</span></div>`;

  function gcTemplateWords(t) {
    return [t.machine || 'any machine that fits this PC', t.proxy === 'free' ? `a free proxy${t.country ? ` from ${gcCountryName(t.country)}` : ''} for each` : 'no proxy',
      t.languages && `languages ${t.languages.split(',').map(x => x.split(';')[0]).join(', ')}`, t.webrtc !== 'Engine' && `WebRTC: ${GC_WEBRTC_TEXT[t.webrtc][0]}`,
      t.startUrl && `opens ${t.startUrl}`, t.extensions.length && many(t.extensions.length, 'extension'), t.group && `group "${t.group}"`,
      !t.keepCache && 'cache emptied at every start', gcSaverWords(t.saver) && `leaves out ${gcSaverWords(t.saver)}`, t.throwAway && 'throw-away: erased when closed'].filter(Boolean).join(' · ');
  }
  // What a profile and its template would have in common
  function gcTemplateOf(p) {
    const px = p.proxy || {}, hw = p.hardware || {}, card = gcR().gpuSpec(hw.webGlVendor, hw.webGlRenderer);
    const machine = card && gcR().data.presets.find(x => x.gpu === card.key && x.threads === hw.cpuCores);
    return { name: gcGroupOf(p) || p.name, machine: machine ? machine.category : '', proxy: px.enabled ? 'free' : 'none', country: px.enabled && /^[A-Z]{2}$/.test(px.countryCode || '') ? px.countryCode : '',
      languages: px.autoGeo === false ? px.acceptLanguage || '' : '', webrtc: gcR().webrtcMode(px.webrtc), startUrl: p.startUrl && p.startUrl !== 'about:blank' ? p.startUrl : '',
      extensions: (p.customExtensions || []).slice(), group: gcGroupOf(p), keepCache: p.keepCache !== false, throwAway: p.throwAway === true, saver: p.saver || {} };
  }
  // A new profile as the template `t` says (null: none).  opts: name, tags, group, category, proxy (from gcProxyFrom or gcDirect), url
  function gcProfileFrom(t, opts) {
    const hw = gcRandomHardware(opts.category || (t && t.machine) || null);
    const p = gcNewProfile(hw, { ...opts, name: opts.name || `${hw.presetName} #${Math.floor(Math.random() * 900 + 100)}` }), url = opts.url || (t && t.startUrl);
    if (url) p.startUrl = url;
    if (!t) return p;
    p.proxy.webrtc = t.webrtc;
    if (t.languages) Object.assign(p.proxy, { autoGeo: false, acceptLanguage: t.languages });
    if (t.extensions.length) p.customExtensions = t.extensions.slice();
    if (!t.keepCache) p.keepCache = false;
    if (gcSaverWords(t.saver)) p.saver = { ...t.saver };
    if (t.throwAway) p.throwAway = true;
    return p;
  }

  // The form of a template.  `t`: the one to change, or null; `with_`: what it is filled with (of a profile, or what was typed before the server said no).
  async function gcEditTemplate(t, with_) {
    const v = { name: '', machine: '', proxy: state.proxies.length ? 'free' : 'none', country: '', languages: '', webrtc: 'Engine', startUrl: '', extensions: [], group: gcShownGroup(), keepCache: true, throwAway: false, ...(t || {}), ...(with_ || {}) };
    if (!t && v.name && state.templates.some(o => o.name.toLowerCase() === v.name.toLowerCase())) for (let n = 2, base = v.name; state.templates.some(o => o.name.toLowerCase() === v.name.toLowerCase()); n++) v.name = `${base} ${n}`;
    const fits = gcStrict() ? gcR().relatedPresets(gcHost())[0] : gcR().fittingPresets(gcHost());
    const lines = text => String(text || '').split(/\r?\n/).map(x => x.trim().replace(/^"|"$/g, '')).filter(Boolean);
    const answer = await gcAsk({
      title: t ? `Template: ${t.name}` : 'New template', wide: true,
      body: `<p>What new profiles have in common. Each one still becomes a PC of its own, with its own canvas and audio noise.</p>
        <div class="gc-ask-two">
          <label class="gc-ask-field">Name<input type="text" name="name" class="input-field" maxlength="60" autocomplete="off" placeholder="Shops Germany" value="${esc(v.name)}"></label>
          ${gcGroupField(v.group, 'New profiles go into this group (optional)')}
          <label class="gc-ask-field">Kind of PC<select name="machine" class="select-field"><option value="">Any machine that fits this PC (${fits.length})</option>
            ${gcR().data.categories.map(c => `<option value="${esc(c)}" ${v.machine === c ? 'selected' : ''}>${esc(c)} (${fits.filter(x => x.category === c).length})</option>`).join('')}</select></label>
          <label class="gc-ask-field">Proxy<select name="proxy" class="select-field"><option value="none">No proxy</option>${gcFreeOptions(v.proxy === 'free' ? `free:${v.country}` : '', true)}</select></label>
          <label class="gc-ask-field">Start page (optional)<input type="url" name="startUrl" class="input-field" placeholder="https://…" value="${esc(v.startUrl)}"></label>
          <label class="gc-ask-field">WebRTC<select name="webrtc" class="select-field">${Object.keys(GC_WEBRTC_TEXT).map(m => `<option value="${m}" ${v.webrtc === m ? 'selected' : ''}>${esc(GC_WEBRTC_TEXT[m][0])}</option>`).join('')}</select></label>
        </div>
        <label class="gc-ask-field">Languages (optional)<input type="text" name="languages" class="input-field" placeholder="empty: those of the proxy's country, the best choice for most" value="${esc(v.languages)}"></label>
        <p class="gc-ask-hint">Typed languages, for example de-DE,de, switch "Match to the proxy automatically" off: the time zone still follows the proxy, but websites then get no location.</p>
        ${state.extensions.length ? `<div class="gc-ask-field">Extensions${gcExtensionTicks(v.extensions, r => `name="library" value="${esc(r)}"`)}</div>` : ''}
        <label class="gc-ask-field">${state.extensions.length ? 'Other extensions' : 'Extensions'} (optional), one folder, .crx or .zip per line<textarea name="extensions" class="input-field" rows="2" style="font-family: var(--font-mono); font-size: 0.8rem; resize: vertical;">${esc(v.extensions.filter(r => !gcExtensionOf(r)).join('\n'))}</textarea></label>
        <label class="gc-ask-check"><input type="checkbox" name="keepCache" ${v.keepCache ? 'checked' : ''}> <span>Keep the browser cache between starts</span></label>
        ${gcSaverBoxes(v.saver, k => `name="saver" value="${k}"`)}
        <label class="gc-ask-check"><input type="checkbox" name="throwAway" ${v.throwAway ? 'checked' : ''}> <span>Throw-away: each profile is erased with everything in it when its browser is closed</span></label>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Save the template', kind: 'primary' }],
      check: f => {
        const name = f.name.trim().replace(/\s+/g, ' '), tag = f.languages.trim() ? f.languages.split(',').map(x => x.split(';')[0].trim()).find(x => !/^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$/.test(x)) : undefined;
        if (!name) return 'Give the template a name.';
        if (state.templates.some(o => (!t || o.id !== t.id) && o.name.toLowerCase() === name.toLowerCase())) return `There is already a template called "${name}".`;
        if (f.startUrl.trim() && !/^https?:\/\/\S+$/i.test(f.startUrl.trim())) return 'The start page must be a full address, for example https://example.com/';
        if (tag !== undefined) return `"${tag}" is not a language code. Example: de-DE,de,en`;
        return lines(f.extensions).some(x => x.includes(',')) ? 'The browser cannot load an extension from a folder with a comma in its name. Rename the folder first.' : '';
      }
    });
    if (!answer) return;
    const f = answer.form, typed = { name: f.name.trim(), machine: f.machine, proxy: f.proxy === 'none' ? 'none' : 'free', country: f.proxy === 'none' ? '' : f.proxy.slice(5), languages: f.languages.trim(), webrtc: f.webrtc,
      startUrl: f.startUrl.trim(), extensions: (f.library || []).concat(lines(f.extensions)), group: gcGroupName(f.group), keepCache: f.keepCache, throwAway: f.throwAway, saver: Object.fromEntries((f.saver || []).map(k => [k, true])) };
    try {
      const data = await gcApi('/api/templates/save', { template: { ...typed, ...(t ? { id: t.id } : {}) } });
      state.templates = data.templates;
      if (typeof data.revision === 'number') state.revision = Math.max(state.revision, data.revision);
      if (state.templatesOpen) renderPopup();
      gcToast(`Template "${typed.name}" saved. "New profile" and "Create many" can start from it.`);
    } catch (e) {
      gcToast('Not saved: ' + e.message, 'bad');
      await gcEditTemplate(t, typed);
    }
  }
  async function gcDeleteTemplate(t) {
    const answer = await gcAsk({
      title: 'Delete this template?', body: `<p><strong>${esc(t.name)}</strong><br>Profiles that were made from it stay as they are.</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Delete', kind: 'danger' }]
    });
    if (!answer) return;
    try {
      const data = await gcApi('/api/templates/delete', { id: t.id });
      state.templates = data.templates;
      if (typeof data.revision === 'number') state.revision = Math.max(state.revision, data.revision);
      renderPopup();
    } catch (e) { gcToast('Not deleted: ' + e.message, 'bad'); }
  }
  function renderTemplates() {
    return `
      <div style="position: fixed; inset: 0; z-index: 210; background: rgba(var(--shade), 0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 820px; max-height: 92vh; overflow: auto; padding: 24px; background: var(--surface); display: flex; flex-direction: column; gap: 14px;">
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 12px;">
            <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--text-strong);">Templates for new profiles</h3>
            <button id="close-templates" class="btn-secondary">Close</button>
          </div>
          <p style="font-size: 0.88rem; line-height: 1.5; color: var(--text-muted); margin: 0;">What a group of profiles has in common, typed once: kind of PC, country of the proxy, start page, extensions. Each new profile still becomes a PC of its own.</p>
          ${state.templates.length ? state.templates.map(t => `
            <div class="gc-tpl" data-template="${esc(t.id)}">
              <div class="gc-tpl-text"><strong>${esc(t.name)}</strong><span>${esc(gcTemplateWords(t))}</span></div>
              <div class="gc-tpl-do">
                <button class="btn-primary btn-tpl-new" data-id="${esc(t.id)}">New profile</button>
                <button class="btn-secondary btn-tpl-many" data-id="${esc(t.id)}">Create many…</button>
                <button class="btn-secondary btn-tpl-change" data-id="${esc(t.id)}">Change…</button>
                <button class="btn-danger btn-tpl-delete" data-id="${esc(t.id)}">Delete…</button>
              </div>
            </div>`).join('') : '<div class="gc-empty">No templates yet. Make one here, or out of a profile: its ⋯ menu, "Make a template of it".</div>'}
          <div><button id="btn-tpl-add" class="btn-secondary">${gcIcon('plus', 14)} New template…</button></div>
        </div>
      </div>`;
  }
  function bindTemplates() {
    gcClick('close-templates', gcClosePopup);
    gcClick('btn-tpl-add', () => gcEditTemplate(null));
    const each = (selector, fn) => gcEach(selector, 'click', btn => { const t = gcTemplate(btn.dataset.id); if (t) fn(t); });
    each('.btn-tpl-new', t => { state.templatesOpen = false; gcOpenEditor(null, t); });
    each('.btn-tpl-many', t => { Object.assign(state, { templatesOpen: false, bulkModalOpen: true, bulkTemplate: t.id }); renderPopup(); });
    each('.btn-tpl-change', t => gcEditTemplate(t));
    each('.btn-tpl-delete', gcDeleteTemplate);
  }
  const gcTemplateOptions = (chosen, none) => `<option value="">${esc(none)}</option>${state.templates.map(t => `<option value="${esc(t.id)}" ${t.id === chosen ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}`;

  // ---- Profiles from a list (import_table.py reads the file, src/data/importRow.js the rows) --------------------------------
  const GC_COLUMNS = { '': 'leave out', name: 'Name', group: 'Group', notes: 'Notes', proxy: 'Proxy, all in one', proxyType: 'Proxy: type', proxyHost: 'Proxy: address', proxyPort: 'Proxy: port', proxyUser: 'Proxy: user name',
    proxyPassword: 'Proxy: password', rotateUrl: 'Proxy: link for a new address', startUrl: 'Start page', site: 'Website (start page if there is no other)', cookies: 'Cookies' };
  async function gcImportList(file) {
    let table;
    try {
      const res = await fetch('/api/import/read', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file });
      table = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(table.error || `GhostCore answered with an error (${res.status}).`);
    } catch (e) { gcToast(`"${file.name}" was not taken in: ${e.message}`, 'bad'); return; }
    const rows = table.rows, shown = table.columns.map((name, i) => ({ name, i, example: (rows.find(r => r[i].trim()) || [])[i] || '' })).filter(c => c.example.trim());
    const secret = c => /pass|pwd|cookie|token|2fa|fakey|secret/i.test(c.name) || ['proxyPassword', 'cookies', 'rotateUrl'].includes(table.fields[c.i]);
    const example = c => (secret(c) ? '••••' : c.example.replace(/\s+/g, ' ').slice(0, 70) + (c.example.length > 70 ? '…' : ''));
    const made = (form, one) => {                                                      // the rows with the columns as they are chosen now
      const fields = {};
      shown.forEach(c => { if (form['c' + c.i]) fields[form['c' + c.i]] = c.i; });
      return (one ? rows.slice(0, 1) : rows).map(r => GCImport.rowOf(Object.fromEntries(Object.keys(fields).map(f => [f, r[fields[f]]]))));
    };
    let form = null;
    for (;;) {
      const now = c => (form ? form['c' + c.i] : table.fields[c.i]);
      const answer = await gcAsk({
        title: `${many(rows.length, 'profile')} from "${file.name}"`, wide: true,
        body: `<p>${table.kind === 'AdsPower' ? 'A list from AdsPower. ' : ''}Look whether each column is what it should be.${table.cut ? ` Only the first ${rows.length} are taken at once; ${table.cut} more are in the file.` : ''}</p>
          <div class="gc-ask-list gc-columns">${shown.map(c => `<label><span><strong>${esc(c.name)}</strong><br><span class="gc-ask-hint">${esc(example(c))}</span></span>
            <select name="c${c.i}" class="select-field" aria-label="${esc(c.name)}">${Object.keys(GC_COLUMNS).map(f => `<option value="${f}" ${now(c) === f ? 'selected' : ''}>${GC_COLUMNS[f]}</option>`).join('')}</select></label>`).join('')}</div>
          <div class="gc-ask-two">
            ${state.templates.length ? `<label class="gc-ask-field">Start from a template (optional)<select name="template" class="select-field">${gcTemplateOptions(form ? form.template : '', 'No template')}</select></label>` : ''}
            ${gcGroupField(form ? form.group : gcShownGroup(), 'Group for those without one (optional)')}
          </div>
          <label class="gc-ask-check"><input type="checkbox" name="pool" ${!form || form.pool ? 'checked' : ''}> <span>Put their proxies on the Proxies page too</span></label>
          <p class="gc-ask-hint">Every profile becomes a PC of its own that fits this one; a fingerprint or user agent from another program would not. Passwords of websites and second-factor keys are not taken over: GhostCore has no place for them.</p>`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Go on', kind: 'primary' }],
        check: f => {
          const chosen = shown.map(c => f['c' + c.i]).filter(Boolean), twice = chosen.find((x, i) => chosen.indexOf(x) < i);
          return twice ? `Two columns are "${GC_COLUMNS[twice]}". Leave one of them out.` : chosen.length ? '' : 'Say of at least one column what it is.';
        }
      });
      if (!answer) return;
      form = answer.form;
      const all = made(form), good = all.filter(r => !r.problem), bad = all.map((r, i) => ({ ...r, line: i + 1 })).filter(r => r.problem), withCookies = good.filter(r => r.cookies).length, withProxy = good.filter(r => r.proxy).length;
      const sure = await gcAsk({
        title: good.length ? `Make ${many(good.length, 'profile')}?` : 'None of them can be made',
        body: `${good.length ? `<p>${withProxy === good.length ? 'All with a proxy' : withProxy ? `${withProxy} with a proxy, ${good.length - withProxy} without: those show websites the address of this PC` : '<strong>All without a proxy</strong>: websites see the address of this PC'}${withCookies ? `; ${withCookies} with cookies. Taking those in needs about two seconds for each` : ''}.</p>` : ''}
          ${bad.length ? `<p>${bad.length === 1 ? 'One is' : `${bad.length} are`} left out:</p><div class="gc-ask-list">${bad.slice(0, 30).map(r => `<span>${r.line}. ${esc(r.name || 'without a name')}: ${esc(r.problem)}</span>`).join('')}${bad.length > 30 ? `<span>and ${bad.length - 30} more</span>` : ''}</div>` : ''}`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'back', label: 'Back to the columns' }, ...(good.length ? [{ value: 'ok', label: `Make ${good.length === 1 ? 'it' : 'them'}`, kind: 'primary' }] : [])]
      });
      if (!sure) return;
      if (sure.value === 'back') continue;
      return gcMakeFromList(good, form);
    }
  }
  async function gcMakeFromList(list, form) {
    const t = gcTemplate(form.template), group = gcGroupName(form.group), first = ((t && t.name) || 'Imported'), names = gcFreeNames(first, list.filter(r => !r.name).length);
    const made = list.map(r => {
      const p = gcProfileFrom(t, { name: r.name || names.shift(), tags: ['Imported', 'Chrome'], group: r.group ? gcGroupName(r.group) : group || (t && t.group) || '', proxy: r.proxy ? gcProxyFrom(r.proxy) : gcDirect() });
      if (r.url) p.startUrl = r.url;
      if (r.notes) p.notes = r.notes;
      return p;
    });
    const failed = await gcSaveProfiles(made);
    if (failed) return;
    const proxies = list.map(r => r.proxy).filter(Boolean);
    if (form.pool && proxies.length) await gcAddProxies(proxies);
    const cookies = list.map((r, i) => ({ id: made[i].id, name: made[i].name, text: r.cookies })).filter(x => x.text), wrong = [];
    let taken = 0;
    if (cookies.length) {
      const work = gcWork('Taking in the cookies');
      for (const [i, c] of cookies.entries()) {
        if (work.stopped.aborted) { wrong.push(`stopped after ${i} of ${cookies.length} profiles`); break; }
        work.say(`${c.name} (${i + 1} of ${cookies.length})`, 100 * i / cookies.length);
        try {
          const data = await gcApi('/api/profiles/cookies/import', { id: c.id, cookies: c.text });
          if (!data.success || !data.count) throw new Error(data.error || 'no usable cookies');
          taken++;
        } catch (e) { wrong.push(`${c.name}: ${e.message}`); if (e.status === 401) break; }
      }
      work.done();
      await fetchProfiles();
    }
    gcToast(`${many(made.length, 'profile')} made${cookies.length ? `, ${taken} with cookies` : ''}.${wrong.length ? ` Not taken in: ${wrong.slice(0, 3).join('; ')}${wrong.length > 3 ? ` and ${wrong.length - 3} more` : ''}.` : ''}`, wrong.length ? 'bad' : 'ok');
  }

  // ---- The timetable (timetable.py) ----------------------------------------------------------------------------------------
  const GC_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  function gcDaysText(days) {
    const d = days.join();
    if (d === '0,1,2,3,4,5,6') return 'every day';
    if (days.length > 2 && days.every((x, i) => !i || x === days[i - 1] + 1)) return `${GC_DAYS[days[0]]} to ${GC_DAYS[days[days.length - 1]]}`;
    return days.map(x => GC_DAYS[x]).join(', ');
  }
  const gcTimedProfiles = e => state.profiles.filter(p => (e.group ? gcGroupOf(p).toLowerCase() === e.group.toLowerCase() : e.profiles.includes(p.id)));
  async function gcOpenTimetable() {
    try { state.timetable = (await gcApi('/api/timetable')).entries; } catch (e) { gcToast(e.message, 'bad'); return; }
    state.timetableOpen = true;
    renderPopup();
  }
  async function gcTimetableDo(path, body) {
    try { state.timetable = (await gcApi(path, body)).entries; if (state.timetableOpen) renderPopup(); return ''; } catch (e) { return e.message; }
  }
  async function gcEditTime(entry) {
    const v = { name: '', profiles: [], group: '', days: [0, 1, 2, 3, 4], start: '09:00', stop: '17:00', spread: 10, on: true, ...(entry || {}) }, groups = gcGroups().map(([g]) => g);
    const list = state.profiles.slice().sort((a, b) => gcOrder(a.name, b.name));
    let wrong = '';
    for (;;) {
      const answer = await gcAsk({
        title: entry ? 'Change the entry' : 'Open profiles by the clock', wide: true,
        body: `<div class="gc-ask-two">
            <label class="gc-ask-field">Opens at<input type="time" name="start" class="input-field" value="${esc(v.start)}" required></label>
            <label class="gc-ask-field">Closes at (empty: stays open)<input type="time" name="stop" class="input-field" value="${esc(v.stop)}"></label></div>
          <div role="group" aria-label="Days" class="gc-days">${GC_DAYS.map((d, i) => `<label><input type="checkbox" name="days" value="${i}" ${v.days.includes(i) ? 'checked' : ''}> ${d}</label>`).join('')}</div>
          <div class="gc-ask-two">
            <label class="gc-ask-field">Which profiles<select name="which" class="select-field"><option value="">The ones ticked below</option>${groups.map(g => `<option value="${esc(g)}" ${g.toLowerCase() === v.group.toLowerCase() ? 'selected' : ''}>All in the group "${esc(g)}"</option>`).join('')}</select></label>
            <label class="gc-ask-field">Later by some minutes, other ones each day<select name="spread" class="select-field">${[[0, 'no, to the minute'], [5, 'up to 5 minutes'], [10, 'up to 10 minutes'], [30, 'up to 30 minutes'], [60, 'up to an hour']].map(([n, w]) => `<option value="${n}" ${v.spread === n ? 'selected' : ''}>${w}</option>`).join('')}</select></label></div>
          <div class="gc-ask-list" data-ticked ${v.group ? 'hidden' : ''}>${list.map(p => `<label class="gc-ask-check"><input type="checkbox" name="profiles" value="${esc(p.id)}" ${v.profiles.includes(p.id) ? 'checked' : ''}> <span>${esc(p.name)}${gcGroupOf(p) ? ` <span class="gc-ask-hint">${esc(gcGroupOf(p))}</span>` : ''}</span></label>`).join('') || 'There are no profiles yet.'}</div>
          <label class="gc-ask-field">Name (optional)<input type="text" name="name" class="input-field" maxlength="60" autocomplete="off" value="${esc(v.name)}" placeholder="for example Morning check"></label>
          <p class="gc-ask-hint">GhostCore has to run for this, and the PC has to be awake. A start that was missed is made up for until its end. At the end only those windows are closed that the timetable has opened. A profile opens with its start page; what happens there is up to you or a script.</p>
          ${wrong ? `<p class="gc-ask-error">${esc(wrong)}</p>` : ''}`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Save', kind: 'primary' }],
        ready: form => { const which = form.querySelector('[name=which]'), ticked = form.querySelector('[data-ticked]'); which.addEventListener('change', () => { ticked.hidden = !!which.value; }); }
      });
      if (!answer) return;
      const f = answer.form;
      Object.assign(v, { start: f.start, stop: f.stop, days: (f.days || []).map(Number), group: f.which, spread: Number(f.spread), profiles: f.profiles || [], name: f.name.trim() });
      wrong = await gcTimetableDo('/api/timetable/save', { entry: { ...(entry ? { id: entry.id } : {}), name: v.name, profiles: v.profiles, group: v.group, days: v.days, start: v.start, stop: v.stop, spread: v.spread, on: v.on } });
      if (!wrong) { if (!state.timetableOpen) await gcOpenTimetable(); return; }
    }
  }
  function gcNextText(at) {
    const d = new Date(at * 1000), day = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime(), days = Math.round((day(d) - day(new Date())) / 86400000);
    return `${days === 0 ? 'today' : days === 1 ? 'tomorrow' : GC_DAYS[(d.getDay() + 6) % 7]} at ${d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}`;
  }
  function renderTimetable() {
    return `
      <div style="position: fixed; inset: 0; z-index: 210; background: rgba(var(--shade), 0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 820px; max-height: 92vh; overflow: auto; padding: 24px; background: var(--surface); display: flex; flex-direction: column; gap: 14px;">
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 12px;">
            <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--text-strong);">Timetable</h3>
            <button id="close-timetable" class="btn-secondary">Close</button>
          </div>
          <p style="font-size: 0.88rem; line-height: 1.5; color: var(--text-muted); margin: 0;">Opens profiles by the clock, and closes them again. It works while GhostCore runs, also when this page is closed.</p>
          ${(state.timetable || []).map(e => {
            const those = gcTimedProfiles(e);
            return `<div class="gc-tpl" data-time="${esc(e.id)}">
              <label class="gc-switch" style="align-items: center;"><input type="checkbox" class="gc-time-on" data-id="${esc(e.id)}" ${e.on ? 'checked' : ''} aria-label="On"></label>
              <div class="gc-tpl-text"><strong>${esc(e.start)}${e.stop ? ' to ' + esc(e.stop) : ''}, ${esc(gcDaysText(e.days))}${e.name ? ': ' + esc(e.name) : ''}</strong>
                <span>${e.group ? `Group "${esc(e.group)}": ` : ''}${those.length ? esc(those.slice(0, 4).map(p => p.name).join(', ')) + (those.length > 4 ? ` and ${those.length - 4} more` : '') : 'no profile (any more)'}</span>
                <span>${!e.on ? 'Switched off' : e.next ? `Next: ${esc(gcNextText(e.next))}` : ''}</span></div>
              <div class="gc-tpl-do"><button class="btn-secondary btn-time-change" data-id="${esc(e.id)}">Change…</button><button class="btn-danger btn-time-delete" data-id="${esc(e.id)}">Delete</button></div>
            </div>`; }).join('') || '<div class="gc-empty">No entries yet.</div>'}
          <div><button id="btn-time-add" class="btn-secondary">${gcIcon('plus', 14)} New entry…</button></div>
        </div>
      </div>`;
  }
  function bindTimetable() {
    gcClick('close-timetable', gcClosePopup);
    gcClick('btn-time-add', () => gcEditTime(null));
    const one = id => (state.timetable || []).find(e => e.id === id);
    gcEach('.btn-time-change', 'click', btn => { const e = one(btn.dataset.id); if (e) gcEditTime(e); });
    gcEach('.gc-time-on', 'change', async box => { const e = one(box.dataset.id), wrong = e && await gcTimetableDo('/api/timetable/save', { entry: { ...e, on: box.checked } }); if (wrong) gcToast('Not saved: ' + wrong, 'bad'); });
    gcEach('.btn-time-delete', 'click', async btn => {
      const e = one(btn.dataset.id);
      if (!e) return;
      const wrong = await gcTimetableDo('/api/timetable/delete', { id: e.id });
      if (wrong) gcToast('Not deleted: ' + wrong, 'bad');
      else gcToast('The entry is deleted.', 'ok', { label: 'Undo', do: () => gcTimetableDo('/api/timetable/save', { entry: e }) });
    });
  }

  // ---- The windows of the open profiles (window_layout.py) ----------------------------------------------------------------
  const gcOpenIds = () => state.profiles.map(p => p.id).filter(id => state.activeRunningPids[id]);
  async function gcWindows(ids, how, screen) {
    try { return (await gcApi('/api/profiles/windows', { ids, how, screen: screen || 0 })).windows; } catch (e) { gcToast(e.message, 'bad'); return 0; }
  }
  const GC_LAYOUTS = { tile: ['Side by side', 'All of them at once, each in a part of the screen.'], cascade: ['One behind the other', 'Large, with every title bar to click on.'],
    front: ['Only bring them forward', 'Each window keeps its place and size.'], minimize: ['Out of the way', 'Into the taskbar. A click there, or on "Show window", brings one back.'] };
  async function gcArrange() {
    const open = gcOpenIds(), some = open.filter(id => (state.selectedProfileIds || []).includes(id)), last = state.lastLayout || 'tile';
    let screens = [];
    try { screens = (await gcApi('/api/system/screens')).screens || []; } catch (e) { /* then it is the main one */ }
    const answer = await gcAsk({
      title: 'Arrange the open windows',
      body: `${some.length && some.length < open.length ? `<label class="gc-ask-field">Which<select name="which" class="select-field"><option value="all">All ${open.length} open profiles</option><option value="some" selected>Only the ${some.length} selected</option></select></label>` : ''}
        ${Object.keys(GC_LAYOUTS).map(k => `<label class="gc-ask-check"><input type="radio" name="how" value="${k}" ${k === last ? 'checked' : ''}> <span>${GC_LAYOUTS[k][0]}<br><span class="gc-ask-hint">${GC_LAYOUTS[k][1]}</span></span></label>`).join('')}
        ${screens.length > 1 ? `<label class="gc-ask-field">Screen<select name="screen" class="select-field">${screens.map((s, i) => `<option value="${i}">${i + 1}: ${s.width} × ${s.height}${s.main ? ' (main screen)' : ''}</option>`).join('')}</select></label>` : ''}`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Arrange', kind: 'primary' }]
    });
    if (!answer) return;
    state.lastLayout = answer.form.how;
    await gcWindows(answer.form.which === 'some' ? some : gcOpenIds(), answer.form.how, Number(answer.form.screen || 0));
  }

  // ---- Extensions ------------------------------------------------------------------------------------------------------
  // One copy in the library (extension_library.py), for as many profiles as one likes.  A profile names it as "lib:<id>"; anything else in its list is a folder, .crx or .zip on
  // this PC, loaded from where it lies.
  const GC_LIB = 'lib:';
  const gcExtensionOf = ref => state.extensions.find(e => GC_LIB + e.id === ref);
  const gcExtensionName = ref => { const e = gcExtensionOf(ref); return e ? e.name : String(ref).startsWith(GC_LIB) ? `${String(ref).slice(GC_LIB.length)} (not in the library of this PC)` : ref; };
  const gcHasExtension = ref => state.profiles.filter(p => (p.customExtensions || []).includes(ref));
  const gcExtensionIcon = e => (/^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(e.icon || '') ? `<img class="gc-ext-icon" src="${e.icon}" alt="">` : `<span class="gc-ext-icon" aria-hidden="true">🧩</span>`);
  const gcTakesProxy = e => (e.rights || []).some(r => r.what === 'proxy');
  const gcExtensionTicks = (chosen, attribute) => state.extensions.map(e => `<label class="gc-ask-check gc-ext-tick"><input type="checkbox" ${attribute(GC_LIB + e.id)} ${chosen.includes(GC_LIB + e.id) ? 'checked' : ''}> ${gcExtensionIcon(e)}
      <span><strong>${esc(e.name)}</strong> ${esc(e.version)}${gcTakesProxy(e) ? '<br><span class="gc-ext-warn">Can replace the proxy of a profile</span>' : ''}</span></label>`).join('');
  const gcRights = rights => (rights || []).length ? `<ul class="gc-rights">${rights.map(r => `<li class="${r.serious ? 'serious' : ''}">${esc(r.text)}</li>`).join('')}</ul>` : '<p>It asks for nothing special: it cannot see the pages you open.</p>';

  // Shows what was looked at and asks.  Returns the name a profile uses for it, '' after a no.
  async function gcConfirmExtension(found, where) {
    const users = found.have ? gcHasExtension(GC_LIB + found.id) : [], folder = where && !found.storeId && !/\.(crx|zip)$/i.test(where);
    const answer = await gcAsk({
      title: found.have ? `Replace version ${found.have} of "${found.name}"?` : `Add "${found.name}"?`, wide: true,
      body: `<div class="gc-ext-head">${gcExtensionIcon(found)}<div><strong>${esc(found.name)}</strong> ${esc(found.version)}${found.description ? `<br>${esc(found.description)}` : ''}<br><span class="gc-ask-hint">${found.storeId ? 'From the Chrome Web Store, signature checked' : 'From this PC'}</span></div></div>
        ${found.have && users.length ? `<p>${many(users.length, 'profile')} ${users.length === 1 ? 'gets' : 'get'} it at the next start.</p>` : ''}
        ${found.have && (found.newRights || []).length ? `<p><strong>New in this version:</strong></p>${gcRights((found.rights || []).filter(r => found.newRights.includes(r.text)))}<p><strong>All it may do:</strong></p>` : '<p><strong>What it may do in a profile:</strong></p>'}
        ${gcRights(found.rights)}
        <p class="gc-ask-hint">Websites can recognise some extensions. Leave out what changes the fingerprint (user agent, canvas, WebRTC ...): GhostCore does that, and two of them contradict each other.</p>
        ${folder ? '<label class="gc-ask-check"><input type="checkbox" name="inPlace"> <span>Load it from this folder, without a copy<br><span class="gc-ask-hint">For an extension you are writing yourself: changes in the folder count from the next start.</span></span></label>' : ''}`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: found.have ? 'Replace it' : 'Add it', kind: 'primary' }]
    });
    if (!answer || answer.form.inPlace) {
      gcApi('/api/extensions/forget', { ticket: found.ticket }).catch(() => {});
      return answer ? where : '';
    }
    try {
      const data = await gcApi('/api/extensions/add', { ticket: found.ticket });
      state.extensions = data.extensions;
      state.revision = Math.max(state.revision, data.revision || 0);
      return GC_LIB + data.id;
    } catch (e) { gcToast('Not added: ' + e.message, 'bad'); return ''; }
  }
  // `where`: a link to the Web Store, an id, or a folder, .crx or .zip on this PC
  async function gcAddExtension(where, button) {
    where = String(where || '').trim().replace(/^"|"$/g, '');
    if (!where) { gcToast('Paste a link to the Chrome Web Store, or the path of a folder, .crx or .zip.', 'bad'); return ''; }
    const words = button && button.textContent;
    if (button) { button.disabled = true; button.textContent = 'Looking…'; }
    try {
      const found = await gcApi('/api/extensions/look', { where });
      const ref = await gcConfirmExtension(found, where);
      if (ref && ref.includes(',') && !ref.startsWith(GC_LIB)) { gcToast('The browser cannot load an extension from a folder with a comma in its name. Rename the folder first.', 'bad'); return ''; }
      return ref;
    } catch (e) {
      gcToast(e.message, 'bad');
      return '';
    } finally { if (button) { button.disabled = false; button.textContent = words; } }
  }

  // Which profiles have it: `ids` (null: any), one choice for each extension of the library
  async function gcExtensionsFor(ids) {
    const list = ids.map(id => state.profiles.find(p => p.id === id)).filter(Boolean);
    if (!list.length) return;
    if (!state.extensions.length) { Object.assign(state, { extensionsOpen: true }); renderPopup(); return; }
    const having = e => list.filter(p => (p.customExtensions || []).includes(GC_LIB + e.id)).length;
    const answer = await gcAsk({
      title: `Extensions for ${many(list.length, 'profile')}`, wide: true,
      body: `<div class="gc-ask-list" style="max-height: 50vh;">${state.extensions.map(e => { const n = having(e); return `<div class="gc-ext-choice">${gcExtensionIcon(e)}<span><strong>${esc(e.name)}</strong> ${esc(e.version)}<br><span class="gc-ask-hint">${n ? n === list.length ? (n === 1 ? 'The profile has it' : 'All of them have it') : `${n} of ${list.length} have it` : list.length === 1 ? 'The profile does not have it' : 'None of them has it'}</span></span>
          <select name="${esc(e.id)}" class="select-field" aria-label="${esc(e.name)}"><option value="">leave as it is</option><option value="in" ${n === list.length ? 'disabled' : ''}>give it to ${list.length === 1 ? 'it' : 'all'}</option><option value="out" ${n ? '' : 'disabled'}>take it away</option></select></div>`; }).join('')}</div>
        <p class="gc-ask-hint">Counts from the next start of a profile. More extensions: the ⋯ menu at the top, "Extensions…".</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Save', kind: 'primary' }]
    });
    if (!answer) return;
    const into = state.extensions.filter(e => answer.form[e.id] === 'in').map(e => GC_LIB + e.id), out = state.extensions.filter(e => answer.form[e.id] === 'out').map(e => GC_LIB + e.id);
    const changed = ids.map(id => state.profiles.find(p => p.id === id)).filter(Boolean).map(p => {
      const before = p.customExtensions || [], after = before.filter(r => !out.includes(r)).concat(into.filter(r => !before.includes(r)));
      return after.length === before.length && after.every((r, i) => r === before[i]) ? null : { ...copyOf(p), customExtensions: after };
    }).filter(Boolean);
    if (!changed.length || await gcSaveProfiles(changed)) return;
    gcToast(`${many(changed.length, 'profile')} changed.${changed.some(gcIsRunning) ? ' An open browser gets it at its next start.' : ''}`);
  }
  async function gcProfilesOf(e) {
    const ref = GC_LIB + e.id, list = state.profiles.slice().sort((a, b) => gcOrder(a.name, b.name));
    const answer = await gcAsk({
      title: `Profiles with "${e.name}"`, wide: true,
      body: `<div class="gc-ask-list" style="max-height: 50vh;">${list.map(p => `<label class="gc-ask-check"><input type="checkbox" name="ids" value="${esc(p.id)}" ${(p.customExtensions || []).includes(ref) ? 'checked' : ''}> <span>${esc(p.name)}${gcGroupOf(p) ? ` <span class="gc-ask-hint">${esc(gcGroupOf(p))}</span>` : ''}</span></label>`).join('') || 'There are no profiles yet.'}</div>
        <p class="gc-ask-hint">Counts from the next start of a profile. Many at once: select them in the list, then "Extensions…".</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Save', kind: 'primary' }]
    });
    if (!answer) return;
    const wanted = answer.form.ids || [], known = list.map(p => p.id);
    const changed = state.profiles.filter(p => known.includes(p.id) && wanted.includes(p.id) !== (p.customExtensions || []).includes(ref))
      .map(p => ({ ...copyOf(p), customExtensions: wanted.includes(p.id) ? (p.customExtensions || []).concat(ref) : p.customExtensions.filter(r => r !== ref) }));
    if (!changed.length || await gcSaveProfiles(changed)) return;
    renderPopup();
    gcToast(`${many(changed.length, 'profile')} changed.${changed.some(gcIsRunning) ? ' An open browser gets it at its next start.' : ''}`);
  }
  async function gcRemoveExtension(e) {
    const users = gcHasExtension(GC_LIB + e.id), templates = state.templates.filter(t => t.extensions.includes(GC_LIB + e.id));
    const answer = await gcAsk({
      title: `Remove "${e.name}"?`,
      body: `<p>It goes out of the library${users.length ? ` and out of ${users.length === 1 ? `the profile "${esc(users[0].name)}"` : `${users.length} profiles`}` : ''}${templates.length ? ` and out of ${many(templates.length, 'template')}` : ''}.${users.length ? ' An open browser keeps it until it is closed.' : ''}</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Remove', kind: 'danger' }]
    });
    if (!answer) return;
    try {
      const data = await gcApi('/api/extensions/remove', { id: e.id });
      state.extensions = data.extensions;
      state.templates = data.templates;
      gcTakeProfiles(data.profiles, data.revision);
      renderPage();
      renderPopup();
    } catch (err) { gcToast('Not removed: ' + err.message, 'bad'); }
  }
  // Newer versions from the Web Store.  One that wants more than before is only taken after a yes.
  async function gcNewerExtensions(list) {
    if (state.extensionsBusy) return;
    const done = [], wrong = [];
    for (const e of list) {
      state.extensionsBusy = `Looking for a newer version of ${e.name}…`;
      if (state.extensionsOpen) renderPopup();
      try {
        const { found } = await gcApi('/api/extensions/newer', { id: e.id });
        if (!found) continue;
        if (found.newRights.length) { if (await gcConfirmExtension(found)) done.push(`${e.name} ${found.version}`); continue; }
        const data = await gcApi('/api/extensions/add', { ticket: found.ticket });
        state.extensions = data.extensions;
        state.revision = Math.max(state.revision, data.revision || 0);
        done.push(`${e.name} ${found.version}`);
      } catch (err) { wrong.push(`${e.name}: ${err.message}`); }
    }
    state.extensionsBusy = '';
    try { state.extensions = (await gcApi('/api/extensions')).extensions; } catch (e) { /* shown at the next look */ }
    if (state.extensionsOpen) renderPopup();
    if (wrong.length) gcToast(wrong[0] + (wrong.length > 1 ? ` (and ${wrong.length - 1} more)` : ''), 'bad');
    else gcToast(done.length ? `New: ${done.join(', ')}. The profiles get ${done.length === 1 ? 'it' : 'them'} at their next start.` : list.length === 1 ? 'This is the newest version.' : 'All extensions are up to date.');
  }
  function renderExtensions() {
    const store = state.extensions.filter(e => e.storeId), looked = store.length ? Math.min(...store.map(e => e.looked || e.updated || 0)) : 0;
    const lost = Array.from(new Set(state.profiles.flatMap(p => p.customExtensions || []).filter(r => String(r).startsWith(GC_LIB) && !gcExtensionOf(r))));
    const used = ref => { const u = gcHasExtension(ref); return u.length ? `Used by ${u.slice(0, 3).map(p => p.name).join(', ')}${u.length > 3 ? ` and ${u.length - 3} more` : ''}` : 'No profile uses it yet'; };
    return `
      <div style="position: fixed; inset: 0; z-index: 210; background: rgba(var(--shade), 0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 860px; max-height: 92vh; overflow: auto; padding: 24px; background: var(--surface); display: flex; flex-direction: column; gap: 14px;">
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 12px;">
            <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--text-strong);">Extensions</h3>
            <button id="close-extensions" class="btn-secondary">Close</button>
          </div>
          <p style="font-size: 0.88rem; line-height: 1.5; color: var(--text-muted); margin: 0;">Added once, for as many profiles as you like. Paste the address of its page in the Chrome Web Store, or the path of a folder, .crx or .zip on this PC. You see what it may do before it is added.</p>
          <form id="gc-ext-add" style="display: flex; gap: 8px; flex-wrap: wrap;">
            <input type="text" id="gc-ext-where" class="input-field" style="flex: 1 1 360px;" autocomplete="off" spellcheck="false" placeholder="https://chromewebstore.google.com/detail/…" aria-label="Link to the Chrome Web Store, or a path on this PC">
            <button type="submit" id="gc-ext-look" class="btn-primary" ${state.extensionsBusy ? 'disabled' : ''}>Look at it</button>
          </form>
          ${state.extensionsBusy ? `<p class="gc-ask-hint" role="status">${esc(state.extensionsBusy)}</p>` : ''}
          ${lost.map(ref => `<div class="gc-tpl" data-lost="${esc(ref)}"><div class="gc-tpl-text"><strong>${esc(ref.slice(GC_LIB.length))}</strong><span>Not in the library of this PC. ${esc(used(ref))}.</span></div>
              <div class="gc-tpl-do">${/^lib:[a-p]{32}$/.test(ref) ? `<button class="btn-primary btn-ext-get" data-id="${esc(ref.slice(GC_LIB.length))}">Get it from the Web Store</button>` : ''}</div></div>`).join('')}
          ${state.extensions.map(e => `
            <div class="gc-tpl" data-extension="${esc(e.id)}">
              ${gcExtensionIcon(e)}
              <div class="gc-tpl-text"><strong>${esc(e.name)} ${esc(e.version)}</strong>${e.problem ? `<span class="gc-ext-warn">${esc(e.problem)}</span>` : e.description ? `<span>${esc(e.description)}</span>` : ''}
                <span>${esc(used(GC_LIB + e.id))}</span>
                ${e.problem ? '' : `<details><summary>What it may do${(e.rights || []).some(r => r.serious) ? ' <span class="gc-ext-warn">(more than most)</span>' : ''}</summary>${gcRights(e.rights)}</details>`}</div>
              <div class="gc-tpl-do">
                <button class="btn-secondary btn-ext-profiles" data-id="${esc(e.id)}">Profiles…</button>
                ${e.storeId ? `<button class="btn-secondary btn-ext-newer" data-id="${esc(e.id)}" ${state.extensionsBusy ? 'disabled' : ''}>Newer version?</button>` : ''}
                <button class="btn-danger btn-ext-remove" data-id="${esc(e.id)}">Remove…</button>
              </div>
            </div>`).join('') || (lost.length ? '' : '<div class="gc-empty">No extensions yet. GhostCore\'s own protection is in every profile anyway.</div>')}
          ${store.length > 1 ? `<div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;"><button id="btn-ext-newer-all" class="btn-secondary" ${state.extensionsBusy ? 'disabled' : ''}>Look for newer versions of all</button>
            <span class="gc-ask-hint">${looked ? `Looked at ${new Date(looked * 1000).toLocaleDateString()}. ` : ''}The browser of a profile does not update extensions by itself.</span></div>` : ''}
        </div>
      </div>`;
  }
  function bindExtensions() {
    gcClick('close-extensions', gcClosePopup);
    const form = el('gc-ext-add'), add = async (where, button) => { if (await gcAddExtension(where, button) && state.extensionsOpen) renderPopup(); };
    if (form) form.addEventListener('submit', e => { e.preventDefault(); add(el('gc-ext-where').value, el('gc-ext-look')); });
    const each = (selector, fn) => gcEach(selector, 'click', btn => { const e = state.extensions.find(x => x.id === btn.dataset.id); if (e) fn(e); });
    gcEach('.btn-ext-get', 'click', btn => add(btn.dataset.id, btn));
    each('.btn-ext-profiles', gcProfilesOf);
    each('.btn-ext-newer', e => gcNewerExtensions([e]));
    each('.btn-ext-remove', gcRemoveExtension);
    gcClick('btn-ext-newer-all', () => gcNewerExtensions(state.extensions.filter(e => e.storeId)));
  }

  // A profile for one visit: made, opened, and erased by the server when its browser is closed (server.py, "throw-away profiles").
  async function gcThrowAway() {
    if (!state.chromeAvailable) { openChromiumInstallerModal(); return; }
    const last = state.lastVisit || {}, first = state.proxies.length ? 'free:' : 'direct';
    const px = x => `<option value="${esc(x.id)}">[${esc(x.type)}] ${esc(GCProxy.address(x))}${x.location ? ' (' + esc(x.location) + ')' : ''}</option>`;
    const answer = await gcAsk({
      title: 'Throw-away profile',
      body: `<p>For one visit. It opens at once, as a PC of its own. When its browser is closed, GhostCore erases it: cookies, logins, history and the profile itself.</p>
        ${state.templates.length ? `<label class="gc-ask-field">Start from<select name="template" class="select-field">${gcTemplateOptions(last.template, 'No template')}</select></label>` : ''}
        <label class="gc-ask-field">Proxy<select name="proxy" class="select-field"><option value="direct">No proxy: websites see the address of this PC</option>${gcFreeOptions('')}
          ${state.proxies.length ? `<optgroup label="This one">${state.proxies.map(px).join('')}</optgroup>` : ''}</select></label>
        <label class="gc-ask-field">Start page (optional)<input type="url" name="url" class="input-field" placeholder="https://…" autocomplete="off"></label>
        <p class="gc-ask-hint">Files you download stay in your Downloads folder. To keep the profile after all: its ⋯ menu, "Keep this profile", before you close it.</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Open it', kind: 'primary' }],
      check: f => f.url.trim() && !/^https?:\/\/\S+$/i.test(f.url.trim()) ? 'The start page must be a full address, for example https://example.com/'
        : f.proxy.startsWith('free:') && !gcFreeProxies(f.proxy.slice(5)).length ? gcNoFree(f.proxy.slice(5)) : '',
      ready: form => {
        const proxy = form.querySelector('[name=proxy]'), template = form.querySelector('[name=template]');
        const set = value => { if (value.startsWith('free:')) gcChooseFree(proxy, value); else proxy.value = value; };
        const follow = () => { const t = gcTemplate(template.value); if (t) { set(t.proxy === 'free' ? `free:${t.country}` : 'direct'); form.querySelector('[name=url]').value = t.startUrl; } };
        set(last.proxy === undefined ? first : last.proxy);
        if (template) { template.addEventListener('change', follow); follow(); }
      }
    });
    if (!answer) return;
    const f = answer.form, t = gcTemplate(f.template), how = f.proxy;
    const chosen = how.startsWith('free:') ? gcFreeProxies(how.slice(5))[0] : state.proxies.find(x => x.id === how);
    if (how !== 'direct' && !chosen) { gcToast(gcNoFree(how.startsWith('free:') ? how.slice(5) : ''), 'bad'); return; }
    state.lastVisit = { template: f.template || '', proxy: how.startsWith('free:') || how === 'direct' ? how : undefined };
    const p = gcProfileFrom(t, { name: gcFreeNames('Throw-away', 1)[0], tags: ['Chrome'], group: (t && t.group) || gcShownGroup(), proxy: chosen ? gcProxyFrom(chosen) : gcDirect() });
    p.throwAway = true;
    if (f.url.trim()) p.startUrl = f.url.trim(); else delete p.startUrl;
    if (!await gcSaveProfiles([p])) await launchRealChrome(p.id);
  }
  async function gcKeepProfile(id) {
    const p = state.profiles.find(x => x.id === id);
    if (!p) return;
    const c = copyOf(p);
    delete c.throwAway;
    if (!await gcSaveProfiles([c])) gcToast(`"${c.name}" stays from now on, with its cookies and logins.`);
  }

  // ---- A whole profile in one file -------------------------------------------------------------------------------------
  // The server sends everything as one stream (profile_move.py).  It is encrypted here while it arrives, and becomes a file; the password never leaves this page.
  //   "GCPROFL1", 4 bytes length of the head, the head (JSON: rounds, salt, prefix, piece), then the pieces, each AES-256-GCM.  The nonce of a piece is the prefix (7 random
  //   bytes), its number (4) and whether it is the last one (1), and the beginning of the file is sealed with every piece: none can be left out, swapped or cut off unnoticed.
  //   The key comes from the password through PBKDF2-SHA-256.
  const GC_SEAL = { magic: 'GCPROFL1', piece: 1 << 20, rounds: 600000 };
  const gcB64 = buffer => { let s = ''; new Uint8Array(buffer).forEach(b => { s += String.fromCharCode(b); }); return btoa(s); };
  const gcFromB64 = text => Uint8Array.from(atob(text), c => c.charCodeAt(0));
  async function gcKeyOf(password, salt, rounds) {
    const raw = await crypto.subtle.importKey('raw', new TextEncoder().encode(password), 'PBKDF2', false, ['deriveKey']);
    return crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: rounds }, raw, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  }
  const gcText = new TextEncoder(), gcRandom = n => crypto.getRandomValues(new Uint8Array(n));
  const gcJoin = parts => { const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0)); let at = 0; parts.forEach(p => { out.set(p, at); at += p.length; }); return out; };
  const gcNumber = n => new Uint8Array([n >>> 24, n >>> 16, n >>> 8, n]);
  const gcNonce = (prefix, n, last) => gcJoin([prefix, gcNumber(n), [last ? 1 : 0]]);

  // give(bytes) as often as needed, then end() for the encrypted file
  async function gcSealer(password) {
    const salt = gcRandom(16), prefix = gcRandom(7);
    const head = gcText.encode(JSON.stringify({ rounds: GC_SEAL.rounds, salt: gcB64(salt), prefix: gcB64(prefix), piece: GC_SEAL.piece }));
    const start = gcJoin([gcText.encode(GC_SEAL.magic), gcNumber(head.length), head]), key = await gcKeyOf(password, salt, GC_SEAL.rounds);
    const parts = [start], piece = new Uint8Array(GC_SEAL.piece);
    let held = 0, n = 0;
    const put = async last => {
      const sealed = await crypto.subtle.encrypt({ name: 'AES-GCM', iv: gcNonce(prefix, n++, last), additionalData: start }, key, piece.subarray(0, held));
      parts.push(new Blob([sealed]));
      held = 0;
    };
    return {
      async give(data) {
        for (let at = 0; at < data.length;) {
          if (held === piece.length) await put(false);                    // (not before more has come: the last piece is marked)
          const part = data.subarray(at, at + piece.length - held);
          piece.set(part, held);
          held += part.length;
          at += part.length;
        }
      },
      async end() { await put(true); return new Blob(parts, { type: 'application/octet-stream' }); }
    };
  }
  // Calls take(bytes, number) with every decrypted piece, one after the other.
  async function gcUnseal(file, password, take) {
    const read = async (from, to) => new Uint8Array(await file.slice(from, to).arrayBuffer()), other = new Error('This is not a profile file of GhostCore.');
    const begin = await read(0, 12), size = begin.length === 12 ? new DataView(begin.buffer).getUint32(8) : 0;
    if (new TextDecoder().decode(begin.subarray(0, 8)) !== GC_SEAL.magic || !size || size > 65536) throw other;
    const start = await read(0, 12 + size);
    let head, salt, prefix;
    try { head = JSON.parse(new TextDecoder().decode(start.subarray(12))); salt = gcFromB64(head.salt); prefix = gcFromB64(head.prefix); } catch (e) { throw other; }
    if (!(head.rounds >= 1 && head.rounds <= 5000000) || !(head.piece >= 1024 && head.piece <= 16777216) || salt.length !== 16 || prefix.length !== 7) throw other;
    const key = await gcKeyOf(password, salt, head.rounds), whole = head.piece + 16;
    for (let at = start.length, n = 0; ; at += whole, n++) {
      const last = at + whole >= file.size;
      let plain;
      try { plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: gcNonce(prefix, n, last), additionalData: start }, key, await read(at, at + whole)); }
      catch (e) { throw new Error(n ? 'The file is damaged, or it was not copied completely.' : 'The password is wrong, or the file is damaged.'); }
      await take(new Uint8Array(plain), n);
      if (last) return;
    }
  }

  // A window that says how far a longer job is, with one button to stop it.  `stopped` is an AbortSignal.
  function gcWork(title) {
    const stop = new AbortController(), shade = document.createElement('div');
    shade.className = 'gc-ask-shade';
    shade.innerHTML = `<div class="gc-ask glass-panel" id="gc-work" role="dialog" aria-modal="true" aria-label="${esc(title)}" tabindex="-1"><h3>${esc(title)}</h3>
      <div class="gc-ask-body"><p role="status" id="gc-work-text"></p><progress id="gc-work-bar" max="100"></progress></div>
      <div class="gc-ask-buttons"><button type="button" class="btn-secondary" id="gc-work-stop">Stop</button></div></div>`;
    document.body.appendChild(shade);
    shade.querySelector('#gc-work-stop').addEventListener('click', () => stop.abort());
    shade.querySelector('#gc-work').focus();
    const bar = shade.querySelector('#gc-work-bar');
    return {
      stopped: stop.signal,
      say(text, percent) { shade.querySelector('#gc-work-text').textContent = text; if (percent === undefined) bar.removeAttribute('value'); else bar.value = percent; },
      hide(on) { shade.hidden = on; },
      done() { shade.remove(); }
    };
  }
  const gcCanSeal = () => {
    if (window.crypto && crypto.subtle) return true;
    gcToast('The file is encrypted in this page, and a browser allows that only when the dashboard is opened on this PC itself (localhost).', 'bad');
    return false;
  };

  async function gcMoveOut(id) {
    const p = state.profiles.find(x => x.id === id);
    if (!p || !gcCanSeal()) return;
    const answer = await gcAsk({
      title: `Take "${p.name}" to another PC`, wide: true,
      body: `<p>The whole profile goes into one encrypted file: its settings with the proxy login, its cookies, so that you stay logged in, what websites and extensions stored, history and bookmarks.</p>
        <p>What is tied to this PC stays behind: passwords that are saved in the browser itself, open tabs, and what websites may do with files or USB and Bluetooth devices here.</p>
        <p>${gcIsRunning(p) ? '<strong>Its browser is open and will be closed for this.</strong> That is fine: logins that end with the browser are taken along too.'
          : 'Its browser is closed. Some websites log you out when that happens. To take such logins along as well, start the profile, log in, and choose this again while it is open.'}</p>
        <label class="gc-ask-field">Password for the file<input type="password" name="password" class="input-field" autocomplete="new-password"></label>
        <label class="gc-ask-field">The same password again<input type="password" name="again" class="input-field" autocomplete="new-password"></label>
        <p class="gc-ask-hint">Whoever has the file and the password is logged in as you. Without the password nobody can open it, also not you.</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Save the file', kind: 'primary' }],
      check: f => f.password.length < 10 ? 'Use at least 10 characters for the password.' : f.password !== f.again ? 'The two passwords are not the same.' : ''
    });
    if (!answer) return;
    const work = gcWork(`Packing "${p.name}"`);
    try {
      await gcApi('/api/lock/sure', {});                   // (a stream cannot ask for the password)
      work.say('Reading the cookies…');
      const res = await fetch('/api/profiles/pack', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id, close: true }), signal: work.stopped });
      if (!res.ok) throw new Error(((await res.json().catch(() => null)) || {}).error || `GhostCore answered with an error (${res.status}).`);
      const seal = await gcSealer(answer.form.password), from = res.body.getReader();
      for (let got = 0; ;) {
        const { done, value } = await from.read();
        if (done) break;
        await seal.give(value);
        got += value.length;
        work.say(`Packing and encrypting: ${gcSize(got)} so far`);
      }
      const file = await seal.end(), day = new Date(), two = n => String(n).padStart(2, '0');
      gcDownload(`${p.name.replace(/[^\p{L}\p{N} ._-]+/gu, ' ').replace(/\s+/g, ' ').trim().slice(0, 60) || 'profile'} ${day.getFullYear()}-${two(day.getMonth() + 1)}-${two(day.getDate())}.gcprofile`, file, 'application/octet-stream');
      gcToast(`"${p.name}" is saved in one file (${gcSize(file.size)}). On the other PC: ⋯, then "Bring in a profile from another PC". After that, use it only there: two PCs with the same cookies look like a stolen login.`);
    } catch (e) {
      if (work.stopped.aborted) { gcToast('Stopped. No file was saved.', 'info'); return; }
      const why = await gcApi('/api/profiles/pack/problem').catch(() => ({}));
      gcToast('No file was saved: ' + (why.problem || e.message), 'bad');
    } finally {
      work.done();
    }
  }

  async function gcMoveIn(file) {
    if (!gcCanSeal()) return;
    if (!state.chromeAvailable) { openChromiumInstallerModal(); return; }
    const answer = await gcAsk({
      title: 'Bring in a profile from another PC',
      body: `<p><strong>${esc(file.name)}</strong> (${esc(gcSize(file.size))})</p><label class="gc-ask-field">Password of the file<input type="password" name="password" class="input-field" autocomplete="off"></label>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Open', kind: 'primary' }], check: f => f.password ? '' : 'Type the password.'
    });
    if (!answer) return;
    const work = gcWork('Bringing in a profile');
    let ticket = '', extensions = false, about = null, given = 0;
    const halt = () => { if (work.stopped.aborted) throw new Error('stopped'); };
    try {
      work.say('Opening the file…');
      await gcUnseal(file, answer.form.password, async (data, n) => {
        halt();
        if (!ticket) ticket = (await gcApi('/api/profiles/unpack/start', {})).ticket;                        // (not before the password was right)
        const res = await fetch(`/api/profiles/unpack/part?ticket=${encodeURIComponent(ticket)}&n=${n}`, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: data });
        const said = await res.json().catch(() => ({}));
        if (!res.ok) { ticket = ''; throw new Error(said.error || `GhostCore answered with an error (${res.status}).`); }
        if (said.about && !about) {
          about = said.about;
          work.hide(true);
          const yes = await gcAsk({
            title: `Bring in "${about.name}"?`, wide: true,
            body: `<p>Made ${about.created ? 'on ' + esc(gcDay(about.created)) : 'on another PC'}: ${many(about.cookies, 'cookie')}, ${esc(gcSize(about.bytes))} of browser data${about.extensions.length ? `, ${many(about.extensions.length, 'extension')}` : ''}.</p>
              ${about.here ? '<p>This very profile is in your list already. You get a second one next to it.</p>' : ''}
              ${about.extensions.length ? `<label class="gc-ask-check"><input type="checkbox" name="extensions" checked> <span>Also take its extensions: <strong>${about.extensions.map(esc).join('</strong>, <strong>')}</strong></span></label>` : ''}
              <p class="gc-ask-hint">Only open files that you made yourself, or that come from somebody you trust fully. Such a file is a whole browser: whoever made it can have put anything into it.</p>`,
            buttons: [{ value: 'cancel', label: 'Stop' }, { value: 'ok', label: 'Bring it in', kind: 'primary' }]
          });
          if (!yes) throw new Error('stopped');
          extensions = yes.form.extensions === true;
          work.hide(false);
        }
        given += data.length;
        work.say('Unpacking…', Math.min(100, 100 * given / file.size));
      });
      halt();
      work.say('The browser takes in the cookies…');
      const done = await gcApi('/api/profiles/unpack/finish', { ticket, extensions });
      ticket = '';
      if (!gcTakeProfiles(done.profiles, done.revision)) await fetchProfiles();
      renderPage();
      pollActivity();
      const what = `"${done.name}" is here, with ${many(done.cookies.count, 'cookie')}${done.extensions ? ` and ${many(done.extensions, 'extension')}` : ''}.${done.cookies.failed ? ` ${many(done.cookies.failed, 'cookie')} could not be taken over.` : ''}`;
      if (!done.changes.length) { gcToast(what); return; }
      work.done();
      await gcAsk({
        title: 'The profile is here', body: `<p>${esc(what)}</p><p>This PC is another machine than the one it comes from, so the profile had to change:</p><ul>${done.changes.map(c => `<li>${esc(c)}</li>`).join('')}</ul>
          <p class="gc-ask-hint">Websites where it is logged in see a different computer. Some ask you to log in again.</p>`,
        buttons: [{ value: 'ok', label: 'OK', kind: 'primary' }]
      });
    } catch (e) {
      if (ticket) gcApi('/api/profiles/unpack/stop', { ticket }).catch(() => {});
      if (e.message === 'stopped') gcToast('Stopped. Nothing was brought in.', 'info'); else gcToast('Nothing was brought in: ' + e.message, 'bad');
    } finally {
      work.done();
    }
  }

  // ---- Proxies: test -------------------------------------------------------------------------------------------------
  // Whose address a proxy comes out at, as the lookup service said it: [on the chip, in a sentence, what it means].
  const GC_NETWORKS = {
    hosting: ['Hosting company', 'a hosting company', 'Websites can look that up, and many are stricter with such addresses than with those of an internet provider.'],
    isp: ['Internet provider', 'an internet provider', 'Home and mobile connections have addresses like this, so it does not stand out.'],
    business: ['Company', 'a company', 'Neither a hosting company nor an internet provider for homes.'],
    education: ['School or university', 'a school or university', 'Unusual for an ordinary visitor.'],
    government: ['Public authority', 'a public authority', 'Unusual for an ordinary visitor.']
  };
  const gcNetwork = x => (x && Object.prototype.hasOwnProperty.call(GC_NETWORKS, x.networkKind) && GC_NETWORKS[x.networkKind]) || null;
  // "a hosting company (M247 Europe SRL)", or only the name when nobody said what kind of network it is, or ''.
  function gcWhose(x) {
    const net = gcNetwork(x), name = (x && x.network) || '';
    return net ? net[1] + (name ? ` (${name})` : '') : name;
  }
  function gcNetworkChip(x) {
    const net = gcNetwork(x), name = (x && x.network) || '';
    if (!net && !name) return '';
    return `<span class="gc-chip gc-chip-net" data-network="${esc(net ? x.networkKind : 'unknown')}" title="${esc(net ? `The address websites see belongs to ${gcWhose(x)}. ${net[2]}` : `The address websites see belongs to ${name}. What kind of network that is could not be looked up.`)}">${esc(net ? net[0] : name)}</span>`;
  }
  function gcTestSentence(r) {
    if (r.status !== 'online' && !r.success) return r.error || 'It does not work.';
    const where = r.exitIp ? `websites see ${r.exitIp}${r.location ? ` (${r.location})` : ''}${gcWhose(r) ? `, an address of ${gcWhose(r)}` : ''}` : r.placeOf === 'entry' && r.location ? `its own address is in ${r.location}; where it comes out could not be looked up` : 'where it comes out could not be looked up';
    return `Works: ${r.detectedType}, ${r.latency} ms, ${where}.${r.notice ? ' ' + r.notice : ''}`;
  }
  async function gcTestProxy(px) {
    if (state.testingProxies.includes(px.id)) return;
    state.testingProxies = state.testingProxies.concat(px.id);
    renderPage();
    try {
      const r = await gcApi('/api/proxy/test', { id: px.id, type: px.type, ip: px.ip, port: px.port, username: px.username, password: px.password, tlsOnly: px.tlsOnly === true });
      gcToast(`${GCProxy.address(px)}: ${gcTestSentence(r)}`, r.success ? 'ok' : 'bad');
    } catch (e) {
      gcToast(`${GCProxy.address(px)}: ${e.message}`, 'bad');
    }
    state.testingProxies = state.testingProxies.filter(id => id !== px.id);
    await fetchProfiles();
  }
  // ---- The list of proxies: label, group, order, a new address -------------------------------------------------------
  const GC_PROXY_SORTS = { added: 'As they were added', speed: 'Fastest first', place: 'By country', label: 'By label', group: 'By group' };
  function gcProxyGroups() {                             // [[name, how many], ...] in alphabetical order
    const n = new Map();
    state.proxies.forEach(px => { if (px.group) n.set(px.group, (n.get(px.group) || 0) + 1); });
    return Array.from(n).sort((a, b) => gcOrder(a[0], b[0]));
  }
  function gcShownProxyGroup() {                         // a group that is gone (its last proxy left it) shows everything again
    const g = state.proxyGroup;
    return g === 'none' ? (gcProxyGroups().length ? g : '') : state.proxies.some(px => 'g:' + (px.group || '') === g && px.group) ? g : '';
  }
  // Working ones by speed, then the ones nobody has tested, then those that do not work.
  function gcSpeedOf(px) {
    const h = state.proxyHealthMap[px.id];
    return h && !h.online ? 1e9 : (h && h.latency > 0 && h.latency) || (px.latency > 0 && px.latency) || 1e8;
  }
  function gcSortProxies(list) {
    const place = px => px.country || px.location || '', words = pick => (a, b) => !pick(a) - !pick(b) || gcOrder(pick(a), pick(b)) || gcSpeedOf(a) - gcSpeedOf(b);
    const by = { speed: (a, b) => gcSpeedOf(a) - gcSpeedOf(b), place: words(place), label: words(px => px.label || ''), group: words(px => px.group || '') }[state.proxySort];
    return by ? list.slice().sort(by) : list;
  }
  function gcRememberProxies() { try { localStorage.setItem('ghostcore-proxies', JSON.stringify({ group: state.proxyGroup, sort: state.proxySort })); } catch (e) {} }
  try {
    const kept = JSON.parse(localStorage.getItem('ghostcore-proxies')) || {};
    if (typeof kept.group === 'string') state.proxyGroup = kept.group;
    if (GC_PROXY_SORTS[kept.sort]) state.proxySort = kept.sort;
  } catch (e) {}
  const gcProfilesWith = px => state.profiles.filter(p => p.proxy && p.proxy.enabled && GCProxy.key(p.proxy) === GCProxy.key(px));

  async function gcEditProxy(id) {
    const px = state.proxies.find(x => x.id === id);
    if (!px) return;
    const users = gcProfilesWith(px), groups = gcProxyGroups();
    for (let f = { label: px.label || '', group: px.group || '', type: String(px.type || 'SOCKS5').toUpperCase(), ip: px.ip, port: String(px.port), username: px.username || '', password: '', tlsOnly: !!px.tlsOnly, rotateUrl: '', forget: false, profiles: true }, wrong = ''; ;) {
      const text = (name, title, more) => `<label class="gc-ask-field">${title}<input type="text" name="${name}" class="input-field" autocomplete="off" spellcheck="false" value="${esc(f[name])}" ${more || ''}></label>`;
      const answer = await gcAsk({
        title: 'Edit the proxy', wide: true,
        body: `<div class="gc-ask-two">${text('label', 'Label (only for you)', 'maxlength="60" placeholder="for example Berlin, home connection"')}
            ${text('group', 'Group', 'maxlength="60" list="gc-px-groups" placeholder="none"')}<datalist id="gc-px-groups">${groups.map(([g]) => `<option value="${esc(g)}"></option>`).join('')}</datalist></div>
          <div class="gc-ask-two">${text('ip', 'Address')}<div class="gc-ask-pair">${text('port', 'Port', 'inputmode="numeric"')}
            <label class="gc-ask-field">Type<select name="type" class="select-field">${['SOCKS5', 'SOCKS4', 'HTTP', 'HTTPS'].map(t => `<option ${f.type === t ? 'selected' : ''}>${t}</option>`).join('')}</select></label></div></div>
          <div class="gc-ask-two">${text('username', 'User name')}
            <label class="gc-ask-field">Password<input type="password" name="password" class="input-field" autocomplete="new-password" value="${esc(f.password)}" placeholder="${px.password ? 'Saved, not shown' : 'none'}"></label></div>
          <label class="gc-ask-check" data-only-https ${f.type === 'HTTPS' ? '' : 'hidden'}><input type="checkbox" name="tlsOnly" ${f.tlsOnly ? 'checked' : ''}> <span><strong>Encrypted only</strong><br>Many proxies that are sold as HTTPS are plain HTTP ones, and your login then travels unencrypted. With this GhostCore uses the proxy encrypted or not at all.</span></label>
          ${text('rotateUrl', 'Link for a new address (optional)', `placeholder="${px.rotateUrl ? 'Saved, not shown' : 'https://… from your seller, usually for mobile proxies'}"`)}
          ${px.rotateUrl ? `<label class="gc-ask-check"><input type="checkbox" name="forget" ${f.forget ? 'checked' : ''}> <span>Forget the saved link</span></label>` : ''}
          ${users.length ? `<label class="gc-ask-check"><input type="checkbox" name="profiles" ${f.profiles ? 'checked' : ''}> <span>Change address, type and login in the ${users.length === 1 ? 'profile that uses' : `${users.length} profiles that use`} it too: ${esc(users.slice(0, 4).map(p => p.name).join(', '))}${users.length > 4 ? ' …' : ''}</span></label>` : ''}
          ${wrong ? `<p class="gc-ask-error">${esc(wrong)}</p>` : ''}`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Save', kind: 'primary' }],
        ready: form => form.querySelector('[name=type]').addEventListener('change', e => { form.querySelector('[data-only-https]').hidden = e.target.value !== 'HTTPS'; })
      });
      if (!answer) return;
      f = answer.form;
      const host = f.ip.trim().replace(/^\[|\]$/g, ''), port = f.port.trim();
      if (!GCProxy.parse(`${f.type.toLowerCase()}://${host.includes(':') ? '[' + host + ']' : host}:${port}`)) { wrong = 'This is not a usable address and port (1 to 65535).'; continue; }
      const same = groups.find(([g]) => g.toLowerCase() === f.group.trim().toLowerCase());
      const now = { ...px, label: f.label.trim(), group: same ? same[0] : f.group.trim(), type: f.type, ip: host, port: String(Number(port)), username: f.username.trim(), tlsOnly: f.type === 'HTTPS' && f.tlsOnly,
        password: f.password || (f.username.trim() ? px.password || '' : ''), rotateUrl: f.forget ? '' : f.rotateUrl.trim() || px.rotateUrl || '' };
      const other = ['type', 'ip', 'port', 'username', 'password'].some(k => String(now[k] || '') !== String(px[k] || '')) || now.tlsOnly !== !!px.tlsOnly;
      if (GCProxy.key(now) !== GCProxy.key(px)) ['location', 'country', 'countryCode', 'city', 'timezone', 'exitIp', 'network', 'networkKind', 'latency'].forEach(k => { delete now[k]; });        // (what was found out was about another proxy)
      try {
        const data = await gcApi('/api/proxies/update', { upsert: [now] });
        state.proxies = data.proxies;
        state.revision = Math.max(state.revision, data.revision || 0);
      } catch (e) { if (e.status !== 400) { gcToast('Not saved: ' + e.message, 'bad'); return; } wrong = e.message; continue; }
      const stored = state.proxies.find(x => x.id === id) || now;
      if (other && users.length && f.profiles && await gcSaveProfiles(users.map(p => ({ ...copyOf(p), proxy: gcProxyFrom(stored, gcProxyChoicesToKeep(p.proxy)) })))) return;
      renderPage();
      gcToast(`Saved.${other && users.length && f.profiles ? ` ${many(users.length, 'profile')} changed as well${users.some(gcIsRunning) ? '; an open browser keeps the old proxy until it is started again' : ''}.` : ''}`);
      if (other) gcTestProxy(stored);
      return;
    }
  }

  // The seller's link gives the proxy another address.  This takes some seconds, a minute at most.
  async function gcNewAddress(id) {
    const px = state.proxies.find(x => x.id === id);
    if (!px || state.rotating.includes(id)) return;
    state.rotating = state.rotating.concat(id);
    renderPage();
    const open = gcProfilesWith(px).filter(gcIsRunning).length, name = px.label || GCProxy.address(px);
    try {
      const r = await gcApi('/api/proxy/new-address', { id }), said = r.said ? ` The seller's page says: "${r.said}".` : '';
      if (r.changed) gcToast(`${name}: websites see ${r.after} now${r.location ? ` (${r.location})` : ''}, before it was ${r.before}.${open ? ` That goes for the ${many(open, 'open profile')} with this proxy too.` : ''}`);
      else if (r.changed === null) gcToast(`${name}: the link was opened. Lookups are switched off, so GhostCore cannot say which address it is now.${said}`, 'info');
      else gcToast(r.after ? (r.before ? `${name}: after a minute it still comes out at ${r.after}.${said} Many sellers allow a change only every few minutes.` : `${name}: websites see ${r.after}.${said}`)
        : `${name}: the link was opened, but the proxy has not come back yet.${said}`, 'warn');
    } catch (e) { gcToast(`${name}: ${e.message}`, 'bad'); }
    state.rotating = state.rotating.filter(x => x !== id);
    await fetchProfiles();
  }

  // Another proxy for a profile whose own does not work: the same country first.  Nothing changes before the person has chosen one.
  const gcPoolOf = p => (p.proxy && p.proxy.enabled ? state.proxies.find(px => GCProxy.key(px) === GCProxy.key(p.proxy)) || state.proxies.find(px => GCProxy.address(px) === GCProxy.address(p.proxy)) : null);
  function gcProxyIsDown(p) {
    if (!p.proxy || !p.proxy.enabled) return false;
    const px = gcPoolOf(p), h = px && state.proxyHealthMap[px.id];
    return state.proxyTrouble.includes(p.id) || !!(h && !h.online);
  }
  async function gcOtherProxy(id) {
    const p = state.profiles.find(x => x.id === id);
    if (!p) return;
    const land = p.proxy.countryCode || '', used = new Set(state.profiles.filter(x => x.id !== id && x.proxy && x.proxy.enabled).map(x => GCProxy.key(x.proxy)));
    const works = state.proxies.filter(px => { const h = state.proxyHealthMap[px.id]; return GCProxy.key(px) !== GCProxy.key(p.proxy) && (h ? h.online : px.latency > 0); });
    if (!works.length) { gcToast('No other saved proxy has passed a test. Test them on the Proxies page, or add new ones there.', 'info'); return; }
    const rank = px => (land && px.countryCode === land ? 0 : 2) + (used.has(GCProxy.key(px)) ? 1 : 0), list = works.slice().sort((a, b) => rank(a) - rank(b) || gcSpeedOf(a) - gcSpeedOf(b)).slice(0, 12);
    const home = list.some(px => land && px.countryCode === land), where = p.proxy.country || p.proxy.location || land;
    const answer = await gcAsk({
      title: `Another proxy for "${p.name}"`, wide: true,
      body: `<p>${land ? (home ? `This profile comes out in ${esc(where)}. These proxies work; the ones in the same country stand first.` : `None of your working proxies is in ${esc(where)}, where this profile comes out until now. With one from another country, websites see an account that moves.`) : 'These proxies work.'}</p>
        <div class="gc-ask-list">${list.map((px, i) => `<label class="gc-ask-check"><input type="radio" name="proxy" value="${esc(px.id)}" ${i ? '' : 'checked'}> <span><strong>${esc(px.label || GCProxy.address(px))}</strong>${px.label ? ` ${esc(GCProxy.address(px))}` : ''}<br>${esc([px.location || 'place unknown', gcSpeedOf(px) < 1e8 ? gcSpeedOf(px) + ' ms' : '', gcWhose(px), used.has(GCProxy.key(px)) ? 'used by another profile' : ''].filter(Boolean).join(', '))}</span></label>`).join('')}</div>
        <p class="gc-ask-hint">Websites see another address from the next start on.${gcIsRunning(p) ? ' Its browser is open: it is closed and started again for this.' : ''}</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Use this one', kind: 'primary' }]
    });
    const px = answer && state.proxies.find(x => x.id === answer.form.proxy);
    if (!px) return;
    const open = gcIsRunning(p);
    if (await gcSaveProfiles([{ ...copyOf(p), proxy: gcProxyFrom(px, gcProxyChoicesToKeep(p.proxy)) }])) return;
    delete state.launchErrors[id];
    if (open) { await stopRealChrome(id); await launchRealChrome(id); }
    gcToast(`"${p.name}" uses ${px.label || GCProxy.address(px)} now.`);
  }

  async function gcTestAllProxies() {
    if (!state.proxies.length) { gcToast('There are no proxies to test yet.', 'info'); return; }
    state.testingAll = true;
    renderPage();
    try {
      const data = await gcApi('/api/proxies/test-all', { proxies: state.proxies });
      const good = data.results.filter(r => r.status === 'online'), changed = good.filter(r => r.typeChanged).length;
      gcToast(`${many(data.results.length, 'proxy', 'proxies')} tested: ${good.length} working, ${data.results.length - good.length} not working.${changed ? ` The type of ${changed} was corrected.` : ''}`, good.length ? 'ok' : 'bad');
    } catch (e) {
      gcToast('The test did not run: ' + e.message, 'bad');
    }
    state.testingAll = false;
    await fetchProfiles();
  }

  // What the "Add proxies" box understood: one line per pasted proxy (the same parser the Add button uses).
  function gcPasteHints(text) {
    const lines = String(text || '').split('\n').map(l => l.trim()).filter(l => l && l[0] !== '#');
    let ok = 0;
    const shown = lines.slice(0, 6).map(line => {
      const parsed = GCProxy.parse(line);
      if (parsed) {
        ok++;
        return `<div class="gc-paste-hint"><span class="tag" style="color: var(--success);">${esc(parsed.type)}</span><span style="font-family: var(--font-mono); color: var(--text-main);">${esc(GCProxy.address(parsed))}</span><span style="color: var(--text-muted);">${parsed.username ? 'with login · ' : ''}${parsed.guessed ? 'type guessed from the port, a test finds out' : 'type from the address'}</span></div>`;
      }
      return `<div class="gc-paste-hint"><span class="tag" style="color: var(--warning);">Cannot read</span><span style="font-family: var(--font-mono); color: var(--text-main); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 320px;">${esc(line.slice(0, 60))}</span><span style="color: var(--text-muted);">Check this line or remove it</span></div>`;
    });
    lines.slice(6).forEach(line => { if (GCProxy.parse(line)) ok++; });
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

  // ---- Drawing -------------------------------------------------------------------------------------------------------
  // Two places that are drawn separately: the page, and the window that is open on top of it.
  function gcRoot(id) {
    if (!el(id)) el('app').innerHTML = '<div id="gc-page"></div><div id="gc-popup"></div>';
    return el(id);
  }

  // Replace what is in `root`, and keep what the person is doing there: focus, cursor, sideways scrolling, and fields marked data-keep.
  function gcDraw(root, html, bind) {
    const active = root.contains(document.activeElement) ? document.activeElement : null;
    const at = active && active.id && { id: active.id, from: typeof active.selectionStart === 'number' ? active.selectionStart : null, to: active.selectionEnd };
    const kept = Array.from(root.querySelectorAll('[data-keep]')).map(x => [x.id, x.value]);
    const scrolled = Array.from(root.querySelectorAll('.gc-table-wrap')).map(x => x.scrollLeft);
    root.innerHTML = html;
    kept.forEach(([id, value]) => { const x = el(id); if (x) x.value = value; });
    root.querySelectorAll('.gc-table-wrap').forEach((x, i) => { if (scrolled[i]) x.scrollLeft = scrolled[i]; });
    bind();
    const again = at && el(at.id);
    if (again) {
      again.focus({ preventScroll: true });
      if (at.from !== null && typeof again.setSelectionRange === 'function') { try { again.setSelectionRange(at.from, at.to); } catch (e) {} }
    }
  }

  function renderPage() {
    gcDraw(gcRoot('gc-page'), `
      <div class="gc-shell">
        ${renderSidebar()}
        <main class="gc-main">
          ${renderNewer()}
          ${renderNoBackup()}
          ${renderEngineNews()}
          ${renderHeader()}
          ${state.nav === 'profiles' ? renderProfileView() : ''}
          ${state.nav === 'proxies' ? renderProxyView() : ''}
          ${state.nav === 'settings' ? renderSettingsView() : ''}
        </main>
      </div>
      ${state.rowMenuId ? renderRowMenu() : ''}
    `, bindPage);
    gcBindMenuClosers();
    gcPositionRowMenu();
  }

  // News from the server: the page is redrawn, but not under the person's hands (an open drop-down list would close).
  let gcWaiting = 0;
  function gcRefreshPage() {
    const at = document.activeElement;
    clearTimeout(gcWaiting);
    if (at && at.tagName === 'SELECT' && gcRoot('gc-page').contains(at) && gcListIsOpen(at)) gcWaiting = setTimeout(gcRefreshPage, 300);
    else renderPage();
  }
  function gcListIsOpen(select) {
    try { return select.matches(':open'); } catch (e) { return true; }       // (an older browser cannot say: then as long as it has the focus)
  }

  function gcPopupOpen() {
    return !!(state.modalOpen || state.bulkModalOpen || state.templatesOpen || state.extensionsOpen || state.timetableOpen || state.cookieModalProfileId || state.showSandboxId || state.checkId || state.cliExportProfile || state.chromiumInstallerOpen);
  }
  function renderPopup() {
    const wasOpen = !!gcRoot('gc-popup').firstElementChild, before = document.activeElement;
    gcDraw(gcRoot('gc-popup'), `
      ${state.modalOpen ? gcSafeModal('profile editor', renderProfileModal, () => { state.modalOpen = false; state.editingProfile = null; }) : ''}
      ${state.bulkModalOpen ? gcSafeModal('bulk create', renderBulkCreateModal, () => { state.bulkModalOpen = false; }) : ''}
      ${state.templatesOpen ? gcSafeModal('templates', renderTemplates, () => { state.templatesOpen = false; }) : ''}
      ${state.extensionsOpen ? gcSafeModal('extensions', renderExtensions, () => { state.extensionsOpen = false; }) : ''}
      ${state.timetableOpen ? gcSafeModal('timetable', renderTimetable, () => { state.timetableOpen = false; }) : ''}
      ${state.cookieModalProfileId ? gcSafeModal('cookies', renderCookieModal, () => { state.cookieModalProfileId = null; }) : ''}
      ${state.showSandboxId ? gcSafeModal('summary', renderSummary, () => { state.showSandboxId = null; }) : ''}
      ${state.checkId ? gcSafeModal('check', renderCheck, () => { state.checkId = null; }) : ''}
      ${state.cliExportProfile ? gcSafeModal('CLI export', renderCliExportModal, () => { state.cliExportProfile = null; }) : ''}
      ${state.chromiumInstallerOpen ? gcSafeModal('browser installer', renderChromiumInstallerModal, () => { state.chromiumInstallerOpen = false; }) : ''}
    `, bindPopup);
    const shown = el('gc-popup').firstElementChild;
    if (shown) {
      const panel = shown.querySelector('.glass-panel') || shown;
      panel.setAttribute('role', 'dialog');
      panel.setAttribute('aria-modal', 'true');
      panel.setAttribute('aria-label', ((panel.querySelector('h3') || {}).textContent || 'GhostCore').trim());
      panel.tabIndex = -1;
      if (!wasOpen) { gcCameFrom = before && before.id; panel.focus({ preventScroll: true }); }
    } else if (wasOpen) {
      const back = gcCameFrom && el(gcCameFrom);        // back to the button that opened the window
      if (back) back.focus({ preventScroll: true });
    }
  }
  let gcCameFrom = null;
  function render() { renderPage(); renderPopup(); }
  window.__GHOSTCORE_RENDER__ = render;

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
            <button class="nav-btn ${state.nav === 'settings' ? 'active' : ''}" data-nav="settings" ${state.nav === 'settings' ? 'aria-current="page"' : ''}>
              <span class="nav-label">${gcIcon('gear')} Settings</span>
            </button>
            ${state.hasPassword ? `<button class="nav-btn" id="btn-lock-now" title="Asks for the password then. Open profiles run on."><span class="nav-label">${gcIcon('lock')} Lock now</span></button>` : ''}
          </nav>
        </div>

        <div class="gc-engine">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; gap: 8px;">
            <span style="color: var(--nav-muted); font-weight: 700;">Browser engine</span>
            <span class="badge ${state.chromeAvailable ? 'badge-active' : 'badge-stopped'}" style="font-size: 0.66rem;">${state.chromeAvailable ? 'Ready' : 'Not found'}</span>
          </div>
          <div style="color: var(--nav-muted); font-size: 0.72rem; word-break: break-all; line-height: 1.4;">${state.chromeAvailable ? `<strong style="color: var(--nav-text);">Chromium ${esc(window.detectedFullVersion || '')}</strong><br>` : ''}${esc(state.chromePath || 'Portable Chromium not found')}</div>
          ${!state.chromeAvailable ? `
            <button id="btn-install-chromium-sidebar" class="gc-nav-btn-engine" style="border: none; background: var(--fill); color: #fff;">Install browser engine</button>
          ` : `
            <button id="btn-install-chromium-sidebar" class="gc-nav-btn-engine" style="border: 1px solid #2a3f6b; background: transparent; color: var(--nav-text);">Switch version${state.engineNews && state.engineNews.newer ? ` <span class="gc-new-dot" title="Chromium ${esc(state.engineNews.newest.version)} is available">new</span>` : ''}</button>
          `}
        </div>
      </aside>
    `;
  }

  function renderHeader() {
    const onProfiles = state.nav === 'profiles';
    const [title, about] = {
      profiles: ['Profiles', 'Every profile opens as its own isolated browser, with its own fingerprint, proxy and session.'],
      proxies: ['Proxies', 'Add proxies, check that they work, then choose one for each profile.'],
      settings: ['Settings', 'For the whole program. Every change is stored at once.']
    }[state.nav];
    return `
      <header class="gc-page-head">
        <div>
          <h2>${title}</h2>
          <p>${about}</p>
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
                  <button class="gc-menu-item" id="btn-throw-away" role="menuitem" title="For one visit: it is erased when its browser is closed">Throw-away profile…</button>
                  <button class="gc-menu-item" id="btn-templates" role="menuitem" title="What new profiles have in common, typed once">Templates…</button>
                  <button class="gc-menu-item" id="btn-extensions" role="menuitem" title="Added once, for as many profiles as you like">Extensions…</button>
                  <button class="gc-menu-item" id="btn-timetable" role="menuitem" title="Open and close profiles by the clock">Timetable…</button>
                  ${gcOpenIds().length > 1 ? '<button class="gc-menu-item" id="btn-arrange" role="menuitem" title="Side by side, one behind the other, or into the taskbar">Arrange the open windows…</button>' : ''}
                  <div class="gc-menu-sep"></div>
                  <button class="gc-menu-item" id="btn-backup-profiles" role="menuitem" title="Save the settings of all profiles in one file">Back up all profiles…</button>
                  <button class="gc-menu-item" id="btn-restore-profiles-label" role="menuitem" title="Restore profiles from a JSON backup file">Restore from a backup file…</button>
                  <div class="gc-menu-sep"></div>
                  <button class="gc-menu-item" id="btn-move-in" role="menuitem" title="A file that was made with &quot;Take to another PC&quot;">Bring in a profile from another PC…</button>
                  <button class="gc-menu-item" id="btn-import-list" role="menuitem" title="CSV or Excel, also from AdsPower, GoLogin and others">Profiles from a list…</button>
                  <div class="gc-menu-sep"></div>
                  <button class="gc-menu-item" id="btn-bin" role="menuitem" title="Deleted profiles: bring them back, or erase them for good">Recycle bin${state.binned ? ` (${state.binned})` : ''}…</button>
                  <button class="gc-menu-item" id="btn-leftovers" role="menuitem" title="Cookies, logins and history of profiles that were deleted">Left-over browser data…</button>
                </div>
              ` : ''}
            </div>
            <input type="file" id="btn-restore-profiles-file" accept=".json" style="display: none;">
            <input type="file" id="btn-move-in-file" accept=".gcprofile" style="display: none;">
            <input type="file" id="btn-import-list-file" accept=".csv,.tsv,.txt,.xlsx,.json" style="display: none;">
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
  // The search rule: name, system, browser, tags, group, note, the WebRTC words, proxy address.
  function gcProfileMatches(p, q) {
    if (!q) return true;
    const rtc = ('webrtc ' + gcWebrtcInfo(p).label).toLowerCase();
    return (p.name || '').toLowerCase().includes(q) ||
           (p.os || '').toLowerCase().includes(q) ||
           (p.browser || '').toLowerCase().includes(q) ||
           (p.tags || []).some(t => String(t).toLowerCase().includes(q)) ||
           gcGroupOf(p).toLowerCase().includes(q) || String(p.notes || '').toLowerCase().includes(q) ||
           rtc.includes(q) ||
           !!(p.proxy && (p.proxy.ip || '').toLowerCase().includes(q));
  }

  // Status of one row: running (with its port), starting, stopped.
  function gcStatusHtml(p, isRunning, isStarting) {
    const failed = !isRunning && !isStarting && state.launchErrors[p.id];
    const port = (/^Port (\d+)$/.exec(state.activeRunningPids[p.id] || '') || [])[1];
    return isRunning ? `<span class="badge badge-active"${port ? ` title="Automation port for Puppeteer or Playwright: http://127.0.0.1:${esc(port)}"` : ''}><span class="pulse-dot"></span> Running</span>${port ? `<div class="gc-port">port ${esc(port)}</div>` : ''}`
      : isStarting ? '<span class="badge badge-starting"><span class="pulse-dot"></span> Starting…</span>'
      : state.encrypting.includes(p.id) && !failed ? '<span class="badge badge-starting"><span class="pulse-dot"></span> Encrypting…</span>'
      : failed ? `<span class="badge ${failed.ask ? 'badge-starting' : 'badge-failed'}">${failed.ask ? 'Waiting for you' : failed.erase ? 'Not erased yet' : failed.encrypt ? 'Not encrypted yet' : 'Not started'}</span>` : '<span class="badge badge-stopped">Stopped</span>';
  }
  // In words what is not right with this profile, on a line of its own under it: there is room for whole sentences.
  function gcNoteRow(p, isRunning, isStarting) {
    const failed = !isRunning && !isStarting && state.launchErrors[p.id];
    const notes = isRunning ? state.notes[p.id] || [] : failed ? [failed.text] : [];
    if (!notes.length) return '';
    return `<tr class="gc-note-row" data-notes-of="${esc(p.id)}"><td colspan="6">
      ${notes.map(n => `<div class="gc-row-note ${failed && !failed.ask ? 'bad' : ''}">${esc(n)}</div>`).join('')}
      ${gcProxyIsDown(p) ? `<button class="btn-secondary btn-other-proxy" data-id="${esc(p.id)}">Use another proxy…</button>` : ''}
      ${failed && failed.ask ? `<button class="btn-secondary btn-launch-anyway" data-id="${esc(p.id)}" data-accept="${esc((failed.accept || [failed.ask]).join(' '))}">Start anyway</button>` : ''}
    </td></tr>`;
  }

  // The line above the profiles of a group, when the list is sorted by group.  Its box selects them all.
  function gcGroupRow(group, shown, selected) {
    const list = shown.filter(p => gcGroupOf(p) === group), open = list.filter(gcIsRunning).length;
    return `<tr class="gc-group-row">
      <td style="text-align: center; padding-left: 12px; padding-right: 12px;"><input type="checkbox" class="group-checkbox" data-group="${esc(group)}" aria-label="Select all profiles ${group ? `of the group ${esc(group)}` : 'without a group'}" ${list.every(p => selected.has(p.id)) ? 'checked' : ''}></td>
      <td colspan="5">${group ? `<strong translate="no">${esc(group)}</strong>` : '<strong>Without a group</strong>'} <span>${many(list.length, 'profile')}${open ? `, ${open} open` : ''}</span></td>
    </tr>`;
  }

  function renderProfileView() {
    const filtered = gcShownProfiles(), groups = gcGroups(), shownGroup = gcShownGroup(), byGroup = state.listSort === 'group' && groups.length > 0;
    const listGroup = shownGroup ? state.listGroup : state.listGroup === 'none' && groups.length ? 'none' : 'all';

    const selectedSet = new Set(state.selectedProfileIds || []);
    const selCount = selectedSet.size;
    const allFilteredSelected = filtered.length > 0 && filtered.every(p => selectedSet.has(p.id));

    return `
      <div style="display: flex; flex-direction: column; gap: 16px;">
        <div class="glass-panel" style="padding: 12px 16px; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;">
          <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
            <input type="text" id="search-input" placeholder="Search by name, group, note, tag or proxy" aria-label="Search profiles" class="input-field" style="width: 340px; max-width: 100%; height: 40px;" value="${esc(state.searchQuery)}">
            ${groups.length ? `
              <select id="list-group" class="select-field gc-list-select" aria-label="Show a group">
                <option value="all" ${listGroup === 'all' ? 'selected' : ''}>All groups</option>
                ${groups.map(([g, n]) => `<option value="${esc('g:' + g)}" translate="no" ${listGroup === 'g:' + g ? 'selected' : ''}>${esc(g)} (${n})</option>`).join('')}
                <option value="none" ${listGroup === 'none' ? 'selected' : ''}>Without a group (${state.profiles.filter(p => !gcGroupOf(p)).length})</option>
              </select>` : ''}
            <select id="list-sort" class="select-field gc-list-select" aria-label="Order of the list">
              ${Object.entries(GC_SORTS).map(([k, text]) => `<option value="${k}" ${state.listSort === k ? 'selected' : ''}>${text}</option>`).join('')}
            </select>
          </div>
          <span style="font-size: 0.85rem; color: var(--text-muted);">${filtered.length === state.profiles.length ? `${state.profiles.length} profile${state.profiles.length === 1 ? '' : 's'}` : `${filtered.length} of ${state.profiles.length} profiles`}</span>
        </div>

        ${selCount > 0 ? `
          <div class="gc-bulkbar" role="region" aria-label="Actions for the selected profiles">
            <strong>${selCount} selected</strong>
            <button id="bulk-run-btn" class="btn-primary">${gcIcon('play', 14)} Run</button>
            <button id="bulk-stop-btn" class="btn-secondary">${gcIcon('stop', 14)} Stop</button>
            <button id="bulk-proxy-btn" class="btn-secondary">Assign proxy…</button>
            <button id="bulk-group-btn" class="btn-secondary">Group…</button>
            <button id="bulk-extensions-btn" class="btn-secondary">Extensions…</button>
            <button id="bulk-clone-btn" class="btn-secondary">Clone</button>
            <button id="bulk-fingerprint-btn" class="btn-secondary" title="Make another machine out of each selected profile">New fingerprint…</button>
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
                    : state.searchQuery.trim() ? `No profile ${shownGroup ? `of the group "${esc(shownGroup)}" ` : listGroup === 'none' ? 'without a group ' : ''}matches your search.` : 'Every profile is in a group.'}</td></tr>
                ` : filtered.map((p, at) => {
                  const isRunning = gcIsRunning(p);
                  const isStarting = !isRunning && state.launching.includes(p.id);
                  const isChecked = selectedSet.has(p.id), noteRow = gcNoteRow(p, isRunning, isStarting);
                  return `${byGroup && (!at || gcGroupOf(p) !== gcGroupOf(filtered[at - 1])) ? gcGroupRow(gcGroupOf(p), filtered, selectedSet) : ''}
                    <tr class="${isChecked ? 'is-selected' : ''} ${noteRow ? 'has-notes' : ''}">
                      <td style="text-align: center; padding-left: 12px; padding-right: 12px;">
                        <input type="checkbox" class="profile-checkbox" data-id="${esc(p.id)}" aria-label="Select ${esc(p.name)}" ${isChecked ? 'checked' : ''} style="cursor: pointer; width: 18px; height: 18px; accent-color: var(--primary);">
                      </td>
                      <td class="gc-col-name">
                        <div translate="no" style="font-weight: 700; font-size: 0.95rem; color: var(--text-strong);">${esc(p.name)}</div>
                        <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-top: 4px;">
                          <span class="gc-idchip" title="Profile ID: click to select it, then copy">${esc(p.id)}</span>
                          ${gcGroupOf(p) && !byGroup ? `<button class="gc-chip gc-chip-group btn-show-group" data-group="${esc(gcGroupOf(p))}" title="Show this group alone">${gcIcon('folder', 12)}<span translate="no">${esc(gcGroupOf(p))}</span></button>` : ''}
                          ${gcSaverWords(p.saver) ? `<span class="gc-chip" title="This profile leaves these out to save paid traffic. Change it in Edit.">Without ${esc(gcSaverWords(p.saver))}</span>` : ''}
                          ${p.locked === true ? '<span class="gc-chip gc-chip-lock" title="This profile has a password. What it stored is encrypted while it is closed.">🔒 Password</span>' : ''}
                          ${p.throwAway === true ? `<span class="gc-chip gc-chip-once" title="Erased with everything in it when its browser is closed. To keep it: ⋯, Keep this profile.">Throw-away</span>` : ''}
                          ${gcRowTags(p).map(t => `<span class="gc-chip" translate="no">#${esc(t)}</span>`).join('')}
                          ${(() => { const rtc = gcWebrtcInfo(p); return `<span class="gc-chip gc-chip-rtc" data-webrtc="${esc(rtc.mode)}" title="${esc(rtc.title)}">WebRTC · ${esc(rtc.label)}</span>`; })()}
                        </div>
                        ${p.notes ? `<button class="gc-memo btn-memo-prof" translate="no" data-id="${esc(p.id)}" title="${esc(p.notes)}">${gcIcon('note', 13)}<span>${esc(p.notes)}</span></button>` : ''}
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
                              <div title="Location: ${esc(geo.text)}" style="display: flex; align-items: center; gap: 6px; font-size: 0.76rem; color: var(--text-strong); background: var(--primary-soft); border: 1px solid rgba(var(--blue), 0.22); padding: 3px 8px; border-radius: 8px; width: fit-content; max-width: 100%;">
                                <span style="font-size: 1rem;">${esc(geo.flag)}</span>
                                <strong style="color: var(--primary); font-family: var(--font-mono);">${esc(p.proxy.ip)}:${esc(p.proxy.port)}</strong>
                                <span style="color: var(--text-muted); max-width: 130px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${esc(geo.text)}</span>
                              </div>
                              ${gcTrafficSpan('profiles', p.id)}
                            `;
                          })() : ''}
                        </div>
                      </td>
                      <td>
                        ${gcStatusHtml(p, isRunning, isStarting)}
                        ${isRunning ? `<div><button class="gc-link gc-link-small btn-show-window" data-id="${esc(p.id)}" title="Lay its window over the others">Show window</button></div>` : isStarting ? '' : gcUsedSpan(p.id)}
                      </td>
                      <td style="text-align: right;">
                        <div style="display: flex; justify-content: flex-end; align-items: center; gap: 8px;">
                          ${isRunning ? `
                            <button class="btn-danger btn-stop-prof" data-id="${esc(p.id)}" ${p.throwAway === true ? 'title="Closes its browser and erases the profile"' : ''} style="min-width: 92px;">${gcIcon('stop', 14)} Stop</button>
                          ` : isStarting ? `
                            <button class="btn-secondary" disabled style="min-width: 92px;">Starting…</button>
                          ` : `
                            <button class="btn-primary btn-launch-prof" data-id="${esc(p.id)}" style="min-width: 92px;">${gcIcon('play', 14)} Launch</button>
                          `}
                          <button class="btn-secondary btn-edit-prof" data-id="${esc(p.id)}">Edit</button>
                          <button class="btn-secondary gc-icon-btn btn-row-menu" id="btn-row-menu-${esc(p.id)}" data-menu-toggle="row" data-id="${esc(p.id)}" aria-haspopup="menu" aria-expanded="${state.rowMenuId === p.id ? 'true' : 'false'}" aria-label="More actions for ${esc(p.name)}" title="More actions">${gcIcon('dots')}</button>
                        </div>
                      </td>
                    </tr>${noteRow}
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
    const groups = gcProxyGroups(), group = gcShownProxyGroup();
    const filteredProxies = gcSortProxies(state.proxies).filter(px => {
      if (group && (group === 'none' ? px.group : px.group !== group.slice(2))) return false;
      if (q) {
        const match = (px.ip || '').toLowerCase().includes(q) ||
                      `${px.label || ''} ${px.group || ''}`.toLowerCase().includes(q) ||
                      String(px.port || '').includes(q) ||
                      (px.location || '').toLowerCase().includes(q) ||
                      (px.username || '').toLowerCase().includes(q) ||
                      (px.exitIp || '').toLowerCase().includes(q) ||
                      `${(gcNetwork(px) || [''])[0]} ${px.network || ''}`.toLowerCase().includes(q) ||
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
            <button id="btn-test-all-proxies-concurrent" class="btn-primary" ${state.testingAll ? 'disabled' : ''} title="Logs in to every proxy, opens a website through it and looks up where it comes out">${state.testingAll ? 'Testing…' : 'Test all proxies'}</button>
            <span style="font-size: 0.85rem; color: var(--text-muted);"><strong style="color: var(--text-strong);">${totalProxies}</strong> total · <strong style="color: var(--success);">${onlineCount}</strong> working · <strong style="color: ${offlineCount ? 'var(--danger)' : 'var(--text-muted)'};">${offlineCount}</strong> not working</span>
          </div>
          <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
            <label class="btn-secondary" for="btn-import-txt-file" style="cursor: pointer;">Import .txt file</label>
            <input type="file" id="btn-import-txt-file" accept=".txt" style="display: none;">
            <div class="gc-menu-wrap">
              <button class="btn-secondary" id="btn-export-menu" data-menu-toggle="export" aria-haspopup="menu" aria-expanded="${state.exportMenuOpen ? 'true' : 'false'}">Export ${gcIcon('chev', 14)}</button>
              ${state.exportMenuOpen ? `
                <div class="gc-menu" role="menu">
                  <button class="gc-menu-item" id="btn-export-txt-file" role="menuitem">Export all proxies (.txt)…</button>
                  <button class="gc-menu-item" id="btn-export-working-proxies" role="menuitem">Export working proxies only (.txt)…</button>
                </div>
              ` : ''}
            </div>
            <div class="gc-menu-wrap">
              <button class="btn-secondary" id="btn-clean-menu" data-menu-toggle="clean" aria-haspopup="menu" aria-expanded="${state.cleanMenuOpen ? 'true' : 'false'}">Clean up ${gcIcon('chev', 14)}</button>
              ${state.cleanMenuOpen ? `
                <div class="gc-menu" role="menu">
                  <button class="gc-menu-item" id="btn-purge-dead-proxies" role="menuitem" title="Removes proxies that failed the latency test">Remove proxies that do not work…</button>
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
            <span style="font-size: 0.8rem; color: var(--text-muted);">One per line. Formats: <code>ip:port</code>, <code>ip:port:user:pass</code>, <code>user:pass@ip:port</code>, <code>socks5://…</code>. Types: SOCKS5, SOCKS4, HTTP, HTTPS</span>
          </div>
          <textarea id="proxy-paste-area" rows="4" class="input-field" aria-label="Paste proxies, one per line" style="font-family: var(--font-mono); font-size: 0.84rem;" placeholder="203.0.113.10:8080:myuser:mypass&#10;socks5://myuser:mypass@gate.example.com:1080&#10;198.51.100.7:1080">${esc(state.proxyPasteText || '')}</textarea>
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
                <select data-keep id="px-col-type" class="select-field" style="height: 40px;">
                  ${['SOCKS5', 'SOCKS4', 'HTTP', 'HTTPS'].map(t => `<option value="${t}">${t}</option>`).join('')}
                </select>
              </div>
              <div>
                <label for="px-col-ip" style="font-size: 0.76rem; color: var(--text-muted); display: block; margin-bottom: 4px;">IP address or host</label>
                <input type="text" data-keep id="px-col-ip" class="input-field" placeholder="203.0.113.10" style="height: 40px;">
              </div>
              <div>
                <label for="px-col-port" style="font-size: 0.76rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Port</label>
                <input type="text" data-keep id="px-col-port" class="input-field" placeholder="8080" style="height: 40px;">
              </div>
              <div>
                <label for="px-col-user" style="font-size: 0.76rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Username (optional)</label>
                <input type="text" data-keep id="px-col-user" class="input-field" placeholder="Username" style="height: 40px;">
              </div>
              <div>
                <label for="px-col-pass" style="font-size: 0.76rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Password (optional)</label>
                <input type="password" data-keep id="px-col-pass" class="input-field" placeholder="Password" autocomplete="off" style="height: 40px;">
              </div>
              <div>
                <button id="btn-save-col-proxy" class="btn-primary" style="height: 40px;">Save proxy</button>
              </div>
            </div>
          </details>
        </div>

        <div class="glass-panel" style="padding: 12px 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;">
          <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
            <input type="text" id="proxy-search-input" value="${esc(state.proxySearchQuery || '')}" placeholder="Search by label, IP, country, network or user" aria-label="Search proxies" class="input-field" style="width: 300px; max-width: 100%; height: 40px;">
            <select id="proxy-sort" class="select-field" aria-label="Order of the proxies" style="height: 40px; width: auto;">
              ${Object.keys(GC_PROXY_SORTS).map(k => `<option value="${k}" ${state.proxySort === k ? 'selected' : ''}>${GC_PROXY_SORTS[k]}</option>`).join('')}
            </select>
            ${groups.length ? `<select id="proxy-group" class="select-field" aria-label="Show one group of proxies" style="height: 40px; width: auto; max-width: 220px;">
              <option value="">All groups</option>${groups.map(([g, n]) => `<option value="g:${esc(g)}" translate="no" ${group === 'g:' + g ? 'selected' : ''}>${esc(g)} (${n})</option>`).join('')}
              <option value="none" ${group === 'none' ? 'selected' : ''}>Without a group</option></select>` : ''}
            <div class="gc-seg" role="group" aria-label="Show proxies by status">
              ${segStatus('all', `All (${totalProxies})`)}
              ${segStatus('online', `Working (${onlineCount})`)}
              ${segStatus('offline', `Not working (${offlineCount})`)}
            </div>
            <div class="gc-seg" role="group" aria-label="Show proxies by protocol">
              ${segProto('all', 'All types')}
              ${segProto('socks5', `SOCKS (${socksCount})`)}
              ${segProto('http', `HTTP (${httpCount})`)}
            </div>
          </div>
          <span style="font-size: 0.82rem; color: var(--text-muted);">Showing <strong style="color: var(--text-strong);">${filteredProxies.length}</strong> of ${totalProxies}</span>
        </div>

        <div class="glass-panel" style="overflow: hidden;">
          <div class="gc-table-wrap">
            <table class="gc-table" style="min-width: 860px;">
              <thead>
                <tr>
                  <th>Type and address</th>
                  <th>Port</th>
                  <th>Login</th>
                  <th>Location and speed</th>
                  <th>Traffic</th>
                  <th style="text-align: right;">Actions</th>
                </tr>
              </thead>
              <tbody>
                ${filteredProxies.length === 0 ? `
                  <tr><td colspan="6" class="gc-empty">${totalProxies === 0 ? 'No proxies yet. Paste them in the box above or import a .txt file.' : 'No proxy matches your search or filter.'}</td></tr>
                ` : filteredProxies.map(px => {
                  const testing = state.testingAll || state.testingProxies.includes(px.id);
                  const h = state.proxyHealthMap[px.id];
                  let latencyBadge = `<span style="font-size: 0.78rem; color: var(--text-muted); font-weight: 600;">Not tested yet</span>`, trouble = '';
                  if (h !== undefined) {
                    if (h.online) {
                      const ms = h.latency || px.latency || 50;
                      const col = ms < 250 ? 'var(--success)' : 'var(--warning)';
                      latencyBadge = `<span style="color: ${col}; font-size: 0.78rem; font-weight: 700;">${esc(ms)} ms · working</span>`;
                    } else {
                      latencyBadge = `<span style="color: var(--danger); font-size: 0.78rem; font-weight: 700;">Not working</span>`;
                      trouble = h.error ? `<div class="gc-row-note bad" title="${esc(h.error)}">${esc(h.error)}</div>` : '';
                    }
                  } else if (px.latency && px.latency > 0) {
                    latencyBadge = `<span style="color: var(--success); font-size: 0.78rem; font-weight: 700;">${esc(px.latency)} ms</span>`;
                  }

                  return `
                    <tr>
                      <td>
                        <div style="display: flex; align-items: center; gap: 6px 10px; flex-wrap: wrap;">
                          <button class="btn-toggle-px-protocol" data-id="${esc(px.id)}" title="Click to switch type: SOCKS5 or HTTP (a test finds the right one by itself)" style="cursor: pointer; white-space: nowrap; font-family: inherit; font-size: 0.74rem; font-weight: 800; min-height: 28px; padding: 0 10px; border-radius: 8px; border: 1px solid var(--border-strong); background: ${(px.type || '').toUpperCase().includes('HTTP') ? 'rgba(var(--amber), 0.08)' : 'var(--primary-soft)'}; color: ${(px.type || '').toUpperCase().includes('HTTP') ? 'var(--warning)' : 'var(--primary)'};">
                            ${esc(px.type || 'SOCKS5')} ⇄
                          </button>
                          <strong style="font-family: var(--font-mono); color: var(--text-strong); font-size: 0.9rem;">${esc(px.ip)}</strong>
                          ${px.tlsOnly ? '<span class="gc-chip" style="white-space: nowrap;" title="GhostCore talks to this proxy encrypted or not at all">Encrypted only</span>' : ''}
                        </div>
                        ${px.label || px.group ? `<div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-top: 5px;">${px.label ? `<strong class="gc-px-label" translate="no">${esc(px.label)}</strong>` : ''}${px.group
                          ? `<button class="gc-chip gc-chip-group btn-show-px-group" data-group="${esc(px.group)}" title="Show this group alone">${gcIcon('folder', 12)}<span translate="no">${esc(px.group)}</span></button>` : ''}</div>` : ''}
                      </td>
                      <td><span style="font-family: var(--font-mono); color: var(--text-muted); font-size: 0.88rem;">${esc(px.port)}</span></td>
                      <td><span style="font-size: 0.84rem; color: ${px.username ? 'var(--text-strong)' : 'var(--text-dim)'};">${px.username ? esc(px.username) : 'None'}</span></td>
                      <td>
                        <div style="font-size: 0.84rem; color: var(--text-strong);">${esc(px.location || 'Place not looked up yet')}${px.exitIp ? ` <span style="color: var(--text-muted); font-family: var(--font-mono); font-size: 0.76rem;" title="The address websites see">→ ${esc(px.exitIp)}</span>` : ''}</div>
                        <div style="margin-top: 2px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">${latencyBadge}${gcNetworkChip(px)}</div>
                        ${trouble}
                      </td>
                      <td>
                        ${gcTrafficSpan('proxies', px.id)}
                        <div class="gc-traffic-total">
                          <span data-traffic-total="proxies" data-of="${esc(px.id)}">${(t => t && gcSum(t.total) ? esc(`${gcSize(gcSum(t.total))} since ${gcDay(t.since)}`) : '')(gcTraffic('proxies', px.id))}</span>
                          ${gcTraffic('proxies', px.id) ? `<button class="gc-link btn-reset-traffic" data-id="${esc(px.id)}" title="Count from zero again, for example when a new month of your plan begins">Reset</button>` : ''}
                        </div>
                      </td>
                      <td style="text-align: right;">
                        <div style="display: flex; gap: 8px; justify-content: flex-end;">
                          ${px.rotateUrl ? `<button class="btn-secondary btn-rotate-px" data-id="${esc(px.id)}" ${state.rotating.includes(px.id) ? 'disabled' : ''} title="Opens the link your seller gave you for this">${state.rotating.includes(px.id) ? 'Waiting…' : 'New address'}</button>` : ''}
                          <button class="btn-secondary btn-test-px-row" data-id="${esc(px.id)}" ${testing ? 'disabled' : ''}>${testing ? 'Testing…' : 'Test'}</button>
                          <button class="btn-secondary btn-edit-px" data-id="${esc(px.id)}">Edit</button>
                          <button class="btn-danger btn-del-px-row" data-id="${esc(px.id)}">Delete</button>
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


  // ---- Settings page -------------------------------------------------------------------------------------------------
  // [name, title, what it does].  The switches themselves live in app_settings.py.
  const GC_SETTINGS = [
    ['Browser engine', [
      ['engineCheck', 'Tell me when there is a newer browser engine', 'Looks at the list of releases on GitHub twice a day at most, and only while this page is open. Nothing about you or your profiles is sent.']
    ]],
    ['Address of a profile', [
      ['warnExitChange', 'Tell me when a profile comes out somewhere else than last time', 'Another country, or another address of a proxy that used to keep one. Only for profiles with a proxy. With a rotating proxy it is said once and not at every start.'],
      ['askCountryChange', 'Do not open the browser in another country before I say yes', 'The start waits, and the profile shows a "Start anyway" button. Helps when an account must never be seen in a second country by accident.'],
      ['warnSharedExit', 'Tell me when two profiles come out at the same address', 'Websites can connect profiles that share an address. Switch this off when you share a proxy on purpose.']
    ]],
    ['Random profiles', [
      ['strictGpu', 'Use only graphics cards that are related to the one in this PC', 'A profile gives the card another name. What it can do and every picture it draws stay those of the real card. Cards of one family are alike in that, and only their speed differs. Switched off, a random profile can have any card that fits this PC, also one of another maker. Few websites look that closely, but one that does can notice.']
    ]]
  ];
  const gcStrict = () => !state.settings || state.settings.strictGpu !== false;
  const gcRandomHardware = category => gcR().randomHardware(gcR().rng, gcHost(), category || null, gcStrict());
  // Which family this PC's card belongs to, and how much there is to choose from
  function gcFamilyText() {
    const R = gcR(), host = gcRawHost(), family = R.hostFamily(host), name = R.familyName(family);
    if (!family[0]) return 'The graphics card of this PC is not known yet, so every card is used.';
    const [list, ring] = R.relatedPresets(host), cards = many(new Set(list.map(p => p.gpu)).size, 'card'), machines = many(list.length, 'machine');
    return `Your card belongs to ${name}. ` + (ring === 'same' ? `${machines} with ${cards} of this family fit this PC.`
      : `GhostCore knows too few machines of this family that fit this PC, so ${ring === 'maker' ? `other cards of ${R.data.makerNames[family[0]]} are used too` : 'every card is used'}: ${machines} with ${cards}.`);
  }
  async function gcLoadSettings() {
    try { [state.settings, state.killSwitch, state.autoBackup, state.scripts] = [(await gcApi('/api/settings')).settings, await gcApi('/api/system/kill-switch'), await gcApi('/api/auto-backup'), (await gcApi('/api/scripts')).tokens]; }
    catch (e) { gcToast('The settings could not be loaded: ' + e.message, 'bad'); }
    renderPage();
    gcWatchKillSwitch();
  }

  // ---- Kill switch: a rule in the Windows Firewall (firewall.py).  Turning it on or off takes the person's yes to a question of Windows, so it has a button, not a tick box.
  function gcKillSwitchLook() {
    const k = state.killSwitch, t = k && k.tested, at = t ? new Date(t.at * 1000).toLocaleString() : '';
    if (!k) return { badge: 'badge-stopped', label: '…', text: '' };
    if (k.busy === 'asking') return { badge: 'badge-starting', label: 'Waiting for you', text: 'Windows is asking for your permission. If you do not see the question, look for a blinking symbol in the task bar.' };
    if (k.busy === 'testing') return { badge: 'badge-starting', label: 'Testing…', text: 'The browser tries to get out directly. That takes a few seconds.' };
    if (!k.available) return { badge: 'badge-stopped', label: 'Not available', text: k.why };
    if (!k.on && k.there) return { badge: 'badge-failed', label: 'Not right', text: 'A rule of GhostCore is in the Windows Firewall, but it is switched off there or does not cover everything. Turn it on again to put it right, or turn it off to take it away.' };
    if (!k.on) return k.wanted ? { badge: 'badge-failed', label: 'Missing', text: 'It is meant to be on, but the rule is not in the Windows Firewall any more. Profiles with a proxy ask you before they start. Turn it on again, or turn it off for good.' }
      : { badge: 'badge-stopped', label: 'Off', text: 'The browser itself takes care that everything goes through the proxy. Nothing outside the browser would stop it if that ever failed.' };
    if (k.offFor.length) return { badge: 'badge-failed', label: 'No effect', text: `The rule is there, but the Windows Firewall is switched off for ${k.offFor.join(' and ')} networks. Switch it on in Windows (Windows Security, Firewall and network protection).` };
    if (t && t.result === 'open') return { badge: 'badge-failed', label: 'No effect', text: `The rule is there, but Windows does not apply it: a direct connection got through (${at}). Another security program may manage the firewall of this PC.` };
    return { badge: 'badge-active', label: 'On', text: t && t.result === 'refused' ? `Windows refused a direct connection when it was tried (${at}).` : t && t.result === 'offline' ? 'The rule is in place. It could not be tried, because this PC has no network right now.' : 'The rule is in place. It was not tried yet.' };
  }
  function renderKillSwitch() {
    const k = state.killSwitch, look = gcKillSwitchLook(), can = k && k.available && !k.busy;
    return `
      <section class="glass-panel" id="gc-kill-switch">
        <h3>Kill switch <span class="badge ${look.badge}">${esc(look.label)}</span></h3>
        <p>A rule in the Windows Firewall that lets GhostCore's browser talk to this PC only. A profile with a proxy then reaches the internet through GhostCore and its proxy or not at all, and Windows itself sees to that. Profiles without a proxy keep working: they start from a copy of the browser that the rule does not cover.</p>
        ${look.text ? `<p id="gc-kill-switch-says">${esc(look.text)}</p>` : ''}
        ${k && k.error ? `<div class="gc-row-note bad" role="alert">${esc(k.error)}</div>` : ''}
        <div class="gc-settings-foot">
          ${k && (k.on || k.there || k.wanted) ? `<button class="btn-secondary" id="btn-kill-switch-off" ${can ? '' : 'disabled'}>Turn off…</button>` : ''}
          ${k && k.on ? `<button class="btn-secondary" id="btn-kill-switch-test" ${can ? '' : 'disabled'}>Test it now</button>` : `<button class="btn-primary" id="btn-kill-switch-on" ${can ? '' : 'disabled'}>Turn on…</button>`}
          <span>Windows asks for administrator rights each time it is turned on or off.</span>
        </div>
      </section>`;
  }
  async function gcAskKillSwitch(on) {
    const answer = await gcAsk({
      title: on ? 'Turn the kill switch on?' : 'Turn the kill switch off?',
      body: `<p>${on ? 'Windows will now ask whether <b>Network Command Shell</b> (netsh, from Microsoft Windows) may change your PC. Answer <b>Yes</b>: it adds one rule to the firewall, for the browser in the GhostCore folder and for no other program.'
        : 'Windows will now ask whether <b>Network Command Shell</b> (netsh, from Microsoft Windows) may change your PC. Answer <b>Yes</b>: it takes the rule of GhostCore out of the firewall again.'}</p>
        <p>If no question appears, look for a blinking symbol in the task bar.</p>`,
      buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: on ? 'Turn on' : 'Turn off', kind: 'primary' }]
    });
    if (answer) gcKillSwitchDo('/api/system/kill-switch', { on });
  }
  async function gcKillSwitchDo(path, body) {
    try { state.killSwitch = await gcApi(path, body); } catch (e) { gcToast(e.message, 'bad'); }
    renderPage();
    gcWatchKillSwitch();
  }
  let gcKillSwitchTimer = 0;
  function gcWatchKillSwitch() {                         // while Windows waits for the person, or a test runs
    clearTimeout(gcKillSwitchTimer);
    if (state.nav !== 'settings' || !state.killSwitch || !state.killSwitch.busy) return;
    gcKillSwitchTimer = setTimeout(async () => {
      try {
        const before = JSON.stringify(state.killSwitch);
        state.killSwitch = await gcApi('/api/system/kill-switch');
        if (JSON.stringify(state.killSwitch) !== before && state.nav === 'settings') renderPage();
      } catch (e) { /* the next look at the server says so */ }
      gcWatchKillSwitch();
    }, 800);
  }
  function renderSettingsView() {
    const s = state.settings, n = state.engineNews, exits = Object.keys((state.activity || {}).exits || {}).length;
    const look = !n ? '' : !n.allowed ? 'Switched off for this start of GhostCore (GHOSTCORE_ENGINE_CHECK=0).'
      : !n.lookedAt ? 'Not looked yet.' : `Last look: ${new Date(n.lookedAt * 1000).toLocaleString()}. ${n.from === 'built-in' ? 'GitHub could not be reached.' : n.newer ? `Chromium ${n.newest.version} is available, you have ${n.installed}.` : n.ours ? `You have ${n.installed}, the newest one.` : 'You use an installed browser, which updates itself.'}`;
    return `
      <div class="gc-settings">
        ${renderKillSwitch()}
        <section class="glass-panel" id="gc-lock-settings">
          <h3>Password and lock</h3>
          <p>${state.hasPassword ? 'The dashboard asks for its password when GhostCore was started, and when nobody has used it for a while. Open profiles run on.'
            : 'Everybody who sits at this PC can open GhostCore. With a password it asks first: when it was started, and when nobody has used the dashboard for a while. Open profiles run on.'}</p>
          ${state.hasPassword ? `<label class="gc-ask-field" style="max-width: 420px;">Lock it by itself<select id="set-lock-minutes" class="select-field" ${s ? '' : 'disabled'}>
            ${[[5, 'after 5 minutes without use'], [10, 'after 10 minutes'], [15, 'after 15 minutes'], [30, 'after 30 minutes'], [60, 'after an hour'], [0, 'never, only when GhostCore was started']].map(([n, words]) => `<option value="${n}" ${s && s.lockMinutes === n ? 'selected' : ''}>${words}</option>`).join('')}</select></label>` : ''}
          <div class="gc-settings-foot">${state.hasPassword ? '<button class="btn-secondary" id="btn-password-change">Change the password…</button><button class="btn-secondary" id="btn-password-remove">Remove it…</button>'
            : '<button class="btn-secondary" id="btn-password-set">Set a password…</button><span>Without one, nothing is asked.</span>'}</div>
        </section>
        ${renderAutoBackup()}
        ${GC_SETTINGS.map(([heading, rows]) => `
          <section class="glass-panel">
            <h3>${esc(heading)}</h3>
            ${rows.map(([name, title, about]) => `
              <label class="gc-switch">
                <input type="checkbox" id="set-${name}" data-setting="${name}" ${s && s[name] ? 'checked' : ''} ${s ? '' : 'disabled'}>
                <span><strong>${esc(title)}</strong><br>${esc(about)}</span>
              </label>`).join('')}
            ${heading === 'Browser engine' ? `<div class="gc-settings-foot"><button class="btn-secondary" id="btn-engine-look">Look now</button><span id="gc-engine-look">${esc(look)}</span></div>`
              : heading === 'Random profiles' ? `<div class="gc-settings-foot"><span id="gc-family">${esc(gcFamilyText())}</span></div>`
              : `<div class="gc-settings-foot"><button class="btn-secondary" id="btn-forget-exits" ${exits ? '' : 'disabled'}>Forget the addresses</button><span>${exits ? `The last address of ${many(exits, 'profile')} is stored on this PC (activity.json).` : 'No address is stored yet.'}</span></div>`}
          </section>`).join('')}
        ${renderScripts()}
        <section class="glass-panel" id="gc-look">
          <h3>Look, language and keys</h3>
          <label class="gc-ask-field" style="max-width: 420px;">Look<select id="set-look" class="select-field">${[['light', 'Light'], ['dark', 'Dark'], ['system', 'As Windows is set']].map(([v, words]) => `<option value="${v}" ${window.GC_LOOK.chosen() === v ? 'selected' : ''}>${words}</option>`).join('')}</select></label>
          <label class="gc-ask-field" style="max-width: 420px;">Language<select id="set-language" class="select-field">${[['en', 'English'], ['hi', 'हिन्दी (Hindi)']].map(([v, words]) => `<option value="${v}" ${window.GC_LANGUAGE.chosen() === v ? 'selected' : ''}>${words}</option>`).join('')}</select></label>
          <label class="gc-switch"><input type="checkbox" id="set-keys" ${gcKeysOn() ? 'checked' : ''}><span><strong>Keys for single letters</strong><br>N for a new profile, L launches the selected ones, and so on. <kbd>Ctrl+K</kbd>, which finds profiles and commands, works anyway.</span></label>
          <div class="gc-settings-foot"><button class="btn-secondary" id="btn-keys">Show all keys</button><span>These are remembered in this browser. In Hindi, some longer messages stay in English.</span></div>
        </section>
        <section class="glass-panel">
          <h3>Traffic</h3>
          <p>GhostCore counts what goes to and comes from each proxy, because many proxies are paid by the gigabyte. The numbers stand next to each profile and on the Proxies page. Your seller may count a few per cent more.</p>
          <div class="gc-settings-foot"><button class="btn-secondary" id="btn-reset-all-traffic">Set all counters to zero…</button><span id="gc-traffic-all">${esc(gcTrafficAll())}</span></div>
        </section>
        <section class="glass-panel">
          <h3>End GhostCore</h3>
          <p id="gc-where-it-runs">${esc(window.GC_ICON ? 'GhostCore runs without a window. Its icon is beside the clock, maybe behind the small arrow there: a click opens this page, a right-click shows the open profiles and Exit.'
            : 'GhostCore runs in a window of its own. It ends when that window is closed, or here.')} Closing this page ends nothing.</p>
          <div class="gc-settings-foot"><button class="btn-secondary" id="btn-exit">Exit GhostCore…</button><span>Profiles with a proxy load nothing new until it runs again.</span></div>
        </section>
        <section class="glass-panel">
          <h3>Help</h3>
          <p>Something does not work? A report tells whoever helps you which versions you have, what this PC is, how the last check of a profile went and what GhostCore last warned about. Proxy logins, addresses and the names of your profiles are left out.</p>
          <div class="gc-settings-foot"><button class="btn-secondary" id="btn-report">Copy a report…</button><span>You see the text first. Nothing is sent.</span></div>
        </section>
      </div>`;
  }
  function bindSettings() {
    gcClick('btn-kill-switch-on', () => gcAskKillSwitch(true));
    gcClick('btn-kill-switch-off', () => gcAskKillSwitch(false));
    gcClick('btn-kill-switch-test', () => gcKillSwitchDo('/api/system/kill-switch/test', {}));
    gcEach('[data-setting]', 'change', async box => {
      const name = box.dataset.setting, value = box.checked;
      try { state.settings = (await gcApi('/api/settings', { [name]: value })).settings; }
      catch (e) { box.checked = !value; gcToast('Not stored: ' + e.message, 'bad'); }
    });
    const look = el('set-look'), keys = el('set-keys');
    if (look) look.addEventListener('change', () => window.GC_LOOK.set(look.value));
    const language = el('set-language');
    if (language) language.addEventListener('change', () => {              // (the page loads once more: it is written anew in the other language)
      try { sessionStorage.setItem('ghostcore-page', 'settings'); } catch (e) { /* it opens with the profiles, then */ }
      if (!window.GC_LANGUAGE.set(language.value)) gcToast('This browser stores nothing for this page.', 'bad');
    });
    if (keys) keys.addEventListener('change', () => { try { localStorage.setItem('ghostcore-keys', keys.checked ? 'on' : 'off'); } catch (e) { gcToast('This browser stores nothing for this page.', 'bad'); } });
    gcClick('btn-keys', gcShowKeys);
    gcClick('btn-auto-backup-set', gcSetAutoBackup);
    gcClick('btn-script-add', gcAddScript);
    gcEach('.btn-script-remove', 'click', btn => gcRemoveScript(btn.dataset.id));
    gcClick('btn-auto-backup-now', () => gcAutoBackupDo('now'));
    gcClick('btn-auto-backup-off', () => gcAutoBackupDo('off'));
    ['set', 'change', 'remove'].forEach(what => gcClick('btn-password-' + what, () => gcSetDashboardPassword(what)));
    const minutes = el('set-lock-minutes');
    if (minutes) minutes.addEventListener('change', async () => {
      try { state.settings = (await gcApi('/api/settings', { lockMinutes: Number(minutes.value) })).settings; } catch (e) { gcToast('Not stored: ' + e.message, 'bad'); }
      renderPage();
    });
    gcClick('btn-engine-look', async () => {
      const btn = el('btn-engine-look'), text = el('gc-engine-look');
      btn.disabled = true;
      text.textContent = 'Asking GitHub...';
      try { state.engineNews = await gcApi('/api/system/engine-look', {}); state.engineLook = state.engineNews.lookedAt; } catch (e) { gcToast(e.message, 'bad'); }
      renderPage();
    });
    gcClick('btn-forget-exits', async () => {
      try { state.activity = await gcApi('/api/activity/reset', { exits: true }); renderPage(); gcToast('The addresses were forgotten.'); } catch (e) { gcToast(e.message, 'bad'); }
    });
    gcClick('btn-report', gcReport);
    gcClick('btn-exit', async () => {
      const open = Object.keys(state.activeRunningPids).length;
      const answer = await gcAsk({
        title: 'Exit GhostCore?', body: `<p>${open ? `${many(open, 'profile')} ${open === 1 ? 'is' : 'are'} open.` : 'No profile is open.'} Start GhostCore again with start.bat.</p>
          ${open ? '<label class="gc-ask-check"><input type="checkbox" name="close" checked> <span>Close the open browsers too, as with a click on the X. Without the tick they stay open, but load nothing new until GhostCore runs again.</span></label>' : ''}`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Exit', kind: 'primary' }]
      });
      if (!answer) return;
      try { await gcApi('/api/system/exit', { close: !!answer.form.close }); gcToast('GhostCore ends now.', 'info'); } catch (e) { gcToast(e.message, 'bad'); }
    });
    gcClick('btn-reset-all-traffic', () => gcResetTraffic({ all: true }, 'Set all traffic counters to zero?', '<p>The counters of every profile and every proxy start again. This cannot be undone.</p>'));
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
    const R = gcR(), D = R.data, host = gcHost(), related = D.gpus.filter(g => R.kinship(g, host) === 'same');
    const option = g => {
      const why = gcGpuProblem(g);
      const th = R.allowedThreads(g, host), rm = R.allowedRam(g, host);
      const rare = !why && ((th.length && Math.max.apply(null, th) < g.usualThreads) || (rm.length && Math.max.apply(null, rm) < g.usualRam));
      return `<option value="${esc(g.key)}" ${g.key === selectedKey ? 'selected' : ''} ${why && g.key !== selectedKey ? 'disabled' : ''}>${esc(g.name)}${why ? ' — ' + esc(why) : ''}${rare ? ' — uncommon pairing on this PC' : ''}</option>`;
    };
    const group = (label, list) => list.length ? `<optgroup label="${esc(label)}">${list.map(option).join('')}</optgroup>` : '';
    return group(`Related to this PC's card: ${R.familyName(R.hostFamily(host))}`, related)
      + R.kindOrder.map(kind => group(D.kindLabel[kind], D.gpus.filter(g => g.kind === kind && !related.includes(g)))).join('');
  }

  function gcPresetOptionsHtml() {
    const R = gcR(), D = R.data, host = gcHost();
    return D.categories.map(cat => `<optgroup label="${esc(cat)}">` + D.presets.filter(p => p.category === cat).map(p => {
      const why = R.presetFitProblems(p, host);
      return `<option value="${esc(p.id)}" ${why.length ? 'disabled' : ''}>${esc(why.length ? p.name : R.presetName(p, host))}${why.length ? ' — not possible on this PC: ' + esc(why[0]) : R.kinship(R.gpuByKey(p.gpu), host) === 'same' ? ' — related card' : ''}</option>`;
    }).join('') + '</optgroup>').join('');
  }
  function gcPresetLabel(word) {
    const R = gcR(), fits = R.fittingPresets(gcHost()), related = fits.filter(p => R.kinship(R.gpuByKey(p.gpu), gcHost()) === 'same').length;
    return `💻 Quick Hardware Preset (${R.data.presets.length} real machines, ${fits.length} ${word}${related ? `, ${related} of them with a card related to this PC's` : ''})`;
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
    if (!diffs.length) return `<span style="color: var(--success);">✓ With the current choices nothing here goes beyond this PC.</span>`;
    return `<span style="color: var(--warning);">⚠ With the current choices a website could catch:</span><ul style="margin: 4px 0 0 18px; padding: 0;">${diffs.map(d => `<li>${esc(d[1])}</li>`).join('')}</ul>`;
  }

  // The name of the card against the real one: the same family, another generation, another maker
  function gcKinshipHtml(gpu) {
    const R = gcR(), host = gcRawHost(), kin = gpu ? R.kinship(gpu, host) : '', name = R.familyName(R.hostFamily(host)), maker = R.data.makerNames[R.hostFamily(host)[0]];
    if (!kin) return '';
    if (kin === 'same') return `<br><span data-kin="same" style="color: var(--success);">✓ Related to the graphics card of this PC (${esc(name)}): what it can do and the pictures it draws are the same, only the speed differs.</span>`;
    return `<br><span data-kin="${kin}" style="color: var(--warning);">⚠ ${kin === 'maker' ? `Another generation than the graphics card of this PC (${esc(name)}).` : `Another maker than the graphics card of this PC, which is from ${esc(maker)} (${esc(name)}).`} Only the name changes. A website that knows the cards well can see that name and pictures do not belong together.</span>`;
  }

  function gcCoherenceHtml(prof) {
    const R = gcR(), host = gcRawHost();
    const g = R.gpuSpec(prof.hardware.webGlVendor, prof.hardware.webGlRenderer);
    const list = R.issues(prof, host).filter(i => i[0].indexOf('soft:beyond-') !== 0);
    const hard = list.filter(i => i[0].indexOf('soft:') !== 0), soft = list.filter(i => i[0].indexOf('soft:') === 0);
    const line = `${g ? g.name : 'unknown GPU'} · ${prof.hardware.cpuCores} threads · ${prof.hardware.memoryGb} GB (the browser reports ${R.deviceMemory(prof.hardware.memoryGb)} GB) · ${prof.resolution.width} × ${prof.resolution.height} · ${prof.os}`;
    if (hard.length) return `<span style="color: var(--danger);">✗ Not one believable machine: ${esc(hard.map(i => i[1]).join('; '))}</span>`;
    if (soft.length) return `<span style="color: var(--warning);">⚠ ${esc(line)} — ${esc(soft.map(i => i[1]).join('; '))}</span>${gcKinshipHtml(g)}`;
    return `<span style="color: var(--success);">✓ One consistent machine: ${esc(line)}</span>${gcKinshipHtml(g)}`;
  }

  // Canvas and sound: the profile's own noise (the rule), or this PC's own
  const gcNoise = p => ((p || {}).hardware || {}).canvasNoise !== 'Real';
  const gcNoiseSays = own => (own ? "this profile's own" : "this PC's own, without noise");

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
        canvasNoise: val('modal-canvas') === 'Real' ? 'Real' : 'Noise',
        ...(gcBeyondOn() ? { beyondPc: true } : {})
      }
    };
  }

  // a complete new profile around hardware made by GCRules (randomHardware / profileFromPreset)
  function gcNewProfile(hw, opts) {
    const o = opts || {};
    const prof = {
      id: o.id || gcNewId('prof'),
      name: o.name || hw.presetName || 'New Profile',
      tags: o.tags || ['Custom', 'Chrome'],
      status: 'stopped',
      os: hw.os,
      browser: gcBrowserLabel(),
      useragent: gcUserAgent(),
      resolution: hw.resolution,
      hardware: hw.hardware,
      proxy: o.proxy || gcDirect(),
      storage: { cookiesCount: 0 },
      ...(o.group ? { group: o.group } : {})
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
    const p = state.editingProfile;
    if (!p.resolution) p.resolution = dflt.resolution;
    if (!p.hardware) p.hardware = dflt.hardware;
    if (!p.proxy) p.proxy = gcDirect();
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
    const beyondInit = gcBeyondRender === true;

    return `
      <div style="position: fixed; inset: 0; z-index: 100; background: rgba(var(--shade), 0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 850px; max-height: 92vh; display: flex; flex-direction: column; overflow: hidden; border: 1px solid var(--border-highlight);">
          
          <!-- Header -->
          <div style="padding: 18px 24px; border-bottom: 1px solid var(--border-color); display: flex; justify-content: space-between; align-items: center; background: var(--surface);">
            <div style="display: flex; align-items: center; gap: 10px;">
              <img src="assets/logo_emblem.png" style="width: 24px; height: 24px; border-radius: 4px;" alt="GhostCore Emblem">
              <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--text-strong);">${p.isNew ? 'New profile' : `Edit profile: ${esc(p.name)}`}</h3>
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
            ${p.isNew && state.templates.length ? `
            <label class="gc-ask-field" for="gc-editor-template">Start from a template<select id="gc-editor-template" class="select-field">${gcTemplateOptions(state.editorTemplate, 'No template: a random PC')}</select>
              ${gcTemplate(state.editorTemplate) ? `<span style="font-size: 0.76rem;">${esc(gcTemplateWords(gcTemplate(state.editorTemplate)))}</span>` : ''}</label>` : ''}
            <!-- Advanced: claims this PC cannot really have -->
            <div style="background: rgba(var(--amber), 0.06); border: 1px solid rgba(var(--amber), 0.3); padding: 14px 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 8px;">
              <label style="display: flex; align-items: flex-start; gap: 10px; cursor: pointer;">
                <input type="checkbox" id="modal-beyond" ${beyondInit ? 'checked' : ''} style="margin-top: 3px;">
                <span>
                  <span style="font-size: 0.85rem; font-weight: 700; color: var(--warning);">⚙ Advanced: allow choices this PC cannot really have</span><br>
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
            <div style="background: rgba(var(--blue), 0.06); border: 1px solid rgba(var(--blue), 0.2); padding: 14px 18px; border-radius: 8px; display: flex; flex-direction: column; gap: 6px;">
              <label id="modal-preset-label" style="font-size: 0.82rem; font-weight: 700; color: var(--primary);">${esc(gcPresetLabel(beyondInit ? 'selectable' : 'possible on this PC'))}</label>
              <select id="modal-device-preset" class="select-field" style="background: var(--surface-sunk); border-color: var(--primary);">
                <option value="custom">-- Choose a machine (fills GPU, CPU threads, RAM, screen and system together) --</option>
                ${gcPresetOptionsHtml()}
              </select>
              <span style="font-size: 0.75rem; color: var(--text-muted);">Every choice below is limited to what the chosen graphics card really comes with and to what this PC can honestly claim. Greyed-out entries say why.</span>
              <span id="modal-host-line" style="font-size: 0.72rem; color: var(--text-dim);">${esc(gcHostLine())}</span>
              ${repairNotes.length ? `<div id="modal-repair-notes" style="font-size: 0.74rem; color: var(--warning); background: rgba(var(--amber), 0.08); border: 1px solid rgba(var(--amber), 0.3); border-radius: 6px; padding: 6px 10px;">Corrected when this profile was opened (saved with the profile): ${esc(repairNotes.join('; '))}.</div>` : ''}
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
            <div style="display: grid; grid-template-columns: 1fr 2fr; gap: 16px;">
              <div>
                <label for="modal-group" style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Group (optional)</label>
                <input type="text" id="modal-group" class="input-field" list="gc-groups" maxlength="60" autocomplete="off" placeholder="A customer, a shop …" value="${esc(gcGroupOf(p))}">
                ${gcGroupList('gc-groups')}
              </div>
              <div>
                <label for="modal-notes" style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Note (optional, only for you; not for passwords)</label>
                <textarea id="modal-notes" class="input-field" rows="2" maxlength="4000" style="width: 100%; resize: vertical;">${esc(p.notes || '')}</textarea>
              </div>
            </div>
            <div>
              <label for="modal-start-url" style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Start page (optional)</label>
              <input type="url" id="modal-start-url" class="input-field" placeholder="https://… opens when the profile starts; empty = blank page" value="${esc(p.startUrl && p.startUrl !== 'about:blank' ? p.startUrl : '')}">
            </div>
            <label class="gc-switch">
              <input type="checkbox" id="modal-keep-cache" ${p.keepCache === false ? '' : 'checked'}>
              <span><strong>Keep the browser cache between starts</strong><br>Pages load faster and use less paid traffic, as in an ordinary Chrome (at most 256 MB). Off: pictures and scripts are deleted at every start. Cookies and logins stay either way.</span>
            </label>
            ${gcSaverBoxes(p.saver, k => `id="modal-saver-${k}"`)}
            <label class="gc-switch">
              <input type="checkbox" id="modal-automation" ${p.automationPort === true ? 'checked' : ''}>
              <span><strong>Automation port, for scripts (Playwright, Puppeteer)</strong><br>Only for a profile that a program is to drive. While it is open, every program on this PC can read its cookies and use its logins through that port. Off: only GhostCore can talk to the browser, over a private line.</span>
            </label>
            ${p.isNew || p.throwAway === true ? `
            <label class="gc-switch">
              <input type="checkbox" id="modal-throw-away" ${p.throwAway === true ? 'checked' : ''}>
              <span><strong>Throw-away: good for one visit</strong><br>When its browser is closed, GhostCore erases the profile with everything in it: cookies, logins, history, its entry in the list. This cannot be undone.</span>
            </label>` : ''}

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
            <div style="background: rgba(var(--ink), 0.04); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 12px;">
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

            <!-- Canvas and sound: the profile's own noise, or untouched -->
            <div style="background: rgba(var(--ink), 0.04); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 10px;">
              <label for="modal-canvas" style="font-size: 0.85rem; font-weight: 700; color: var(--primary);">🎨 Canvas and sound</label>
              <select id="modal-canvas" class="select-field">
                <option value="Noise" ${gcNoise(p) ? 'selected' : ''}>This profile's own (recommended)</option>
                <option value="Real" ${gcNoise(p) ? '' : 'selected'}>This PC's own, without noise</option>
              </select>
              <div style="font-size: 0.76rem; color: var(--text-muted); line-height: 1.45;">Websites draw a hidden picture and play a sound nobody hears to recognise a PC. <em>This profile's own</em> changes the last bit of a few pixels and samples, so no two profiles look alike; a page that searches closely can find that something was changed. <em>Without noise</em> there is nothing to find, but every profile set like this and your ordinary browser show the same picture, so a website can see that they belong to one PC.</div>
            </div>

            <!-- User-Agent (derived) -->
            <div style="background: rgba(var(--ink), 0.04); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 10px;">
              <label style="font-size: 0.8rem; font-weight: 700; color: var(--primary);">🌐 User-Agent (Chrome ${esc(window.detectedMajorVersion || '153')}, the installed browser; read-only)</label>
              <input type="text" id="modal-ua" class="input-field" readonly value="${esc(gcUserAgent())}">
            </div>

            </div>
            <div class="gc-step" data-step="network" role="tabpanel" style="display: flex; flex-direction: column; gap: 20px;" ${state.editStep === 'network' ? '' : 'hidden'}>
            <!-- Proxy Settings Section -->
            <div style="background: rgba(var(--ink), 0.04); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 14px;">
              <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                <h4 style="font-size: 0.88rem; font-weight: 700; color: var(--primary); margin: 0;">🌐 Network Proxy & Authentication</h4>
                <div style="display: flex; gap: 8px;">
                  <button type="button" id="btn-auto-match-proxy" title="Picks the first saved proxy that answered its last test" class="btn-secondary" style="padding: 5px 12px; font-size: 0.78rem; background: rgba(var(--violet), 0.15); border-color: var(--accent-purple); color: var(--text-strong); font-weight: 700;">⚡ Use first working proxy</button>
                  <button type="button" id="btn-test-modal-proxy" class="btn-secondary" style="padding: 5px 12px; font-size: 0.78rem; background: rgba(var(--blue), 0.1); border-color: var(--primary); color: var(--primary);">⚡ Test Proxy Connection</button>
                </div>
              </div>

              <!-- Quick Choose Proxy from Pool Dropdown -->
              <div style="background: rgba(var(--blue), 0.05); border: 1px solid rgba(var(--blue), 0.2); padding: 10px 14px; border-radius: 6px; display: flex; flex-direction: column; gap: 4px;">
                <label style="font-size: 0.78rem; font-weight: 700; color: var(--primary);">⚡ Select Proxy From Saved Proxy Pool</label>
                <select id="modal-quick-proxy-select" class="select-field" style="font-size: 0.85rem; height: 40px; padding: 6px 12px;">
                  <option value="direct">-- Choose Saved Proxy from Pool (Auto-fills inputs below) --</option>
                  ${state.proxies.map(px => {
                    const health = state.proxyHealthMap[px.id] || {};
                    const isSel = p.proxy && p.proxy.enabled && GCProxy.address(p.proxy) === GCProxy.address(px);
                    const healthBadge = health.online ? `🟢 ${esc(health.latency)} ms${px.location ? ` (${esc(px.location)})` : ''}` : (health.lastChecked ? '🔴 not working' : '🟡 not tested');
                    return `<option value="${esc(px.id)}" ${isSel ? 'selected' : ''}>[${esc(px.type)}] ${esc(GCProxy.address(px))} — ${healthBadge}</option>`;
                  }).join('')}
                </select>
              </div>

              <!-- Test Result Alert Box -->
              <div id="proxy-test-result" style="display: none; padding: 10px 14px; border-radius: 6px; font-size: 0.82rem; font-weight: 600;"></div>

              <div style="display: grid; grid-template-columns: 1fr 2fr 1fr; gap: 12px;">
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Protocol</label>
                  <select id="modal-proxy-type" class="select-field">
                    ${['SOCKS5', 'SOCKS4', 'HTTP', 'HTTPS'].map(t => `<option value="${t}" ${String((p.proxy || {}).type || 'SOCKS5').toUpperCase() === t ? 'selected' : ''}>${t}</option>`).join('')}
                  </select>
                </div>
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">IP / Hostname Address</label>
                  <input type="text" id="modal-proxy-ip" class="input-field" placeholder="e.g. 203.0.113.10 or gate.example.com (or paste a whole proxy line)" value="${esc(p.proxy && p.proxy.ip ? p.proxy.ip : '')}">
                </div>
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Port</label>
                  <input type="text" id="modal-proxy-port" class="input-field" placeholder="e.g. 1080" value="${esc(p.proxy && p.proxy.port ? p.proxy.port : '')}">
                </div>
              </div>

              <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; background: rgba(var(--ink), 0.03); padding: 12px; border-radius: 6px; border: 1px dashed rgba(var(--ink), 0.16);">
                <div>
                  <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Username (Auth)</label>
                  <input type="text" id="modal-proxy-user" class="input-field" placeholder="User" value="${esc(p.proxy && p.proxy.username ? p.proxy.username : '')}">
                </div>
                <div>
                  <span style="display: flex; justify-content: space-between; margin-bottom: 4px;"><label for="modal-proxy-pass" style="font-size: 0.78rem; color: var(--text-muted);">Password (Auth)</label><button type="button" class="gc-link gc-link-small" data-shows="modal-proxy-pass" ${p.proxy && p.proxy.password ? '' : 'hidden'}>Show</button></span>
                  ${(word => `<input type="password" id="modal-proxy-pass" class="input-field" autocomplete="off" placeholder="${gcPasswordHint(word)}" ${gcIsKept(word) ? `data-kept="${esc(word)}"` : `value="${esc(word)}"`}>`)((p.proxy && p.proxy.password) || '')}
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
                <label class="gc-switch" id="modal-tls-row" style="grid-column: 1 / -1;" ${String((p.proxy || {}).type || '').toUpperCase() === 'HTTPS' ? '' : 'hidden'}>
                  <input type="checkbox" id="modal-tls-only" ${(p.proxy || {}).tlsOnly === true ? 'checked' : ''}>
                  <span><strong>Encrypted only</strong><br>Many proxies that are sold as HTTPS are plain HTTP ones, and your login then travels unencrypted. With this GhostCore uses the proxy encrypted or not at all.</span>
                </label>
                <label class="gc-switch" id="modal-private-row" style="grid-column: 1 / -1;" ${gcIsLocalAddress((p.proxy || {}).ip) ? '' : 'hidden'}>
                  <input type="checkbox" id="modal-private-network" ${(p.proxy || {}).privateNetwork === true ? 'checked' : ''}>
                  <span><strong>Pages may open private addresses</strong><br>This proxy runs on this PC or in your own network. Through it a website could reach your router and other devices, so GhostCore refuses addresses like 192.168.x.x and localhost. Tick this only if the proxy leads into a network you want to use, for example a tunnel to your office.</span>
                </label>
                <div id="modal-session-note" style="grid-column: 1 / -1; font-size: 0.72rem; color: var(--text-dim); line-height: 1.4;"><strong style="color: var(--text-muted);">Sticky or rotating address:</strong> your proxy provider decides this, usually through the username or the port it gives you.</div>
              </div>
            </div>

            <!-- Advanced Geolocation & Language Alignment (Feature 5) -->
            <div style="background: rgba(var(--ink), 0.04); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 12px;">
              <div style="display: flex; justify-content: space-between; align-items: center;">
                <h4 style="font-size: 0.88rem; font-weight: 700; color: var(--primary); margin: 0;">📍 Location and language</h4>
                <label style="display: flex; align-items: center; gap: 6px; font-size: 0.8rem; color: var(--primary); cursor: pointer;">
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
              <div id="modal-geo-error" role="alert" style="display: none; font-size: 0.78rem; font-weight: 600; color: var(--danger);"></div>
            </div>

            </div>
            <div class="gc-step" data-step="extras" role="tabpanel" style="display: flex; flex-direction: column; gap: 20px;" ${state.editStep === 'extras' ? '' : 'hidden'}>
            <!-- Custom Extensions Loader (Feature 4) -->
            <div style="background: rgba(var(--ink), 0.04); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; display: flex; flex-direction: column; gap: 12px;">
              <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                <h4 style="font-size: 0.88rem; font-weight: 700; color: var(--primary); margin: 0;">🧩 Extensions</h4>
              </div>
              <p style="font-size: 0.75rem; color: var(--text-muted); margin: 0; line-height: 1.4;">
                What is ticked here is loaded every time the profile starts. To add one, paste the address of its page in the Chrome Web Store, or the path of a folder, a <code>.crx</code> or a <code>.zip</code>. You see what it may do before it is added.
              </p>
              <div style="display: flex; gap: 8px;">
                <input type="text" id="modal-new-ext-path" class="input-field" placeholder="https://chromewebstore.google.com/detail/… or a path" aria-label="Link to the Chrome Web Store, or a path on this PC" style="flex: 1;">
                <button type="button" id="btn-add-custom-ext" class="btn-secondary" style="padding: 6px 14px; font-size: 0.8rem; background: rgba(var(--blue), 0.1); border-color: var(--primary); color: var(--primary); white-space: nowrap;">➕ Add Extension</button>
              </div>
              <div id="modal-custom-exts-list" style="display: flex; flex-direction: column; gap: 6px;">
                ${gcExtensionRows(p.customExtensions || [])}
              </div>
            </div>

            <!-- Hardware Spoofing Active Summary (Feature 6) -->
            <div style="display: flex; gap: 12px; flex-wrap: wrap; background: rgba(var(--blue), 0.03); border: 1px solid rgba(var(--blue), 0.15); padding: 12px 16px; border-radius: 8px;">
              <span style="font-size: 0.78rem; color: var(--primary); font-weight: 600;">🎙️ Microphone, speakers, webcam: <strong>this PC's own (not changed)</strong></span>
              <span style="font-size: 0.78rem; color: var(--primary); font-weight: 600; display: flex; align-items: center; gap: 6px;"><img src="assets/logo_emblem.png" style="width: 14px; height: 14px; border-radius: 2px;" alt="GhostCore Emblem"> Graphics card name: <strong>the one you chose; its limits stay this PC's</strong></span>
              <span style="font-size: 0.78rem; color: var(--accent-purple); font-weight: 600;">🎨 Canvas and sound: <strong id="modal-canvas-says">${gcNoiseSays(gcNoise(p))}</strong></span>
            </div>

            </div>
          </div>

          <div id="modal-error" class="gc-modal-error" role="alert" hidden></div>
          <!-- Footer -->
          <div style="padding: 16px 24px; border-top: 1px solid var(--border-color); display: flex; justify-content: space-between; align-items: center; background: rgba(var(--ink), 0.04);">
            <div style="display: flex; gap: 10px; align-items: center;">
              ${!p.isNew ? `<button class="btn-secondary" id="clone-modal-btn" style="padding: 8px 16px; font-size: 0.85rem; background: rgba(var(--violet), 0.15); border-color: var(--secondary); color: var(--accent-purple); font-weight: 600;">👯 Clone Profile (Specs Only)</button>` : ''}
              <button type="button" class="btn-secondary" id="btn-modal-randomize-footer" style="padding: 8px 16px; font-size: 0.85rem; background: rgba(var(--violet), 0.25); border-color: var(--accent-purple); color: var(--text-strong); font-weight: 700; display: flex; align-items: center; gap: 6px;">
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

  // What a profile tells websites, next to what this PC really is.  Nothing is tested here, and it says so.
  function renderSummary() {
    const p = state.profiles.find(x => x.id === state.showSandboxId);
    if (!p) return '';
    const R = gcR(), real = gcRawHost() || {}, px = p.proxy || {}, hw = p.hardware || {}, res = p.resolution || {}, gpu = R.gpuSpec(hw.webGlVendor, hw.webGlRenderer);
    const where = !px.enabled ? 'not changed: this PC\'s own' : px.timezone || 'looked up through the proxy at every start';
    const out = ((state.activity || {}).exits || {})[p.id];
    const place = px.autoGeo === false && px.lat !== undefined && px.lat !== '' ? `${px.lat}, ${px.lng} (typed in)` : px.enabled ? `${px.location || 'the proxy\'s place'}, looked up at every start` : 'this PC\'s own, if you allow a website to ask';
    const rows = [
      ['Browser', `${gcBrowserLabel()} on ${p.os || 'Windows'}`, 'the installed engine; the system is this PC\'s'],
      ['Graphics card', gpu ? gpu.name : hw.webGlRenderer, 'the name only: speed, limits and extensions stay this PC\'s'],
      ['CPU threads', R.reportedThreads ? R.reportedThreads(p, real) : hw.cpuCores, real.threads ? `this PC: ${real.threads}` : ''],
      ['Memory', `${hw.memoryGb} GB (websites see ${R.deviceMemory(hw.memoryGb)} GB)`, real.deviceMemory ? `this PC: ${real.deviceMemory} GB` : ''],
      ['Screen', `${res.width} × ${res.height}`, real.screen ? `this PC: ${Math.round(real.screen[0] * (real.dpr || 1))} × ${Math.round(real.screen[1] * (real.dpr || 1))}` : ''],
      ['Connection', px.enabled ? `${px.type} ${GCProxy.address(px)}` : 'direct, with this PC\'s own address', px.enabled ? 'pages load through the proxy or not at all' : 'websites see your real address'],
      ...(px.enabled ? [['Address websites see', out ? `${out.ip} (${[out.city, out.country || out.countryCode].filter(Boolean).join(', ')})` : 'known after the first start', out ? `at the last start, ${gcDay(out.at)}` : ''],
        ...(gcWhose(out) ? [['It belongs to', gcWhose(out), (gcNetwork(out) || [])[2] || 'what kind of network that is could not be looked up']] : []),
        ['Traffic', gcTrafficText('profiles', p.id) || 'nothing counted yet', gcTrafficMore('profiles', p.id)]] : []),
      ['Time zone', where, ''],
      ['Languages', px.acceptLanguage || p.acceptLanguage || (px.enabled ? 'from the proxy\'s country' : 'en-US'), ''],
      ['Location', place, ''],
      ['WebRTC', gcWebrtcInfo(p).label, ''],
      ['Canvas and audio', 'a small noise that is this profile\'s own and stays the same', ''],
      ['Extensions', (p.customExtensions || []).length ? p.customExtensions.map(gcExtensionName).join(', ') : 'none added', ''],
      ['Browser cache', p.keepCache === false ? 'emptied at every start' : 'kept between starts (at most 256 MB)', ''],
      ...(gcSaverWords(p.saver) ? [['Leaves out', gcSaverWords(p.saver), 'to save paid traffic; a website can notice']] : []),
      ...(p.throwAway === true ? [['When it is closed', 'everything about it is erased', 'a throw-away profile']] : []),
      ['Automation port', p.automationPort === true ? 'open while the profile runs' : 'closed', p.automationPort === true ? 'every program on this PC can use it, cookies included' : 'only GhostCore can talk to this browser']
    ];
    return `
      <div style="position: fixed; inset: 0; z-index: 200; background: rgba(var(--shade), 0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 860px; max-height: 92vh; overflow: auto; padding: 24px; background: var(--surface);">
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 14px;">
            <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--text-strong);">Summary: ${esc(p.name)}</h3>
            <button id="close-sandbox" aria-label="Close the summary" class="btn-secondary">Close</button>
          </div>
          <table class="gc-summary"><tbody>${rows.map(r => `<tr><th scope="row">${esc(r[0])}</th><td>${esc(r[1])}</td><td>${esc(r[2])}</td></tr>`).join('')}</tbody></table>
          <div style="margin-top: 14px; font-size: 0.82rem; line-height: 1.5;">${gcCoherenceHtml(p)}</div>
          <div class="gc-settings-foot" style="margin-top: 14px;">
            <button class="btn-primary btn-check-prof" data-id="${esc(p.id)}">Check this profile…</button>
            <span>This is what the profile is set to say; nothing was tested here. The check opens it and looks at what a website really gets.</span>
          </div>
        </div>
      </div>
    `;
  }

  // ---- Checking a profile (profile_check.py) -------------------------------------------------------------------------
  // The window belongs to one profile; the check itself goes on when the window is closed, and a message then says how it went.
  const gcCheckSays = r => r.ok ? `All ${r.passed} checks passed.` : `${r.failed} of ${r.passed + r.failed} checks failed.`;
  function renderCheckGroup(g) {
    const list = (title, items) => items.length ? `<h5>${title}</h5><ul>${items.map(x => `<li>${x}</li>`).join('')}</ul>` : '';
    return `
      <details class="gc-check-group ${g.failed ? 'bad' : 'good'}" ${g.failed ? 'open' : ''}>
        <summary>
          <span class="gc-check-mark" aria-hidden="true">${g.failed ? '!' : '✓'}</span>
          <span class="gc-check-title"><strong>${esc(g.title)}</strong><br>${esc(g.about)}</span>
          <span class="gc-check-count">${g.failed ? `${g.failed} of ${g.passed + g.failed} wrong` : many(g.passed, 'check')}</span>
          ${gcIcon('chev', 16)}
        </summary>
        <div class="gc-check-more">
          ${g.bad.map(b => `<div class="gc-check-bad"><strong>Not true: ${esc(b.text)}</strong><p>${esc(b.advice)}</p>${b.detail ? `<code>${esc(b.detail)}</code>` : ''}</div>`).join('')}
          ${list('Passed', g.good.map(esc))}
          ${list('Only measured', g.notes.map(n => `${esc(n.text)}${n.detail ? `: ${esc(n.detail)}` : ''}`))}
        </div>
      </details>`;
  }
  function renderCheckBody(p, c) {
    const button = (id, text, main) => `<button class="${main ? 'btn-primary' : 'btn-secondary'}" id="${id}">${text}</button>`;
    if (state.check && state.check.state === 'running' && !c)
      return `<p>"${esc(state.check.name)}" is being checked right now. Two checks at a time would disturb each other, so this one has to wait until that one is finished.</p>`;
    if (c && c.state === 'running') return `
      <p>Browser windows open and close by themselves now, maybe behind this one. Please leave them alone.</p>
      <ol class="gc-check-steps" aria-live="polite">${(c.steps.length ? c.steps : ['Getting ready']).map((t, i, all) => `<li class="${i === all.length - 1 ? 'now' : 'done'}">${esc(t)}</li>`).join('')}</ol>
      <div class="gc-ask-buttons">${button('btn-check-stop', 'Stop the check')}</div>`;
    if (c && c.state === 'done') {
      const r = c.result, lines = (title, about, all) => all && all.length ? `<section class="gc-check-lines"><h4>${title}</h4><p>${about}</p><ul>${all.map(x => `<li>${esc(x)}</li>`).join('')}</ul></section>` : '';
      return `
      <div class="gc-check-head ${r.ok ? 'good' : 'bad'}" role="status"><strong>${gcCheckSays(r)}</strong><span>${esc(new Date(c.at * 1000).toLocaleString())}, ${many(c.seconds, 'second')}</span></div>
      ${r.groups.slice().sort((a, b) => !!b.failed - !!a.failed).map(renderCheckGroup).join('')}
      ${lines('Chosen by you', 'Nothing is wrong with this, but websites can notice it.', r.choices)}
      ${lines('Not part of this check', 'So the check says nothing about it.', r.left_out)}
      <p class="gc-ask-hint">The check compares this profile with an ordinary browser on this PC. It cannot tell how a website judges the address of a proxy, or what you do there.</p>
      <div class="gc-ask-buttons">${button('btn-check-report', 'Copy a report…')}${button('btn-check-start', 'Check again', true)}</div>`;
    }
    return `
      ${c && c.state === 'failed' ? `<div class="gc-row-note bad" role="alert">${esc(c.error)}</div>` : c && c.state === 'stopped' ? '<p role="status">The check was stopped.</p>' : ''}
      <p>GhostCore opens this profile once and compares it with an ordinary browser on this PC: what does a website that looks closely find out?</p>
      <ul class="gc-check-facts">
        <li>Browser windows open and close by themselves, maybe behind this one. Please leave them alone. It takes about half a minute.</li>
        <li>The profile starts in an empty folder. Its cookies, logins and tabs are not touched, and it may stay open.</li>
        <li>${p.proxy && p.proxy.enabled ? 'No website is opened. Your proxy is only asked where it comes out, as at every start.' : 'No website is opened, all test pages come from this PC.'}</li>
      </ul>
      <div class="gc-ask-buttons">${c && c.state === 'failed' ? button('btn-check-report', 'Copy a report…') : ''}${button('btn-check-start', c && c.state !== 'none' ? 'Try again' : 'Start the check', true)}</div>`;
  }
  function renderCheck() {
    const p = state.profiles.find(x => x.id === state.checkId);
    if (!p) return '';
    return `
      <div class="gc-ask-shade" style="z-index: 200;">
        <div class="glass-panel gc-check" id="gc-check">
          <div class="gc-check-top"><h3>Check: ${esc(p.name)}</h3><button id="close-check" class="btn-secondary" aria-label="Close the check">Close</button></div>
          <div class="gc-ask-body">${renderCheckBody(p, state.check && state.check.id === p.id ? state.check : null)}</div>
        </div>
      </div>`;
  }
  async function gcOpenCheck(id) {
    Object.assign(state, { showSandboxId: null, checkId: id });
    renderPopup();
    try { state.check = await gcApi('/api/profiles/check'); } catch (e) { gcToast(e.message, 'bad'); }
    if (state.checkId === id) renderPopup();
    gcWatchCheck();
  }
  async function gcCheckAtStart() {                      // a check goes on while the page is loaded again
    try { state.check = await gcApi('/api/profiles/check'); } catch (e) { return; }
    gcWatchCheck();
  }
  async function gcStartCheck(id) {
    try { state.check = await gcApi('/api/profiles/check', { id }); }
    catch (e) {
      gcToast(e.message, 'bad');
      try { state.check = await gcApi('/api/profiles/check'); } catch (again) { /* said already */ }          // (another window may have started one)
    }
    renderPopup();
    gcWatchCheck();
  }
  let gcCheckTimer = 0;
  function gcWatchCheck() {
    clearTimeout(gcCheckTimer);
    const was = state.check;
    if (!was || was.state !== 'running') return;
    gcCheckTimer = setTimeout(async () => {
      try {
        const c = await gcApi('/api/profiles/check');
        state.check = c.state === 'none' ? { ...was, state: 'failed', error: 'GhostCore was started again in the meantime, so the check was not finished.' } : c;
        if (JSON.stringify(state.check) !== JSON.stringify(was)) gcCheckNews();
      } catch (e) { /* the next look at the server says so */ }
      gcWatchCheck();
    }, 700);
  }
  function gcCheckNews() {
    const c = state.check;
    if (state.checkId) renderPopup();
    if (state.checkId === c.id) return;
    if (c.state === 'done') gcToast(`The check of "${c.name}" is finished. ${gcCheckSays(c.result)}`, c.result.ok ? 'ok' : 'warn');
    if (c.state === 'failed') gcToast(`The check of "${c.name}" was not finished. ${c.error}`, 'bad');
  }

  // "Copy a report": the person sees what is in it before it goes anywhere.
  async function gcReport() {
    let text;
    try { text = (await gcApi('/api/system/report')).text; } catch (e) { return gcToast(e.message, 'bad'); }
    const answer = await gcAsk({
      title: 'A report for whoever helps you', wide: true,
      body: `<p>Nothing is sent. Copy it and paste it where you want. Proxy logins, addresses, the names of your profiles and codes are not in it.</p>
        <textarea class="gc-report" id="gc-report" readonly rows="16" aria-label="The report">${esc(text)}</textarea>`,
      buttons: [{ value: 'cancel', label: 'Close' }, { value: 'save', label: 'Save as a file' }, { value: 'copy', label: 'Copy', kind: 'primary' }]
    });
    if (!answer) return;
    try {
      if (answer.value === 'save') throw new Error('');
      await navigator.clipboard.writeText(text);
      gcToast('The report was copied.');
    } catch (e) {
      gcDownload(`ghostcore-report-${gcStamp()}.txt`, text);
      gcToast(answer.value === 'save' ? 'The report was saved in your downloads.' : 'The browser did not allow copying, so the report was saved in your downloads.', 'info');
    }
  }

  // The start line comes from the server (one place makes the .bat file and both texts, with the profile's real folder).
  function renderCliExportModal() {
    const prof = state.cliExportProfile, cli = state.cli;
    if (!prof) return '';
    return `
      <div style="position: fixed; inset: 0; z-index: 250; background: rgba(var(--shade), 0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 860px; max-height: 92vh; overflow: auto; padding: 24px; display: flex; flex-direction: column; gap: 16px;">
          <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border-color); padding-bottom: 12px;">
            <div>
              <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--primary); margin: 0;">Start from the command line</h3>
              <span style="font-size: 0.8rem; color: var(--text-muted);">Opens <strong style="color: var(--text-strong);">${esc(prof.name)}</strong> with its own folder, without the dashboard</span>
            </div>
            <button id="close-cli-modal" aria-label="Close" style="background: none; border: none; color: var(--text-muted); cursor: pointer; font-size: 1.3rem;">✕</button>
          </div>
          ${!cli ? '<p style="color: var(--text-muted);">Preparing the profile…</p>' : cli.error ? `<p role="alert" style="color: var(--danger); font-weight: 600;">${esc(cli.error)}</p>` : `
          <div style="display: flex; gap: 8px;">
            <button id="tab-cli-cmd" class="btn-primary" style="padding: 5px 14px; font-size: 0.78rem;">Command Prompt (CMD)</button>
            <button id="tab-cli-ps" class="btn-secondary" style="padding: 5px 14px; font-size: 0.78rem;">PowerShell</button>
          </div>
          <textarea id="cli-cmd-textarea" readonly rows="6" aria-label="Start command"
            style="background: var(--surface-sunk); border: 1px solid var(--border-color); padding: 14px; border-radius: 8px; font-family: var(--font-mono); font-size: 0.8rem; color: var(--primary); resize: vertical; width: 100%; line-height: 1.45;">${esc(cli.cmd)}</textarea>
          ${(cli.notes || []).length ? `<ul class="gc-notes">${cli.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}
          <div style="display: flex; justify-content: flex-end; gap: 10px; flex-wrap: wrap;">
            <button class="btn-secondary" id="download-cli-bat-btn">Download as .bat file</button>
            <button class="btn-primary" id="copy-cli-btn">Copy to clipboard</button>
          </div>`}
        </div>
      </div>
    `;
  }

  const GC_COOKIE_MODES = {
    merge: ['Add them', 'One with the same name is replaced, everything else stays.'],
    sites: ['Replace the cookies of these websites', 'For a login from another browser: the older cookies of the websites in the file go, other websites stay as they are.'],
    all: ['Replace all cookies of the profile', 'Every other website is logged out.']
  };
  function renderCookieModal() {
    const p = state.profiles.find(item => item.id === state.cookieModalProfileId);
    if (!p) return '';
    return `
      <div style="position: fixed; inset: 0; z-index: 250; background: rgba(var(--shade), 0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel gc-cookies">
          <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 12px;">
            <div style="min-width: 0;">
              <h3>Cookies of "${esc(p.name)}"</h3>
              <p id="cookie-count" class="gc-ask-hint" style="margin: 4px 0 0;">Looking…</p>
            </div>
            <button id="close-cookie-modal" class="btn-secondary">Close</button>
          </div>
          <div class="gc-cookie-parts">
            <section aria-label="Websites with cookies">
              <h4>Websites</h4>
              <input type="search" id="cookie-site-search" class="input-field" placeholder="Search a website" aria-label="Search a website" autocomplete="off" spellcheck="false">
              <div id="cookie-sites" class="gc-ask-list"></div>
              <div style="display: flex; gap: 8px; flex-wrap: wrap;">
                <button id="btn-export-cookies" class="btn-secondary">Export all</button>
                <button id="btn-clear-cookies" class="btn-danger">Delete all…</button>
              </div>
              <p class="gc-ask-hint">Tick websites to export or delete only theirs.</p>
            </section>
            <section aria-label="Import cookies">
              <h4>Import</h4>
              <div id="cookie-dropzone" role="button" tabindex="0" aria-label="Choose a cookie file">
                <strong>Drop a file here, or <u>choose one</u></strong>
                <span>JSON (Cookie-Editor, EditThisCookie, Playwright) or cookies.txt</span>
                <div id="cookie-file-badge" style="display: none;"></div>
                <input type="file" id="cookie-file-input" accept=".json,.txt" style="display: none;">
              </div>
              <textarea id="cookie-import-area" rows="4" class="input-field" aria-label="Or paste the cookies" style="font-family: var(--font-mono); font-size: 0.8rem; resize: vertical;" placeholder='... or paste them: [{"domain": ".example.com", "name": "session_id", "value": "xyz123"}]'></textarea>
              <div style="display: flex; gap: 6px;">
                <button type="button" id="btn-paste-clipboard-cookies" class="btn-secondary" style="padding: 5px 12px; font-size: 0.78rem;">Paste</button>
                <button type="button" id="btn-clear-cookie-textarea" class="btn-secondary" style="padding: 5px 12px; font-size: 0.78rem;">Empty the box</button>
              </div>
              <div role="radiogroup" aria-label="What happens to the cookies that are there" style="display: flex; flex-direction: column; gap: 8px;">
                ${Object.keys(GC_COOKIE_MODES).map((m, i) => `<label class="gc-ask-check"><input type="radio" name="cookie-mode" value="${m}" ${i ? '' : 'checked'}> <span>${GC_COOKIE_MODES[m][0]}<br><span class="gc-ask-hint">${GC_COOKIE_MODES[m][1]}</span></span></label>`).join('')}
              </div>
              <button id="btn-import-cookies" class="btn-primary" style="align-self: flex-start;">Import</button>
            </section>
          </div>
          <div id="cookie-modal-msg" role="status" style="display: none; padding: 10px 14px; border-radius: 6px; font-size: 0.85rem; font-weight: 600;"></div>
        </div>
      </div>
    `;
  }

  function renderBulkCreateModal() {
    const fits = gcStrict() ? gcR().relatedPresets(gcHost())[0] : gcR().fittingPresets(gcHost());
    return `
      <div style="position: fixed; inset: 0; z-index: 250; background: rgba(var(--shade), 0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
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

          ${state.templates.length ? `<label class="gc-ask-field" for="bulk-template">Start from a template (optional)<select id="bulk-template" class="select-field">${gcTemplateOptions(state.bulkTemplate, 'No template')}</select>
            <span id="bulk-template-about" style="font-size: 0.76rem;"></span></label>` : ''}

          <div style="display: grid; grid-template-columns: 1fr 2fr; gap: 16px;">
            <div>
              <label style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Number of Profiles</label>
              <input type="number" id="bulk-count" class="input-field" min="1" max="50" value="5" style="font-size: 1rem; font-weight: 700;">
            </div>
            <div>
              <label style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Hardware Category Group</label>
              <select id="bulk-category" class="select-field">
                <option value="all">🌟 All machines (mixed, ${fits.length})</option>
                ${gcR().data.categories.map(cat => [cat, fits.filter(p => p.category === cat).length]).map(([cat, n]) => `<option value="${esc(cat)}" ${n ? '' : 'disabled'}>${esc(cat)} (${n})</option>`).join('')}
              </select>
            </div>
          </div>

          <div>
            <label for="bulk-group" style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Group (optional)</label>
            <input type="text" id="bulk-group" class="input-field" list="gc-bulk-groups" maxlength="60" autocomplete="off" placeholder="All new profiles go into this group" value="${esc(gcShownGroup())}">
            ${gcGroupList('gc-bulk-groups')}
          </div>

          <div>
            <label style="font-size: 0.8rem; color: var(--text-muted); display: block; margin-bottom: 6px;">Proxy Assignment Strategy</label>
            <select id="bulk-proxy-mode" class="select-field">
              <option value="direct">Direct Connection (No Proxy)</option>
              <option value="pool" ${state.proxies.length > 0 ? '' : 'disabled'}>Round-Robin from Saved Proxy Pool (${state.proxies.length} available)</option>
              ${gcFreeOptions('')}
              <option value="custom">Paste Custom Proxies List (Round-Robin)</option>
            </select>
          </div>

          <div id="bulk-custom-proxies-wrap" style="display: none;">
            <label style="font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px;">Paste proxies, one per line (ip:port:user:pass, user:pass@ip:port or socks5://…):</label>
            <textarea id="bulk-custom-proxies-area" rows="4" class="input-field" style="font-family: var(--font-mono); font-size: 0.8rem; width: 100%;" placeholder="192.168.1.1:8080:user:pass&#10;192.168.1.2:8080:user:pass"></textarea>
          </div>

          <div style="background: rgba(var(--blue), 0.05); border: 1px solid rgba(var(--blue), 0.2); padding: 12px 16px; border-radius: 8px; font-size: 0.8rem; color: var(--text-muted);">
            ℹ️ Every profile is a machine this PC can honestly claim to be (graphics card, threads, memory and screen fit together), with canvas and audio noise of its own.
            ${gcStrict() ? `${esc(gcFamilyText())} You can allow every card on the Settings page.` : 'Every graphics card that fits this PC is used, as you chose on the Settings page.'}
          </div>

          <div id="bulk-error" class="gc-modal-error" role="alert" hidden></div>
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
    const versions = state.chromiumVersions || [], loading = state.chromiumListState === 'loading', listError = !loading && state.chromiumListState;
    const progress = state.chromiumInstallProgress;
    const isInstalling = progress && (progress.status === 'downloading' || progress.status === 'extracting' || progress.status === 'starting');
    // The first release is pre-selected only when no engine is installed yet; otherwise nothing is picked and the button says so
    // (it used to look clickable and do nothing).  Picking a radio button enables it (see the radio handler).
    const hasDefaultPick = !state.chromeAvailable && !state.crAdvancedMode && versions.length > 0;
    const isReady = progress && progress.status === 'ready';
    const isError = progress && progress.status === 'error';

    return `
      <div style="position: fixed; inset: 0; z-index: 300; background: rgba(var(--shade), 0.55); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 20px;">
        <div class="glass-panel" style="width: 100%; max-width: 640px; padding: 26px; display: flex; flex-direction: column; gap: 18px; border: 1px solid var(--border-highlight); box-shadow: 0 10px 40px rgba(var(--shade), 0.22);">
          <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border-color); padding-bottom: 14px;">
            <div style="display: flex; align-items: center; gap: 10px;">
              <img src="assets/logo_emblem.png" style="width: 28px; height: 28px; border-radius: 4px;" alt="GhostCore Emblem">
              <div>
                <h3 style="font-size: 1.15rem; font-weight: 700; color: var(--text-strong); margin: 0;">Chromium Browser Core Setup</h3>
                <span style="font-size: 0.78rem; color: var(--text-muted);">Portable ungoogled-chromium from its official releases on GitHub. The engine you have now is kept, so you can go back.</span>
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
                <label style="display: flex; align-items: center; gap: 12px; padding: 12px 14px; background: rgba(var(--green), 0.06); border: 1px solid rgba(var(--green), 0.4); border-radius: 8px; cursor: ${isInstalling ? 'not-allowed' : 'pointer'};">
                  <input type="radio" name="cr-version-choice" value="installed" ${isInstalling ? 'disabled' : ''} style="accent-color: var(--primary);">
                  <div style="flex: 1;">
                    <div style="font-weight: 700; font-size: 0.88rem; color: var(--text-strong); display: flex; align-items: center; gap: 8px;">
                      <span>Current Installed Engine: ${esc(window.detectedFullVersion || 'unknown version')}</span>
                      <span class="badge" style="font-size: 0.65rem; background: rgba(var(--green), 0.2); color: var(--success); border: 1px solid rgba(var(--green), 0.5);">INSTALLED</span>
                    </div>
                    <div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 2px;">
                      ${esc(state.chromePath || 'browser_core')}
                    </div>
                  </div>
                </label>
              ` : ''}

              ${state.chromiumListFrom === 'built-in' && versions.length ? '<div class="gc-notes">GitHub could not be reached. This is the list that came with GhostCore; there may be newer versions.</div>' : ''}
              ${loading ? '<div style="padding: 12px; color: var(--text-muted); font-size: 0.85rem; text-align: center;">Loading the list of versions…</div>' : listError ? `<div role="alert" style="padding: 12px; color: var(--danger); border: 1px solid rgba(var(--red), 0.3); border-radius: 8px; font-size: 0.85rem;">The list of versions could not be loaded: ${esc(listError)}</div>` : versions.length === 0 ? `<div style="padding: 12px; color: var(--warning); border: 1px solid rgba(var(--amber), 0.3); background: rgba(var(--amber), 0.05); border-radius: 8px; font-size: 0.85rem; text-align: center;">⚠️ No versions found${state.crAdvancedMode ? ' matching your query' : ''}.</div>` : versions.map((v, i) => `
                <label style="display: flex; align-items: center; gap: 12px; padding: 12px 14px; background: rgba(var(--ink), 0.03); border: 1px solid ${i === 0 && !state.crAdvancedMode ? 'rgba(var(--blue), 0.4)' : 'var(--border-color)'}; border-radius: 8px; cursor: ${isInstalling ? 'not-allowed' : 'pointer'};">
                  <input type="radio" name="cr-version-choice" value="${esc(v.tag || v.version)}" ${i === 0 && !state.chromeAvailable && !state.crAdvancedMode ? 'checked' : ''} ${isInstalling ? 'disabled' : ''} style="accent-color: var(--primary);">
                  <div style="flex: 1;">
                    <div style="font-weight: 700; font-size: 0.88rem; color: var(--text-strong); display: flex; align-items: center; gap: 8px;">
                      <span>${esc(v.label || v.version)}</span>
                      ${i === 0 && !state.crAdvancedMode && state.chromiumListFrom !== 'built-in' ? '<span class="badge badge-active" style="font-size: 0.65rem;">LATEST</span>' : ''}
                    </div>
                    <div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 2px;">
                      Portable standalone x64 release &bull; Isolated to browser_core\\
                    </div>
                  </div>
                </label>
              `).join('')}

              <div style="margin-top: 4px; font-size: 0.82rem; color: var(--text-muted); font-weight: 600;">Advanced Options</div>

              <!-- Option 4: Series -->
              <label style="display: flex; align-items: center; gap: 12px; padding: 12px 14px; background: rgba(var(--ink), 0.03); border: 1px solid var(--border-color); border-radius: 8px; cursor: pointer;">
                <input type="radio" name="cr-version-choice" value="series-trigger" ${isInstalling ? 'disabled' : ''} ${state.crAdvancedMode === 'series' ? 'checked' : ''} style="accent-color: var(--primary);" id="radio-series-trigger">
                <div style="flex: 1;">
                  <div style="font-weight: 700; font-size: 0.88rem; color: var(--text-strong);">Show all versions for a series</div>
                  <div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 2px;">Select a major release (e.g. 158)</div>
                </div>
              </label>
              <div id="series-select-container" style="display: ${state.crAdvancedMode === 'series' ? 'flex' : 'none'}; padding-left: 28px; margin-bottom: 2px; align-items: center; gap: 8px;">
                  <select id="series-select" class="select-field" style="width: auto; padding: 6px 10px; min-width: 120px;">
                      ${(state.availableSeries || []).map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join('')}
                  </select>
                  <button id="btn-fetch-series" class="btn-secondary" ${isInstalling ? 'disabled' : ''} style="padding: 6px 12px; font-size: 0.8rem; border-radius: 4px;">Fetch Versions</button>
              </div>

              <!-- Option 5: Specific -->
              <label style="display: flex; align-items: center; gap: 12px; padding: 12px 14px; background: rgba(var(--ink), 0.03); border: 1px solid var(--border-color); border-radius: 8px; cursor: pointer;">
                <input type="radio" name="cr-version-choice" value="specific-trigger" ${isInstalling ? 'disabled' : ''} ${state.crAdvancedMode === 'specific' ? 'checked' : ''} style="accent-color: var(--primary);" id="radio-specific-trigger">
                <div style="flex: 1;">
                  <div style="font-weight: 700; font-size: 0.88rem; color: var(--text-strong);">Enter a specific version string</div>
                  <div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 2px;">For example 151.0.7922.173</div>
                </div>
              </label>
              <div id="specific-input-container" style="display: ${state.crAdvancedMode === 'specific' ? 'flex' : 'none'}; padding-left: 28px; margin-bottom: 2px; align-items: center; gap: 8px;">
                  <input type="text" id="specific-version-input" class="input-field" value="${esc(state.crSpecificQuery || '')}" placeholder="e.g. 151.0.7922.173" style="width: 200px; padding: 6px 10px;">
                  <button id="btn-fetch-specific" class="btn-secondary" ${isInstalling ? 'disabled' : ''} style="padding: 6px 12px; font-size: 0.8rem; border-radius: 4px;">Fetch</button>
              </div>
            </div>
          </div>

          ${isInstalling ? `
            <div style="background: rgba(var(--blue), 0.06); border: 1px solid rgba(var(--blue), 0.25); border-radius: 8px; padding: 16px;">
              <div style="display: flex; justify-content: space-between; font-size: 0.8rem; margin-bottom: 8px;">
                <span style="color: var(--primary); font-weight: 700;">
                  ${progress.status === 'downloading' ? '📥 Downloading Chromium Portable...' : (progress.status === 'extracting' ? '📦 Extracting Packages...' : '⚡ Initializing...')}
                </span>
                <span style="font-family: var(--font-mono); color: var(--text-strong);">${Number(progress.percent) || 0}%</span>
              </div>
              <div style="width: 100%; height: 8px; background: var(--surface-sunk); border-radius: 4px; overflow: hidden;">
                <div style="height: 100%; width: ${Number(progress.percent) || 0}%; background: var(--fill); transition: width 0.3s ease;"></div>
              </div>
              ${progress.mb_total ? `
                <div style="font-size: 0.72rem; color: var(--text-dim); margin-top: 6px; text-align: right; font-family: var(--font-mono);">
                  ${esc(progress.mb_done)} MB / ${esc(progress.mb_total)} MB
                </div>
              ` : ''}
            </div>
          ` : ''}

          ${isReady ? `
            <div style="background: rgba(var(--green), 0.1); border: 1px solid rgba(var(--green), 0.4); border-radius: 8px; padding: 14px; display: flex; align-items: center; gap: 10px; color: var(--success); font-weight: 700; font-size: 0.85rem;">
              <span>✓</span>
              <span>Portable Chromium installed and ready! You can now launch profiles.</span>
            </div>
          ` : ''}

          ${isError ? `
            <div style="background: rgba(var(--red), 0.1); border: 1px solid rgba(var(--red), 0.4); border-radius: 8px; padding: 14px; color: var(--danger); font-size: 0.82rem;">
              ✕ Installation failed: ${esc(progress.error || 'Unknown error')}
            </div>
          ` : ''}

          <div style="display: flex; justify-content: flex-end; gap: 12px; margin-top: 4px;">
            ${state.previousEngine && !isInstalling ? '<button id="btn-engine-rollback" class="btn-secondary" style="margin-right: auto;" title="The engine from before the last installation takes its place again">Go back to the previous engine</button>' : ''}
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

  // ---- The editor ----------------------------------------------------------------------------------------------------
  // It works on a copy: Cancel really cancels, and what other parts of the page do meanwhile cannot get into it.
  // `template`: what a new profile starts from (see "Templates, and profiles for one visit")
  function gcOpenEditor(profile, template) {
    if (profile) {
      state.editingProfile = copyOf(profile);
    } else {                                                   // (another machine every time, or all profiles made by hand would be the same one)
      const free = template && template.proxy === 'free' ? gcFreeProxies(template.country)[0] : null;
      if (template && template.proxy === 'free' && !free) gcToast(gcNoFree(template.country) + ' Choose one yourself under 3. Network and location.', 'warn');
      state.editingProfile = { customExtensions: [], ...gcProfileFrom(template || null, { name: template ? gcFreeNames(template.name, 1)[0] : 'New Custom Profile', tags: ['Custom', 'Chrome'],
        group: (template && template.group) || gcShownGroup(), proxy: free ? gcProxyFrom(free) : gcDirect() }), isNew: true };
    }
    state.editorTemplate = template ? template.id : '';
    state.modalTest = null;
    state.modalOpen = true;
    state.editStep = 'start';
    renderPopup();
    state.editorAtFirst = gcEditorText();
  }
  // everything typed or chosen, as one text: tells whether something was changed
  function gcEditorText() {
    return JSON.stringify([Array.from(document.querySelectorAll('#gc-popup [id^="modal-"]')).filter(x => 'value' in x && x.id !== 'modal-new-ext-path').map(x => x.type === 'checkbox' ? x.checked : x.value),
      (state.editingProfile || {}).customExtensions || []]);
  }
  function gcCloseEditor() {
    state.modalOpen = false;
    state.editingProfile = null;
    state.modalTest = null;
    renderPopup();
  }

  const gcExtensionRows = list => gcExtensionTicks(list, ref => `class="gc-ext-use" data-ref="${esc(ref)}"`) + list.map((ext, idx) => gcExtensionOf(ext) ? '' : `
    <div class="gc-ext-row">
      <span title="${esc(ext)}">📦 ${esc(gcExtensionName(ext))}</span>
      <button type="button" class="btn-remove-ext" data-idx="${idx}" aria-label="Remove ${esc(ext)}">✕</button>
    </div>`).join('') || '<span style="font-size: 0.75rem; color: var(--text-dim);">No extensions added. GhostCore\'s own protection is always loaded.</span>';

  // Does this address mean this PC or a private network?  (The same rule as is_local_address in proxy_bridge.py, which decides.)
  function gcIsLocalAddress(name) {
    const h = String(name || '').trim().replace(/^\[|\]$/g, '').replace(/\.$/, '').toLowerCase();
    if (!h) return false;
    if (h.includes(':')) return /^(::1?$|fe[89ab]|f[cd]|ff|::ffff:(127|10|192\.168)\.)/.test(h);
    if (/^\d+(\.\d+){3}$/.test(h)) {
      const [a, b] = h.split('.').map(Number);
      return a === 0 || a === 10 || a === 127 || (a === 100 && b >= 64 && b < 128) || (a === 169 && b === 254) || (a === 172 && b >= 16 && b < 32) || (a === 192 && b === 168) || (a >= 224 && a < 240);
    }
    return !h.includes('.') || /\.(localhost|local|localdomain|lan|home|home\.arpa|internal|intranet|corp)$/.test(h);
  }

  // The profile as the editor's controls describe it, or { error } (shown where it belongs).
  function gcReadEditor() {
    const val = id => { const x = el(id); return x ? x.value.trim() : ''; };
    const geo = gcReadGeoControls();
    if (geo.error) return { error: geo.error, where: 'geo' };
    const ip = val('modal-proxy-ip').replace(/^\[|\]$/g, ''), port = val('modal-proxy-port');
    if (ip && !GCProxy.isPort(port)) return { error: port ? `"${port}" is not a port. It must be a number from 1 to 65535.` : 'The proxy needs a port.', where: 'proxy' };
    if (!ip && (port || val('modal-proxy-user') || val('modal-proxy-pass'))) return { error: 'The proxy address is missing. Enter it, or empty the other proxy fields for a direct connection.', where: 'proxy' };
    if (ip && /[\s/@]/.test(ip)) return { error: `"${ip}" is not an address. Enter only the IP address or host name here; type, port and login have their own fields.`, where: 'proxy' };
    const startUrl = val('modal-start-url');
    if (startUrl && !/^https?:\/\/\S+$/i.test(startUrl)) return { error: 'The start page must be a full address, for example https://example.com/', where: 'start' };

    // hardware: what the controls say, passed through the same rules the server applies (it can only change a value the form
    // should not have offered)
    const hw = gcReadHardwareControls();
    gcR().normalizeProfile(hw, gcHost());
    const hardware = { cpuCores: hw.hardware.cpuCores, memoryGb: hw.hardware.memoryGb, webGlVendor: hw.hardware.webGlVendor, webGlRenderer: hw.hardware.webGlRenderer, canvasNoise: hw.hardware.canvasNoise };
    if (hw.hardware.beyondPc === true) hardware.beyondPc = true;

    let proxy = gcDirect();
    if (ip) {
      proxy = { enabled: true, type: val('modal-proxy-type') || 'SOCKS5', ip, port: String(Number(port)), username: val('modal-proxy-user'), password: gcPassword('modal-proxy-pass') };
      // the place of this very proxy (address and port), as far as it is known: just tested here, in the pool, or stored before.  The server looks it up again.
      const key = GCProxy.address(proxy), old = state.editingProfile.proxy || {};
      const source = state.modalTest && state.modalTest.key === key ? state.modalTest
        : state.proxies.find(px => GCProxy.address(px) === key && px.location && px.timezone) || (GCProxy.address(old) === key && old.enabled ? old : null);
      if (source) {
        ['location', 'countryCode', 'country', 'city', 'timezone'].forEach(k => { if (source[k]) proxy[k] = source[k]; });
        proxy.geoFor = key;
        if (source === old) ['locale', 'lat', 'lng'].forEach(k => { if (old[k] !== undefined) proxy[k] = old[k]; });
      }
    }
    Object.assign(proxy, { webrtc: gcR().webrtcMode(val('modal-proxy-webrtc')) }, geo.values);
    if (ip && proxy.type === 'HTTPS' && el('modal-tls-only') && el('modal-tls-only').checked) proxy.tlsOnly = true;
    if (ip && gcIsLocalAddress(ip) && el('modal-private-network') && el('modal-private-network').checked) proxy.privateNetwork = true;
    if (!geo.values.autoGeo) ['lat', 'lng'].forEach(k => { if (geo.values[k] === undefined) delete proxy[k]; });

    // what the editor does not show (tags, seed, start page of an older version ...) stays as it is stored now
    const stored = state.profiles.find(p => p.id === state.editingProfile.id);
    const out = { ...gcSetMemo(stored || state.editingProfile, gcGroupName(val('modal-group'), [state.editingProfile.id]), val('modal-notes')), name: val('modal-name') || 'Custom Profile', os: hw.os, useragent: gcUserAgent(), browser: gcBrowserLabel(),
      resolution: { width: hw.resolution.width, height: hw.resolution.height, dpr: 1 }, hardware: { ...hardware }, proxy, customExtensions: (state.editingProfile.customExtensions || []).slice() };
    if (startUrl) out.startUrl = startUrl; else delete out.startUrl;
    if (el('modal-keep-cache') && !el('modal-keep-cache').checked) out.keepCache = false; else delete out.keepCache;
    out.saver = Object.fromEntries(Object.keys(GC_SAVER).filter(k => el('modal-saver-' + k) && el('modal-saver-' + k).checked).map(k => [k, true]));
    if (!Object.keys(out.saver).length) delete out.saver;
    if (el('modal-automation') && el('modal-automation').checked) out.automationPort = true; else delete out.automationPort;
    if (el('modal-throw-away') && el('modal-throw-away').checked) out.throwAway = true; else delete out.throwAway;
    delete out.isNew;
    if (!out.storage) out.storage = { cookiesCount: 0 };
    return { profile: out };
  }
  function gcShowEditorError(problem) {
    if (problem.where === 'geo') { gcShowGeoError(problem.error); return; }
    gcShowStep(problem.where === 'proxy' ? 'network' : 'start');
    const box = el('modal-error');
    if (box) { box.textContent = problem.error; box.hidden = false; }
  }
  function gcShowStep(step) {
    state.editStep = step;
    document.querySelectorAll('.gc-step-tab').forEach(t => { const on = t.dataset.step === step; t.classList.toggle('active', on); t.setAttribute('aria-selected', on ? 'true' : 'false'); });
    document.querySelectorAll('.gc-step').forEach(st => { st.hidden = st.dataset.step !== step; });
    const body = el('gc-modal-body');
    if (body) body.scrollTop = 0;
  }

  // Close whatever window is open.  Typed text is only thrown away after a question.
  async function gcClosePopup() {
    if (state.modalOpen) {
      if (gcEditorText() !== state.editorAtFirst) {
        const answer = await gcAsk({ title: 'Close without saving?', body: '<p>Your changes to this profile are lost.</p>', buttons: [{ value: 'cancel', label: 'Keep editing' }, { value: 'ok', label: 'Close without saving', kind: 'danger' }] });
        if (!answer) return;
      }
      gcCloseEditor();
      return;
    }
    if (state.chromiumInstallerOpen && gcInstalling()) return;
    if (state.cookieModalProfileId && el('cookie-import-area') && el('cookie-import-area').value.trim()) {
      const answer = await gcAsk({ title: 'Close this window?', body: '<p>The cookies in the box were not imported yet.</p>', buttons: [{ value: 'cancel', label: 'Stay here' }, { value: 'ok', label: 'Close', kind: 'danger' }] });
      if (!answer) return;
    }
    Object.assign(state, { bulkModalOpen: false, bulkTemplate: '', templatesOpen: false, extensionsOpen: false, timetableOpen: false, cookieModalProfileId: null, showSandboxId: null, checkId: null, cliExportProfile: null, cli: null, chromiumInstallerOpen: false });
    renderPopup();
  }

  // ---- What the page's buttons do ------------------------------------------------------------------------------------
  const gcClick = (id, fn) => { const x = el(id); if (x) x.addEventListener('click', fn); };
  const gcEach = (selector, type, fn) => document.querySelectorAll(selector).forEach(x => x.addEventListener(type, e => fn(x, e)));

  function gcGo(nav) {
    state.nav = nav;
    renderPage();
    if (nav === 'proxies') pollProxyHealth();
    if (nav === 'settings') gcLoadSettings();
  }
  function gcQuickRandom() {
    const hw = gcRandomHardware();
    return gcSaveProfiles([gcNewProfile(hw, { name: `${hw.presetName} #${Math.floor(Math.random() * 900 + 100)}`, tags: ['Randomized', 'Chrome'], group: gcShownGroup() })]);
  }

  function bindPage() {
    gcEach('.nav-btn', 'click', btn => { if (btn.dataset.nav) gcGo(btn.dataset.nav); });
    gcClick('btn-lock-now', gcLockNow);
    gcEach('.btn-engine-update', 'click', btn => gcUpdateEngine(btn.dataset.tag, btn.dataset.version));
    gcClick('btn-start-again', gcStartAgain);
    gcClick('btn-backup-settings', () => gcGo('settings'));
    gcClick('btn-engine-later', async () => {
      try { state.engineNews = await gcApi('/api/system/engine-later', { version: state.engineNews.newest.version }); } catch (e) { gcToast(e.message, 'bad'); }
      renderPage();
    });
    if (state.nav === 'settings') bindSettings();

    // Menus: header "more", row actions, proxy export / clean up.  A toggle flips its own flag and closes the others.
    const gcMenuFlags = { more: 'moreMenuOpen', export: 'exportMenuOpen', clean: 'cleanMenuOpen' };
    gcEach('[data-menu-toggle]', 'click', btn => {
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
      renderPage();
    });

    // the list
    const searchInput = el('search-input');
    if (searchInput) searchInput.addEventListener('input', () => { state.searchQuery = searchInput.value; renderPage(); });
    const choose = (list, on) => {
      const ids = new Set(state.selectedProfileIds || []);
      list.forEach(p => { if (on) ids.add(p.id); else ids.delete(p.id); });
      state.selectedProfileIds = Array.from(ids);
      renderPage();
    };
    const selectAllCb = el('select-all-checkbox');
    if (selectAllCb) selectAllCb.addEventListener('change', () => {
      choose(gcShownProfiles(), selectAllCb.checked);
    });
    gcEach('.group-checkbox', 'change', cb => choose(gcShownProfiles().filter(p => gcGroupOf(p) === cb.dataset.group), cb.checked));
    const listGroup = el('list-group'), listSort = el('list-sort');
    if (listGroup) listGroup.addEventListener('change', () => { state.listGroup = listGroup.value; gcRememberList(); renderPage(); });
    if (listSort) listSort.addEventListener('change', () => { state.listSort = listSort.value; gcRememberList(); renderPage(); });
    gcEach('.btn-show-group', 'click', btn => { state.listGroup = gcShownGroup() === btn.dataset.group ? 'all' : 'g:' + btn.dataset.group; gcRememberList(); renderPage(); });
    gcEach('.profile-checkbox', 'change', cb => {
      const ids = new Set(state.selectedProfileIds || []);
      if (cb.checked) ids.add(cb.dataset.id); else ids.delete(cb.dataset.id);
      state.selectedProfileIds = Array.from(ids);
      renderPage();
    });
    const chosen = () => (state.selectedProfileIds || []).slice();
    gcClick('bulk-run-btn', () => gcLaunchMany(chosen()));
    gcClick('bulk-stop-btn', () => chosen().filter(id => state.activeRunningPids[id]).forEach(stopRealChrome));
    gcClick('bulk-proxy-btn', () => gcAssignProxies(chosen()));
    gcClick('bulk-group-btn', () => gcAssignGroup(chosen()));
    gcClick('bulk-extensions-btn', () => gcExtensionsFor(chosen()));
    gcClick('bulk-clone-btn', () => gcCloneProfiles(chosen()));
    gcClick('bulk-fingerprint-btn', () => gcNewFingerprints(chosen()));
    gcClick('bulk-delete-btn', () => gcDeleteProfiles(chosen()));
    gcClick('bulk-clear-btn', () => { state.selectedProfileIds = []; renderPage(); });

    gcEach('.btn-launch-prof', 'click', btn => launchRealChrome(btn.dataset.id));
    gcEach('.btn-show-window', 'click', btn => gcWindows([btn.dataset.id], 'front'));
    gcEach('.btn-launch-anyway', 'click', btn => launchRealChrome(btn.dataset.id, btn.dataset.accept.split(' ')));
    gcEach('.btn-other-proxy', 'click', btn => gcOtherProxy(btn.dataset.id));
    gcEach('.btn-rotate-of', 'click', btn => gcNewAddress(btn.dataset.id));
    gcEach('.btn-stop-prof', 'click', btn => { btn.disabled = true; stopRealChrome(btn.dataset.id); });
    gcEach('.btn-edit-prof', 'click', btn => { const p = state.profiles.find(x => x.id === btn.dataset.id); if (p) gcOpenEditor(p); });
    gcEach('.btn-memo-prof', 'click', btn => gcEditMemo(btn.dataset.id));
    gcEach('.btn-password-prof', 'click', btn => gcProfilePassword(btn.dataset.id));
    gcEach('.btn-clone-prof', 'click', btn => gcCloneProfiles([btn.dataset.id]));
    gcEach('.btn-delete-prof', 'click', btn => gcDeleteProfiles([btn.dataset.id]));
    gcEach('.btn-sandbox-prof', 'click', btn => { state.showSandboxId = btn.dataset.id; renderPopup(); });
    gcEach('#gc-page .btn-check-prof', 'click', btn => gcOpenCheck(btn.dataset.id));
    gcEach('.btn-cookies-prof', 'click', btn => { state.cookieModalProfileId = btn.dataset.id; renderPopup(); });
    gcEach('.btn-export-cli', 'click', async btn => {
      state.cliExportProfile = state.profiles.find(p => p.id === btn.dataset.id);
      state.cli = null;
      renderPopup();
      const id = btn.dataset.id;
      try { state.cli = await gcApi(`/api/profile/prepare-cli?id=${encodeURIComponent(id)}`); } catch (e) { state.cli = { error: e.message }; }
      if (state.cliExportProfile && state.cliExportProfile.id === id) renderPopup();
    });
    gcEach('.dash-proxy-select', 'change', select => {
      const prof = state.profiles.find(p => p.id === select.dataset.id);
      if (!prof) return;
      const c = copyOf(prof), keep = gcProxyChoicesToKeep(prof.proxy), px = state.proxies.find(x => x.id === select.value);
      if (select.value !== 'direct' && !px) return;
      c.proxy = px ? gcProxyFrom(px, keep) : { ...keep, ...gcDirect() };
      gcSaveProfiles([c]).then(failed => { if (!failed && gcIsRunning(c)) gcToast(`"${c.name}" is open and keeps its old connection until you stop and start it again.`, 'info'); });
    });

    // header
    gcClick('btn-create-modal', () => gcOpenEditor(null));
    gcClick('btn-bulk-create-modal', () => { Object.assign(state, { bulkModalOpen: true, bulkTemplate: '' }); renderPopup(); });
    gcClick('btn-quick-random-profile', gcQuickRandom);
    gcClick('btn-throw-away', gcThrowAway);
    gcClick('btn-templates', () => { state.templatesOpen = true; renderPopup(); });
    gcClick('btn-extensions', () => { state.extensionsOpen = true; renderPopup(); });
    gcClick('btn-arrange', gcArrange);
    gcClick('btn-timetable', gcOpenTimetable);
    const listFile = el('btn-import-list-file');
    gcClick('btn-import-list', () => listFile.click());
    if (listFile) listFile.addEventListener('change', () => { const f = listFile.files && listFile.files[0]; listFile.value = ''; if (f) gcImportList(f); });
    gcEach('.btn-keep-prof', 'click', btn => gcKeepProfile(btn.dataset.id));
    gcEach('.btn-template-of', 'click', btn => { const p = state.profiles.find(x => x.id === btn.dataset.id); if (p) gcEditTemplate(null, gcTemplateOf(p)); });
    gcClick('btn-backup-profiles', gcBackup);
    gcClick('btn-restore-profiles-label', () => { const f = el('btn-restore-profiles-file'); if (f) f.click(); });
    gcClick('btn-bin', gcShowBin);
    gcClick('btn-leftovers', gcShowLeftovers);
    gcEach('.btn-move-prof', 'click', btn => gcMoveOut(btn.dataset.id));
    gcClick('btn-move-in', () => { const f = el('btn-move-in-file'); if (f) f.click(); });
    const moveInput = el('btn-move-in-file');
    if (moveInput) moveInput.addEventListener('change', () => { const f = moveInput.files && moveInput.files[0]; moveInput.value = ''; if (f) gcMoveIn(f); });
    const restoreInput = el('btn-restore-profiles-file');
    if (restoreInput) restoreInput.addEventListener('change', () => { const f = restoreInput.files && restoreInput.files[0]; restoreInput.value = ''; if (f) gcRestore(f); });
    gcClick('btn-install-chromium-sidebar', openChromiumInstallerModal);

    // proxies: add
    const pasteArea = el('proxy-paste-area');
    if (pasteArea) pasteArea.addEventListener('input', () => { state.proxyPasteText = pasteArea.value; gcUpdatePasteUi(); });
    const details = el('gc-manual-proxy');
    if (details) details.addEventListener('toggle', () => { state.proxyManualOpen = details.open; });
    const say = (text, bad) => { const s = el('paste-parse-status'); if (s) { s.style.color = bad ? 'var(--danger)' : 'var(--success)'; s.textContent = text; } };
    const addLines = async (text, from) => {
      const lines = text.split(/\r?\n/).map(l => l.trim()).filter(l => l && l[0] !== '#');
      const found = lines.map(GCProxy.parse).filter(Boolean), bad = lines.length - found.length;
      if (!found.length) { gcToast(`No proxy was found in ${from}.`, 'bad'); return false; }
      const done = await gcAddProxies(found);
      if (done) gcToast(`${many(done.fresh, 'proxy', 'proxies')} added${done.same ? `, ${done.same} ${done.same === 1 ? 'was' : 'were'} there already${done.updated ? ` (${done.updated} updated)` : ''}` : ''}${bad ? `, ${many(bad, 'line')} could not be read` : ''}.`, done.fresh || done.updated ? 'ok' : 'info');
      return !!done;
    };
    gcClick('btn-import-all-pasted', async () => {
      const text = state.proxyPasteText || (pasteArea ? pasteArea.value : '');
      if (!gcPasteHints(text).ok) { say(text.trim() ? 'None of these lines is a proxy.' : 'Paste one or more proxies first.', true); return; }
      const lines = text.split(/\r?\n/), left = lines.filter(l => l.trim() && l.trim()[0] !== '#' && !GCProxy.parse(l));
      if (await addLines(text, 'the box')) { state.proxyPasteText = left.join('\n'); renderPage(); }
    });
    gcClick('btn-parse-paste-proxy', () => {
      const first = (pasteArea ? pasteArea.value : '').split('\n').map(l => l.trim()).find(Boolean), px = first && GCProxy.parse(first);
      if (!px) { say(first ? 'The first line is not a proxy.' : 'Paste a proxy first.', true); return; }
      if (details) { details.open = true; state.proxyManualOpen = true; }
      [['px-col-type', px.type], ['px-col-ip', px.ip], ['px-col-port', px.port], ['px-col-user', px.username], ['px-col-pass', px.password]].forEach(([id, v]) => { const x = el(id); if (x) x.value = v; });
      say(`Filled in from ${GCProxy.address(px)}.`);
    });
    gcClick('btn-save-col-proxy', async () => {
      const val = id => { const x = el(id); return x ? x.value.trim() : ''; };
      const host = val('px-col-ip').replace(/^\[|\]$/g, ''), v6 = host.includes(':');
      const px = GCProxy.parse(`${val('px-col-type').toLowerCase()}://${v6 ? '[' + host + ']' : host}:${val('px-col-port')}`);
      if (!px) { gcToast(!host || !val('px-col-port') ? 'Enter the address and the port.' : 'This is not a usable address and port (1 to 65535).', 'bad'); return; }
      Object.assign(px, { username: val('px-col-user'), password: el('px-col-pass').value });
      const done = await gcAddProxies([px]);
      if (!done) return;
      ['px-col-ip', 'px-col-port', 'px-col-user', 'px-col-pass'].forEach(id => { const x = el(id); if (x) x.value = ''; });
      gcToast(done.fresh ? `${GCProxy.address(px)} added.` : `${GCProxy.address(px)} was in the list already${done.updated ? ' and was updated' : ''}.`, done.fresh ? 'ok' : 'info');
    });
    const importTxt = el('btn-import-txt-file');
    if (importTxt) importTxt.addEventListener('change', async () => { const f = importTxt.files && importTxt.files[0]; importTxt.value = ''; if (f) await addLines(await f.text(), `"${f.name}"`); });

    // proxies: list
    const proxySearch = el('proxy-search-input');
    if (proxySearch) proxySearch.addEventListener('input', () => { state.proxySearchQuery = proxySearch.value; renderPage(); });
    gcEach('.btn-px-filter-status', 'click', btn => { state.proxyFilterStatus = btn.dataset.filter || 'all'; renderPage(); });
    gcEach('.btn-px-filter-proto', 'click', btn => { state.proxyFilterProtocol = btn.dataset.proto || 'all'; renderPage(); });
    const proxyOf = btn => state.proxies.find(px => px.id === btn.dataset.id);
    gcEach('.btn-toggle-px-protocol', 'click', btn => {
      const px = proxyOf(btn);
      if (px) gcSaveProxies({ upsert: [{ ...px, type: String(px.type || 'SOCKS5').toUpperCase().startsWith('SOCKS') ? 'HTTP' : 'SOCKS5' }] });
    });
    gcEach('.btn-del-px-row', 'click', async btn => {
      const px = proxyOf(btn);
      if (!px || !await gcSaveProxies({ remove: [px.id] })) return;
      const used = state.profiles.filter(p => p.proxy && p.proxy.enabled && GCProxy.address(p.proxy) === GCProxy.address(px)).length;
      gcToast(`${GCProxy.address(px)} removed from the list.${used ? ` ${many(used, 'profile')} still ${used === 1 ? 'uses' : 'use'} it.` : ''}`, 'info');
    });
    gcEach('.btn-test-px-row', 'click', btn => { const px = proxyOf(btn); if (px) gcTestProxy(px); });
    gcEach('.btn-edit-px', 'click', btn => gcEditProxy(btn.dataset.id));
    gcEach('.btn-rotate-px', 'click', btn => gcNewAddress(btn.dataset.id));
    gcEach('.btn-show-px-group', 'click', btn => { state.proxyGroup = 'g:' + btn.dataset.group; gcRememberProxies(); renderPage(); });
    const order = el('proxy-sort'), one = el('proxy-group');
    if (order) order.addEventListener('change', () => { state.proxySort = order.value; gcRememberProxies(); renderPage(); });
    if (one) one.addEventListener('change', () => { state.proxyGroup = one.value; gcRememberProxies(); renderPage(); });
    gcEach('.btn-reset-traffic', 'click', btn => { const px = proxyOf(btn); if (px) gcResetTraffic({ proxies: [px.id] }, 'Count this proxy from zero again?', `<p><strong>${esc(GCProxy.address(px))}</strong> has used ${esc(gcSize(gcSum(gcTraffic('proxies', px.id).total)))}. This cannot be undone.</p>`); });
    gcClick('btn-test-all-proxies-concurrent', gcTestAllProxies);
    const works = px => { const h = state.proxyHealthMap[px.id]; return h ? h.online : px.latency > 0; };
    const exportList = async (list, name) => {
      const secret = list.some(px => px.password);
      if (secret && !await gcAsk({ title: 'Export proxies', body: `<p>${many(list.length, 'proxy', 'proxies')}, one per line: <code>socks5://user:password@host:port</code>.</p><p class="gc-ask-hint">The file holds the proxy logins in plain text. Keep it to yourself.</p>`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Save the file', kind: 'primary' }] })) return;
      try { gcDownload(`${name}_${gcStamp()}.txt`, (await gcApi('/api/proxies/export', { ids: list.map(px => px.id) })).text); } catch (e) { gcToast(e.message, 'bad'); }
    };
    gcClick('btn-export-txt-file', () => { if (state.proxies.length) exportList(state.proxies, 'proxies'); else gcToast('There are no proxies to export.', 'info'); });
    gcClick('btn-export-working-proxies', () => { const list = state.proxies.filter(works); if (list.length) exportList(list, 'working_proxies'); else gcToast('No proxy has passed a test yet. Choose "Test all proxies" first.', 'info'); });
    gcClick('btn-purge-dead-proxies', async () => {
      const dead = state.proxies.filter(px => { const h = state.proxyHealthMap[px.id]; return h && !h.online; });
      if (!dead.length) { gcToast('No proxy failed its last test. Choose "Test all proxies" to check them now.', 'info'); return; }
      const answer = await gcAsk({ title: `Remove ${many(dead.length, 'proxy', 'proxies')}?`, body: `<p>They did not work in their last test. A proxy can also be down for a short time.</p>`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Remove them', kind: 'danger' }] });
      if (answer && await gcSaveProxies({ remove: dead.map(px => px.id) })) gcToast(`${many(dead.length, 'proxy', 'proxies')} removed.`);
    });
    gcClick('btn-delete-all-proxies', async () => {
      if (!state.proxies.length) return;
      const answer = await gcAsk({ title: `Delete all ${state.proxies.length} proxies?`, body: '<p>The list is emptied. Profiles that use one of them keep their own copy.</p>',
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Delete all', kind: 'danger' }] });
      if (answer && await gcSaveProxies({ remove: state.proxies.map(px => px.id) })) state.proxyHealthMap = {};
    });
  }

  // ---- What the open window's buttons do -----------------------------------------------------------------------------
  function bindPopup() {
    ['close-sandbox', 'close-check', 'close-cli-modal', 'close-cookie-modal', 'close-bulk-modal', 'close-bulk-modal-btn', 'close-chromium-modal', 'cancel-chromium-modal-btn'].forEach(id => gcClick(id, () => {
      Object.assign(state, { bulkModalOpen: false, cookieModalProfileId: null, showSandboxId: null, checkId: null, cliExportProfile: null, cli: null, chromiumInstallerOpen: false });
      renderPopup();
    }));
    gcEach('#gc-popup .btn-check-prof', 'click', btn => gcOpenCheck(btn.dataset.id));
    gcClick('btn-check-start', () => gcStartCheck(state.checkId));
    gcClick('btn-check-stop', async () => { el('btn-check-stop').disabled = true; try { await gcApi('/api/profiles/check/stop', {}); } catch (e) { gcToast(e.message, 'bad'); } });
    gcClick('btn-check-report', gcReport);
    if (state.modalOpen) bindEditor();
    if (state.cliExportProfile) bindCli();
    if (state.cookieModalProfileId) bindCookies();
    if (state.bulkModalOpen) bindBulkCreate();
    if (state.templatesOpen) bindTemplates();
    if (state.extensionsOpen) bindExtensions();
    if (state.timetableOpen) bindTimetable();
    if (state.chromiumInstallerOpen) bindInstaller();
  }

  function bindCli() {
    const area = el('cli-cmd-textarea'), tabs = { cmd: el('tab-cli-cmd'), powershell: el('tab-cli-ps') };
    if (!area || !state.cli) return;
    Object.keys(tabs).forEach(kind => { if (tabs[kind]) tabs[kind].addEventListener('click', () => {
      area.value = state.cli[kind];
      Object.keys(tabs).forEach(k => { tabs[k].className = k === kind ? 'btn-primary' : 'btn-secondary'; });
    }); });
    gcClick('copy-cli-btn', async () => {
      area.select();
      try { await navigator.clipboard.writeText(area.value); gcToast('The command was copied.'); } catch (e) { gcToast('The browser did not allow copying. The text is selected: press Ctrl+C.', 'info'); }
    });
    gcClick('download-cli-bat-btn', () => { window.location.href = `/api/profile/download-launcher?id=${encodeURIComponent(state.cliExportProfile.id)}`; });
  }

  function bindEditor() {
    gcEach('.gc-step-tab', 'click', tab => gcShowStep(tab.dataset.step));
    gcClick('close-modal', gcCloseEditor);
    gcClick('close-modal-btn', gcCloseEditor);
    document.querySelectorAll('#gc-modal-body input, #gc-modal-body select, #gc-modal-body textarea').forEach(x => x.addEventListener('input', () => { const box = el('modal-error'); if (box) box.hidden = true; }));

    // proxy: choose from the pool, first working one, test
    const quick = el('modal-quick-proxy-select');
    if (quick) quick.addEventListener('change', () => {
      const px = quick.value === 'direct' ? { type: el('modal-proxy-type').value } : state.proxies.find(x => x.id === quick.value);
      if (!px) return;
      [['modal-proxy-type', px.type || 'SOCKS5'], ['modal-proxy-ip', px.ip || ''], ['modal-proxy-port', px.port || ''], ['modal-proxy-user', px.username || '']].forEach(([id, v]) => { const x = el(id); if (x) x.value = v; });
      gcSetPassword('modal-proxy-pass', px.password);
      if (el('modal-tls-only')) el('modal-tls-only').checked = px.tlsOnly === true;
      privateRow();
      gcPaintGeoControls();
    });
    gcClick('btn-auto-match-proxy', () => {
      const good = state.proxies.find(px => (state.proxyHealthMap[px.id] || {}).online);
      if (!good) { gcToast(state.proxies.length ? 'No saved proxy has passed a test yet. Test them on the Proxies page first.' : 'There are no saved proxies yet. Add some on the Proxies page.', 'info'); return; }
      quick.value = good.id;
      quick.dispatchEvent(new Event('change'));
    });
    if (el('modal-proxy-pass')) gcBindPassword('modal-proxy-pass', 'modal-proxy-user');
    const proxyIp = el('modal-proxy-ip'), privateRow = () => {
      if (el('modal-private-row')) el('modal-private-row').hidden = !gcIsLocalAddress(proxyIp.value);
      if (el('modal-tls-row')) el('modal-tls-row').hidden = el('modal-proxy-type').value !== 'HTTPS';
    };
    if (el('modal-proxy-type')) el('modal-proxy-type').addEventListener('change', privateRow);
    if (proxyIp) proxyIp.addEventListener('input', privateRow);
    if (proxyIp) proxyIp.addEventListener('paste', e => {      // a whole line pasted into the address field fills all fields
      const px = GCProxy.parse((e.clipboardData || window.clipboardData).getData('text'));
      if (!px) return;
      e.preventDefault();
      [['modal-proxy-type', px.type], ['modal-proxy-ip', px.ip], ['modal-proxy-port', px.port], ['modal-proxy-user', px.username]].forEach(([id, v]) => { el(id).value = v; });
      gcSetPassword('modal-proxy-pass', px.password);
      privateRow();
      gcPaintGeoControls();
    });
    const testBtn = el('btn-test-modal-proxy');
    if (testBtn) testBtn.addEventListener('click', async () => {
      const box = el('proxy-test-result'), val = id => el(id).value.trim();
      const paint = (kind, text) => { const c = { ok: 'var(--success)', bad: 'var(--danger)', wait: 'var(--primary)' }[kind]; box.style.display = 'block'; box.style.border = `1px solid ${c}`; box.style.color = c; box.textContent = text; };
      const px = { type: val('modal-proxy-type'), ip: val('modal-proxy-ip'), port: val('modal-proxy-port'), username: val('modal-proxy-user'), password: gcPassword('modal-proxy-pass'), tlsOnly: val('modal-proxy-type') === 'HTTPS' && el('modal-tls-only').checked };
      if (!px.ip || !px.port) { paint('bad', 'Enter the address and the port first.'); return; }
      testBtn.disabled = true;
      paint('wait', 'Testing: reaching the proxy, logging in, opening a website through it...');
      try {
        const r = await gcApi('/api/proxy/test', px);
        if (r.success) {
          state.modalTest = { key: GCProxy.address(px), location: r.placeOf === 'unknown' ? '' : r.location, countryCode: r.countryCode, country: r.country, city: r.city, timezone: r.placeOf === 'unknown' ? '' : r.timezone };
          if (r.typeChanged && el('modal-proxy-type')) el('modal-proxy-type').value = r.detectedType;
        }
        if (el('proxy-test-result') === box) paint(r.success ? 'ok' : 'bad', gcTestSentence(r));
      } catch (e) {
        paint('bad', e.message);
      }
      testBtn.disabled = false;
    });

    // ---- Hardware editor: GPU, threads, RAM, screen, system and User-Agent always describe one machine -------------------
    const gpuSelect = el('modal-gpu'), devicePresetSelect = el('modal-device-preset'), modalOsSelect = el('modal-os');
    const modalCpuSelect = el('modal-cpu'), modalRamSelect = el('modal-ram'), modalResSelect = el('modal-res-preset');

    const refreshCoherence = () => {
      const box = el('modal-coherence'), cur = gcReadHardwareControls(), now = el('modal-beyond-now');
      if (box && gpuSelect) box.innerHTML = gcCoherenceHtml(cur);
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
      const vendorIn = el('modal-webgl-vendor'), rendererIn = el('modal-webgl-renderer'), uaIn = el('modal-ua');
      if (vendorIn) vendorIn.value = cur.gpu.vendor;
      if (rendererIn) rendererIn.value = cur.gpu.renderer;
      if (uaIn) uaIn.value = gcUserAgent();
      refreshCoherence();
    };
    const currentSelection = () => {
      const wh = (modalResSelect.value || '1920x1080').split('x').map(Number);
      return { gpu: gcR().gpuByKey(gpuSelect.value), cores: parseInt(modalCpuSelect.value, 10), ram: parseInt(modalRamSelect.value, 10), panel: wh, os: modalOsSelect.value };
    };

    const beyondBox = el('modal-beyond');
    if (beyondBox) {
      beyondBox.addEventListener('change', () => {
        // new limits: rebuild the machine list and every option list; values that are no longer allowed snap to the nearest one
        if (devicePresetSelect && devicePresetSelect.firstElementChild) devicePresetSelect.innerHTML = devicePresetSelect.firstElementChild.outerHTML + gcPresetOptionsHtml();
        const label = el('modal-preset-label');
        if (label) label.textContent = gcPresetLabel(beyondBox.checked ? 'selectable' : 'possible on this PC');
        paintHardware(currentSelection());
      });
    }
    if (gpuSelect) {
      gpuSelect.addEventListener('change', () => paintHardware(currentSelection()));
      [modalCpuSelect, modalRamSelect, modalResSelect, modalOsSelect].forEach(x => { if (x) x.addEventListener('change', refreshCoherence); });
    }

    const fromTemplate = el('gc-editor-template');
    if (fromTemplate) fromTemplate.addEventListener('change', async () => {
      const typed = gcEditorText() !== state.editorAtFirst;
      if (typed && !await gcAsk({ title: 'Fill the form again?', body: '<p>What you have changed in this window so far is replaced.</p>', buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Fill it again', kind: 'primary' }] })) {
        fromTemplate.value = state.editorTemplate;
        return;
      }
      gcOpenEditor(null, gcTemplate(fromTemplate.value));
    });
    let lastAutoName = null;
    if (devicePresetSelect) {
      devicePresetSelect.addEventListener('change', (e) => {
        const R = gcR(), item = R.presetById(e.target.value);
        if (!item) return;
        const hw = R.profileFromPreset(item, gcHost());
        paintHardware({ gpu: R.gpuByKey(item.gpu), cores: hw.hardware.cpuCores, ram: hw.hardware.memoryGb, panel: [hw.resolution.width, hw.resolution.height], os: hw.os });
        const nameInput = el('modal-name');
        if (nameInput && (!nameInput.value || nameInput.value === 'New Custom Profile' || nameInput.value === lastAutoName)) {
          nameInput.value = lastAutoName = R.presetName(item, gcHost());
        }
      });
    }
    // Inside the editor: one Randomize action. It picks a machine this PC can claim and a RAM size and screen that machine comes with.
    gcClick('btn-modal-randomize-footer', () => {
      const R = gcR(), hw = gcRandomHardware();
      paintHardware({ gpu: R.gpuSpec(hw.hardware.webGlVendor, hw.hardware.webGlRenderer), cores: hw.hardware.cpuCores, ram: hw.hardware.memoryGb, panel: [hw.resolution.width, hw.resolution.height], os: hw.os });
      gcToast('Another machine was chosen. Look at it under 2. Hardware; it is stored when you save.', 'info');
    });

    if (el('modal-auto-match-geo')) {
      ['modal-auto-match-geo', 'modal-lat', 'modal-lng', 'modal-languages', 'modal-proxy-ip'].forEach(id => {
        const x = el(id);
        if (x) x.addEventListener(id === 'modal-auto-match-geo' ? 'change' : 'input', gcPaintGeoControls);
      });
      gcPaintGeoControls();
    }

    if (el('modal-canvas')) el('modal-canvas').addEventListener('change', e => { el('modal-canvas-says').textContent = gcNoiseSays(e.target.value !== 'Real'); });

    // extensions: only their list is redrawn, everything else in the editor stays as it is
    const extensions = state.editingProfile.customExtensions || (state.editingProfile.customExtensions = []);
    const paintExtensions = () => {
      el('modal-custom-exts-list').innerHTML = gcExtensionRows(extensions);
      gcEach('.btn-remove-ext', 'click', btn => { extensions.splice(Number(btn.dataset.idx), 1); paintExtensions(); });
      gcEach('.gc-ext-use', 'change', box => { const at = extensions.indexOf(box.dataset.ref); if (box.checked && at < 0) extensions.push(box.dataset.ref); else if (!box.checked && at >= 0) extensions.splice(at, 1); });
    };
    paintExtensions();
    const addExtension = async () => {
      const input = el('modal-new-ext-path'), ref = await gcAddExtension(input.value, el('btn-add-custom-ext'));
      if (!ref || !el('modal-custom-exts-list')) return;
      if (!extensions.includes(ref)) extensions.push(ref);
      input.value = '';
      paintExtensions();
    };
    gcClick('btn-add-custom-ext', addExtension);
    const extInput = el('modal-new-ext-path');
    if (extInput) extInput.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); addExtension(); } });

    // save, clone
    const save = el('save-modal-btn');
    if (save) save.addEventListener('click', async () => {
      const read = gcReadEditor();
      if (read.error) { gcShowEditorError(read); return; }
      const isNew = !!state.editingProfile.isNew, wasRunning = gcIsRunning(read.profile), t = isNew ? gcTemplate(state.editorTemplate) : null;
      if (t && t.proxy === 'free' && !read.profile.proxy.enabled) {
        const answer = await gcAsk({ title: 'Save it without a proxy?', body: `<p>The template "${esc(t.name)}" gives its profiles a proxy, and this one has none. Websites will see the address of this PC.</p>`,
          buttons: [{ value: 'cancel', label: 'Choose a proxy' }, { value: 'ok', label: 'Save without a proxy', kind: 'danger' }] });
        if (!answer) { gcShowStep('network'); return; }
      }
      save.disabled = true;
      save.textContent = 'Saving...';
      const failed = await gcSaveProfiles([read.profile], { position: isNew ? 'end' : 'start', quiet: true });
      if (!failed) {
        gcCloseEditor();
        if (wasRunning) gcToast('Saved. The open browser keeps its old settings until you stop and start the profile.', 'info');
        return;
      }
      if (el('save-modal-btn') === save) {               // the window stays open with everything in it
        save.disabled = false;
        save.textContent = 'Save Profile Configuration';
        const box = el('modal-error');
        box.textContent = 'Not saved: ' + failed;
        box.hidden = false;
      }
    });
    gcClick('clone-modal-btn', async () => {
      const read = gcReadEditor();
      if (read.error) { gcShowEditorError(read); return; }
      const clone = gcCloneOf(read.profile);
      const failed = await gcSaveProfiles([clone], { position: 'end', quiet: true });
      if (failed) { const box = el('modal-error'); if (box) { box.textContent = 'Not cloned: ' + failed; box.hidden = false; } return; }
      gcCloseEditor();
      gcToast(`"${clone.name}" was created: same settings and proxy, but no cookies${gcNoise(clone) ? ' and a canvas pattern of its own' : ''}.`);
    });
  }

  function bindCookies() {
    const id = state.cookieModalProfileId, zone = el('cookie-dropzone'), input = el('cookie-file-input'), badge = el('cookie-file-badge'), area = el('cookie-import-area');
    if (!zone) return;
    const label = text => { badge.style.display = 'inline-flex'; badge.textContent = text; };
    const take = async file => { if (file) { area.value = await file.text(); label(`Loaded ${file.name} (${(file.size / 1024).toFixed(1)} KB)`); } };
    zone.addEventListener('click', () => input.click());
    zone.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
    input.addEventListener('click', e => e.stopPropagation());
    input.addEventListener('change', () => take(input.files && input.files[0]));
    const mark = on => { zone.style.borderColor = on ? 'var(--primary)' : 'rgba(var(--blue), 0.35)'; zone.style.background = on ? 'rgba(var(--blue), 0.12)' : 'rgba(var(--blue), 0.03)'; };
    zone.addEventListener('dragover', e => { e.preventDefault(); mark(true); });
    ['dragleave', 'dragend'].forEach(t => zone.addEventListener(t, () => mark(false)));
    zone.addEventListener('drop', e => { e.preventDefault(); mark(false); take(e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]); });
    gcClick('btn-paste-clipboard-cookies', async () => {
      try { const text = await navigator.clipboard.readText(); if (text) { area.value = text; label(`Pasted ${(text.length / 1024).toFixed(1)} KB from the clipboard`); } }
      catch (e) { gcToast('The browser did not allow reading the clipboard. Click into the box and press Ctrl+V.', 'info'); area.focus(); }
    });
    gcClick('btn-clear-cookie-textarea', () => { area.value = ''; badge.style.display = 'none'; });

    const message = (text, bad) => { const box = el('cookie-modal-msg'); if (!box) return; box.style.display = 'block'; box.style.background = bad ? 'rgba(var(--red), 0.12)' : 'rgba(var(--green), 0.12)'; box.style.color = bad ? 'var(--danger)' : 'var(--success)'; box.textContent = text; };
    const list = el('cookie-sites'), search = el('cookie-site-search'), importBtn = el('btn-import-cookies'), exportBtn = el('btn-export-cookies'), clearBtn = el('btn-clear-cookies');
    let sites = null, chosen = new Set();                      // null: not known yet, or not to be had
    const paint = problem => {
      if (!list.isConnected) return;
      const all = sites || [], word = search.value.trim().toLowerCase(), shown = all.filter(s => s.site.includes(word)), n = all.reduce((sum, s) => sum + s.count, 0);
      el('cookie-count').textContent = sites ? (n ? `${many(n, 'cookie')} of ${many(all.length, 'website')}` : 'No cookies yet') : problem ? '' : 'Looking…';
      list.innerHTML = problem ? `<span>${esc(problem)}</span>` : !sites ? '<span class="gc-ask-hint">Reading the cookies…</span>' : !n ? '<span class="gc-ask-hint">Websites put cookies here when you open them, or you import some.</span>'
        : shown.map(s => `<label class="gc-ask-check"><input type="checkbox" value="${esc(s.site)}" ${chosen.has(s.site) ? 'checked' : ''}> <span class="gc-cookie-site">${esc(s.site)}</span><span class="gc-ask-hint" title="${s.session ? `${s.session} of them end when the browser is closed` : ''}">${s.count}</span></label>`).join('') || '<span class="gc-ask-hint">No website with this name.</span>';
      list.querySelectorAll('input').forEach(box => box.addEventListener('change', () => { if (box.checked) chosen.add(box.value); else chosen.delete(box.value); buttons(); }));
      buttons();
    };
    const buttons = () => {
      const what = chosen.size === 1 ? Array.from(chosen)[0] : chosen.size ? `${chosen.size} websites` : 'all';
      exportBtn.textContent = `Export ${what}`;
      clearBtn.textContent = `Delete ${what}…`;
      exportBtn.disabled = clearBtn.disabled = !!sites && !sites.length;
    };
    const now = found => {
      if (!Array.isArray(found)) return;
      sites = found;
      chosen = new Set(Array.from(chosen).filter(s => sites.some(x => x.site === s)));
      const prof = state.profiles.find(p => p.id === id);
      if (prof) prof.storage = { ...(prof.storage || {}), cookiesCount: sites.reduce((sum, s) => sum + s.count, 0) };
      paint();
    };
    search.addEventListener('input', () => paint());
    paint();
    gcApi(`/api/profiles/cookies/sites?id=${encodeURIComponent(id)}`).then(data => now(data.sites), e => paint(e.message));

    const busy = (btn, text, work) => async () => {
      btn.disabled = true; btn.textContent = text;
      try { await work(); } catch (e) { message(e.message, true); }
      if (!btn.isConnected) return;
      btn.disabled = false; importBtn.textContent = 'Import';
      buttons();
    };
    importBtn.addEventListener('click', busy(importBtn, 'Importing…', async () => {
      const mode = document.querySelector('input[name="cookie-mode"]:checked').value, there = (sites || []).reduce((sum, s) => sum + s.count, 0);
      if (!area.value.trim()) { message('Choose a file or paste cookies first.', true); return; }
      if (mode === 'all' && there && !await gcAsk({ title: 'Replace all cookies?', body: `<p>The profile has ${many(there, 'cookie')} of ${many(sites.length, 'website')}. After the import only the ones from the file are left.</p>`, buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Replace all', kind: 'danger' }] })) return;
      const data = await gcApi('/api/profiles/cookies/import', { id, cookies: area.value.trim(), mode });
      if (!data.success) { message(data.error || 'The cookies could not be imported.', true); return; }
      if (!data.count && !data.failed) { message('No cookies were found in this text. JSON and Netscape cookies.txt are understood.', true); return; }
      const notes = [];
      if (data.removed) notes.push(`${many(data.removed, 'older cookie')} removed`);
      if (data.failed) notes.push(`${data.failed} could not be imported${data.errors && data.errors.length ? ' (' + data.errors.slice(0, 2).join('; ') + ')' : ''}`);
      if (data.persistedSession) notes.push(`${many(data.persistedSession, 'session cookie')} had no end date and ${data.persistedSession === 1 ? 'was' : 'were'} saved for one year`);
      message(`Imported ${many(data.count, 'cookie')} into the profile.` + (notes.length ? ' Note: ' + notes.join('; ') + '.' : ''), !!data.failed);
      now(data.sites);
      area.value = '';
      badge.style.display = 'none';
    }));
    exportBtn.addEventListener('click', busy(exportBtn, 'Exporting…', async () => {
      const some = Array.from(chosen);
      const data = await gcApi(`/api/profiles/cookies/export?id=${encodeURIComponent(id)}${some.length ? `&sites=${encodeURIComponent(some.join(','))}` : ''}`);
      if (data.success === false) { message('The cookies could not be exported: ' + (data.error || 'unknown reason'), true); return; }
      const cookies = data.cookies || [];
      if (!cookies.length) { message('This profile has no cookies yet.', true); return; }
      const clean = String(data.profileName || 'profile').trim().replace(/[^a-zA-Z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'profile';
      gcDownload(`cookies_${clean}_${some.length === 1 ? some[0].replace(/[^a-z0-9.-]+/g, '_') + '_' : ''}${id}.json`, JSON.stringify(cookies, null, 2), 'application/json');
      message(`${many(cookies.length, 'cookie')} exported. Whoever has this file is logged in to ${some.length === 1 ? some[0] : 'these websites'}: keep it to yourself.`);
    }));
    clearBtn.addEventListener('click', async () => {
      const some = Array.from(chosen).sort();
      const answer = await gcAsk({ title: some.length ? `Delete the cookies of ${some.length === 1 ? some[0] : `${some.length} websites`}?` : 'Delete all cookies of this profile?',
        body: `<p>The profile is logged out ${some.length ? `of ${some.slice(0, 8).map(s => `<strong>${esc(s)}</strong>`).join(', ')}${some.length > 8 ? ` and ${some.length - 8} more` : ''}` : 'everywhere'}. This cannot be undone.</p>`,
        buttons: [{ value: 'cancel', label: 'Cancel' }, { value: 'ok', label: 'Delete them', kind: 'danger' }] });
      if (answer) await busy(clearBtn, 'Deleting…', async () => {
        const data = some.length ? await gcApi('/api/profiles/cookies/delete', { id, sites: some }) : await gcApi('/api/profiles/cookies/clear', { id });
        if (data.success === false) { message('The cookies could not be deleted: ' + (data.error || 'unknown reason'), true); return; }
        now(some.length ? data.sites : []);
        message(some.length ? `${many(data.deleted, 'cookie')} deleted.` : 'All cookies were deleted.');
      })();
    });
  }

  function bindBulkCreate() {
    const mode = el('bulk-proxy-mode');
    const showCustom = () => { el('bulk-custom-proxies-wrap').style.display = mode.value === 'custom' ? 'block' : 'none'; };
    if (mode) mode.addEventListener('change', showCustom);
    const template = el('bulk-template');
    const follow = () => {                               // the template fills in what this window asks for too; it can still be changed here
      const t = gcTemplate(template.value);
      state.bulkTemplate = template.value;
      el('bulk-template-about').textContent = t ? gcTemplateWords(t) : '';
      el('bulk-error').hidden = true;
      if (!t) return;
      el('bulk-category').value = t.machine || 'all';
      if (t.group) el('bulk-group').value = t.group;
      if (t.proxy === 'free') gcChooseFree(mode, `free:${t.country}`); else mode.value = 'direct';
      if (t.proxy === 'free' && !gcFreeProxies(t.country).length) { el('bulk-error').textContent = gcNoFree(t.country); el('bulk-error').hidden = false; }
      showCustom();
    };
    if (template) { template.addEventListener('change', follow); follow(); }
    const go = el('btn-submit-bulk-create');
    if (go) go.addEventListener('click', async () => {
      const count = Math.min(50, Math.max(1, parseInt(el('bulk-count').value, 10) || 5)), category = el('bulk-category').value || 'all', group = gcGroupName(el('bulk-group').value);
      const problem = text => { const box = el('bulk-error'); box.textContent = text; box.hidden = !text; };
      let pool = [];
      const t = template ? gcTemplate(template.value) : null;
      if (mode.value === 'pool') pool = state.proxies;
      if (mode.value.startsWith('free:')) {
        pool = gcFreeProxies(mode.value.slice(5));
        if (pool.length < count) { problem(pool.length ? `Only ${many(pool.length, 'free proxy', 'free proxies')} ${pool.length === 1 ? 'is' : 'are'} left. Create ${pool.length}, or choose another assignment.` : gcNoFree(mode.value.slice(5))); return; }
      }
      if (mode.value === 'custom') {
        const lines = el('bulk-custom-proxies-area').value.split(/\r?\n/).map(l => l.trim()).filter(Boolean);
        pool = lines.map(GCProxy.parse).filter(Boolean);
        if (!pool.length || pool.length < lines.length) { problem(pool.length ? `Line ${lines.findIndex(l => !GCProxy.parse(l)) + 1} is not a proxy.` : 'Paste at least one proxy, or choose another assignment.'); return; }
      }
      go.disabled = true;
      go.textContent = 'Creating...';
      const made = [], names = t ? gcFreeNames(t.name, count) : [];
      for (let i = 0; i < count; i++) {
        const one = gcProfileFrom(t && { ...t, machine: '' }, { name: names[i], category: category === 'all' ? null : category, group, proxy: pool.length ? gcProxyFrom(pool[i % pool.length]) : gcDirect() });
        one.tags = ['Bulk', one.os.split(' ')[0]];
        made.push(one);
      }
      const failed = await gcSaveProfiles(made, { quiet: true });
      if (failed) { go.disabled = false; go.textContent = '⚡ Generate Profiles'; problem('Not saved: ' + failed); return; }
      Object.assign(state, { bulkModalOpen: false, bulkTemplate: '' });
      renderPopup();
      gcToast(`${many(count, 'profile')} created.`);
    });
  }

  function bindInstaller() {
    const start = el('btn-start-chromium-install');
    if (start) start.addEventListener('click', async () => {
      const checked = document.querySelector('input[name="cr-version-choice"]:checked'), version = checked ? checked.value : '';
      if (version === 'installed') { state.chromiumInstallerOpen = false; renderPopup(); return; }
      if (!version || version === 'series-trigger' || version === 'specific-trigger') return;
      await gcInstallEngine(version);
    });
    gcClick('btn-engine-rollback', async () => {
      try {
        const data = await gcApi('/api/system/engine-rollback', {});
        state.chromiumInstallProgress = null;
        await gcEngineChanged();
        gcToast(`The engine from before is back: ${data.version}.`);
        renderPopup();
      } catch (e) {
        state.chromiumInstallProgress = { status: 'error', error: e.message };
        renderPopup();
      }
    });

    // Radio toggle logic
    gcEach('input[name="cr-version-choice"]', 'change', radio => {
      const val = radio.value, series = el('series-select-container'), specific = el('specific-input-container'), btn = el('btn-start-chromium-install');
      if (series) series.style.display = val === 'series-trigger' ? 'flex' : 'none';
      if (specific) specific.style.display = val === 'specific-trigger' ? 'flex' : 'none';
      if (!btn) return;
      const search = val === 'series-trigger' || val === 'specific-trigger';
      btn.textContent = val === 'installed' ? 'Keep Installed Version' : search ? 'Select a Version First' : '📥 Install Selected Version';
      btn.disabled = search;
    });
    gcClick('btn-fetch-series', () => { const v = el('series-select').value; if (v) { state.crAdvancedMode = 'series'; gcLoadVersions('?series=' + encodeURIComponent(v)); } });
    const askSpecific = () => { const v = el('specific-version-input').value.trim(); if (v) { state.crAdvancedMode = 'specific'; state.crSpecificQuery = v; gcLoadVersions('?query=' + encodeURIComponent(v)); } };
    gcClick('btn-fetch-specific', askSpecific);
    const specificInput = el('specific-version-input');
    if (specificInput) specificInput.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); askSpecific(); } });
  }

  // ---- Keys, and finding things (Ctrl+K) --------------------------------------------------------------------------------
  // Single letters only count when nobody is typing and no window is open; the Settings page switches them off.  None of them deletes or stops anything.
  const GC_KEYS = [['Ctrl+K', 'Find a profile or a command, Enter does it'], ['/', 'Search in the list'], ['1  2  3', 'Profiles, Proxies, Settings'], ['N', 'New profile'], ['T', 'Throw-away profile'], ['A', 'Select all shown profiles'],
    ['L', 'Launch the selected ones'], ['W', 'Arrange the open windows'], ['Esc', 'Close a window, or clear the selection'], ['?', 'This list']];
  const gcKeysOn = () => { try { return localStorage.getItem('ghostcore-keys') !== 'off'; } catch (e) { return true; } };
  const gcShowKeys = () => gcAsk({ title: 'Keys', body: `<dl class="gc-keys">${GC_KEYS.map(([k, what]) => `<dt>${k.split('  ').map(x => `<kbd>${x}</kbd>`).join(' ')}</dt><dd>${what}</dd>`).join('')}</dl>`, buttons: [{ value: 'cancel', label: 'Close' }] });
  const gcCommands = () => {
    const open = gcOpenIds(), dark = document.documentElement.dataset.theme === 'dark';
    return [['New profile', () => gcOpenEditor(null)], ['Quick random profile', gcQuickRandom], ['Throw-away profile…', gcThrowAway],
      ['Create many…', () => { Object.assign(state, { bulkModalOpen: true, bulkTemplate: '' }); renderPopup(); }], ['Templates…', () => { state.templatesOpen = true; renderPopup(); }], ['Extensions…', () => { state.extensionsOpen = true; renderPopup(); }],
      ['Timetable…', gcOpenTimetable],
      open.length > 1 && ['Arrange the open windows…', gcArrange], open.length > 1 && [`Bring the ${open.length} open windows forward`, () => gcWindows(open, 'front')], ['Go to Profiles', () => gcGo('profiles')], ['Go to Proxies', () => gcGo('proxies')],
      ['Go to Settings', () => gcGo('settings')], ['Back up all profiles…', gcBackup], ['Recycle bin…', gcShowBin], [dark ? 'Light look' : 'Dark look', () => { window.GC_LOOK.set(dark ? 'light' : 'dark'); if (state.nav === 'settings') renderPage(); }],
      state.hasPassword && ['Lock the dashboard', gcLockNow], ['Keys…', gcShowKeys]].filter(Boolean).map(([name, run]) => ({ name, run, about: '' }));
  };
  function gcFind() {
    if (el('gc-find')) return;
    const before = document.activeElement, shade = document.createElement('div');
    shade.className = 'gc-ask-shade gc-find-shade';
    shade.innerHTML = `<div class="gc-find glass-panel" role="dialog" aria-modal="true" aria-label="Find a profile or a command">
        <input type="text" id="gc-find" class="input-field" role="combobox" aria-expanded="true" aria-controls="gc-find-list" aria-autocomplete="list" autocomplete="off" spellcheck="false" placeholder="Name of a profile, or a command">
        <ul id="gc-find-list" role="listbox" aria-label="Found"></ul>
        <p class="gc-ask-hint"><kbd>Enter</kbd> launches a profile, or shows its window when it is open. <kbd>Shift+Enter</kbd> edits it.</p></div>`;
    document.body.appendChild(shade);
    const input = shade.querySelector('input'), list = shade.querySelector('ul');
    let found = [], at = 0;
    const done = () => { shade.remove(); if (before && before.isConnected && before.focus) before.focus(); };
    const paint = () => {
      const words = input.value.toLowerCase().split(/\s+/).filter(Boolean), fits = text => words.every(w => text.toLowerCase().includes(w));
      const profiles = state.profiles.filter(p => words.length && fits(`${p.name} ${gcGroupOf(p)} ${p.notes || ''}`)).sort((a, b) => fits(b.name) - fits(a.name) || gcUsed(b.id) - gcUsed(a.id)).slice(0, 8)
        .map(p => ({ name: p.name, about: [gcIsRunning(p) ? 'open: show its window' : 'launch', gcGroupOf(p)].filter(Boolean).join(' · '), run: () => (gcIsRunning(p) ? gcWindows([p.id], 'front') : launchRealChrome(p.id)), edit: () => gcOpenEditor(p) }));
      const recent = words.length ? [] : state.profiles.filter(p => gcUsed(p.id)).sort((a, b) => gcUsed(b.id) - gcUsed(a.id)).slice(0, 5)
        .map(p => ({ name: p.name, about: gcIsRunning(p) ? 'open: show its window' : `launch · ${gcUsedText(p.id)}`, run: () => (gcIsRunning(p) ? gcWindows([p.id], 'front') : launchRealChrome(p.id)), edit: () => gcOpenEditor(p) }));
      found = profiles.concat(recent, gcCommands().filter(c => fits(c.name) || fits(window.GC_LANGUAGE.say(c.name))));
      at = Math.min(at, Math.max(0, found.length - 1));
      list.innerHTML = found.map((f, i) => `<li role="option" id="gc-find-${i}" aria-selected="${i === at}" data-i="${i}"><span ${f.edit ? 'translate="no"' : ''}>${esc(f.name)}</span><span class="gc-ask-hint">${esc(f.about)}</span></li>`).join('') || '<li class="gc-ask-hint">Nothing found.</li>';
      if (found.length) input.setAttribute('aria-activedescendant', 'gc-find-' + at); else input.removeAttribute('aria-activedescendant');
      const now = list.children[at];
      if (now && now.scrollIntoView) now.scrollIntoView({ block: 'nearest' });
      list.querySelectorAll('[data-i]').forEach(li => li.addEventListener('mousedown', e => { e.preventDefault(); go(Number(li.dataset.i), e.shiftKey); }));
    };
    const go = (i, edit) => { const f = found[i]; if (!f) return; done(); (edit && f.edit ? f.edit : f.run)(); };
    input.addEventListener('input', () => { at = 0; paint(); });
    shade.addEventListener('mousedown', e => { if (e.target === shade) done(); });
    shade.addEventListener('keydown', e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (found.length) { at = (at + (e.key === 'ArrowDown' ? 1 : found.length - 1)) % found.length; paint(); } }
      else if (e.key === 'Enter') { e.preventDefault(); go(at, e.shiftKey); }
      else if (e.key === 'Tab') e.preventDefault();
    });
    paint();
    input.focus();
  }
  function gcOnKey(e) {
    const busy = document.querySelector('body > .gc-ask-shade:not([hidden])');         // (a question or a progress window on top; the windows of the page itself are in #gc-popup)
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k' && !busy && !gcPopupOpen()) { e.preventDefault(); gcFind(); return; }
    if (e.defaultPrevented || busy || gcAnyMenuOpen()) return;
    if (e.key === 'Escape' && gcPopupOpen()) { e.preventDefault(); gcClosePopup(); return; }
    const t = e.target, typing = t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) && t.type !== 'checkbox' && t.type !== 'radio');
    if (typing || e.ctrlKey || e.metaKey || e.altKey || gcPopupOpen() || !gcKeysOn()) return;
    const chosen = state.nav === 'profiles' ? (state.selectedProfileIds || []).slice() : [];
    const search = el(state.nav === 'proxies' ? 'proxy-search-input' : 'search-input');
    const does = { '/': search && (() => { search.focus(); search.select(); }), 1: () => gcGo('profiles'), 2: () => gcGo('proxies'), 3: () => gcGo('settings'), n: () => gcOpenEditor(null), t: gcThrowAway, '?': gcShowKeys,
      a: state.nav === 'profiles' && (() => { state.selectedProfileIds = Array.from(new Set(chosen.concat(gcShownProfiles().map(p => p.id)))); renderPage(); }), l: chosen.length && (() => gcLaunchMany(chosen)),
      w: gcOpenIds().length > 1 && gcArrange, escape: chosen.length && (() => { state.selectedProfileIds = []; renderPage(); }) }[e.key.toLowerCase()];
    if (does) { e.preventDefault(); does(); }
  }

  // ---- Start ---------------------------------------------------------------------------------------------------------
  document.addEventListener('keydown', gcOnKey);
  const gcStart = () => {
    renderPage(); fetchProfiles(); gcLoadEngineNews(); gcCheckAtStart();
    gcApi('/api/settings').then(data => { state.settings = state.settings || data.settings; }).catch(() => {});       // (until then the defaults count)
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', gcStart);
  else gcStart();

})();
