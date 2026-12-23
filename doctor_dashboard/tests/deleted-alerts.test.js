// Critical alerts whose reading the patient deleted (GET /dashboard `deletedAlerts`, GET /patients/{id}/deleted-alerts):
// js/data/http.js → js/data/api.js → js/core/notify.js withDeletedAlerts → the notification row, the patient file and the
// report. API mode with fetch and the browser's storage replaced by fakes, like simulator-readings.test.js. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/notifications.html', search: '', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { CONFIG } = await import('../js/config.js');
CONFIG.dataSource = 'api';   // before api.js is loaded: it reads the mode once
const { getPatients, getNotifications, ackNotification, isAcked, useFreshData } = await import('../js/data/api.js');
const { withDeletedAlerts } = await import('../js/core/notify.js');
const { glucoseStats, targets } = await import('../js/core/clinical.js');
const { notifRow, notifLink, reportAlertItem } = await import('../js/ui/components.js');
const { alertBasis } = await import('../js/ui/clinical-ui.js');
const { monitoringView } = await import('../js/ui/patient-dashboards.js');
const { now } = await import('../js/core/time.js');

const signIn = () => mem.set('dms-auth', JSON.stringify({ idToken: 'id-1', refreshToken: 'r-1', exp: Date.now() + 3600e3 }));
signIn();

const T = now();
const rd = (id, v, minutesAgo, src = 'manual') => ({ id, v, at: T - minutesAgo * 60, src, type: 'RBS' });
const del = (id, v, minutesAgo) => ({ id, v, at: T - minutesAgo * 60, type: v < 70 ? 'critical_low' : 'critical_high' });
const real = [rd('manual-3', 120, 30), rd('manual-2', 300, 120), rd('manual-1', 60, 600), rd('dexcom-1', 150, 900, 'cgm')];
const LABEL = 'Patient deleted this reading';

const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
const PATIENTS = { 1: { name: 'Sobhi', age: 31, sex: null, reportedType: 'Type 1', linkedAt: 1780000000 } };
const DOCTOR = { id: 'd1', name: 'Dr. Roa', email: 'roa@example.com' };
// The fake backend. deleted: the answer for patient 1 (undefined: an older backend, without the key and the route)
let deleted, readings = real, reviewed = [], bundle = true, routeStatus = 200, calls = [];
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, ''), method = init.method ?? 'GET';
  calls.push(`${method} ${path}`);
  const ack = path.match(/^\/patients\/1\/notifications\/([^/]+)\/ack$/);
  if (method === 'POST' && ack) { reviewed = [...reviewed, { id: decodeURIComponent(ack[1]), at: T }]; return json(204, null); }
  if (path === '/dashboard') return bundle ? json(200, { doctor: DOCTOR, patients: PATIENTS, readings: { 1: readings }, sos: { 1: [] }, reminders: [],
    reviewed: { 1: reviewed }, ...(deleted === undefined ? {} : { deletedAlerts: { 1: deleted } }) }) : json(404, { detail: 'Not Found' });
  if (path === '/doctor') return json(200, DOCTOR);
  if (path === '/patients') return json(200, PATIENTS);
  if (path === '/reminders') return json(200, []);
  if (path === '/notifications/reviewed') return json(200, { 1: reviewed });
  if (path === '/patients/1/readings') return json(200, readings);
  if (path === '/patients/1/deleted-alerts') return deleted === undefined ? json(404, { detail: 'Not Found' }) : json(routeStatus, deleted);
  if (path.startsWith('/patients/1/')) return json(200, []);
  return json(404, { detail: 'not found' });
};
const load = async (answer, o = {}) => {
  deleted = answer; readings = o.readings ?? real; bundle = o.bundle ?? true; routeStatus = o.routeStatus ?? 200;
  useFreshData(); return (await getPatients())[1];
};
const glucose = async () => (await getNotifications()).filter(n => n.kind === 'glucose');
const NORMAL = ['a-manual-2', 'a-manual-1'];   // the alerts of `real`: 300 (critical) and 60 (low)

test('a deleted critical reading is a critical, labelled notification among the normal ones', async () => {
  const p = await load([del('manual-9', 340, 60), del('manual-8', 45, 700)]);
  assert.deepEqual(p.alerts.map(a => a.id), ['a-manual-9', 'a-manual-2', 'a-manual-1', 'a-manual-8'], 'newest first');
  const n = (await glucose()).find(x => x.id === 'a-manual-9');
  assert.deepEqual([n.sev, n.ack, n.at, n.a], ['crit', null, T - 3600, { st: 'crit', v: 340, n: 1, deleted: true }]);
  const html = notifRow(n, p.name);
  assert.match(html, /Critical glucose: 340 mg\/dL/);
  assert.ok(html.includes(LABEL));
  for (const id of NORMAL) assert.ok(!notifRow((await glucose()).find(x => x.id === id), p.name).includes(LABEL));
});

test('never two alerts for one reading: a reading that is still there keeps its own alert, unlabelled', async () => {
  const p = await load([del('manual-2', 300, 120), del('manual-3', 340, 30), del('manual-9', 340, 60), del('manual-9', 340, 60)]);
  assert.deepEqual(p.alerts.map(a => a.id), ['a-manual-9', ...NORMAL]);
  assert.equal(p.alerts.find(a => a.id === 'a-manual-2').deleted, undefined);
});

test('reviewed before the reading was deleted: it stays reviewed after, also after a reload', async () => {
  reviewed = [];
  const own = [...real, rd('manual-9', 340, 60)];
  await load([], { readings: own });
  assert.equal((await glucose()).find(n => n.id === 'a-manual-9').ack, null);
  calls = [];
  await ackNotification(1, 'a-manual-9');
  assert.deepEqual(calls, ['POST /patients/1/notifications/a-manual-9/ack']);
  mem.clear(); signIn();   // the browser was closed: only the backend remembers the review
  await load([del('manual-9', 340, 60)]);   // meanwhile the patient deleted the reading
  const n = (await glucose()).find(x => x.id === 'a-manual-9');
  assert.equal(n.a.deleted, true);
  assert.equal(n.ack, T);
  reviewed = [];
});

test('a deleted alert can be reviewed itself, and stays reviewed after a reload', async () => {
  reviewed = [];
  await load([del('manual-9', 340, 60)]);
  await ackNotification(1, 'a-manual-9');
  mem.clear(); signIn();
  await load([del('manual-9', 340, 60)]);
  assert.equal(isAcked(1, 'a-manual-9'), T);
  assert.equal((await glucose()).filter(n => !n.ack).length, NORMAL.length);
  reviewed = [];
});

test('null, a missing key or a damaged list never breaks the page or the normal alerts', async () => {
  for (const bad of [undefined, null, [], {}, 'x', [null, {}, { id: 'manual-9' }, { id: 'manual-9', v: '340', at: T }, { id: 'manual-9', v: 340 }, { id: '', v: 340, at: T }]]) {
    const p = await load(bad);
    assert.deepEqual(p.alerts.map(a => a.id), NORMAL, JSON.stringify(bad));
    assert.equal((await glucose()).length, NORMAL.length);
  }
  const same = [{ id: 'a-1', at: 1 }];
  assert.equal(withDeletedAlerts(same, null), same);
});

test('a backend without GET /dashboard: the separate route is asked, and a failure there is not fatal', async () => {
  calls = [];
  assert.equal((await load([del('manual-9', 340, 60)], { bundle: false })).alerts[0].id, 'a-manual-9');
  assert.ok(calls.includes('GET /patients/1/deleted-alerts'));
  assert.deepEqual((await load(undefined, { bundle: false })).alerts.map(a => a.id), NORMAL);              // 404
  assert.deepEqual((await load([], { bundle: false, routeStatus: 500 })).alerts.map(a => a.id), NORMAL);   // failed
});

test('statistics, status and every other part of the patient are the same with and without deleted alerts', async () => {
  const { alerts: a0, ...before } = await load([]);
  const { alerts: a1, ...after } = await load([del('manual-9', 340, 60), del('manual-8', 45, 700)]);
  assert.equal(a1.length, a0.length + 2);
  assert.deepEqual(after, before);   // readings, status, overview numbers, reports, flags...
  assert.deepEqual(glucoseStats(after.readings, targets(after)), glucoseStats(before.readings, targets(before)));
  // the trend and the figures of the patient file, without its alert list
  const view = p => monitoringView(p, { q: new URLSearchParams(), link: () => '#', file: true, presets: false }).html;
  assert.equal(view({ ...after, alerts: a1 }), view({ ...before, alerts: a0 }));
});

test('the link opens the alert in the patient file, with a sentence instead of an empty table', async () => {
  const p = await load([del('manual-9', 340, 60)]);
  const n = (await glucose()).find(x => x.id === 'a-manual-9');
  const asked = new URLSearchParams(notifLink(n).split('?')[1].split('#')[0]).get('alert');
  const a = p.alerts.find(x => x.id === asked);
  assert.ok(a.deleted);
  for (const compact of [false, true]) {
    const html = alertBasis(p, a, true, compact);
    assert.doesNotMatch(html, /<table|0 readings/);
    assert.match(html, /The patient deleted this reading in the app/);
    assert.match(html, /&gt; 250 mg\/dL/);
  }
  assert.ok(alertBasis(p, a, true).includes(LABEL));
  const normal = alertBasis(p, p.alerts.find(x => x.id === 'a-manual-2'), true);
  assert.match(normal, /<table/);
  assert.ok(!normal.includes(LABEL));
});

test('the alert list of the patient file labels only the deleted one', async () => {
  const p = await load([del('manual-9', 340, 60)]);
  for (const file of [true, false]) {
    const { html } = monitoringView(p, { q: new URLSearchParams(), link: () => '#', file, presets: false,
      alerts: { href: a => `?alert=${a.id}`, ackedAt: () => null } });
    const rows = html.split('<div class="arow"').slice(1), labelled = rows.filter(r => r.includes(LABEL));
    assert.equal(rows.length, 3);
    assert.equal(labelled.length, 1);
    assert.match(labelled[0], /alert=a-manual-9/);
  }
});

test('the report labels it too', async () => {
  const p = await load([del('manual-9', 340, 60)]);
  assert.ok(reportAlertItem(p.alerts[0], 'crit_hi').includes(`· ${LABEL}</li>`));
  assert.ok(!reportAlertItem(p.alerts[1], 'crit_hi').includes(LABEL));
  assert.match(readFileSync(new URL('../js/pages/reports.js', import.meta.url), 'utf8'), /al\.slice\(0, ALERTS_SHOWN\)\.map\(a => reportAlertItem\(a, sevOf\(a\)\)\)/);
});

test('Arabic: the notification row, the patient file and the report', () => {
  const url = f => JSON.stringify(new URL(f, import.meta.url).href);
  // the language is read once, when i18n.js loads: a separate process
  const code = `globalThis.localStorage = { getItem: k => (k === 'dms-lang' ? 'ar' : null), setItem() {}, removeItem() {} };
    globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
    globalThis.location = { pathname: '/', search: '?data=mock', hash: '', replace() {} }; globalThis.document = { documentElement: {}, cookie: '' };
    const { notifRow, reportAlertItem } = await import(${url('../js/ui/components.js')});
    const { alertBasis } = await import(${url('../js/ui/clinical-ui.js')});
    const { monitoringView } = await import(${url('../js/ui/patient-dashboards.js')});
    const { getPatients } = await import(${url('../js/data/api.js')});
    const p = Object.values(await getPatients())[0];
    const a = { id: 'a-manual-9', st: 'crit', v: 340, at: ${T - 3600}, n: 1, end: ${T - 3600}, deleted: true };
    const list = monitoringView({ ...p, alerts: [a] }, { q: new URLSearchParams(), link: () => '#', file: true, presets: false, alerts: { href: () => '#', ackedAt: () => null } }).html;
    console.log(JSON.stringify([notifRow({ id: a.id, pid: 1, kind: 'glucose', sev: 'crit', at: a.at, a }, 'x'), reportAlertItem(a, 'crit_hi'), alertBasis(p, a, true), list.split('<div class="arow"')[1]]));`;
  const out = JSON.parse(execFileSync(process.execPath, ['--input-type=module', '-e', code], { encoding: 'utf8' }));
  assert.equal(out.length, 4);
  for (const html of out) { assert.ok(html.includes('حذف المريض هذه القراءة'), html); assert.ok(!html.includes(LABEL)); }
});
