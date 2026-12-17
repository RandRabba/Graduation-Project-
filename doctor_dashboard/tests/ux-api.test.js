// API mode (fetch and the browser's storage replaced by fakes): opening an on-screen report never calls the backend,
// the Chat counts come from real unanswered messages, and the patient file's Weight section reads fresh data and
// keeps errors apart from "no weight". Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/reports.html', search: '', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { CONFIG } = await import('../js/config.js');
CONFIG.dataSource = 'api';
const api = await import('../js/data/api.js');
const { liveWeights, weightSection } = await import('../js/ui/weight-card.js');
const en = (await import('../js/i18n/en.js')).default;

const token = uid => ['x', Buffer.from(JSON.stringify({ user_id: uid })).toString('base64url'), 'y'].join('.');
const signInAs = uid => mem.set('dms-auth', JSON.stringify({ idToken: token(uid), refreshToken: 'r', exp: Date.now() + 3600e3 }));
const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
const NOW = Math.floor(Date.now() / 1000), H = 3600, D = 86400;
let calls = [], weights = [{ id: 'w1', kg: 70, heightCm: 170, bmi: 24.2, at: NOW - 2 * D, src: 'manual' }], weightStatus = 200;
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, '');
  calls.push({ path, method: init.method ?? 'GET' });
  if (path === '/doctor') return json(200, { name: 'Dr. Test', email: 't@example.com' });
  if (path === '/patients') return json(200, { 1: { name: 'Patient A', age: 40, sex: null, reportedType: 'Type 1', linkedAt: NOW - 30 * D }, 2: { name: 'Patient B', age: 50, sex: null, reportedType: 'Type 2', linkedAt: NOW - 30 * D } });
  if (path === '/reminders') return json(200, []);
  // 20 days of hourly sensor readings for patient 1: the first on-screen report exists
  if (path === '/patients/1/readings') return json(200, Array.from({ length: 480 }, (_, i) => ({ id: `r${i}`, v: 120, at: NOW - i * H - 60, src: 'cgm', type: 'RBS' })));
  if (path === '/patients/1/chat') return json(200, [['patient', 'hello', NOW - 3 * H], ['doctor', 'hi', NOW - 2 * H], ['patient', 'thanks', NOW - H]]);
  if (path === '/patients/2/chat') return json(200, [['patient', 'question', NOW - 5 * H], ['patient', 'another', NOW - 4 * H]]);
  if (path === '/patients/1/weights') return weightStatus === 200 ? json(200, weights) : json(weightStatus, { detail: 'x' });
  if (/^\/patients\/[12]\/notifications\/[^/]+\/ack$/.test(path) && init.method === 'POST') return json(204, null);
  if (/^\/patients\/[12]\/\w+$/.test(path)) return json(200, []);
  return json(404, { detail: 'Not Found' });
};
signInAs('doc-1');

test('opening an on-screen report sends nothing to the backend and marks it seen for this account only', async () => {
  const ps = await api.getPatients();
  const rp = ps[1].reports.find(r => r.id === 'first');
  assert.ok(rp, 'the first 14-day report exists after 20 days of readings');
  assert.equal(api.reportSeen(1, rp), false);
  calls = [];
  await api.markReportSeen(1, rp.id);
  assert.deepEqual(calls, [], 'no request at all (before: POST /patients/1/reports/first/seen, a route the backend never had)');
  assert.equal(api.reportSeen(1, rp), true);
  assert.equal(await api.newReports(), ps[1].reports.length + ps[2].reports.length - 1);
  // another account signed in in this tab does not inherit the "seen" marks
  signInAs('doc-2');
  assert.equal(api.reportSeen(1, rp), false);
  signInAs('doc-1');
});

test('no route in the dashboard posts to /reports/{rid}/seen any more', async () => {
  const { readFileSync } = await import('node:fs');
  for (const f of ['../js/data/api.js', '../js/data/http.js', '../js/pages/reports.js']) {
    assert.doesNotMatch(readFileSync(new URL(f, import.meta.url), 'utf8'), /http\.post\([^)]*\/seen/, f);
  }
  const reports = readFileSync(new URL('../js/pages/reports.js', import.meta.url), 'utf8');
  assert.match(reports, /errorState\(rid \? 'hr\.load_fail' : 'hr\.list_fail', 'rp-retry'\)/, 'a report that cannot load has its own error with Retry');
  assert.match(reports, /emptyState\('report', 'hr\.not_found', 'hr\.not_found_sub'\)/);
});

test('Chat counts: one per patient message not answered yet; the conversation list uses the same numbers', async () => {
  // patient 1: the last message is the patient's, after the doctor's reply → 1; patient 2: two unanswered → 2
  assert.equal(await api.unreadMessages(), 3);
  assert.deepEqual(await api.unreadByPatient(), { 1: 1, 2: 2 });
  const n = (await api.getNotifications()).find(x => x.pid === 2 && x.kind === 'message');
  await api.ackNotification(2, n.id);
  assert.deepEqual(await api.unreadByPatient(), { 1: 1, 2: 1 });
});

test('weights are read fresh from the backend every time (never from the 30-second page-data copy)', async () => {
  await api.getPatients();
  calls = [];
  const a = await api.getWeights(1);
  weights = [{ id: 'w2', kg: 69.5, heightCm: 170, bmi: 24.0, at: NOW - 60, src: 'mi_scale_2' }, ...weights];
  const b = await api.getWeights(1);
  assert.equal(calls.filter(c => c.path === '/patients/1/weights').length, 2);
  assert.deepEqual(a.map(w => w.id), ['w1']);
  assert.deepEqual(b.map(w => w.id), ['w2', 'w1'], 'the new weigh-in appears at once, newest first');
});

test('a weight request for a patient no longer linked fails with status 404', async () => {
  weightStatus = 404;
  await assert.rejects(api.getWeights(1), e => e.status === 404);
  weightStatus = 200;
});

// A fake page area for liveWeights: the #wt-sec section is replaced by each draw
function fakeRoot() {
  const r = { html: weightSection([]), listeners: 0 };
  r.querySelector = sel => (sel === '#wt-sec' ? { set outerHTML(v) { r.html = v; } } : sel === '#wt-refresh' ? { addEventListener: () => { r.listeners++; } } : null);
  return r;
}
const fakeEnv = () => { const ev = {}; return { ev, doc: { hidden: false, addEventListener: (t, f) => { ev[t] = f; }, removeEventListener() {} },
  win: { addEventListener: (t, f) => { ev['w-' + t] = f; }, removeEventListener() {} } }; };
const tick = () => new Promise(r => setTimeout(r, 0));
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/[⁦-⁩]/g, '').replace(/\s+/g, ' ').trim();

test('live weights: loaded when the file opens, again when the doctor returns; a new weigh-in shows without reload', async () => {
  const root = fakeRoot(), { ev, doc, win } = fakeEnv();
  let list = [{ id: 'a', kg: 70, heightCm: 170, bmi: 24.2, at: NOW - D, src: 'manual' }], loads = 0;
  const stop = liveWeights(root, { load: async () => { loads++; return list; }, doc, win });
  await tick();
  assert.equal(loads, 1);
  assert.match(text(root.html), /Latest weight 70\.0 kg/);
  assert.match(text(root.html), /Updated/);
  list = [{ id: 'b', kg: 69.4, heightCm: 170, bmi: 24.0, at: NOW, src: 'mi_scale_2' }, ...list];
  doc.hidden = true; ev.visibilitychange(); await tick();
  assert.equal(loads, 1, 'never while the page is hidden');
  doc.hidden = false; ev.visibilitychange(); await tick();
  assert.equal(loads, 2);
  assert.match(text(root.html), /Latest weight 69\.4 kg/);
  assert.match(text(root.html), /Change −0\.6 kg/);
  ev['w-focus'](); await tick();
  assert.equal(loads, 3, 'returning to the window refreshes too');
  stop();
});

test('live weights: a failed refresh keeps the weights shown (marked out of date), never "no weight recorded"', async () => {
  const root = fakeRoot(), { ev, doc, win } = fakeEnv();
  let fail = false;
  const stop = liveWeights(root, { load: async () => { if (fail) throw Object.assign(new Error('x'), { status: 503 }); return [{ id: 'a', kg: 70, heightCm: null, bmi: null, at: NOW, src: 'manual' }]; }, doc, win });
  await tick();
  fail = true; ev.visibilitychange(); await tick();
  const s = text(root.html);
  assert.match(s, /Latest weight 70\.0 kg/);
  assert.match(s, new RegExp(en['wt.stale'].slice(0, 30)));
  assert.doesNotMatch(s, new RegExp(en['wt.none']));
  stop();
});

test('live weights: the first load failing says the weights could not be loaded (not "no weight recorded")', async () => {
  const root = fakeRoot(), { doc, win } = fakeEnv();
  const stop = liveWeights(root, { load: async () => { throw Object.assign(new Error('x'), { status: 500 }); }, doc, win });
  await tick();
  assert.match(text(root.html), new RegExp(en['wt.failed']));
  assert.doesNotMatch(text(root.html), new RegExp(en['wt.none']));
  stop();
});

test('live weights: 404 (no longer linked) clears the section and stops asking', async () => {
  const root = fakeRoot(), { ev, doc, win } = fakeEnv();
  let loads = 0;
  liveWeights(root, { load: async () => { loads++; throw Object.assign(new Error('x'), { status: 404 }); }, doc, win });
  await tick();
  assert.match(text(root.html), /weight is no longer available to you/);
  assert.equal(en['wt.lost'], "This patient's weight is no longer available to you.");
  assert.doesNotMatch(root.html, /kg/);
  ev.visibilitychange(); await tick();
  assert.equal(loads, 1);
});
