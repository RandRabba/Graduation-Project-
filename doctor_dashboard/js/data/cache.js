// Short-lived copy of the backend's page data, so moving between dashboard pages doesn't reload everything.
//
// What: the result of loadFromApi (js/data/http.js: the doctor, the linked patients and their records), kept in this
// browser TAB only (sessionStorage: gone when the tab closes, never shared with another tab), for at most CACHE_TTL
// (30 seconds). It is used only to DISPLAY data; every change is still sent to the backend.
// Whose: each copy is bound to the Firebase uid of the signed-in doctor (read from the ID token). A copy saved for
// another uid is never used and is deleted.
// When it is used (js/data/api.js): only after this tab's Firebase session gave a valid ID token (getIdToken, which
// refreshes it with Firebase when needed). Signed out, an invalid session or another account: no copy is shown.
// When it is dropped (clearCache): sign-in and sign-out (js/data/auth.js), an invalid session (the refresh is
// refused), any 401 from the backend, and before and after EVERY write sent to the backend (any POST, PUT or DELETE
// in js/data/http.js, successful or not), so the next page reads fresh data. Expired copies are deleted when read.
// Never in the copy: SOS calls (api.js asks the backend for them on every page), and the Notifications page and the
// chat's 15-second refresh read everything fresh.
// Consequence: other data changed elsewhere (the Patient App or the Caregiver App: new readings, meals, requests,
// messages) can take up to 30 seconds to show on the other pages. The doctor's own changes show at once.
import { session } from '../core/storage.js';

export const CACHE_KEY = 'dms-api-cache';
export const CACHE_TTL = 30_000;

// The copy for this uid, or null (none, expired, another account, or damaged). Anything unusable is deleted.
export function readCache(uid, nowMs = Date.now()) {
  const c = session.get(CACHE_KEY, null);
  if (!c) return null;
  const ok = typeof uid === 'string' && uid !== '' && c.uid === uid && Number.isFinite(c.at) && c.at <= nowMs
    && nowMs - c.at < CACHE_TTL && c.data && typeof c.data === 'object';
  if (!ok) { clearCache(); return null; }
  return c.data;
}
// The copy for this uid with the time it was saved ({ data, at }), or null; the same checks as readCache
export function readCacheEntry(uid, nowMs = Date.now()) {
  const data = readCache(uid, nowMs);
  return data ? { data, at: session.get(CACHE_KEY, null)?.at ?? nowMs } : null;
}
// Kept only with a uid. A copy too big for the browser's storage is simply not kept.
export function writeCache(uid, data, nowMs = Date.now()) {
  if (typeof uid !== 'string' || uid === '') return;
  session.set(CACHE_KEY, { uid, at: nowMs, data });
}
export function clearCache() { session.set(CACHE_KEY, undefined); }
