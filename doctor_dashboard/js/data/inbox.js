// The doctor's inbox, live on every page: one stream for the whole tab (GET /chat/inbox/stream, data/chatstream.js)
// with the new messages of ALL the doctor's linked patients. Started once by the layout (ui/layout.js) after the first
// page is drawn, and kept while the doctor moves between pages (the pages change in place, the stream stays).
//
// Each new message is added to the page's copy of that conversation (api.addToChat), so the counters, which are
// worked out from it, follow at once: the Chat badges, the conversation list. Whether a patient message is unread is
// not decided here: it is the backend's reviewed state (a message is reviewed when its conversation is open and on
// screen, or answered), so it survives a reload and a new sign-in.
//
//   startInbox({ onNew })     onNew(message, { viewed }) for each new message; viewed: a page showed it on screen
//   onInboxMessage(fn)        a page's own handler (the Chat page); fn may answer 'viewed'. Returns the unsubscribe
//   inboxState()              'live' | 'down' | 'unsupported' (an older backend: pages refresh periodically instead)
// Each message is handled once: by its id, and not at all when the page's data already holds it.
import { openInboxStream } from './chatstream.js';
import { addToChat, latestChatAt } from './api.js';
import { clearCache } from './cache.js';

let stream = null, state = 'down', since = 0;
const seen = new Set(), listeners = new Set();

export const inboxState = () => state;
export function onInboxMessage(fn) { listeners.add(fn); return () => listeners.delete(fn); }

export function startInbox({ onNew, onState } = {}, opts) {
  if (stream) return stream;
  since = latestChatAt();
  const set = s => { state = s; onState?.(s); };
  stream = openInboxStream(() => since || null, {
    onOpen: () => set('live'),
    onDown: () => set('down'),
    onEnd: reason => {
      set(reason === 'unsupported' ? 'unsupported' : 'down');
      // never a silent fallback: an older backend process without the route (restart it), or a database that cannot run it
      if (reason === 'unsupported') console.warn('[DMS] The backend has no live inbox (GET /chat/inbox/stream answered 404 Not Found or 501). Restart the backend so it runs the current code; until then the Chat page refreshes every 15 seconds and the badges follow page loads.');
    },
    onMessage: m => handle(m, onNew),
  }, opts);
  return stream;
}

export function handleInboxMessage(m, onNew) { handle(m, onNew); }   // for the tests

function handle(m, onNew) {
  if (!m || !Number.isFinite(m.pid) || typeof m.id !== 'string' || !m.id || seen.has(m.id)) return;
  if (!['patient', 'doctor'].includes(m.who) || typeof m.text !== 'string' || !Number.isFinite(m.at)) return;
  seen.add(m.id);
  if (m.at > since) since = m.at;
  const added = addToChat(m.pid, [m.who, m.text, m.at]);
  if (added === false) return;   // the page's data has it already (loaded with the page, or shown by the Chat page)
  if (added) clearCache();       // the tab's 30-second copy does not have it
  let viewed = false;
  for (const fn of [...listeners]) { try { if (fn(m) === 'viewed') viewed = true; } catch { /* one page handler never stops the others */ } }
  onNew?.(m, { viewed });
}

export function stopInbox() { stream?.close(); stream = null; state = 'down'; }
