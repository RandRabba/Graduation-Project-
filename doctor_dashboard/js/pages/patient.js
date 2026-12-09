// Patient file: Overview, Glucose Monitoring, Nutrition, Medications, Consultations, Reports.
// Reviewing a glucose alert (?alert=<id>) happens here, after looking at the patient's data.
// Treatment can only be changed by documenting a consultation (consultation.html).
// Messages and medical instructions are on the Chat page; open consultation requests are at the top of the Overview.
import { mount } from '../ui/layout.js';
import { t, tt, ldate, DF, chev } from '../core/i18n.js';
import { $, h, ic, params, qint, url } from '../core/dom.js';
import { DAY, now, today, addDays } from '../core/time.js';
import { targets, glucoseStats, dailyMinMax } from '../core/clinical.js';
import { episodes } from '../core/analytics.js';
import { LABS } from '../core/record.js';
import { getPatients, getNotifications, isAcked, ackNotification, syncPrescriptions, getReadings } from '../data/api.js';
import { go } from '../ui/nav.js';
import { takeFlash, local } from '../core/storage.js';
import { readingLabel, statusPill, patientMeta, alertTitle, reportTitle, avatar, card,
  notifText, notifLink, NICON, lower, empty, UNIT, auto } from '../ui/components.js';
import { wireTips, dailyTrendChart, dailyTrendLegend } from '../ui/charts.js';
import { monitoringView, nutritionView } from '../ui/patient-dashboards.js';
import { mountHealthTrends } from '../ui/health-trends.js';
import { TREND_DAYS_MAX, trendRange } from '../core/trends.js';
import { activeMedsTable, consultationCard, wireTabLinks, alertBasis, treatmentSummary, protocolSummary, statusWhy, a1cHistory } from '../ui/clinical-ui.js';

const all = await getPatients(), id = qint('id'), p = all[id];
if (!p) {
  await mount({ page: 'patients', title: t('common.not_found'), heading: t('common.not_found'), sub: '' }, empty('common.not_found'));
} else {
  const tg = targets(p), t0 = now(), q = params();
  const aid = q.get('alert'), alert = aid ? p.alerts.find(a => a.id === aid) : null;
  const back = url('notifications.html', { p: qint('p') });
  const done = alert ? isAcked(id, alert.id) : null;
  const notifs = (await getNotifications()).filter(n => n.pid === id);
  const TABS = { 't-ov': 'tab.ov', 't-glu': 'tab.glu', 't-nut': 'tab.nut', 't-med': 'tab.med', 't-con': 'tab.con', 't-rp': 'tab.rp' };
  // Overview numbers: the same 14-day window and the same functions as the Statistics page (from = now − 14 days,
  // to = now): average (glucoseStats), low episodes
  const f14 = t0 - 14 * DAY, rs14 = p.readings.filter(r => r.at >= f14 && r.at < t0);
  const s14 = glucoseStats(rs14, tg), ep14 = episodes(p, f14, t0);
  const last = p.readings[0];
  // Latest HbA1c from the recorded labs (any date), with the previous value; a lab without its own date uses the
  // date of its consultation (same reading of the record as the Statistics tile)
  const a1c = a1cHistory(p);   // ui/clinical-ui.js, also used by the consultation page snapshot
  const a1cWhen = x => (Number.isFinite(x.at) ? ldate(DF.DATE, x.at) : '—');
  // Treatment & follow-up card: beside the trend when the patient has active medication, else a slim strip under it
  const noMeds = !p.regimen.active.length;
  const txCard = `<section class="ovbox ovtx"><div class="bar sub"><h2>${tt('ov.tx_fu')}</h2><a class="lnk" href="#t-med" data-goto="t-med">${tt('ov.to_meds')}${chev()}</a></div>${treatmentSummary(p, t0)}</section>`;
  // Overview trend: daily average of the actual readings of each of the last 14 calendar days (today included)
  // plus the lowest / highest reading of each day (same days, core/clinical dailyMinMax)
  const mm14 = dailyMinMax(p.readings, 14);
  const trend14 = Array.from({ length: 14 }, (_, i) => { const day = addDays(today(), i - 13), end = addDays(day, 1);
    const vs = p.readings.filter(r => r.at >= day && r.at < end).map(r => r.v);
    return { day, n: vs.length, avg: vs.length ? Math.round(vs.reduce((a, v) => a + v, 0) / vs.length) : null,
      min: mm14[i][1]?.min ?? null, max: mm14[i][1]?.max ?? null }; });
  const openN = notifs.filter(n => !n.ack).sort((a, b) => b.at - a.at);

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
      load: () => getReadings(id, trendRange(now(), TREND_DAYS_MAX).from) }) });
  const nut = nutritionView([p], { q: own('nut'), link: tabLink('nut', 't-nut'), presets: false, file: true });
  const flash = takeFlash();
  // An unsaved consultation draft for this patient in this browser (consultation.js), shown above the saved records
  const draft = local.get(`dms-cdraft-${id}`, null)?.v ? local.get(`dms-cdraft-${id}`, null) : null;
  const tone = st => ({ ok: 'c-ok', ctrl: 'c-ctrl', crit: 'c-high', low: 'c-high' }[st] || 'c-info');

  // Consultation requests not handled yet (their notification is not reviewed), urgent first, then newest: shown at
  // the top of the Overview
  const openReq = p.requests.filter(r => !notifs.find(x => x.id === r.id)?.ack).sort((a, b) => (!!b.urgent - !!a.urgent) || (b.at - a.at));

  // Topbar heading: "Patient file" (like "Statistics", "My Patients"), no subtitle; the name, age, sex and type are
  // only in the header card below. The browser tab title stays the patient's name
  await mount({ page: 'patients', title: p.name, heading: t('file.sub'), sub: '' }, `
  <div class="card c-info head">
    ${avatar(p.name, 'avatar big')}
    <div class="hmain"><b class="nm" dir="auto">${h(p.name)}</b><small>${h(patientMeta(p))}</small>
      ${p.cg || p.linkedAt ? `<small>${[p.cg ? tt('file.caregiver', { v: p.cg }) : '', p.linkedAt ? tt('file.linked', { d: ldate(DF.DATE, p.linkedAt) }) : ''].filter(Boolean).join(' · ')}</small>` : ''}
      <div class="hstat">${statusPill(p.status)}${statusWhy(p)}</div></div>
    <div class="hact"><a class="btn ghost" href="chat.html?p=${id}">${ic('chat')} ${tt('pf.message')}</a>
      <a class="btn ghost" href="statistics.html?p=${id}">${ic('trend')} ${tt('pf.view_stats')}</a></div>
  </div>
  ${flash ? `<p class="okmsg">${tt(flash)}</p>` : ''}
  ${p.awaiting ? `<div class="await-banner">${ic('calendar')}<div><b>${tt('home2.await_sub')}</b><p>${tt('cons.awaiting_short')}</p></div>
    <a class="btn sm" href="consultation.html?id=${id}">${ic('steth')} ${tt('cons.new_initial')}</a></div>` : ''}
  ${alert ? `<div class="row review ${alert.st}">
    <div class="who"><div class="ico">${ic('alert')}</div><div><b>${tt('file.reviewing', { t: alertTitle(alert) })}</b><small>${h(ldate(DF.DATE_TIME, alert.at))}</small></div></div>
    <div class="act"><a class="lnk" href="${h(back)}">${chev(true)}${tt('file.back_alerts')}</a>
      ${done ? `<small>${tt('file.reviewed', { d: ldate(DF.DATE_TIME, done) })}</small>` : `<button class="btn sm" id="ack">${tt('file.mark')}</button>`}</div>
    ${alertBasis(p, alert, true)}
  </div>` : ''}
  <div class="tabs" role="tablist">
    ${Object.entries(TABS).map(([k, v]) => `<button data-tab="${k}" class="${k === 't-ov' ? 'on' : ''}">${tt(v)}</button>`).join('')}
  </div>

  <section class="tab" id="t-ov">
    ${openReq.length ? `<section class="ovreq" aria-labelledby="ov-req"><h2 class="sub" id="ov-req">${tt('com2.req_h')} <small class="hint">(${openReq.length})</small></h2>
      <div class="reqs">${openReq.map(r => `<article class="reqcard rq-${r.urgent ? 'urgent' : 'open'}"><div class="rq-h">${ic('calendar')}<b>${tt('n.request.' + r.kind)}</b>${r.urgent ? `<span class="pill b-ctrl">${tt('n.urgent')}</span>` : ''}</div>
        <small class="rq-at">${h(ldate(DF.DATE_TIME, r.at))}</small>${r.note ? `<p class="rq-note">${auto(r.note)}</p>` : ''}
        <a class="btn sm" href="consultation.html?id=${id}">${tt('com.req_doc')}</a></article>`).join('')}</div></section>` : ''}
    <!-- Tiles (responsive, no empty cells), all on the 14-day window of the Statistics page -->
    <div class="stats ovtiles">
      ${card(last ? tone(last.st) : 'c-info', 'drop', t('home.last'), last ? h(last.v) + UNIT() : '—', last ? `${h(readingLabel(last.st))} · ${h(ldate(DF.DATE_TIME, last.at))}` : tt('empty.readings'))}
      ${card('c-avg', 'activity', t('card.avg'), s14.avg === null ? '—' : s14.avg + UNIT(), s14.total ? tt('ov.avg_sub', { n: s14.total }) : tt('home.14d'))}
      ${card('c-avg', 'trend', t('st2.p.low_ep'), ep14.low.length, tt('st2.p.l2_lo', { n: ep14.low.filter(e => e.l2).length, v: tg.vlow }))}
      ${a1c.length ? card('c-avg', 'report', t('st4.a1c'), h(a1c[0].v) + h(LABS.hba1c), `<span class="sl nw">${h(a1cWhen(a1c[0]))}</span>${a1c.length > 1
        ? `<span class="sl">${t('ov.a1c_prev', { v: h(a1c[1].v + LABS.hba1c), d: `<span class="nw">${h(a1cWhen(a1c[1]))}</span>` })}</span>` : ''}`) : ''}
    </div>

    <!-- With active medication: trend ≈2/3 | Treatment & follow-up (stretched). Without: the trend full width (drawn
         1000 units wide on screens ≥1280px when the page opens, so ≈300px tall) and Treatment & follow-up as one slim
         strip of three columns under it. Below: diabetes type, protocol and targets. Stacked below 1280px -->
    <div class="ovtop${noMeds ? ' solo' : ''}">
      <section class="ovsec ovtrend"><h2 class="sub">${tt('ov.trend')}</h2>
        ${dailyTrendChart(trend14, tg, t('ov.trend'), noMeds && matchMedia('(min-width:1280px)').matches ? 1000 : 720)}${dailyTrendLegend(tg, trend14)}</section>
      ${noMeds ? '' : txCard}
    </div>
    ${noMeds ? txCard.replace('class="ovbox ovtx"', 'class="ovbox ovtx ovstrip"') : ''}
    <div class="ovgrid">
      <section class="ovbox"><h2 class="sub">${tt('pf.targets')}</h2>${protocolSummary(p, id)}</section>
    </div>

    ${openN.length ? `<div class="bar sub"><h2>${tt('pf.open_notif')} <small class="hint">(${openN.length})</small></h2>
      <a class="lnk" href="${h(url('notifications.html', { p: id }))}">${tt('ov.all_notif')}${chev()}</a></div>
    <div class="list">${openN.slice(0, 5).map(n => { const x = notifText(n);
      return `<a class="row compact ${n.sev === 'crit' ? 'crit' : n.sev === 'warn' ? 'ctrl' : 'info'}" href="${h(notifLink(n))}"><div class="who"><div class="ico">${ic(NICON[n.kind])}</div><div><b>${h(x.title)}</b><small>${h(ldate(DF.DATE_TIME, n.at))}${x.sub ? ' · ' + auto(x.sub) : ''}</small></div></div><span>${tt('common.chev')}</span></a>`; }).join('')}</div>`
    : `<p class="ovnone">${ic('bell')}<span>${tt('n.none_open')}</span><a class="lnk" href="${h(url('notifications.html', { p: id }))}">${tt('ov.all_notif')}${chev()}</a></p>`}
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
  glu.wire($('#t-glu')); nut.wire($('#t-nut'));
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
