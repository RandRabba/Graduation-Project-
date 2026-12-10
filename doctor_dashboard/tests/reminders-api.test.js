// Doctor reminders with the backend (js/data/api.js addReminder / getReminders / deleteReminder, js/pages/reminders.js):
// stored by POST /patients/{id}/reminders, listed from GET /reminders, deleted by DELETE; nothing kept locally, no
// duplicates. fetch and the browser's storage are fakes; each "page" is a fresh copy of api.js. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/reminders.html', search: '', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { CONFIG } = await import('../js/config.js');
const { saveThen } = await import('../js/ui/actions.js');
const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
const FUTURE = Math.floor(Date.now() / 1000) + 86400;
let calls = [], server = [], postStatus = 201, delStatus = 204;
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, ''), method = init.method ?? 'GET', body = init.body ? JSON.parse(init.body) : null;
  calls.push({ path, method, body });
  if (path === '/doctor') return json(200, { id: 'd1', name: 'Dr. Test', email: 'd@example.com' });
  if (path === '/patients') return json(200, { 1: { name: 'Roro', age: 30, sex: null, reportedType: 'Type 1', linkedAt: 1780000000 } });
  if (path === '/reminders') return json(200, server);
  if (path === '/patients/1/reminders' && method === 'POST') {
    if (postStatus !== 201) return json(postStatus, { detail: 'no' });
    const saved = { id: 'srv-' + (server.length + 1), pid: 1, src: 'doctor', st: 'up', ...body };
    server.push(saved);
    return json(201, saved);
  }
  if (path.startsWith('/patients/1/reminders/') && method === 'DELETE') {
    if (delStatus !== 204) return json(delStatus, { detail: 'no' });
    server = server.filter(r => r.id !== decodeURIComponent(path.split('/').pop()));
    return json(204, null);
  }
  if (path.startsWith('/patients/1/')) return json(200, []);
  return json(404, { detail: 'not found' });
};
let n = 0;
const page = () => import(`../js/data/api.js?rem=${++n}`);
const reset = () => { mem.clear(); calls = []; server = []; postStatus = 201; delStatus = 204;
  mem.set('dms-auth', JSON.stringify({ idToken: 'id-1', refreshToken: 'r-1', exp: Date.now() + 3600e3 })); };
const mine = list => list.filter(r => r.src === 'doctor' && r.type !== 'visit');
const FORM = { pid: 1, type: 'glu', title: 'Test glucose', at: FUTURE, rep: 'once', notes: 'Before lunch' };

test('adding sends only the form fields to the patient route, keeps nothing locally, and the list shows it once', async () => {
  reset();
  const a = await page();
  assert.equal(a.API_MODE, true);
  const saved = await a.addReminder(FORM);
  const post = calls.find(c => c.method === 'POST');
  assert.equal(post.path, '/patients/1/reminders');
  assert.deepEqual(post.body, { type: 'glu', title: 'Test glucose', at: FUTURE, rep: 'once', notes: 'Before lunch' });
  assert.equal(saved.id, 'srv-1');
  assert.deepEqual(JSON.parse(mem.get('dms-state') ?? '{"rem":[]}').rem ?? [], []);
  // the page reloads after saving: the new row comes from GET /reminders, exactly once
  const b = await page();
  const list = mine(await b.getReminders());
  assert.deepEqual(list.map(r => [r.id, r.title, r.st]), [['srv-1', 'Test glucose', 'up']]);
});

test('a reminder left in this browser by the demo never shows with the backend', async () => {
  reset();
  mem.set('dms-state', JSON.stringify({ ack: {}, repSeen: {}, chat: {}, ins: {}, rem: [{ id: 'r-local', pid: 1, type: 'glu', title: 'Local', at: FUTURE, rep: 'once', src: 'doctor', st: 'up' }], remdel: ['srv-1'], cons: {} }));
  server = [{ id: 'srv-1', pid: 1, type: 'glu', title: 'From the backend', at: FUTURE, rep: 'once', src: 'doctor', st: 'up' }];
  const list = mine(await (await page()).getReminders());
  assert.deepEqual(list.map(r => r.id), ['srv-1']);   // the local one is not added, the local "deleted" mark is ignored
});

test('a failed save rejects, keeps nothing and reports through the form (no navigation)', async () => {
  reset(); postStatus = 500;
  const a = await page(), log = [];
  const ok = await saveThen(() => a.addReminder(FORM), { done: () => log.push('navigate'), fail: () => log.push('show rem.err_save') });
  assert.equal(ok, false);
  assert.deepEqual(log, ['show rem.err_save']);
  assert.deepEqual(server, []);
  assert.equal(mem.has('dms-state') && JSON.parse(mem.get('dms-state')).rem?.length > 0, false);
});

test('deleting calls the patient route for the doctor\'s own reminder only', async () => {
  reset();
  server = [{ id: 'srv-1', pid: 1, type: 'glu', title: 'Mine', at: FUTURE, rep: 'once', src: 'doctor', st: 'up' }];
  const a = await page();
  await a.deleteReminder('srv-1');
  assert.deepEqual(calls.filter(c => c.method === 'DELETE').map(c => c.path), ['/patients/1/reminders/srv-1']);
  assert.deepEqual(server, []);
  assert.deepEqual(mine(await (await page()).getReminders()), []);
  // something that is not the doctor's own (a derived or unknown id): no request
  calls = [];
  await (await page()).deleteReminder('rx-anything');
  assert.deepEqual(calls.filter(c => c.method === 'DELETE'), []);
});

test('a failed delete rejects so the page can say so', async () => {
  reset(); delStatus = 500;
  server = [{ id: 'srv-1', pid: 1, type: 'glu', title: 'Mine', at: FUTURE, rep: 'once', src: 'doctor', st: 'up' }];
  await assert.rejects((await page()).deleteReminder('srv-1'));
  const p = readFileSync(new URL('../js/pages/reminders.js', import.meta.url), 'utf8');
  assert.match(p, /await saveThen\(\(\) => deleteReminder\(b\.dataset\.del\), \{ done: \(\) => go\(back\), fail: \(\) => \{/);
  assert.match(p, /t\('rem\.err_delete'\)/);
});

test('sending reminders is on with the backend', () => {
  assert.match(readFileSync(new URL('../js/pages/reminders.js', import.meta.url), 'utf8'), /^const REMINDER_SEND_READY = true;$/m);
});
