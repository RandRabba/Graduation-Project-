// Notifications (formerly Alerts): one list of the notifications not reviewed yet, critical medical alerts first
// (marked "Urgent"), then the newest. A reviewed notification leaves this list and moves to the Archive below it;
// nothing is deleted (the review state is kept, data/api.js ackNotification).
// Glucose alerts are reviewed in the patient file after looking at the data; others can be marked here.
// Reviews are saved by the backend (POST .../notifications/{id}/ack) and read back on every visit
// (GET /notifications/reviewed), so they stay reviewed after closing the browser; if a save fails, the row stays and
// the page says so. One compact filter bar: "Show" (All, Critical only, or one type that is present) and the patient.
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
  <div class="bar nbar"><h2>${t('n.active', { n: `<span id="cnt">${active.length}</span>` })}</h2>
    <div class="tctl nctl">
      <label class="tsel"><span>${tt('n2.show')}</span><select id="kind" aria-label="${tt('n.filter_kind')}">
        <option value="all">${tt('n2.all')}</option>${items.some(n => n.sev === 'crit') ? `<option value="crit">${tt('n2.crit')}</option>` : ''}
        ${NOTIF_KINDS.filter(k => items.some(n => n.kind === k)).map(k => `<option value="${k}">${tt('nk.' + k)}</option>`).join('')}</select></label>
      ${Object.keys(all).length > 1 ? `<label class="tsel"><span>${tt('n2.patient')}</span><select id="pick" aria-label="${tt('common.select_patient')}"><option value="0">${tt('common.all_patients')}</option>
        ${Object.values(all).map(x => `<option value="${x.id}"${sel === x.id ? ' selected' : ''}>${h(x.name)}</option>`).join('')}</select></label>` : ''}
    </div></div>
  <p class="warn" id="nerr" role="alert" hidden></p>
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
    $$(`${list} [data-t]`).forEach(r => { const ok = kind === 'all' || (kind === 'crit' ? r.classList.contains('crit') : r.dataset.t === kind); r.style.display = ok ? '' : 'none'; if (ok) c++; });
    $(cnt).textContent = c; const nf = $(none); if (nf) nf.hidden = c > 0 || !$$(`${list} [data-t]`).length;
  }
};
$('#kind').onchange = e => { kind = e.target.value; apply(); };
// Mark reviewed: saved by the backend first; only then the page shows it as reviewed. A failure keeps the row and says so
$$('[data-ack]').forEach(b => b.onclick = async () => {
  b.disabled = true; $('#nerr').hidden = true;
  try { await ackNotification(Number(b.dataset.pid), b.dataset.ack); }
  catch (e) { b.disabled = false; $('#nerr').textContent = t('n2.ack_fail'); $('#nerr').hidden = false; return; }
  go(back);
});
const pick = $('#pick'); if (pick) pick.onchange = e => { location.href = url('notifications.html', { p: Number(e.target.value) }); };
