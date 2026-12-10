// The patient file's Overview tab (js/ui/overview.js) with the test patients (the default data source): the order of
// its sections, the four tiles and their numbers (the same functions as before the redesign), the notifications, the
// empty states and the compact 14-day chart (js/ui/charts.js dailyTrendChart, compact). Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/patient.html', search: '?data=mock', hash: '', replace() {} };   // the demo data, chosen explicitly
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { getPatients, getNotifications } = await import('../js/data/api.js');
const { overviewView, overviewNumbers, overviewTrend, OV_NOTIF_SHOWN } = await import('../js/ui/overview.js');
const { dailyTrendChart, dailyTrendLegend } = await import('../js/ui/charts.js');
const { glucoseStats, targets } = await import('../js/core/clinical.js');
const { episodes } = await import('../js/core/analytics.js');
const { readingStats } = await import('../js/core/trends.js');
const { DAY, now } = await import('../js/core/time.js');
const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;

const ps = Object.values(await getPatients()), all = await getNotifications();
const notifsOf = p => all.filter(n => n.pid === p.id);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/[⁦-⁩]/g, '').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
// The tiles: [label, value, second line]
const tiles = html => {
  const box = html.slice(html.indexOf('class="stats ovtiles ov4"'), html.indexOf('class="ovtop'));
  // the value as read: "42%" (the % sign is its own <span>, so the space text() leaves before it is dropped)
  return [...box.matchAll(/<small>([^<]*)<\/small><b>(.*?)<\/b>(?:<small class="csub">(.*?)<\/small>)?/g)].map(m => [m[1], text(m[2]).replace(/ %$/, '%'), text(m[3] ?? '')]);
};
const view = (p, notifs = notifsOf(p), t0 = now()) => overviewView(p, { id: p.id, notifs, t0 }).html;

test('the test data has patients to check', () => {
  assert.ok(ps.length >= 3);
  assert.ok(ps.some(p => p.readings.length > 100));
});

test('order: notifications, open requests, tiles, the 14-day trend, treatment, then type, protocol and targets', () => {
  for (const p of ps) {
    const html = view(p), at = s => html.indexOf(s);
    assert.ok(at('class="ovnotif"') >= 0 && at('class="ovnotif"') < at('class="stats ovtiles ov4"'), p.name);
    if (at('class="ovreq"') >= 0) assert.ok(at('class="ovnotif"') < at('class="ovreq"') && at('class="ovreq"') < at('ovtiles'));
    assert.ok(at('ovtiles') < at('class="ovsec ovtrend"'));
    assert.ok(at('class="ovsec ovtrend"') < at('ovtx'));
    assert.ok(at('ovtx') < at(`>${en['pf.targets']}<`));
  }
});

test('exactly four tiles: Latest, Average, Readings in range, Lowest; the old low-episodes and HbA1c tiles are gone', () => {
  for (const p of ps) {
    const ts = tiles(view(p));
    assert.deepEqual(ts.map(x => x[0]), [en['home.last'], en['card.avg'], 'Readings in range', 'Lowest Glucose'], p.name);
    const html = view(p);
    assert.doesNotMatch(html, new RegExp(en['st2.p.low_ep']));
    assert.doesNotMatch(html, /Time in range/i);
  }
});

test('Latest and Average are the same numbers as before (latest reading; glucoseStats of the last 14 days)', () => {
  for (const p of ps) {
    const t0 = now(), tg = targets(p), rs14 = p.readings.filter(r => r.at >= t0 - 14 * DAY && r.at < t0);
    const s14 = glucoseStats(rs14, tg), [latest, avg] = tiles(view(p, notifsOf(p), t0));
    assert.equal(latest[1], `${p.readings[0].v} mg/dL`, p.name);
    assert.equal(avg[1], `${s14.avg} mg/dL`, p.name);
    assert.equal(avg[2], `Last 14 days · ${s14.total} readings`, p.name);
  }
});

test('Readings in range is readingStats of the same 14 days and the patient\'s own targets', () => {
  for (const p of ps) {
    const t0 = now(), { rs14, tg } = overviewNumbers(p, t0), st = readingStats(rs14, tg);
    const inRange = tiles(view(p, notifsOf(p), t0))[2];
    assert.equal(inRange[1], `${st.inRange.toFixed(0)}%`, p.name);
    assert.equal(inRange[2], `${st.inN} of ${st.count} readings · target ${tg.low}–${tg.high} mg/dL`, p.name);
  }
});

test('Lowest is the lowest reading of the 14 days; its second line counts the level-2 low episodes as before', () => {
  for (const p of ps) {
    const t0 = now(), tg = targets(p), rs14 = p.readings.filter(r => r.at >= t0 - 14 * DAY && r.at < t0);
    const l2 = episodes(p, t0 - 14 * DAY, t0).low.filter(e => e.l2).length;
    const lowest = tiles(view(p, notifsOf(p), t0))[3];
    assert.equal(lowest[1], `${Math.min(...rs14.map(r => r.v))} mg/dL`, p.name);
    assert.equal(lowest[2], `Low episodes below ${tg.vlow} mg/dL: ${l2}`, p.name);
  }
});

test('notifications: at most 3 rows, newest first, the title counts all; none: the usual empty line', () => {
  const p = ps.find(x => notifsOf(x).length) ?? ps[0], n0 = notifsOf(p)[0];
  const many = Array.from({ length: 5 }, (_, i) => ({ ...n0, id: `x${i}`, ack: null, at: n0.at - i * 60 }));
  const html = view(p, many), sec = html.slice(html.indexOf('class="ovnotif"'), html.indexOf('</section>'));
  assert.equal(OV_NOTIF_SHOWN, 3);
  assert.equal((sec.match(/class="row compact/g) ?? []).length, 3);
  assert.match(text(sec), /Unreviewed notifications \(5\) All notifications/);
  assert.match(sec, /href="notifications\.html\?p=\d+"/);
  // reviewed ones are not counted
  assert.match(text(view(p, many.map((n, i) => ({ ...n, ack: i < 4 ? 1 : null })))), /Unreviewed notifications \(1\)/);
  const none = view(p, []);
  assert.match(none, /class="ovnone"/);
  assert.match(text(none), /No unreviewed notifications\. All notifications/);
});

test('empty states: no readings at all, and a single reading', () => {
  const base = ps[0];
  const empty = tiles(view({ ...base, readings: [] }));
  assert.deepEqual(empty.map(x => x[1]), ['—', '—', '—', '—']);
  assert.deepEqual(empty.map(x => x[2]), ['No glucose readings available yet', 'Last 14 days', 'Last 14 days', 'Last 14 days']);
  assert.match(dailyTrendChart(overviewTrend({ readings: [] }), targets(base), 'x', 720, { compact: true }), /No readings in this period|No glucose readings/);
  const one = { ...base, readings: [{ id: 'r1', at: now() - 3600, v: 150, src: 'manual', st: 'ok' }] };
  const t1 = tiles(view(one));
  assert.deepEqual(t1.map(x => x[1]), ['150 mg/dL', '150 mg/dL', '100%', '150 mg/dL']);
  assert.match(t1[2][2], /^1 of 1 readings · target /);
});

test('the compact chart: about 200 px, at most 6 nice ticks, light min–max lines, the band and the day tooltips stay', () => {
  for (const p of [...ps, { ...ps[0], readings: [...ps[0].readings, { id: 'hi', at: now() - 7200, v: 600, src: 'manual', st: 'crit' }] }]) {
    const tr = overviewTrend(p), tg = targets(p), svg = dailyTrendChart(tr, tg, 'x', 900, { compact: true });
    assert.match(svg, /viewBox="0 0 900 182"/);
    const ticks = [...svg.matchAll(/<text x="40" y="[\d.]+" text-anchor="end" class="ax">(\d+)<\/text>/g)].map(m => Number(m[1]));
    assert.ok(ticks.length >= 2 && ticks.length <= 6, `${ticks}`);
    assert.ok(ticks.every(v => v % 100 === 0), `${ticks}`);
    assert.ok(Math.max(...ticks) >= Math.max(...tr.filter(d => d.max != null).map(d => d.max)), 'the axis reaches every value');
    // a daily min–max line on every day that has a range (the Overview's CSS draws them thin and light)
    assert.equal((svg.match(/class="whisk"/g) ?? []).length, tr.filter(d => d.avg !== null && d.min != null && d.max > d.min).length);
    assert.match(svg, /class="band"/);
    if (tr.some(d => d.avg === null)) assert.match(svg, /No readings this day/);
  }
  // without the option the chart keeps its min–max lines and its 194-unit height
  const full = dailyTrendChart(overviewTrend(ps[0]), targets(ps[0]), 'x', 720);
  assert.match(full, /viewBox="0 0 720 194"/);
  assert.match(full, /class="whisk"/);
});

test('compact: a day with 600 and 20 draws one line from 20 to 600, the axis reaches 600, still at most 6 ticks', () => {
  const p = { ...ps[0], readings: [...ps[0].readings, { id: 'hi', at: now() - 120, v: 600, src: 'manual', st: 'crit' }, { id: 'lo', at: now() - 60, v: 20, src: 'manual', st: 'crit' }] };
  const tr = overviewTrend(p), svg = dailyTrendChart(tr, targets(p), 'x', 900, { compact: true });
  const day = tr.at(-1);   // today (both readings are from the last two minutes)
  assert.deepEqual([day.min, day.max], [20, 600]);
  const ticks = [...svg.matchAll(/<text x="40" y="[\d.]+" text-anchor="end" class="ax">(\d+)<\/text>/g)].map(m => Number(m[1]));
  assert.ok(ticks.length <= 6 && Math.max(...ticks) >= 600 && Math.min(...ticks) === 0, `${ticks}`);
  // the last day's line spans the whole axis range from 20 to 600 and sits under its average dot
  const g = svg.slice(svg.lastIndexOf('<g class="pt"'));
  assert.match(g, /<line [^>]*class="whisk"\/>.*<circle /s);
  const [y1, y2] = [...g.matchAll(/y[12]="([\d.]+)"/g)].map(m => Number(m[1]));
  // its length is exactly 600 − 20 on the axis scale: the plot is 182 − 24 − 28 = 130 units for 0 → the top tick
  assert.ok(Math.abs((y2 - y1) - 130 * (600 - 20) / Math.max(...ticks)) < 0.2, `${y1} → ${y2}`);
});

test('the compact legend lists the daily min–max lines, like the default one', () => {
  const tr = overviewTrend(ps[0]), tg = targets(ps[0]);
  assert.match(dailyTrendLegend(tg, tr, { compact: true }), new RegExp(`class="lg whiskk"></i>${en['ov.tr.lg_range']}`));
  assert.equal(dailyTrendLegend(tg, tr, { compact: true }), dailyTrendLegend(tg, tr));
  assert.match(view(ps[0]), /class="lg whiskk"/);
});

test('the trend card links to the Glucose Monitoring tab; no event strip in the Overview', () => {
  const html = view(ps[0]);
  assert.match(html, /<a class="btn ghost sm ovbtn" href="#t-glu" data-goto="t-glu"><span>Open Glucose Monitoring<\/span>/);
  assert.match(text(html), /Glucose trend – last 14 days/);
  assert.doesNotMatch(html, /ev-miss|class="cmark"/);
});

// The actions of the section headers: small outline buttons, label then an arrow icon (no typed chevron)
const headerButtons = html => [...html.matchAll(/<a class="btn ghost sm ovbtn"[^>]*>.*?<\/a>/gs)].map(m => m[0]);
test('the header actions are small outline buttons with an arrow icon, not text links with a typed chevron', () => {
  const p = ps.find(x => x.regimen.active.length) ?? ps[0], n0 = notifsOf(p)[0] ?? notifsOf(ps[0])[0];
  for (const html of [view(p, n0 ? [{ ...n0, ack: null }] : []), view(p, [])]) {
    const bs = headerButtons(html);
    assert.equal(bs.length, 3);   // All notifications (header or empty line), Open Glucose Monitoring, Medications
    assert.deepEqual(bs.map(b => b.match(/href="([^"]+)"/)[1]).sort(), ['#t-glu', '#t-med', `notifications.html?p=${p.id}`].sort());
    for (const b of bs) {
      assert.match(b, /<svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M5 12h14"\/><path d="m13 6 6 6-6 6"\/><\/svg><\/a>$/);
      assert.doesNotMatch(b, /›|‹|class="lc/);
    }
    assert.match(html, /data-goto="t-glu"/);
    assert.match(html, /data-goto="t-med"/);
    // no header text link with a typed chevron is left in the Overview
    assert.doesNotMatch(html, /<a class="lnk"[^>]*>[^<]*<span class="lc"/);
  }
  // the empty line keeps its wording beside the button
  assert.match(text(view(p, [])), /No unreviewed notifications\. All notifications/);
});

test('the arrow is one of the line icons; English and Arabic keep the same keys', async () => {
  const { ICONS } = await import('../js/core/icons-data.js');
  assert.equal(ICONS.arrowright, '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>');
  assert.deepEqual(Object.keys(ar).filter(k => !(k in en)), []);
  assert.deepEqual(Object.keys(en).filter(k => !(k in ar)), []);
  for (const k of ['ov.all_notif', 'ov.to_meds', 'ov.to_glu']) assert.ok(en[k] && ar[k], k);
});

test('English and Arabic have the same keys', () => {
  assert.deepEqual(Object.keys(ar).filter(k => !(k in en)), []);
  assert.deepEqual(Object.keys(en).filter(k => !(k in ar)), []);
  for (const k of ['ov.to_glu', 'ov.in_range_sub', 'ov.lowest', 'ov.low_l2']) assert.ok(ar[k] && en[k], k);
  assert.ok(!('ov.a1c_prev' in en) && !('ov.a1c_prev' in ar));
});
