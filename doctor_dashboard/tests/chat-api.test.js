// Chat in API mode (js/data/api.js → js/data/http.js), with fetch and the browser's storage replaced by fakes.
// Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/chat.html', search: '', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { CONFIG } = await import('../js/config.js');
CONFIG.dataSource = 'api';   // before api.js is loaded: it reads the mode once
const { getChat, sendMessage, ackNotification, addInstruction, getPatients } = await import('../js/data/api.js');

mem.set('dms-auth', JSON.stringify({ idToken: 'id-1', refreshToken: 'r-1', exp: Date.now() + 3600e3 }));   // signed in
// A message the doctor wrote earlier in this tab while the dashboard was on test data: it must never show in API mode
mem.set('dms-state', JSON.stringify({ ack: {}, repSeen: {}, chat: { 1: [['doctor', 'written on test data', 1]] }, ins: { 1: [['instruction written on test data', 1]] }, rem: [], remdel: [], cons: {} }));

const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
let calls;
const stored = [['patient', 'I had a low of 51 last night', 1790000100], ['doctor', 'Take 2 units less', 1790000200]];
const storedIns = [['Check your glucose before every meal', 1790000200], ['Drink more water', 1790000100]];
let sendStatus = 201;
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, '');
  (calls ??= []).push({ path, init });
  if (path === '/doctor') return json(200, { id: 'd1', name: 'Dr. Roa', email: 'roa@example.com' });
  if (path === '/patients') return json(200, { 1: { name: 'Sobhi', age: 31, sex: null, reportedType: 'Type 1', linkedAt: 1780000000 } });
  if (path === '/reminders') return json(200, []);
  if (path === '/patients/1/chat' && init.method === 'POST') return sendStatus === 201 ? json(201, ['doctor', JSON.parse(init.body).text, 1790000300]) : json(sendStatus, { detail: 'no' });
  if (path === '/patients/1/chat') return json(200, stored);
  if (path === '/patients/1/instructions' && init.method === 'POST') return json(201, [JSON.parse(init.body).text, 1790000300]);
  if (path === '/patients/1/instructions') return json(200, storedIns);
  if (path.startsWith('/patients/1/notifications/')) return json(204, null);
  if (path.startsWith('/patients/1/')) return json(200, []);
  return json(404, { detail: 'not found' });
};
const stateChat = () => JSON.parse(mem.get('dms-state')).chat[1];

test('getChat shows the backend conversation only, never what was written on test data', async () => {
  assert.deepEqual(await getChat(1), stored);
  assert.ok(calls.some(c => c.path === '/patients/1/chat' && c.init.method === 'GET'));
});

test('sendMessage posts the text to the backend and keeps no copy in the browser', async () => {
  calls = [];
  await sendMessage(1, 'Please send me this week\'s readings');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, '/patients/1/chat');
  assert.equal(calls[0].init.method, 'POST');
  assert.deepEqual(JSON.parse(calls[0].init.body), { text: 'Please send me this week\'s readings' });
  assert.equal(calls[0].init.headers.Authorization, 'Bearer id-1');
  assert.deepEqual(stateChat(), [['doctor', 'written on test data', 1]], 'the page reloads and reads the stored message');
});

test('sendMessage sends the message id made in the browser, for a safe retry and the live stream', async () => {
  const { newMessageId } = await import('../js/data/api.js');
  const a = newMessageId(), b = newMessageId();
  assert.match(a, /^[A-Za-z0-9]{20}$/);
  assert.notEqual(a, b);
  calls = [];
  await sendMessage(1, 'Hello', a);
  assert.deepEqual(JSON.parse(calls[0].init.body), { text: 'Hello', id: a });
});

test('a message the backend refuses is an error and is not kept', async () => {
  sendStatus = 422;
  await assert.rejects(sendMessage(1, 'x'), /422/);
  assert.deepEqual(stateChat(), [['doctor', 'written on test data', 1]]);
  sendStatus = 201;
});

test('reviewing a notification (opening a conversation) is stored by the backend', async () => {
  calls = [];
  await ackNotification(1, 'msg-1-1790000100');
  assert.equal(calls[0].path, '/patients/1/notifications/msg-1-1790000100/ack');
  assert.equal(calls[0].init.method, 'POST');
});

test('instructions: the patient shows the backend ones only, never what was written on test data', async () => {
  const ps = await getPatients();
  assert.deepEqual(ps[1].ins, storedIns);
});

test('addInstruction posts the text to the backend and keeps no copy in the browser', async () => {
  calls = [];
  await addInstruction(1, 'Take your insulin 15 minutes before eating');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, '/patients/1/instructions');
  assert.equal(calls[0].init.method, 'POST');
  assert.deepEqual(JSON.parse(calls[0].init.body), { text: 'Take your insulin 15 minutes before eating' });
  assert.deepEqual(JSON.parse(mem.get('dms-state')).ins[1], [['instruction written on test data', 1]]);
});
