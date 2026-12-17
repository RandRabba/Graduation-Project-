// Runs in <head> before the page is drawn, so there is no flash of the wrong theme or text direction.
// Appearance: 'system' (default, follows the device) or a manual 'light' / 'dark' override (see core/theme.js).
// Language: 'en' (default) or 'ar' (right-to-left).
(function () {
  var r = document.documentElement, p, l;
  var sd;
  try { p = localStorage.getItem('dms-theme'); l = localStorage.getItem('dms-lang'); sd = localStorage.getItem('dms-side'); } catch (e) {}
  // Sidebar collapsed to icons (layout.js toggle), applied before drawing so it doesn't jump
  if (sd === 'mini') r.dataset.side = 'mini';
  if (p !== 'light' && p !== 'dark') p = 'system';
  r.dataset.themePref = p;
  r.dataset.theme = p === 'system' ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : p;
  l = l === 'ar' ? 'ar' : 'en';
  r.lang = l;
  r.dir = l === 'ar' ? 'rtl' : 'ltr';

  // If the page can't start, say why instead of staying on "Loading…"
  function fail(msg) {
    var b = document.getElementById('boot');
    if (b) b.textContent = msg;
  }
  // Browsers block JavaScript modules on pages opened directly from disk
  if (location.protocol === 'file:') document.addEventListener('DOMContentLoaded', function () {
    fail('Open this folder with Live Server (or any local web server). Browsers block the dashboard scripts on file:// pages. · افتح المجلد باستخدام Live Server.');
  });
  // The page's scripts could not start (#boot is still on screen: ui/layout.js replaces it with the page shell as soon
  // as it runs; after that, layout.js and the page show their own errors). The usual cause is a MIX OF VERSIONS: the
  // browser kept an older copy of one script file (simple local servers send no caching rules, so browsers reuse files
  // for a while) and the newer page asks it for something it does not have yet, e.g. "does not provide an export
  // named …". A plain reload does not help, because the old copy is still considered fresh.
  // So: download this page's scripts and styles again, bypassing the browser's copy, then reload. Done once
  // automatically (at most every 30 seconds per page, so it can never loop); if it still fails, a message with Retry
  // (which does the same) replaces the generic text.
  var KEY = 'dms-boot-refresh', fresh = false;
  // Downloads again, bypassing the browser's copy: this page's own scripts and styles, and every script they import,
  // following the import statements (a file kept from an older version is found even when the browser does not list it)
  function refreshFiles() {
    var seen = {};
    function crawl(u) {
      if (!u || seen[u] || u.indexOf(location.origin + '/') !== 0) return Promise.resolve();
      seen[u] = true;
      return fetch(u, { cache: 'reload' }).then(function (r) { return r.ok && /\.js(\?|$)/.test(u) ? r.text() : ''; }).then(function (src) {
        var re = /(?:import|export)\s[^'";]*?from\s*['"]([^'"]+)['"]|import\s*['"]([^'"]+)['"]/g, m, next = [];
        while ((m = re.exec(src))) { var spec = m[1] || m[2]; if (spec && spec.charAt(0) === '.') next.push(new URL(spec, u).href); }
        return Promise.all(next.map(crawl));
      }).catch(function () {});
    }
    var roots = [];
    [].forEach.call(document.querySelectorAll('script[src],link[rel=stylesheet]'), function (n) { roots.push(n.src || n.href); });
    try { performance.getEntriesByType('resource').forEach(function (e) { if (/\.(js|css)(\?|$)/.test(e.name)) roots.push(e.name); }); } catch (e) { /* the crawl covers it */ }
    return Promise.all(roots.map(crawl));
  }
  function retry() { refreshFiles().then(function () { location.reload(); }); }
  function failedToStart() {
    var b = document.getElementById('boot');
    if (!b || fresh) return;
    fresh = true;
    // At most two automatic attempts per page within 30 seconds (an older boot.js may have made the first, lighter one)
    var last = 0, tries = 0, here = location.pathname;
    try { var s = JSON.parse(sessionStorage.getItem(KEY) || '{}'); if (s.p === here) { last = s.at || 0; tries = s.n || 0; } } catch (e) {}
    if (Date.now() - last > 30000) tries = 0;
    if (tries < 2) {
      try { sessionStorage.setItem(KEY, JSON.stringify({ p: here, at: Date.now(), n: tries + 1 })); } catch (e) {}
      b.textContent = l === 'ar' ? 'جارٍ تحميل أحدث نسخة من الصفحة…' : 'Loading the latest version of this page…';
      retry();
      return;
    }
    b.innerHTML = '';
    var t = document.createElement('span');
    t.textContent = l === 'ar' ? 'تعذّر تحميل هذه الصفحة. تحقّق من الاتصال بخادم لوحة التحكم ثم أعد المحاولة.'
      : 'This page could not be loaded. Check the connection to the dashboard server, then try again.';
    var btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'btn'; btn.id = 'boot-retry';
    btn.textContent = l === 'ar' ? 'إعادة المحاولة' : 'Retry';
    btn.onclick = function () { btn.disabled = true; retry(); };
    b.appendChild(t); b.appendChild(document.createTextNode(' ')); b.appendChild(btn);
  }
  // capture: also a script file that could not be downloaded at all (load errors do not bubble)
  addEventListener('error', failedToStart, true);
  addEventListener('unhandledrejection', failedToStart);
})();
