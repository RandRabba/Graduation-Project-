// The patient file's 3 months of glucose readings in API mode (js/data/api.js getReadings), with fetch and the browser's
// storage replaced by fakes. The page load itself still asks for the newest readings only (unchanged). Run: npm test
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
const { getPatients, getReadings, READINGS_MAX } = await import('../js/data/api.js');

mem.set('dms-auth', JSON.stringify({ idToken: 'id-1', refreshToken: 'r-1', exp: Date.now() + 3600e3 }));   // signed in

const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
let calls = [], answer = [], status = 200;
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, '');
  calls.push({ path, init });
  if (path === '/doctor') return json(200, { id: 'd1', name: 'Dr. Roa', email: 'roa@example.com' });
  if (path === '/patients') return json(200, { 1: { name: 'Sobhi', age: 31, sex: null, reportedType: 'Type 1', linkedAt: 1780000000 } });
  if (path === '/reminders') return json(200, []);
  if (path.startsWith('/patients/1/readings?')) return json(status, answer);
  if (path.startsWith('/patients/1/')) return json(200, []);
  return json(404, { detail: 'not found' });
};
const reading = (i, v = 120, src = 'manual') => ({ id: `r${i}`, v, at: 1790000000 - i * 600, src, type: 'RBS' });

test('the page load is unchanged: the newest readings, without since or limit', async () => {
  await getPatients();
  assert.ok(calls.some(c => c.path === '/patients/1/readings'));
});

test('the patient file asks for every reading since the start of the 3 months, at most READINGS_MAX', async () => {
  calls = []; answer = [reading(0, 250), reading(1, 50), reading(2, 130, 'cgm')];
  const res = await getReadings(1, 1789000000.7);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, `/patients/1/readings?since=1789000000&limit=${READINGS_MAX}`);
  assert.equal(calls[0].init.method, 'GET');
  assert.equal(calls[0].init.headers.Authorization, 'Bearer id-1');
  assert.equal(READINGS_MAX, 2000);   // the backend's maximum
  // classified with the patient's targets, newest first
  assert.deepEqual(res.readings.map(r => [r.id, r.st]), [['r0', 'ctrl'], ['r1', 'crit'], ['r2', 'ok']]);
  assert.equal(res.partial, false);
  assert.equal(res.oldest, null);
});

test('a full answer is marked partial, with the oldest reading it covers', async () => {
  answer = Array.from({ length: READINGS_MAX }, (_, i) => reading(i));
  const res = await getReadings(1, 0);
  assert.equal(res.partial, true);
  assert.equal(res.oldest, 1790000000 - (READINGS_MAX - 1) * 600);
  assert.equal(res.readings.length, READINGS_MAX);
});

test('readings the dashboard cannot use are left out; an empty answer is no readings', async () => {
  answer = [reading(0), { id: 'x', v: 100, at: 1, src: 'other' }];
  assert.deepEqual((await getReadings(1, 0)).readings.map(r => r.id), ['r0']);
  answer = [];
  assert.deepEqual(await getReadings(1, 0), { readings: [], partial: false, oldest: null });
});

test('a failed request fails the load (the card then offers Retry)', async () => {
  status = 500;
  await assert.rejects(getReadings(1, 0));
  status = 200;
});

test('a patient that is not in this doctor\'s list is never asked for', async () => {
  calls = [];
  assert.deepEqual(await getReadings(99, 0), { readings: [], partial: false, oldest: null });
  assert.equal(calls.length, 0);
});
