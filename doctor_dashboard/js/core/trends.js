// Glucose trends and the daily glucose curve of the patient file's Glucose Monitoring tab (ui/health-trends.js).
// Pure functions, no DOM.
//
// The numbers follow the Patient App's Summary screen, so the doctor and the patient see the same values for the same
// readings: patient_interface/lib/health_trends.dart (glucoseTrend, _TrendPainter._bounds) and
// patient_interface/lib/summary_screen.dart (GlucoseStats, readingsOfDays, dayCurve). Differences on purpose:
//   - days are local days of THIS browser (the Patient App uses the phone's time zone); both are Unix times underneath
//   - the target band is the patient's own (core/clinical targets), 70–180 mg/dL unless a consultation changed it
//   - each point also counts the Manual and CGM readings behind it (the dashboard shows both sources)
import { DAY, now as nowTs, startOfDay, addDays } from './time.js';

export const TREND_PERIODS = [7, 30, 90];
export const TREND_DAYS_MAX = 90;

// The local calendar day of ts as a whole number. Counted from the date, not from hours, so a day that is 23 or 25
// hours long (daylight saving) still counts as one
export function calendarDay(ts) {
  const d = new Date(ts * 1000);
  return Math.round(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / (DAY * 1000));
}

// First and last local day (both included, at midnight) of the `days` days up to and including the day of `now`
export function trendRange(now, days) {
  const to = startOfDay(now);
  return { from: addDays(to, -(days - 1)), to };
}

const mean = vs => vs.reduce((a, b) => a + b, 0) / vs.length;

// The readings of the `days` local days up to and including the day of `now` (the period of the tab)
export function periodReadings(readings, { now = nowTs(), days }) {
  const { from, to } = trendRange(now, days), first = calendarDay(from), last = calendarDay(to);
  return readings.filter(r => Number.isFinite(r?.v) && Number.isFinite(r?.at) && calendarDay(r.at) >= first && calendarDay(r.at) <= last);
}

// The glucose trend of `readings` ([{at, v, src}], any order) for the `days` local days up to `now`, like the Patient
// App: a point is the mean of its readings; Average / Lowest / Highest of the single readings. Periods under 90 days get
// one point per day; 90 days one point per block of 7 days, counted from the first day of the period and placed on that
// first day. Only days (or blocks) with readings get a point: no zeros for gaps.
// Points are oldest first: [{ day (local midnight), value, n, manual, cgm (the readings behind the point by source) }]
export function glucoseTrend(readings, { now = nowTs(), days }) {
  const { from, to } = trendRange(now, days), first = calendarDay(from);
  const block = days >= 90 ? 7 : 1;
  const rs = periodReadings(readings, { now, days }), groups = new Map();
  for (const r of rs) {
    const b = Math.floor((calendarDay(r.at) - first) / block);
    if (!groups.has(b)) groups.set(b, []);
    groups.get(b).push(r);
  }
  const points = [...groups.keys()].sort((a, b) => a - b).map(b => {
    const g = groups.get(b), cgm = g.filter(r => r.src === 'cgm').length;
    return { day: addDays(from, b * block), value: mean(g.map(r => r.v)), n: g.length, manual: g.length - cgm, cgm };
  });
  const values = rs.map(r => r.v);
  return {
    from, to, block, points, count: values.length,
    average: values.length ? mean(values) : null,
    lowest: values.length ? Math.min(...values) : null,
    highest: values.length ? Math.max(...values) : null,
  };
}

// Round axis bounds with a little headroom (the Patient App's _TrendPainter._bounds): [min, max]
export function niceStep(range) {
  const raw = range / 4, mag = 10 ** Math.floor(Math.log10(raw));
  for (const m of [1, 2, 2.5, 5, 10]) if (raw <= m * mag) return m * mag;
  return 10 * mag;
}
export function axisBounds(values, { band = null } = {}) {
  let lo = Math.min(...values), hi = Math.max(...values);
  if (band) { lo = Math.min(lo, band[0]); hi = Math.max(hi, band[1]); }
  const pad = Math.max((hi - lo) * 0.15, 5);
  const step = niceStep(hi - lo + 2 * pad);
  return [Math.max(0, Math.floor((lo - pad) / step) * step), Math.ceil((hi + pad) / step) * step];
}

// The 5 tick values of an axis from axisBounds, with their labels: [[value, label], ...]. A step that is not a whole
// number (62.5, 0.25) shows the decimals it needs (187.5, 6.75), so no label is rounded; a narrow axis (under 10) keeps
// at least one decimal (like the Patient App). Whole steps stay whole numbers
export function tickLabels(lo, hi) {
  const step = (hi - lo) / 4, whole = x => Math.abs(x - Math.round(x)) < 1e-9;
  let d = 0;
  while (d < 4 && !whole(step * 10 ** d)) d++;   // the ticks are quarters of bounds on a nice step: 4 is always enough
  if (hi - lo < 10) d = Math.max(d, 1);
  return Array.from({ length: 5 }, (_, i) => { const v = lo + step * i; return [v, v.toFixed(d)]; });
}

// The numbers of a set of readings (the period's Glucose overview, and one day of the curve), like the Patient App's
// GlucoseStats: every reading counts, manual ones too. inRange is the share of the READINGS within the target band
// (both limits included), not the sensor time in range of core/clinical glucoseStats. manual / cgm: readings by source
export function readingStats(rs, tg) {
  const vs = rs.map(r => r.v), n = vs.length, cgm = rs.filter(r => r.src === 'cgm').length;
  if (!n) return { count: 0, manual: 0, cgm: 0, average: null, lowest: null, highest: null, low: null, inRange: null, high: null, inN: 0 };
  const lowN = vs.filter(v => v < tg.low).length, highN = vs.filter(v => v > tg.high).length;
  const low = 100 * lowN / n, high = 100 * highN / n;
  return { count: n, manual: n - cgm, cgm, average: mean(vs), lowest: Math.min(...vs), highest: Math.max(...vs),
    low, inRange: 100 - low - high, high, inN: n - lowN - highN };
}

// ===== Glucose curve: one local day =====
// The top of the curve's scale (mg/dL): higher readings are drawn on the edge with their own mark
export const CURVE_MAX = 300;
// The readings of the local day of `day`, oldest first
export function dayReadings(readings, day) {
  const d = calendarDay(day);
  return readings.filter(r => calendarDay(r.at) === d).sort((a, b) => a.at - b.at);
}
// The hour of the day on the wall clock (0–24), like the Patient App's dayCurve
export function hourOfDay(ts) { const d = new Date(ts * 1000); return d.getHours() + d.getMinutes() / 60; }
// The day the curve shows first: the day of the newest reading from `from` to the end of `to`, otherwise `to`
export function latestDay(readings, from, to) {
  const end = addDays(to, 1);
  const last = readings.reduce((m, r) => (r.at >= from && r.at < end && (m === null || r.at > m) ? r.at : m), null);
  return startOfDay(last ?? to);
}

// ===== Events on the trend's time axis (the meanings of core charts.js glucoseTimeChart's event strip) =====
// Missed doses: the patient's dose log (p.doses, GET /patients/{id}/doses) entries not taken, from `from` to `end`
// (not after `now`), oldest first, each with the prescription version it belongs to (or null)
export function missedDoses(p, from, end, now = nowTs()) {
  const vs = p.regimen?.versions ?? [];
  const verOf = d => vs.find(x => x.id === d.ver) ?? vs.filter(x => x.rx === d.rx).at(-1) ?? null;
  return (p.doses ?? []).filter(d => !d.taken && Number.isFinite(d.at) && d.at >= from && d.at < end && d.at <= now)
    .sort((a, b) => a.at - b.at).map(d => ({ ...d, v: verOf(d) }));
}
// Consultations documented in the period, oldest first
export function consultationMarks(p, from, end) {
  return (p.consultations ?? []).filter(c => Number.isFinite(c.at) && c.at >= from && c.at < end).sort((a, b) => a.at - b.at);
}
// Missed doses grouped by the trend's blocks (7 days at 3 months): [{ from, to (last day), items }]
export function groupByBlock(items, from, block, last) {
  const first = calendarDay(from), out = new Map();
  for (const x of items) {
    const b = Math.floor((calendarDay(x.at) - first) / block);
    if (!out.has(b)) out.set(b, { from: addDays(from, b * block), to: Math.min(addDays(from, b * block + block - 1), last), items: [] });
    out.get(b).items.push(x);
  }
  return [...out.keys()].sort((a, b) => a - b).map(b => out.get(b));
}
