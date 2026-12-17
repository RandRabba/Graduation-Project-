// Doctor sign-in for the FastAPI backend (used only when CONFIG.dataSource === 'api').
//
// The doctor signs in with the same Firebase account system as the apps. This module talks to Firebase's two public
// REST endpoints (no SDK to install), keeps the tokens in sessionStorage (this tab only, gone when it closes) and
// gives http.js a valid ID token for the `Authorization: Bearer …` header. The backend checks the token and that the
// account is a doctor (backend/app/auth); nothing is trusted from the browser.
import { CONFIG } from '../config.js';
import { session } from '../core/storage.js';
import { clearCache } from './cache.js';

const KEY = 'dms-auth';
const SIGN_IN_URL = 'https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword';
const REFRESH_URL = 'https://securetoken.googleapis.com/v1/token';
const EARLY = 60_000;   // refresh a minute before the token expires

// A sign-in problem. code: INVALID_LOGIN_CREDENTIALS | TOO_MANY_ATTEMPTS_TRY_LATER | USER_DISABLED | INVALID_EMAIL |
// NETWORK | OTHER. The login page turns the code into a message.
export class AuthError extends Error {
  constructor(code) { super(code); this.code = code; }
}

const saved = () => session.get(KEY, null);
const save = (idToken, refreshToken, expiresInSeconds) =>
  session.set(KEY, { idToken, refreshToken, exp: Date.now() + Number(expiresInSeconds) * 1000 });

export const isSignedIn = () => !!saved()?.refreshToken;
// Signing out (the button, a refused refresh, a 401 in http.js) also drops the cached page data (data/cache.js)
export function signOut() { session.set(KEY, undefined); clearCache(); }

// The Firebase uid inside an ID token (its `user_id` / `sub` claim), or null. Read only to bind the cached page data
// to the account that loaded it; it is not a check of the token (the backend verifies every token it receives).
// The uid of the account signed in in this tab (from its saved ID token), or null
export const currentUid = () => tokenUid(saved()?.idToken);
export function tokenUid(token) {
  try {
    const part = String(token).split('.')[1];
    if (!part) return null;
    const json = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(part.replace(/-/g, '+').replace(/_/g, '/')), ch => ch.charCodeAt(0))));
    const uid = json.user_id ?? json.sub;
    return typeof uid === 'string' && uid !== '' ? uid : null;
  } catch (e) { return null; }
}

async function post(url, init) {
  let res;
  try { res = await fetch(`${url}?key=${encodeURIComponent(CONFIG.firebaseApiKey)}`, { method: 'POST', ...init }); }
  catch (e) { throw new AuthError('NETWORK'); }
  const body = await res.json().catch(() => ({}));
  return { ok: res.ok, status: res.status, body };
}

export async function signIn(email, password) {
  clearCache();   // a new sign-in never sees data cached for the previous one
  const r = await post(SIGN_IN_URL, {
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: String(email).trim(), password, returnSecureToken: true }),
  });
  if (!r.ok) {
    const code = String(r.body?.error?.message ?? '').split(' ')[0];   // e.g. "TOO_MANY_ATTEMPTS_TRY_LATER : Access to…"
    throw new AuthError(['INVALID_LOGIN_CREDENTIALS', 'TOO_MANY_ATTEMPTS_TRY_LATER', 'USER_DISABLED', 'INVALID_EMAIL'].includes(code) ? code : 'OTHER');
  }
  save(r.body.idToken, r.body.refreshToken, r.body.expiresIn);
}

let refreshing = null;   // one refresh at a time, shared by requests that start together
async function refresh(refreshToken) {
  const r = await post(REFRESH_URL, {
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ grant_type: 'refresh_token', refresh_token: refreshToken }).toString(),
  });
  if (!r.ok) {
    // The sign-in is no longer valid (disabled account, revoked session): sign in again. Anything else is left alone.
    if (r.status === 400) { signOut(); return null; }
    throw new AuthError('OTHER');
  }
  save(r.body.id_token, r.body.refresh_token, r.body.expires_in);
  return r.body.id_token;
}

// A token that is valid now, or null when the doctor has to sign in. Throws AuthError('NETWORK') when Firebase cannot
// be reached, so a lost connection is not mistaken for a signed-out doctor.
export async function getIdToken() {
  const s = saved();
  if (!s?.refreshToken) return null;
  if (s.idToken && s.exp - EARLY > Date.now()) return s.idToken;
  refreshing ??= refresh(s.refreshToken).finally(() => { refreshing = null; });
  return refreshing;
}

// ===== Account security (Profile > Security): password and sign-in email, with Firebase Authentication =====
// Both first confirm the CURRENT password (a fresh sign-in of the same account: Firebase asks for a recent sign-in
// before such changes), so a tab left open is not enough to take over the account. Passwords are only sent to
// Firebase Authentication; they are never stored anywhere (not in this browser, not in the backend or Firestore).
const UPDATE_URL = 'https://identitytoolkit.googleapis.com/v1/accounts:update';
const OOB_URL = 'https://identitytoolkit.googleapis.com/v1/accounts:sendOobCode';
const tokenClaim = (token, k) => { try { return JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(String(token).split('.')[1].replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0))))[k] ?? null; } catch (e) { return null; } };
export const currentEmail = () => tokenClaim(saved()?.idToken, 'email');
const codeOf = r => String(r.body?.error?.message ?? '').split(' ')[0].split(':')[0];
// Signs in again with the current password; answers a fresh ID token of the SAME account, or throws AuthError
// (INVALID_LOGIN_CREDENTIALS: wrong password; SESSION: not signed in / another account; NETWORK; OTHER)
async function reauthenticate(password) {
  const email = currentEmail(), uid = currentUid();
  if (!email || !uid) throw new AuthError('SESSION');
  const r = await post(SIGN_IN_URL, { headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password, returnSecureToken: true }) });
  if (!r.ok) {
    const c = codeOf(r);
    throw new AuthError(['INVALID_LOGIN_CREDENTIALS', 'INVALID_PASSWORD', 'TOO_MANY_ATTEMPTS_TRY_LATER', 'USER_DISABLED'].includes(c) ? (c === 'INVALID_PASSWORD' ? 'INVALID_LOGIN_CREDENTIALS' : c) : 'OTHER');
  }
  if (r.body.localId !== uid) throw new AuthError('SESSION');
  save(r.body.idToken, r.body.refreshToken, r.body.expiresIn);
  return r.body.idToken;
}
// Changes the password of the signed-in account. Firebase answers new tokens, kept so the doctor stays signed in.
// Errors (AuthError code): INVALID_LOGIN_CREDENTIALS (current password wrong), WEAK_PASSWORD, TOO_MANY_ATTEMPTS_TRY_LATER,
// SESSION (sign in again), NETWORK, OTHER
export async function changePassword(current, next) {
  const idToken = await reauthenticate(current);
  const r = await post(UPDATE_URL, { headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ idToken, password: next, returnSecureToken: true }) });
  if (!r.ok) {
    const c = codeOf(r);
    throw new AuthError(c === 'WEAK_PASSWORD' ? 'WEAK_PASSWORD' : ['CREDENTIAL_TOO_OLD_LOGIN_AGAIN', 'TOKEN_EXPIRED', 'INVALID_ID_TOKEN', 'USER_NOT_FOUND'].includes(c) ? 'SESSION' : c === 'TOO_MANY_ATTEMPTS_TRY_LATER' ? c : 'OTHER');
  }
  if (r.body.idToken && r.body.refreshToken) save(r.body.idToken, r.body.refreshToken, r.body.expiresIn ?? 3600);
}
// Asks Firebase to change the sign-in email: it sends a confirmation link to the NEW address, and the email changes
// only when that link is opened (so a typo or someone else's address can never take over the sign-in). Until then
// the doctor keeps signing in with the current email. Errors: INVALID_LOGIN_CREDENTIALS, EMAIL_EXISTS, INVALID_EMAIL,
// SAME_EMAIL, TOO_MANY_ATTEMPTS_TRY_LATER, SESSION, NETWORK, OTHER
export async function requestEmailChange(current, newEmail) {
  const email = String(newEmail ?? '').trim().toLowerCase();
  if (email === String(currentEmail() ?? '').toLowerCase()) throw new AuthError('SAME_EMAIL');
  const idToken = await reauthenticate(current);
  const r = await post(OOB_URL, { headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ requestType: 'VERIFY_AND_CHANGE_EMAIL', idToken, newEmail: email }) });
  if (!r.ok) {
    const c = codeOf(r);
    throw new AuthError(['EMAIL_EXISTS', 'INVALID_EMAIL', 'TOO_MANY_ATTEMPTS_TRY_LATER'].includes(c) ? c : ['CREDENTIAL_TOO_OLD_LOGIN_AGAIN', 'TOKEN_EXPIRED', 'INVALID_ID_TOKEN'].includes(c) ? 'SESSION' : 'OTHER');
  }
}

// Where to go back to after signing in: a page of this folder only (never another site)
const NEXT_RE = /^[A-Za-z0-9_-]+\.html(\?[^#]*)?(#.*)?$/;
export const safeNext = next => (typeof next === 'string' && NEXT_RE.test(next) ? next : 'index.html');

export function redirectToLogin() {
  const here = location.pathname.split('/').pop() + location.search + location.hash;
  location.replace('login.html' + (NEXT_RE.test(here) && !here.startsWith('login.html') ? `?next=${encodeURIComponent(here)}` : ''));
  return new Promise(() => {});   // the page is leaving: whoever was waiting for data never continues
}

// Every dashboard page (ui/layout.js mount) calls this before drawing anything when the data comes from the backend:
// without a sign-in in this tab it goes to the login page, remembering the page (?next=). The login page itself never
// redirects (it does not use mount, and this checks the page too), so there is no loop. Returns null when the page may
// be drawn, otherwise the never-resolving promise of redirectToLogin.
export const onLoginPage = () => /(^|\/)login\.html$/.test(location.pathname ?? '');
export function requireSignIn() { return isSignedIn() || onLoginPage() ? null : redirectToLogin(); }

// After a successful sign-in: is this account a doctor, and is the backend reachable?
// 'ok' | 'not_doctor' | 'rejected' | 'unreachable'
export async function checkDoctor() {
  const token = await getIdToken();
  if (!token) return 'rejected';
  let res;
  try { res = await fetch(`${CONFIG.apiBaseUrl}/doctor`, { headers: { Authorization: `Bearer ${token}` } }); }
  catch (e) { return 'unreachable'; }
  if (res.ok) return 'ok';
  if (res.status === 403) return 'not_doctor';
  return res.status === 401 ? 'rejected' : 'unreachable';
}
