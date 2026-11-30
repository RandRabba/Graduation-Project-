// The complete Glucose Monitoring and Nutrition dashboards for one patient, shared by the patient file tabs
// (patient.html#t-glu / #t-nut) and the standalone routes (glucose.html / meals.html).
// Each view only renders and wires; every number comes from the same core functions as before (clinical.js,
// analytics.js). The caller decides where the dashboard lives through `q` (its period / filters, with the keys
// r, from, to, src, day) and `link(o)` (the URL for changed values), so two dashboards can sit on one page with
// independent filters.
import { t, tt, ldate, DF, ltr, chev } from '../core/i18n.js';
import { h, dash, signed, ic } from '../core/dom.js';
import { DAY, today, addDays } from '../core/time.js';
import { targets, glucoseStats, tirBreakdown, stRange, IMPACT, cgmCoverage } from '../core/clinical.js';
import { series, combineSeries, dailyPostMealRise, nutritionImpact, findings, gmi, hourlyProfile, alertOrder, reliableTir } from '../core/analytics.js';
import { PROTOCOLS } from '../core/protocols.js';
import { readingLabel, card, readRange, rangeControls, wireRange, empty, UNIT } from './components.js';
import { glucoseTimeChart, glucoseLegend, carbRisePanels, carbRiseLegend, carbRiseTable, wireTips, hbars, mealScatter, agpChart, agpLegend } from './charts.js';
import { tirSummary, mealLog, wireMealLog, alertBasis } from './clinical-ui.js';

// The query value of a period / filter with its own range keys, current values merged into every link
function periodOf(q, keys) {
  const rg = readRange(q, '14d', keys), custom = rg.key === 'custom';
  return { rg, base: { r: custom ? null : rg.key, from: custom ? rg.fromS : null, to: custom ? rg.toS : null } };
}

// ===== Glucose Monitoring =====
// Order: filters → 3 summary cards → one glucose trend (sensor line + manual markers only) → Time in Range
// → Glucose Alerts (compact) → Advanced Analysis (24-hour profile, collapsed) → Reading History (collapsed).
// p: the patient. extraCtl: page-only controls (the standalone patient selector).
// alerts: { href(a) → review URL, ackedAt(a) → review time or null } to list the patient's glucose alerts.
// presets: false shows only the From / To dates; the default period stays the last 14 days.
// file: true (patient file only; glucose.html never passes it) renders the patient-file layout (monitoringFile)
export function monitoringView(p, { q, link, extraCtl = '', alerts = null, presets = true, file = false }) {
  if (file) return monitoringFile(p, { q, link, alerts });
  const tg = targets(p), KEYS = ['24h', '7d', '14d', '30d'];
  const { rg, base } = periodOf(q, KEYS), { from, to } = rg, days = Math.max(1, Math.round((to - from) / DAY));
  const src = ['cgm', 'manual'].includes(q.get('src')) ? q.get('src') : 'all';
  const url = o => link({ ...base, src, ...o });
  const period = p.readings.filter(r => r.at >= from && r.at < to);
  const ns = period.filter(r => r.src === 'cgm').length, nm = period.length - ns;
  const rs = src === 'all' ? period : period.filter(r => r.src === src);
  const st = glucoseStats(rs, tg), cg = glucoseStats(period, tg), bd = tirBreakdown(period, tg);
  const covDays = new Set(period.filter(r => r.src === 'cgm').map(r => Math.floor((r.at - from) / DAY))).size, covPct = days > 1 ? Math.round(covDays / days * 100) : null;
  const seg = (items, cur, label) => `<div class="seg" role="group" aria-label="${label}">${items.map(([k, lb, c]) =>
    `<a href="${h(url(c))}" class="${k === cur ? 'on' : ''}"${k === cur ? ' aria-current="true"' : ''}>${lb}</a>`).join('')}</div>`;
  const al = alerts ? p.alerts.filter(a => a.at >= from && a.at < to).sort(alertOrder(alerts.ackedAt)) : [];

  const trendSec = `<section class="msec"><h2>${tt('mon.trend')}</h2>
    ${glucoseTimeChart({ rs, tg, from, to, label: t('mon.trend'), events: false })}
    ${glucoseLegend(tg, false)}</section>`;
  const tirSec = `<section class="msec"><h2>${tt('glu.tir_title')}</h2>
    ${tirSummary(bd, tg)}
    ${bd && covPct !== null ? `<small class="note">${tt('glu.coverage', { d: covDays, n: days })}</small>${covPct < 70 ? `<p class="warn tirwarn">${tt('glu.coverage_low')}</p>` : ''}` : ''}</section>`;

  const html = `<div class="pdash mon${presets ? '' : ' nopre'}" data-dash="glu">
  <div class="bar"><h2>${t('glu.count', { name: h(p.name), n: `<span class="cnt">${rs.length}</span>` })}</h2>
    <div class="ctl">
      ${rangeControls(rg, url, presets ? KEYS : [])}
      ${seg([['all', tt('common.all'), period.length], ['cgm', tt('glu.sensor'), ns], ['manual', tt('glu.manual'), nm]].map(([k, lb, c]) => [k, `${lb} <em>${c}</em>`, { src: k }]), src, tt('glu.filter'))}
      ${extraCtl}
    </div></div>
  <p class="tgline">${tt('glu.target')} ${ltr(tg.low + '–' + tg.high + ' mg/dL')} · ${tt('glu.goal')} ${ltr('> ' + tg.tir + '%')} · ${tt('prot.' + p.protocolId)}${PROTOCOLS[p.protocolId].reviewed ? '' : ` <span class="pill b-draft">${tt('prot.unreviewed')}</span>`}</p>

  <section class="stats three">
    ${card('c-avg', 'drop', t('glu.card.avg'), st.avg === null ? '—' : st.avg + UNIT(), st.avg ? tt('gmi.v', { v: gmi(st.avg) }) : '')}
    ${card('c-ok', 'clock', t('glu.card.tir'), covPct !== null && covPct < 70 ? '—' : dash(cg.tir, '%'),
      covPct !== null && covPct < 70 ? tt('home.no_cgm') : tt('glu.card.tir_sub', { g: tg.tir }))}
    ${card('c-info', 'report', t('glu.card.total'), rs.length, tt('mon.sm_sub', { s: ns, m: nm }))}
  </section>

  ${trendSec}

  ${tirSec}

  ${alerts ? `<section class="msec"><div class="bar"><h2>${tt('pf.glu_alerts')} <small class="hint">(${al.length})</small></h2>
      ${al.length > ALERTS_SHOWN ? `<button type="button" class="lnk" data-allalerts aria-expanded="false">${tt('mon.all_alerts', { n: al.length })}${chev()}</button>` : ''}</div>
    <div class="alist">${al.map(alertRow(p, tg, alerts, false)).join('') || empty('file.no_alerts')}</div></section>` : ''}

  <details class="msec adv"><summary><h2>${tt('mon.advanced')}</h2>${chev()}</summary>
    <h3 class="h3">${tt('chart.agp')}</h3>
    ${agpChart(hourlyProfile(period), tg, t('chart.agp'))}${agpLegend()}</details>

  <details class="msec adv"><summary><h2>${tt('glu.history')} <small class="hint">(${rs.length})</small></h2>${chev()}</summary>
    ${rs.length ? `<div class="tscroll"><table class="tbl sm"><thead><tr><th>${tt('ab.c.time')}</th><th>mg/dL</th><th>${tt('ab.c.src')}</th><th>${tt('mon.col.type')}</th><th>${tt('ab.c.class')}</th></tr></thead><tbody>
      ${rs.map(r => `<tr><td>${h(ldate(DF.DATE_TIME, r.at))}</td><td><b class="r-${r.st}">${h(r.v)}</b></td><td><span class="src s-${r.src === 'cgm' ? 'sensor' : 'manual'}">${tt(r.src === 'cgm' ? 'glu.sensor' : 'glu.manual')}</span></td><td>${h(r.type ?? '')}</td><td>${h(readingLabel(r.st))} ${ltr('(' + stRange(r.st, tg, r.v) + ')')}</td></tr>`).join('')}
    </tbody></table></div>` : empty('glu.none_period')}</details></div>`;
  // Wire THIS dashboard only (root = its container): custom dates, full alert list
  const wire = root => { wireRange(url, root); wireAllAlerts(root, al.length); };
  return { html, wire, rg, period };
}

// Glucose alerts, compact: value, severity (hypoglycaemia is never shown as normal or controlled), time, episode
// size, review. The first ALERTS_SHOWN rows are visible, the rest behind "Show all"
const ALERTS_SHOWN = 5;
const alertRow = (p, tg, alerts, file) => (a, i) => {
  const ak = alerts.ackedAt(a), s = a.st === 'crit' ? (a.v < tg.low ? 'crit_lo' : 'crit_hi') : a.st;
  const SEVCL = { crit_lo: 'b-crit', crit_hi: 'b-crit', low: 'b-low', ctrl: 'b-ctrl' };
  return `<div class="arow"${i >= ALERTS_SHOWN ? ' hidden data-more' : ''}>
      <bdi class="qty"><b class="v r-${a.st === 'crit' ? 'crit' : a.st}">${h(a.v)}</b> <span>${tt('unit.mgdl')}</span></bdi>
      <span class="pill ${SEVCL[s] ?? 'b-none'}">${tt('al.sev.' + s)}</span>
      <span class="when">${h(ldate(DF.DATE_TIME, a.at))}</span>
      <small>${a.n > 1 ? tt('ab.n', { n: a.n }) : ''}</small>
      <span class="act">${ak ? `<small>${tt('al.reviewed', { d: ldate(DF.DATE_TIME, ak) })}</small>` : `<a class="btn sm" href="${h(alerts.href(a))}">${tt('al.review')}</a>`}</span>
      ${alertBasis(p, a, false, file)}</div>`;
};
function wireAllAlerts(root, n) {
  const more = root.querySelector('[data-dash=glu] [data-allalerts]');
  if (more) more.onclick = () => { const open = more.getAttribute('aria-expanded') !== 'true';
    root.querySelectorAll('[data-dash=glu] .arow[data-more]').forEach(r => { r.hidden = !open; });
    more.setAttribute('aria-expanded', open); more.innerHTML = (open ? tt('mon.fewer_alerts') : tt('mon.all_alerts', { n })) + chev(); };
}

// ===== Time in range: donut + one row per range (patient file Glucose tab, health report) =====
// bd: tirBreakdown (sensor readings). Donut segments in the colours of the stacked bar; centre: the In range % to
// show in the middle, or null for "—". Rows: the values, goals and ✓ / ✗ of the Time in ranges list, Very high /
// Very low indented. Display only: every number comes from bd
export function tirDonut(bd, tg, centre) {
  const ROWS = [['in', tg.low + '–' + tg.high, 'gt', tg.tir], ['high', (tg.high + 1) + '–' + tg.vhigh, 'lt', tg.tar], ['vhigh', '> ' + tg.vhigh, 'lt', tg.tar2],
    ['low', tg.vlow + '–' + (tg.low - 1), 'lt', tg.tbr], ['vlow', '< ' + tg.vlow, 'lt', tg.tbr2]];
  let acc = 0;
  const arcs = ['in', 'high', 'vhigh', 'vlow', 'low'].filter(k => bd.pct[k] > 0).map(k => { const v = Math.round(bd.pct[k] * 10) / 10, o = acc; acc += v;
    return `<circle class="d-${k}" r="15.9155" cx="18" cy="18" pathLength="100" stroke-dasharray="${v} ${100 - v}" stroke-dashoffset="${-o}"><title>${h(t('glu.t.' + k) + ' ' + Math.round(bd.pct[k]) + '%')}</title></circle>`; }).join('');
  return `<div class="gtirb"><div class="donut"><svg viewBox="0 0 36 36" role="img" aria-label="${h(t('gm.tir') + ': ' + t('glu.t.in') + ' ' + (centre !== null ? centre + '%' : '—'))}"><circle class="d-bg" r="15.9155" cx="18" cy="18"/><g transform="rotate(-90 18 18)">${arcs}</g></svg>
        <div class="dc"><b>${centre !== null ? ltr(centre + '%') : '—'}</b><small>${tt('glu.t.in')}</small></div></div>
      <ul class="tirrows">${ROWS.map(([k, rng, op, goal]) => `<li class="tr-${k}${k === 'vhigh' || k === 'vlow' ? ' sub' : ''}"><i class="sw d-${k}"></i><span>${tt('glu.t.' + k)} <small>${ltr(rng)}</small></span><b class="${bd.met[k] ? 'met' : 'miss'}">${ltr(Math.round(bd.pct[k]) + '%')}</b><small class="gl">${tt('glu.goal_' + op, { v: goal })} ${bd.met[k] ? '✓' : '✗'}</small></li>`).join('')}</ul></div>`;
}

// ===== Glucose Monitoring, patient file layout (patient.html#t-glu) =====
// Row 1: Glucose trend (≈2/3: period select, average + GMI, trend chart, legend) | Time in range (≈1/3: donut +
// rows with their goals). Row 2: Recent readings (the last 24 hours, newest first, source chips, View all).
// Row 3: Glucose alerts, collapsed.
// The period select (24 hours / 7 / 14 / 30 days, default 14; the URL key r, never custom dates; an unknown value
// is 14 days) drives the trend, average, GMI, time in range, coverage and the alerts. The period is "now − N → now"
// (readRange, the same window as glucose.html's presets; at 24 hours the chart axis shows hours, timeTicks), the
// same window as the Overview tab and the Statistics page at 14 days, with the same functions (glucoseStats, gmi,
// tirBreakdown, reliableTir), so the numbers match. Recent readings never depend on the period: now − 24 hours → now.
const FILE_KEYS = ['24h', '7d', '14d', '30d'], RECENT_SHOWN = 10;
function monitoringFile(p, { q, link, alerts }) {
  const tg = targets(p);
  const rg = readRange(new URLSearchParams(FILE_KEYS.includes(q.get('r')) ? { r: q.get('r') } : {}), '14d', FILE_KEYS), { from, to } = rg;
  const days = Math.round((to - from) / DAY);
  const period = p.readings.filter(r => r.at >= from && r.at < to);
  const st = glucoseStats(period, tg), bd = tirBreakdown(period, tg), rel = reliableTir(p, from, to), cov = cgmCoverage(period, days, to);
  // Glucose alerts of the period in the usual order (alertOrder: unreviewed first, then most severe, then newest);
  // the first ALERTS_SHOWN visible, the rest behind "Show all alerts"
  const al = alerts ? p.alerts.filter(a => a.at >= from && a.at < to).sort(alertOrder(alerts.ackedAt)) : [];

  // Card A: Glucose trend
  const sel = `<select class="gper" aria-label="${tt('glu.range')}">${FILE_KEYS.map(k => `<option value="${k}"${k === rg.key ? ' selected' : ''}>${tt('st2.r.' + k)}</option>`).join('')}</select>`;
  const trend = `<section class="gcard gtrend"><div class="gc-h"><h2>${tt('mon.trend')}</h2>${sel}</div>
    <div class="gkpi"><div><span>${tt('glu.card.avg')}</span><b>${st.avg === null ? '—' : `${ltr(st.avg)} <small>${tt('unit.mgdl')}</small>`}</b></div>
      <div><span>${tt('gm.gmi')}</span><b>${st.avg === null ? '—' : ltr(gmi(st.avg) + '%')}</b></div></div>
    ${glucoseTimeChart({ rs: period, tg, from, to, label: t('mon.trend'), events: false })}
    ${glucoseLegend(tg, false)}</section>`;

  // Card B: Time in range (tirDonut below). The centre shows In range only when reliableTir accepts the period
  // (sensor data on ≥ 70% of the days)
  let tirBody;
  if (!bd) tirBody = `<p class="txt">${tt('glu.no_cgm')}</p>`;
  else tirBody = `${tirDonut(bd, tg, rel ? rel.tir : null)}
      <small class="note">${tt('glu.coverage', { d: cov.days, n: cov.of })}</small>${rel ? '' : `<p class="warn tirwarn">${tt('glu.coverage_low')}</p>`}`;
  const tir = `<section class="gcard gtir"><div class="gc-h"><h2>${tt('gm.tir')}</h2></div>${tirBody}</section>`;

  // Row 2: Recent readings, now − 24 hours → now, newest first. Today / Yesterday / short date + time; the type
  // (FBS / PPBS) only on manual readings (sensor readings always carry the default "RBS"), its column only while a
  // shown row has one. Chips (only for a source that has readings) filter this table only
  const since = to - DAY, recent = p.readings.filter(r => r.at >= since && r.at <= to).sort((a, b) => b.at - a.at);
  const n24 = { all: recent.length, cgm: recent.filter(r => r.src === 'cgm').length, manual: recent.filter(r => r.src === 'manual').length };
  const d0 = today(), when = ts => `${ts >= d0 ? t('day.today') : ts >= addDays(d0, -1) ? t('day.yesterday') : ldate(DF.SHORT, ts)} · ${ldate(DF.TIME, ts)}`;
  const chips = `<div class="seg gchips" role="group" aria-label="${tt('glu.filter')}">${[['all', 'common.all'], ['cgm', 'glu.sensor'], ['manual', 'glu.manual']].filter(([k]) => k === 'all' || n24[k])
    .map(([k, lb]) => `<button type="button" data-src="${k}" class="${k === 'all' ? 'on' : ''}" aria-pressed="${k === 'all'}">${tt(lb)} <em>${n24[k]}</em></button>`).join('')}</div>`;
  const last = p.readings.reduce((m, r) => (r.at <= to && (!m || r.at > m.at) ? r : m), null);
  const recentBody = recent.length ? `<div class="rwrap"><table class="tbl grecent"><thead><tr><th>${tt('gm.c.when')}</th><th>${tt('gm.c.glucose')}</th><th>${tt('gm.c.status')}</th><th>${tt('ab.c.src')}</th><th class="ty">${tt('mon.col.type')}</th></tr></thead><tbody>
      ${recent.map(r => { const ty = r.src === 'manual' ? (r.type ?? '') : '';
        return `<tr data-src="${r.src}"${ty ? ' data-ty' : ''}><td class="dt">${h(when(r.at))}</td><td class="gv"><b>${h(r.v)}</b></td><td><span class="pill b-${r.st}" title="${h(stRange(r.st, tg, r.v) + ' mg/dL')}">${h(readingLabel(r.st))}</span></td><td><span class="src s-${r.src === 'cgm' ? 'sensor' : 'manual'}">${tt(r.src === 'cgm' ? 'glu.sensor' : 'glu.manual')}</span></td><td class="ty">${h(ty)}</td></tr>`; }).join('')}
    </tbody></table></div>`
    : `<p class="empty">${tt('gm.none_24h')}</p>${last ? `<p class="txt glast">${t('gm.last_reading', { v: ltr(last.v + ' mg/dL'), d: h(ldate(DF.DATE_TIME, last.at)) })}</p>` : ''}`;
  const recentSec = `<section class="gcard grec"><div class="gc-h"><h2>${tt('gm.recent')} <small class="hint">${tt('gm.last24')}</small></h2>
      ${recent.length ? `${chips}<button type="button" class="lnk gmore" aria-expanded="false" hidden></button>` : ''}</div>${recentBody}</section>`;

  const html = `<div class="pdash mon file" data-dash="glu">
  <div class="grow1">${trend}${tir}</div>
  ${recentSec}
  ${alerts ? `<details class="msec adv galerts"><summary><h2>${tt('pf.glu_alerts')} <small class="hint">(${al.length})</small></h2>${chev()}</summary>
    ${al.length > ALERTS_SHOWN ? `<p class="gall"><button type="button" class="lnk" data-allalerts aria-expanded="false">${tt('mon.all_alerts', { n: al.length })}${chev()}</button></p>` : ''}
    <div class="alist">${al.map(alertRow(p, tg, alerts, true)).join('') || empty('file.no_alerts')}</div></details>` : ''}</div>`;

  const wire = root => {
    wireAllAlerts(root, al.length);
    // Period: re-render this tab in place (no reload, the scroll position stays) and keep the choice in the URL
    const per = root.querySelector('.gper');
    if (per) per.onchange = () => {
      const href = link({ r: per.value, from: null, to: null, src: null }), v = monitoringFile(p, { q: new URLSearchParams({ r: per.value }), link, alerts });
      root.innerHTML = v.html; v.wire(root); wireTips(root); history.replaceState(history.state, '', href);
      root.querySelector('.gper')?.focus();
    };
    // Recent readings: source chips + View all / Show less (the same table, scrollable when expanded)
    const tb = root.querySelector('.grecent'), more = root.querySelector('.gmore');
    if (!tb) return;
    let src = 'all', open = false;
    const apply = () => {
      const rows = [...tb.tBodies[0].rows], match = rows.filter(r => src === 'all' || r.dataset.src === src);
      rows.forEach(r => { r.hidden = true; });
      const shown = open ? match : match.slice(0, RECENT_SHOWN);
      shown.forEach(r => { r.hidden = false; });
      tb.classList.toggle('noty', !shown.some(r => r.hasAttribute('data-ty')));
      tb.parentElement.classList.toggle('open', open);
      more.hidden = match.length <= RECENT_SHOWN;
      more.setAttribute('aria-expanded', open);
      more.innerHTML = (open ? tt('gm.show_less') : tt('gm.view_all', { n: match.length })) + chev();
    };
    root.querySelectorAll('.gchips button').forEach(b => { b.onclick = () => {
      src = b.dataset.src; open = false;
      root.querySelectorAll('.gchips button').forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', x === b); });
      apply(); }; });
    more.onclick = () => { open = !open; apply(); if (!open) tb.parentElement.scrollTop = 0; };
    apply();
  };
  return { html, wire, rg, period };
}

// ===== Nutrition =====
// scope: the patients included (one patient in the patient file; one or all on the standalone route).
// all: the patients by id, to name them in the meal log when several are shown.
// details: false leaves out the per-meal scatter (with its observed patterns) and the meal log — the patient file's
// Nutrition tab shows the summary only; the meal records stay in the data (standalone route keeps them)
// presets: false shows only the From / To dates (patient file); the default period stays the last 14 days.
// Every post-meal rise here (cards, daily chart, group charts, scatter) comes from the same matched readings
// (core/analytics matchMealRise); meals without them are counted as "insufficient data", never estimated.
// file: true (patient file only; meals.html never passes it): only the heading with From / To, the 4 tiles and the
// daily chart (with its collapsed table). No meal-type / carb-group panels, no date line, no chart sub-line. The chart
// covers only the days from the first to the last day with meals (inner empty days kept), with capped bar width;
// "No data" in the legend only when a day is shaded. Without meals in the period: one message only
export function nutritionView(scope, { q, link, all = null, extraCtl = '', details = true, presets = true, file = false }) {
  const KEYS = ['7d', '14d', '30d'];
  const { rg, base } = periodOf(q, KEYS), { from, to } = rg, nd = Math.max(1, Math.round((to - from) / DAY));
  const url = o => link({ ...base, ...o });
  const meals = scope.flatMap(p => p.meals.filter(m => m.at >= from && m.at < to).map(m => ({ ...m, pid: p.id }))).sort((a, b) => b.at - a.at);
  const bs = scope.length ? combineSeries(scope.map(p => series(p, from, to))) : [];
  const riseDays = dailyPostMealRise(scope, bs), ni = nutritionImpact(scope, from, to);
  const hasCarbs = m => Number.isFinite(m.carbs) && m.carbs >= 0, perDay = (xs, k) => {
    const ok = xs.filter(m => Number.isFinite(m[k])), dn = new Set(ok.map(m => `${m.pid}-${Math.floor(m.at / DAY)}`)).size;
    return dn ? Math.round(ok.reduce((s, m) => s + m[k], 0) / dn) : null; };
  const avgCarbs = perDay(meals, 'carbs'), avgKcal = perDay(meals, 'kcal');
  const withRise = ni.pairs.filter(x => hasCarbs(x.m)).map(x => ({ carbs: x.m.carbs, rise: x.rise, m: { ...x.m, before: x.pre.v, after: x.post.v } }));
  const fnd = scope.length === 1 ? findings(scope[0], from, to).filter(f => ['f.carb_bands', 'f.meal_type', 'f.post_meal_l2', 'f.carb_corr'].includes(f.k)) : [];
  // Group rows: matched meals of all meals in the group; unclassified groups only when they have meals
  const row = (label, g, sub) => ({ label, sub: sub(g), value: g.n ? g.rise : null, empty: g.total ? t('st2.insufficient') : t('nut.no_meals') });
  const bandRows = [...ni.bands.map(b => row(t('band.' + b.k), b, g => t('nut.matched_of', { n: g.n, t: g.total }))),
    ...(ni.noCarbs.total ? [row(t('nut.band_none'), ni.noCarbs, g => t('nut.matched_of', { n: g.n, t: g.total }))] : [])];
  const typeRows = [...ni.types.filter(x => x.total).map(x => row(t('mealtype.' + x.k), x, g => t('nut.matched_of', { n: g.n, t: g.total }) + (g.carbs === null ? '' : ' · ' + t('nut.avg_carbs', { c: g.carbs })))),
    ...(ni.otherType.total ? [row(t('nut.type_none'), ni.otherType, g => t('nut.matched_of', { n: g.n, t: g.total }))] : [])];
  const recon = ni.total ? `<p class="hint recon">${tt('nut.recon', { n: ni.matched, t: ni.total, u: ni.unmatched })}</p>` : '';
  const method = t('nut.rp.method');

  // Patient file: trim leading / trailing days without meals (inner empty days stay, so the line never jumps a gap)
  let fd = riseDays;
  if (file) { const a = fd.findIndex(d => d.meals), b = fd.findLastIndex(d => d.meals); fd = a < 0 ? [] : fd.slice(a, b + 1); }
  const fileShaded = fd.some(d => d.carbs === null || d.rise === null);
  if (file && !meals.length) return { html: `<div class="pdash nut nopre file" data-dash="nut">
  <div class="bar"><h2>${tt('nut.count', { n: 0 })}</h2>
    <div class="ctl">${rangeControls(rg, url, [])}${extraCtl}</div></div>
  ${empty('st2.p.no_meals')}</div>`, wire: root => wireRange(url, root), rg };

  const html = `<div class="pdash nut${presets ? '' : ' nopre'}${file ? ' file' : ''}" data-dash="nut">
  <div class="bar"><h2>${tt('nut.count', { n: meals.length })}</h2>
    <div class="ctl">${rangeControls(rg, url, presets ? KEYS : [])}${extraCtl}</div></div>
  ${file ? '' : `<p class="tgline">${tt('nut.range_note', { a: ldate(DF.DATE, from), b: ldate(DF.DATE, to - 1) })}</p>`}
  <section class="stats">
    ${card('c-avg', 'meal', t('nut.card.carbs'), avgCarbs === null ? '—' : `${avgCarbs} <span>${tt('unit.g')}</span>`, tt('pf.per_day'))}
    ${card('c-info', 'activity', t('nut.card.kcal'), avgKcal === null ? '—' : `${avgKcal} <span>${tt('meals.kcal')}</span>`, tt('pf.per_day'))}
    ${card('c-ctrl', 'trend', t('meals.card.rise'), ni.rise === null ? '—' : ltr(signed(ni.rise)) + UNIT(), (ni.total && !ni.matched ? tt('st2.insufficient') + ' · ' : '') + tt('nut.matched_of', { n: ni.matched, t: ni.total }))}
    ${card('c-high', 'alert', t('meals.card.hi'), ni.matched ? ni.high : '—', tt('nut.card.hi_sub2', { n: ni.matched, v: IMPACT.high }))}
  </section>

  ${bs.length && nd > 1 ? `<section class="cwide">
    <h2 class="sub hinfo">${tt('nut.trends')}<button type="button" class="infotip" data-tip="${h(method)}" aria-label="${h(t('nut.rp.how') + ': ' + method)}">${ic('info')}</button></h2>
    ${file ? `${carbRisePanels(fd, t('nut.trends'), { maxBar: 56, dayLabels: true })}${carbRiseLegend(fileShaded)}${carbRiseTable(fd)}`
      : `<p class="hint">${tt('nut.rp.short')}</p>
    ${carbRisePanels(riseDays, t('nut.trends'))}${carbRiseLegend()}${carbRiseTable(riseDays)}`}</section>` : ''}

  ${file ? '' : `<div class="dgrid even">
    <section><h2 class="sub">${tt('nut.by_band')}</h2>${hbars(bandRows, { unit: ' mg/dL', signed: true, fit: true })}</section>
    <section><h2 class="sub">${tt('nut.by_type')}</h2>${hbars(typeRows, { unit: ' mg/dL', signed: true, fit: true })}</section>
  </div>
  ${recon}`}
  ${details ? `<h2 class="sub">${tt('nut.scatter')}</h2>
  ${mealScatter(withRise, t('nut.scatter'))}
  ${fnd.length ? `<ul class="findings">${fnd.map(f => `<li class="fi-${f.sev}">${h(t(f.k, { ...f.a, type: f.a.type ? t('mealtype.' + f.a.type) : '' }))}</li>`).join('')}</ul>` : ''}

  <h2 class="sub">${tt('nut.log')}</h2>
  ${mealLog(meals, { patients: scope.length > 1 ? all : null, limit: 15 })}` : ''}</div>`;
  const wire = root => { wireRange(url, root); wireTips(root); if (details) wireMealLog(); };
  return { html, wire, rg };
}
