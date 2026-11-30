// Consultations and the Patient App's prescriptions in API mode (js/data/api.js → js/data/http.js), with fetch and
// the browser's storage replaced by fakes. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/consultation.html', search: '', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { CONFIG } = await import('../js/config.js');
CONFIG.dataSource = 'api';   // before api.js is loaded: it reads the mode once
const { addConsultation, syncPrescriptions, getPatients, SYNC_READY } = await import('../js/data/api.js');

mem.set('dms-auth', JSON.stringify({ idToken: 'id-1', refreshToken: 'r-1', exp: Date.now() + 3600e3 }));   // signed in
// A consultation documented in this tab while the dashboard was on test data: it must never show in API mode
const onTestData = { id: 'c-test', at: 1700000000, kind: 'initial', mode: 'in_person', status: 'final', meds: [], plan: 'test data only' };
mem.set('dms-state', JSON.stringify({ ack: {}, repSeen: {}, chat: {}, ins: {}, rem: [], remdel: [], cons: { 1: [onTestData] } }));

const med = (over = {}) => ({ act: 'start', rx: 'rx-1', drug: 'Metformin', route: 'oral', dose: 500, unit: 'mg', freq: 'twice_daily',
  timing: ['with_breakfast', 'with_dinner'], days: null, notes: '', reason: 'First line', ...over });
const record = (over = {}) => ({ at: 1790000000, by: 'Dr. Roa', status: 'final', kind: 'initial', mode: 'in_person', complaint: '', history: '',
  exam: { weight: null, height: null, sys: null, dia: null, hr: null, notes: '' }, dx: { type: 'type2', since: null, conditions: [], notes: '' },
  labs: [], protocol: 'standard', targets: null, meds: [med()], plan: 'Review in two weeks', followUp: null, notes: '', ...over });

const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
let calls = [], backend = [], failing = {};
const syncs = () => calls.filter(c => c.path === '/patients/1/prescriptions/sync');
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, ''), method = init.method ?? 'GET';
  calls.push({ path, method, body: init.body ? JSON.parse(init.body) : undefined });
  if (path === '/doctor') return json(200, { id: 'd1', name: 'Dr. Roa', email: 'roa@example.com' });
  if (path === '/patients') return json(200, { 1: { name: 'Sobhi', age: 31, sex: null, reportedType: 'Type 2', linkedAt: 1780000000 } });
  if (path === '/reminders') return json(200, []);
  if (path === '/patients/1/consultations' && method === 'POST') {
    if (failing.save) return json(422, { detail: 'no' });
    const rec = { id: 'c-' + (backend.length + 1), ...JSON.parse(init.body) };   // the server gives it its id
    backend.push(rec);
    return json(201, rec);
  }
  if (path === '/patients/1/consultations') return json(200, backend);
  if (path === '/patients/1/prescriptions/sync') return failing.sync ? json(500, { detail: 'down' }) : json(200, { synced: JSON.parse(init.body).length });
  if (path.startsWith('/patients/1/')) return json(200, []);
  return json(404, { detail: 'not found' });
};
const stateCons = () => JSON.parse(mem.get('dms-state')).cons[1];
const reset = () => { calls = []; failing = {}; };

test('API mode sends the treatment to the Patient App; test data does not claim to', () => {
  assert.equal(SYNC_READY, true);
});

test('the patient shows the backend consultations only, never the ones written on test data', async () => {
  backend = [{ id: 'c-0', ...record({ at: 1789000000, plan: 'from the backend' }) }];
  const ps = await getPatients();
  assert.deepEqual(ps[1].consultations.map(c => c.id), ['c-0']);
  assert.equal(ps[1].consultations[0].plan, 'from the backend');
});

test('saving a consultation posts it as written, takes the backend\'s id, and keeps no copy in the browser', async () => {
  reset();
  const saved = await addConsultation(1, record({ at: 1790000100, kind: 'follow_up', plan: 'Second visit' }));
  const post = calls.find(c => c.path === '/patients/1/consultations' && c.method === 'POST');
  assert.equal(post.body.plan, 'Second visit');
  assert.ok(!('id' in post.body), 'the browser does not make up an id');
  assert.equal(saved.id, 'c-2');
  assert.deepEqual(stateCons(), [onTestData], 'the page reloads and reads it back from the backend');
});

test('a treatment change is sent to the Patient App: every version, replaced ones too, as the dashboard works them out', async () => {
  reset(); backend = [{ id: 'c-1', ...record({ at: 1790000000 }) }];
  const saved = await addConsultation(1, record({ at: 1790086400, kind: 'follow_up', meds: [med({ act: 'change', dose: 1000, reason: 'HbA1c still high' })] }));
  assert.equal(saved.synced, true);
  const [sync] = syncs();
  assert.equal(syncs().length, 1);
  assert.deepEqual(sync.body.map(p => [p.version_id, p.status, p.dose, p.consultation_id]),
    [['rx-1@c-1', 'replaced', 500, 'c-1'], ['rx-1@c-2', 'active', 1000, 'c-2']]);
  const active = sync.body[1];
  assert.equal(active.patient_id, 1);
  assert.equal(active.prescription_id, 'rx-1');
  assert.equal(active.drug_name, 'Metformin');
  assert.deepEqual([active.unit, active.route, active.frequency, active.times], ['mg', 'oral', 'twice_daily', ['08:00', '19:00']]);
  assert.match(active.start_date, /^\d{4}-\d{2}-\d{2}$/);
  assert.equal(active.end_date, null);
  assert.match(sync.body[0].end_date, /^\d{4}-\d{2}-\d{2}$/, 'a replaced version has its end date');
  // the sync reads the saved consultations from the backend, after saving
  const order = calls.map(c => c.method + ' ' + c.path);
  assert.ok(order.indexOf('POST /patients/1/consultations') < order.indexOf('GET /patients/1/consultations') && order.indexOf('GET /patients/1/consultations') < order.indexOf('POST /patients/1/prescriptions/sync'));
});

test('stopping a medication sends it as stopped', async () => {
  reset();
  await addConsultation(1, record({ at: 1790172800, kind: 'follow_up', meds: [{ act: 'stop', rx: 'rx-1', drug: 'Metformin', reason: 'Not tolerated' }] }));
  const versions = syncs()[0].body;
  assert.ok(versions.length > 0 && versions.every(v => v.status !== 'active'), 'nothing is active any more');
  assert.ok(versions.some(v => v.status === 'stopped'));
});

test('a consultation without a treatment change sends nothing to the Patient App', async () => {
  reset();
  const saved = await addConsultation(1, record({ at: 1790259200, kind: 'follow_up', meds: [{ act: 'continue', rx: 'rx-x', drug: 'Metformin', reason: '' }] }));
  assert.equal(syncs().length, 0);
  assert.equal(saved.synced, false);
  const none = await addConsultation(1, record({ at: 1790259300, kind: 'follow_up', meds: [] }));
  assert.equal(syncs().length, 0);
  assert.equal(none.synced, false);
});

test('a failed send does not undo the save: the answer says synced is false, and Send again can repeat it', async () => {
  reset(); failing.sync = true;
  const before = backend.length;
  const saved = await addConsultation(1, record({ at: 1790345600, kind: 'follow_up', meds: [med({ rx: 'rx-2', drug: 'Gliclazide', dose: 30, freq: 'once_daily', timing: ['with_breakfast'], reason: 'Add on' })] }));
  assert.equal(saved.synced, false);
  assert.equal(backend.length, before + 1, 'the consultation is saved');
  await assert.rejects(syncPrescriptions(1), /500/);
  failing.sync = false;
  assert.ok((await syncPrescriptions(1)) >= 2);
  const added = syncs().at(-1).body.find(v => v.prescription_id === 'rx-2');
  assert.deepEqual([added.drug_name, added.dose, added.status], ['Gliclazide', 30, 'active']);
});

test('a consultation the backend refuses is an error, and nothing is sent to the Patient App', async () => {
  reset(); failing.save = true;
  const before = backend.length;
  await assert.rejects(addConsultation(1, record({ at: 1790432000, kind: 'follow_up' })), /422/);
  assert.equal(syncs().length, 0);
  assert.equal(backend.length, before);
  assert.deepEqual(stateCons(), [onTestData]);
});
