// Reports (health_reports.php): the list of generated medical reports, and one report (?p=&r=) that can be
// printed or saved as PDF (one A4 page). The first report arrives 14 days after the patient's first glucose reading,
// then a weekly report every 7 days (see autoReports in core/clinical.js). Display only: every number comes from
// the same functions as before (glucoseStats, cgmCoverage, periodStatus, tirBreakdown, adherence).
import { mount } from '../ui/layout.js';
import { t, tt, ldate, DF, dateRange, ltr, iso, RTL, chev } from '../core/i18n.js';
import { $, h, ic, dash, signed, params, qint, url } from '../core/dom.js';
import { DAY, startOfDay } from '../core/time.js';
import { targets, glucoseStats, dailyAverages, tirBreakdown, cgmCoverage, periodStatus } from '../core/clinical.js';
import { matchedPairs } from '../core/analytics.js';
import { adherence } from '../core/medications.js';
import { tirDonut } from '../ui/patient-dashboards.js';
import { getPatients, getDoctor, reportSeen, markReportSeen } from '../data/api.js';
import { statusPill, statusSource, patientMeta, reportTitle, avatar, avgChart, medDose, lower, empty, UNIT, consKind } from '../ui/components.js';

const all = await getPatients(), pid = qint('p'), rid = params().get('r');
const rp = pid && all[pid] ? all[pid].reports.find(r => r.id === rid) : null;
// Opening a report means the doctor received it; recorded before drawing so the counter updates at once
if (rp) await markReportSeen(pid, rp.id);
const head = { page: 'reports', title: t('nav.reports'), heading: t('nav.reports'), sub: t('hr.sub') };

if (rp) {
  const p = all[pid], doc = getDoctor();
  // The period is exactly 7 (weekly) or 14 (first report) × 24 hours from the time of day of the first reading
  // (autoReports), so it touches one calendar date more: days = calendar dates touched (date label, one chart point
  // per date), win = the period's own 24-hour days (sensor coverage "x of N days", the same window as the period)
  const start = rp.from, end = rp.to, days = Math.round((startOfDay(end - 1) - startOfDay(start)) / DAY) + 1;
  const win = Math.round((end - start) / DAY);
  const period = dateRange(start, end - 1);
  // Everything in the report is calculated only from the patient's data recorded inside the report period
  const inP = x => x.at >= start && x.at < end;
  const rs = p.readings.filter(inP), s = glucoseStats(rs, targets(p));
  // Time in range only with enough sensor data (70% of the period's days), the same rule as everywhere else
  const cov = cgmCoverage(rs, win, end), tirOk = cov.ok && s.tir !== null;
  // Status of the report period (sensor data of the period, same goals); the patient's current status is shown apart
  const pst = cov.ok ? periodStatus(p, rs) : null;
  // Glucose change after meals: matched readings before and ~2 h after each meal, the same method as the
  // Nutrition tab (core/analytics matchMealRise); meals without both readings are counted, not estimated
  const m = p.meals.filter(inP), nm = m.length, pairs = matchedPairs([p], start, end);
  const withC = m.filter(x => Number.isFinite(x.carbs)), avgC = withC.length ? Math.round(withC.reduce((a, x) => a + x.carbs, 0) / withC.length) : null;
  const avgD = pairs.length ? Math.round(pairs.reduce((a, q) => a + q.rise, 0) / pairs.length) : null;
  const ad = adherence(p.doses, start, end), cons = p.consultations.filter(inP), tg = targets(p);
  // Treatment changes of one consultation, one line each: "drug: old → new dose" for a change (the section title
  // already says it is a change), "Started/Stopped: drug dose" otherwise (no reasons, notes or instructions)
  const ARR = `<span aria-hidden="true">${RTL ? '←' : '→'}</span>`;
  const txOf = c => p.regimen.versions.filter(v => v.cid === c.id).map(v => { const pv = p.regimen.versions.find(x => x.id === v.prev);
    if (v.act === 'change' && pv) return `<b>${h(iso(v.drug))}:</b> ${h(pv.unit === v.unit ? String(pv.dose) : medDose(pv))} ${ARR} ${h(medDose(v))}`;
    return `<b>${tt('medact.' + v.act)}:</b> ${h(iso(v.drug))} ${h(medDose(v))}`; });
  // Alerts of the period: counts by type, then at most ALERTS_SHOWN rows. Report order (this view only; the patient
  // file keeps alertOrder): low glucose first (critical hypoglycemia, then hypoglycemia), then high glucose; newest
  // first inside each group, so a hypoglycemia of the period is always among the rows shown
  const ALERTS_SHOWN = 5, sevOf = a => (a.st === 'crit' ? (a.v < tg.low ? 'crit_lo' : 'crit_hi') : a.st);
  const LOW_FIRST = { crit_lo: 0, low: 1 }, grp = a => LOW_FIRST[sevOf(a)] ?? 2;
  const al = p.alerts.filter(inP).sort((a, b) => (grp(a) - grp(b)) || (b.at - a.at));
  const byType = ['crit_hi', 'crit_lo', 'low', 'ctrl'].map(k => [k, al.filter(a => sevOf(a) === k).length]).filter(([, n]) => n);
  const sum = (label, val, sub = '') => `<span class="hs"><span class="hs-l">${label}</span> <b>${val}</b>${sub ? ` <small>${sub}</small>` : ''}</span>`;
  // Status: the report period's status; the current status only when it differs (with how it is determined)
  const showNow = p.status !== pst;

  await mount(head, `
  <div class="noprint bar hr-bar"><a class="lnk" href="reports.html">${chev(true)}${tt('hr.back')}</a>
    <button class="btn" id="print">${tt('hr.print')}</button></div>

  <article class="hrep">
  <div class="card c-info head hr-head">
    ${avatar(p.name, 'avatar big')}
    <div><b class="nm">${h(reportTitle(rp))}</b><small>${h(p.name)} · ${h(patientMeta(p))}</small><small>${tt('hr.period', { p: period, doc: doc.name })}</small></div>
    <span class="stblock"><small>${tt('hr.st_period')}</small>${pst ? statusPill(pst) : `<span class="pill b-none">${tt('home.no_cgm')}</span>`}
      ${showNow ? `<small>${tt('hr.st_now')}</small>${statusPill(p.status)}<small>${statusSource(p)}</small>` : ''}</span>
  </div>

  <p class="hr-strip">${sum(tt('hr2.avg'), s.avg === null ? '—' : s.avg + UNIT())}<span class="hs-sep" aria-hidden="true">·</span>${sum(tt('hr.adh'),
    ad.scheduled ? ltr(ad.pct + '%') : '—', ad.scheduled ? tt('hr2.adh_v', { a: ad.taken, b: ad.scheduled }) : tt('hr.no_adh'))}<span class="hs-sep" aria-hidden="true">·</span>${sum(tt('hr2.readings'), s.total)}</p>

  <div class="hr-grid">
    <section class="hr-card"><h2>${tt('chart.daily')}</h2>
      ${avgChart(dailyAverages(rs, days, end - 1), t('chart.daily'))}
      <small class="note">${tt('chart.band')}</small></section>
    <section class="hr-card"><h2>${tt('gm.tir')}</h2>
      ${tirOk ? `${tirDonut(tirBreakdown(rs, tg), tg, s.tir)}
      <small class="note">${tt('glu.coverage', { d: cov.days, n: win })}</small>` : `<p class="txt">${tt('hr.tir_insuf', { d: cov.days, n: win })}</p>`}</section>
  </div>

  ${cons.length ? `<section class="hr-sec"><h2>${tt('hr2.tx')}</h2>
    <ul class="hr-list hr-tx">${cons.map(c => { const tx = txOf(c);
      return `<li><p class="hr-txh"><b>${h(ldate(DF.DATE, c.at))} · ${h(consKind(c.kind))}</b>${c.followUp?.at ? `<small>${tt('hr2.fu', { d: ldate(DF.DATE, c.followUp.at) })}</small>` : ''}</p>
        <ul>${tx.length ? tx.map(x => `<li>${x}</li>`).join('') : `<li>${tt('hr2.no_tx')}</li>`}</ul></li>`; }).join('')}</ul></section>` : ''}

  <section class="hr-sec"><h2>${tt('hr.alerts')}</h2>
    ${al.length ? `<p class="hr-alsum">${byType.map(([k, n]) => `${tt('al.sev.' + k)} <b>${n}</b>`).join(' · ')}</p>
    <ul class="hr-list hr-al">${al.slice(0, ALERTS_SHOWN).map(a => `<li class="r-${a.st === 'crit' ? 'crit' : a.st}"><b>${tt('al.sev.' + sevOf(a))}</b> · ${ltr(`${a.v ?? '—'} ${t('unit.mgdl')}`)}${a.n > 1 ? ` · ${tt('ab.n', { n: a.n })}` : ''} · ${h(ldate(DF.DATE_TIME, a.at))}</li>`).join('')}</ul>
    ${al.length > ALERTS_SHOWN ? `<p class="hr-more">${tt('hr2.more', { n: al.length - ALERTS_SHOWN })}</p>` : ''}` : `<p class="txt">${tt('hr.no_alerts')}</p>`}</section>

  ${nm ? `<section class="hr-sec"><h2>${tt('hr.meals')}</h2>
    <p class="txt">${pairs.length ? t('hr.meals_sum2', { n: nm, c: dash(avgC), d: ltr(signed(avgD)), k: pairs.length }) : t('hr.meals_sum_insuf', { n: nm, c: dash(avgC) })}</p></section>` : ''}
  </article>`);

  // Print / save as PDF from the browser's print dialog (the sidebar and controls are hidden in print)
  $('#print').onclick = () => window.print();
} else {
  const items = Object.values(all).filter(p => !pid || pid === p.id)
    .flatMap(p => p.reports.map(r => ({ pid: p.id, rid: r.id, t: reportTitle(r), kind: r.kind, pt: p.name, ts: r.at, isNew: !reportSeen(p.id, r) })))
    .sort((a, b) => b.ts - a.ts);
  await mount(head, `
  <div class="bar"><h2>${tt('hr.count', { n: items.length })}</h2>
    <select id="pick" aria-label="${tt('common.select_patient')}">
      <option value="0">${tt('common.all_patients')}</option>
      ${Object.values(all).map(x => `<option value="${x.id}"${pid === x.id ? ' selected' : ''}>${h(x.name)}</option>`).join('')}
    </select></div>
  <div class="list">
    ${items.map(it => `<a class="row pl ok" href="${h(url('reports.html', { p: it.pid, r: it.rid }))}" data-s="${h(lower(it.t + ' ' + it.pt))}">
        <div class="who"><div class="ico">${ic('report')}</div><div><b>${h(it.t)}</b><small>${h(it.pt)}</small></div></div>
        <div class="val"><span>${h(ldate(DF.DATE, it.ts))}</span></div>
        <div class="stat"><span class="pill b-ok">${tt('rep.kind.' + it.kind)}</span>${it.isNew ? ` <span class="pill b-new">${tt('hr.new')}</span>` : ''}</div><span>${tt('common.chev')}</span></a>`).join('') || empty('hr.none')}
  </div>`);
  $('#pick').onchange = e => { location.href = url('reports.html', { p: Number(e.target.value) }); };
}
