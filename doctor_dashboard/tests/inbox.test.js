// The doctor's live inbox (data/inbox.js, data/chatstream.js openInboxStream): one stream for all of the doctor's
// patients, started once by the layout, each message handled once, the Chat page told first (it may have it on screen),
// the list's 15-second refresh only without the live inbox. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store(); globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/chat.html', search: '?data=mock', hash: '', replace() {}, href: 'http://x/doctor_dashboard/chat.html' };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };
const b64 = o => Buffer.from(JSON.stringify(o)).toString('base64url');
mem.set('dms-auth', JSON.stringify({ idToken: `${b64({})}.${b64({ user_id: 'd1' })}.s`, refreshToken: 'r', exp: Date.now() + 3600e3 }));

const { openInboxStream } = await import('../js/data/chatstream.js');
const { CONFIG } = await import('../js/config.js');
const { handleInboxMessage, onInboxMessage } = await import('../js/data/inbox.js');
const src = p => readFileSync(new URL(p, import.meta.url), 'utf8');

const enc = new TextEncoder();
function sse(chunks) {
  let ctl;
  const body = new ReadableStream({ start(c) { ctl = c; for (const x of chunks) c.enqueue(enc.encode(x)); } });
  return { res: { ok: true, status: 200, body, json: async () => ({}) }, fail: () => ctl.error(new TypeError('network')) };
}
const wait = ms => new Promise(r => setTimeout(r, ms));
const fakeWin = () => ({ addEventListener() {}, removeEventListener() {} });

test('one stream for all patients, from the newest message the page knows, asked again at each reconnection', async () => {
  let since = 1790000100, n = 0;
  const urls = [], first = sse([]), second = sse(['event: message\ndata: {"pid":2,"id":"m1","who":"patient","text":"hi","at":1790000200}\n\n']);
  const got = [];
  const h = openInboxStream(() => since, { onMessage: m => got.push(m) }, { fetchFn: async url => { urls.push(url); return ++n === 1 ? first.res : second.res; }, win: fakeWin() });
  await wait(20);
  since = 1790000150;   // newer messages seen meanwhile
  first.fail();
  await wait(1200);
  assert.deepEqual(urls, [`${CONFIG.apiBaseUrl}/chat/inbox/stream?since=1790000100`, `${CONFIG.apiBaseUrl}/chat/inbox/stream?since=1790000150`]);
  assert.deepEqual(got, [{ pid: 2, id: 'm1', who: 'patient', text: 'hi', at: 1790000200 }]);
  h.close();
});

test('a backend that cannot run the inbox (501) or has no inbox (404 Not Found): no more tries, pages refresh instead', async () => {
  for (const [status, body] of [[501, { detail: 'Inbox unavailable' }], [404, { detail: 'Not Found' }]]) {
    const ends = []; let calls = 0;
    openInboxStream(() => null, { onEnd: r => ends.push(r) }, { fetchFn: async url => { calls++; assert.doesNotMatch(url, /since/); return { ok: false, status, body: null, json: async () => body }; }, win: fakeWin() });
    await wait(30);
    assert.deepEqual(ends, ['unsupported']);
    assert.equal(calls, 1);
  }
});

test('each message is handled once; the page that shows it on screen says so; broken messages are ignored', () => {
  const pageSaw = [], news = [];
  const off = onInboxMessage(m => { pageSaw.push(m.id); return m.pid === 1 ? 'viewed' : undefined; });
  const onNew = (m, o) => news.push([m.id, o.viewed]);
  handleInboxMessage({ pid: 1, id: 'a', who: 'patient', text: 'open conversation', at: 10 }, onNew);
  handleInboxMessage({ pid: 2, id: 'b', who: 'patient', text: 'another patient', at: 11 }, onNew);
  handleInboxMessage({ pid: 2, id: 'b', who: 'patient', text: 'another patient', at: 11 }, onNew);   // again: ignored
  for (const bad of [null, { pid: 2, id: '', who: 'patient', text: 'x', at: 1 }, { pid: 'x', id: 'c', who: 'patient', text: 'x', at: 1 },
    { pid: 2, id: 'd', who: 'robot', text: 'x', at: 1 }, { pid: 2, id: 'e', who: 'patient', text: 5, at: 1 }]) handleInboxMessage(bad, onNew);
  assert.deepEqual(pageSaw, ['a', 'b']);
  assert.deepEqual(news, [['a', true], ['b', false]]);
  off();
  handleInboxMessage({ pid: 2, id: 'f', who: 'patient', text: 'after leaving the page', at: 12 }, onNew);
  assert.deepEqual(pageSaw, ['a', 'b'], 'a page that was left is not told any more');
  assert.deepEqual(news.at(-1), ['f', false]);
});

test('the layout starts the inbox once and shows a notice only for an unseen patient message; Chat drops its list polling while live', () => {
  const layout = src('../js/ui/layout.js'), chat = src('../js/pages/chat.js');
  assert.match(layout, /if \(API_MODE && !inboxOn\) \{ inboxOn = true; startInbox\(\{ onNew: inboxNew \}\); \}/);
  assert.match(layout, /if \(m\.who === 'patient' && !viewed\) toast\(m\)/);
  assert.match(layout, /if \(!viewed\) refreshCounts\(\);/);
  assert.match(chat, /if \(document\.hidden \|\| inboxState\(\) === 'live'\) return;/);
  assert.match(chat, /onLeave\(onInboxMessage\(/);
  assert.match(chat, /return document\.hidden \? undefined : 'viewed';/);
});
