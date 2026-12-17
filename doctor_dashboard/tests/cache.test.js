// The 30-second page-data cache of the backend mode (js/data/cache.js, used by js/data/api.js, dropped by
// js/data/auth.js and js/data/http.js), and patient.html's readings loading in parallel. fetch, sessionStorage,
// localStorage and location are fakes; each "page" is a fresh copy of api.js (as a real page navigation gives).
// Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/index.html', search: '', hash: '', replaced: null, replace(u) { this.replaced = u; } };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { CONFIG } = await import('../js/config.js');
const cache = await import('../js/data/cache.js');
const auth = await import('../js/data/auth.js');
const { http } = await import('../js/data/http.js');

// A Firebase-like ID token for a uid (only its payload matters here; the backend is the one that verifies tokens)
const b64 = o => Buffer.from(JSON.stringify(o)).toString('base64url');
const jwt = uid => `${b64({ alg: 'none' })}.${b64({ user_id: uid, sub: uid })}.sig`;
const signInAs = uid => mem.set('dms-auth', JSON.stringify({ idToken: jwt(uid), refreshToken: 'r-' + uid, exp: Date.now() + 3600e3 }));
const uidOf = init => auth.tokenUid(String(init.headers?.Authorization ?? '').replace('Bearer ', ''));

const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
let calls = [], hold = null, answer401 = false, failWrites = false, sosNow = [], sosStatus = 200, chatNow = [];
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, ''), method = init.method ?? 'GET', uid = uidOf(init);
  calls.push({ path, method, uid });
  if (answer401) return json(401, { detail: 'expired' });
  if (method !== 'GET') return failWrites ? json(500, { detail: 'down' }) : json(201, {});
  if (path === '/doctor') return json(200, { id: uid, name: uid === 'doc1' ? 'Dr. One' : 'Dr. Two', email: uid + '@example.com' });
  if (path === '/patients') { if (hold) await hold; return json(200, { 1: { name: 'Patient of ' + uid, age: 40, sex: null, reportedType: 'Type 2', linkedAt: 1780000000 } }); }
  if (path.startsWith('/patients/1/readings?')) return json(200, [{ id: 'r0', v: 120, at: 1790000000, src: 'manual', type: 'RBS' }]);
  if (path === '/patients/9/readings' || path.startsWith('/patients/9/readings?')) return json(404, { detail: 'Patient not found' });
  if (path === '/reminders') return json(200, []);
  if (path === '/patients/1/sos') return sosStatus === 200 ? json(200, sosNow) : json(sosStatus, { detail: 'no' });
  if (path === '/patients/1/chat') return json(200, chatNow);
  if (path.startsWith('/patients/1/')) return json(200, []);
  return json(404, { detail: 'not found' });
};

let n = 0;
const page = () => import(`../js/data/api.js?page=${++n}`);   // a new page: nothing kept in memory, only the tab's storage
const kept = () => JSON.parse(mem.get(cache.CACHE_KEY) ?? 'null');
const reset = () => { mem.clear(); calls = []; hold = null; answer401 = false; failWrites = false; sosNow = []; sosStatus = 200; chatNow = []; location.replaced = null; };
const sos = (id, at) => ({ id, at, note: 'help', notified: true, seen: false });
const leaves = async p => (await Promise.race([p.then(() => 'continued'), new Promise(r => setTimeout(() => r('waiting'), 30))])) === 'waiting';

// ---- the cache itself ------------------------------------------------------------------------------------------

test('a copy is used for 30 seconds, then deleted when read', () => {
  reset();
  cache.writeCache('doc1', { doctor: { name: 'Dr. One' } }, 1_000_000);
  assert.deepEqual(cache.readCache('doc1', 1_000_000 + 29_999), { doctor: { name: 'Dr. One' } });
  assert.equal(cache.readCache('doc1', 1_000_000 + 30_000), null);
  assert.equal(mem.has(cache.CACHE_KEY), false);
  assert.equal(cache.CACHE_TTL, 30_000);
});

test('a copy belongs to one uid: another account never gets it, and it is deleted', () => {
  reset();
  cache.writeCache('doc1', { doctor: { name: 'Dr. One' } });
  assert.equal(cache.readCache('doc2'), null);
  assert.equal(mem.has(cache.CACHE_KEY), false);
  cache.writeCache('doc1', { x: 1 });
  for (const bad of [null, undefined, '', 5]) assert.equal(cache.readCache(bad), null);
  cache.writeCache(null, { x: 1 }); cache.writeCache('', { x: 1 });
  assert.equal(mem.has(cache.CACHE_KEY), false);
});

test('a damaged or future-dated copy is not used', () => {
  reset();
  mem.set(cache.CACHE_KEY, '{not json');
  assert.equal(cache.readCache('doc1'), null);
  mem.set(cache.CACHE_KEY, JSON.stringify({ uid: 'doc1', at: Date.now() + 60_000, data: { x: 1 } }));
  assert.equal(cache.readCache('doc1'), null);
  mem.set(cache.CACHE_KEY, JSON.stringify({ uid: 'doc1', at: Date.now(), data: null }));
  assert.equal(cache.readCache('doc1'), null);
});

test('tokenUid reads the uid of a Firebase ID token and nothing else', () => {
  assert.equal(auth.tokenUid(jwt('doc1')), 'doc1');
  for (const bad of ['id-1', '', null, 'a.b.c', `${b64({})}.${b64({ other: 1 })}.s`]) assert.equal(auth.tokenUid(bad), null, String(bad));
});

// ---- pages: reuse, expiry, accounts, sign-out ------------------------------------------------------------------

test('the next page within 30 seconds reuses the data without asking the backend again', async () => {
  reset(); signInAs('doc1');
  const a = await page();
  assert.equal(Object.values(await a.getPatients())[0].name, 'Patient of doc1');
  assert.ok(calls.length > 0);
  assert.equal(kept().uid, 'doc1');
  calls = [];
  const b = await page();
  assert.equal(Object.values(await b.getPatients())[0].name, 'Patient of doc1');
  assert.equal(b.getDoctor().name, 'Dr. One');
  // only the SOS calls are asked again (never kept); everything else comes from the copy. GET /sos first (one request
  // for every patient); this fake backend is an older one without it (404), so one request per patient follows
  assert.deepEqual(calls.map(c => c.path), ['/sos', '/patients/1/sos']);
});

// ---- SOS, Notifications and the chat refresh are always fresh ------------------------------------------------------

test('SOS calls are never saved in the copy', async () => {
  reset(); signInAs('doc1'); sosNow = [sos('s1', 1790000000)];
  const a = await page();
  assert.equal((await a.getPatients())[1].sos.length, 1);
  assert.equal('sos' in kept().data, false);
  assert.ok(kept().data.chat);   // ordinary data is kept
});

test('a page that uses the copy shows a new SOS call at once, asked once per page', async () => {
  reset(); signInAs('doc1');
  await (await page()).getPatients();
  sosNow = [sos('s-new', 1790000500)];   // the patient pressed SOS after the copy was saved
  calls = [];
  const b = await page();
  const ps = await b.getPatients();
  assert.deepEqual(ps[1].sos.map(x => x.id), ['s-new']);
  const n = await b.getNotifications();
  assert.ok(n.some(x => x.kind === 'sos' && x.id === 's-new' && x.sev === 'crit'));
  await b.openNotifications(); await b.getPatients();
  assert.equal(calls.filter(c => c.path === '/patients/1/sos').length, 1);
  assert.equal(calls.filter(c => c.path === '/sos').length, 1);
  assert.equal(calls.length, 2);
});

test('an old copy that still holds SOS calls never shows them', async () => {
  reset(); signInAs('doc1');
  await (await page()).getPatients();
  mem.set(cache.CACHE_KEY, JSON.stringify({ ...kept(), data: { ...kept().data, sos: { 1: [sos('stale', 1)] } } }));
  sosNow = [];
  const ps = await (await page()).getPatients();
  assert.deepEqual(ps[1].sos, []);
});

test('if the fresh SOS request fails the page fails to load: no older SOS data is shown', async () => {
  reset(); signInAs('doc1'); sosNow = [sos('s1', 1790000000)];
  await (await page()).getPatients();
  sosStatus = 500;
  await assert.rejects((await page()).getPatients(), /sos: 500/);
  // 401: signed out and sent to the login page, the copy dropped
  sosStatus = 200; signInAs('doc1'); await (await page()).getPatients();
  sosStatus = 401;
  assert.equal(await leaves((await page()).getPatients()), true);
  assert.match(location.replaced, /^login\.html/);
  assert.equal(mem.has(cache.CACHE_KEY), false);
  assert.equal(mem.has('dms-auth'), false);
});

test('the Notifications page loads everything fresh (useFreshData), and refreshes the copy', async () => {
  reset(); signInAs('doc1');
  await (await page()).getPatients();
  chatNow = [['patient', 'new message', 1790000600]];
  calls = [];
  const b = await page();
  b.useFreshData();
  const n = await b.getNotifications();
  assert.ok(calls.some(c => c.path === '/patients') && calls.some(c => c.path === '/doctor') && calls.some(c => c.path === '/patients/1/chat'));
  assert.ok(n.some(x => x.kind === 'message'), 'the new message is a notification');
  assert.deepEqual(kept().data.chat[1], chatNow);
  const src = readFileSync(new URL('../js/pages/notifications.js', import.meta.url), 'utf8');
  assert.ok(src.indexOf('useFreshData();') > 0 && src.indexOf('useFreshData();') < src.indexOf('await getPatients()'));
});

test('the chat refresh drops the copy before reloading, and the reload reads the conversation fresh', async () => {
  const src = readFileSync(new URL('../js/pages/chat.js', import.meta.url), 'utf8');
  // new messages (live stream, or the 15-second refresh when the stream is not connected: fetchChat) are added in place,
  // without reloading the page; a new one drops the copy so the next page does not show the older conversation
  assert.match(src, /async function fill\(\) \{ for \(const m of await fetchChat\(id\)\) receive\(m\[0\], m\[1\], m\[2\]\); \}/);
  assert.match(src, /clearCache\(\);   \/\/ the tab's 30-second copy holds the conversation without this message/);
  assert.match(src, /if \(document\.hidden \|\| inboxState\(\) === 'live'\) return;/);
  assert.doesNotMatch(src, /location\.reload\(\)/);
  reset(); signInAs('doc1');
  await (await page()).getPatients();
  chatNow = [['patient', 'written 5 seconds ago', 1790000700]];
  cache.clearCache();   // what the 15-second refresh does before location.reload()
  const b = await page();
  assert.deepEqual(await b.getChat(1), chatNow);
});

test('after 30 seconds the next page loads fresh data', async () => {
  reset(); signInAs('doc1');
  await (await page()).getPatients();
  mem.set(cache.CACHE_KEY, JSON.stringify({ ...kept(), at: Date.now() - 30_001 }));
  calls = [];
  await (await page()).getPatients();
  assert.ok(calls.some(c => c.path === '/patients'));
});

test('another account never sees the previous account\'s data', async () => {
  reset(); signInAs('doc1');
  await (await page()).getPatients();
  signInAs('doc2');   // same tab, another account (without the sign-in page clearing it first)
  calls = [];
  const b = await page();
  assert.equal(Object.values(await b.getPatients())[0].name, 'Patient of doc2');
  assert.equal(b.getDoctor().name, 'Dr. Two');
  assert.ok(calls.length > 0 && calls.every(c => c.uid === 'doc2'));
  assert.equal(kept().uid, 'doc2');
});

test('signed out, a kept copy is never shown: the page goes to the login page', async () => {
  reset(); signInAs('doc1');
  await (await page()).getPatients();
  mem.delete('dms-auth');   // the session is gone, the copy is still there
  calls = [];
  const b = await page();
  assert.equal(await leaves(b.getPatients()), true);
  assert.match(location.replaced, /^login\.html/);
  assert.deepEqual(calls, []);
});

test('the copy is kept only if the same account is still signed in when the data arrives', async () => {
  reset(); signInAs('doc1');
  let release; hold = new Promise(r => { release = r; });
  const loading = (await page()).getPatients();
  await new Promise(r => setTimeout(r, 5));
  signInAs('doc2');
  release(); await loading;
  assert.equal(mem.has(cache.CACHE_KEY), false);
});

test('signing in, signing out, a refused session and a 401 all drop the copy', async () => {
  reset(); signInAs('doc1');
  await (await page()).getPatients();
  auth.signOut();
  assert.equal(mem.has(cache.CACHE_KEY), false);

  signInAs('doc1'); await (await page()).getPatients();
  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => json(400, { error: { message: 'INVALID_LOGIN_CREDENTIALS' } });
  await assert.rejects(auth.signIn('someone@example.com', 'x'));
  assert.equal(mem.has(cache.CACHE_KEY), false);

  // the refresh is refused (disabled account, revoked session)
  signInAs('doc1'); globalThis.fetch = realFetch; await (await page()).getPatients();
  mem.set('dms-auth', JSON.stringify({ idToken: jwt('doc1'), refreshToken: 'r', exp: Date.now() - 1 }));
  globalThis.fetch = async () => json(400, { error: { message: 'TOKEN_EXPIRED' } });
  assert.equal(await auth.getIdToken(), null);
  assert.equal(mem.has(cache.CACHE_KEY), false);
  globalThis.fetch = realFetch;

  signInAs('doc1'); await (await page()).getPatients();
  answer401 = true;
  assert.equal(await leaves(http.get('/patients')), true);
  assert.equal(mem.has(cache.CACHE_KEY), false);
  assert.equal(mem.has('dms-auth'), false);
});

// ---- every write drops the copy ----------------------------------------------------------------------------------

test('every write (POST, PUT, DELETE), successful or not, drops the copy; reads do not', async () => {
  for (const fail of [false, true]) {
    for (const [m, call] of [['POST', () => http.post('/x', { a: 1 })], ['PUT', () => http.put('/x', { a: 1 })], ['DELETE', () => http.del('/x')]]) {
      reset(); signInAs('doc1'); failWrites = fail;
      await (await page()).getPatients();
      assert.ok(mem.has(cache.CACHE_KEY));
      if (fail) await assert.rejects(call()); else await call();
      assert.equal(mem.has(cache.CACHE_KEY), false, `${m} ${fail ? 'failed' : 'ok'}`);
      assert.equal(calls.at(-1).method, m);   // the write itself still went to the backend
    }
  }
  reset(); signInAs('doc1'); await (await page()).getPatients();
  await http.get('/reminders');
  assert.ok(mem.has(cache.CACHE_KEY));
});

test('the dashboard\'s write actions all go through the backend client, so none can skip the rule', async () => {
  const api = readFileSync(new URL('../js/data/api.js', import.meta.url), 'utf8');
  assert.doesNotMatch(api, /\bfetch\(/);
  // every backend write in api.js, by name: each uses http.post / http.put / http.del
  const writes = [...api.matchAll(/http\.(post|put|del)\(/g)].length;
  assert.ok(writes >= 9, String(writes));   // 9 since opening an on-screen report stopped calling a route the backend never had
  // (markReportSeen is not a backend write: the on-screen reports are worked out in the browser, see its own test)
  for (const fn of ['addConsultation', 'syncPrescriptions', 'ackNotification', 'addInstruction', 'sendMessage',
    'addReminder', 'deleteReminder', 'createLinkCode', 'cancelLinkCode']) {
    const body = api.slice(api.indexOf(`export async function ${fn}(`)).split('\nexport ')[0];
    assert.match(body, /http\.(post|put|del)\(/, fn);
  }
  const pages = ['chat', 'consultation', 'glucose', 'home', 'login', 'meals', 'notifications', 'patient', 'patients', 'profile', 'reminders', 'reports', 'statistics'];
  for (const p of pages) assert.doesNotMatch(readFileSync(new URL(`../js/pages/${p}.js`, import.meta.url), 'utf8'), /\bfetch\(/, p);
});

test('real write actions drop the copy: a message, an instruction, a reminder, a notification, a link code', async () => {
  for (const act of [a => a.sendMessage(1, 'hi'), a => a.addInstruction(1, 'drink water'), a => a.ackNotification(1, 'n1'),
    a => a.addReminder({ pid: 1, type: 'glu', title: 'Check', at: 1790000000, rep: 'none' }),
    a => a.createLinkCode('for Sobhi')]) {
    reset(); signInAs('doc1');
    const a = await page(); await a.getPatients();
    assert.ok(mem.has(cache.CACHE_KEY));
    await act(a).catch(() => {});
    assert.equal(mem.has(cache.CACHE_KEY), false, String(act));
  }
});

// ---- patient.html: readings in parallel with the page data -------------------------------------------------------

test('the readings request starts before the page data has arrived, and is not sent twice', async () => {
  reset(); signInAs('doc1');
  let release; hold = new Promise(r => { release = r; });
  const a = await page(), since = 1789000000;
  const pre = a.prefetchReadings(1, since);
  const loading = a.getPatients();
  await new Promise(r => setTimeout(r, 5));
  assert.ok(calls.some(c => c.path.startsWith('/patients/1/readings?since=1789000000')), 'readings requested while /patients is pending');
  release(); await loading;
  const before = calls.filter(c => c.path.startsWith('/patients/1/readings?')).length;
  const r = await a.getReadings(1, since, pre);
  assert.equal(r.readings.length, 1);
  assert.equal(calls.filter(c => c.path.startsWith('/patients/1/readings?')).length, before);
  // another period: a new request, as before
  await a.getReadings(1, since + 1, pre);
  assert.equal(calls.filter(c => c.path.startsWith('/patients/1/readings?')).length, before + 1);
});

test('an early readings request for a patient that is not this doctor\'s fails like the normal one, never unhandled', async () => {
  reset(); signInAs('doc1');
  const a = await page();
  let unhandled = 0; const count = () => unhandled++;
  process.on('unhandledRejection', count);
  const pre = a.prefetchReadings(9, 1789000000);
  await new Promise(r => setTimeout(r, 10));
  process.off('unhandledRejection', count);
  assert.equal(unhandled, 0);
  // the page shows "not found" for patient 9 without asking for its readings; asked anyway, the error is the backend's
  assert.deepEqual(await a.getReadings(9, 1789000000, pre), { readings: [], partial: false, oldest: null });
  assert.equal(a.prefetchReadings(null, 1), null);
  assert.equal(a.prefetchReadings(0, 1), null);
});

test('patient.html starts the readings early only when it opens on Glucose Monitoring, with the same period', () => {
  const p = readFileSync(new URL('../js/pages/patient.js', import.meta.url), 'utf8');
  const early = p.indexOf('prefetchReadings(id, gluFrom)'), wait = p.indexOf('await getPatients()');
  assert.ok(early > 0 && wait > early, 'prefetch before waiting for the page data');
  assert.match(p, /\['#t-glu', '#t-rd', '#t-al'\]\.includes\(location\.hash\) \? prefetchReadings\(id, gluFrom\) : null/);
  assert.match(p, /load: \(\) => getReadings\(id, gluFrom, readingsEarly\)/);
});
