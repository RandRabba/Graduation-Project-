// The structured patient table (My Patients, Statistics), the Statistics population numbers, the status wording
// and the page structure rules (Chat never opens a conversation by itself; one back-button style). Demo data.
// Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/patients.html', search: '?data=mock', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { getPatients } = await import('../js/data/api.js');
const { patientTable, filterPatients, lastUpdated, PT_SORTS } = await import('../js/ui/patient-table.js');
const { statusCounts, readingCounts, overview, compare } = await import('../js/core/population.js');
const { readingLabel, PST, backLink } = await import('../js/ui/components.js');
const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;
const src = f => readFileSync(new URL(f, import.meta.url), 'utf8');
const ps = Object.values(await getPatients());
const D = 86400, NOW = Math.floor(Date.now() / 1000);

test('the table has the agreed columns, one row per patient, and every row opens the patient file', () => {
  const html = patientTable(ps);
  const heads = [...html.matchAll(/<th scope="col">([^<]*)/g)].map(m => m[1]);
  assert.deepEqual(heads.slice(0, 6), ['Patient', 'Age', 'Diabetes type', 'Status', 'Latest glucose', 'Last updated']);
  assert.equal((html.match(/<tr class="st-/g) ?? []).length, ps.length);
  for (const p of ps) {
    assert.match(html, new RegExp(`data-href="patient\\.html\\?id=${p.id}"`));
    assert.match(html, new RegExp(`<a class="pt-name" href="patient\\.html\\?id=${p.id}"`));
  }
  assert.equal((html.match(/View patient/g) ?? []).length, ps.length);
  // no link inside another link
  let depth = 0; for (const m of html.matchAll(/<(\/?)a\b/g)) { depth += m[1] ? -1 : 1; assert.ok(depth === 0 || depth === 1); }
  // every data cell has its label for the compact (small screen) layout
  assert.equal((html.match(/<td [^>]*data-l=/g) ?? []).length, ps.length * 6);
});

test('the Statistics table links each row to that patient\'s statistics', () => {
  const html = patientTable(ps, { href: p => `statistics.html?p=${p.id}`, action: 'pt.view_stats' });
  for (const p of ps) assert.match(html, new RegExp(`data-href="statistics\\.html\\?p=${p.id}"`));
  assert.match(html, /View statistics/);
});

test('sorting: clinical priority puts Critical first, then Abnormal, then Normal; last updated puts the newest first', () => {
  const RANK = { crit: 0, ctrl: 1, ok: 2 };
  const pri = filterPatients(ps, { sort: 'priority' }).map(p => RANK[p.status] ?? 3);
  assert.deepEqual(pri, [...pri].sort((a, b) => a - b));
  const up = filterPatients(ps, { sort: 'updated' }).map(p => lastUpdated(p) ?? -Infinity);
  assert.deepEqual(up, [...up].sort((a, b) => b - a));
  assert.deepEqual(Object.keys(PT_SORTS), ['priority', 'updated', 'name', 'reading']);
});

test('search and status filter work together; "last updated" is the newest thing the patient recorded', () => {
  const one = ps[0];
  assert.deepEqual(filterPatients(ps, { q: one.name.slice(0, 3) }).map(p => p.id).includes(one.id), true);
  assert.deepEqual(filterPatients(ps, { q: 'zzzz-no-such-name' }), []);
  for (const st of ['crit', 'ctrl', 'ok']) assert.ok(filterPatients(ps, { st }).every(p => p.status === st));
  const p = { readings: [{ at: 100 }], weights: [{ at: 300 }], meals: [{ at: 200 }], doses: [], requests: [], sos: [] };
  assert.equal(lastUpdated(p), 300);
  assert.equal(lastUpdated({ readings: [], weights: [], meals: [] }), null);
});

test('population numbers are counted from the data; no critical patient never empties the page', () => {
  const mk = (id, status, vals) => ({ id, status, targets: null, readings: vals.map((v, i) => ({ v, at: NOW - (i + 1) * 3600, src: 'cgm' })) });
  const list = [mk(1, 'ok', [100, 120, 140]), mk(2, 'ctrl', [200, 190, 150]), mk(3, null, [])];
  assert.deepEqual(statusCounts(list), { total: 3, ok: 1, ctrl: 1, crit: 0, none: 1 });
  const c = readingCounts(list.map(p => ({ p, rs: p.readings }))), o = overview(c);
  assert.equal(o.n, 6); assert.equal(o.patients, 2);
  assert.equal(o.average, Math.round((100 + 120 + 140 + 200 + 190 + 150) / 6));
  assert.equal(o.aboveN, 2); assert.equal(o.belowN, 0); assert.equal(o.inPct, 66.7);
  assert.equal(compare(o, overview(readingCounts([]))), null, 'no previous data: no invented change');
  // the overview renders its sections whatever the counts are, each with its own empty state
  const so = src('../js/ui/stats-overview.js');
  for (const k of ['st5.overview', 'st7.patients', 'st5.analytics', 'st6.trend', 'st7.attention', 'st5.glu_none', 'st5.trend_none', 'st5.no_crit']) assert.match(so, new RegExp(k.replace(/\./g, '\\.')), k);
});

test('status wording: the patient status is "Abnormal" (not "Controlled"), a single high reading is "Above target"', () => {
  assert.equal(PST.ctrl, 'Abnormal');
  assert.equal(readingLabel('ctrl'), 'Above target');
  assert.equal(ar['st.ctrl'], 'غير طبيعي');
  assert.equal(ar['st.reading.ctrl'], 'أعلى من الهدف');
  for (const [lang, dict] of [['en', en], ['ar', ar]]) {
    for (const [k, v] of Object.entries(dict)) {
      assert.doesNotMatch(v, /\bControlled\b|تحت المراقبة/, `${lang} ${k}`);
    }
  }
});

test('every new text exists in English and Arabic', () => {
  const NEW = /^(ui\.|pt\.|st5\.|cf3\.|chat\.(select|back|list|conv|unread_n|send_fail)|wt\.(updated|refresh|lost|stale)|hr\.(load_fail|list_fail|not_found|none_sub)|file\.not_found|pats\.back|top\.chat_unread)/;
  const keys = Object.keys(en).filter(k => NEW.test(k));
  assert.ok(keys.length > 60, String(keys.length));
  for (const k of keys) assert.ok(ar[k] && ar[k] !== en[k], k);
});

test('Chat never opens a conversation by itself: only an explicit ?p= of a linked patient does', () => {
  const chat = src('../js/pages/chat.js');
  assert.doesNotMatch(chat, /firstPatientId/);
  assert.match(chat, /const asked = params\(\)\.get\('p'\), id = \/\^\\d\+\$\/\.test\(asked \?\? ''\) && all\[Number\(asked\)\] \? Number\(asked\) : null;/);
  assert.match(chat, /emptyState\('chat', 'chat\.select', 'chat\.select_sub'\)/);
  assert.equal(en['chat.select'], 'Select a conversation to start messaging.');
  // small screens: the conversation pane has a Back button to the list
  assert.match(chat, /backLink\('chat\.html', 'chat\.back'\)/);
  // the top bar has a Chat shortcut beside Notifications, with a real unread count
  const layout = src('../js/ui/layout.js');
  assert.match(layout, /id="top-chat" href="chat\.html"/);
  assert.ok(layout.indexOf('id="top-chat"') < layout.indexOf('id="top-bell"'));
  assert.match(layout, /unreadMessages\(\)/);
});

test('one back-button style everywhere: the old "←" text and chevron back links are gone', () => {
  assert.match(backLink('x.html', 'hr.back'), /^<a class="btn-back" href="x\.html"><svg class="i"[^>]*>.*<\/svg><span>Back to reports<\/span><\/a>$/);
  assert.doesNotMatch(en['st3.back'], /←/);
  for (const f of ['reports', 'consultation', 'patient', 'statistics', 'chat']) {
    const s = src(`../js/pages/${f}.js`);
    assert.doesNotMatch(s, /\$\{chev\(true\)\}/, f);
    assert.match(s, /backLink\(/, f);
  }
});

test('the consultation form keeps every field name and every check; required fields are marked', () => {
  const c = src('../js/pages/consultation.js');
  for (const n of ['kind', 'mode', 'at', 'urgent', 'type', 'since', 'cond', 'dx_notes', 'complaint', 'history', 'exam_notes', 'plan', 'fu_at', 'fu_notes', 'notes', 'protocol', 't_low', 't_high', 't_tir', 't_tbr', 'confirm']) {
    assert.match(c, new RegExp(`name="${n}"`), n);
  }
  for (const e of ['cf.err.date', 'cf.err.plan', 'cf.err.fu', 'cf.err.fu_after', 'cf.err.reason', 'cf.err.dose', 'cf.err.targets', 'cf.err.confirm']) assert.match(c, new RegExp(`'${e.replace(/\./g, '\\.')}'`), e);
  // six sections in clinical order
  const order = ['cf3.s.visit', 'cf2.s.profile', 'cf3.s.assess', 'cf2.s.meds', 'cf3.s.plan', 'cf.targets'].map(k => c.indexOf(`sec(${['cf3.s.visit', 'cf2.s.profile', 'cf3.s.assess', 'cf2.s.meds', 'cf3.s.plan', 'cf.targets'].indexOf(k) + 1}, '${k}'`));
  assert.ok(order.every(i => i > 0), JSON.stringify(order));
  assert.deepEqual(order, [...order].sort((a, b) => a - b));
  assert.ok((c.match(/\$\{REQ\}/g) ?? []).length >= 6);
});

// ---- My Patients: rows tinted by status (the Home list's colors) --------------------------------------------------
test('each Patients row carries its status class from the patient\'s own status, and follows it when it changes', () => {
  for (const p of ps) assert.match(patientTable([p]), new RegExp(`<tr class="st-${p.status ?? 'none'}"`));
  const p = { ...ps[0], status: 'ok' };
  assert.match(patientTable([p]), /<tr class="st-ok"/);
  p.status = 'crit';
  assert.match(patientTable([p]), /<tr class="st-crit"/);
  assert.match(patientTable([{ ...p, status: null }]), /<tr class="st-none"/);
});

test('the Patients row colors are the Home row colors (light 5% tint, 5.5% on hover; dark --*-s; status stripe)', () => {
  const css = src('../assets/css/style.css');
  for (const [st, t] of [['crit', 'high'], ['ctrl', 'ctrl'], ['ok', 'ok']]) {
    // Home (the reference)
    assert.ok(css.includes(`:root:not([data-theme=dark]) :is(.pr,.pcard).st-${st}{background:color-mix(in srgb,var(--${t}-t) 5%,var(--panel))}`), st);
    // Patients table: whole row (every cell) in table mode, the row card in compact mode
    assert.ok(css.includes(`:root:not([data-theme=dark]) #ptable .ptbl tr.st-${st} td{background:color-mix(in srgb,var(--${t}-t) 5%,var(--panel))}`), st);
    assert.ok(css.includes(`:root:not([data-theme=dark]) #ptable .ptbl tr.st-${st}:hover td{background:color-mix(in srgb,var(--${t}-t) 5.5%,var(--panel))}`), st);
    assert.ok(css.includes(`[data-theme=dark] #ptable .ptbl tr.st-${st} td{background:var(--${t}-s)}`), st);
    assert.ok(css.includes(`:root:not([data-theme=dark]) #ptable .ptbl tr.st-${st}{background:color-mix(in srgb,var(--${t}-t) 5%,var(--panel))}`), st);
    assert.ok(css.includes(`[data-theme=dark] #ptable .ptbl tr.st-${st}{background:var(--${t}-s)}`), st);
    assert.ok(css.includes(`#ptable .ptbl tr.st-${st} td:first-child{border-inline-start-color:var(--${t}-t)}`), st);
  }
  // scoped to the Patients page: the Statistics table is unchanged
  assert.doesNotMatch(css, /#stable[^{]*\{[^}]*background/);
});

// ---- Patient file: loading ----------------------------------------------------------------------------------------
test('the patient file: data that cannot load shows its own error with Retry; an unknown id shows not found', () => {
  const pf = src('../js/pages/patient.js');
  assert.match(pf, /try \{ all = await getPatients\(\); \} catch \(e\) \{ all = null; \}/);
  assert.match(pf, /errorState\('file\.load_fail', 'pf-retry'\)/);
  assert.match(pf, /emptyState\('users', 'file\.not_found', 'file\.not_found_sub'\)/);
  assert.equal(en['file.load_fail'], 'This patient file could not be loaded.');
  assert.ok(ar['file.load_fail']);
});

test('a page whose scripts cannot start re-downloads them (bypassing the browser copy) once, then offers Retry', () => {
  const boot = src('../js/boot.js');
  assert.match(boot, /fetch\(u, \{ cache: 'reload' \}\)/);
  assert.match(boot, /Date\.now\(\) - last > 30000/, 'at most once every 30 seconds: no reload loop');
  assert.match(boot, /addEventListener\('error', failedToStart, true\)/);
  assert.match(boot, /id = 'boot-retry'/);
  assert.doesNotMatch(boot, /Could not load the dashboard/);
});
