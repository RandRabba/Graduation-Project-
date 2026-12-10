// Data service: the only module pages use to read or change data.
// Today it reads the local mock data and keeps the doctor's actions in the browser (js/core/storage.js).
// With CONFIG.dataSource = 'api' it loads from FastAPI (js/data/http.js) and sends the actions there.
// Either way the raw data goes through the same enrichment (classification, status, treatment, flags,
// notifications), so every page shows the same numbers.
//
// NOT FUNCTIONAL YET (needs the backend): secure sign-in, synchronization with the Patient App
// (prescriptions, reminders, messages), and storing the doctor's actions anywhere but this browser tab.
import { CONFIG } from '../config.js';
import { LANG, t, iso } from '../core/i18n.js';
import { local, getScenario, setScenario, state, updateState } from '../core/storage.js';
import { DAY, now } from '../core/time.js';
import { targets, cleanReadings, overallStatus, autoReports, reminderStatus, deriveAlerts, overviewStats, impactOf, STATUSES, ALERT_DAYS } from '../core/clinical.js';
import { deriveRegimen, syncPayload, treatmentKind, TIMING } from '../core/medications.js';
import { PROTOCOLS, protocolOf, effectiveTargets, defaultProtocolId } from '../core/protocols.js';
import { interventionFlags } from '../core/analytics.js';
import { buildNotifications } from '../core/notify.js';
import { buildSampleData } from './mock/sample-data.js';
import { buildDemoData, demoReviewed } from './mock/demo-patients.js';
import { http, loadFromApi, loadSos } from './http.js';
import { getIdToken, tokenUid, currentUid, redirectToLogin } from './auth.js';
import { readCache, writeCache } from './cache.js';
import { makeLinkCode, LINK_CODE_RE } from '../core/linkcode.js';
import { visiblePatients, redeemCode } from '../core/linking.js';

const MOCK = CONFIG.dataSource !== 'api';
export const TEST_ON = MOCK && CONFIG.testMode;
// True when the data comes from the FastAPI backend and the doctor signs in (js/data/auth.js)
export const API_MODE = !MOCK;
// True when the Patient App receives the treatment (the backend copies the prescriptions where the app reads them)
export const SYNC_READY = !MOCK;

// Test data (internal, for development and testing only). Default: the three demo patients Sobhi, Soso and Fofo
// (data/mock/demo-patients.js). ?demo=all|ok|ctrl|crit|new on any page switches to one of the detailed single-patient
// scenarios (data/mock/sample-data.js); ?demo=demo switches back.
// There is no visible selector; the interface shows only a small "Demo" indicator while sample data is loaded.
if (TEST_ON) { const d = new URLSearchParams(location.search).get('demo'); if (d) setScenario(d); }

let raw = null;
async function dataset() {
  if (raw) return raw;
  const scn = getScenario();
  if (MOCK) raw = !TEST_ON ? { patients: {} } : scn === 'demo' ? buildDemoData({ lang: LANG }) : buildSampleData({ lang: LANG, scenario: scn });
  else raw = await apiDataset();
  return raw;
}
// Backend data for this page: the copy another page of this tab loaded less than 30 seconds ago (data/cache.js), or a
// fresh load. The copy is used only after this tab's Firebase session gives a valid ID token (refreshed with Firebase
// when needed) for the SAME uid that loaded it; without one the doctor goes to the login page and nothing is shown.
// SOS calls are safety-critical, so they are never taken from the copy: the copy is saved without them, and a page
// that uses the copy asks the backend for every patient's SOS calls (once per page load: the result is kept in `raw`).
// If that fails the page fails to load, as a fresh load would; it never shows older SOS data instead.
// useFreshData(): the page ignores the copy and loads everything fresh (Notifications page).
let freshOnly = false;
export function useFreshData() { freshOnly = true; }
const withoutSos = ({ sos, ...rest }) => rest;
async function apiDataset() {
  const token = await getIdToken();
  if (!token) return redirectToLogin();
  const uid = tokenUid(token);
  const kept = uid && !freshOnly ? readCache(uid) : null;
  if (kept) return { ...kept, sos: await loadSos(Object.keys(kept.patients ?? {})) };
  const fresh = await loadFromApi();
  // Kept only if the same account is still signed in now that the data has arrived
  const after = await getIdToken();
  if (uid && after && tokenUid(after) === uid) writeCache(uid, withoutSos(fresh));
  return fresh;
}

// ===== Patients =====
// Enriched patient: registration data + consultations, regimen (prescriptions), protocol and targets,
// readings (classified, newest first), meals, doses, alerts, requests, reports, status, follow-up and flags
let patientsCache = null;
// Review state that comes with the data (test data: demoReviewed in data/mock/demo-patients.js; the backend will
// send its own). It covers only notifications generated from the source data, never ones the doctor's actions create.
let sourceReviewed = {};
// Only patients linked to this doctor through a code are visible (core/linking.js visiblePatients). Mock mode keeps
// the full test pool and reads the linked state from each record's linkedAt plus this browser's 'dms-linked'
// record { id: linkedAt } (written by the demo redeem below). API mode: unchanged, the backend returns only the
// patients linked to this doctor. Every page reads patients through here, so an unlinked id is "not found" everywhere
const LINKED_KEY = 'dms-linked';
const linkedStore = () => { const v = local.get(LINKED_KEY, {}); return v && typeof v === 'object' ? v : {}; };
export async function getPatients() {
  if (patientsCache) return patientsCache;
  const d0 = await dataset(), d = { ...d0, patients: visiblePatients(d0.patients, linkedStore(), { api: !MOCK }) };
  patientsCache = enrich(d, state());
  if (TEST_ON && getScenario() === 'demo') {
    const src = enrich(d, EMPTY_STATE);
    sourceReviewed = demoReviewed(Object.values(src).flatMap(p => buildNotifications(p, d.chat?.[p.id] ?? [])), now());
  }
  return patientsCache;
}
const EMPTY_STATE = { ack: {}, repSeen: {}, chat: {}, ins: {}, rem: [], remdel: [], cons: {} };
function enrich(d, s) {
  const out = {}, t0 = now();
  for (const [key, f] of Object.entries(d.patients ?? {})) {
    const id = Number(key);
    const x = { id, age: null, sex: null, reportedType: null, linkedAt: null, status: null, cg: null, focus_day: null, ...f };
    // Clinical record, oldest first. API mode: the backend's consultations only (a saved one is read back, never kept
    // in the browser as well); test data also has the ones documented in this browser
    x.consultations = [...(d.consultations?.[id] ?? []), ...(MOCK ? (s.cons[id] ?? []) : [])].sort((a, b) => a.at - b.at);
    const last = x.consultations.at(-1) ?? null;
    x.initial = x.consultations.find(c => c.kind === 'initial') ?? null;
    x.awaiting = !x.initial;
    // Diabetes type, protocol and targets come from the latest consultation; before it, the type is self-reported
    const lastDx = [...x.consultations].reverse().find(c => c.dx?.type)?.dx ?? null;
    x.dx = lastDx;
    x.type = lastDx?.type ?? null;
    x.typeConfirmed = !!lastDx?.type;
    const lastProt = [...x.consultations].reverse().find(c => c.protocol);
    x.protocolId = PROTOCOLS[lastProt?.protocol] ? lastProt.protocol : defaultProtocolId(x.type ?? x.reportedType);
    x.indivTargets = [...x.consultations].reverse().find(c => c.targets)?.targets ?? null;
    x.targets = effectiveTargets(protocolOf(x), x.indivTargets);
    x.regimen = deriveRegimen(x.consultations, t0);
    x.treat = treatmentKind(x.regimen.active);
    x.followUp = last?.followUp?.at ? { ...last.followUp, cid: last.id } : null;
    x.labs = x.consultations.flatMap(c => (c.labs ?? []).map(l => ({ ...l, cid: c.id }))).sort((a, b) => a.at - b.at);

    x.readings = cleanReadings(d.readings?.[id] ?? [], targets(x));
    x.meals = (d.meals?.[id] ?? []).map(m => ({ ...m, imp: m.imp ?? (Number.isFinite(m.after) && Number.isFinite(m.before) ? impactOf(m.after - m.before) : null) }))
      .sort((a, b) => b.at - a.at);
    x.doses = (d.doses?.[id] ?? []).slice().sort((a, b) => a.at - b.at);
    x.requests = d.requests?.[id] ?? [];
    // SOS calls the patient sent: [{ id, at, note, notified, seen }] (API mode; test data has none)
    x.sos = d.sos?.[id] ?? [];
    // Alerts from the backend, otherwise derived from the readings with the same rule
    x.alerts = d.alerts?.[id] ?? deriveAlerts(x.readings, x, t0 - ALERT_DAYS * DAY);
    // API mode: the backend's instructions only (the Patient App shows the same ones); test data also keeps this tab's
    x.ins = MOCK ? [...(s.ins[id] ?? []), ...(d.ins?.[id] ?? [])] : (d.ins?.[id] ?? []);
    // Overall status: normal / controlled / critical only. From the backend when it sends one; otherwise
    // calculated from the readings. Test data never sends a status, so it is always calculated
    const st = ['high', 'low'].includes(x.status) ? 'ctrl' : x.status;
    x.statusSrc = STATUSES.includes(st) ? 'backend' : 'calc';
    x.status = STATUSES.includes(st) ? st : overallStatus(x, x.readings);
    x.reports = autoReports(x.readings);
    x.ov = overviewStats(x);
    x.flags = interventionFlags(x, t0);
    out[id] = x;
  }
  return out;
}
export const firstPatientId = ps => Number(Object.keys(ps)[0] ?? 0) || null;

// ===== Glucose readings of one patient over a longer period (patient file: Health trends, Glucose curve) =====
// getPatients() keeps the newest 500 readings of each patient (the backend's default), enough for the 14-day pages;
// 3 months of readings can be more. This asks the backend for every reading since `since` (Unix seconds), up to
// READINGS_MAX, for this patient only (the same linked-patient route, so another doctor's patient is still 404).
// Answers { readings (classified, newest first), partial, oldest }: partial is true when the backend sent READINGS_MAX
// readings, so older ones may be missing; every reading from `oldest` on is complete (newest first, nothing skipped).
// Test data: the readings the dataset already has, never partial.
export const READINGS_MAX = 2000;
const readingsPath = (pid, since) => `/patients/${pid}/readings?since=${Math.max(0, Math.floor(since))}&limit=${READINGS_MAX}`;
// Starts the readings request now, while the page data is still loading (patient.html opened on Glucose Monitoring),
// so the two run in parallel. The same request with the same checks (the token; the backend answers only for a patient
// linked to this doctor). Returns a handle for getReadings, or null in demo mode; an error is kept for getReadings to
// report, never thrown here.
export function prefetchReadings(pid, since) {
  if (MOCK || !Number.isInteger(pid) || pid < 1) return null;
  const pending = http.get(readingsPath(pid, since)).then(value => ({ value }), error => ({ error }));
  return { pid, since, pending };
}
// pre: a handle from prefetchReadings for the same patient and period, used instead of a new request
export async function getReadings(pid, since, pre = null) {
  const early = pre && pre.pid === pid && pre.since === since ? pre.pending : null;
  const p = (await getPatients())[pid];
  if (!p) return { readings: [], partial: false, oldest: null };
  if (MOCK) return { readings: p.readings.filter(r => r.at >= since), partial: false, oldest: null };
  let raw;
  if (early) { const r = await early; if (r.error) throw r.error; raw = r.value; }
  else raw = await http.get(readingsPath(pid, since));
  const list = Array.isArray(raw) ? raw : [];
  const partial = list.length >= READINGS_MAX;
  const oldest = list.reduce((m, r) => (Number.isFinite(r?.at) && (m === null || r.at < m) ? r.at : m), null);
  return { readings: cleanReadings(list, targets(p)), partial, oldest: partial ? oldest : null };
}

// ===== Consultations (the only way to change treatment) =====
// Test data: kept in this browser. API mode: the backend stores it (and gives it its id), then the treatment is sent
// to the Patient App. A failed send does not undo the save: the answer says `synced: false`, and the Medications tab
// can send again. Answers the saved consultation with `synced`.
export async function addConsultation(pid, c) {
  if (MOCK) {
    const rec = { id: 'c' + Date.now().toString(36), ...c };
    updateState(s => { (s.cons[pid] ??= []).push(rec); });
    return { ...rec, synced: false };
  }
  const rec = await http.post(`/patients/${pid}/consultations`, c);
  let synced = false;
  if ((c.meds ?? []).some(m => m.act !== 'continue')) {
    try { await syncPrescriptions(pid); synced = true; } catch { /* the saved consultation stands; see the note above */ }
  }
  return { ...rec, synced };
}

// API mode: send the Patient App every prescription version worked out from the saved consultations (the same
// deriveRegimen the dashboard shows). The backend replaces a version sent again, so this can be repeated safely.
// Answers how many versions were sent.
export async function syncPrescriptions(pid) {
  if (MOCK) return 0;
  const { versions } = deriveRegimen(await http.get(`/patients/${pid}/consultations`));
  await http.post(`/patients/${pid}/prescriptions/sync`, versions.map(v => syncPayload(pid, v)));
  return versions.length;
}

// ===== Notifications (glucose alerts, requests, messages, treatment updates, follow-ups, adherence) =====
export const isAcked = (pid, nid) => state().ack[pid]?.[nid] ?? sourceReviewed[pid]?.[nid] ?? null;
export async function ackNotification(pid, nid) {
  if (!MOCK) await http.post(`/patients/${pid}/notifications/${encodeURIComponent(nid)}/ack`);
  updateState(s => { (s.ack[pid] ??= {})[nid] = now(); });
}
export const ackAlert = ackNotification;
// Every notification, with `ack` = time reviewed (by the doctor, or handled by a reply / consultation)
export async function getNotifications() {
  const ps = await getPatients(), out = [];
  for (const p of Object.values(ps)) {
    for (const n of buildNotifications(p, await getChat(p.id))) out.push({ ...n, ack: isAcked(p.id, n.id) ?? n.auto ?? null });
  }
  return out.sort((a, b) => b.at - a.at);
}
export async function openNotifications() { return (await getNotifications()).filter(n => !n.ack).length; }

// ===== Reports =====
export const reportSeen = (pid, r) => !!state().repSeen[pid]?.[r.id];
export async function markReportSeen(pid, rid) {
  if (!MOCK) await http.post(`/patients/${pid}/reports/${rid}/seen`);
  updateState(s => { (s.repSeen[pid] ??= {})[rid] = now(); });
}
export async function newReports() {
  let n = 0;
  for (const p of Object.values(await getPatients())) for (const r of p.reports) if (!reportSeen(p.id, r)) n++;
  return n;
}

// ===== Instructions and chat =====
export async function addInstruction(pid, text) {
  if (!MOCK) { await http.post(`/patients/${pid}/instructions`, { text }); return; }   // the page reloads and reads it back
  updateState(s => { (s.ins[pid] ??= []).unshift([text, now()]); });
}
// API mode: the conversation is the backend's (GET / POST /patients/{id}/chat, shared with the Patient App); nothing is
// kept in this browser, so a message is never shown twice. Mock mode: test data plus the messages written in this browser
export async function getChat(pid) {
  const d = await dataset();
  return MOCK ? [...(d.chat?.[pid] ?? []), ...(state().chat[pid] ?? [])] : (d.chat?.[pid] ?? []);
}
export async function sendMessage(pid, text) {
  if (!MOCK) { await http.post(`/patients/${pid}/chat`, { text }); return; }
  updateState(s => { (s.chat[pid] ??= []).push(['doctor', text, now()]); });
}

// ===== Reminders =====
// Glucose-check and custom reminders from the source and the doctor, plus reminders built from the data:
// medication reminders from the active prescriptions (next dose, and the last 24 hours from the dose log)
// and the planned follow-up visit
function derivedReminders(p) {
  const out = [], t0 = now();
  for (const v of p.regimen.active) {
    if (v.freq === 'as_needed') continue;
    for (const slot of v.timing) {
      const [hh, mm] = TIMING[slot].split(':').map(Number), dt = new Date(); dt.setHours(hh, mm, 0, 0);
      let at = Math.floor(dt / 1000); if (at <= t0) at += DAY;
      out.push({ id: `rx-${v.id}-${slot}`, pid: p.id, type: 'med', title: `${iso(v.drug)} ${iso(v.dose + ' ' + t('unit.' + v.unit))} · ${t('timing.' + slot)}`,
        at, rep: v.freq === 'weekly' ? 'weekly' : 'daily', src: 'prescription', st: 'up' });
    }
  }
  for (const d of p.doses.filter(x => x.at > t0 - DAY && x.at <= t0)) {
    const v = p.regimen.versions.find(x => x.id === d.ver);
    if (v) out.push({ id: `dose-${d.ver}-${d.at}`, pid: p.id, type: 'med', title: `${iso(v.drug)} ${iso(v.dose + ' ' + t('unit.' + v.unit))} · ${t('timing.' + d.slot)}`,
      at: d.at, rep: 'daily', src: 'prescription', st: d.taken ? 'done' : 'missed' });
  }
  if (p.followUp && p.followUp.at > t0) out.push({ id: `visit-${p.followUp.cid}`, pid: p.id, type: 'visit', title: t('rem.visit_title'), at: p.followUp.at, rep: 'once', src: 'doctor', st: 'up' });
  return out;
}
// API mode: the doctor's own reminders come only from the backend (GET /reminders, stored where the Patient App reads
// them); nothing kept in this browser is added, so a reminder never shows twice. Demo data: the browser's list as before
export async function getReminders() {
  const d = await dataset(), s = state(), ps = await getPatients();
  return [...(d.reminders ?? []), ...(MOCK ? s.rem : []), ...Object.values(ps).flatMap(derivedReminders)]
    .filter(x => !(MOCK && s.remdel.includes(x.id)) && ps[x.pid])
    .map(x => ({ ...x, st: reminderStatus(x) }))
    .sort((a, b) => a.at - b.at);
}
export async function missedReminders() { return (await getReminders()).filter(r => r.st === 'missed').length; }
// API mode: POST /patients/{pid}/reminders stores it for the Patient App and answers with the stored reminder; the list
// shows it after the page reloads (the write drops the cached page data). A failure rejects; nothing is kept locally.
export async function addReminder(r) {
  if (!MOCK) {
    const { pid, type, title, at, rep, notes } = r;
    return http.post(`/patients/${pid}/reminders`, { type, title, at, rep, ...(notes ? { notes } : {}) });
  }
  const rem = { id: 'r' + Date.now().toString(36), src: 'doctor', st: 'up', ...r };
  updateState(s => { s.rem.push(rem); });
  return rem;
}
// The doctor can delete only the reminders she created by hand (not prescription or visit reminders)
export async function deleteReminder(id) {
  const r = (await getReminders()).find(x => x.id === id && x.src === 'doctor' && x.type !== 'visit');
  if (!r) return;
  if (!MOCK) { await http.del(`/patients/${r.pid}/reminders/${encodeURIComponent(id)}`); return; }
  updateState(s => { s.remdel.push(id); });
}

// ===== Sign-in state (mock mode) =====
// Mock mode has no accounts: the doctor is SIGNED IN by default; only "Log out" sets a signed-out flag in this
// browser, and the "Sign in" button on login.html clears it. Signing out keeps everything else stored in the browser
// (patients, link codes, drafts, saved consultations).
// API mode does not use these: the real sign-in is js/data/auth.js (Firebase email + password, token in this tab);
// "Log out" (ui/layout.js) and Profile > Security > Sign out call its signOut, and http.js sends the token.
const SIGNED_OUT = 'dms-signed-out';
export function isSignedOut() { return MOCK && local.get(SIGNED_OUT, false) === true; }
export async function signOut() { local.set(SIGNED_OUT, true); }
export async function signIn() { local.set(SIGNED_OUT, undefined); }

// ===== Doctor identity, profile and preferences =====
// Identity (name, email) is never the browser's: with the backend it is the signed-in account, GET /doctor, which
// loadFromApi fetches together with the first page data (raw.doctor), so no page makes a second request for it.
// Before that data arrives the name is empty: no other name is ever shown in its place. Demo data shows a neutral
// "Demo doctor". Neither mode lets the profile change them, and they are never read from or written to 'dms-doctor'.
// What stays in this browser: the local profile fields (specialty, hospital, phone, location) and the preferences
// (glucose unit, notifications, photo); the language is 'dms-lang' (core/i18n.js). Demo data keeps them in
// 'dms-doctor'; with the backend each account has its own entry, 'dms-doctor@<uid>', so a field shows only if this
// doctor typed it here (never a demo value, never another account's, never a built-in default).
export const DOC_KEY = 'dms-doctor';
export const IDENTITY = ['name', 'email'];
const DOC_DEFAULT = { spec: '', hosp: '', phone: '', loc: '', joined: null, status: null,
  unit: 'mg/dL', notif: { crit: 1, msg: 1, rem: 1, req: 1, fu: 1, email: 0 }, photo: MOCK ? 'default' : null, pw: null };
// The bundled picture is part of the demo only; with the backend a doctor without an uploaded photo shows initials
export const DEFAULT_PHOTO = 'assets/img/doctor.png';
const withoutIdentity = o => Object.fromEntries(Object.entries(o && typeof o === 'object' ? o : {}).filter(([k]) => !IDENTITY.includes(k)));
const docKey = () => { if (MOCK) return DOC_KEY; const uid = currentUid(); return uid ? `${DOC_KEY}@${uid}` : null; };
const storedDoctor = () => { const k = docKey(); return k ? withoutIdentity(local.get(k, {})) : {}; };
// The specialization is only what the doctor typed: the account role ("doctor") is never shown as one
const noRoleAsSpec = d => (/^\s*doctor\s*$/i.test(String(d.spec ?? '')) ? { ...d, spec: '' } : d);
// Once per page load: an older version kept an edited name and email in 'dms-doctor'; drop them (never used)
{ const s = local.get(DOC_KEY, null); if (s && typeof s === 'object' && IDENTITY.some(k => k in s)) local.set(DOC_KEY, withoutIdentity(s)); }
const identity = () => (MOCK ? { name: t('demo.doctor'), email: '' } : { name: raw?.doctor?.name ?? '', email: raw?.doctor?.email ?? '' });
// Reading has no side effect: nothing is written here
export function getDoctor() { return noRoleAsSpec({ ...DOC_DEFAULT, ...storedDoctor(), ...identity(), lang: LANG }); }
export async function saveDoctor(fields) {
  // TODO(backend): store the profile with PUT /doctor (not implemented yet); until then it stays in this browser
  const k = docKey();
  if (k) local.set(k, { ...storedDoctor(), ...withoutIdentity(fields) });
}
export function docPhoto(d = getDoctor()) { return d.photo === 'default' ? (MOCK ? DEFAULT_PHOTO : '') : (d.photo || ''); }

// ===== Patient linking: one link code per patient =====
// The doctor creates a code for ONE specific patient and gives it to them; the patient types it in the Patient App
// and is then linked to the doctor (previous readings become visible, status "Awaiting initial consultation").
// A code is single-use (once a Patient App account redeems it, it is bound to that account and nobody else can use
// it) and has no expiry. The doctor can cancel a code that has not been used.
// API mode: the backend generates and stores the codes (POST / GET / DELETE /doctor/link-codes, see http.js).
// Redeeming happens in the backend's POST /link-codes/redeem, called with the patient's own token, which binds the
// code to that patient account and marks it used (st: 'used', usedAt). The dashboard never redeems a code.
// Mock mode: codes are kept in this browser (localStorage 'dms-link-codes'); only the console helper dmsLinkNext
// (demoRedeemLinkCode, below) can simulate the patient typing one.
// The label is the doctor's own reference and is never sent to the Patient App.
// Code record: { id, label, code, at (created), st: 'pending' | 'used', usedAt }
export { LINK_CODE_RE };
export const LINK_DEMO = MOCK;
const LC_KEY = 'dms-link-codes', LC_LABEL_MAX = 60;
const lcValid = c => !!c && LINK_CODE_RE.test(String(c.code ?? '')) && ['pending', 'used'].includes(c.st);
const lcStored = () => (local.get(LC_KEY, []) ?? []).filter(lcValid);
const lcId = () => 'lc-' + Array.from(globalThis.crypto.getRandomValues(new Uint8Array(6)), b => b.toString(16).padStart(2, '0')).join('');
export async function createLinkCode(label) {
  // Optional: an empty label is stored as '' (the page shows "Unnamed"); the code is always generated, never typed
  const lb = String(label ?? '').trim().slice(0, LC_LABEL_MAX);
  if (!MOCK) {
    const c = await http.post('/doctor/link-codes', { label: lb });
    if (!lcValid(c)) throw new Error('link code: invalid response');
    return c;
  }
  const all = lcStored();
  const c = { id: lcId(), label: lb, code: makeLinkCode(undefined, all.map(x => x.code)), at: now(), st: 'pending', usedAt: null };
  local.set(LC_KEY, [c, ...all]);
  return c;
}
// All codes of this doctor (pending and used), newest first
export async function listLinkCodes() {
  const list = MOCK ? lcStored() : ((await http.get('/doctor/link-codes')) ?? []);
  return list.filter(lcValid).sort((a, b) => b.at - a.at);
}
// Cancel a code that has not been used. A used code is bound to a patient account and cannot be cancelled here
export async function cancelLinkCode(id) {
  const c = (await listLinkCodes()).find(x => x.id === id);
  if (!c || c.st !== 'pending') return false;
  if (!MOCK) await http.del(`/doctor/link-codes/${encodeURIComponent(id)}`);
  else local.set(LC_KEY, lcStored().filter(x => x.id !== id));
  return true;
}
// Demo only (mock mode, LINK_DEMO): simulate the patient typing a pending code in the Patient App. The code becomes
// used and the next unlinked test patient is linked now (recorded in 'dms-linked'), so it appears with the status
// "Awaiting initial consultation". Never available with the backend: there, only the Patient App redeems codes.
// Returns { pid, name } or { error: 'none' | 'code' }
export async function demoRedeemLinkCode(id) {
  if (!MOCK) throw new Error('demo only');
  const r = redeemCode(lcStored(), (await dataset()).patients, linkedStore(), id, now());
  if (r.error) return r;
  local.set(LC_KEY, r.codes); local.set(LINKED_KEY, r.linked); patientsCache = null;
  return { pid: r.pid, name: (await getPatients())[r.pid]?.name ?? '' };
}
// Testing the link flow without the backend (mock mode only; nothing in the interface): in the browser console,
//   dmsLinkNext('DMS-XXXX-XXXX-XX')   or   dmsLinkNext()   (the newest pending code)
// redeems a pending code as if the patient had typed it, links the next unlinked test patient, and fires the window
// event 'dms-linked' so an open My Patients page refreshes. Not defined in API mode. Reset: README.
if (MOCK) globalThis.dmsLinkNext = async (codeOrId) => {
  const pend = (await listLinkCodes()).filter(c => c.st === 'pending'), k = String(codeOrId ?? '').trim().toUpperCase();
  const c = codeOrId == null ? pend[0] : pend.find(x => x.id === String(codeOrId).trim() || x.code === k);
  if (!c) { console.warn('dmsLinkNext: no such pending code'); return { error: 'code' }; }
  const r = await demoRedeemLinkCode(c.id);
  if (r.error) console.warn(r.error === 'none' ? 'dmsLinkNext: every test patient is already linked' : 'dmsLinkNext: code not pending');
  else { console.info(`dmsLinkNext: ${c.code} used, patient ${r.pid} (${r.name}) linked`); dispatchEvent(new CustomEvent('dms-linked', { detail: { codeId: c.id, pid: r.pid } })); }
  return r;
};
