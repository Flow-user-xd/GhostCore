// Reads the installed Chromium version before the dashboard scripts run.
// Kept as an external file (not inline) so the Content-Security-Policy can forbid inline scripts.
try {
  var req = new XMLHttpRequest();
  req.open('GET', '/api/version', false);
  req.send(null);
  if (req.status === 200) {
    var data = JSON.parse(req.responseText);
    window.detectedMajorVersion = data.major;
    window.detectedFullVersion = data.full;
  }
} catch (e) {
  window.detectedMajorVersion = '153';
  window.detectedFullVersion = '153.0.8010.36';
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

// GhostCore protects its API with an access token (a cookie set when the dashboard is opened from the link that start.bat
// prints). If a request is ever refused with 401, say so once instead of letting every panel fail silently.
(function () {
  var realFetch = window.fetch;
  var shown = false;
  if (!realFetch) return;
  window.fetch = function () {
    return realFetch.apply(this, arguments).then(function (res) {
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
        bar.textContent = 'GhostCore access expired or was refused. Close this tab and reopen the dashboard from start.bat (or the link printed in its window).';
        document.body.appendChild(bar);
      }
      return res;
    });
  };
})();
