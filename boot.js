// Light, dark, or what Windows says (Settings, "Look and language").  Kept in this browser, and set before anything is drawn.
window.GC_LOOK = (function () {
  var media = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  function chosen() {
    try {
      var l = localStorage.getItem('ghostcore-look');
      return l === 'dark' || l === 'system' ? l : 'light';
    } catch (e) { return 'light'; }
  }
  function apply() {
    var l = chosen();
    document.documentElement.dataset.theme = l === 'dark' || (l === 'system' && media && media.matches) ? 'dark' : 'light';
    window.dispatchEvent(new Event('resize'));       // the background is a drawing: it draws itself once more
  }
  apply();
  if (media && media.addEventListener) media.addEventListener('change', apply);
  return { chosen: chosen, set: function (l) { try { localStorage.setItem('ghostcore-look', l); } catch (e) { /* only until the page is closed, then */ } apply(); } };
})();

// Reads the installed Chromium version before the dashboard scripts run.
// Kept as an external file (not inline) so the Content-Security-Policy can forbid inline scripts.
try {
  var req = new XMLHttpRequest();
  req.open('GET', '/api/version', false);
  req.send(null);
  if (req.status === 200) {
    var data = JSON.parse(req.responseText);
    window.detectedMajorVersion = data.major;
    window.GC_ICON = data.icon === true;             // GhostCore runs without a window and has an icon beside the clock
    window.detectedFullVersion = data.full;
    window.GC_BUILD = data.build || 'old';           // which version of the program answers (one from before 29 December 2026 does not say)
  }
} catch (e) { /* the defaults below */ }
if (!window.detectedMajorVersion) {
  window.detectedMajorVersion = '158';
  window.detectedFullVersion = '158.0.8127.88';
}

// What this PC really is (threads, memory, screen, Windows version): the profile editor never offers more than this PC can claim.
// Read once here; if the browser read behind it is still running (first start after an update), ask again until it is done.
window.GC_HOST = null;
(function () {
  function load(isFirst) {
    try {
      var r = new XMLHttpRequest();
      r.open('GET', '/api/host', isFirst === true ? false : true);
      r.onload = function () { apply(r); };
      r.send(null);
      if (isFirst === true && r.status === 200) { apply(r); }
    } catch (e) { /* the dashboard still works; limits are then not applied */ }
  }
  function apply(r) {
    try {
      if (r.status !== 200) return;
      var d = JSON.parse(r.responseText);
      window.GC_HOST = d.host && d.host.threads ? d.host : null;
      if (d.pending) { setTimeout(load, 2000); }
    } catch (e) { /* ignore */ }
  }
  load(true);
})();

// GhostCore only answers a browser that is logged in (a cookie set when start.bat opens the dashboard; it runs out after a week without
// use). If a request is ever refused with 401, say so once instead of letting every panel fail silently.
(function () {
  var realFetch = window.fetch;
  var shown = false;
  if (!realFetch) return;
  window.fetch = function () {
    return realFetch.apply(this, arguments).then(function (res) {
      if (res && res.headers.get('X-GhostCore-Locked') && !shown) {      // the dashboard has locked itself: the page that asks for the password comes instead of this one
        shown = true;
        location.reload();
        return res;
      }
      if (res && res.status === 401 && !shown && document.body) {
        shown = true;
        var bar = document.createElement('div');
        bar.setAttribute('role', 'alert');
        bar.style.position = 'fixed';
        bar.style.left = '0';
        bar.style.right = '0';
        bar.style.top = '0';
        bar.style.zIndex = '99999';
        bar.style.padding = '12px 18px';
        bar.style.background = '#7f1d1d';
        bar.style.color = '#fff';
        bar.style.font = '600 14px system-ui, sans-serif';
        bar.textContent = 'This browser is not logged in to GhostCore any more. Start start.bat once more: it opens the dashboard again, unlocked. Then close this tab.';
        document.body.appendChild(bar);
      }
      return res;
    });
  };
})();
