// Notifications (formerly Alerts): one list of the notifications not reviewed yet, critical medical alerts first
// (marked "Urgent"), then the newest. A reviewed notification leaves this list and moves to the Archive below it;
// nothing is deleted (the review state is kept, data/api.js ackNotification).
// Glucose alerts are reviewed in the patient file after looking at the data; others can be marked here.
import { mount } from '../ui/layout.js';
import { t, tt, chev } from '../core/i18n.js';
import { $, $$, h, qint, url } from '../core/dom.js';
import { NOTIF_KINDS } from '../core/notify.js';
import { getPatients, getNotifications, ackNotification, useFreshData } from '../data/api.js';
import { go } from '../ui/nav.js';
import { notifRow, empty } from '../ui/components.js';

// Opened, this page reads everything fresh from the backend, never the 30-second page-data copy (data/cache.js), so a
// new SOS call, glucose alert, request or message shows at once
useFreshData();
const all = await getPatients(), sel = qint('p');
const items = (await getNotifications()).filter(n => !sel || n.pid === sel);
// Active: not reviewed, critical first, then newest. Archive: reviewed, most recently reviewed first
const active = items.filter(n => !n.ack).sort((a, b) => ((b.sev === 'crit') - (a.sev === 'crit')) || (b.at - a.at));
const archive = items.filter(n => n.ack).sort((a, b) => (b.ack - a.ack) || (b.at - a.at));
const back = url('notifications.html', { p: sel });

const row = n => notifRow(n, all[n.pid]?.name ?? '', sel);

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
