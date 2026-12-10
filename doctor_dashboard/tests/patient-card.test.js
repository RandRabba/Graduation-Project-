// My Patients cards (js/ui/patient-card.js) and the protocol actions under the Overview's "Diabetes type, protocol and
// targets" card (js/ui/clinical-ui.js protocolSummary), with the test patients. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/patients.html', search: '?data=mock', hash: '', replace() {} };   // the demo data, chosen explicitly
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { getPatients } = await import('../js/data/api.js');
const { patientCard } = await import('../js/ui/patient-card.js');
const { protocolSummary } = await import('../js/ui/clinical-ui.js');
const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;

const ps = Object.values(await getPatients());
const anchors = html => [...html.matchAll(/<a\b[^>]*>/g)].map(m => m[0]);

test('each card has exactly one link to the patient file: the name, which covers the card', () => {
  assert.ok(ps.length >= 3);
  for (const p of ps) {
    const html = patientCard(p);
    const toFile = anchors(html).filter(a => a.includes('href="patient.html?'));
    assert.equal(toFile.length, 1, p.name);
    assert.match(toFile[0], new RegExp(`class="pc-name" href="patient\\.html\\?id=${p.id}"`));
    assert.match(html, new RegExp(`^<article class="pcard st-[a-z]+" aria-label="${p.name}">`));
  }
});

test('no View button; the New consultation button stays; the chevron is decorative', () => {
  for (const p of ps) {
    const html = patientCard(p);
    assert.ok(!html.includes('View Profile') && !html.includes('class="btn sm" href="patient'), p.name);
    const cons = anchors(html).filter(a => a.includes('consultation.html'));
    assert.deepEqual(cons, [`<a class="btn ghost sm" href="consultation.html?id=${p.id}">`]);
    assert.match(html, new RegExp(p.awaiting ? en['cons.new_initial'] : en['cons.new']));
    assert.match(html, /<span class="pc-go" aria-hidden="true">›<\/span>/);
  }
});

test('no link inside another link', () => {
  for (const p of ps) {
    let depth = 0;
    for (const m of patientCard(p).matchAll(/<(\/?)a\b/g)) { depth += m[1] ? -1 : 1; assert.ok(depth <= 1 && depth >= 0, p.name); }
    assert.equal(depth, 0);
  }
});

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
