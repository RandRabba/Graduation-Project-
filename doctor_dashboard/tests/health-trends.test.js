// Glucose Monitoring of the patient file (js/core/trends.js, js/ui/health-trends.js): the period, Glucose overview,
// the one Glucose trends chart and the Daily glucose curve. The cases of
// glucoseTrend are those of the Patient App (patient_interface/test/glucose_trend_test.dart), so both show the same
// numbers for the same readings. Days are local days: this file runs in the clinic's time zone, which has daylight
// saving, so the 23-hour day is really tested. Run: npm test
process.env.TZ = 'Asia/Hebron';
import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.localStorage = globalThis.localStorage ?? { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.sessionStorage = globalThis.sessionStorage ?? { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.location = globalThis.location ?? { pathname: '/doctor_dashboard/patient.html', search: '?data=mock', hash: '', replace() {} };   // the demo data, chosen explicitly
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };
const { glucoseTrend, trendRange, calendarDay, axisBounds, niceStep, periodReadings, readingStats, missedDoses, consultationMarks,
  groupByBlock, dayReadings, hourOfDay, latestDay, TREND_DAYS_MAX, TREND_PERIODS, tickLabels, CURVE_MAX } = await import('../js/core/trends.js');
const { healthTrendsView, curveDay, glucoseTrendChart, trendLegend, curveChart, curveLegend, periodOfQuery } = await import('../js/ui/health-trends.js');
const { DEFAULT_TG } = await import('../js/core/clinical.js');

// Local time as Unix seconds (months 1-12)
const ts = (y, mo, d, h = 0, mi = 0) => Math.floor(new Date(y, mo - 1, d, h, mi).getTime() / 1000);
const r = (at, v, src = 'manual') => ({ id: String(at), at, v, src });
// 9 Dec 2026 at 00:00, local time (the Patient App tests use the same moment)
const NOW = ts(2026, 12, 9);
// The 7 readings of 8 Dec: mean 197, lowest 20, highest 600
const dec8 = [20, 600, 150, 180, 200, 170, 59].map((v, i) => r(ts(2026, 12, 8, 8 + i), v));
const pts = w => w.points.map(p => [p.day, p.value]);

// ===== glucoseTrend: the Patient App's cases =====
test('windows are 7, 30 and 90 local days including today', () => {
  assert.equal(glucoseTrend([], { now: NOW, days: 7 }).from, ts(2026, 12, 3));
  assert.equal(glucoseTrend([], { now: NOW, days: 30 }).from, ts(2026, 11, 10));
  assert.equal(glucoseTrend([], { now: NOW, days: 90 }).from, ts(2026, 9, 11));
  assert.equal(glucoseTrend([], { now: NOW, days: 7 }).to, ts(2026, 12, 9));
  // any time of today gives the same window
  assert.deepEqual(trendRange(ts(2026, 12, 9, 23, 59), 7), trendRange(NOW, 7));
});

test('keeps readings from the first day 00:00 to today 23:59 only', () => {
  const w = glucoseTrend([r(ts(2026, 12, 2, 23, 59), 300), r(ts(2026, 12, 3), 100), r(ts(2026, 12, 9, 23, 59), 140), r(ts(2026, 12, 10), 400)],
    { now: NOW, days: 7 });
  assert.deepEqual(pts(w), [[ts(2026, 12, 3), 100], [ts(2026, 12, 9), 140]]);
  assert.equal(w.lowest, 100);
  assert.equal(w.highest, 140);
});

test('"today" comes from now', () => {
  const rs = [r(ts(2026, 12, 9, 10), 120)];
  assert.equal(glucoseTrend(rs, { now: NOW, days: 7 }).points.length, 1);
  assert.equal(glucoseTrend(rs, { now: ts(2026, 12, 20), days: 7 }).points.length, 0);
});

test('no readings: no points and no numbers', () => {
  const w = glucoseTrend([], { now: NOW, days: 30 });
  assert.deepEqual(w.points, []);
  assert.equal(w.average, null); assert.equal(w.lowest, null); assert.equal(w.highest, null); assert.equal(w.count, 0);
});

test('one reading: one point on its own day', () => {
  const w = glucoseTrend([r(ts(2026, 12, 5, 7, 30), 133)], { now: NOW, days: 7 });
  assert.deepEqual(pts(w), [[ts(2026, 12, 5), 133]]);
  assert.deepEqual([w.average, w.lowest, w.highest], [133, 133, 133]);
});

test('a day is the mean of its readings; the numbers keep the extremes', () => {
  const w = glucoseTrend(dec8, { now: NOW, days: 7 });
  assert.deepEqual(pts(w), [[ts(2026, 12, 8), 197]]);
  assert.deepEqual([w.average, w.lowest, w.highest], [197, 20, 600]);
  assert.equal(w.points[0].n, 7);
});

test('average comes from the readings, not from the daily means', () => {
  const w = glucoseTrend([...dec8, r(ts(2026, 12, 4, 9), 97)], { now: NOW, days: 7 });
  assert.deepEqual(w.points.map(p => p.value), [97, 197]);
  assert.equal(w.average, (197 * 7 + 97) / 8);   // 184.5, not (97 + 197) / 2 = 147
});

test('days without readings get no point and no zero', () => {
  const w = glucoseTrend([r(ts(2026, 11, 12, 9), 110), r(ts(2026, 12, 1, 9), 150)], { now: NOW, days: 30 });
  assert.deepEqual(w.points.map(p => p.day), [ts(2026, 11, 12), ts(2026, 12, 1)]);
  assert.ok(w.points.every(p => p.value > 0));
});

test('newest-first input gives oldest-first points', () => {
  const w = glucoseTrend([r(ts(2026, 12, 8, 9), 180), r(ts(2026, 12, 6, 9), 160), r(ts(2026, 12, 4, 9), 140)], { now: NOW, days: 7 });
  assert.deepEqual(w.points.map(p => p.day), [ts(2026, 12, 4), ts(2026, 12, 6), ts(2026, 12, 8)]);
});

test('3 months: 7-day blocks from the first day, placed on that day', () => {
  const day = k => ts(2026, 9, 11 + k, 12);
  const w = glucoseTrend([r(day(0), 100), r(day(6), 200), r(day(7), 300), r(day(89), 50), r(day(15), 75)], { now: NOW, days: 90 });
  assert.deepEqual(pts(w), [[ts(2026, 9, 11), 150], [ts(2026, 9, 18), 300], [ts(2026, 9, 25), 75], [ts(2026, 12, 4), 50]]);
  assert.equal(w.lowest, 50); assert.equal(w.highest, 300);
  assert.equal(w.average, (100 + 200 + 300 + 50 + 75) / 5);
  assert.equal(w.block, 7);
});

test('3 months keeps Lowest 20 and Highest 600 inside a weekly mean', () => {
  const w = glucoseTrend(dec8, { now: NOW, days: 90 });
  assert.equal(w.points.length, 1);
  assert.equal(w.points[0].value, 197);
  assert.deepEqual([w.lowest, w.highest], [20, 600]);
});

// The first local day of 2026 that is 23 hours long (clocks go forward)
function springForwardDay() {
  for (let d = ts(2026, 1, 1); new Date(d * 1000).getFullYear() === 2026;) {
    const x = new Date(d * 1000), next = Math.floor(new Date(x.getFullYear(), x.getMonth(), x.getDate() + 1) / 1000);
    if (next - d === 23 * 3600) return d;
    d = next;
  }
  return null;
}

test('weekly blocks stay 7 calendar days across a daylight saving change', () => {
  const dst = springForwardDay();
  assert.ok(dst, 'the test time zone has daylight saving');
  const x = new Date(dst * 1000), day = k => Math.floor(new Date(x.getFullYear(), x.getMonth(), x.getDate() - 30 + k, 12) / 1000);
  const from = Math.floor(new Date(x.getFullYear(), x.getMonth(), x.getDate() - 30) / 1000);
  const today = Math.floor(new Date(x.getFullYear(), x.getMonth(), x.getDate() - 30 + 89) / 1000);
  // one reading at noon on each of the 90 days, valued by its day number
  const rs = Array.from({ length: 90 }, (_, k) => r(day(k), k)).reverse();
  const w = glucoseTrend(rs, { now: today, days: 90 });
  assert.equal(w.from, from);
  assert.equal(w.points.length, 13);
  for (let b = 0; b < 12; b++) {
    assert.equal(w.points[b].value, 7 * b + 3, `block ${b}`);
    assert.equal(w.points[b].day, Math.floor(new Date(x.getFullYear(), x.getMonth(), x.getDate() - 30 + 7 * b) / 1000));
  }
  assert.equal(w.points[12].value, (84 + 85 + 86 + 87 + 88 + 89) / 6);   // the last block: 6 days, today included
  // the 23-hour day and the day after it are one calendar day apart
  assert.equal(calendarDay(dst + 23 * 3600) - calendarDay(dst), 1);
});

test('a reading at midnight belongs to the day that starts, one at 23:59 to the day that ends', () => {
  const w = glucoseTrend([r(ts(2026, 12, 5, 0, 0), 100), r(ts(2026, 12, 5, 23, 59), 200), r(ts(2026, 12, 6, 0, 0), 300)], { now: NOW, days: 7 });
  assert.deepEqual(pts(w), [[ts(2026, 12, 5), 150], [ts(2026, 12, 6), 300]]);
});

test('more than 500 readings in 3 months: every reading counts', () => {
  // 10 readings a day for 90 days = 900 readings (more than the 500 the dashboard loads for the other pages)
  const rs = [];
  for (let k = 0; k < 90; k++) for (let i = 0; i < 10; i++) rs.push(r(ts(2026, 9, 11 + k, 7 + i), 100 + k));
  const w = glucoseTrend(rs, { now: NOW, days: 90 });
  assert.equal(w.count, 900);
  assert.equal(w.lowest, 100); assert.equal(w.highest, 189);
  assert.equal(w.average, (100 + 189) / 2);
});


// ===== Axis (the Patient App's _TrendPainter._bounds) =====
test('axis bounds: round steps, the target band always visible', () => {
  assert.equal(niceStep(143), 50);
  assert.deepEqual(axisBounds([100, 150], { band: [70, 180] }), [50, 200]);
  assert.deepEqual(axisBounds([600, 20], { band: [70, 180] }), [0, 800]);
  const [lo, hi] = axisBounds([5], {});
  assert.ok(lo >= 0 && hi > 5);
});

// ===== Glucose curve =====
test('the curve takes the readings of one local day, oldest first, on the wall clock', () => {
  const rs = [r(ts(2026, 12, 8, 23, 59), 140), r(ts(2026, 12, 8, 0, 0), 90), r(ts(2026, 12, 9, 0, 0), 200), r(ts(2026, 12, 7, 23, 59), 100)];
  const d = dayReadings(rs, ts(2026, 12, 8, 15));
  assert.deepEqual(d.map(x => x.v), [90, 140]);
  assert.equal(hourOfDay(ts(2026, 12, 8, 13, 30)), 13.5);
});

test('reading numbers (overview and curve): every reading counts and the band edges are in range', () => {
  const tg = { ...DEFAULT_TG };
  const s = readingStats([69, 70, 180, 181].map((v, i) => r(i, v)), tg);
  assert.equal(s.count, 4);
  assert.deepEqual([s.low, s.inRange, s.high], [25, 50, 25]);
  assert.deepEqual([s.lowest, s.highest, s.average], [69, 181, 125]);
  // the patient's own target band
  assert.equal(readingStats([r(1, 150), r(2, 200)], { ...tg, low: 80, high: 160 }).inRange, 50);
  assert.deepEqual(readingStats([], tg), { count: 0, manual: 0, cgm: 0, average: null, lowest: null, highest: null, low: null, inRange: null, high: null, inN: 0 });
  // manual readings count too
  const mixed = readingStats([r(1, 100, 'manual'), r(2, 300, 'cgm')], tg);
  assert.deepEqual([mixed.inRange, mixed.inN, mixed.manual, mixed.cgm], [50, 1, 1, 1]);
});

test('the curve opens on the newest day with readings, else today, and stays inside the 3 months', () => {
  const { from, to } = trendRange(NOW, TREND_DAYS_MAX);
  assert.equal(latestDay([r(ts(2026, 12, 6, 9), 1), r(ts(2026, 12, 2, 9), 1)], from, to), ts(2026, 12, 6));
  assert.equal(latestDay([], from, to), to);
  assert.equal(latestDay([r(ts(2026, 12, 10, 1), 1)], from, to), to);   // a reading after today does not count
  assert.equal(curveDay({ day: null }, [r(ts(2026, 12, 6, 9), 1)], NOW), ts(2026, 12, 6));
  assert.equal(curveDay({ day: ts(2025, 1, 1) }, [], NOW), from);
  assert.equal(curveDay({ day: ts(2027, 1, 1) }, [], NOW), to);
});


// ===== The view: period, A. overview, B. one trends chart, C. curve =====
const patient = (extra = {}) => ({ id: 1, readings: [], meals: [], consultations: [], labs: [], doses: [], regimen: { versions: [] }, targets: null, ...extra });
const ok = readings => ({ status: 'ok', readings, partial: false, oldest: null });
const state = (o = {}) => ({ period: 7, sel: null, day: null, data: ok([]), ...o });
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/[⁦-⁩]/g, '').replace(/\s+/g, ' ');
const mainCharts = html => (html.match(/class="chart htchart"/g) ?? []).length;   // the curve is "chart htchart curve"

test('one reporting period: 7, 30 and 90 days with the window dates; 7 by default', () => {
  assert.deepEqual(TREND_PERIODS, [7, 30, 90]);
  assert.equal(periodOfQuery(new URLSearchParams('')), 7);
  assert.equal(periodOfQuery(new URLSearchParams('hp=90')), 90);
  assert.equal(periodOfQuery(new URLSearchParams('hp=14')), 7);
  const html = healthTrendsView(patient(), state({ period: 30 }), NOW);
  assert.deepEqual([...html.matchAll(/data-act="period" data-v="(\d+)"/g)].map(m => m[1]), ['7', '30', '90']);
  assert.match(html, /data-v="30" data-k="p-30" class="on" aria-pressed="true"/);
  assert.match(text(html), /Reporting period 7 days 30 days 90 days Nov 10 – Dec 9, 2026/);
  assert.equal(periodReadings([r(ts(2026, 11, 9, 23, 59), 1), r(ts(2026, 11, 10), 2)], { now: NOW, days: 30 }).length, 1);
});

test('A. Glucose overview of the period: Average (with GMI), Highest, Lowest, Readings in range', () => {
  const html = healthTrendsView(patient(), state({ data: ok(dec8) }), NOW);
  const tx = text(html);
  assert.match(tx, /Glucose overview Average glucose 197 mg\/dL GMI 8%/);   // gmi(197) = 8.0, shown as elsewhere
  assert.match(tx, /Highest reading 600 mg\/dL Dec 8 · 9:00 AM/);
  assert.match(tx, /Lowest reading 20 mg\/dL Dec 8 · 8:00 AM/);
  assert.match(tx, /Readings in range 43 % 3 of 7 readings within 70–180 mg\/dL/);
  assert.match(tx, /7 readings in this period: 7 manual, 0 CGM\./);
  // manual readings only: no sensor time in range
  assert.doesNotMatch(tx, /Time in range \(CGM\)/);
  // the chart card has no second row of Average / Highest / Lowest
  const card = html.slice(html.indexOf('class="gcard htrend"'), html.indexOf('class="gcard htcurve"'));
  assert.doesNotMatch(text(card), /Average glucose|Highest reading|Lowest reading|Readings in range/);
});

test('A. sensor time in range only when the sensor covered enough of the period', () => {
  // a CGM reading every hour on each of the 7 days, 100 mg/dL except 6 of them at 250
  const cgm = [];
  for (let d = 3; d <= 9; d++) for (let hr = 0; hr < 24; hr++) cgm.push(r(ts(2026, 12, d, hr, 5), cgm.length % 28 === 0 ? 250 : 100, 'cgm'));
  const t1 = ts(2026, 12, 9, 23, 30), tx = text(healthTrendsView(patient(), state({ data: ok(cgm) }), t1));
  assert.match(tx, /Time in range \(CGM\) \d+ % Sensor data on 7 of 7 days/);
  // two days of sensor data out of 7: not enough, no sensor time in range
  const two = cgm.filter(x => x.at >= ts(2026, 12, 8));
  assert.doesNotMatch(text(healthTrendsView(patient(), state({ data: ok(two) }), t1)), /Time in range \(CGM\)/);
});

test('A. empty, loading and partial periods show no numbers', () => {
  const none = text(healthTrendsView(patient(), state(), NOW));
  assert.match(none, /Average glucose — Highest reading — Lowest reading — Readings in range —/);
  assert.match(none, /No glucose readings in this period\./);
  const loading = healthTrendsView(patient(), state({ data: { status: 'loading' } }), NOW);
  assert.match(text(loading), /Average glucose — .*Loading the glucose readings/);
  assert.match(healthTrendsView(patient(), state({ data: { status: 'error' } }), NOW), /data-act="retry"/);
  // everything from 1 Dec on is loaded: 7 days are complete, 30 days are not
  const data = { status: 'ok', readings: [r(ts(2026, 12, 8, 9), 150)], partial: true, oldest: ts(2026, 12, 1, 9) };
  assert.match(text(healthTrendsView(patient(), state({ data }), NOW)), /Average glucose 150 mg\/dL/);
  const p30 = text(healthTrendsView(patient(), state({ period: 30, data }), NOW));
  assert.match(p30, /Average glucose — .*may be incomplete/);
  assert.equal(mainCharts(healthTrendsView(patient(), state({ period: 30, data }), NOW)), 0);
});

test('B. exactly one main chart: daily averages at 7 / 30 days, weekly at 90', () => {
  const rs = [...dec8, r(ts(2026, 12, 4, 9), 97), r(ts(2026, 11, 20, 9), 140)];
  for (const period of [7, 30, 90]) {
    const html = healthTrendsView(patient(), state({ period, data: ok(rs) }), NOW);
    assert.equal(mainCharts(html), 1, `period ${period}`);
    assert.doesNotMatch(html, /class="chart gchart"/);   // no second (old) trend chart
    assert.doesNotMatch(html, /htchips|data-act="metric"/);   // no measurement selector
    assert.match(text(html), period === 90 ? /Glucose trends Weekly average · mg\/dL/ : /Glucose trends Daily average · mg\/dL/);
  }
  const w7 = glucoseTrend(rs, { now: NOW, days: 7 }), w90 = glucoseTrend(rs, { now: NOW, days: 90 });
  assert.equal(w7.points.length, 2);
  assert.equal(w90.block, 7);
  // days without readings are shaded with their date
  const svg = glucoseTrendChart(w7, periodReadings(rs, { now: NOW, days: 7 }), { tg: DEFAULT_TG });
  assert.equal((svg.match(/class="nodata"/g) ?? []).length, 5);
  assert.match(svg, /<title>No readings: Thu, Dec 3<\/title>/);
});

test('B. Manual and CGM readings stay distinguishable: squares and dots at 7 / 30 days, counts at 90', () => {
  const rs = [r(ts(2026, 12, 8, 8), 120, 'manual'), r(ts(2026, 12, 8, 9), 180, 'cgm'), r(ts(2026, 12, 8, 10), 150, 'cgm')]
    .map(x => ({ ...x, st: 'ok' }));
  const w = glucoseTrend(rs, { now: NOW, days: 7 }), svg = glucoseTrendChart(w, rs, { tg: DEFAULT_TG });
  assert.equal((svg.match(/<rect [^>]*class="mdot"/g) ?? []).length, 1);
  assert.equal((svg.match(/<circle [^>]*class="dot"/g) ?? []).length, 2);
  assert.match(svg, /<title>120 mg\/dL · Dec 8 · 8:00 AM · Manual · Normal<\/title>/);
  assert.match(svg, /<title>180 mg\/dL · Dec 8 · 9:00 AM · CGM Sensor · /);
  assert.match(svg, /data-tip="Tue, Dec 8\nDaily average: 150 mg\/dL\n3 readings: 1 manual, 2 CGM"/);
  const lg = text(trendLegend(w, rs, DEFAULT_TG));
  assert.match(lg, /Daily average CGM Sensor Manual Target range 70–180 mg\/dL/);
  assert.doesNotMatch(text(trendLegend(w, rs.filter(x => x.src === 'manual'), DEFAULT_TG)), /CGM Sensor/);   // no sensor data, no sensor legend
  // 90 days: the weekly line only, the sources in the tooltip
  const w90 = glucoseTrend(rs, { now: NOW, days: 90 }), svg90 = glucoseTrendChart(w90, rs, { tg: DEFAULT_TG });
  assert.doesNotMatch(svg90, /class="mdot"|class="dot"/);
  assert.match(svg90, /Weekly average: 150 mg\/dL\n3 readings: 1 manual, 2 CGM/);
});

test('B. the target band and the overview use the patient\'s own targets', () => {
  const p = patient({ targets: { low: 80, high: 150 } });
  const html = healthTrendsView(p, state({ data: ok(dec8) }), NOW);
  assert.match(text(html), /Target range 80–150 mg\/dL/);
  assert.match(text(html), /Readings in range 14 % 1 of 7 readings within 80–150 mg\/dL/);   // only 150 (the edge counts)
  assert.doesNotMatch(text(html), /70–180/);
});

// Missed doses and consultations (the meanings of core charts.js glucoseTimeChart's event strip)
const withEvents = (extra = {}) => patient({
  regimen: { versions: [{ id: 'rx1@c1', rx: 'rx1', drug: 'Metformin', dose: 500, unit: 'mg' }] },
  doses: [
    { rx: 'rx1', ver: 'rx1@c1', at: ts(2026, 12, 5, 8), taken: false },
    { rx: 'rx1', ver: 'rx1@c1', at: ts(2026, 12, 6, 8), taken: true },
    { rx: 'rx2', ver: 'old', at: ts(2026, 12, 7, 20), taken: false },           // no prescription version: its id
    { rx: 'rx1', ver: 'rx1@c1', at: ts(2026, 12, 9, 20), taken: false },        // after now: not missed yet
    { rx: 'rx1', ver: 'rx1@c1', at: ts(2026, 9, 20, 8), taken: false },
    { rx: 'rx1', ver: 'rx1@c1', at: ts(2026, 9, 21, 8), taken: false },
  ],
  consultations: [{ id: 'c1', kind: 'initial', at: ts(2026, 12, 4, 10) }, { id: 'c2', kind: 'follow_up', at: ts(2026, 10, 1, 10) }],
  ...extra,
});

test('B. missed doses and consultations come from the dose log and the consultations, never invented', () => {
  const p = withEvents(), { from, to } = trendRange(NOW, 7), end = to + 86400;
  const t1 = ts(2026, 12, 9, 12);
  assert.deepEqual(missedDoses(p, from, end, t1).map(d => [d.at, d.v?.drug ?? null]), [[ts(2026, 12, 5, 8), 'Metformin'], [ts(2026, 12, 7, 20), null]]);
  assert.deepEqual(consultationMarks(p, from, end).map(c => c.id), ['c1']);
  const html = healthTrendsView(p, state({ data: ok(dec8) }), t1);
  assert.match(html, /<title>Missed dose: Metformin 500 mg · Dec 5 · 8:00 AM<\/title>/);
  assert.match(html, /<title>Missed dose: rx2 · Dec 7 · 8:00 PM<\/title>/);
  assert.equal((html.match(/class="ev-miss"/g) ?? []).length, 2);
  assert.match(html, /<g class="cmark">.*?<title>Initial consultation · Dec 4, 2026<\/title>/s);
  assert.match(text(html), /Missed dose Consultation/);
  // nothing to show: no event strip, no event legend
  const plain = healthTrendsView(patient(), state({ data: ok(dec8) }), t1);
  assert.doesNotMatch(plain, /ev-miss|class="cmark"/);
  assert.doesNotMatch(text(plain), /Missed dose|Consultation/);
});

test('B. at 90 days the missed doses are grouped per week, with the details in the tooltip', () => {
  const p = withEvents(), t1 = ts(2026, 12, 9, 12);
  const { from, to } = trendRange(t1, 90);
  const groups = groupByBlock(missedDoses(p, from, to + 86400, t1), from, 7, to);
  assert.deepEqual(groups.map(g => g.items.length), [2, 2]);
  const html = healthTrendsView(p, state({ period: 90, data: ok(dec8) }), t1);
  assert.equal((html.match(/class="ev-miss"/g) ?? []).length, 2);   // one × per week, not one per dose
  assert.match(html, /class="evn">2</);
  assert.match(html, /<title>Missed doses Sep 18 – Sep 24, 2026: 2\nMissed dose: Metformin 500 mg · Sep 20 · 8:00 AM\nMissed dose: Metformin 500 mg · Sep 21 · 8:00 AM<\/title>/);
  assert.match(html, /Follow-up consultation · Oct 1, 2026/);
});

test('C. the curve keeps its own day: changing it never changes the period or the overview', () => {
  const rs = [...dec8, r(ts(2026, 12, 4, 9), 97)];
  const a = healthTrendsView(patient(), state({ data: ok(rs), day: ts(2026, 12, 8) }), NOW);
  const b = healthTrendsView(patient(), state({ data: ok(rs), day: ts(2026, 12, 4) }), NOW);
  const part = (html, x, y) => html.slice(html.indexOf(x), html.indexOf(y)).replace(/htg\d+/g, 'htg');   // gradient ids are unique per drawing
  assert.equal(part(a, 'class="gperiod"', 'class="gcard htcurve"'), part(b, 'class="gperiod"', 'class="gcard htcurve"'));
  assert.match(text(a), /Readings that day 7 In range that day 43 % Lowest that day 20 mg\/dL/);
  assert.match(text(b), /Readings that day 1 In range that day 100 % Lowest that day 97 mg\/dL/);
  // the curve opens on the newest day with readings
  assert.match(text(healthTrendsView(patient(), state({ data: ok(rs) }), NOW)), /Tue, Dec 8 .*Readings that day 7/);
});

test('C. the curve of a day without readings says so', () => {
  const tx = text(healthTrendsView(patient(), state({ day: ts(2026, 12, 3) }), NOW));
  assert.match(tx, /No readings on this day/);
  assert.match(tx, /Readings that day 0 In range that day — Lowest that day —/);
});

test('a selected point shows its value and date in the chart header', () => {
  const html = healthTrendsView(patient(), state({ sel: 0, data: ok([...dec8, r(ts(2026, 12, 4, 9), 97)]) }), NOW);
  assert.match(text(html), /Selected: 97 mg\/dL · Fri, Dec 4 Clear selection/);
  assert.match(html, /aria-pressed="true"/);
});

// ===== Axis labels: a step that is not a whole number is never rounded =====
test('tick labels keep the decimals of the step', () => {
  const labels = (lo, hi) => tickLabels(lo, hi).map(x => x[1]);
  assert.deepEqual(labels(0, 250), ['0.0', '62.5', '125.0', '187.5', '250.0']);   // not 63 / 188
  assert.deepEqual(labels(50, 200), ['50.0', '87.5', '125.0', '162.5', '200.0']);
  assert.deepEqual(labels(0, 300), ['0', '75', '150', '225', '300']);             // whole steps stay whole
  // 1.25 / 4 = 0.3125: the ticks sit at quarters of the axis (like the Patient App), so this one needs 4 decimals
  assert.deepEqual(labels(6.5, 7.75), ['6.5000', '6.8125', '7.1250', '7.4375', '7.7500']);
  assert.deepEqual(labels(6, 8), ['6.0', '6.5', '7.0', '7.5', '8.0']);           // a narrow axis keeps one decimal
  assert.deepEqual(labels(0, 1), ['0.00', '0.25', '0.50', '0.75', '1.00']);       // 0.25 needs two
  assert.deepEqual(tickLabels(0, 250).map(x => x[0]), [0, 62.5, 125, 187.5, 250]);
});

test('the trend chart writes 187.5, not 188, on a 0–250 axis', () => {
  const w = glucoseTrend([r(ts(2026, 12, 5, 9), 200), r(ts(2026, 12, 8, 9), 60)], { now: NOW, days: 7 });
  assert.equal(axisBounds(w.points.map(p => p.value), { band: [70, 180] }).join(), '0,250');
  const svg = glucoseTrendChart(w, [], { tg: DEFAULT_TG });
  // the value ticks are drawn first (left of the plot, x = L - 6 = 42); the end-anchored date label comes later
  const ticks = [...svg.matchAll(/x="42" y="[\d.]+" text-anchor="end" class="ax">([^<]+)</g)].map(m => m[1]).filter(x => x !== 'mg/dL');
  assert.deepEqual(ticks, ['0.0', '62.5', '125.0', '187.5', '250.0']);
  assert.doesNotMatch(svg, />188</);
});


// ===== Glucose curve: readings above the scale =====
test('a reading above 300 mg/dL is a triangle on the top edge with its real value', () => {
  const day = ts(2026, 12, 8);
  const svg = curveChart([r(ts(2026, 12, 8, 9), 250), r(ts(2026, 12, 8, 12), 450), r(ts(2026, 12, 8, 15), 300)], DEFAULT_TG, { day });
  assert.equal(CURVE_MAX, 300);
  const off = [...svg.matchAll(/<path [^>]*class="htoff"[^>]*>/g)].map(m => m[0]);
  assert.equal(off.length, 1);                       // 300 itself is on the scale
  assert.match(off[0], /data-v="450"/);
  assert.match(off[0], /data-tip="450 mg\/dL · [^"]+above 300 mg\/dL, drawn at the top edge/);
  assert.match(off[0], /aria-label="450 mg\/dL/);
  assert.match(off[0], /tabindex="0"/);
  // the triangle's tip is at the top of the plot (T = 10)
  assert.match(off[0], /d="M[\d.]+ 9L/);
  // the other readings stay points with their own values
  assert.match(svg, /class="cpt"[^>]*data-tip="250 mg\/dL/);
  assert.match(svg, /class="cpt"[^>]*data-tip="300 mg\/dL/);
  // the line still goes through the top edge (clamped), so its shape is unchanged
  assert.match(svg, /<polyline points="[^"]*,10 /);
});

test('the curve legend explains the triangle only on a day that has one', () => {
  assert.match(curveLegend(DEFAULT_TG, [r(1, 450)]), /Above 300 mg\/dL \(drawn at the top edge\)/);
  assert.doesNotMatch(curveLegend(DEFAULT_TG, [r(1, 280)]), /Above 300/);
  const html = healthTrendsView(patient(), state({ day: ts(2026, 12, 8), data: ok(dec8) }), NOW);
  assert.match(html, /class="htoff"/);            // dec8 has 600 mg/dL
  assert.match(text(html), /Above 300 mg\/dL/);
});
