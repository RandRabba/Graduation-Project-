// Page shell shared by every page (replaces header.php, footer.php and Common.js):
// sidebar with counters, top bar (page title, chat and notifications shortcuts, doctor), mobile drawer and tabs.
//
// Fast navigation: the shell (sidebar, top bar) is drawn the moment this module loads, BEFORE the page asks for its
// data, with a small loading placeholder in the content area only. The page's own content replaces that placeholder
// when it is ready (mount), and the sidebar / top-bar counters are filled in afterwards without holding the page
// back. So moving between pages never shows a blank screen or a full-page "Loading…": the layout stays where it is
// and only the content area changes. The data itself is still read through data/api.js with the same sign-in and
// doctor-patient checks (and its short per-tab copy, data/cache.js), nothing is shown before those checks pass.
// A page that fails to load says so in the content area, with a Retry button (not the generic boot message).
import '../core/theme.js';
import { t, tt, LANG, DIR } from '../core/i18n.js';
import { $, $$, h, ic } from '../core/dom.js';
import { TEST_ON, API_MODE, getDoctor, getPatients, openNotifications, missedReminders, newReports, unreadMessages, isSignedOut, signOut, beginPage } from '../data/api.js';
import { startInbox } from '../data/inbox.js';
import { leavePage, canLeave, setNavigator } from './scope.js';
import { signOut as authSignOut, requireSignIn, currentUid, isSignedIn } from '../data/auth.js';
import { CACHE_TTL } from '../data/cache.js';
import { docAvatar, demoTag } from './components.js';
import { installErrorBanner } from './actions.js';

// Sidebar groups: [group, [[page key, icon, href, counter?], ...]]. Nutrition and Glucose Monitoring are patient tabs, not here
const NAV = [
  ['main', [['dashboard', 'home', 'index.html'], ['patients', 'users', 'patients.html'], ['stats', 'trend', 'statistics.html']]],
  ['manage', [['reports', 'report', 'reports.html', 'reports'], ['chat', 'chat', 'chat.html', 'chat'], ['reminders', 'clock', 'reminders.html', 'missed'],
    ['notifications', 'bell', 'notifications.html', 'open']]],
  // Log out: last item of the sidebar; signs out (mock: data/api.js signOut, backend: data/auth.js signOut) and opens the login page
  ['account', [['profile', 'user', 'profile.html'], ['logout', 'logout', 'login.html']]],
];
// The page key and top-bar title of each file, used for the shell drawn before the page's own data arrives
const FILE_PAGE = { 'index.html': 'dashboard', '': 'dashboard', 'patients.html': 'patients', 'patient.html': 'patients', 'consultation.html': 'patients',
  'glucose.html': 'patients', 'meals.html': 'patients', 'alerts.html': 'notifications', 'statistics.html': 'stats', 'reports.html': 'reports',
  'chat.html': 'chat', 'reminders.html': 'reminders', 'notifications.html': 'notifications', 'profile.html': 'profile' };
const FILE_TITLE = { 'patient.html': 'file.sub', 'consultation.html': 'cons.form_title', 'patients.html': 'pats.heading' };
const fileName = () => (globalThis.location?.pathname ?? '').split('/').pop();
export const pageOfFile = f => FILE_PAGE[f] ?? 'dashboard';

// With the backend: not signed in in this tab -> the login page at once (?next= brings the doctor back to this page),
// when a page first loads this module, before it asks for data or draws anything. login.html never loads this module.
const AWAY = API_MODE ? requireSignIn() : null;
// Collapsed (icons only) is remembered per browser; boot.js applies it before drawing (html[data-side=mini])
const SIDE_KEY = 'dms-side';
// Mock mode: signed out after "Log out" -> the login page
const OUT = !AWAY && isSignedOut();
if (OUT) location.replace('login.html');

// A link: icon, label (kept for screen readers when collapsed), count badge (filled in later); data-tip = collapsed tooltip
const link = (page) => ([k, i, href, c]) => { const on = k === page;
  return `<a href="${href}" data-nav="${k}" class="${on ? 'active' : ''}${k === 'logout' ? ' nlogout' : ''}"${k === 'logout' ? ' id="logout"' : ''}${on ? ' aria-current="page"' : ''}${c ? ` data-count="${c}"` : ''} data-tip="${tt('nav.' + k)}">${ic(i)}<span class="lbl">${tt('nav.' + k)}</span><em class="nb" hidden></em></a>`; };

// While the page's data loads: a thin progress line at the top of the content area and a short "Loading…" (no large
// placeholder blocks). It appears only if loading takes more than a moment, and stays until the content is drawn
export const skeletonHtml = () => `<div class="ld skel-on" role="status" aria-live="polite" aria-busy="true"><div class="ld-bar"></div><span class="ld-t">${tt('ui.loading')}</span></div>`;

let drawn = false, mounted = false;
function drawShell() {
  if (drawn || AWAY || OUT || typeof document === 'undefined' || !document.body) return;
  drawn = true;
  const root = document.documentElement, page = pageOfFile(fileName());
  root.lang = LANG; root.dir = DIR;
  if (TEST_ON) root.dataset.mode = 'test';
  const mini = root.dataset.side === 'mini', title = t(FILE_TITLE[fileName()] ?? 'nav.' + page);
  document.title = 'DMS · ' + title;
  document.body.innerHTML = `
<aside class="side" id="side">
  <div class="brand"><a class="bhome" href="index.html" aria-label="${tt('nav.dashboard')}" title="${tt('nav.dashboard')}"><span class="logo">${ic('drop')}</span><span class="bt"><b>DMS</b><small>${tt('app.full')}</small></span></a>
    <button type="button" class="sidecol" id="sidecol" aria-controls="side" aria-expanded="${!mini}" aria-label="${tt(mini ? 'side.expand' : 'side.collapse')}" title="${tt(mini ? 'side.expand' : 'side.collapse')}">${ic('panel')}</button></div>
  <nav aria-label="${tt('side.nav')}">${NAV.map(([g, items]) => `<div class="ngroup ng-${g}" role="group" aria-labelledby="ng-${g}"><p class="nav-h" id="ng-${g}">${tt('navg.' + g)}</p>${items.map(link(page)).join('')}</div>`).join('')}</nav>
</aside>
<div class="scrim" id="scrim" hidden></div>
<main>
  <header class="top">
    <button id="menu" class="icon menu" aria-label="${tt('top.menu')}" aria-controls="side" aria-expanded="false">${ic('menu')}</button>
    <div class="hello"><div><h1 id="greet">${h(title)}</h1><p id="sub" hidden></p></div></div>
    ${API_MODE ? '' : demoTag()}
    <div class="topact">
      <a class="icon" id="top-chat" href="chat.html" aria-label="${tt('nav.chat')}" title="${tt('nav.chat')}">${ic('chat')}<i hidden></i></a>
      <a class="icon" id="top-bell" href="notifications.html" aria-label="${tt('nav.notifications')}" title="${tt('nav.notifications')}">${ic('bell')}<i hidden></i></a>
    </div>
    <a class="user" id="top-user" href="profile.html" aria-label="${tt('top.profile')}"><span class="avatar skel-av" aria-hidden="true"></span><div><b></b><small></small></div></a>
  </header>
  <div id="page" class="page">${skeletonHtml()}</div>
</main>`;
  wireCommon();
}

// A page that could not be loaded: one message in the content area, with Retry (the shell stays usable)
export const pageErrorHtml = () => `<div class="state state-err" role="alert">${ic('alert')}<div><b>${tt('ui.page_fail')}</b><p>${tt('ui.page_fail_sub')}</p></div>
  <button type="button" class="btn secondary" id="page-retry">${ic('refresh')}<span>${tt('ui.retry')}</span></button></div>`;
function showPageError() {
  const pg = document.getElementById('page');
  if (!pg || mounted) return false;
  pg.innerHTML = pageErrorHtml();
  document.getElementById('page-retry').onclick = () => location.reload();
  return true;
}
if (!AWAY && !OUT && typeof addEventListener === 'function') {
  addEventListener('unhandledrejection', () => { showPageError(); });
  addEventListener('error', () => { showPageError(); });
}
drawShell();

// opts: {page, title, heading, sub, greet?}, body: HTML of the page content. Only the content area is replaced
export async function mount(opts, body) {
  if (AWAY) return AWAY;   // not signed in (see above): the page script stops here, nothing is drawn
  // Signed out (mock mode: only after "Log out"): the returned promise never resolves, so the page script stops here
  if (OUT) return new Promise(() => {});
  drawShell();
  mounted = true;
  endPending();
  document.querySelectorAll('main > .errbar').forEach(e => e.remove());
  document.title = 'DMS · ' + opts.title;
  // The active sidebar item (the shell guessed it from the file name)
  $$('.side nav a[data-nav]').forEach(a => { const on = a.dataset.nav === opts.page; a.classList.toggle('active', on); on ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'); });
  const g = $('#greet'), sub = $('#sub');
  g.textContent = opts.heading;
  // Greeting by the time on the doctor's device (Home only)
  if (opts.greet) { const hr = new Date().getHours(); g.dataset.name = opts.greet; g.textContent = t(`dash.greet.${hr < 12 ? 'morning' : hr < 18 ? 'afternoon' : 'evening'}`, { name: opts.greet }); }
  sub.textContent = opts.sub ?? ''; sub.hidden = !opts.sub;
  // The doctor: after the data (with the backend the name and email arrive with it, GET /doctor)
  const doc = getDoctor(), u = $('#top-user');
  u.innerHTML = `${docAvatar(doc)}<div><b>${h(doc.name)}</b><small>${h(doc.spec)}</small></div>`;
  $('#page').innerHTML = body;
  if (scrollTop) { scrollTo(0, 0); scrollTop = false; }
  wireTabs();
  // From now on a failure that nothing handled shows a visible message (ui/actions.js), never a silent no-op
  installErrorBanner();
  // Counters after the content: they reuse the data the page already loaded, so they never hold the page back
  refreshCounts();
  // The live inbox: once per tab, after the first page has its data (it starts from the newest message in it)
  if (API_MODE && !inboxOn) { inboxOn = true; startInbox({ onNew: inboxNew }); }
}

// ===== The live inbox (data/inbox.js) =====
// A new message of one of the doctor's patients, on any page: the Chat badges follow at once, and a patient message
// shows a short notice (one per message) with a link to that conversation, unless the doctor is reading it right now.
let inboxOn = false;
function inboxNew(m, { viewed }) {
  if (!viewed) refreshCounts();   // a message on screen is counted by the Chat page once it is marked reviewed
  if (m.who === 'patient' && !viewed) toast(m).catch(() => { /* a notice is a convenience */ });
}
const TOAST_MS = 7000, TOAST_MAX = 3;
async function toast(m) {
  const p = (await getPatients())[m.pid];
  if (!p || !document.body) return;
  let box = document.getElementById('toasts');
  if (!box) { box = document.createElement('div'); box.id = 'toasts'; box.className = 'toasts'; box.setAttribute('aria-live', 'polite'); document.body.append(box); }
  const text = m.text.length > 90 ? m.text.slice(0, 89) + '…' : m.text;
  const el = document.createElement('div');
  el.className = 'toast'; el.dataset.mid = m.id; el.setAttribute('role', 'status');
  el.innerHTML = `<a href="chat.html?p=${m.pid}">${ic('chat')}<span><b dir="auto">${h(t('toast.msg_from', { name: p.name }))}</b><small dir="auto">${h(text)}</small></span></a>
    <button type="button" class="toast-x" aria-label="${h(t('toast.close'))}"><span aria-hidden="true">×</span></button>`;
  const close = () => el.remove();
  el.querySelector('a').addEventListener('click', close);
  el.querySelector('.toast-x').addEventListener('click', close);
  box.append(el);
  while (box.children.length > TOAST_MAX) box.firstElementChild.remove();
  setTimeout(close, TOAST_MS);
}

// Sidebar badges and the top-bar Chat / Notifications badges. Real counts only: new reports, missed reminders,
// unreviewed notifications, and unanswered patient messages (the same message notifications the Chat page reviews)
export async function refreshCounts() {
  try {
    const [reports, missed, open, chat] = await Promise.all([newReports(), missedReminders(), openNotifications(), unreadMessages()]);
    const counts = { reports, missed, open, chat };
    $$('.side nav a[data-count]').forEach(a => {
      const n = counts[a.dataset.count] ?? 0, em = a.querySelector('.nb');
      em.hidden = !n; em.textContent = n > 99 ? '99+' : String(n);
      if (n) em.setAttribute('aria-label', t('nav.badge', { n })); else em.removeAttribute('aria-label');
      a.dataset.tip = t('nav.' + a.dataset.nav) + (n ? ' · ' + n : '');
    });
    const badge = (id, n, label, plain) => { const a = $(id), i = a.querySelector('i');
      i.hidden = !n; i.textContent = n > 99 ? '99+' : String(n); a.setAttribute('aria-label', n ? label : plain); };
    badge('#top-bell', open, t('top.notif_open', { n: open }), t('nav.notifications'));
    badge('#top-chat', chat, t('top.chat_unread', { n: chat }), t('nav.chat'));
  } catch (e) { /* the counters are a convenience: the page itself already loaded */ }
}

function wireCommon() {
  // Mobile sidebar opens as a drawer
  const side = $('#side'), menu = $('#menu'), scrim = $('#scrim');
  const setMenu = open => {
    document.body.classList.toggle('menu-open', open);
    scrim.hidden = !open;
    menu.setAttribute('aria-expanded', open);
    if (open) side.querySelector('nav a').focus();
  };
  menu.onclick = () => setMenu(!document.body.classList.contains('menu-open'));
  scrim.onclick = () => setMenu(false);
  addEventListener('keydown', e => { if (e.key === 'Escape' && document.body.classList.contains('menu-open')) { setMenu(false); menu.focus(); } });

  // Collapse / expand the sidebar (desktop and tablet); the content column widens automatically (CSS grid)
  const col = $('#sidecol'), root = document.documentElement;
  col.onclick = () => {
    const mini = root.dataset.side !== 'mini';
    if (mini) root.dataset.side = 'mini'; else delete root.dataset.side;
    try { localStorage.setItem(SIDE_KEY, mini ? 'mini' : 'full'); } catch (e) { /* storage unavailable */ }
    const label = t(mini ? 'side.expand' : 'side.collapse');
    col.setAttribute('aria-expanded', !mini); col.setAttribute('aria-label', label); col.title = label;
  };
  // Log out: no confirmation. With the backend: end the Firebase sign-in of this tab (data/auth.js), then the login
  // page; mock mode: set the signed-out state (data/api.js), then the login page
  $('#logout').onclick = async e => {
    e.preventDefault();
    if (API_MODE) { authSignOut(); location.replace('login.html'); return; }
    await signOut(); location.href = 'login.html';
  };
}

// Tabs: the hash keeps the open tab (#t-...), so links and reloads return to it
let hashWired = false;
export function wireTabs() {
  const buttons = $$('.tabs button');
  buttons.forEach(b => b.onclick = () => {
    buttons.forEach(x => x.classList.toggle('on', x === b));
    $$('.tab').forEach(s => { s.hidden = s.id !== b.dataset.tab; });
    history.replaceState(null, '', location.pathname + location.search + '#' + b.dataset.tab);
  });
  // Old tab names (before the patient file was reorganized) still open the right tab
  const OLD = { 't-rd': 't-glu', 't-al': 't-glu', 't-ml': 't-nut', 't-rm': 't-ov', 't-ins': 't-ov', 't-com': 't-ov' };
  const fromHash = () => { const all = $$('.tabs button'), h0 = location.hash.slice(1), t0 = OLD[h0] ?? h0, tb = t0 && all.find(b => b.dataset.tab === t0); if (tb && !tb.classList.contains('on')) tb.click(); };
  fromHash();
  // A link to another tab of the same page changes only the hash
  if (buttons.length && !hashWired) { hashWired = true; addEventListener('hashchange', fromHash); }
}

// Segmented filter buttons that show/hide rows by data-t and update a counter (Alerts, Reminders)
export function wireSegFilter(listSel, onCount) {
  $$('.seg button[data-f]').forEach(b => b.onclick = () => {
    $$('.seg button[data-f]').forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', x === b); });
    let c = 0;
    $$(`${listSel} [data-t]`).forEach(r => { const ok = b.dataset.f === 'all' || r.dataset.t === b.dataset.f; r.style.display = ok ? '' : 'none'; if (ok) c++; });
    onCount(c);
  });
}

// ===== Moving between pages without reloading the dashboard =====
// A click on a link to another dashboard page (or Back / Forward) does not load a new document: the shell, the loaded
// scripts and the page data in memory stay, and only the content area changes. While the next page gets ready, the
// current page stays on screen exactly as it is (no dimming, no progress line, no loader); the new content, heading and
// active sidebar item replace it in one step when it is ready (mount). The data rules
// do not change (data/api.js beginPage): at most 30 seconds old, SOS calls asked again on every page, nothing reused
// after a change. Anything unusual falls back to a normal page load: another page still on its way, a page that is not
// part of the dashboard (login), or a script that cannot be loaded.
const PAGES = { 'index.html': 'home', '': 'home', 'patients.html': 'patients', 'patient.html': 'patient', 'consultation.html': 'consultation',
  'statistics.html': 'statistics', 'reports.html': 'reports', 'chat.html': 'chat', 'reminders.html': 'reminders',
  'notifications.html': 'notifications', 'profile.html': 'profile' };
let navSeq = 0, navigating = false, scrollTop = false, here = typeof location !== 'undefined' ? location.href : '';
const dir = u => u.pathname.slice(0, u.pathname.lastIndexOf('/') + 1);
export function dashboardPage(href) {
  try {
    const u = new URL(href, location.href), f = u.pathname.split('/').pop();
    return u.origin === location.origin && dir(u) === dir(new URL(location.href)) && f in PAGES ? { u, mod: PAGES[f] } : null;
  } catch { return null; }
}
// The next page is on its way: nothing changes on screen (only screen readers are told, aria-busy). A chart tooltip
// of the page being left is closed
function startPending() {
  document.getElementById('page')?.setAttribute('aria-busy', 'true');
  const tip = document.getElementById('ctip'); if (tip) tip.hidden = true;
}
function endPending() { document.getElementById('page')?.removeAttribute('aria-busy'); }
async function navigate(href, { pop = false, replace = false } = {}) {
  const target = dashboardPage(href);
  if (!target || navigating || AWAY || OUT) { if (pop) location.reload(); else location.href = new URL(href, location.href).href; return; }
  if (!canLeave()) { if (pop) history.pushState(null, '', here); return; }
  const my = ++navSeq;
  navigating = true; mounted = false;
  leavePage(); beginPage();
  if (!pop) (replace ? history.replaceState : history.pushState).call(history, null, '', target.u.href);
  here = location.href;
  scrollTop = !pop;
  startPending();
  try {
    await import(`../pages/${target.mod}.js?nav=${my}`);
  } catch (e) {
    // A script that cannot be linked (usually an older copy kept by the browser): one normal load of this page, where
    // js/boot.js downloads the current files again. Anything else: say so in the content area (Retry loads the page)
    if (!mounted && e instanceof SyntaxError) { location.reload(); return; }
    if (!mounted) { endPending(); showPageError(); }
  } finally { if (my === navSeq) navigating = false; }
}
if (!AWAY && !OUT && typeof document !== 'undefined') {
  setNavigator(navigate);
  document.addEventListener('click', e => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target.closest?.('a[href]');
    if (!a || (a.target && a.target !== '_self') || a.hasAttribute('download') || a.id === 'logout') return;
    const target = dashboardPage(a.href);
    if (!target) return;
    const cur = new URL(location.href);
    // a link to another tab of the same page (#t-…) keeps the browser's own behaviour (wireTabs)
    if (target.u.pathname === cur.pathname && target.u.search === cur.search && target.u.hash) return;
    e.preventDefault();
    navigate(target.u.href);
  });
  addEventListener('popstate', () => {
    const u = new URL(location.href), h = new URL(here || location.href);
    if (u.pathname === h.pathname && u.search === h.search) { here = location.href; return; }   // only the #tab changed
    navigate(location.href, { pop: true });
  });
}

// Back button (browser cache): a page restored as it was is shown at once, unless it may be out of date or no longer
// allowed. It is drawn again (reloaded) when it was hidden longer than the page-data copy is kept (data/cache.js),
// when the language changed, or when the sign-in of this tab changed (signed out, or another account): patient data is
// never shown again to a doctor who signed out.
const LOAD_UID = API_MODE ? currentUid() : null;
let hiddenAt = 0;
addEventListener('pagehide', () => { hiddenAt = Date.now(); });
addEventListener('pageshow', e => {
  if (!e.persisted) return;
  let lang = null; try { lang = localStorage.getItem('dms-lang') ?? 'en'; } catch { /* storage unavailable */ }
  const stale = Date.now() - hiddenAt > CACHE_TTL, langChanged = lang !== null && lang !== LANG;
  const authChanged = API_MODE ? (!isSignedIn() || currentUid() !== LOAD_UID) : isSignedOut();
  if (stale || langChanged || authChanged) location.reload();
  else refreshCounts();
});
