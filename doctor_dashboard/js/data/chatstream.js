// Real-time messages of ONE conversation (Chat page): GET /patients/{id}/chat/stream, server-sent events from the
// backend, which listens to that conversation in Firestore (backend/app/api/v1/chat.py stream_chat). Read with fetch
// (not EventSource) so the doctor's token goes in the Authorization header, never in the address.
//
// openChatStream(pid, handlers) → { close() }
//   onMessage({ id, who, text, at })  a message stored after the stream opened (the patient's or the doctor's own)
//   onOpen(reconnected)              connected; reconnected = true after a break: the caller fills any gap
//   onDown()                          the connection broke; it is tried again (1, 2, 5, 10, then every 15 s, and
//                                     at once when the browser is back online)
//   onEnd(reason)                     no more tries: 'unsupported' (an older backend without the route: use the
//                                     page's periodic refresh instead), 'gone' (no longer this doctor's patient),
//                                     'signed_out'
// A stream the server ends normally (it does after 25 minutes, so a token is never used long after it expires) is
// opened again at once with a fresh token.
import { CONFIG } from '../config.js';
import { getIdToken } from './auth.js';

const DELAYS = [1000, 2000, 5000, 10000, 15000];

// Splits server-sent events text into { event, data } (pure: tested)
export function parseEvents(buffer) {
  const out = [], parts = buffer.split(/\r?\n\r?\n/), rest = parts.pop();
  for (const block of parts) {
    let event = 'message', data = '', any = false;
    for (const line of block.split(/\r?\n/)) {
      if (!line || line.startsWith(':')) continue;
      const i = line.indexOf(':'), k = i < 0 ? line : line.slice(0, i), v = i < 0 ? '' : line.slice(i + 1).replace(/^ /, '');
      if (k === 'event') { event = v; any = true; } else if (k === 'data') { data += (data ? '\n' : '') + v; any = true; }
    }
    if (any) out.push({ event, data });
  }
  return { events: out, rest };
}

export function openChatStream(pid, handlers = {}, opts = {}) {
  return openStream(() => `/patients/${pid}/chat/stream`, handlers, opts);
}

// The doctor's inbox (every page, js/ui/layout.js): GET /chat/inbox/stream, new messages of ALL the doctor's linked
// patients, each with its patient number { pid, id, who, text, at }. since() (Unix seconds) is asked at each
// connection: the backend first sends what was stored from then on, so nothing is missed while (re)connecting.
export function openInboxStream(since, handlers = {}, opts = {}) {
  return openStream(() => { const s = since(); return '/chat/inbox/stream' + (s ? `?since=${Math.floor(s)}` : ''); }, handlers, opts);
}

// Any of the backend's event streams: path() is the address under the API, asked again at each connection
export function openStream(path, { onMessage, onOpen, onDown, onEnd } = {}, { fetchFn = globalThis.fetch, win = globalThis } = {}) {
  let closed = false, ctrl = null, tries = 0, timer = null, opened = false, waiting = false;
  const end = reason => { if (closed) return; closed = true; clearTimeout(timer); onEnd?.(reason); };
  function retry() {
    if (closed) return;
    onDown?.();
    waiting = true;
    timer = setTimeout(() => { waiting = false; connect(); }, DELAYS[Math.min(tries++, DELAYS.length - 1)]);
  }
  async function connect() {
    if (closed) return;
    ctrl = new AbortController();
    let res;
    try {
      const token = await getIdToken();
      if (!token) return end('signed_out');
      res = await fetchFn(`${CONFIG.apiBaseUrl}${path()}`, { headers: { Authorization: `Bearer ${token}`, Accept: 'text/event-stream' }, signal: ctrl.signal, cache: 'no-store' });
    } catch (e) { return closed ? undefined : retry(); }
    if (res.status === 404) {
      const detail = await res.json().then(b => b?.detail, () => null);
      return end(detail === 'Not Found' ? 'unsupported' : 'gone');
    }
    if (res.status === 401 || res.status === 403) return end('signed_out');
    if (res.status === 501) return end('unsupported');   // this database cannot run it (the backend says so)
    if (!res.ok || !res.body) return retry();
    tries = 0;
    onOpen?.(opened);
    opened = true;
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = '';
    try {
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const { events, rest } = parseEvents(buf);
        buf = rest;
        for (const e of events) {
          if (e.event === 'end') return end('gone');
          if (e.event === 'message') { try { onMessage?.(JSON.parse(e.data)); } catch { /* one bad event never stops the stream */ } }
        }
      }
    } catch (e) { return closed ? undefined : retry(); }
    // the server ended the stream normally: open it again at once (a fresh token)
    if (!closed) { timer = setTimeout(connect, 300); }
  }
  const online = () => { if (waiting && !closed) { clearTimeout(timer); waiting = false; connect(); } };
  win.addEventListener?.('online', online);
  connect();
  return { close() { closed = true; clearTimeout(timer); ctrl?.abort(); win.removeEventListener?.('online', online); } };
}
