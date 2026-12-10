// HTTP client for the FastAPI backend (used only when CONFIG.dataSource === 'api').
// Every request carries the signed-in doctor's Firebase ID token (js/data/auth.js). Without one the browser goes to
// login.html; a 401 answer signs the doctor out and goes there too.
//
// WHAT THE BACKEND ANSWERS TODAY (backend/README.md): GET /doctor, GET /patients (patient ids are small whole numbers,
// one sequence per doctor), GET /patients/{id}/readings, the link codes (POST / GET / DELETE /doctor/link-codes), and an
// empty list for meals, doses, requests and /reminders, plus the chat, the instructions and the consultations (GET / POST
// /patients/{id}/chat, /instructions and /consultations) and the prescription sync and reviewing a notification (POST /patients/{id}/notifications/{nid}/ack). Everything else below
// is NOT implemented yet: the doctor's other actions (reports, reminders) and
// /protocols. Those requests fail, and nothing is synchronized with the Patient App until they exist.
// These are the endpoints the frontend expects; every response uses the same data shapes
// as the mock data (js/data/mock/sample-data.js). Timestamps are Unix seconds.
//
//   GET    /doctor                                  doctor profile          PUT /doctor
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
//   GET    /patients/{id}/readings                  [{id, v, at, src: 'cgm'|'manual', type: 'FBS'|'RBS'|'PPBS', st?}]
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
//   POST   /patients/{id}/reports/{rid}/seen
//   GET    /protocols                               clinically approved protocols (replaces core/protocols.js defaults)
import { CONFIG } from '../config.js';
import { getIdToken, signOut, redirectToLogin } from './auth.js';
import { clearCache } from './cache.js';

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
    if (!res.ok) throw new Error(`${method} ${path}: ${res.status}`);
    return res.status === 204 ? null : res.json();
  } finally {
    if (write) clearCache();
  }
}
export const http = {
  get: p => request('GET', p),
  post: (p, b = {}) => request('POST', p, b),
  put: (p, b = {}) => request('PUT', p, b),
  del: p => request('DELETE', p),
};

// Raw dataset in the same shape as buildSampleData(), loaded from the API
// The SOS calls of these patients, always from the backend (never from the page-data cache, data/cache.js): one
// GET /patients/{id}/sos per patient, in parallel, with the same token and the same doctor-patient checks as the rest.
// Any failure rejects (no older copy is used instead).
export async function loadSos(ids) {
  return Object.fromEntries(await Promise.all(ids.map(async id => [id, await http.get(`/patients/${id}/sos`)])));
}

export async function loadFromApi() {
  const [doctor, patients] = await Promise.all([http.get('/doctor'), http.get('/patients')]);
  const ids = Object.keys(patients);
  const per = async path => Object.fromEntries(await Promise.all(ids.map(async id => [id, await http.get(`/patients/${id}/${path}`)])));
  const [readings, meals, consultations, doses, requests, ins, chat, sos, reminders] = await Promise.all([
    per('readings'), per('meals'), per('consultations'), per('doses'), per('requests'), per('instructions'), per('chat'), per('sos'), http.get('/reminders')]);
  return { doctor, patients, readings, meals, consultations, doses, requests, ins, chat, sos, reminders };
}
