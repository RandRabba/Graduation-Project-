// The complete Glucose Monitoring and Nutrition dashboards for one patient, shared by the patient file tabs
// (patient.html#t-glu / #t-nut) and the standalone routes (glucose.html / meals.html).
// Each view only renders and wires; every number comes from the same core functions as before (clinical.js,
// analytics.js). The caller decides where the dashboard lives through `q` (its period / filters, with the keys
// r, from, to, src, day) and `link(o)` (the URL for changed values), so two dashboards can sit on one page with
// independent filters.
import { t, tt, ldate, DF, ltr, chev, dateRange } from '../core/i18n.js';
import { h, signed } from '../core/dom.js';
import { DAY, now, today, addDays } from '../core/time.js';
import { targets, glucoseStats, stRange, IMPACT, ALERT_DAYS } from '../core/clinical.js';
import { nutritionImpact, findings, gmi, hourlyProfile, alertOrder } from '../core/analytics.js';
import { PROTOCOLS } from '../core/protocols.js';
import { readingLabel, card, readRange, rangeControls, wireRange, empty, UNIT, deletedNote } from './components.js';
import { glucoseTimeChart, glucoseLegend, wireTips, hbars, mealScatter, agpChart, agpLegend } from './charts.js';
import { mealLog, wireMealLog, alertBasis } from './clinical-ui.js';
import { trendRange } from '../core/trends.js';
import { periodOfQuery } from './health-trends.js';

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
// trends(el, onPeriod): patient file only, mounts the period, Glucose overview, Glucose trends and Glucose curve
// (ui/health-trends.js) into el; onPeriod(days) redraws the Glucose alerts for a new period
export function monitoringView(p, { q, link, extraCtl = '', alerts = null, presets = true, file = false, trends = null }) {
  if (file) return monitoringFile(p, { q, link, alerts, trends });
  const tg = targets(p), KEYS = ['24h', '7d', '14d', '30d'];
  const { rg, base } = periodOf(q, KEYS), { from, to } = rg;
  const src = ['cgm', 'manual'].includes(q.get('src')) ? q.get('src') : 'all';
  const url = o => link({ ...base, src, ...o });
  const period = p.readings.filter(r => r.at >= from && r.at < to);
  const ns = period.filter(r => r.src === 'cgm').length, nm = period.length - ns;
  const rs = src === 'all' ? period : period.filter(r => r.src === src);
  const st = glucoseStats(rs, tg);
  const seg = (items, cur, label) => `<div class="seg" role="group" aria-label="${label}">${items.map(([k, lb, c]) =>
    `<a href="${h(url(c))}" class="${k === cur ? 'on' : ''}"${k === cur ? ' aria-current="true"' : ''}>${lb}</a>`).join('')}</div>`;
  const al = alerts ? p.alerts.filter(a => a.at >= from && a.at < to).sort(alertOrder(alerts.ackedAt)) : [];

  const trendSec = `<section class="msec"><h2>${tt('mon.trend')}</h2>
    ${glucoseTimeChart({ rs, tg, from, to, label: t('mon.trend'), events: false })}
    ${glucoseLegend(tg, false)}</section>`;

  const html = `<div class="pdash mon${presets ? '' : ' nopre'}" data-dash="glu">
  <div class="bar"><h2>${t('glu.count', { name: h(p.name), n: `<span class="cnt">${rs.length}</span>` })}</h2>
    <div class="ctl">
      ${rangeControls(rg, url, presets ? KEYS : [])}
      ${seg([['all', tt('common.all'), period.length], ['cgm', tt('glu.sensor'), ns], ['manual', tt('glu.manual'), nm]].map(([k, lb, c]) => [k, `${lb} <em>${c}</em>`, { src: k }]), src, tt('glu.filter'))}
      ${extraCtl}
    </div></div>
  <p class="tgline">${tt('glu.target')} ${ltr(tg.low + '–' + tg.high + ' mg/dL')} · ${tt('prot.' + p.protocolId)}${PROTOCOLS[p.protocolId].reviewed ? '' : ` <span class="pill b-draft">${tt('prot.unreviewed')}</span>`}</p>

  <section class="stats">
    ${card('c-avg', 'drop', t('glu.card.avg'), st.avg === null ? '—' : st.avg + UNIT(), st.avg ? tt('gmi.v', { v: gmi(st.avg) }) : '')}
    ${card('c-info', 'report', t('glu.card.total'), rs.length, tt('mon.sm_sub', { s: ns, m: nm }))}
  </section>

  ${trendSec}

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

// Glucose alerts, compact: value, severity (hypoglycaemia is never shown as normal or above target), time, episode
// size, review. The first ALERTS_SHOWN rows are visible, the rest behind "Show all"
const ALERTS_SHOWN = 5;
const alertRow = (p, tg, alerts, file) => (a, i) => {
  const ak = alerts.ackedAt(a), s = a.st === 'crit' ? (a.v < tg.low ? 'crit_lo' : 'crit_hi') : a.st;
  const SEVCL = { crit_lo: 'b-crit', crit_hi: 'b-crit', low: 'b-low', ctrl: 'b-ctrl' };
  return `<div class="arow"${i >= ALERTS_SHOWN ? ' hidden data-more' : ''}>
      <bdi class="qty"><b class="v r-${a.st === 'crit' ? 'crit' : a.st}">${h(a.v)}</b> <span>${tt('unit.mgdl')}</span></bdi>
      <span class="pill ${SEVCL[s] ?? 'b-none'}">${tt('al.sev.' + s)}</span>
      <span class="when">${h(ldate(DF.DATE_TIME, a.at))}</span>
      <small>${a.n > 1 ? tt('ab.n', { n: a.n }) : h(deletedNote(a))}</small>
      <span class="act">${ak ? `<small>${tt('al.reviewed', { d: ldate(DF.DATE_TIME, ak) })}</small>` : `<a class="btn sm" href="${h(alerts.href(a))}">${tt('al.review')}</a>`}</span>
      ${alertBasis(p, a, false, file)}</div>`;
};
function wireAllAlerts(root, n) {
  const more = root.querySelector('[data-dash=glu] [data-allalerts]');
  if (more) more.onclick = () => { const open = more.getAttribute('aria-expanded') !== 'true';
    root.querySelectorAll('[data-dash=glu] .arow[data-more]').forEach(r => { r.hidden = !open; });
    more.setAttribute('aria-expanded', open); more.innerHTML = (open ? tt('mon.fewer_alerts') : tt('mon.all_alerts', { n })) + chev(); };
}

// ===== Glucose Monitoring, patient file layout (patient.html#t-glu) =====
// One reporting period (7 / 30 / 90 local calendar days up to today, the URL key hp, default 7) drives the overview,
// the trends and the alerts; the daily curve has its own day; Recent readings never depend on either.
//   Period, A. Glucose overview, B. Glucose trends (the one main chart), C. Daily glucose curve: ui/health-trends.js,
//      mounted into [data-htrends] by trends(el, onPeriod), which loads this patient's 3 months of readings itself
//   D. Glucose alerts of the period (collapsed; unreviewed first, then most severe, then newest), with its dates. The
//      dashboard derives alerts from the last ALERT_DAYS days of readings (data/api.js): a longer period says so
//   E. Recent readings (the last 24 hours, newest first, source chips, View all)
const RECENT_SHOWN = 10;
function monitoringFile(p, { q, alerts, trends = null }) {
  const tg = targets(p), to = now();
  // D. Glucose alerts of a period; the first ALERTS_SHOWN visible, the rest behind "Show all alerts"
  const alertsSec = days => {
    const { from, to: lastDay } = trendRange(now(), days), end = addDays(lastDay, 1);
    const al = alerts ? p.alerts.filter(a => a.at >= from && a.at < end).sort(alertOrder(alerts.ackedAt)) : [];
    return { n: al.length, html: alerts ? `<details class="msec adv galerts"><summary><h2>${tt('pf.glu_alerts')} <small class="hint">(${al.length}) · ${h(dateRange(from, lastDay))}</small></h2>${chev()}</summary>
    ${days > ALERT_DAYS ? `<p class="hint galnote">${tt('ht.alerts_note', { n: ALERT_DAYS })}</p>` : ''}
    ${al.length > ALERTS_SHOWN ? `<p class="gall"><button type="button" class="lnk" data-allalerts aria-expanded="false">${tt('mon.all_alerts', { n: al.length })}${chev()}</button></p>` : ''}
    <div class="alist">${al.map(alertRow(p, tg, alerts, true)).join('') || empty('file.no_alerts')}</div></details>` : '' };
  };
  const al = alertsSec(periodOfQuery(q));

  // E. Recent readings, now − 24 hours → now, newest first. Today / Yesterday / short date + time; the type
  // (FBS / PPBS) only on manual readings (sensor readings always carry the default "RBS"), its column only while a
  // shown row has one. Chips (only for a source that has readings) filter this table only
  // Sensor simulator readings (p.simulated, test data) are listed here with their own Simulator label and chip; they
  // are in no count, statistic, status or alert (they are not in p.readings)
  const since = to - DAY, inDay = r => r.at >= since && r.at <= to;
  const recent = [...p.readings.filter(inDay), ...(p.simulated ?? []).filter(inDay)].sort((a, b) => b.at - a.at);
  const n24 = { all: recent.length, cgm: recent.filter(r => r.src === 'cgm').length, manual: recent.filter(r => r.src === 'manual').length,
    simulator: recent.filter(r => r.src === 'simulator').length };
  const SRC = { cgm: ['sensor', 'glu.sensor'], manual: ['manual', 'glu.manual'], simulator: ['simulator', 'glu.simulator'] };
  const d0 = today(), when = ts => `${ts >= d0 ? t('day.today') : ts >= addDays(d0, -1) ? t('day.yesterday') : ldate(DF.SHORT, ts)} · ${ldate(DF.TIME, ts)}`;
  const chips = `<div class="seg gchips" role="group" aria-label="${tt('glu.filter')}">${[['all', 'common.all'], ['cgm', 'glu.sensor'], ['manual', 'glu.manual'], ['simulator', 'glu.simulator']].filter(([k]) => k === 'all' || n24[k])
    .map(([k, lb]) => `<button type="button" data-src="${k}" class="${k === 'all' ? 'on' : ''}" aria-pressed="${k === 'all'}">${tt(lb)} <em>${n24[k]}</em></button>`).join('')}</div>`;
  const last = p.readings.reduce((m, r) => (r.at <= to && (!m || r.at > m.at) ? r : m), null);
  const recentBody = recent.length ? `<div class="rwrap"><table class="tbl grecent"><thead><tr><th>${tt('gm.c.when')}</th><th>${tt('gm.c.glucose')}</th><th>${tt('gm.c.status')}</th><th>${tt('ab.c.src')}</th><th class="ty">${tt('mon.col.type')}</th></tr></thead><tbody>
      ${recent.map(r => { const ty = r.src === 'manual' ? (r.type ?? '') : '';
        return `<tr data-src="${r.src}"${ty ? ' data-ty' : ''}><td class="dt">${h(when(r.at))}</td><td class="gv"><b>${h(r.v)}</b></td><td><span class="pill b-${r.st}" title="${h(stRange(r.st, tg, r.v) + ' mg/dL')}">${h(readingLabel(r.st))}</span></td><td><span class="src s-${SRC[r.src][0]}">${tt(SRC[r.src][1])}</span></td><td class="ty">${h(ty)}</td></tr>`; }).join('')}
    </tbody></table></div>${n24.simulator ? `<p class="hint gsimnote">${tt('glu.sim_note')}</p>` : ''}`
    : `<p class="empty">${tt('gm.none_24h')}</p>${last ? `<p class="txt glast">${t('gm.last_reading', { v: ltr(last.v + ' mg/dL'), d: h(ldate(DF.DATE_TIME, last.at)) })}</p>` : ''}`;
  const recentSec = `<section class="gcard grec"><div class="gc-h"><h2>${tt('gm.recent')} <small class="hint">${tt('gm.last24')}</small></h2>
      ${recent.length ? `${chips}<button type="button" class="lnk gmore" aria-expanded="false" hidden></button>` : ''}</div>${recentBody}</section>`;

  const html = `<div class="pdash mon file" data-dash="glu">
  <div class="htmount" data-htrends></div>
  <div class="galwrap" data-galerts>${al.html}</div>
  ${recentSec}</div>`;

  const wire = root => {
    wireAllAlerts(root, al.n);
    // A–C; a new period redraws the alerts only (their open / closed state stays)
    if (trends) trends(root.querySelector('[data-htrends]'), days => {
      const box = root.querySelector('[data-galerts]'), open = box.querySelector('details')?.open;
      const v = alertsSec(days);
      box.innerHTML = v.html;
      if (open) box.querySelector('details')?.setAttribute('open', '');
      wireAllAlerts(root, v.n);
    });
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
  return { html, wire };
}

// ===== Nutrition =====
// scope: the patients included (one patient in the patient file; one or all on the standalone route).
// all: the patients by id, to name them in the meal log when several are shown.
// Nutrition is always shown per meal or snack: the effect of each meal (glucose before → 2 h after, its rise), the
// meals grouped by carbohydrate amount and by meal type, the scatter where each point is one named meal, and the meal
// log. No per-day totals or daily trend (nutrition is not shown apart from the meal it belongs to).
// details: false leaves out the per-meal scatter (with its observed patterns) and the meal log.
// presets: false shows only the From / To dates (patient file); the default period stays the last 14 days.
// Every post-meal rise here (cards, group charts, scatter, log) comes from the same matched readings
// (core/analytics matchMealRise); meals without them are counted as "insufficient data", never estimated.
// file: true (patient file only; meals.html never passes it): the heading with From / To, the 2 tiles, the scatter
// and the meal log. No meal-type / carb-group panels and no date line. Without meals in the period: one message only
export function nutritionView(scope, { q, link, all = null, extraCtl = '', details = true, presets = true, file = false }) {
  const KEYS = ['7d', '14d', '30d'];
  const { rg, base } = periodOf(q, KEYS), { from, to } = rg;
  const url = o => link({ ...base, ...o });
  const meals = scope.flatMap(p => p.meals.filter(m => m.at >= from && m.at < to).map(m => ({ ...m, pid: p.id }))).sort((a, b) => b.at - a.at);
  const ni = nutritionImpact(scope, from, to);
  const hasCarbs = m => Number.isFinite(m.carbs) && m.carbs >= 0;
  const withRise = ni.pairs.filter(x => hasCarbs(x.m)).map(x => ({ carbs: x.m.carbs, rise: x.rise, m: { ...x.m, before: x.pre.v, after: x.post.v } }));
  const fnd = scope.length === 1 ? findings(scope[0], from, to).filter(f => ['f.carb_bands', 'f.meal_type', 'f.post_meal_l2', 'f.carb_corr'].includes(f.k)) : [];
  // Group rows: matched meals of all meals in the group; unclassified groups only when they have meals
  const row = (label, g, sub) => ({ label, sub: sub(g), value: g.n ? g.rise : null, empty: g.total ? t('st2.insufficient') : t('nut.no_meals') });
  const bandRows = [...ni.bands.map(b => row(t('band.' + b.k), b, g => t('nut.matched_of', { n: g.n, t: g.total }))),
    ...(ni.noCarbs.total ? [row(t('nut.band_none'), ni.noCarbs, g => t('nut.matched_of', { n: g.n, t: g.total }))] : [])];
  const typeRows = [...ni.types.filter(x => x.total).map(x => row(t('mealtype.' + x.k), x, g => t('nut.matched_of', { n: g.n, t: g.total }) + (g.carbs === null ? '' : ' · ' + t('nut.avg_carbs', { c: g.carbs })))),
    ...(ni.otherType.total ? [row(t('nut.type_none'), ni.otherType, g => t('nut.matched_of', { n: g.n, t: g.total }))] : [])];
  const recon = ni.total ? `<p class="hint recon">${tt('nut.recon', { n: ni.matched, t: ni.total, u: ni.unmatched })}</p>` : '';

  if (file && !meals.length) return { html: `<div class="pdash nut nopre file" data-dash="nut">
  <div class="bar"><h2>${tt('nut.count', { n: 0 })}</h2>
    <div class="ctl">${rangeControls(rg, url, [])}${extraCtl}</div></div>
  ${empty('st2.p.no_meals')}</div>`, wire: root => wireRange(url, root), rg };

  const html = `<div class="pdash nut${presets ? '' : ' nopre'}${file ? ' file' : ''}" data-dash="nut">
  <div class="bar"><h2>${tt('nut.count', { n: meals.length })}</h2>
    <div class="ctl">${rangeControls(rg, url, presets ? KEYS : [])}${extraCtl}</div></div>
  ${file ? '' : `<p class="tgline">${tt('nut.range_note', { a: ldate(DF.DATE, from), b: ldate(DF.DATE, to - 1) })}</p>`}
  <section class="stats">
    ${card('c-avg', 'trend', t('meals.card.rise'), ni.rise === null ? '—' : ltr(signed(ni.rise)) + UNIT(), (ni.total && !ni.matched ? tt('st2.insufficient') + ' · ' : '') + tt('nut.matched_of', { n: ni.matched, t: ni.total }))}
    ${card('c-high', 'alert', t('meals.card.hi'), ni.matched ? ni.high : '—', tt('nut.card.hi_sub2', { n: ni.matched, v: IMPACT.high }))}
  </section>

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
