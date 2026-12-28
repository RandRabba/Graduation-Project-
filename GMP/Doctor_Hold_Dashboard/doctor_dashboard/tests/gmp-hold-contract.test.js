// Contract test: REAL GMP Backend responses (captured from the backend's own test fixtures, synthetic patients) fed
// through the hold page's data module and screens. A changed field name or a value without a translation fails here.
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

const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;
const REAL = JSON.parse(readFileSync(new URL('./fixtures/gmp_clinician_contract.json', import.meta.url), 'utf8'));

test('the real hold answers normalise without losing a field the page needs', () => {
  const none = g.normalizeHold(REAL.hold_none), act = g.normalizeHold(REAL.hold_active), after = g.normalizeHold(REAL.hold_after_clear);
  assert.equal(none.active, null);
  assert.ok(act.active && act.active.reason && act.active.setAt && act.active.episodeId);
  assert.ok(act.episode && act.episode.status === 'on_hold' && act.episode.regeneration && act.episode.openedAt);
  assert.equal(act.evaluationRequired, true);
  assert.equal(after.active, null);
  assert.equal(after.history.find(x => x.status === 'cleared').reference, 'SYNTH-REF-1');
});

test('the real history answer shows the replaced meal and the versions in order', () => {
  const hist = g.normalizeHistory(REAL.history);
  assert.deepEqual(hist.versions.map(v => v.number), [2, 1]);
  const rep = hist.versions[0].replacement;
  assert.equal(rep.day, 2); assert.equal(rep.slot, 'breakfast');
  assert.match(ui.gmpHistoryHtml(hist), new RegExp(rep.previousTemplate + ' → ' + rep.newTemplate));
});

test('every value the backend actually sends has an English and an Arabic text', () => {
  const act = g.normalizeHold(REAL.hold_active), hist = g.normalizeHistory(REAL.history);
  const keys = [`gh.reason.${act.active.reason}`, `gh.ep.${act.episode.status}`, `gh.rg.${act.episode.regeneration}`,
    ...hist.versions.flatMap(v => [`gh.vs.${v.status}`, `gh.tr.${v.trigger}`]), 'gh.tr.critical_glucose_regeneration'];
  for (const k of keys) { assert.ok(k in en, `missing English ${k}`); assert.ok(k in ar, `missing Arabic ${k}`); }
  for (const html of [ui.gmpHoldHtml(act), ui.gmpHistoryHtml(hist), ui.gmpHoldHtml(g.normalizeHold(REAL.hold_after_clear))]) {
    assert.doesNotMatch(html, /gh\.[a-z_]+\./);
  }
});

test('the clear form appears only for the real active hold', () => {
  assert.match(ui.gmpHoldHtml(g.normalizeHold(REAL.hold_active)), /id="gh-clear"/);
  assert.doesNotMatch(ui.gmpHoldHtml(g.normalizeHold(REAL.hold_none)), /id="gh-clear"/);
  assert.doesNotMatch(ui.gmpHoldHtml(g.normalizeHold(REAL.hold_after_clear)), /id="gh-clear"/);
});

test('the real 403 for a doctor who is not linked becomes the "forbidden" state with the backend detail', async () => {
  CONFIG.gmpBaseUrl = 'http://gmp.test';
  try {
    const fetchImpl = async () => ({ ok: false, status: REAL.not_linked.status, json: async () => REAL.not_linked.body, headers: { get: () => null } });
    await assert.rejects(g.getHold(REAL.patient_uid, { fetchImpl, token: async () => 't' }),
      e => g.gmpErrorKind(e) === 'forbidden' && e.detail === REAL.not_linked.body.detail);
    assert.equal(REAL.clear_empty_reference.status, 422);
    assert.throws(() => g.checkReference(''), e => e.kind === 'reference_required');
  } finally { CONFIG.gmpBaseUrl = null; }
});
