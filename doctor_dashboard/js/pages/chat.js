// Chat: messaging with every patient assigned to the doctor (no subscription system), like a desktop messenger.
//   chat.html        the conversation list only; NO conversation is opened or selected automatically. The
//                    conversation area shows "Select a conversation to start messaging."
//   chat.html?p=<id> that patient's conversation: a compact patient header, the thread (messages and the doctor's
//                    medical instructions, oldest first, a date line when the day changes) and the composer.
// Large screens: the list stays beside the conversation. Small screens (≤ 820px): one pane at a time, the list
// first; opening a conversation shows it with a Back button to the list.
// The list: newest conversation first, a search (any stored name or the patient ID), and per patient the number of
// patient messages not yet answered or reviewed (the same 'message' notifications as everywhere else; real counts,
// never invented). Opening a conversation reviews its message notifications, as before.
// One conversation per doctor and patient: one text box and Send (a normal message, POST /patients/{id}/chat, the
// conversation the Patient App shows). There is no separate "medical instruction" mode any more; instructions sent
// earlier stay in the thread (read-only history) and in the Patient App, nothing is deleted.
import { mount, refreshCounts } from '../ui/layout.js';
import { t, tt, ldate, DF } from '../core/i18n.js';
import { $, $$, h, ic, nl2br, params } from '../core/dom.js';
import { today, addDays } from '../core/time.js';
import { getPatients, getChat, fetchChat, sendMessage, newMessageId, getNotifications, ackNotification, unreadByPatient, addToChat } from '../data/api.js';
import { openChatStream } from '../data/chatstream.js';
import { onInboxMessage, inboxState } from '../data/inbox.js';
import { CONFIG } from '../config.js';
import { clearCache } from '../data/cache.js';
import { statusPill, patientMeta, avatar, matchesPatient, emptyState, backLink } from '../ui/components.js';
import { every, listen, onLeave } from '../ui/scope.js';

const all = await getPatients();
// Only an explicit, valid ?p= opens a conversation (never the first patient by default)
const asked = params().get('p'), id = /^\d+$/.test(asked ?? '') && all[Number(asked)] ? Number(asked) : null;
const head = { page: 'chat', title: id ? `${t('nav.chat')} · ${all[id].name}` : t('nav.chat'), heading: t('nav.chat'), sub: '' };

if (!Object.keys(all).length) {
  await mount(head, emptyState('users', 'empty.patients'));
} else {
  // Unread counts first (before opening a conversation reviews its messages), so the list shows what was new
  const unread = await unreadByPatient();
  if (id) for (const n of (await getNotifications()).filter(x => x.pid === id && x.kind === 'message' && !x.ack)) await ackNotification(id, n.id);
  // Conversation list, newest message first; patients without messages after them, by name
  const convs = await Promise.all(Object.values(all).map(async x => { const c = await getChat(x.id); return { p: x, last: c[c.length - 1] ?? null }; }));
  convs.sort((a, b) => ((b.last?.[2] ?? -1) - (a.last?.[2] ?? -1)) || a.p.name.localeCompare(b.p.name));
  const d0 = today(), dayLbl = ts => (ts >= d0 ? t('day.today') : ts >= addDays(d0, -1) ? t('day.yesterday') : ldate(DF.DATE, ts));
  // One thread, oldest first: messages and the medical instructions sent before (p.ins, history only), a date line
  // when the day changes
  const threadHtml = (p, msgs) => {
    const items = [...msgs.map(m => ({ k: m[0], text: m[1], at: m[2] })), ...p.ins.map(i => ({ k: 'ins', text: i[0], at: i[1] }))].sort((a, b) => a.at - b.at);
    let lastDay = null;
    return items.map(x => { const dl = dayLbl(x.at), sep = dl !== lastDay ? `<div class="tday"><span>${h(dl)}</span></div>` : ''; lastDay = dl;
      return sep + (x.k === 'ins'
        ? `<div class="tins"><span class="tins-l">${ic('steth')} ${tt('com2.ins_tag')}</span><p dir="auto">${nl2br(x.text)}</p><small>${h(ldate(DF.TIME, x.at))}</small></div>`
        : `<div class="b ${x.k === 'doctor' ? 'doctor' : 'patient'}"><p dir="auto">${nl2br(x.text)}</p><small>${h(ldate(DF.TIME, x.at))}</small></div>`); }).join('')
      || emptyState('chat', 'chat.start', '', '', { name: p.name });
  };
  const when = ts => (ts >= d0 ? ldate(DF.TIME, ts) : ts >= addDays(d0, -1) ? t('day.yesterday') : ldate(DF.DATE, ts));
  const item = ({ p: x, last: lm }) => { const n = x.id === id ? 0 : (unread[x.id] ?? 0);
    return `<a href="chat.html?p=${x.id}" class="pt${x.id === id ? ' on' : ''}${n ? ' unread' : ''}" data-pid="${x.id}"${x.id === id ? ' aria-current="true"' : ''}>
      ${avatar(x.name)}
      <div class="pm"><div class="pm-top"><b dir="auto">${h(x.name)}</b>${lm ? `<time>${h(when(lm[2]))}</time>` : ''}</div>
        <div class="pm-bot"><small dir="auto">${lm ? (lm[0] === 'doctor' ? tt('chat.you', { m: lm[1] }) : h(lm[1])) : tt('chat.none')}</small>
        ${n ? `<span class="ubadge" aria-label="${tt('chat.unread_n', { n })}">${n > 99 ? '99+' : n}</span>` : ''}</div></div>
    </a>`; };

  let conv;
  if (!id) {
    conv = `<section class="conv conv-empty" aria-label="${tt('chat.conv')}">${emptyState('chat', 'chat.select', 'chat.select_sub')}</section>`;
  } else {
    const p = all[id], msgs = await getChat(id);
    const thread = threadHtml(p, msgs);
    conv = `<section class="conv" aria-label="${tt('chat.conv_with', { name: p.name })}">
      <div class="chead">
        <span class="cback">${backLink('chat.html', 'chat.back')}</span>
        ${avatar(p.name)}
        <div class="chead-t"><b dir="auto">${h(p.name)}</b><small>${tt('st2.pid', { id: p.id })} · ${h(patientMeta(p))}</small></div>
        ${statusPill(p.status)}
        <small class="clive" id="clive" role="status" hidden></small>
        <a class="btn outline sm" href="patient.html?id=${id}">${ic('user')}<span>${tt('chat.file')}</span></a>
      </div>
      <div class="msgs" id="msgs" aria-live="polite">${thread}</div>
      <button type="button" class="newmsg" id="newmsg" hidden>${tt('chat.new_msg')} ↓</button>
      <form class="comp" id="comp">
        <div class="comp-row"><textarea name="text" id="msg" rows="1" dir="auto" required aria-label="${tt('chat.ph')}" placeholder="${tt('chat.ph')}"></textarea>
          <button class="btn" type="submit">${tt('chat.send')}</button></div>
        <p class="errmsg" id="send-err" role="alert" hidden></p>
      </form>
    </section>`;
  }

  await mount(head, `
<div class="chatbox${id ? ' has-conv' : ''}">
  <aside class="plist" aria-label="${tt('chat.list')}">
    <label class="csearch">${ic('search')}<span class="sr">${tt('chat.search')}</span><input type="search" id="cq" placeholder="${tt('chat.search')}" autocomplete="off" dir="auto"></label>
    <div class="pts" id="pts">${convs.map(item).join('')}</div>
    <p class="empty" id="cnone" role="status" hidden>${tt('pats.none_match')}</p>
  </aside>
  ${conv}
</div>`);
  // The counters were computed before this conversation's messages were reviewed: update them
  if (id) refreshCounts();

  // Search: any stored name of the patient (either language) or the patient ID, as on My Patients
  const cq = $('#cq');
  cq.oninput = () => { let n = 0;
    $$('#pts .pt').forEach(a => { const ok = matchesPatient(all[a.dataset.pid], cq.value); a.hidden = !ok; if (ok) n++; });
    $('#cnone').hidden = n > 0; };
  cq.onkeydown = e => { if (e.key === 'Enter') { const first = $$('#pts .pt').find(a => !a.hidden); if (first) { e.preventDefault(); location.href = first.href; } } };

  const ta = $('#msg'), box = $('#msgs');
  // ===== The open conversation, live =====
  // New messages arrive through the backend's real-time stream of THIS conversation only (data/chatstream.js) and
  // are appended one by one: nothing is read again, and the doctor's place in the thread is kept. Each message is
  // shown once (the same sender, time and text is the same message: the doctor's own message comes back on the
  // stream too). A patient message counts as reviewed only while this page is actually on screen; otherwise when the
  // doctor comes back to it. Older backends without the stream, or while the stream is down: the 15-second refresh.
  const msgsArr = id ? [...(await getChat(id))] : [];
  const keyOf = (who, text, at) => `${who}|${at}|${text}`;
  const seen = new Set(msgsArr.map(m => keyOf(m[0], m[1], m[2])));
  const nearEnd = () => box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  let lastAt = Math.max(0, ...msgsArr.map(m => m[2]), ...(id ? all[id].ins.map(i => i[1]) : []));
  let live = false, pendingAcks = [];
  const bubble = (who, text, at, day) => `${day ? `<div class="tday"><span>${h(day)}</span></div>` : ''}<div class="b ${who === 'doctor' ? 'doctor' : 'patient'}" data-at="${at}"><p dir="auto">${nl2br(text)}</p><small>${h(ldate(DF.TIME, at))}</small></div>`;
  async function ackVisible() {
    if (document.hidden || !pendingAcks.length) return;
    const acks = pendingAcks; pendingAcks = [];
    for (const nid of acks) await ackNotification(id, nid).catch(() => {});
    refreshCounts();
  }
  // The doctor's messages being sent: shown at once (optimistic), at the end of the thread, until the stored message
  // comes back (the POST's answer or the live stream, whichever is first). id -> { text, el }
  const outbox = new Map();
  // The bubble of a message being sent that [who, text, mid] confirms: by its id (the stream), else the oldest one with
  // the same text (a refresh, which has no ids)
  function sentBubble(who, text, mid) {
    if (who !== 'doctor' || !outbox.size) return null;
    if (mid && outbox.has(mid)) return mid;
    for (const [k, o] of outbox) if (o.text === text) return k;
    return null;
  }
  // A stored message goes before the bubbles still being sent, which stay at the bottom
  const place = html => { const first = box.querySelector(':scope > .b.sending'); if (first) first.insertAdjacentHTML('beforebegin', html); else box.insertAdjacentHTML('beforeend', html); };
  // One message into the open conversation (from the stream, a refresh or the doctor's own send). Answers whether it was new
  function receive(who, text, at, mid) {
    const sent = sentBubble(who, text, mid);
    if (sent) { outbox.get(sent).el.remove(); outbox.delete(sent); }
    const k = keyOf(who, text, at);
    if (seen.has(k)) return false;
    seen.add(k);
    const stick = nearEnd() || who === 'doctor';
    msgsArr.push([who, text, at]);
    addToChat(id, [who, text, at]);
    clearCache();   // the tab's 30-second copy holds the conversation without this message
    if (at < lastAt) {   // late arrival: keep the order (the bubbles being sent stay below)
      msgsArr.sort((x, y) => x[2] - y[2]); box.innerHTML = threadHtml(all[id], msgsArr);
      for (const o of outbox.values()) box.append(o.el);
    } else {
      box.querySelector(':scope > .state')?.remove();
      const day = dayLbl(at) !== dayLbl(lastAt) || !lastAt ? dayLbl(at) : null;
      place(bubble(who, text, at, day));
      lastAt = at;
    }
    if (stick) { box.scrollTop = box.scrollHeight; hideNew(); } else showNew();
    if (who === 'patient') { pendingAcks.push(`msg-${id}-${at}`); ackVisible(); }
    updateListItem(id, [who, text, at]);
    return true;
  }
  // Catch up after a break or without the stream: only the messages not shown yet are added
  async function fill() { for (const m of await fetchChat(id)) receive(m[0], m[1], m[2]); }
  const newBtn = $('#newmsg'), showNew = () => { if (newBtn) newBtn.hidden = false; }, hideNew = () => { if (newBtn) newBtn.hidden = true; };
  // The conversation list: one item updated in place (its last message moves it to the top)
  function updateListItem(pid, last) {
    const el = $(`#pts .pt[data-pid="${pid}"]`);
    if (!el) return;
    el.insertAdjacentHTML('afterend', item({ p: all[pid], last }));
    const fresh = el.nextElementSibling; el.remove();
    $('#pts').prepend(fresh);
    if (cq.value.trim()) cq.oninput();
  }
  // The whole list (other conversations: last message, unread counts), read fresh and drawn in place
  async function refreshList() {
    const fresh = await Promise.all(Object.values(all).map(async x => ({ p: x, last: (await fetchChat(x.id)).at(-1) ?? null })));
    const un = await unreadByPatient(); Object.keys(unread).forEach(k => delete unread[k]); Object.assign(unread, un);
    fresh.sort((a, b) => ((b.last?.[2] ?? -1) - (a.last?.[2] ?? -1)) || a.p.name.localeCompare(b.p.name));
    $('#pts').innerHTML = fresh.map(item).join('');
    if (cq.value.trim()) cq.oninput();
  }
  if (id) {
    box.scrollTop = box.scrollHeight;
    box.addEventListener('scroll', () => { if (nearEnd()) hideNew(); });
    newBtn?.addEventListener('click', () => { box.scrollTop = box.scrollHeight; hideNew(); });
    listen(document, 'visibilitychange', ackVisible);
    const form = $('#comp'), err = $('#send-err');
    // Send: the message shows at once ("Sending…") and the box is free for the next one; it is stored in this
    // doctor-patient conversation (POST /patients/{id}/chat) under its own id, made here. The stored message replaces
    // the bubble when it comes back (the answer or the live stream, each message once). Not stored: the bubble says so,
    // with "Retry", which sends it again under the same id (never stored twice)
    // One at a time, in the order sent: the server gives each its time when it stores it, so sending several at once
    // could store (and show) them in another order
    let line = Promise.resolve();
    const deliver = mid => (line = line.then(() => deliverNow(mid)));
    async function deliverNow(mid) {
      const o = outbox.get(mid);
      if (!o) return;
      o.el.classList.remove('failed'); o.el.querySelector('small').textContent = t('chat.sending');
      try {
        const e = await sendMessage(id, o.text, mid);
        if (Array.isArray(e)) receive(e[0], e[1], e[2], mid); else await fill();
        if (outbox.has(mid)) { outbox.get(mid).el.remove(); outbox.delete(mid); }   // stored, but not readable yet
        err.hidden = true;
      } catch {
        if (!outbox.has(mid)) return;
        o.el.classList.add('failed');
        o.el.querySelector('small').innerHTML = `${h(t('chat.not_sent'))} · <button type="button" class="linkbtn" data-retry="${mid}">${h(t('chat.retry'))}</button>`;
        err.textContent = t('chat.send_fail'); err.hidden = false;
      }
    }
    const send = () => { const text = ta.value.trim(); if (!text) return;
      ta.value = ''; ta.focus();
      const mid = newMessageId(), el = document.createElement('div');
      el.className = 'b doctor sending'; el.dataset.mid = mid;
      el.innerHTML = `<p dir="auto">${nl2br(text)}</p><small>${h(t('chat.sending'))}</small>`;
      box.querySelector(':scope > .state')?.remove();
      box.append(el); outbox.set(mid, { text, el });
      box.scrollTop = box.scrollHeight; hideNew();
      deliver(mid); };
    box.addEventListener('click', e => { const b = e.target.closest('[data-retry]'); if (b) deliver(b.dataset.retry); });
    form.onsubmit = e => { e.preventDefault(); send(); };
    // Enter sends, Shift+Enter adds a new line
    ta.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } });
    if (CONFIG.dataSource === 'api') {
      const conn = $('#clive'), setConn = k => { conn.hidden = !k; conn.textContent = k ? t('chat.live.' + k) : ''; };
      const stream = openChatStream(id, {
        onMessage: m => receive(m.who, m.text, m.at, m.id),
        // connected: one catch-up read, for anything stored between this page's data and the stream (and, after a
        // break, everything sent meanwhile); each message is still shown once
        onOpen: () => { live = true; setConn(null); fill().catch(() => {}); },
        onDown: () => { live = false; setConn('down'); },
        // 'unsupported': the backend has no live route (an older backend process: it must be restarted) or cannot
        // run it: said on screen and in the console, never a silent fallback; the 15-second refresh then keeps it current
        onEnd: reason => { live = false; setConn(reason === 'unsupported' ? 'unsupported' : reason === 'gone' ? 'gone' : 'down');
          if (reason === 'unsupported') console.warn('[DMS] The backend has no live chat stream (GET /patients/{id}/chat/stream answered 404 Not Found or 501). Restart the backend so it runs the current code; until then the conversation refreshes every 15 seconds.'); },
      });
      onLeave(() => stream.close());   // leaving the page (or opening another conversation) closes this stream
    }
  }
  // The doctor's live inbox (data/inbox.js, every page): a new message of ANOTHER patient updates that conversation in
  // the list at once (moved to the top, last message and time, one more unread for a patient message), without
  // opening it or reading the list again; one of the OPEN conversation is shown here (each message once, whichever of
  // the two streams brings it first) and counts as viewed only while this page is on screen
  if (CONFIG.dataSource === 'api') {
    onLeave(onInboxMessage(m => {
      if (id && m.pid === id) { receive(m.who, m.text, m.at, m.id); return document.hidden ? undefined : 'viewed'; }
      if (!all[m.pid]) return undefined;
      if (m.who === 'patient') unread[m.pid] = (unread[m.pid] ?? 0) + 1;
      else delete unread[m.pid];   // the doctor answered (another tab): the earlier messages count as handled
      updateListItem(m.pid, [m.who, m.text, m.at]);
      return undefined;
    }));
    // Only without the live inbox (an older backend, or while it reconnects): every 15 seconds while the page is
    // visible, the list, and the open conversation when its own stream is not connected either
    every(() => {
      if (document.hidden || inboxState() === 'live') return;
      (id && !live ? fill() : Promise.resolve()).then(refreshList).catch(() => { /* the next round tries again */ });
    }, 15000);
  }
}
