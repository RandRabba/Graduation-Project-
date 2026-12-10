// Chat: messaging is available for every patient assigned to the doctor (no subscription system).
// Patient list with a name search; one thread per patient with the messages and the doctor's medical instructions
// (oldest first, a date line when the day changes); the composer sends a message or a medical instruction.
import { mount } from '../ui/layout.js';
import { t, tt, ldate, DF } from '../core/i18n.js';
import { $, $$, h, ic, nl2br, qint } from '../core/dom.js';
import { today, addDays } from '../core/time.js';
import { getPatients, firstPatientId, getChat, sendMessage, addInstruction, getNotifications, ackNotification } from '../data/api.js';
import { go } from '../ui/nav.js';
import { CONFIG } from '../config.js';
import { clearCache } from '../data/cache.js';
import { statusPill, patientMeta, avatar, empty, matchesPatient } from '../ui/components.js';

const all = await getPatients();
let id = qint('p', 1); if (!all[id]) id = firstPatientId(all);
const head = { page: 'chat', title: t('nav.chat'), heading: t('nav.chat'), sub: '' };

if (!id) {
  await mount(head, empty('empty.patients'));
} else {
  const p = all[id], msgs = await getChat(id);
  // Reading the conversation reviews its message notifications
  for (const n of (await getNotifications()).filter(x => x.pid === id && x.kind === 'message' && !x.ack)) await ackNotification(id, n.id);
  const side = await Promise.all(Object.values(all).map(async x => {
    const c = await getChat(x.id), lm = c[c.length - 1], wait = lm && lm[0] === 'patient';
    return `<a href="chat.html?p=${x.id}" class="pt ${x.id === id ? 'on' : ''}" data-pid="${x.id}">
        ${avatar(x.name)}
        <div class="pm"><b dir="auto">${h(x.name)}</b><small dir="auto">${lm ? (lm[0] === 'doctor' ? tt('chat.you', { m: lm[1] }) : h(lm[1])) : tt('chat.none')}</small></div>
        ${wait ? `<span class="pill b-ctrl">${tt('chat.reply')}</span>` : ''}
      </a>`; }));

  // One thread, oldest first: messages (getChat) and medical instructions (p.ins), a date line when the day changes
  const items = [...msgs.map(m => ({ k: m[0], text: m[1], at: m[2] })), ...p.ins.map(i => ({ k: 'ins', text: i[0], at: i[1] }))].sort((a, b) => a.at - b.at);
  const d0 = today(), dayLbl = ts => (ts >= d0 ? t('day.today') : ts >= addDays(d0, -1) ? t('day.yesterday') : ldate(DF.DATE, ts));
  let lastDay = null;
  const thread = items.map(x => { const dl = dayLbl(x.at), sep = dl !== lastDay ? `<div class="tday"><span>${h(dl)}</span></div>` : ''; lastDay = dl;
    return sep + (x.k === 'ins'
      ? `<div class="tins"><span class="tins-l">${ic('steth')} ${tt('com2.ins_tag')}</span><p dir="auto">${nl2br(x.text)}</p><small>${h(ldate(DF.TIME, x.at))}</small></div>`
      : `<div class="b ${x.k === 'doctor' ? 'doctor' : 'patient'}"><p dir="auto">${nl2br(x.text)}</p><small>${h(ldate(DF.TIME, x.at))}</small></div>`); }).join('');

  await mount(head, `
<div class="chatbox">
  <aside class="plist" aria-label="${tt('nav.patients')}">
    <label class="csearch"><span class="sr">${tt('chat.search')}</span><input type="search" id="cq" placeholder="${tt('chat.search')}" autocomplete="off" dir="auto"></label>
    <div class="pts" id="pts">${side.join('')}</div>
    <p class="empty" id="cnone" role="status" hidden>${tt('pats.none_match')}</p>
  </aside>
  <section class="conv">
    <div class="chead">
      ${avatar(p.name)}
      <div><b dir="auto">${h(p.name)}</b><small>${h(patientMeta(p))}</small></div>
      ${statusPill(p.status)}
      <a class="btn ghost" href="patient.html?id=${id}">${tt('chat.file')}</a>
    </div>
    <div class="msgs" id="msgs">${thread || empty('chat.start', { name: p.name })}</div>
    <form class="comp" id="comp">
      <div class="seg cmode" role="radiogroup" aria-label="${tt('com2.mode')}">
        <label><input type="radio" name="mode" value="msg" checked><span>${tt('pf.message')}</span></label>
        <label><input type="radio" name="mode" value="ins"><span>${tt('com2.ins_tag')}</span></label></div>
      <div class="comp-row"><textarea name="text" id="msg" rows="1" dir="auto" required aria-label="${tt('chat.ph')}" placeholder="${tt('chat.ph')}"></textarea>
        <button class="btn" type="submit">${tt('chat.send')}</button></div>
    </form>
  </section>
</div>`);

  // Search: any stored name of the patient (either language) or the patient ID, as on My Patients
  const cq = $('#cq');
  cq.oninput = () => { let n = 0;
    $$('#pts .pt').forEach(a => { const ok = matchesPatient(all[a.dataset.pid], cq.value); a.hidden = !ok; if (ok) n++; });
    $('#cnone').hidden = n > 0; };
  cq.onkeydown = e => { if (e.key === 'Enter') { const first = $$('#pts .pt').find(a => !a.hidden); if (first) { e.preventDefault(); location.href = first.href; } } };

  const box = $('#msgs'); box.scrollTop = box.scrollHeight;
  const ta = $('#msg'), form = $('#comp');
  form.addEventListener('change', e => { if (e.target.name === 'mode') { const ph = t(e.target.value === 'ins' ? 'com2.ph_ins' : 'chat.ph'); ta.placeholder = ph; ta.setAttribute('aria-label', ph); } });
  const send = async () => { const text = ta.value.trim(); if (!text) return;
    if (form.elements.mode.value === 'ins') await addInstruction(id, text); else await sendMessage(id, text);
    go(`chat.html?p=${id}`); };
  form.onsubmit = e => { e.preventDefault(); send(); };
  // Enter sends, Shift+Enter adds a new line
  ta.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } });
  // API mode: the patient writes from the Patient App, so look for new messages every 15 seconds (this reloads the page;
  // never while the tab is hidden or the doctor has started a reply). The 30-second page-data copy (data/cache.js) is
  // dropped first, so the reload reads the conversation fresh from the backend
  if (CONFIG.dataSource === 'api') setInterval(() => { if (!document.hidden && !ta.value.trim()) { clearCache(); location.reload(); } }, 15000);
}
