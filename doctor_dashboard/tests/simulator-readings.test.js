// Readings of the sensor simulator (src 'simulator', test data) in the doctor dashboard: they are shown in the patient
// file's Recent readings with a Simulator label and are counted nowhere else (not in p.readings, the status, the
// alerts, the averages, the time in range, the trends or the 14-day reports). API mode with fetch and the browser's
// storage replaced by fakes, like readings-api.test.js. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/patient.html', search: '', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { CONFIG } = await import('../js/config.js');
CONFIG.dataSource = 'api';   // before api.js is loaded: it reads the mode once
const { getPatients, useFreshData, getReadings, periodReadings, PAGE_READINGS } = await import('../js/data/api.js');
const { cleanReadings, simulatedReadings, targets, DEFAULT_TG, SOURCES } = await import('../js/core/clinical.js');
const { monitoringView } = await import('../js/ui/patient-dashboards.js');
const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;
const { now } = await import('../js/core/time.js');

mem.set('dms-auth', JSON.stringify({ idToken: 'id-1', refreshToken: 'r-1', exp: Date.now() + 3600e3 }));   // signed in

const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
let calls = [], readingsAnswer = [];
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, '');
  calls.push({ path, init });
  if (path === '/doctor') return json(200, { id: 'd1', name: 'Dr. Roa', email: 'roa@example.com' });
  if (path === '/patients') return json(200, { 1: { name: 'Sobhi', age: 31, sex: null, reportedType: 'Type 1', linkedAt: 1780000000 } });
  if (path === '/reminders') return json(200, []);
  if (path.startsWith('/patients/1/readings')) return json(200, readingsAnswer);
  if (path.startsWith('/patients/1/')) return json(200, []);
  return json(404, { detail: 'not found' });
};

// Every test loads the patient again from the fake backend (getPatients keeps its answer within a page)
const load = async answer => { readingsAnswer = answer; useFreshData(); return (await getPatients())[1]; };

const T = now();
const rd = (id, v, minutesAgo, src) => ({ id, v, at: T - minutesAgo * 60, src, type: 'RBS' });
// a patient with 3 real readings and 3 simulator readings (two critical, one normal), all in the last 24 hours
const real = [rd('manual-1', 110, 300, 'manual'), rd('dexcom-2', 130, 200, 'cgm'), rd('dexcom-3', 150, 100, 'cgm')];
const sim = [rd('simulator-1', 47, 50, 'simulator'), rd('simulator-2', 320, 20, 'simulator'), rd('simulator-3', 90, 5, 'simulator')];

test('the simulator is not a clinical source: cleanReadings drops it', () => {
  assert.deepEqual(SOURCES, ['manual', 'cgm']);
  assert.deepEqual(cleanReadings([...real, ...sim], DEFAULT_TG).map(r => r.id), ['dexcom-3', 'dexcom-2', 'manual-1']);
});

test('simulatedReadings keeps only simulator readings, classified and newest first', () => {
  const list = simulatedReadings([...real, ...sim, rd('x', 100, 1, 'other')], DEFAULT_TG);
  assert.deepEqual(list.map(r => [r.id, r.st]), [['simulator-3', 'ok'], ['simulator-2', 'crit'], ['simulator-1', 'crit']]);
  assert.deepEqual(simulatedReadings(real, DEFAULT_TG), []);
});

test('in the patient data the simulator readings are apart from the readings, status, alerts and numbers', async () => {
  const p = await load([...sim, ...real]);
  assert.deepEqual(p.readings.map(r => r.id), ['dexcom-3', 'dexcom-2', 'manual-1']);
  assert.deepEqual(p.simulated.map(r => r.id), ['simulator-3', 'simulator-2', 'simulator-1']);
  // the two critical simulator readings raise nothing here: no alert, and the status follows the real readings only
  assert.deepEqual(p.alerts, []);
  assert.equal(p.status, 'ok');
  assert.equal(p.ov.last.id, 'dexcom-3');
  assert.equal(p.ov.avg, 130);   // (110 + 130 + 150) / 3: the simulator's 47 / 320 / 90 are not in it
});

test('without simulator readings nothing changes', async () => {
  const p = await load(real);
  assert.deepEqual(p.simulated, []);
  assert.equal(p.readings.length, 3);
});

test('the 3 months of readings of the patient file never include the simulator', async () => {
  await load([...sim, ...real]);
  const res = await getReadings(1, 0);
  assert.deepEqual(res.readings.map(r => r.id), ['dexcom-3', 'dexcom-2', 'manual-1']);
});

test('a full page of 500 readings is still "full" when some of them are simulator readings', async () => {
  // 499 real + 1 simulator = the backend's 500 newest; older readings may exist, so the period must be asked for
  const old = Array.from({ length: PAGE_READINGS - 1 }, (_, i) => rd(`m${i}`, 120, 600 + i, 'manual'));
  const p = await load([rd('simulator-9', 47, 5, 'simulator'), ...old]);
  assert.equal(p.readings.length, PAGE_READINGS - 1);
  assert.equal(p.simulated.length, 1);
  calls = [];
  const since = T - 365 * 86400;   // a period that starts before the oldest reading kept
  await periodReadings(1, since);
  assert.ok(calls.some(c => c.path.startsWith('/patients/1/readings?since=')), 'asked the backend for the whole period');
});

// ---------- the patient file's Recent readings
const link = o => 'patient.html?' + new URLSearchParams(Object.entries(o).filter(([, v]) => v !== null && v !== undefined));
const render = p => monitoringView(p, { q: new URLSearchParams(), link, alerts: { href: a => `patient.html?alert=${a.id}`, ackedAt: () => null }, presets: false, file: true, trends: () => {} }).html;
const rows = html => [...html.matchAll(/<tr data-src="(\w+)"[^>]*>(.*?)<\/tr>/g)].map(m => ({ src: m[1], html: m[2] }));

test('Recent readings list the simulator readings with a Simulator label, newest first, among the real ones', async () => {
  const html = render(await load([...sim, ...real]));
  const list = rows(html);
  assert.deepEqual(list.map(r => r.src), ['simulator', 'simulator', 'simulator', 'cgm', 'cgm', 'manual']);
  assert.deepEqual(list.map(r => Number(r.html.match(/<b>([\d.]+)<\/b>/)[1])), [90, 320, 47, 150, 130, 110]);
  for (const r of list) {
    const label = r.src === 'simulator' ? 'Simulator' : r.src === 'cgm' ? 'Sensor' : 'Manual';
    assert.match(r.html, new RegExp(`<span class="src s-${r.src === 'cgm' ? 'sensor' : r.src}">${label}</span>`));
  }
  // simulator readings are classified like any reading
  assert.match(list[1].html, /pill b-crit/);
  assert.match(list[0].html, /pill b-ok/);
});

test('a Simulator filter chip with its count, and a note that they are test data', async () => {
  const html = render(await load([...sim, ...real]));
  assert.match(html, /<button type="button" data-src="simulator"[^>]*>Simulator <em>3<\/em><\/button>/);
  assert.match(html, /<button type="button" data-src="cgm"[^>]*>Sensor <em>2<\/em><\/button>/);   // the real chips are not counting them
  assert.match(html, /<button type="button" data-src="manual"[^>]*>Manual <em>1<\/em><\/button>/);
  assert.match(html, /<button type="button" data-src="all"[^>]*>All <em>6<\/em><\/button>/);
  assert.match(html, /class="hint gsimnote">Simulator readings are test data/);
});

test('no simulator readings: no Simulator chip and no note', async () => {
  const html = render(await load(real));
  assert.doesNotMatch(html, /data-src="simulator"|gsimnote|Simulator/);
  assert.equal(rows(html).length, 3);
});

test('only simulator readings in the last 24 hours: they are listed, but there is still no "last reading"', async () => {
  const p = await load(sim);
  assert.equal(p.readings.length, 0);
  assert.equal(p.ov.last, null);
  assert.equal(rows(render(p)).length, 3);
});

test('both languages have the new texts', () => {
  for (const k of ['glu.simulator', 'glu.sim_note']) {
    assert.ok(en[k] && ar[k], k);
  }
  assert.equal(ar['glu.simulator'], 'محاكي');   // the same word as the Patient App and the Caregiver App
});
