// GMP Critical Glucose Hold page (scope D1 = (b)): js/data/gmp-clinician.js + js/ui/gmp-hold-ui.js against a fake GMP
// Backend (fetch injected). SYNTHETIC data only. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/gmp-hold.html', search: '', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { CONFIG } = await import('../js/config.js');
const g = await import('../js/data/gmp-clinician.js');
const ui = await import('../js/ui/gmp-hold-ui.js');

const src = p => readFileSync(new URL('../' + p, import.meta.url), 'utf8');

const HOLD = { active_hold: { hold_id: 'h1', reason: 'critical_after_regeneration', episode_id: 'ep1', critical_event_id: 'e2',
  set_at: '2027-01-04T08:00:00Z', status: 'active', cleared_by: null, cleared_at: null, decision_reference: null },
  open_episode: { episode_id: 'ep1', status: 'on_hold', regeneration: 'refused', opened_at: '2027-01-04T07:00:00Z' },
  holds: [{ status: 'active', set_at: '2027-01-04T08:00:00Z' }], doctor_evaluation_required: true };
const HIST = { active_plan_id: 'mp-3', versions: [
  { version: { version_number: 3, status: 'active', trigger: 'critical_glucose_regeneration', start_date: '2027-01-04', end_date: '2027-01-10' }, replacement: null },
  { version: { version_number: 2, status: 'superseded', trigger: 'patient_meal_replacement', start_date: '2027-01-03', end_date: '2027-01-09', activated_at: '2027-01-03T09:00:00Z' },
    replacement: { day_index: 2, slot_id: 'breakfast', new_template: { template_id: 'MT-T-B2' }, previous_meal: { template: { template_id: 'MT-T-B1' } }, requested_kind: 'chosen_meal', replaced_at: '2027-01-03T09:00:00Z' } },
  { version: { version_number: 1, status: 'superseded', trigger: 'patient_request', start_date: '2027-01-03', end_date: '2027-01-09' }, replacement: null }] };

function fakeFetch(routes, log) {
  return async (url, init = {}) => {
    log.push({ url: String(url), method: init.method ?? 'GET', headers: init.headers, body: init.body ? JSON.parse(init.body) : null });
    const r = routes(String(url), init);
    return { ok: r.status >= 200 && r.status < 300, status: r.status, json: async () => r.body ?? {}, headers: { get: k => (r.headers ?? {})[k] ?? null } };
  };
}
const deps = (routes, log = []) => ({ fetchImpl: fakeFetch(routes, log), token: async () => 'doctor-token' });

test('scope D1 = (b): the hold page and its modules contain and import no approval screen or approval call', () => {
  for (const f of ['js/pages/gmp-hold.js', 'js/ui/gmp-hold-ui.js', 'js/data/gmp-clinician.js', 'js/data/gmp-hold-patient.js']) {
    const s = src(f);
    assert.doesNotMatch(s, /from ['"][^'"]*clinical-review/, `${f} imports a clinical-review (approval) module`);
    assert.doesNotMatch(s, /nutrition-targets|approveTargets|rejectTargets|submitTargets|createTargets|editTargets|confirmSection|\/review['"`]/, f);
  }
  const calls = [...src('js/data/gmp-clinician.js').matchAll(/gmpRequest\('(GET|POST)', [`'"]([^`'"$]+)/g)].map(m => `${m[1]} ${m[2]}`);
  assert.deepEqual(calls.sort(), ['GET /gmp/clinician/patients/', 'GET /gmp/clinician/patients/', 'POST /gmp/meal-plans/holds/clear'].sort());
  assert.match(src('js/data/gmp-hold-patient.js'), /http\.get\(p\)/);           // the System Backend is only read
  for (const f of ['js/pages/gmp-hold.js', 'js/data/gmp-hold-patient.js']) assert.doesNotMatch(src(f), /http\.(post|put|patch|delete)/);
});

test('the patient uid is read from the System Backend patient-info answer (GET only)', async () => {
  const { patientUid } = await import('../js/data/gmp-hold-patient.js');
  const calls = [];
  assert.equal(await patientUid(7, async p => { calls.push(p); return { patient_uid: 'uid-7' }; }), 'uid-7');
  assert.deepEqual(calls, ['/patients/7/patient-info']);
  assert.equal(await patientUid(7, async () => ({})), null);                 // no uid -> null, never a guess
  for (const bad of [0, -1, 'x', null, 1.5]) assert.equal(await patientUid(bad, async () => { throw new Error('called'); }), null);
});

test('not configured: nothing is requested and the page says so', async () => {
  CONFIG.gmpBaseUrl = null;
  const log = [];
  await assert.rejects(g.getHold('p1', deps(() => ({ status: 200 }), log)), e => e.kind === 'not_configured');
  assert.equal(log.length, 0);
  assert.match(ui.gmpNotConfiguredHtml(), /GMP Backend not configured/);
});

test('the hold is read with the doctor token for exactly this patient uid', async () => {
  CONFIG.gmpBaseUrl = 'http://gmp.test/';
  const log = [];
  const hold = await g.getHold('p1', deps(u => (u.endsWith('/gmp/clinician/patients/p1/hold') ? { status: 200, body: HOLD } : { status: 404 }), log));
  assert.equal(log[0].url, 'http://gmp.test/gmp/clinician/patients/p1/hold');
  assert.equal(log[0].headers.Authorization, 'Bearer doctor-token');
  assert.equal(hold.active.reason, 'critical_after_regeneration');
  assert.equal(hold.evaluationRequired, true);
});

test('a patient id with path characters is refused before any request', async () => {
  CONFIG.gmpBaseUrl = 'http://gmp.test';
  const log = [];
  for (const bad of ['../p2', 'p1/../p2', 'p1?x=1', '', null, 'a b']) {
    await assert.rejects(g.getHold(bad, deps(() => ({ status: 200, body: HOLD }), log)), e => e.kind === 'invalid_patient');
  }
  assert.equal(log.length, 0);
});

test('GMP answers map to clear error kinds, each with English and Arabic text', async () => {
  CONFIG.gmpBaseUrl = 'http://gmp.test';
  const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;
  for (const [status, kind] of [[401, 'session'], [403, 'forbidden'], [404, 'not_found'], [409, 'conflict'], [422, 'invalid'], [429, 'rate_limited'], [503, 'unavailable'], [500, 'server']]) {
    await assert.rejects(g.getHold('p1', deps(() => ({ status, body: { detail: 'TEST' }, headers: { 'Retry-After': '9' } }))),
      e => e.kind === kind && (status !== 429 || e.retryAfter === 9));
    assert.ok(`gh.err.${kind}` in en && `gh.err.${kind}` in ar, kind);
  }
  for (const k of ['network', 'reference_required', 'evaluation_required', 'no_uid', 'not_configured', 'patients', 'invalid_patient']) {
    assert.ok(`gh.err.${k}` in en && `gh.err.${k}` in ar, k);
  }
});

test('clearing sends the documented reference for this patient; invalid references never reach the server', async () => {
  CONFIG.gmpBaseUrl = 'http://gmp.test';
  const log = [];
  await g.clearHold('p1', '  REF-2027-01  ', deps(() => ({ status: 200, body: { status: 'cleared' } }), log));
  assert.deepEqual(log[0].body, { patient_uid: 'p1', decision_reference: 'REF-2027-01' });
  assert.equal(log[0].method, 'POST');
  for (const bad of ['', 'ab', 'x'.repeat(201), null]) {
    await assert.rejects(g.clearHold('p1', bad, deps(() => ({ status: 200 }), log)), e => e.kind === 'reference_required');
  }
  assert.equal(log.length, 1);
});

test('active hold: the clear form needs the evaluation confirmation and a 3-200 character reference', () => {
  const active = ui.gmpHoldHtml(g.normalizeHold(HOLD));
  assert.match(active, /data-gmp-hold="active"/);
  assert.match(active, /id="gh-clear"/);
  assert.match(active, /name="evaluated" type="checkbox" required/);
  assert.match(active, /name="reference"[^>]*minlength="3"[^>]*maxlength="200"[^>]*required/);
  const none = ui.gmpHoldHtml(g.normalizeHold({ active_hold: null, open_episode: null, holds: [] }));
  assert.doesNotMatch(none, /gh-clear/);
  assert.match(none, /data-gmp-hold="none"/);
});

test('history after the D2 sequence: regenerated plan active, the patient replacement kept as version 2', () => {
  const hist = ui.gmpHistoryHtml(g.normalizeHistory(HIST));
  assert.match(hist, /data-version="3"[\s\S]*glucose update/);
  assert.match(hist, /data-version="2"[\s\S]*patient meal replacement[\s\S]*MT-T-B1 → MT-T-B2/);
  assert.match(ui.gmpHistoryHtml(g.normalizeHistory({ versions: [] })), /data-gmp-history="none"/);
  assert.doesNotMatch(hist + ui.gmpHoldHtml(g.normalizeHold(HOLD)), /gh\.[a-z_.]+/);          // no raw key on screen
});

test('backend text is escaped; the patient list links each patient to its hold page only', () => {
  const html = ui.gmpHoldHtml(g.normalizeHold({ active_hold: null, open_episode: null,
    holds: [{ status: 'cleared', set_at: '2027-01-04T08:00:00Z', cleared_at: '2027-01-05T08:00:00Z', decision_reference: '<img src=x onerror=alert(1)>' }] }));
  assert.doesNotMatch(html, /<img src=x/);
  const list = ui.patientListHtml({ 3: { name: '<b>Sara</b>' }, 1: { name: 'Ali' } });
  assert.doesNotMatch(list, /<b>Sara<\/b>/);
  assert.deepEqual([...list.matchAll(/href="([^"]+)"/g)].map(m => m[1]).sort(), ['gmp-hold.html?id=1', 'gmp-hold.html?id=3']);
  assert.match(list, /data-gh-scope/);
});

test('the sidebar has the Glucose hold entry next to the existing pages', () => {
  const s = src('js/ui/layout.js');
  assert.match(s, /\['gmphold', 'alert', 'gmp-hold.html'\]/);
  assert.match(s, /'gmp-hold.html': 'gmphold'/);
  assert.match(s, /'gmp-hold.html': 'gmp-hold'/);
});
