// Account security (password, sign-in email) through Firebase Authentication, notification reviews kept by the backend
// (they survive a new browser session), and the page data in one request (GET /dashboard, with the older routes as a
// fallback). fetch and the browser's storage are replaced by fakes. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/profile.html', search: '', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { CONFIG } = await import('../js/config.js');
CONFIG.dataSource = 'api';
const auth = await import('../js/data/auth.js');
const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;
const src = f => readFileSync(new URL(f, import.meta.url), 'utf8');

const b64 = o => Buffer.from(JSON.stringify(o)).toString('base64url');
const jwt = (uid, email) => `${b64({ alg: 'none' })}.${b64({ user_id: uid, sub: uid, email })}.sig`;
const signIn = (uid = 'd1', email = 'doc@example.com') => mem.set('dms-auth', JSON.stringify({ idToken: jwt(uid, email), refreshToken: 'r', exp: Date.now() + 3600e3 }));
const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });

// A fake Firebase Authentication + backend
let password = 'Oldpass123', fb = [], bundle = true, reviewed = {}, calls = [];
globalThis.fetch = async (url, init = {}) => {
  const u = String(url), body = init.body ? JSON.parse(init.body) : null;
  if (u.includes('accounts:signInWithPassword')) {
    fb.push(['signIn', body.email]);
    return body.password === password ? json(200, { localId: 'd1', idToken: jwt('d1', body.email), refreshToken: 'r2', expiresIn: '3600' })
      : json(400, { error: { message: 'INVALID_LOGIN_CREDENTIALS' } });
  }
  if (u.includes('accounts:update')) {
    fb.push(['update', Object.keys(body).sort().join(',')]);
    if (body.password.length < 6) return json(400, { error: { message: 'WEAK_PASSWORD : Password should be at least 6 characters' } });
    password = body.password;
    return json(200, { localId: 'd1', idToken: jwt('d1', 'doc@example.com'), refreshToken: 'r3', expiresIn: '3600' });
  }
  if (u.includes('accounts:sendOobCode')) {
    fb.push(['oob', body.requestType, body.newEmail]);
    return body.newEmail === 'taken@example.com' ? json(400, { error: { message: 'EMAIL_EXISTS' } }) : json(200, { email: 'doc@example.com' });
  }
  const path = u.replace(CONFIG.apiBaseUrl, '');
  calls.push(path);
  if (path === '/dashboard') return bundle ? json(200, {
    doctor: { id: 'd1', name: 'Dr. One', email: 'doc@example.com', specialty: '', hospital: '', phone: '', location: '' },
    patients: { 1: { name: 'P', age: 40, sex: null, reportedType: 'Type 2', linkedAt: 1780000000 } },
    readings: { 1: [] }, meals: { 1: [] }, consultations: { 1: [] }, doses: { 1: [] }, requests: { 1: [] }, ins: { 1: [] },
    chat: { 1: [['patient', 'hello', 1790000000]] }, sos: { 1: [] }, weights: { 1: [] }, reminders: [], reviewed,
  }) : json(404, { detail: 'Not Found' });
  if (path === '/doctor') return json(200, { id: 'd1', name: 'Dr. One', email: 'doc@example.com' });
  if (path === '/patients') return json(200, { 1: { name: 'P', age: 40, sex: null, reportedType: 'Type 2', linkedAt: 1780000000 } });
  if (path === '/reminders') return json(200, []);
  if (path === '/notifications/reviewed') return json(200, reviewed);
  if (path === '/patients/1/chat') return json(200, [['patient', 'hello', 1790000000]]);
  if (path.startsWith('/patients/1/')) return json(200, []);
  return json(404, { detail: 'Not Found' });
};

test('password change: the current password is confirmed first, then Firebase updates it; new tokens are kept', async () => {
  signIn(); fb = [];
  await auth.changePassword('Oldpass123', 'Newpass123');
  assert.deepEqual(fb, [['signIn', 'doc@example.com'], ['update', 'idToken,password,returnSecureToken']]);
  assert.equal(password, 'Newpass123');
  assert.equal(JSON.parse(mem.get('dms-auth')).refreshToken, 'r3', 'still signed in, with the new session');
  assert.ok(![...mem.values()].some(v => v.includes('Newpass123') || v.includes('Oldpass123')), 'no password is ever stored');
});

test('password change: a wrong current password changes nothing; a weak one is refused by Firebase', async () => {
  signIn(); fb = [];
  await assert.rejects(auth.changePassword('wrong', 'Another123'), e => e.code === 'INVALID_LOGIN_CREDENTIALS');
  assert.deepEqual(fb.map(x => x[0]), ['signIn']);
  assert.equal(password, 'Newpass123');
  await assert.rejects(auth.changePassword('Newpass123', 'abc'), e => e.code === 'WEAK_PASSWORD');
  mem.delete('dms-auth');
  await assert.rejects(auth.changePassword('Newpass123', 'Another123'), e => e.code === 'SESSION');
});

test('email change: verified by a link sent to the new address (never changed directly)', async () => {
  signIn(); fb = [];
  await auth.requestEmailChange('Newpass123', ' New.Doc@Example.com ');
  assert.deepEqual(fb, [['signIn', 'doc@example.com'], ['oob', 'VERIFY_AND_CHANGE_EMAIL', 'new.doc@example.com']]);
  assert.ok(!fb.some(x => x[0] === 'update'), 'accounts:update is never used to set the email');
  await assert.rejects(auth.requestEmailChange('Newpass123', 'taken@example.com'), e => e.code === 'EMAIL_EXISTS');
  await assert.rejects(auth.requestEmailChange('Newpass123', 'doc@example.com'), e => e.code === 'SAME_EMAIL');
  await assert.rejects(auth.requestEmailChange('bad', 'x@example.com'), e => e.code === 'INVALID_LOGIN_CREDENTIALS');
});

test('the page data comes in ONE request; the reviews kept by the backend count after a new browser session', async () => {
  signIn(); calls = [];
  reviewed = { 1: [{ id: 'msg-1-1790000000', at: 1790000100 }] };
  const api = await import('../js/data/api.js?fresh=1');
  const n = (await api.getNotifications()).find(x => x.id === 'msg-1-1790000000');
  assert.deepEqual(calls, ['/dashboard']);
  assert.equal(sessionStorage.getItem('dms-state'), null, 'a new session: nothing reviewed in this browser');
  assert.equal(n.ack, 1790000100, 'reviewed (by the backend\'s record)');
  assert.equal(await api.unreadMessages(), 0);
});

test('an older backend without GET /dashboard: the separate requests, the same result', async () => {
  signIn(); mem.delete('dms-api-cache'); calls = []; bundle = false;
  const api = await import('../js/data/api.js?fresh=2');
  const n = (await api.getNotifications()).find(x => x.id === 'msg-1-1790000000');
  assert.equal(calls[0], '/dashboard');
  assert.ok(calls.includes('/notifications/reviewed') && calls.includes('/patients/1/chat'));
  assert.equal(n.ack, 1790000100);
  bundle = true;
});

test('pages: one chat box (no instruction mode), a compact notification filter, the short Link text, no sign-out card', () => {
  const chat = src('../js/pages/chat.js'), notif = src('../js/pages/notifications.js'), pats = src('../js/pages/patients.js'), prof = src('../js/pages/profile.js');
  assert.doesNotMatch(chat, /name="mode"|cmode|addInstruction/);
  assert.match(chat, /await sendMessage\(id, o\.text, mid\)/);
  assert.match(notif, /<select id="kind"/);
  assert.doesNotMatch(notif, /class="seg"/);
  assert.match(pats, /tt\('link\.help2'\)/);
  assert.doesNotMatch(pats, /link\.single|link\.name_hint/);
  assert.doesNotMatch(prof, /signout/);
  assert.equal(en['link.help2'], 'Generate a linking code and share it with your patient. The patient enters this code in the Patient App to connect their account with yours.');
  for (const k of Object.keys(en).filter(k => /^(prof2|n2)\./.test(k) || k === 'link.help2')) assert.ok(ar[k] && ar[k] !== en[k], k);
});
