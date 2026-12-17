// Body weights in API mode (js/data/http.js loadFromApi → js/data/api.js → the Overview), with fetch and the browser's
// storage replaced by fakes. A patient whose weights cannot be loaded still opens (the Weight section says so). Run: npm test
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
const { getPatients, getNotifications } = await import('../js/data/api.js');
const { overviewView } = await import('../js/ui/overview.js');

mem.set('dms-auth', JSON.stringify({ idToken: 'id-1', refreshToken: 'r-1', exp: Date.now() + 3600e3 }));   // signed in

const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
const T = 1797000000, D = 86400;
const weights = [
  { id: 'mi_scale_2-2', kg: 56.35, heightCm: 165, bmi: 20.7, at: T, src: 'mi_scale_2' },
  { id: 'manual-1', kg: 57, heightCm: 165, bmi: 20.9, at: T - 7 * D, src: 'manual' },
];
let calls = [];
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, '');
  calls.push({ path, init });
  if (path === '/doctor') return json(200, { id: 'd1', name: 'Dr. Roa', email: 'roa@example.com' });
  if (path === '/patients') return json(200, {
    1: { name: 'Sobhi', age: 31, sex: null, reportedType: 'Type 1', linkedAt: 1780000000 },
    2: { name: 'Other', age: 40, sex: null, reportedType: 'Type 2', linkedAt: 1780000000 },
  });
  if (path === '/reminders') return json(200, []);
  if (path === '/patients/1/weights') return json(200, weights);
  if (path === '/patients/2/weights') return json(500, { detail: 'boom' });
  if (/^\/patients\/[12]\//.test(path)) return json(200, []);
  return json(404, { detail: 'not found' });
};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/[⁦-⁩]/g, '').replace(/\s+/g, ' ').trim();

test('the dashboard asks for each linked patient\'s weights when it loads', async () => {
  const ps = await getPatients();
  for (const id of [1, 2]) assert.ok(calls.some(c => c.path === `/patients/${id}/weights` && c.init.method === 'GET'), `patient ${id}`);
  assert.deepEqual(ps[1].weights.map(w => w.id), ['mi_scale_2-2', 'manual-1']);
});

test('the Overview shows the latest weight, its height and BMI, and the trend', async () => {
  const p = (await getPatients())[1], notifs = (await getNotifications()).filter(n => n.pid === 1);
  const s = text(overviewView(p, { id: 1, notifs }).html);
  assert.match(s, /Latest weight 56\.35 kg/);
  assert.match(s, /Height \(this reading\) 165 cm/);
  assert.match(s, /BMI 20\.7/);
  assert.match(s, /Change −0\.65 kg/);
  assert.match(s, /Weight trend/);
});

test('weights that fail to load do not stop the page: that patient\'s section says so', async () => {
  const ps = await getPatients();
  assert.equal(ps[2].weights, null);
  assert.equal(ps[2].name, 'Other', 'the rest of the patient still loads');
  const s = text(overviewView(ps[2], { id: 2, notifs: [] }).html);
  assert.match(s, /The weight records could not be loaded\./);
});
