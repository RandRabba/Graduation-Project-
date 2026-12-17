// Population numbers for the Statistics page (all linked patients, or one chosen patient). Pure functions, no DOM, so
// they can be unit-tested. Everything is counted from the recorded readings; nothing is estimated or filled in.
//
// Two different measurements, never mixed:
//  - PATIENT status (statusCounts): the calculated current status of each patient (core/clinical.js overallStatus,
//    last 14 days). It does not depend on the selected period.
//  - READING statistics (readingCounts and below): every glucose reading of the selected period, each classified with
//    the SAME thresholds as everywhere else (core/clinical.js classify) against ITS OWN patient's targets.
// Percentages of one breakdown always add up to exactly 100 (largest-remainder rounding, one decimal).
import { targets, classify } from './clinical.js';
import { startOfDay, addDays } from './time.js';

// Current status counts (the calculated status of each patient; 'none' = not enough data to assess)
export function statusCounts(list) {
  const c = { total: list.length, ok: 0, ctrl: 0, crit: 0, none: 0 };
  for (const p of list) c[['ok', 'ctrl', 'crit'].includes(p.status) ? p.status : 'none']++;
  return c;
}

export const inPeriod = (rs, from, to) => (rs ?? []).filter(r => Number.isFinite(r?.v) && r.at >= from && r.at < to);

// entries: [{ p, rs }] (rs: the patient's readings of the period). Counts per class (crit is split into low / high:
// below the very-low limit or above the very-high one), the sum and the patients who contributed at least one reading
export function readingCounts(entries) {
  const c = { n: 0, sum: 0, patients: 0, critLow: 0, low: 0, inRange: 0, high: 0, critHigh: 0 };
  for (const { p, rs } of entries) {
    if (!rs.length) continue;
    c.patients++;
    const tg = targets(p);
    for (const r of rs) {
      c.n++; c.sum += r.v;
      const k = classify(r.v, tg);
      if (k === 'crit') c[r.v < tg.low ? 'critLow' : 'critHigh']++;
      else c[{ low: 'low', ok: 'inRange', ctrl: 'high' }[k]]++;
    }
  }
  return c;
}

// Shares of `counts` in percent, one decimal, adding up to exactly 100 (or all null when there is nothing to share)
export function shares(counts) {
  const total = counts.reduce((a, b) => a + b, 0);
  if (!total) return counts.map(() => null);
  const raw = counts.map(n => n * 1000 / total), base = raw.map(Math.floor);
  let left = 1000 - base.reduce((a, b) => a + b, 0);
  raw.map((v, i) => [v - base[i], i]).sort((a, b) => b[0] - a[0]).forEach(([, i]) => { if (left > 0) { base[i]++; left--; } });
  return base.map(v => v / 10);
}

// Distribution (four classes, no reading counted twice): critical (both ends), below target, in range, above target
export function distribution(c) {
  const parts = [['crit', c.critLow + c.critHigh], ['low', c.low], ['in', c.inRange], ['high', c.high]];
  const pct = shares(parts.map(([, n]) => n));
  return parts.map(([k, n], i) => ({ k, n, pct: pct[i] }));
}

// Overview: average, and the share in / above / below the target range. Above and below INCLUDE the critical readings
// on that side, so the three shares add up to 100
export function overview(c) {
  const above = c.high + c.critHigh, below = c.low + c.critLow, [inPct, abovePct, belowPct] = shares([c.inRange, above, below]);
  return { n: c.n, patients: c.patients, average: c.n ? Math.round(c.sum / c.n) : null, inPct, abovePct, belowPct, inN: c.inRange, aboveN: above, belowN: below };
}

// This period against the previous one of the same length. Each change has a direction (up / down / same) and, where
// the consensus goal gives one, what it means: more readings in range is better; fewer above or below target is
// better. The average has no "better" (both too high and too low are a problem): it is shown as higher / lower only.
// A share that moved by less than SMALL_CHANGE_PP percentage points is reported as a small change, never as better or
// worse (a display choice, not a clinical rule: it keeps rounding-level noise from being presented as a trend).
// null when either period has no readings
export const SMALL_CHANGE_PP = 1;
export function compare(cur, prev) {
  if (!cur.n || !prev.n) return null;
  const m = (key, v, pv, better, digits) => {
    const d = Math.round((v - pv) * 10 ** digits) / 10 ** digits;
    const small = better && Math.abs(d) < SMALL_CHANGE_PP;
    return { key, v, pv, d, dir: d > 0 ? 'up' : d < 0 ? 'down' : 'same',
      verdict: d === 0 || !better ? 'neutral' : small ? 'small' : (better === 'up') === (d > 0) ? 'better' : 'worse' };
  };
  return [m('avg', cur.average, prev.average, null, 0), m('in', cur.inPct, prev.inPct, 'up', 1),
    m('above', cur.abovePct, prev.abovePct, 'down', 1), m('below', cur.belowPct, prev.belowPct, 'down', 1)];
}

// One point per local calendar day of [from, to): the average of that day's readings (a calculated value), with the
// lowest and highest actual reading and how many there were. A day without readings has avg null (a gap, never
// joined to its neighbours by the chart)
export function dailySeries(entries, from, to) {
  const out = [];
  for (let d = startOfDay(from); d < to; d = addDays(d, 1)) {
    const e = addDays(d, 1), vs = [];
    for (const { rs } of entries) for (const r of rs) if (r.at >= d && r.at < e && r.at >= from && r.at < to) vs.push(r.v);
    out.push({ day: d, n: vs.length, avg: vs.length ? Math.round(vs.reduce((a, v) => a + v, 0) / vs.length) : null,
      min: vs.length ? Math.min(...vs) : null, max: vs.length ? Math.max(...vs) : null });
  }
  return out;
}

// The target band of a chart that shows several patients: their common range when they all share it, otherwise null
export function commonTargets(ps) {
  const ts = ps.map(p => targets(p));
  if (!ts.length) return null;
  return ts.every(x => x.low === ts[0].low && x.high === ts[0].high) ? ts[0] : null;
}
