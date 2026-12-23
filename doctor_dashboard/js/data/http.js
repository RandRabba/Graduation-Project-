// HTTP client for the FastAPI backend (used only when CONFIG.dataSource === 'api').
// Every request carries the signed-in doctor's Firebase ID token (js/data/auth.js). Without one the browser goes to
// login.html; a 401 answer signs the doctor out and goes there too.
//
// The endpoints below are the ones the frontend uses (see backend/README.md for what the backend answers). Not
// implemented by the backend: GET /protocols (the dashboard does not call it; the protocols come from
// core/protocols.js). Every response uses the same data shapes
// as the mock data (js/data/mock/sample-data.js). Timestamps are Unix seconds.
//
//   GET    /doctor                                  {id, name, email, specialty, hospital, phone, location}
//   PUT    /doctor                                  body {name, specialty, hospital, phone, location} → the same (the doctor's
//          own profile; the email is the sign-in email and changes only through Firebase's verified email change)
//   GET    /notifications/reviewed                  { patientId: [{id, at}] } the notifications this doctor reviewed
//   GET    /dashboard                               everything below for every linked patient in one answer (loadFromApi)
//   GET    /sos                                     { patientId: [sos] } every linked patient's SOS calls (loadSos)
//   POST   /doctor/link-codes                       body {label} → {id, label, code, at, st: 'pending', usedAt: null}
//          (the backend generates a unique single-use code for one patient, no expiry, and stores it; the answer is 201,
//           id is the code itself, and a doctor may hold at most 50 unused codes: more answers 409)
//   GET    /doctor/link-codes                       [{id, label, code, at, st: 'pending'|'used', usedAt}]
//   DELETE /doctor/link-codes/{id}                  cancel a pending (unused) code → 204 (404 unknown, 409 already used)
//          Redeeming is NOT a dashboard endpoint: the Patient App calls POST /link-codes/redeem with the patient's own
//          token; the backend binds the code to that patient account, marks it used and links the patient to the doctor.
//   GET    /patients                                { id: {name, age, sex, reportedType, linkedAt, cg?, status?} }
//          (may also include names: { en, ar }, both versions of the name, so patient search works in either language)
//          (only patients securely linked to this doctor after registration; status is optional and,
//           when sent, must be calculated by the backend's clinical rules)
//   GET    /patients/{id}/readings                  [{id, v, at, src: 'cgm'|'manual'|'simulator', type: 'FBS'|'RBS'|'PPBS', st?}]
//          ('simulator' = a reading of the sensor simulator, test data: shown labelled Simulator, never counted)
//   GET    /patients/{id}/weights                   [{id, kg, heightCm, bmi, at, src: 'mi_scale_2'|'manual'}] newest first
//          (body weights from the Patient App; heightCm and bmi are null without a height. Never shown to caregivers)
//   GET    /patients/{id}/deleted-alerts            [{id, v, at, type: 'critical_low'|'critical_high'}] newest first
//          (critical readings of the last 10 days that the patient deleted; id is the deleted reading's id. In GET
//           /dashboard: `deletedAlerts`, null for a patient whose list could not be read)
//   GET    /patients/{id}/meals                     [{id, name, type, carbs, kcal, protein, fat, items, at, before, after, imp?}]
//   GET    /patients/{id}/consultations             [consultation]   POST same path (new consultation) → 201 consultation
//          (oldest first; the backend gives each one its id and keeps them private to this doctor)
//          consultation: {id, at, kind: 'initial'|'follow_up'|'urgent', mode: 'in_person'|'phone'|'video',
//            complaint, history, exam: {weight, height, sys, dia, hr, notes}, dx: {type, since, conditions[], notes},
//            labs: [{test, v, at}], protocol, targets: {low, high, tir, tbr}|null,
//            meds: [{act: 'start'|'change'|'stop'|'continue', rx, drug, dose, unit, route, freq, timing[], days, notes, reason}],
//            plan, followUp: {at, notes}, notes}
//          The dashboard derives the prescriptions from the consultations (core/medications.js deriveRegimen)
//   POST   /patients/{id}/prescriptions/sync        body: syncPayload() from core/medications.js, one or a list of them (all
//          versions, replaced and stopped too) → 200 {synced: n}; the Patient App reads them. Sent again, a version is replaced
//   GET    /patients/{id}/doses                     [{rx, ver, at, slot, taken}]   dose log from the Patient App
//   GET    /patients/{id}/requests                  [{id, at, kind: 'initial'|'follow_up'|'urgent', urgent, note}]
//   GET    /patients/{id}/alerts                    [{id, st, v, at}]   (optional: derived from readings if missing)
//   POST   /patients/{id}/notifications/{nid}/ack
//   GET    /patients/{id}/instructions              [[text, at]]         POST same path {text} → 201 [text, at]
//          (newest first; this doctor's medical instructions, shown in the Patient App under Profile > Care team)
//   GET    /patients/{id}/chat                      [[who, text, at]]    POST same path {text} → 201 [who, text, at]
//          (who: 'doctor' | 'patient'; oldest first, the newest 200; the conversation is shared with the Patient App.
//           Opening it also creates the conversation of a patient linked before chat existed)
//   GET    /reminders                               [{id, pid, type, title, at, rep, src: 'doctor', st, notes?}]  this doctor's
//          reminders, soonest first (type: glu | meal | appt | custom; st: up | done | missed)
//   POST   /patients/{id}/reminders                 {type, title, at, rep, notes?} → 201 the stored reminder (stored where the
//          Patient App reads and schedules it; at in the future; rep: once | daily | weekly)
//   DELETE /patients/{id}/reminders/{rid}           204 (only this doctor's own reminders)
//          Medication and follow-up visit reminders are not stored: the dashboard derives them (data/api.js)
//   GET    /patients/{id}/reports                   [{id, patientId, firstDay, lastDay, generatedAt, deliveredAt, reviewed, test}]
//          the automatic 14-day health reports (PDF) the doctor may open now: delivered while the patient is linked to
//          this doctor (a redeemed link code is the only authorization). After an unlink: 404 and nothing listed
//   GET    /patients/{id}/reports/{rid}/pdf?lang=en|ar   the PDF (Cache-Control: no-store); see fetchPdf below
//          New / reviewed: POST /patients/{id}/notifications/report-{rid}/ack (the same review as other notifications)
//          (The on-screen reports of reports.html are worked out in the browser; opening one sends nothing.)
//   GET    /protocols                               clinically approved protocols (replaces core/protocols.js defaults)
import { CONFIG } from '../config.js';
import { getIdToken, signOut, redirectToLogin } from './auth.js';
import { clearCache } from './cache.js';

// Called after every write (any method but GET), whatever its result: data/api.js marks its data in memory as out of
// date for the next page
const writeHooks = new Set();
export function onWrite(fn) { writeHooks.add(fn); }
async function request(method, path, body) {
  // Every write (any method but GET), whatever its result, drops the cached page data (data/cache.js) before it is
  // sent and again when it ends, so no page shows data from before the change. Writes always go to the backend.
  const write = method !== 'GET';
  if (write) clearCache();
  try {
    const token = await getIdToken();
    if (!token) return redirectToLogin();
    const headers = { Authorization: `Bearer ${token}` };
    if (body) headers['Content-Type'] = 'application/json';
    const res = await fetch(CONFIG.apiBaseUrl + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    if (res.status === 401) { signOut(); return redirectToLogin(); }   // signOut also drops the cache
    if (!res.ok) { const e = new Error(`${method} ${path}: ${res.status}`); e.status = res.status; throw e; }
    return res.status === 204 ? null : res.json();
  } finally {
    if (write) { clearCache(); for (const fn of writeHooks) { try { fn(method, path); } catch { /* never blocks the request */ } } }
  }
}
// A PDF from the backend, with the doctor's token in the header (never in a link). Answers a Blob that really is a PDF;
// a 401 signs out like every other request; anything else (404 after an unlink, 503 damaged file...) throws.
async function fetchPdf(path) {
  const token = await getIdToken();
  if (!token) return redirectToLogin();
  const res = await fetch(CONFIG.apiBaseUrl + path, { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store' });
  if (res.status === 401) { signOut(); return redirectToLogin(); }
  if (!res.ok) { const e = new Error(`GET ${path}: ${res.status}`); e.status = res.status; throw e; }
  const blob = await res.blob();
  const head = new Uint8Array(await blob.slice(0, 5).arrayBuffer());
  if (String.fromCharCode(...head) !== '%PDF-') throw new Error(`GET ${path}: not a PDF`);
  return blob.type === 'application/pdf' ? blob : new Blob([blob], { type: 'application/pdf' });
}

export const http = {
  pdf: fetchPdf,
  get: p => request('GET', p),
  post: (p, b = {}) => request('POST', p, b),
  put: (p, b = {}) => request('PUT', p, b),
  del: p => request('DELETE', p),
};

// Raw dataset in the same shape as buildSampleData(), loaded from the API
// The SOS calls of these patients, always from the backend (never from the page-data cache, data/cache.js): one
// GET /patients/{id}/sos per patient, in parallel, with the same token and the same doctor-patient checks as the rest.
// Any failure rejects (no older copy is used instead).
// One request (GET /sos, every linked patient at once); an older backend without it (404): one request per patient.
export async function loadSos(ids) {
  try {
    const all = await http.get('/sos');
    return Object.fromEntries(ids.map(id => [id, all?.[id] ?? []]));
  } catch (e) { if (e?.status !== 404) throw e; }
  return Object.fromEntries(await Promise.all(ids.map(async id => [id, await http.get(`/patients/${id}/sos`)])));
}

// The data every page uses. /doctor, /patients, /reminders and the doctor's reviews do not depend on each other, so they
// start together; the per-patient lists need the patient numbers and follow at once, in parallel.
// GET /notifications/reviewed: an older backend without it (404) just means "nothing reviewed yet".
// Normally ONE request: GET /dashboard answers all of this at once (the backend checks the doctor and the links once
// instead of once per request; the same data and shapes as the routes below). An older backend without it (404): the
// separate requests below, as before.
export async function loadFromApi() {
  try {
    const d = await http.get('/dashboard');
    if (d && typeof d === 'object' && d.patients) return d;
  } catch (e) { if (e?.status !== 404) throw e; }
  return loadFromApiRoutes();
}
async function loadFromApiRoutes() {
  const remindersP = http.get('/reminders'), reviewedP = http.get('/notifications/reviewed').catch(e => { if (e?.status === 404) return {}; throw e; });
  remindersP.catch(() => {}); reviewedP.catch(() => {});   // awaited below; never an unhandled rejection meanwhile
  const [doctor, patients] = await Promise.all([http.get('/doctor'), http.get('/patients')]);
  const ids = Object.keys(patients);
  const per = async path => Object.fromEntries(await Promise.all(ids.map(async id => [id, await http.get(`/patients/${id}/${path}`)])));
  // Weights: a patient whose weights cannot be loaded gets null (the Overview says so); the rest of the page still loads.
  // Deleted alerts the same way (null: api.js shows the normal alerts only)
  const perOrNull = async path => Object.fromEntries(await Promise.all(ids.map(async id => [id, await http.get(`/patients/${id}/${path}`).catch(() => null)])));
  const [readings, meals, consultations, doses, requests, ins, chat, sos, weights, deletedAlerts, reminders] = await Promise.all([
    per('readings'), per('meals'), per('consultations'), per('doses'), per('requests'), per('instructions'), per('chat'), per('sos'), perOrNull('weights'), perOrNull('deleted-alerts'),
    remindersP]);
  const reviewed = await reviewedP;
  return { doctor, patients, readings, meals, consultations, doses, requests, ins, chat, sos, weights, deletedAlerts, reminders, reviewed };
}
