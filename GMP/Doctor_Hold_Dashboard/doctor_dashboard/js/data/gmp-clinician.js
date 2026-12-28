// GMP (Generate My Plan) doctor views, read from the SEPARATE GMP Backend with the signed-in doctor's Firebase ID token:
//
//   GET  /gmp/clinician/patients/{patient_uid}/hold             active hold, open critical episode, hold history
//   GET  /gmp/clinician/patients/{patient_uid}/plans/history    plan versions + what each patient replacement changed
//   POST /gmp/meal-plans/holds/clear                            {patient_uid, decision_reference}  documented clearance
//
// The GMP Backend checks that the doctor is linked to the patient (403 otherwise) for every call; the patient uid
// comes from the System Backend's read-only patient-info answer (js/pages/gmp-hold.js). Nothing here decides a
// clinical question: clearing a hold is the doctor's documented action, sent only after an explicit confirmation.
// CONFIG.gmpBaseUrl must be set to the GMP Backend address; while it is null the views say "not configured".
import { CONFIG } from '../config.js';
import { getIdToken } from './auth.js';

export const GMP_CONFIGURED = () => typeof CONFIG.gmpBaseUrl === 'string' && CONFIG.gmpBaseUrl.length > 0;
const UID = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;          // the GMP Backend's id pattern (no path characters)
export const REFERENCE_MIN = 3, REFERENCE_MAX = 200;

function fail(kind, status = null, detail = null) { const e = new Error(kind); e.kind = kind; e.status = status; e.detail = detail; return e; }

export function checkUid(uid) {
  if (typeof uid !== 'string' || !UID.test(uid)) throw fail('invalid_patient');
  return uid;
}

export function checkReference(ref) {
  const r = typeof ref === 'string' ? ref.trim() : '';
  if (r.length < REFERENCE_MIN || r.length > REFERENCE_MAX) throw fail('reference_required');
  return r;
}

export function gmpErrorKind(e) {
  if (e?.kind) return e.kind;
  const s = e?.status;
  if (s === 401) return 'session';
  if (s === 403) return 'forbidden';
  if (s === 404) return 'not_found';
  if (s === 409) return 'conflict';
  if (s === 422) return 'invalid';
  if (s === 429) return 'rate_limited';
  if (s === 503) return 'unavailable';
  if (Number.isInteger(s) && s >= 500) return 'server';
  return 'network';
}

// deps are injectable for the unit tests (no browser, no network)
export async function gmpRequest(method, path, body, { fetchImpl = globalThis.fetch, token = getIdToken } = {}) {
  if (!GMP_CONFIGURED()) throw fail('not_configured');
  const tok = await token();
  if (!tok) throw fail('session');
  const headers = { Authorization: `Bearer ${tok}` };
  if (body) headers['Content-Type'] = 'application/json';
  let res;
  try {
    res = await fetchImpl(CONFIG.gmpBaseUrl.replace(/\/+$/, '') + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  } catch (_) {
    throw fail('network');
  }
  let data = null;
  try { data = await res.json(); } catch (_) { data = null; }
  if (!res.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : null;
    const e = fail(gmpErrorKind({ status: res.status }), res.status, detail);
    e.retryAfter = Number.parseInt(res.headers?.get?.('Retry-After') ?? '', 10) || null;
    throw e;
  }
  return data;
}

// ===== Reading (pure normalisation: only what the GMP Backend answered; nothing derived) =====
const iso = v => (typeof v === 'string' && Number.isFinite(Date.parse(v)) ? v : null);

export function normalizeHold(raw) {
  const hold = raw?.active_hold && typeof raw.active_hold === 'object' ? raw.active_hold : null;
  const ep = raw?.open_episode && typeof raw.open_episode === 'object' ? raw.open_episode : null;
  return {
    active: hold ? { reason: String(hold.reason ?? ''), setAt: iso(hold.set_at), episodeId: hold.episode_id ?? null } : null,
    episode: ep ? { status: String(ep.status ?? ''), regeneration: String(ep.regeneration ?? ''), openedAt: iso(ep.opened_at) } : null,
    history: (Array.isArray(raw?.holds) ? raw.holds : []).map(x => ({ status: String(x?.status ?? ''), setAt: iso(x?.set_at),
      clearedAt: iso(x?.cleared_at), reference: typeof x?.decision_reference === 'string' ? x.decision_reference : null })),
    evaluationRequired: raw?.doctor_evaluation_required === true,
  };
}

export function normalizeHistory(raw) {
  return {
    activePlanId: typeof raw?.active_plan_id === 'string' ? raw.active_plan_id : null,
    versions: (Array.isArray(raw?.versions) ? raw.versions : []).map(v => {
      const ver = v?.version ?? {}, rep = v?.replacement;
      return {
        number: Number.isInteger(ver.version_number) ? ver.version_number : null, status: String(ver.status ?? ''),
        trigger: String(ver.trigger ?? ''), start: ver.start_date ?? null, end: ver.end_date ?? null, activatedAt: iso(ver.activated_at),
        replacement: rep && typeof rep === 'object' && !rep.unreadable ? {
          day: Number.isInteger(rep.day_index) ? rep.day_index : null, slot: String(rep.slot_id ?? ''),
          newTemplate: rep.new_template?.template_id ?? null, previousTemplate: rep.previous_meal?.template?.template_id ?? null,
          kind: String(rep.requested_kind ?? ''), at: iso(rep.replaced_at) } : (rep?.unreadable ? { unreadable: true } : null),
      };
    }),
  };
}

export async function getHold(uid, deps) {
  return normalizeHold(await gmpRequest('GET', `/gmp/clinician/patients/${encodeURIComponent(checkUid(uid))}/hold`, null, deps));
}

export async function getPlanHistory(uid, deps, limit = 20) {
  const n = Math.max(1, Math.min(50, Number.parseInt(limit, 10) || 20));
  return normalizeHistory(await gmpRequest('GET', `/gmp/clinician/patients/${encodeURIComponent(checkUid(uid))}/plans/history?limit=${n}`, null, deps));
}

export async function clearHold(uid, reference, deps) {
  return gmpRequest('POST', '/gmp/meal-plans/holds/clear', { patient_uid: checkUid(uid), decision_reference: checkReference(reference) }, deps);
}
