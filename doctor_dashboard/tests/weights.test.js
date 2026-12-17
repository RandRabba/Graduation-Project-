// The Weight section of the patient file's Overview (js/core/weights.js, js/ui/weight-card.js): which weights are kept,
// the latest weight with its height, BMI and change, the trend (2 weigh-ins or more) and its data table, the empty and
// failed states, and that the glucose-only Glucose Monitoring tab never shows weight. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/patient.html', search: '?data=mock', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { cleanWeights, weightSummary, kgText } = await import('../js/core/weights.js');
const { weightSection, weightChart, WEIGHT_TREND_MIN } = await import('../js/ui/weight-card.js');
const { getPatients, getNotifications } = await import('../js/data/api.js');
const { overviewView } = await import('../js/ui/overview.js');
const { healthTrendsView } = await import('../js/ui/health-trends.js');
const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/[⁦-⁩]/g, '').replace(/&amp;/g, '&').replace(/&#39;|&#039;/g, "'").replace(/\s+/g, ' ').trim();
const D = 86400, T = 1797000000;   // Unix seconds
const fromApi = [
  { id: 'manual-1', kg: 71, heightCm: 172, bmi: 24, at: T - 6 * D, src: 'manual' },
  { id: 'mi_scale_2-2', kg: 70.45, heightCm: 172, bmi: 23.8, at: T, src: 'mi_scale_2' },
  { id: 'manual-0', kg: 72.2, heightCm: null, bmi: null, at: T - 20 * D, src: 'manual' },
];

test('every weight key exists in English and Arabic', () => {
  for (const k of Object.keys(en).filter(k => k.startsWith('wt.'))) assert.ok(ar[k], k);
  assert.ok(Object.keys(en).filter(k => k.startsWith('wt.')).length >= 10);
});

test('cleanWeights: newest first, invalid ones dropped, the BMI worked out again', () => {
  const ws = cleanWeights([...fromApi, { id: 'bad', kg: 'x', at: T }, { id: 'heavy', kg: 400, at: T }, { id: 'no-time', kg: 70 },
    { id: 'tall', kg: 70, heightCm: 999, at: T - D, src: 'robot' }]);
  assert.deepEqual(ws.map(w => w.id), ['mi_scale_2-2', 'tall', 'manual-1', 'manual-0']);
  assert.equal(ws[0].bmi, 23.8);
  assert.equal(ws[1].heightCm, null);
  assert.equal(ws[1].bmi, null);
  assert.equal(ws[1].src, 'manual', 'an unknown source is never shown as the scale');
  assert.equal(ws.find(w => w.id === 'manual-1').bmi, 24, '71 / 1.72² = 24.0');
  assert.equal(cleanWeights(null), null, 'not loaded stays null');
  assert.deepEqual(cleanWeights(undefined), []);
});

test('weightSummary: latest, previous and the change', () => {
  const s = weightSummary(cleanWeights(fromApi));
  assert.equal(s.latest.id, 'mi_scale_2-2');
  assert.equal(s.previous.id, 'manual-1');
  assert.equal(s.change, -0.55);
  assert.equal(weightSummary(cleanWeights(fromApi.slice(1, 2))).change, null);
  assert.equal(kgText(56.35), '56.35');
  assert.equal(kgText(70), '70.0');
});

test('the section: latest weight with the height and BMI of that reading, the change and the trend', () => {
  const html = weightSection(cleanWeights(fromApi)), s = text(html);
  assert.match(s, /^Weight Refresh Latest weight 70\.45 kg/);
  assert.match(s, /Mi Smart Scale 2/);
  assert.match(s, /Height \(this reading\) 172 cm/);
  assert.match(s, /BMI 23\.8/);
  assert.match(s, /Change −0\.55 kg since/);
  assert.match(s, /Weight trend/);
  assert.equal((html.match(/<svg class="chart w2 wtrend"/g) ?? []).length, 1);
  assert.equal((html.match(/class="s-wt-dot"/g) ?? []).length, 3, 'one point per weigh-in');
  assert.match(html, /class="dtable"/, 'the values are also in a data table');
  assert.match(s, /Entered by the patient/);
  for (const m of html.matchAll(/data-tip="([^"]*)"/g)) assert.match(m[1], /kg/);
});

test('one weigh-in: no trend yet; no height: no BMI', () => {
  const s = text(weightSection(cleanWeights([{ id: 'a', kg: 80, heightCm: null, at: T, src: 'manual' }])));
  assert.match(s, /Latest weight 80\.0 kg/);
  assert.match(s, /Height \(this reading\) —/);
  assert.match(s, /BMI —/);
  assert.match(s, /Change —/);
  assert.match(s, new RegExp(en['wt.trend_few']));
  assert.equal(WEIGHT_TREND_MIN, 2);
});

test('no weights, and weights that could not be loaded, are told apart', () => {
  assert.match(text(weightSection([])), new RegExp(en['wt.none'].slice(0, 30)));
  assert.match(text(weightSection(null)), new RegExp(en['wt.failed']));
  assert.doesNotMatch(weightSection([]), /<svg class="chart/);
  assert.equal(en['wt.none'], 'No weight recorded yet.');
});

test('the chart runs oldest to newest, left to right, on one kg axis', () => {
  const svg = weightChart(cleanWeights(fromApi), 'Weight trend');
  const xs = [...svg.matchAll(/<circle cx="([\d.]+)" cy="([\d.]+)"/g)].map(m => [Number(m[1]), Number(m[2])]);
  assert.equal(xs.length, 3);
  assert.ok(xs[0][0] < xs[1][0] && xs[1][0] < xs[2][0]);
  assert.ok(xs[0][1] < xs[2][1], 'the heaviest (oldest, 72.2) is drawn highest');
  assert.match(svg, />kg</);
  assert.doesNotMatch(svg, /mg\/dL/);
});

test('the Overview shows the Weight section after the targets (the test patients have no weights)', async () => {
  const ps = Object.values(await getPatients()), all = await getNotifications();
  for (const p of ps) {
    assert.deepEqual(p.weights, [], 'no invented weights in the test data');
    const html = overviewView(p, { id: p.id, notifs: all.filter(n => n.pid === p.id) }).html;
    assert.ok(html.indexOf('ovweight') > html.indexOf(`>${en['pf.targets']}<`), p.name);
    assert.match(text(html), /No weight recorded yet/);
  }
});

test('the Glucose Monitoring tab never shows weight', async () => {
  const p = Object.values(await getPatients())[0];
  p.weights = cleanWeights(fromApi);
  const html = healthTrendsView(p, { period: 30, sel: null, day: null, data: { status: 'ok', readings: p.readings, partial: false, oldest: null } });
  assert.doesNotMatch(html, /ovweight|wtrend|Latest weight/);
});
