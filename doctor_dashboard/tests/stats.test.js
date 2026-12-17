// Statistics (all patients): reading statistics of a period (core/population.js), the period from the address, and
// which readings are used (data/api.js periodReadings: the page data when it covers the period, otherwise the readings
// route, and incomplete data flagged). fetch and the browser's storage are fakes. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store(); globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/statistics.html', search: '', hash: '', replace() {}, href: 'http://x/doctor_dashboard/statistics.html' };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const pop = await import('../js/core/population.js');
const { CONFIG } = await import('../js/config.js');
CONFIG.dataSource = 'api';
const b64 = o => Buffer.from(JSON.stringify(o)).toString('base64url');
mem.set('dms-auth', JSON.stringify({ idToken: `${b64({})}.${b64({ user_id: 'd1' })}.s`, refreshToken: 'r', exp: Date.now() + 3600e3 }));
const NOW = Math.floor(Date.now() / 1000), H = 3600, D = 86400;
const json = (status, body) => ({ ok: true, status, json: async () => body });
// patient 1: 20 manual readings (all of them fit in the page data); patient 2: hourly sensor readings for 100 days
const r1 = Array.from({ length: 20 }, (_, i) => ({ id: `a${i}`, v: 120, at: NOW - i * D - 60, src: 'manual', type: 'RBS' }));
const r2 = Array.from({ length: 100 * 24 }, (_, i) => ({ id: `b${i}`, v: 150, at: NOW - i * H - 60, src: 'cgm', type: 'RBS' }));
let calls = [];
globalThis.fetch = async url => {
  const u = new URL(String(url)), path = u.pathname.replace(new URL(CONFIG.apiBaseUrl).pathname, '');
  calls.push(path + u.search);
  if (path === '/dashboard') return json(200, { doctor: { id: 'd1', name: 'Dr', email: 'd@x' },
    patients: { 1: { name: 'A', age: 40, sex: null, reportedType: 'Type 2', linkedAt: 1 }, 2: { name: 'B', age: 50, sex: null, reportedType: 'Type 1', linkedAt: 1 } },
    readings: { 1: r1, 2: r2.slice(0, 500) }, meals: { 1: [], 2: [] }, consultations: { 1: [], 2: [] }, doses: { 1: [], 2: [] }, requests: { 1: [], 2: [] },
    ins: { 1: [], 2: [] }, chat: { 1: [], 2: [] }, sos: { 1: [], 2: [] }, weights: { 1: [], 2: [] }, reminders: [], reviewed: {} });
  if (path === '/patients/2/readings') { const since = Number(u.searchParams.get('since')), lim = Number(u.searchParams.get('limit'));
    return json(200, r2.filter(r => r.at >= since).slice(0, lim)); }
  return json(200, []);
};
const api = await import('../js/data/api.js');
const so = await import('../js/ui/stats-overview.js');
const P = (low = 70, high = 180) => ({ targets: { low, high } });

test('every reading counts once, in one of four classes, against its own patient\'s targets; shares add up to 100', () => {
  const vs = [40, 60, 100, 150, 200, 300, 179, 181];
  const c = pop.readingCounts([{ p: P(), rs: vs.map((v, i) => ({ v, at: i })) }, { p: P(80, 140), rs: [{ v: 150, at: 1 }, { v: 75, at: 2 }] }]);
  assert.deepEqual([c.critLow, c.low, c.inRange, c.high, c.critHigh], [1, 2, 3, 3, 1]);   // 150 is above target for the 2nd patient, 75 below
  assert.equal(c.n, 10); assert.equal(c.patients, 2);
  const d = pop.distribution(c);
  assert.deepEqual(d.map(x => x.k), ['crit', 'low', 'in', 'high']);
  assert.equal(d.reduce((a, x) => a + x.n, 0), c.n);
  assert.equal(Math.round(d.reduce((a, x) => a + x.pct, 0) * 10), 1000);
  const o = pop.overview(c);
  assert.equal(o.aboveN, 4); assert.equal(o.belowN, 3); assert.equal(o.inN, 3);
  assert.equal(Math.round((o.inPct + o.abovePct + o.belowPct) * 10), 1000);
  for (const parts of [[1, 1, 1], [2, 1, 0, 0], [7, 0, 0], [1, 2, 3, 4, 5, 6, 7]]) assert.equal(Math.round(pop.shares(parts).reduce((a, b) => a + b, 0) * 10), 1000, String(parts));
  assert.deepEqual(pop.shares([0, 0]), [null, null]);
});

test('the comparison says what a change means only where the goal is clear', () => {
  const cur = { n: 10, average: 150, inPct: 70, abovePct: 25, belowPct: 5 }, prev = { n: 8, average: 170, inPct: 60, abovePct: 30, belowPct: 10 };
  const m = Object.fromEntries(pop.compare(cur, prev).map(x => [x.key, x]));
  assert.deepEqual([m.avg.dir, m.avg.verdict], ['down', 'neutral'], 'the average alone is never "better" or "worse"');
  assert.deepEqual([m.in.dir, m.in.verdict, m.in.d], ['up', 'better', 10]);
  assert.deepEqual([m.above.dir, m.above.verdict], ['down', 'better']);
  assert.deepEqual([m.below.dir, m.below.verdict], ['down', 'better']);
  const w = Object.fromEntries(pop.compare(prev, cur).map(x => [x.key, x]));
  assert.deepEqual([w.in.verdict, w.above.verdict, w.below.verdict], ['worse', 'worse', 'worse']);
  assert.equal(pop.compare(cur, { ...prev, n: 0 }), null);
});

test('the trend has one point per day; a day without readings is a gap, never an invented value', () => {
  const from = NOW - 3 * D, rs = [{ v: 100, at: from + 60 }, { v: 140, at: from + 120 }, { v: 200, at: from + 2 * D + 600 }];
  const days = pop.dailySeries([{ p: P(), rs }], from, NOW);
  assert.ok(days.length >= 3 && days.length <= 5);
  const withData = days.filter(d => d.avg !== null);
  assert.equal(withData.reduce((a, d) => a + d.n, 0), 3);
  assert.ok(days.some(d => d.avg === null && d.n === 0 && d.min === null));
  const first = days.find(d => d.n === 2); assert.deepEqual([first.avg, first.min, first.max], [120, 100, 140]);
  const ct = pop.commonTargets([P(), P()]); assert.deepEqual([ct.low, ct.high], [70, 180]);
  assert.equal(pop.commonTargets([P(), P(80, 160)]), null);
});

test('the period from the address: 7 / 14 / 30 days, a custom range of at most 90 days, otherwise 14 days', () => {
  const q = o => new URLSearchParams(o);
  for (const [k, n] of [['7d', 7], ['14d', 14], ['30d', 30]]) { const p = so.readPeriod(q({ r: k }), NOW); assert.equal(p.key, k); assert.equal(p.to - p.from, n * D); }
  assert.equal(so.readPeriod(q({}), NOW).key, '14d');
  assert.equal(so.readPeriod(q({ r: 'bogus' }), NOW).key, '14d');
  const c = so.readPeriod(q({ r: 'custom', from: '2026-11-01', to: '2026-11-10' }), NOW);
  assert.equal(c.key, 'custom'); assert.equal(c.days, 10);
  assert.equal(so.readPeriod(q({ r: 'custom', from: '2026-11-10', to: '2026-11-01' }), NOW).key, '14d', 'start after end');
  assert.equal(so.readPeriod(q({ r: 'custom', from: '2026-01-01', to: '2026-11-01' }), NOW).key, '14d', 'longer than 90 days');
});

test('readings of a period: the page data when it covers the period (no request), otherwise the readings route', async () => {
  await api.getPatients(); calls = [];
  const a = await api.periodReadings(1, NOW - 60 * D);
  assert.equal(a.complete, true); assert.equal(a.readings.length, 20);
  const b = await api.periodReadings(2, NOW - 3 * D);   // 500 kept readings reach back ~20 days: enough
  assert.equal(b.complete, true); assert.equal(b.readings.length, 3 * 24);
  assert.deepEqual(calls, [], 'no request when the page data covers the period');
  const c = await api.periodReadings(2, NOW - 28 * D);   // beyond the kept readings: asked for
  assert.equal(calls.length, 1); assert.match(calls[0], /^\/patients\/2\/readings\?since=/);
  assert.equal(c.complete, true); assert.equal(c.readings.length, 28 * 24);
  await api.periodReadings(2, NOW - 28 * D);
  assert.equal(calls.length, 1, 'asked once per page');
  const d = await api.periodReadings(2, NOW - 90 * D);   // more than 2000 readings: incomplete, and says from when
  assert.equal(d.complete, false); assert.equal(d.readings.length, 2000);
  assert.ok(d.from > NOW - 90 * D);
});

test('a change under 1 percentage point is a small change, never "improved" or "worsened"', () => {
  const m = Object.fromEntries(pop.compare({ n: 5, average: 150, inPct: 74.7, abovePct: 23.7, belowPct: 1.6 }, { n: 5, average: 150, inPct: 74.6, abovePct: 23.5, belowPct: 1.9 }).map(x => [x.key, x]));
  assert.deepEqual([m.in.verdict, m.above.verdict, m.below.verdict, m.avg.verdict], ['small', 'small', 'small', 'neutral']);
  assert.equal(pop.SMALL_CHANGE_PP, 1);
});
