// Moving between pages inside the dashboard (ui/layout.js navigate): what a page started is handed back when the doctor
// leaves it (ui/scope.js), and the page data kept in memory follows the same rules as the tab's 30-second copy
// (data/api.js beginPage): reused for at most 30 s, SOS calls asked again on every page, read again after a change,
// one load at a time. fetch and the browser's storage are replaced by fakes. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/index.html', search: '', hash: '', replace() {}, href: 'http://x/doctor_dashboard/index.html' };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const scope = await import('../js/ui/scope.js');
const { CONFIG } = await import('../js/config.js');
CONFIG.dataSource = 'api';
const b64 = o => Buffer.from(JSON.stringify(o)).toString('base64url');
mem.set('dms-auth', JSON.stringify({ idToken: `${b64({})}.${b64({ user_id: 'd1' })}.s`, refreshToken: 'r', exp: Date.now() + 3600e3 }));
const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
let calls = [], sosNow = [];
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, ''), method = init.method ?? 'GET';
  calls.push(`${method} ${path}`);
  await new Promise(r => setTimeout(r, 5));
  if (path === '/dashboard') return json(200, { doctor: { id: 'd1', name: 'Dr', email: 'd@x' }, patients: { 1: { name: 'P', age: 40, sex: null, reportedType: 'Type 2', linkedAt: 1 } },
    readings: { 1: [] }, meals: { 1: [] }, consultations: { 1: [] }, doses: { 1: [] }, requests: { 1: [] }, ins: { 1: [] }, chat: { 1: [] }, sos: { 1: [] }, weights: { 1: [] }, reminders: [], reviewed: {} });
  if (path === '/sos') return json(200, { 1: sosNow });
  return json(method === 'GET' ? 200 : 204, method === 'GET' ? [] : null);
};
const api = await import('../js/data/api.js');
const realNow = Date.now;

test('leaving a page stops its timers and removes its listeners; a guard can keep the doctor on the page', () => {
  let ticks = 0, heard = 0;
  const target = new EventTarget();
  scope.every(() => { ticks++; }, 1);
  scope.listen(target, 'ping', () => { heard++; });
  let left = false; scope.onLeave(() => { left = true; });
  target.dispatchEvent(new Event('ping'));
  let dirty = true; scope.guardLeave(() => !dirty);
  assert.equal(scope.canLeave(), false);
  dirty = false;
  assert.equal(scope.canLeave(), true);
  scope.leavePage();
  target.dispatchEvent(new Event('ping'));
  assert.equal(heard, 1, 'the listener is gone');
  assert.equal(left, true);
  const before = ticks;
  return new Promise(r => setTimeout(() => { assert.equal(ticks, before, 'the timer is stopped'); assert.equal(scope.canLeave(), true); r(); }, 20));
});

test('several parts of a page asking for the data at once share ONE request', async () => {
  calls = [];
  await Promise.all([api.getPatients(), api.getNotifications(), api.openNotifications(), api.unreadMessages()]);
  assert.deepEqual(calls, ['GET /dashboard']);
});

test('the next page within 30 s reuses the data in memory and asks only for the SOS calls', async () => {
  api.beginPage(); calls = [];
  await api.getPatients(); await api.getNotifications();
  assert.deepEqual(calls, ['GET /sos']);
});

test('parts of a page asking together all get the CURRENT SOS calls, from one request', async () => {
  api.beginPage(); await api.getPatients();
  sosNow = [{ id: 's-new', at: 1790000500, note: 'help', notified: true, seen: false }];   // pressed after the data was kept
  api.beginPage(); calls = [];
  const [ps, n] = await Promise.all([api.getPatients(), api.getNotifications(), api.openNotifications()]);
  assert.deepEqual(ps[1].sos.map(x => x.id), ['s-new']);
  assert.ok(n.some(x => x.kind === 'sos' && x.id === 's-new'));
  assert.deepEqual(calls, ['GET /sos']);
  sosNow = [];
});

test('reviewing a notification keeps the data; any other change makes the next page read it again', async () => {
  await api.ackNotification(1, 'n1');
  api.beginPage(); calls = [];
  await api.getPatients();
  assert.deepEqual(calls, ['GET /sos'], 'after a review: reused');
  await api.sendMessage(1, 'hello');
  api.beginPage(); calls = [];
  await api.getPatients();
  assert.deepEqual(calls, ['GET /dashboard'], 'after a message: read again');
});

test('data older than 30 s is never reused', async () => {
  api.beginPage(); await api.getPatients();
  Date.now = () => realNow() + 31_000;
  try {
    api.beginPage(); calls = [];
    await api.getPatients();
    assert.deepEqual(calls, ['GET /dashboard']);
  } finally { Date.now = realNow; }
});

test('the Notifications page always reads fresh, even right after another page', async () => {
  api.beginPage(); await api.getPatients();
  api.beginPage(); api.useFreshData(); calls = [];
  await api.getPatients();
  assert.deepEqual(calls, ['GET /dashboard']);
});

test('pages hand back what they start; dashboard links open in place; the language still reloads fully', () => {
  const src = f => readFileSync(new URL(f, import.meta.url), 'utf8');
  assert.match(src('../js/pages/chat.js'), /every\(\(\) => \{/);
  assert.doesNotMatch(src('../js/pages/chat.js'), /setInterval/);
  assert.match(src('../js/pages/patient.js'), /onLeave\(liveWeights\(/);
  for (const [f, re] of [['../js/pages/patients.js', /listen\(globalThis, 'dms-linked'/], ['../js/pages/statistics.js', /listen\(globalThis, 'hashchange'/],
    ['../js/ui/overview.js', /listen\(globalThis, 'resize'/], ['../js/ui/health-trends.js', /listen\(globalThis, 'resize'/], ['../js/pages/consultation.js', /listen\(wideQ, 'change'/]]) assert.match(src(f), re, f);
  const layout = src('../js/ui/layout.js');
  assert.match(layout, /leavePage\(\); beginPage\(\);/);
  assert.match(layout, /await import\(`\.\.\/pages\/\$\{target\.mod\}\.js\?nav=\$\{my\}`\)/);
  assert.match(layout, /if \(!target \|\| navigating \|\| AWAY \|\| OUT\)/, 'anything unusual: a normal page load');
  assert.match(src('../js/pages/profile.js'), /setLang\(a\.dataset\.lang\); history\.replaceState\(null, '', 'profile\.html#t-pref'\); location\.reload\(\);/);
});

test('moving between pages shows no loading effect: no dimming, no progress line, no loader swap', () => {
  const layout = readFileSync(new URL('../js/ui/layout.js', import.meta.url), 'utf8');
  const css = readFileSync(new URL('../assets/css/style.css', import.meta.url), 'utf8');
  const nav = layout.slice(layout.indexOf('// ===== Moving between pages'), layout.indexOf('// Back button (browser cache)'));
  assert.doesNotMatch(nav, /nav-pending|classList\.add\('navigating'\)|skeletonHtml|setTimeout/, 'navigation never dims, never shows the loader');
  assert.match(nav, /function startPending\(\) \{\r?\n\s*document\.getElementById\('page'\)\?\.setAttribute\('aria-busy', 'true'\);/);
  assert.doesNotMatch(css, /nav-pending|body\.navigating|navline/);
  // the loader still exists for a page's very first load (the shell drawn before any data)
  assert.match(layout, /<div id="page" class="page">\$\{skeletonHtml\(\)\}<\/div>/);
});
