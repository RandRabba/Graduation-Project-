// Patient file: Overview, Glucose Monitoring, Nutrition, Medications, Consultations, Reports, Communication.
// Reviewing a glucose alert (?alert=<id>) happens here, after looking at the patient's data.
// Treatment can only be changed by documenting a consultation (consultation.html).
import { mount } from '../ui/layout.js';
import { t, tt, ldate, DF, chev } from '../core/i18n.js';
import { $, $$, h, ic, nl2br, params, qint, url } from '../core/dom.js';
import { DAY, now, today, addDays } from '../core/time.js';
import { targets, glucoseStats, cgmCoverage, dailyMinMax } from '../core/clinical.js';
import { episodes, reliableTir } from '../core/analytics.js';
import { LABS } from '../core/record.js';
import { getPatients, getReminders, getNotifications, getChat, isAcked, ackNotification, addInstruction, sendMessage, deleteReminder, syncPrescriptions } from '../data/api.js';
import { go } from '../ui/nav.js';
import { takeFlash, local } from '../core/storage.js';
import { readingLabel, statusPill, patientMeta, alertTitle, reportTitle, avatar, card, remRow, statusHistoryHtml,
  notifText, notifLink, NICON, lower, empty, UNIT, auto } from '../ui/components.js';
import { wireTips, dailyTrendChart, dailyTrendLegend } from '../ui/charts.js';
import { monitoringView, nutritionView } from '../ui/patient-dashboards.js';
import { activeMedsTable, consultationCard, wireTabLinks, alertBasis, treatmentSummary, protocolSummary, statusWhy, a1cHistory } from '../ui/clinical-ui.js';

const all = await getPatients(), id = qint('id'), p = all[id];
if (!p) {
  await mount({ page: 'patients', title: t('common.not_found'), heading: t('common.not_found'), sub: '' }, empty('common.not_found'));
} else {
  const tg = targets(p), t0 = now(), q = params();
  const aid = q.get('alert'), alert = aid ? p.alerts.find(a => a.id === aid) : null;
  const back = url('notifications.html', { p: qint('p') });
  const done = alert ? isAcked(id, alert.id) : null;
  const rm = (await getReminders()).filter(r => r.pid === id);
  const chat = await getChat(id), notifs = (await getNotifications()).filter(n => n.pid === id);
  const TABS = { 't-ov': 'tab.ov', 't-glu': 'tab.glu', 't-nut': 'tab.nut', 't-med': 'tab.med', 't-con': 'tab.con', 't-rp': 'tab.rp', 't-com': 'tab.com' };
  // Overview numbers: the same 14-day window and the same functions as the Statistics page (from = now − 14 days,
  // to = now): average (glucoseStats), time in range (reliableTir: sensor data on ≥ 70% of the days), low episodes
  const f14 = t0 - 14 * DAY, rs14 = p.readings.filter(r => r.at >= f14 && r.at < t0);
  const s14 = glucoseStats(rs14, tg), cov14 = cgmCoverage(rs14, 14, t0), tir14 = reliableTir(p, f14, t0), ep14 = episodes(p, f14, t0);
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
  //   Monitoring: mr / mf / mt (period), src (sensor / manual)     Nutrition: nr / nf / nt (period)
  const NS = { glu: { r: 'mr', from: 'mf', to: 'mt', src: 'src' }, nut: { r: 'nr', from: 'nf', to: 'nt' } };
  const own = ns => new URLSearchParams(Object.entries(NS[ns]).filter(([, v]) => q.get(v) !== null).map(([k, v]) => [k, q.get(v)]));
  const tabLink = (ns, tab) => o => {
    const keep = Object.fromEntries(Object.values(NS).flatMap(n => Object.values(n)).map(v => [v, q.get(v)]));
    for (const [k, v] of Object.entries(o)) keep[NS[ns][k] ?? k] = v;
    return url('patient.html', { id, ...keep }, tab);
  };
  const glu = monitoringView(p, { q: own('glu'), link: tabLink('glu', 't-glu'),
    alerts: { href: a => url('patient.html', { id, alert: a.id }, 't-glu'), ackedAt: a => isAcked(id, a.id) }, presets: false, file: true });
  const nut = nutritionView([p], { q: own('nut'), link: tabLink('nut', 't-nut'), details: false, presets: false, file: true });
  const flash = takeFlash();
  // An unsaved consultation draft for this patient in this browser (consultation.js), shown above the saved records
  const draft = local.get(`dms-cdraft-${id}`, null)?.v ? local.get(`dms-cdraft-${id}`, null) : null;
  const tone = st => ({ ok: 'c-ok', ctrl: 'c-ctrl', crit: 'c-high', low: 'c-high' }[st] || 'c-info');

  // ===== Communication tab =====
  // One thread, oldest first: the patient's and the doctor's messages (getChat) and the doctor's medical instructions
  // (p.ins), with a date line (Today / Yesterday / date) whenever the day changes and the time on each item
  const items = [...chat.map(m => ({ k: m[0], text: m[1], at: m[2] })), ...p.ins.map(i => ({ k: 'ins', text: i[0], at: i[1] }))].sort((a, b) => a.at - b.at);
  const d0 = today(), dayLbl = ts => (ts >= d0 ? t('day.today') : ts >= addDays(d0, -1) ? t('day.yesterday') : ldate(DF.DATE, ts));
  let lastDay = null;
  const thread = items.map(x => { const dl = dayLbl(x.at), sep = dl !== lastDay ? `<div class="tday"><span>${h(dl)}</span></div>` : ''; lastDay = dl;
    return sep + (x.k === 'ins'
      ? `<div class="tins"><span class="tins-l">${ic('steth')} ${tt('com2.ins_tag')}</span><p dir="auto">${nl2br(x.text)}</p><small>${h(ldate(DF.TIME, x.at))}</small></div>`
      : `<div class="b ${x.k === 'doctor' ? 'doctor' : 'patient'}"><p dir="auto">${nl2br(x.text)}</p><small>${h(ldate(DF.TIME, x.at))}</small></div>`); }).join('');
  // Needs attention: requests not handled yet (their notification is not reviewed), urgent first, then newest
  const openReq = p.requests.filter(r => !notifs.find(x => x.id === r.id)?.ack).sort((a, b) => (!!b.urgent - !!a.urgent) || (b.at - a.at));
  // Reminders the doctor set by hand only (not the ones from prescriptions or the planned visit), with Delete
  const myRem = rm.filter(r => r.src === 'doctor' && r.type !== 'visit');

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
    <!-- Tiles (responsive, no empty cells), all on the 14-day window of the Statistics page -->
    <div class="stats ovtiles">
      ${card(last ? tone(last.st) : 'c-info', 'drop', t('home.last'), last ? h(last.v) + UNIT() : '—', last ? `${h(readingLabel(last.st))} · ${h(ldate(DF.DATE_TIME, last.at))}` : tt('empty.readings'))}
      ${card('c-avg', 'activity', t('card.avg'), s14.avg === null ? '—' : s14.avg + UNIT(), s14.total ? tt('ov.avg_sub', { n: s14.total }) : tt('home.14d'))}
      ${card('c-avg', 'clock', t('card.tir'), tir14 ? tir14.tir + '%' : `<span class="na">${tt('home.no_cgm')}</span>`, `${tt('ov.tir_cov', { d: cov14.days, n: cov14.of })} · <span class="nw">${tt('ov.tir_goal', { g: tg.tir })}</span>`)}
      ${card('c-avg', 'trend', t('st2.p.low_ep'), ep14.low.length, tt('st2.p.l2_lo', { n: ep14.low.filter(e => e.l2).length, v: tg.vlow }))}
      ${a1c.length ? card('c-avg', 'report', t('st4.a1c'), h(a1c[0].v) + h(LABS.hba1c), `<span class="sl nw">${h(a1cWhen(a1c[0]))}</span>${a1c.length > 1
        ? `<span class="sl">${t('ov.a1c_prev', { v: h(a1c[1].v + LABS.hba1c), d: `<span class="nw">${h(a1cWhen(a1c[1]))}</span>` })}</span>` : ''}`) : ''}
    </div>

    <!-- With active medication: trend ≈2/3 | Treatment & follow-up (stretched). Without: the trend full width (drawn
         1000 units wide on screens ≥1280px when the page opens, so ≈300px tall) and Treatment & follow-up as one slim
         strip of three columns under it. Below: protocol | status history. Stacked below 1280px -->
    <div class="ovtop${noMeds ? ' solo' : ''}">
      <section class="ovsec ovtrend"><h2 class="sub">${tt('ov.trend')}</h2>
        ${dailyTrendChart(trend14, tg, t('ov.trend'), noMeds && matchMedia('(min-width:1280px)').matches ? 1000 : 720)}${dailyTrendLegend(tg, trend14)}</section>
      ${noMeds ? '' : txCard}
    </div>
    ${noMeds ? txCard.replace('class="ovbox ovtx"', 'class="ovbox ovtx ovstrip"') : ''}
    <div class="dgrid even ovgrid">
      <section class="ovbox"><h2 class="sub">${tt('pf.targets')}</h2>${protocolSummary(p, id)}</section>
      <section class="ovbox"><h2 class="sub">${tt('hist.title')}</h2>${statusHistoryHtml(p)}</section>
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
  </section>

  <!-- Communication: Conversation (≈2/3: one thread of messages and medical instructions + composer) | Needs attention
       (≈1/3: open requests, the doctor's own reminders) from 1100px; stacked below, conversation first -->
  <section class="tab" id="t-com" hidden>
    <div class="comwrap">
      <section class="cpanel conv2" aria-labelledby="com-conv"><div class="bar"><h2 id="com-conv">${tt('com2.conv')}</h2><a class="lnk" href="chat.html?p=${id}">${tt('com.open_chat')}${chev()}</a></div>
        <div class="msgs thread" id="thread">${thread || `<p class="txt">${tt('com2.empty')}</p>`}</div>
        <form class="comp2" id="comForm" novalidate>
          <div class="seg cmode" role="radiogroup" aria-label="${tt('com2.mode')}">
            <label><input type="radio" name="mode" value="msg" checked><span>${tt('pf.message')}</span></label>
            <label><input type="radio" name="mode" value="ins"><span>${tt('com2.ins_tag')}</span></label></div>
          <div class="comp2-row"><textarea id="text" name="text" rows="2" dir="auto" required aria-label="${tt('com2.ph_msg')}" placeholder="${tt('com2.ph_msg')}"></textarea>
            <button type="submit" class="btn">${tt('chat.send')}</button></div>
        </form></section>
      <aside class="cpanel attn" aria-labelledby="com-attn"><h2 id="com-attn">${tt('com2.attn')}</h2>
        <h3 class="attn-h">${tt('com2.req_h')}</h3>
        <div class="reqs">${openReq.map(r => `<article class="reqcard rq-${r.urgent ? 'urgent' : 'open'}"><div class="rq-h">${ic('calendar')}<b>${tt('n.request.' + r.kind)}</b>${r.urgent ? `<span class="pill b-ctrl">${tt('n.urgent')}</span>` : ''}</div>
            <small class="rq-at">${h(ldate(DF.DATE_TIME, r.at))}</small>${r.note ? `<p class="rq-note">${auto(r.note)}</p>` : ''}
            <a class="btn sm" href="consultation.html?id=${id}">${tt('com.req_doc')}</a></article>`).join('') || `<p class="txt">${tt('com2.req_none')}</p>`}</div>
        <div class="bar attn-bar"><h3 class="attn-h">${tt('com2.rem_h')}</h3><a class="btn ghost sm" href="reminders.html?p=${id}#new">${tt('file.set_rem')}</a></div>
        <div class="list">${myRem.map(r => remRow(r, '', `<button type="button" class="lnk del" data-del="${h(r.id)}">${tt('rem.delete')}</button>`)).join('') || `<p class="txt">${tt('com2.rem_none')}</p>`}</div>
      </aside>
    </div>
  </section>`);

  const ack = $('#ack');
  if (ack) ack.onclick = async () => { await ackNotification(id, alert.id); go(back); };
  // Composer: Message → sendMessage, Medical instruction → addInstruction. Same check as before (empty text is not
  // sent) and the same result: the page reloads on this tab, where the new item is the last one of the thread
  const comForm = $('#comForm');
  comForm.addEventListener('change', e => { if (e.target.name === 'mode') { const ph = t(e.target.value === 'ins' ? 'com2.ph_ins' : 'com2.ph_msg'); $('#text').placeholder = ph; $('#text').setAttribute('aria-label', ph); } });
  comForm.onsubmit = async e => {
    e.preventDefault();
    const text = $('#text').value.trim();
    if (!text) return;
    if (comForm.elements.mode.value === 'ins') await addInstruction(id, text); else await sendMessage(id, text);
    go(url('patient.html', { id }, 't-com'));
  };
  // API mode: send the treatment to the Patient App again (the button is only drawn then, see clinical-ui.js)
  const resync = $('#resync');
  if (resync) resync.onclick = async () => {
    const msg = $('#resync-msg'); resync.disabled = true; msg.textContent = '';
    try { await syncPrescriptions(id); msg.textContent = t('med.sync_ok'); } catch { msg.textContent = t('med.sync_fail'); }
    resync.disabled = false;
  };
  // The thread opens at its latest item (also when the tab is opened later, since it is hidden at load)
  const thr = $('#thread'), toEnd = () => { thr.scrollTop = thr.scrollHeight; };
  toEnd(); $('.tabs').addEventListener('click', () => requestAnimationFrame(toEnd));
  // Delete one of the doctor's own reminders (the same action as on the Reminders page), then back to this tab
  $$('#t-com [data-del]').forEach(b => { b.onclick = async () => { await deleteReminder(b.dataset.del); go(url('patient.html', { id }, 't-com')); }; });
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
