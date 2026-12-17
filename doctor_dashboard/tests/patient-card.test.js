// The protocol actions under the Overview's "Diabetes type, protocol and targets" card (js/ui/clinical-ui.js
// protocolSummary), with the test patients. (The My Patients cards this file also tested were replaced by the
// structured table: tests/patient-table.test.js.) Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/patients.html', search: '?data=mock', hash: '', replace() {} };   // the demo data, chosen explicitly
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { getPatients } = await import('../js/data/api.js');
const { protocolSummary } = await import('../js/ui/clinical-ui.js');
const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;

const ps = Object.values(await getPatients());

test('protocol actions: two small outline buttons; the details button discloses a hidden panel', () => {
  const p = ps[0], html = protocolSummary(p, p.id);
  const act = html.slice(html.indexOf('<div class="psum-act">'), html.indexOf('</div>', html.indexOf('<div class="psum-act">')));
  assert.match(act, new RegExp(`<button type="button" class="btn ghost sm pdet-t" data-disclose aria-expanded="false" aria-controls="pdet-${p.id}">`));
  assert.match(act, new RegExp(`<a class="btn ghost sm" href="consultation\\.html\\?id=${p.id}#targets">`));
  assert.match(html, new RegExp(`<div class="kv pdet" id="pdet-${p.id}" hidden>`));
  // the same words as before, without the "›" character; the stethoscope icon on the consultation button
  assert.match(text(act), new RegExp(`${en['pf.proto_details']} ${en['pf.edit_targets']}`));
  assert.doesNotMatch(act, /›|‹|class="lc/);
  assert.equal((act.match(/<svg class="i"/g) ?? []).length, 2);
  assert.ok(!html.includes('<details class="pdet"'));
});

test('English and Arabic have the same keys; the removed labels are gone from both', () => {
  assert.deepEqual(Object.keys(ar).filter(k => !(k in en)), []);
  assert.deepEqual(Object.keys(en).filter(k => !(k in ar)), []);
  for (const k of ['pats.view', 'home2.open_btn']) assert.ok(!(k in en) && !(k in ar), k);
  for (const k of ['pf.proto_details', 'pf.edit_targets', 'home2.open', 'cons.new', 'cons.new_initial']) assert.ok(en[k] && ar[k], k);
});

function text(html) { return html.replace(/<[^>]+>/g, ' ').replace(/[⁦-⁩]/g, '').replace(/\s+/g, ' ').trim(); }
