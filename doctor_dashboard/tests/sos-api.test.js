// SOS calls in API mode (js/data/http.js → js/data/api.js → js/core/notify.js → js/ui/components.js), with fetch and the
// browser's storage replaced by fakes. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/notifications.html', search: '', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { CONFIG } = await import('../js/config.js');
CONFIG.dataSource = 'api';   // before api.js is loaded: it reads the mode once
const { getNotifications, openNotifications, ackNotification, getPatients } = await import('../js/data/api.js');
const { notifText, notifLink, NICON } = await import('../js/ui/components.js');

mem.set('dms-auth', JSON.stringify({ idToken: 'id-1', refreshToken: 'r-1', exp: Date.now() + 3600e3 }));   // signed in

const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
let calls = [];
// Newest first, as the backend answers
const sos = [
  { id: 'sos-1790000300000', at: 1790000300, note: 'I feel dizzy', notified: true, seen: false },
  { id: 'sos-1790000100000', at: 1790000100, note: '', notified: false, seen: false },
  { id: 'sos-1790000000000', at: 1790000000, note: 'Chest pain', notified: true, seen: true },
];
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, '');
  calls.push({ path, init });
  if (path === '/doctor') return json(200, { id: 'd1', name: 'Dr. Roa', email: 'roa@example.com' });
  if (path === '/patients') return json(200, { 1: { name: 'Sobhi', age: 31, sex: null, reportedType: 'Type 1', linkedAt: 1780000000 } });
  if (path === '/reminders') return json(200, []);
  if (path === '/patients/1/sos') return json(200, sos);
  if (path.startsWith('/patients/1/notifications/')) return json(204, null);
  if (path.startsWith('/patients/1/')) return json(200, []);
  return json(404, { detail: 'not found' });
};

test('the dashboard asks for each patient\'s SOS calls when it loads', async () => {
  const p = (await getPatients())[1];
  assert.ok(calls.some(c => c.path === '/patients/1/sos' && c.init.method === 'GET'));
  assert.deepEqual(p.sos.map(s => s.id), sos.map(s => s.id));
});

test('every SOS call is a critical, unreviewed notification', async () => {
  const ns = (await getNotifications()).filter(n => n.kind === 'sos');
  assert.equal(ns.length, 3);
  for (const n of ns) { assert.equal(n.sev, 'crit'); assert.equal(n.ack, null); assert.equal(n.pid, 1); }
  assert.deepEqual(ns.map(n => n.id), sos.map(s => s.id), 'newest first, ids are the backend\'s');
  assert.equal(await openNotifications(), 3, 'the bell counts them');
});

test('the row text tells the doctor what the patient wrote and whether a caregiver knows', async () => {
  const [a, b, c] = (await getNotifications()).filter(n => n.kind === 'sos');
  assert.equal(notifText(a).title, 'SOS call from the patient');
  assert.equal(notifText(a).sub, 'I feel dizzy · Caregiver notified');
  assert.equal(notifText(b).sub, 'No caregiver was notified', 'no note: only the caregiver state');
  assert.equal(notifText(c).sub, 'Chest pain · The caregiver has seen it');
  assert.equal(NICON.sos, 'alert');
  assert.equal(notifLink(a), 'chat.html?p=1');
});

test('Mark reviewed sends the ack for the SOS id and the call stops counting as open', async () => {
  calls = [];
  await ackNotification(1, 'sos-1790000300000');
  const ack = calls.find(c => c.init.method === 'POST');
  assert.equal(ack.path, '/patients/1/notifications/sos-1790000300000/ack');
  const ns = (await getNotifications()).filter(n => n.kind === 'sos');
  assert.ok(ns.find(n => n.id === 'sos-1790000300000').ack > 0);
  assert.equal(ns.filter(n => !n.ack).length, 2);
  assert.equal(await openNotifications(), 2);
});
