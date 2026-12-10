// Notifications (formerly Alerts): one list of the notifications not reviewed yet, critical medical alerts first
// (marked "Urgent"), then the newest. A reviewed notification leaves this list and moves to the Archive below it;
// nothing is deleted (the review state is kept, data/api.js ackNotification).
// Glucose alerts are reviewed in the patient file after looking at the data; others can be marked here.
import { mount } from '../ui/layout.js';
import { t, tt, ldate, DF, chev } from '../core/i18n.js';
import { $, $$, h, ic, qint, url } from '../core/dom.js';
import { NOTIF_KINDS } from '../core/notify.js';
import { getPatients, getNotifications, ackNotification, useFreshData } from '../data/api.js';
import { go } from '../ui/nav.js';
import { notifText, notifLink, NICON, lower, empty, auto } from '../ui/components.js';

// Opened, this page reads everything fresh from the backend, never the 30-second page-data copy (data/cache.js), so a
// new SOS call, glucose alert, request or message shows at once
useFreshData();
const all = await getPatients(), sel = qint('p');
const items = (await getNotifications()).filter(n => !sel || n.pid === sel);
// Active: not reviewed, critical first, then newest. Archive: reviewed, most recently reviewed first
const active = items.filter(n => !n.ack).sort((a, b) => ((b.sev === 'crit') - (a.sev === 'crit')) || (b.at - a.at));
const archive = items.filter(n => n.ack).sort((a, b) => (b.ack - a.ack) || (b.at - a.at));
const back = url('notifications.html', { p: sel });

const row = n => { const x = notifText(n), pt = all[n.pid]?.name ?? '', lnk = notifLink(n, sel);
  const handled = n.ack && n.auto && n.ack === n.auto;
  return `<div class="row ${n.sev === 'crit' ? 'crit' : n.sev === 'warn' ? 'ctrl' : 'info'}" data-t="${n.kind}" data-s="${h(lower(x.title + ' ' + x.sub + ' ' + pt))}">
    <div class="who"><div class="ico">${ic(NICON[n.kind])}</div><div><b>${h(x.title)}</b><small><a href="patient.html?id=${n.pid}" dir="auto">${h(pt)}</a>${x.sub ? ` · ${auto(x.sub)}` : ''}</small></div></div>
    <div class="val"><span>${h(ldate(DF.DATE_TIME, n.at))}</span></div>
    <div class="stat"><span class="pill">${tt('nk.' + n.kind)}</span>${n.sev === 'crit' ? `<span class="rng">${tt('n.urgent')}</span>` : ''}</div>
    <div class="act">${n.ack ? `<small>${handled ? tt('n.handled', { d: ldate(DF.DATE_TIME, n.ack) }) : tt('al.reviewed', { d: ldate(DF.DATE_TIME, n.ack) })}</small> <a class="lnk" href="${h(lnk)}">${tt('n.open')}${chev()}</a>`
      : n.kind === 'glucose' ? `<a class="btn sm" href="${h(lnk)}">${tt('al.review')}</a>`
      : `<a class="lnk" href="${h(lnk)}">${tt('n.open')}${chev()}</a> <button class="btn sm" data-ack="${h(n.id)}" data-pid="${n.pid}">${tt('n.mark')}</button>`}</div>
  </div>`; };

await mount({ page: 'notifications', title: t('nav.notifications'), heading: t('nav.notifications'), sub: '' }, `
  <div class="bar"><h2>${t('n.active', { n: `<span id="cnt">${active.length}</span>` })}</h2>
    <div class="ctl">
      <div class="seg" role="group" aria-label="${tt('n.filter_kind')}">
        <button data-f="all" class="on" aria-pressed="true">${tt('common.all')}</button>${NOTIF_KINDS.filter(k => items.some(n => n.kind === k)).map(k => `<button data-f="${k}" aria-pressed="false">${tt('nk.' + k)}</button>`).join('')}
      </div>
      ${Object.keys(all).length > 1 ? `<select id="pick" aria-label="${tt('common.select_patient')}"><option value="0">${tt('common.all_patients')}</option>
        ${Object.values(all).map(x => `<option value="${x.id}"${sel === x.id ? ' selected' : ''}>${h(x.name)}</option>`).join('')}</select>` : ''}
    </div></div>
  <section class="list" id="nl">${active.map(row).join('') || `<p class="empty">${tt('n.none_open')}</p>`}
    ${active.length ? `<p class="empty" id="nofilt" hidden>${tt('n.none_filter')}</p>` : ''}</section>

  <details class="msec adv narch" id="narch"><summary><h2>${tt('n.archive')} <small class="hint">(<span id="acnt">${archive.length}</span>)</small></h2>${chev()}</summary>
    <section class="list" id="al">${archive.map(row).join('') || `<p class="empty">${tt('n.archive_none')}</p>`}
      ${archive.length ? `<p class="empty" id="anofilt" hidden>${tt('n.none_filter')}</p>` : ''}</section>
  </details>`);

// The type filter applies to the active list and to the archive
let kind = 'all';
const apply = () => {
  for (const [list, cnt, none] of [['#nl', '#cnt', '#nofilt'], ['#al', '#acnt', '#anofilt']]) {
    let c = 0;
    $$(`${list} [data-t]`).forEach(r => { const ok = kind === 'all' || r.dataset.t === kind; r.style.display = ok ? '' : 'none'; if (ok) c++; });
    $(cnt).textContent = c; const nf = $(none); if (nf) nf.hidden = c > 0 || !$$(`${list} [data-t]`).length;
  }
};
$$('.seg button[data-f]').forEach(b => b.onclick = () => {
  kind = b.dataset.f;
  $$('.seg button[data-f]').forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', x === b); });
  apply();
});
$$('[data-ack]').forEach(b => b.onclick = async () => { await ackNotification(Number(b.dataset.pid), b.dataset.ack); go(back); });
const pick = $('#pick'); if (pick) pick.onchange = e => { location.href = url('notifications.html', { p: Number(e.target.value) }); };
