// Patient file: Overview, Glucose Monitoring, Nutrition, Medications, Consultations, Reports.
// Reviewing a glucose alert (?alert=<id>) happens here, after looking at the patient's data.
// Treatment can only be changed by documenting a consultation (consultation.html).
// Messages and medical instructions are on the Chat page; the Overview tab is drawn by ui/overview.js.
import { mount } from '../ui/layout.js';
import { t, tt, ldate, DF, chev } from '../core/i18n.js';
import { $, h, ic, params, qint, url } from '../core/dom.js';
import { now } from '../core/time.js';
import { getPatients, getNotifications, isAcked, ackNotification, syncPrescriptions, getReadings, prefetchReadings, getWeights } from '../data/api.js';
import { liveWeights } from '../ui/weight-card.js';
import { go } from '../ui/nav.js';
import { takeFlash, local } from '../core/storage.js';
import { statusPill, patientMeta, alertTitle, reportTitle, avatar, lower, empty, auto, backLink, emptyState, errorState } from '../ui/components.js';
import { wireTips } from '../ui/charts.js';
import { monitoringView, nutritionView } from '../ui/patient-dashboards.js';
import { mountHealthTrends } from '../ui/health-trends.js';
import { overviewView } from '../ui/overview.js';
import { TREND_DAYS_MAX, trendRange } from '../core/trends.js';
import { activeMedsTable, consultationCard, wireTabLinks, alertBasis, statusWhy } from '../ui/clinical-ui.js';
import { healthReportsFrame, mountHealthReports } from '../ui/health-reports.js';
import { onLeave } from '../ui/scope.js';

// Opened on Glucose Monitoring (#t-glu, or its old names): its readings are requested now, in parallel with the page data,
// instead of after it. Same request and checks as later; on another tab they still load when that tab is first shown
const id = qint('id'), gluFrom = trendRange(now(), TREND_DAYS_MAX).from;
const readingsEarly = ['#t-glu', '#t-rd', '#t-al'].includes(location.hash) ? prefetchReadings(id, gluFrom) : null;
// The patient data (the backend, with this tab's Firebase sign-in). If it cannot be loaded (server or sign-in service
// unreachable), the patient file says so with Retry, instead of failing the whole page; the sign-in and the doctor-patient
// checks are unchanged (not signed in still goes to the login page)
let all = null;
try { all = await getPatients(); } catch (e) { all = null; }
const p = all?.[id];
if (!all) {
  await mount({ page: 'patients', title: t('file.sub'), heading: t('file.sub'), sub: '' },
    `<div class="pagebar">${backLink('patients.html', 'pats.back')}</div>${errorState('file.load_fail', 'pf-retry')}`);
  $('#pf-retry').onclick = () => location.reload();
} else if (!p) {
  await mount({ page: 'patients', title: t('common.not_found'), heading: t('file.sub'), sub: '' },
    `<div class="pagebar">${backLink('patients.html', 'pats.back')}</div>${emptyState('users', 'file.not_found', 'file.not_found_sub')}`);
} else {
  const t0 = now(), q = params();
  const aid = q.get('alert'), alert = aid ? p.alerts.find(a => a.id === aid) : null;
  const back = url('notifications.html', { p: qint('p') });
  const done = alert ? isAcked(id, alert.id) : null;
  const notifs = (await getNotifications()).filter(n => n.pid === id);
  const TABS = { 't-ov': 'tab.ov', 't-glu': 'tab.glu', 't-nut': 'tab.nut', 't-med': 'tab.med', 't-con': 'tab.con', 't-rp': 'tab.rp' };
  // Overview (ui/overview.js): notifications, open requests, the four 14-day tiles, the compact trend beside Treatment &
  // follow-up, and the diabetes type, protocol and targets
  const ov = overviewView(p, { id, notifs, t0 });

  // The complete Glucose Monitoring and Nutrition dashboards (ui/patient-dashboards.js, also used by the standalone
  // routes), always for THIS patient (the id in the URL). Each tab keeps its own filters in the URL under its own
  // names, so changing one never resets the other, and every link keeps ?id= and returns to the same tab:
  //   Monitoring: hp (reporting period: overview, trends and alerts), cd (glucose curve day)
  //   Nutrition: nr / nf / nt (period)
  const NS = { glu: { r: 'mr', from: 'mf', to: 'mt', src: 'src', hp: 'hp', cd: 'cd' }, nut: { r: 'nr', from: 'nf', to: 'nt' } };
  const own = ns => new URLSearchParams(Object.entries(NS[ns]).filter(([, v]) => q.get(v) !== null).map(([k, v]) => [k, q.get(v)]));
  // The values are read from the address as it is now (not as the page opened): the Glucose Monitoring controls update
  // it in place (history.replaceState), so a later link never undoes a choice made since the page opened
  const tabLink = (ns, tab) => o => {
    const cur = new URLSearchParams(location.search);
    const keep = Object.fromEntries(Object.values(NS).flatMap(n => Object.values(n)).map(v => [v, cur.get(v)]));
    for (const [k, v] of Object.entries(o)) keep[NS[ns][k] ?? k] = v;
    return url('patient.html', { id, ...keep }, tab);
  };
  const glu = monitoringView(p, { q: own('glu'), link: tabLink('glu', 't-glu'),
    alerts: { href: a => url('patient.html', { id, alert: a.id }, 't-glu'), ackedAt: a => isAcked(id, a.id) }, presets: false, file: true,
    // Period, overview, trends and curve: this patient's readings of the last 3 months, loaded when the tab is first
    // shown; a new period also redraws the alerts (onPeriod)
    trends: (el, onPeriod) => mountHealthTrends(el, { p, q: own('glu'), link: tabLink('glu', 't-glu'), onPeriod,
      load: () => getReadings(id, gluFrom, readingsEarly) }) });
  const nut = nutritionView([p], { q: own('nut'), link: tabLink('nut', 't-nut'), presets: false, file: true });
  const flash = takeFlash();
  // An unsaved consultation draft for this patient in this browser (consultation.js), shown above the saved records
  const draft = local.get(`dms-cdraft-${id}`, null)?.v ? local.get(`dms-cdraft-${id}`, null) : null;


  // Topbar heading: "Patient file" (like "Statistics", "My Patients"), no subtitle; the name, age, sex and type are
  // only in the header card below. The browser tab title stays the patient's name
  await mount({ page: 'patients', title: p.name, heading: t('file.sub'), sub: '' }, `
  <div class="pagebar">${backLink('patients.html', 'pats.back')}</div>
  <div class="card c-info head">
    ${avatar(p.name, 'avatar big')}
    <div class="hmain"><b class="nm" dir="auto">${h(p.name)}</b><small>${h(patientMeta(p))}</small>
      ${p.cg || p.linkedAt ? `<small>${[p.cg ? tt('file.caregiver', { v: p.cg }) : '', p.linkedAt ? tt('file.linked', { d: ldate(DF.DATE, p.linkedAt) }) : ''].filter(Boolean).join(' · ')}</small>` : ''}
      <div class="hstat">${statusPill(p.status)}${statusWhy(p)}</div></div>
    <div class="hact"><a class="btn outline" href="chat.html?p=${id}">${ic('chat')}<span>${tt('pf.message')}</span></a>
      <a class="btn outline" href="statistics.html?p=${id}">${ic('trend')}<span>${tt('pf.view_stats')}</span></a></div>
  </div>
  ${flash ? `<p class="okmsg">${tt(flash)}</p>` : ''}
  ${p.awaiting ? `<div class="await-banner">${ic('calendar')}<div><b>${tt('home2.await_sub')}</b><p>${tt('cons.awaiting_short')}</p></div>
    <a class="btn sm" href="consultation.html?id=${id}">${ic('steth')} ${tt('cons.new_initial')}</a></div>` : ''}
  ${alert ? `<div class="row review ${alert.st}">
    <div class="who"><div class="ico">${ic('alert')}</div><div><b>${tt('file.reviewing', { t: alertTitle(alert) })}</b><small>${h(ldate(DF.DATE_TIME, alert.at))}</small></div></div>
    <div class="act">${backLink(back, 'file.back_alerts')}
      ${done ? `<small>${tt('file.reviewed', { d: ldate(DF.DATE_TIME, done) })}</small>` : `<button class="btn sm" id="ack">${tt('file.mark')}</button>`}</div>
    ${alertBasis(p, alert, true)}
  </div>` : ''}
  <div class="tabs" role="tablist">
    ${Object.entries(TABS).map(([k, v]) => `<button data-tab="${k}" class="${k === 't-ov' ? 'on' : ''}">${tt(v)}</button>`).join('')}
  </div>

  <section class="tab" id="t-ov">
    ${ov.html}
  </section>

  <section class="tab" id="t-glu" hidden>
    ${glu.html}
  </section>

  <section class="tab" id="t-nut" hidden>
    ${nut.html}
  </section>

  <!-- Medications: the active prescriptions only. Treatment still changes only through a documented consultation
       (consultation.html); the Patient App payload (syncPayload) is sent by the backend routes (api.js syncPrescriptions) -->
  <section class="tab" id="t-med" hidden>
    <div class="bar"><h2>${tt('med.active')}</h2>${p.awaiting ? '' : `<a class="btn" href="consultation.html?id=${id}">${ic('steth')} ${tt('med.change_btn')}</a>`}</div>
    ${activeMedsTable(p)}
  </section>

  <section class="tab" id="t-con" hidden>
    <div class="bar"><h2>${tt('cons.history', { n: p.consultations.length })}</h2>${p.awaiting ? '' : `<a class="btn" href="consultation.html?id=${id}">${ic('steth')} ${tt('cons.new')}</a>`}</div>
    ${p.awaiting ? `<p class="txt">${tt('cons.none_yet')}</p>` : ''}
    <!-- newest first, all collapsed; laboratory results over time are on the patient's Statistics view -->
    <div class="clist">${draft ? `<a class="ccard cdraft" href="consultation.html?id=${id}"><span class="ck">${ic('note')}</span>
        <span class="cs-t"><b>${tt('cs.draft_title')}</b> <span class="pill rs-draft">${tt('cs.st.draft')}</span><small>${tt('cs.draft_note', { t: ldate(DF.DATE_TIME, draft.at) })}</small></span>
        <span class="lnk">${tt('cs.draft_open')}${chev()}</span></a>` : ''}${p.consultations.map((c, i) => [c, i]).sort((a, b) => (b[0].at - a[0].at) || (b[1] - a[1])).map(([c]) => consultationCard(c, p)).join('')}</div>
  </section>

  <section class="tab list" id="t-rp" hidden>
    ${healthReportsFrame()}
    ${p.reports.map(r => `<a class="row pl ok" href="reports.html?p=${id}&amp;r=${r.id}" data-s="${h(lower(reportTitle(r)))}"><div class="who"><div class="ico">${ic('report')}</div><div><b>${h(reportTitle(r))}</b><small>${h(ldate(DF.DATE, r.at))}</small></div></div><span></span><span></span><span>${tt('common.chev')}</span></a>`).join('') || empty('file.no_reports')}
  </section>`);

  const ack = $('#ack');
  if (ack) ack.onclick = async () => { await ackNotification(id, alert.id); go(back); };
  // API mode: send the treatment to the Patient App again (the button is only drawn then, see clinical-ui.js)
  const resync = $('#resync');
  if (resync) resync.onclick = async () => {
    const msg = $('#resync-msg'); resync.disabled = true; msg.textContent = '';
    try { await syncPrescriptions(id); msg.textContent = t('med.sync_ok'); } catch { msg.textContent = t('med.sync_fail'); }
    resync.disabled = false;
  };
  // each dashboard wires only its own controls (date form, meal log), once at load; switching tabs only shows / hides
  ov.wire($('#t-ov')); glu.wire($('#t-glu')); nut.wire($('#t-nut'));
  // Weight: refreshed from the backend while the file is open (new weigh-ins from the Patient App appear by themselves)
  onLeave(liveWeights($('#t-ov'), { load: () => getWeights(id), onWeights: () => wireTips($('#t-ov')) }));
  // Health reports (PDF) from the backend; the Reports tab shows how many are new
  const rpTab = $('.tabs [data-tab="t-rp"]');
  mountHealthReports($('#t-rp'), { pid: id,
    onChange: n => { rpTab.innerHTML = tt('tab.rp') + (n ? ` <span class="pill b-new">${tt('hrp.new_n', { n })}</span>` : ''); } });
  wireTabLinks(); wireTips();
  // Awaiting banner: full text on Overview, a slim one-line strip (title + button) on the other tabs. Every tab
  // switch (click, hash, "go to" links) goes through a tab button click, so one listener keeps it in sync
  const banner = $('.await-banner');
  if (banner) {
    const slim = () => banner.classList.toggle('slim', $('#t-ov').hidden);
    $('.tabs').addEventListener('click', slim);
    slim();
  }
}
