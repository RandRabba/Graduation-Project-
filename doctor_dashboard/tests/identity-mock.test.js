// The doctor's identity with the demo data (?data=mock): a neutral "Demo doctor", never a real name and never
// anything this browser stored. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/profile.html', search: '?data=mock', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };
mem.set('dms-doctor', JSON.stringify({ name: 'Dr. Old Local Name', email: 'old@local.example', hosp: 'City Hospital' }));

const { CONFIG } = await import('../js/config.js');
const api = await import('../js/data/api.js');

test('?data=mock selects the demo data and the tab remembers it', () => {
  assert.equal(CONFIG.dataSource, 'mock');
  assert.equal(mem.get('dms-demo'), 'mock');
  assert.equal(api.API_MODE, false);
  assert.equal(api.TEST_ON, CONFIG.testMode);
});

test('the demo shows a neutral doctor name and no email, whatever is stored', async () => {
  await api.getPatients();
  const d = api.getDoctor();
  assert.equal(d.name, 'Demo doctor');
  assert.equal(d.email, '');
  assert.equal(d.hosp, 'City Hospital');
  assert.deepEqual(JSON.parse(mem.get('dms-doctor')), { hosp: 'City Hospital' });
  await api.saveDoctor({ name: 'Typed', email: 't@example.com' });
  assert.equal(api.getDoctor().name, 'Demo doctor');
  assert.equal('name' in JSON.parse(mem.get('dms-doctor')), false);
});

test('the bundled picture is the demo default', () => {
  assert.equal(api.docPhoto({ photo: 'default' }), api.DEFAULT_PHOTO);
});
