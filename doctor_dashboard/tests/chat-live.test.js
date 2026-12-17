// The live conversation (data/chatstream.js): server-sent events read with fetch and the doctor's token, reconnecting
// after a break, ending for good when the patient is no longer the doctor's or the backend has no stream. Also the
// My Patients rows without a button, and the patient-status counts adding up. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store(); globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/chat.html', search: '?data=mock', hash: '', replace() {}, href: 'http://x/doctor_dashboard/chat.html' };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };
const b64 = o => Buffer.from(JSON.stringify(o)).toString('base64url');
mem.set('dms-auth', JSON.stringify({ idToken: `${b64({})}.${b64({ user_id: 'd1' })}.s`, refreshToken: 'r', exp: Date.now() + 3600e3 }));

const { parseEvents, openChatStream } = await import('../js/data/chatstream.js');
const { CONFIG } = await import('../js/config.js');
const { getPatients } = await import('../js/data/api.js');
const { patientTable } = await import('../js/ui/patient-table.js');
const { statusCounts } = await import('../js/core/population.js');

const enc = new TextEncoder();
// A response whose body streams the given chunks, then stays open until `end()` (or ends at once when finish = true)
function sse(chunks, { finish = false } = {}) {
  let ctl;
  const body = new ReadableStream({ start(c) { ctl = c; for (const x of chunks) c.enqueue(enc.encode(x)); if (finish) c.close(); } });
  return { res: { ok: true, status: 200, body, json: async () => ({}) }, end: () => ctl.close(), fail: () => ctl.error(new TypeError('network')) };
}
const json = (status, body) => ({ ok: false, status, json: async () => body, body: null });
const wait = ms => new Promise(r => setTimeout(r, ms));
const fakeWin = () => { const ev = {}; return { ev, addEventListener: (t, f) => { ev[t] = f; }, removeEventListener: (t) => { delete ev[t]; } }; };

test('events are split correctly, comments ignored, an unfinished event kept for later', () => {
  const { events, rest } = parseEvents('retry: 3000\n\n: ping\n\nevent: message\ndata: {"a":1}\n\nevent: message\ndata: {"b"');
  assert.deepEqual(events, [{ event: 'message', data: '{"a":1}' }]);
  assert.equal(rest, 'event: message\ndata: {"b"');
});

test('messages of the conversation arrive as they are pushed, with the token in the header (never the address)', async () => {
  const s = sse(['retry: 3000\n\n', 'event: message\ndata: {"id":"m1","who":"patient","text":"hi","at":10}\n\n', ': ping\n\nevent: message\ndata: {"id":"m2","who":"doctor",', '"text":"ok","at":11}\n\n']);
  const got = [], opened = [], calls = [];
  const h = openChatStream(3, { onMessage: m => got.push(m), onOpen: r => opened.push(r) }, { fetchFn: async (url, init) => { calls.push([url, init]); return s.res; }, win: fakeWin() });
  await wait(20);
  assert.deepEqual(got.map(m => m.id), ['m1', 'm2']);
  assert.deepEqual(opened, [false]);
  assert.equal(calls.length, 1);
  assert.equal(calls[0][0], `${CONFIG.apiBaseUrl}/patients/3/chat/stream`);
  assert.match(calls[0][1].headers.Authorization, /^Bearer /);
  assert.doesNotMatch(calls[0][0], /token|Bearer/);
  h.close();
});

test('a break: "down", then a new connection that says it reconnected (so the page fills the gap)', async () => {
  let n = 0; const first = sse([]), second = sse(['event: message\ndata: {"id":"m3","who":"patient","text":"back","at":12}\n\n']);
  const log = [];
  const h = openChatStream(3, { onMessage: m => log.push('msg ' + m.id), onOpen: r => log.push('open ' + r), onDown: () => log.push('down') },
    { fetchFn: async () => (++n === 1 ? first.res : second.res), win: fakeWin() });
  await wait(20);
  first.fail();
  await wait(1200);   // the first retry comes after 1 second
  assert.deepEqual(log, ['open false', 'down', 'open true', 'msg m3']);
  h.close();
});

test('it ends for good: no longer this doctor\'s patient, an older backend without the stream, signed out', async () => {
  const ends = [];
  openChatStream(3, { onEnd: r => ends.push(r) }, { fetchFn: async () => json(404, { detail: 'Patient not found' }), win: fakeWin() });
  openChatStream(3, { onEnd: r => ends.push(r) }, { fetchFn: async () => json(404, { detail: 'Not Found' }), win: fakeWin() });
  openChatStream(3, { onEnd: r => ends.push(r) }, { fetchFn: async () => json(403, {}), win: fakeWin() });
  openChatStream(3, { onEnd: r => ends.push(r) }, { fetchFn: async () => sse(['event: end\ndata: {}\n\n']).res, win: fakeWin() });
  await wait(30);
  assert.deepEqual(ends.sort(), ['gone', 'gone', 'signed_out', 'unsupported']);
});

test('close() stops it: the request is aborted, no retry, no listener left', async () => {
  const s = sse([]), w = fakeWin(); let n = 0, signal = null;
  const h = openChatStream(3, {}, { fetchFn: async (u, init) => { n++; signal = init.signal; return s.res; }, win: w });
  await wait(10);
  assert.ok(w.ev.online);
  h.close();
  assert.equal(signal.aborted, true);
  assert.equal(w.ev.online, undefined);
  await wait(1200);
  assert.equal(n, 1, 'never connects again after close()');
});

test('My Patients: no button in the rows; the whole row opens the file', async () => {
  const ps = Object.values(await getPatients());
  const html = patientTable(ps, { action: null });
  assert.doesNotMatch(html, /View patient|class="btn/);
  for (const p of ps) assert.match(html, new RegExp(`data-href="patient\\.html\\?id=${p.id}"`));
  assert.equal((html.match(/<td class="pt-go" aria-hidden="true">/g) ?? []).length, ps.length);
});

test('patient status: Normal + Abnormal + Critical + without readings always equals the total', async () => {
  const ps = Object.values(await getPatients());
  const extra = [...ps, { status: null }, { status: 'ok' }, { status: 'crit' }];
  for (const list of [ps, extra, []]) { const c = statusCounts(list); assert.equal(c.ok + c.ctrl + c.crit + c.none, c.total); }
  assert.ok(ps.every(p => ['ok', 'ctrl', 'crit', null].includes(p.status)));
});

test('a click anywhere on a Statistics card or a My Patients row opens it (cards are list items, not table rows)', async () => {
  const { readFileSync } = await import('node:fs');
  const src = readFileSync(new URL('../js/ui/patient-table.js', import.meta.url), 'utf8');
  assert.match(src, /e\.target\.closest\('\[data-href\]'\)/);
  assert.doesNotMatch(src, /closest\('tr\[data-href\]'\)/);
  assert.match(readFileSync(new URL('../js/ui/stats-overview.js', import.meta.url), 'utf8'), /<li class="satt-i scard[^`]*data-href="\$\{to\}"/);
});
