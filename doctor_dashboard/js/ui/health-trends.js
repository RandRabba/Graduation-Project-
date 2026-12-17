// The patient file's Glucose Monitoring tab, upper part (patient.html#t-glu): the reporting period (7 / 30 / 90 local
// calendar days with the window dates), A. Glucose overview (Average / Highest / Lowest / Readings in range, and sensor
// time in range only when there is enough sensor data), B. Glucose trends (the ONE main chart: daily averages over the
// patient's target band, every Manual and CGM reading, missed doses and consultations on the same time axis; 90 days:
// weekly averages) and C. Daily glucose curve (one calendar day, previous / next day, Expand). Every number comes from
// core/trends.js. The period also drives the Glucose alerts (D), which ui/patient-dashboards.js draws: `onPeriod`.
//
// The glucose readings of the whole 3 months are loaded for this patient only when the tab is first shown
// (data/api.js getReadings: the same linked-patient route as the rest of the file). Until then the numbers stay "—";
// a failed load shows Retry. When the backend had more readings than it sends at once, a period that may miss older
// readings shows no numbers instead of wrong ones.
// The choices are kept in the URL (hp: period, cd: curve day), so a reload or a shared link keeps them. The curve's day
// never changes the period; a selected day of the trend opens that day in the curve (one direction only).
import { t, tt, tv, ldate, DF, ltr, chev, dateRange } from '../core/i18n.js';
import { h } from '../core/dom.js';
import { now as nowTs, addDays, startOfDay, ymd, parseYmd } from '../core/time.js';
import { targets, cgmCoverage, tirBreakdown } from '../core/clinical.js';
import { gmi } from '../core/analytics.js';
import { TREND_PERIODS, TREND_DAYS_MAX, glucoseTrend, trendRange, periodReadings, readingStats, axisBounds, tickLabels,
  calendarDay, dayReadings, hourOfDay, latestDay, CURVE_MAX, missedDoses, consultationMarks, groupByBlock } from '../core/trends.js';
import { card, UNIT, medDose } from './components.js';
import { wireTips } from './charts.js';
import { listen } from './scope.js';

const r1 = v => Math.round(v * 10) / 10;
const fmt = (v, digits = 0) => (v === null || v === undefined || !Number.isFinite(v) ? '—' : v.toFixed(digits));
let gradN = 0;

// The tooltip of one reading (the same words as core charts.js glucoseTimeChart: value, time, source, status)
const readingTip = r => `${r.v} mg/dL · ${ldate(DF.SHORT_TIME, r.at)} · ${t(r.src === 'cgm' ? 'src.cgm' : 'src.manual')}${r.st ? ` · ${t(r.st === 'ctrl' ? 'st.reading.ctrl' : 'st.' + r.st)}` : ''}`;
// A missed dose (glucoseTimeChart's words: "Missed dose: <drug dose> · <time>"); a dose without its prescription
// version shows its prescription id, like the Statistics page did
const doseLabel = d => (d.v ? `${d.v.drug} ${medDose(d.v)}` : String(d.rx ?? ''));
const missTip = d => `${t('mon.missed_dose')}: ${doseLabel(d)} · ${ldate(DF.SHORT_TIME, d.at)}`;
const consTip = c => `${tv('cons.kind.', c.kind) || t('mon.lg_cons')} · ${ldate(DF.DATE, c.at)}`;

// ===== B. The main Glucose trends chart =====
// win: core/trends glucoseTrend. rs: the period's readings (drawn one by one at 7 / 30 days). missed / marks: core/trends
// missedDoses / consultationMarks of the period. sel: the selected point's index or null. Each point is a focusable
// button (data-i). The time axis runs from the first day 00:00 to the end of today, left to right in both languages.
// height: a taller drawing (viewBox units) when the card has room for it (mountHealthTrends fitChart); the plot grows,
// the text and the strip under it keep their size. Without it the chart is 236 (260 with events) units tall
export function glucoseTrendChart(win, rs, { tg, sel = null, missed = [], marks = [], label = '', width = 720, height = null } = {}) {
  const pts = win.points, daily = win.block === 1, from = win.from, end = addDays(win.to, 1);
  const ev = missed.length > 0 || marks.length > 0;
  const H = Math.max(ev ? 260 : 236, height ?? 0), W = width, L = 48, R = W - 14, T = 24;   // T leaves room for the unit label
  const B = H - (ev ? 54 : 30), EV = B + 20;
  const dots = daily ? rs : [];
  const [lo, hi] = axisBounds([...pts.map(p => p.value), ...dots.map(r => r.v)], { band: [tg.low, tg.high] });
  const X = ts => r1(L + (ts - from) / (end - from) * (R - L));
  const Y = v => r1(B - (v - lo) / (hi - lo) * (B - T));
  const blockEnd = day => Math.min(addDays(day, win.block), end);
  const mid = day => r1((X(day) + X(blockEnd(day))) / 2);
  const gid = `htg${++gradN}`;
  let o = `<svg class="chart htchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${h(label)}">
    <defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:var(--s-glu);stop-opacity:.22"/><stop offset="1" style="stop-color:var(--s-glu);stop-opacity:0"/></linearGradient></defs>
    <rect x="${L}" y="${Y(Math.min(hi, tg.high))}" width="${R - L}" height="${r1(Y(Math.max(lo, tg.low)) - Y(Math.min(hi, tg.high)))}" rx="6" class="band"/>`;
  // 5 value ticks; a step that is not a whole number keeps its decimals (core/trends tickLabels)
  tickLabels(lo, hi).forEach(([v, lb], i) => {
    o += `<line x1="${L}" x2="${R}" y1="${Y(v)}" y2="${Y(v)}" class="grid${i ? ' faint' : ''}"/><text x="${L - 6}" y="${Y(v) + 4}" text-anchor="end" class="ax">${lb}</text>`;
  });
  o += `<text x="${L - 6}" y="${T - 12}" text-anchor="end" class="ax">mg/dL</text>`;
  // Days (or weeks) without readings are shaded: never read as a stable or zero value
  const nBlocks = Math.ceil((calendarDay(win.to) - calendarDay(from) + 1) / win.block);
  const have = new Set(pts.map(p => p.day));
  for (let b = 0; b < nBlocks; b++) {
    const day = addDays(from, b * win.block);
    if (have.has(day)) continue;
    const span = daily ? ldate(DF.SHORT_DAY, day) : dateRange(day, addDays(blockEnd(day), -1));
    o += `<rect x="${X(day)}" y="${T}" width="${r1(X(blockEnd(day)) - X(day))}" height="${B - T}" class="nodata"><title>${h(t('ht.no_read', { d: span }))}</title></rect>`;
  }
  // Date labels at day centres: every day at 7 days, every 5th at 30, every other week at 90; always the last one
  const last = nBlocks - 1, every = daily ? (nBlocks <= 7 ? 1 : 5) : 2;
  for (let b = last; b >= 0; b -= every) {
    const day = addDays(from, b * win.block), x = mid(day);
    const anchor = x - L < 24 ? 'start' : R - x < 24 ? 'end' : 'middle';
    o += `<text x="${anchor === 'start' ? L : anchor === 'end' ? R : x}" y="${H - 4}" text-anchor="${anchor}" class="ax">${h(ldate(DF.SHORT, day))}</text>`;
  }
  // Hit areas first (under the marks): one per day / week with a point; focus or hover shows its tooltip
  pts.forEach((p, i) => {
    const tip = pointTip(win, p);
    o += `<g class="pt" data-i="${i}" data-k="pt-${i}" tabindex="0" role="button" aria-pressed="${sel === i}" data-tip="${h(tip)}" aria-label="${h(tip.replace(/\n/g, ' · '))}"><rect x="${X(p.day)}" y="${T}" width="${r1(Math.max(1, X(blockEnd(p.day)) - X(p.day)))}" height="${B - T}" class="hit"/></g>`;
  });
  // Every reading (7 / 30 days): CGM a small dot, Manual a square, as on the other glucose charts (native tooltips)
  if (dots.length) {
    const rad = dots.length > 200 ? 1.6 : dots.length > 80 ? 2.2 : 3;
    o += '<g class="rdots">';
    for (const r of [...dots].sort((a, b) => a.at - b.at)) { const x = X(r.at), y = Y(r.v);
      o += r.src === 'cgm' ? `<circle cx="${x}" cy="${y}" r="${rad}" class="dot"><title>${h(readingTip(r))}</title></circle>`
        : `<rect x="${r1(x - 3.5)}" y="${r1(y - 3.5)}" width="7" height="7" class="mdot"><title>${h(readingTip(r))}</title></rect>`; }
    o += '</g>';
  }
  // The average line: one segment per run of consecutive days (weeks) with readings, so a gap is never bridged
  o += '<g class="mk">';
  const segs = []; let cur = [];
  pts.forEach((p, i) => { if (i && calendarDay(p.day) - calendarDay(pts[i - 1].day) !== win.block) { segs.push(cur); cur = []; } cur.push(p); });
  if (cur.length) segs.push(cur);
  for (const sg of segs) {
    if (sg.length < 2) continue;
    const line = sg.map(p => `${mid(p.day)},${Y(p.value)}`).join(' ');
    o += `<path d="M${line.replace(/ /g, 'L')}L${mid(sg.at(-1).day)},${B}L${mid(sg[0].day)},${B}Z" fill="url(#${gid})"/><polyline points="${line}" class="htline"/>`;
  }
  pts.forEach(p => { o += `<circle cx="${mid(p.day)}" cy="${Y(p.value)}" r="4" class="htdot"/>`; });
  if (sel !== null && pts[sel]) {
    const x = mid(pts[sel].day);
    o += `<line x1="${x}" x2="${x}" y1="${T}" y2="${B}" class="htsel"/><circle cx="${x}" cy="${Y(pts[sel].value)}" r="6.5" class="htdot sel"/>`;
  }
  o += '</g>';
  // Events under the plot, on the same time axis (glucoseTimeChart's meanings): consultations as a dashed line with
  // its letter, missed doses as ×. At 90 days the missed doses are grouped per week (one × with the count)
  if (ev) {
    o += `<line x1="${L}" x2="${R}" y1="${EV + 10}" y2="${EV + 10}" class="grid faint"/>`;
    for (const c of marks) { const x = X(c.at);
      o += `<g class="cmark"><line x1="${x}" x2="${x}" y1="${T}" y2="${EV + 8}"/><text x="${r1(x + 3)}" y="${T + 9}">${h(t('ht.mark_c'))}</text><title>${h(consTip(c))}</title></g>`; }
    const cross = (x, tip, n = 1) => `<g class="ev-miss"><path d="M${r1(x - 4)} ${EV - 4}L${r1(x + 4)} ${EV + 4}M${r1(x + 4)} ${EV - 4}L${r1(x - 4)} ${EV + 4}"/>${n > 1 ? `<text x="${r1(x + 7)}" y="${EV + 4}" class="evn">${n}</text>` : ''}<rect x="${r1(x - 7)}" y="${EV - 7}" width="14" height="14" class="hit"/><title>${h(tip)}</title></g>`;
    if (daily) for (const d of missed) o += cross(X(d.at), missTip(d));
    else for (const g of groupByBlock(missed, from, win.block, win.to)) {
      const more = g.items.length - 6;
      const tip = [t('ht.miss_week', { d: dateRange(g.from, g.to), n: g.items.length }), ...g.items.slice(0, 6).map(missTip), ...(more > 0 ? [t('ht.miss_more', { n: more })] : [])].join('\n');
      o += cross(mid(g.from), tip, g.items.length);
    }
  }
  return o + '</svg>';
}
// A point's tooltip: its day (or week), the daily (weekly) average, and the readings behind it by source
function pointTip(win, p) {
  const when = win.block > 1 ? dateRange(p.day, Math.min(addDays(p.day, win.block - 1), win.to)) : ldate(DF.SHORT_DAY, p.day);
  return [when, t(win.block > 1 ? 'ht.tip_wavg' : 'ht.tip_avg', { v: fmt(p.value) }), t('ht.tip_src', { n: p.n, m: p.manual, c: p.cgm })].join('\n');
}
// The legend shows only what the chart draws
export function trendLegend(win, rs, tg, { missed = [], marks = [] } = {}) {
  const daily = win.block === 1, nBlocks = Math.ceil((calendarDay(win.to) - calendarDay(win.from) + 1) / win.block);
  const it = (cls, txt) => `<span><i class="lg ${cls}"></i>${txt}</span>`;
  return `<div class="legend">${it('s-glu', tt(daily ? 'ht.basis.avg' : 'ht.basis.weekly'))}${
    daily && rs.some(r => r.src === 'cgm') ? it('dotk', tt('src.cgm')) : ''}${daily && rs.some(r => r.src !== 'cgm') ? it('sqk', tt('src.manual')) : ''}${
    it('bandk', `${tt('glu.target')} ${ltr(tg.low + '–' + tg.high + ' mg/dL')}`)}${win.points.length < nBlocks ? it('nodk', tt('ov.tr.lg_none')) : ''}${
    missed.length ? `<span><i class="lg xk">×</i>${tt('mon.lg_missed')}</span>` : ''}${marks.length ? it('ck', tt('mon.lg_cons')) : ''}</div>`;
}

// ===== C. Glucose curve: one local day, hours 0–24, 0–300 mg/dL =====
// A reading above 300 mg/dL (CURVE_MAX) is drawn on the top edge, like the Patient App, but with an upward triangle
// instead of a plain point, and its tooltip / label keep the real value. curveLegend explains the triangle
const hourTs = (day, hr) => { const d = new Date(day * 1000); d.setHours(hr, 0, 0, 0); return Math.floor(d / 1000); };
// width: drawing width in viewBox units; 480 fits the curve card beside the trend (as charts.js W2), wider in Expand
export function curveChart(rs, tg, { day, label = '', width = 480 } = {}) {
  const W = width, H = 232, L = 40, R = W - 20, T = 10, B = 206, w = R - L, YMAX = CURVE_MAX;
  const Y = v => r1(T + (B - T) * (1 - Math.max(0, Math.min(YMAX, v)) / YMAX));
  const X = hr => r1(L + w * Math.max(0, Math.min(24, hr)) / 24);
  const gid = `htg${++gradN}`;
  let o = `<svg class="chart htchart curve" viewBox="0 0 ${W} ${H}" role="img" aria-label="${h(label)}">
    <defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:var(--s-glu);stop-opacity:.27"/><stop offset="1" style="stop-color:var(--s-glu);stop-opacity:0"/></linearGradient></defs>
    <rect x="${L}" y="${Y(tg.high)}" width="${w}" height="${r1(Y(tg.low) - Y(tg.high))}" rx="6" class="band"/>`;
  for (const v of [0, 100, 200, 300]) o += `<line x1="${L}" x2="${R}" y1="${Y(v)}" y2="${Y(v)}" class="grid${v ? ' faint' : ''}"/><text x="${L - 6}" y="${Y(v) + 4}" text-anchor="end" class="ax">${v}</text>`;
  for (const hr of [0, 6, 12, 18, 24]) o += `<text x="${X(hr)}" y="${H - 4}" text-anchor="${hr === 0 ? 'start' : hr === 24 ? 'end' : 'middle'}" class="ax">${h(ldate(DF.HOUR, hourTs(day, hr)))}</text>`;
  if (!rs.length) return o + `<text x="${r1(L + w / 2)}" y="${Y(150)}" text-anchor="middle" class="htnone">${tt('ht.curve_none')}</text></svg>`;
  const pts = rs.map(r => [X(hourOfDay(r.at)), Y(r.v), r]).sort((a, b) => a[0] - b[0]);
  if (pts.length > 1) {
    const line = pts.map(([x, y]) => `${x},${y}`).join(' ');
    o += `<path d="M${line.replace(/ /g, 'L')}L${pts.at(-1)[0]},${B}L${pts[0][0]},${B}Z" fill="url(#${gid})"/><polyline points="${line}" class="htline"/>`;
  }
  const [lx, ly, lr] = pts.at(-1);
  if (lr.v <= YMAX) o += `<circle cx="${lx}" cy="${ly}" r="5" class="htdot"/>`;
  // every reading can be hovered or focused for its value and time; one above the scale is a triangle on the top edge
  for (const [x, y, r] of pts) {
    const off = r.v > YMAX, tip = off ? t('ht.off_tip', { v: r.v, max: YMAX, t: ldate(DF.TIME, r.at) }) : `${r.v} mg/dL · ${ldate(DF.TIME, r.at)}`;
    o += off ? `<path d="M${x} ${r1(T - 1)}L${r1(x + 6)} ${r1(T + 9)}L${r1(x - 6)} ${r1(T + 9)}Z" class="htoff" tabindex="0" data-tip="${h(tip)}" aria-label="${h(tip)}" data-v="${h(r.v)}"/>`
      : `<circle cx="${x}" cy="${y}" r="7" class="cpt" tabindex="0" data-tip="${h(tip)}" aria-label="${h(tip)}"/>`;
  }
  return o + '</svg>';
}
// The curve's legend: the readings, the target band, and the triangle only when the day has a reading above the scale
export function curveLegend(tg, rs = []) {
  return `<div class="legend"><span><i class="lg s-glu"></i>${tt('ht.curve_lg')}</span><span><i class="lg bandk"></i>${tt('glu.target')} ${ltr(tg.low + '–' + tg.high + ' mg/dL')}</span>${
    rs.some(r => r.v > CURVE_MAX) ? `<span><i class="lg offk"></i>${tt('ht.off_lg', { max: CURVE_MAX })}</span>` : ''}</div>`;
}

// ===== The view: period, A. overview, B. trends, C. curve =====
// s: { period, sel, day, data: { status: 'idle'|'loading'|'ok'|'error', readings, partial, oldest } }
export function healthTrendsView(p, s, t0 = nowTs()) {
  const tg = targets(p), days = s.period, d = s.data, ok = d.status === 'ok';
  const { from, to } = trendRange(t0, days), end = addDays(to, 1);
  // complete: every reading of the period is loaded (a partial answer covers from its oldest reading on)
  const complete = ok && (!d.partial || (d.oldest !== null && from > d.oldest));
  const rs = complete ? periodReadings(d.readings, { now: t0, days }) : [];
  const win = glucoseTrend(rs, { now: t0, days });
  const sel = s.sel !== null && s.sel < win.points.length ? s.sel : null, pt = sel === null ? null : win.points[sel];
  const missed = missedDoses(p, from, end, t0), marks = consultationMarks(p, from, end);

  const period = `<div class="gperiod" role="group" aria-labelledby="gp-l"><span id="gp-l" class="gp-l">${tt('ht.period')}</span>
    <div class="seg htper">${TREND_PERIODS.map(n => `<button type="button" data-act="period" data-v="${n}" data-k="p-${n}" class="${n === days ? 'on' : ''}" aria-pressed="${n === days}">${tt('ht.p.' + n)}</button>`).join('')}</div>
    <span class="gwin">${h(dateRange(from, to))}</span></div>`;

  let body;
  if (d.status === 'loading' || d.status === 'idle') body = place('loading', tt('ht.loading'));
  else if (d.status === 'error') body = place('error', tt('ht.error'), `<button type="button" class="btn sm ghost" data-act="retry" data-k="retry">${tt('ht.retry')}</button>`);
  else if (!complete) body = place('partial', tt('ht.partial', { n: d.readings.length }), `<small>${tt('ht.partial_hint')}</small>`);
  else if (!win.points.length) body = place('empty', tt('ht.none_period'));
  else body = glucoseTrendChart(win, rs, { tg, sel, missed, marks, height: s.chartH ?? null, label: t('ht.aria', { n: win.points.length }) });

  const trendCard = `<section class="gcard htrend" aria-labelledby="ht-h">
    <div class="gc-h"><h2 id="ht-h">${tt('ht.trends')} <small class="hint">${tt(win.block > 1 ? 'ht.basis.weekly' : 'ht.basis.avg')} · mg/dL</small></h2>
      ${pt ? `<p class="htwhen"><span>${tt('ht.selected')}: <b>${ltr(fmt(pt.value) + ' mg/dL')}</b> · ${h(pointTip(win, pt).split('\n')[0])}</span> <button type="button" class="lnk" data-act="unselect" data-k="unsel">${tt('ht.clear')}</button></p>` : ''}</div>
    <div class="htbody">${body}</div>
    ${complete && win.points.length ? trendLegend(win, rs, tg, { missed, marks }) : ''}</section>`;

  return period + overview(p, s, tg, t0, complete, rs) + `<div class="htgrid">${trendCard}${curveCard(p, s, tg, t0)}</div>`;
}
function place(kind, title, extra = '') {
  return `<div class="htplace ${kind}"${kind === 'loading' ? ' role="status"' : ''}><b>${title}</b>${extra}</div>`;
}

// A. Glucose overview of the period: the only place for Average / Highest / Lowest / Readings in range. Time in range
// from the sensor only when the sensor covered enough of the period (core/clinical cgmCoverage, the CGM consensus rule)
function overview(p, s, tg, t0, complete, rs) {
  const st = readingStats(rs, tg), none = !complete || !st.count;
  const at = v => rs.find(r => r.v === v)?.at;
  const mg = v => `${h(fmt(v))}${UNIT()}`;
  const cov = st.cgm ? cgmCoverage(rs, s.period, t0) : null, bd = cov?.ok ? tirBreakdown(rs, tg) : null;
  const tiles = [
    card('c-avg', 'activity', t('glu.card.avg'), none ? '—' : mg(st.average), none ? '' : tt('gmi.v', { v: gmi(st.average) })),
    card('c-avg', 'trend', t('ht.highest'), none ? '—' : mg(st.highest), none ? '' : h(ldate(DF.SHORT_TIME, at(st.highest)))),
    card('c-avg', 'drop', t('ht.lowest'), none ? '—' : mg(st.lowest), none ? '' : h(ldate(DF.SHORT_TIME, at(st.lowest)))),
    card('c-avg', 'report', t('ht.in_range'), none ? '—' : `${h(fmt(st.inRange))}<span>%</span>`,
      none ? '' : tt('ht.in_range_sub', { n: st.inN, t: st.count, r: `${tg.low}–${tg.high}` })),
    ...(bd && !none ? [card('c-avg', 'clock', t('ht.tir'), `${h(fmt(bd.pct.in))}<span>%</span>`, tt('ht.tir_sub', { d: cov.days, n: cov.of }))] : []),
  ].join('');
  const note = s.data.status !== 'ok' ? '' : !complete ? tt('ht.partial', { n: s.data.readings.length })
    : !st.count ? tt('ht.none_period') : tt('ht.count', { n: st.count, m: st.manual, c: st.cgm });
  return `<section class="gover" aria-labelledby="go-h"><h2 id="go-h" class="sub">${tt('ht.overview')}</h2>
    <div class="stats gtiles">${tiles}</div>${note ? `<p class="hint gcount">${note}</p>` : ''}</section>`;
}

// C. The curve card: the day row (previous / next day inside the loaded 3 months), the day's numbers and the curve
function curveCard(p, s, tg, t0) {
  const d = s.data, ok = d.status === 'ok', readings = ok ? d.readings : [];
  const { from, to } = trendRange(t0, TREND_DAYS_MAX);
  const day = curveDay(s, readings, t0);
  const complete = ok && (!d.partial || (d.oldest !== null && day > d.oldest));
  const rs = complete ? dayReadings(readings, day) : [], st = complete ? readingStats(rs, tg) : null;
  const label = day === to ? t('day.today') : ldate(DF.SHORT_DAY, day);
  const stat = (k, v, u = '') => `<div><span>${tt(k)}</span><b>${v === null ? '—' : `${ltr(v)}${u ? ` <small>${h(u)}</small>` : ''}`}</b></div>`;
  return `<section class="gcard htcurve" aria-labelledby="hc-h">
    <div class="gc-h"><h2 id="hc-h">${tt('ht.curve')}</h2>
      <button type="button" class="lnk" data-act="expand" data-k="expand"${complete ? '' : ' disabled'}>${tt('ht.expand')}</button></div>
    <div class="htday"><button type="button" class="btn sm ghost" data-act="day" data-v="-1" data-k="day-prev" aria-label="${tt('ht.prev_day')}"${day <= from ? ' disabled' : ''}>${chev(true)}</button>
      <b>${h(label)}</b>
      <button type="button" class="btn sm ghost" data-act="day" data-v="1" data-k="day-next" aria-label="${tt('ht.next_day')}"${day >= to ? ' disabled' : ''}>${chev()}</button></div>
    <div class="gkpi htkpi">${stat('ht.day_readings', st ? String(st.count) : null)}${stat('ht.day_in_range', st?.inRange == null ? null : fmt(st.inRange), '%')}${stat('ht.day_low', st?.lowest == null ? null : fmt(st.lowest), 'mg/dL')}</div>
    <div class="htbody">${d.status === 'error' ? place('error', tt('ht.error')) : !ok ? place('loading', tt('ht.loading'))
      : !complete ? place('partial', tt('ht.partial', { n: d.readings.length })) : curveChart(rs, tg, { day, label: t('ht.curve_aria', { d: label, n: rs.length }) })}</div>
    ${curveLegend(tg, rs)}
    <p class="hint htnote">${tt('ht.in_range_note')}</p></section>`;
}
// The day the curve shows: the chosen one (kept inside the loaded 3 months), otherwise the newest day with readings
export function curveDay(s, readings, t0 = nowTs()) {
  const { from, to } = trendRange(t0, TREND_DAYS_MAX);
  const day = s.day ?? latestDay(readings, from, to);
  return Math.min(to, Math.max(from, startOfDay(day)));
}
export const periodOfQuery = q => (TREND_PERIODS.includes(Number(q.get('hp'))) ? Number(q.get('hp')) : TREND_PERIODS[0]);

// ===== Mount: state, URL, loading and events (one container; its parts are redrawn in place) =====
// q: the tab's URL values (hp, cd). link(o): the URL with changed values. load(): getReadings for this patient.
// onPeriod(days): the period changed (the Glucose alerts follow it)
export function mountHealthTrends(el, { p, q, link, load, onPeriod = null, now = nowTs }) {
  if (!el) return null;
  const s = { period: periodOfQuery(q), sel: null, day: parseYmd(q.get('cd')), data: { status: 'idle' }, chartH: null };
  const save = () => history.replaceState(history.state, '', link({ hp: s.period === TREND_PERIODS[0] ? null : s.period, cd: s.day === null ? null : ymd(s.day) }));
  // keep: redraw with the chart height just measured (fitChart); any other redraw measures again
  const render = ({ keep = false } = {}) => {
    if (!keep) s.chartH = null;
    const k = el.contains(document.activeElement) ? document.activeElement.dataset?.k : null;
    el.innerHTML = healthTrendsView(p, s, now());
    wireTips(el);
    if (k) el.querySelector(`[data-k="${k}"]`)?.focus();
    if (!keep) fitChart();
  };
  // Wide screens (cards side by side, both stretched to the taller one): the trend chart takes the room left in its
  // card instead of leaving it blank, by drawing a taller plot (same width, same text size), at most 3:4 of its width.
  // Measured once per redraw; stacked (narrow) cards and a hidden tab keep the usual height
  const fitChart = () => {
    if (!globalThis.matchMedia?.('(min-width:1100px)').matches) return;
    const body = el.querySelector('.htrend .htbody'), svg = body?.querySelector('svg.htchart');
    const w = svg?.getBoundingClientRect().width, vb = svg?.viewBox?.baseVal;
    if (!w || !vb?.width) return;
    const want = Math.min(Math.round(vb.width * 0.75), Math.floor(body.clientHeight * vb.width / w));
    if (want > vb.height + 2) { s.chartH = want; render({ keep: true }); }
  };
  let resizeT = null;
  listen(globalThis, 'resize', () => { clearTimeout(resizeT); resizeT = setTimeout(() => { if (el.isConnected) render(); }, 150); });
  let started = false;
  const fetchReadings = async () => {
    started = true; s.data = { status: 'loading' }; render();
    try { s.data = { status: 'ok', ...(await load()) }; } catch (e) { s.data = { status: 'error' }; }
    render();
  };
  const select = i => {
    s.sel = s.sel === i ? null : i;
    // a day of the trend also opens that day in the curve (never the other way round)
    if (s.sel !== null && s.period < 90) {
      const w = glucoseTrend(s.data.readings ?? [], { now: now(), days: s.period });
      if (w.points[s.sel]) s.day = w.points[s.sel].day;
    }
    save(); render();
  };
  el.addEventListener('click', e => {
    const pt = e.target.closest('.htchart .pt');
    if (pt) return select(Number(pt.dataset.i));
    const b = e.target.closest('[data-act]'); if (!b || b.disabled) return;
    const a = b.dataset.act, v = b.dataset.v;
    if (a === 'period') { if (Number(v) === s.period) return; s.period = Number(v); s.sel = null; save(); render(); onPeriod?.(s.period); return; }
    if (a === 'unselect') s.sel = null;
    else if (a === 'day') s.day = addDays(curveDay(s, s.data.readings ?? [], now()), Number(v));
    else if (a === 'retry') return fetchReadings();
    else if (a === 'expand') return expand();
    else return;
    save(); render();
  });
  el.addEventListener('keydown', e => {
    const pt = e.target.closest('.htchart .pt');
    if (pt && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); select(Number(pt.dataset.i)); }
  });
  // Expand: the same day's curve drawn wider in a dialog
  const expand = () => {
    const t0 = now(), day = curveDay(s, s.data.readings ?? [], t0), tg = targets(p), rs = dayReadings(s.data.readings ?? [], day);
    const label = day === trendRange(t0, 1).to ? t('day.today') : ldate(DF.SHORT_DAY, day);
    let dlg = el.ownerDocument.getElementById('htdlg');
    if (!dlg) { dlg = el.ownerDocument.createElement('dialog'); dlg.id = 'htdlg'; dlg.className = 'htdlg'; dlg.setAttribute('aria-labelledby', 'htdlg-h'); el.ownerDocument.body.append(dlg); }
    dlg.innerHTML = `<div class="lc-in"><h2 id="htdlg-h">${tt('ht.curve')} · ${h(label)}</h2>${curveChart(rs, tg, { day, width: 1000, label: t('ht.curve_aria', { d: label, n: rs.length }) })}
      ${curveLegend(tg, rs)}</div>
      <div class="lc-act"><button type="button" class="btn ghost" data-close>${tt('ht.close')}</button></div>`;
    const close = () => { if (dlg.close) dlg.close(); else dlg.removeAttribute('open'); el.querySelector('[data-k="expand"]')?.focus(); };
    dlg.querySelector('[data-close]').onclick = close;
    dlg.onclick = e => { if (e.target === dlg) close(); };   // the dimmed backdrop
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute('open', '');
    wireTips(dlg);
  };
  render();
  // Load when the tab is first shown, so opening the file on another tab costs no extra reads
  const tab = el.closest('[hidden]') ?? el.closest('.tab');
  if (!tab?.hidden || typeof MutationObserver === 'undefined') fetchReadings();
  else {
    const mo = new MutationObserver(() => { if (!tab.hidden && !started) { mo.disconnect(); fetchReadings(); } });
    mo.observe(tab, { attributes: true, attributeFilter: ['hidden'] });
  }
  return { state: s, render, reload: fetchReadings };
}
