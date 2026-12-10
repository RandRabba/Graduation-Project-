// The doctor's identity with the backend (js/data/api.js getDoctor / saveDoctor): name and email come only from the
// signed-in account (GET /doctor, fetched with the first page data), never from this browser; plus the pages that show
// them (Profile, layout, login). fetch and the browser's storage are replaced by fakes. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const mem = new Map();
let writes = 0;
const store = (count = false) => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => { if (count) writes++; mem.set(k, String(v)); }, removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store(true);
globalThis.location = { pathname: '/doctor_dashboard/profile.html', search: '', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

// What an older version (or the demo) left in this browser's shared entry: an edited name and email, and profile
// fields this account never typed
mem.set('dms-doctor', JSON.stringify({ name: 'Dr. Old Local Name', email: 'old@local.example', hosp: 'Birzeit Medical Center', loc: 'Ramallah, Palestine', spec: 'doctor', unit: 'mmol/L' }));
// What this account (uid d1) typed on this browser
mem.set('dms-doctor@d1', JSON.stringify({ spec: 'Endocrinology', unit: 'mmol/L' }));
const b64 = o => Buffer.from(JSON.stringify(o)).toString('base64url');
const jwt = uid => `${b64({ alg: 'none' })}.${b64({ user_id: uid, sub: uid })}.sig`;
mem.set('dms-auth', JSON.stringify({ idToken: jwt('d1'), refreshToken: 'r-1', exp: Date.now() + 3600e3 }));   // signed in as d1

const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
const calls = [];
const { CONFIG } = await import('../js/config.js');
globalThis.fetch = async url => {
  const path = String(url).replace(CONFIG.apiBaseUrl, '');
  calls.push(path);
  if (path === '/doctor') return json(200, { id: 'd1', name: 'Dr. Account', email: 'account@example.com' });
  if (path === '/patients') return json(200, {});
  if (path === '/reminders') return json(200, []);
  return json(404, { detail: 'not found' });
};
const api = await import('../js/data/api.js');
const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;
const stored = () => JSON.parse(mem.get('dms-doctor@d1'));
const here = new URL('.', import.meta.url);
const src = rel => readFileSync(new URL(rel, here), 'utf8');

test('the backend is the default data source here', () => {
  assert.equal(CONFIG.dataSource, 'api');
  assert.equal(api.API_MODE, true);
  assert.equal(api.TEST_ON, false);   // testMode never affects the backend
});

test('an old name and email in this browser are dropped when the page loads; preferences are kept', () => {
  assert.deepEqual(JSON.parse(mem.get('dms-doctor')), { hosp: 'Birzeit Medical Center', loc: 'Ramallah, Palestine', spec: 'doctor', unit: 'mmol/L' });
  assert.deepEqual(stored(), { spec: 'Endocrinology', unit: 'mmol/L' });
});

test('with the backend the profile shows only what this account typed: no demo values, no defaults, never the role', async () => {
  const d = api.getDoctor();
  assert.equal(d.hosp, '');
  assert.equal(d.loc, '');
  assert.equal(d.phone, '');
  assert.equal(d.spec, 'Endocrinology');
  // another account on the same browser sees nothing of d1's
  const keep = mem.get('dms-auth');
  mem.set('dms-auth', JSON.stringify({ idToken: jwt('d2'), refreshToken: 'r-2', exp: Date.now() + 3600e3 }));
  try {
    const o = api.getDoctor();
    assert.deepEqual([o.spec, o.hosp, o.loc, o.phone, o.unit], ['', '', '', '', 'mg/dL']);
    await api.saveDoctor({ spec: 'doctor' });   // the role typed as a specialization is not shown as one
    assert.equal(api.getDoctor().spec, '');
    mem.delete('dms-doctor@d2');
  } finally { mem.set('dms-auth', keep); }
  // signed out: no local profile at all, and nothing is saved
  mem.delete('dms-auth');
  try {
    assert.equal(api.getDoctor().spec, '');
    await api.saveDoctor({ hosp: 'X' });
    assert.equal([...mem.keys()].filter(k => k.startsWith('dms-doctor@')).join(), 'dms-doctor@d1');
  } finally { mem.set('dms-auth', keep); }
});

test('before the data arrives there is no name at all, and the photo is initials', () => {
  const d = api.getDoctor();
  assert.equal(d.name, '');
  assert.equal(d.email, '');
  assert.equal(api.docPhoto(d), '');
  assert.equal(d.spec, 'Endocrinology');
});

test('name and email come from GET /doctor, fetched once with the first page data', async () => {
  await api.getPatients();
  const d = api.getDoctor();
  assert.equal(d.name, 'Dr. Account');
  assert.equal(d.email, 'account@example.com');
  api.getDoctor(); api.getDoctor();
  assert.equal(calls.filter(p => p === '/doctor').length, 1);
});

test('reading the doctor never writes to storage', () => {
  const before = writes, snapshot = mem.get('dms-doctor@d1');
  for (let i = 0; i < 5; i++) api.getDoctor();
  api.docPhoto();
  assert.equal(writes, before);
  assert.equal(mem.get('dms-doctor@d1'), snapshot);
});

test('saving never stores a name or email, and they keep coming from the account', async () => {
  await api.saveDoctor({ name: 'Typed Name', email: 'typed@example.com', hosp: 'City Hospital', notif: { crit: 0 } });
  const s = stored();
  assert.equal('name' in s, false);
  assert.equal('email' in s, false);
  assert.equal(s.hosp, 'City Hospital');
  assert.equal(s.spec, 'Endocrinology');
  const d = api.getDoctor();
  assert.equal(d.name, 'Dr. Account');
  assert.equal(d.email, 'account@example.com');
  assert.equal(d.hosp, 'City Hospital');
});

test('a name or email put into storage by hand is ignored', () => {
  mem.set('dms-doctor@d1', JSON.stringify({ ...stored(), name: 'Injected', email: 'x@y.z' }));
  assert.equal(api.getDoctor().name, 'Dr. Account');
  assert.equal(api.getDoctor().email, 'account@example.com');
});

test('with the backend the bundled picture is never used; an uploaded photo stays a local preference', async () => {
  assert.equal(api.docPhoto({ photo: 'default' }), '');
  await api.saveDoctor({ photo: 'data:image/png;base64,AAAA' });
  assert.equal(api.docPhoto(), 'data:image/png;base64,AAAA');
  await api.saveDoctor({ photo: null });
  assert.equal(api.docPhoto(), '');
});

test('Profile: name and email are read-only, Edit opens only the local fields and focuses the first one', () => {
  const p = src('../js/pages/profile.js');
  assert.match(p, /const ACCOUNT = \[\['name', 'text'\], \['email', 'email'\]\];/);
  assert.match(p, /const LOCAL = \[\['spec', 'text'\], \['hosp', 'text'\], \['phone', 'tel'\], \['loc', 'text'\]\];/);
  // the account inputs: readonly, never required, never unlocked (only [data-local] inputs are)
  const acct = p.match(/\$\{ACCOUNT\.map\([^\n]*/)[0];
  assert.match(acct, /readonly aria-readonly="true"/);
  assert.doesNotMatch(acct, /required|data-local/);
  assert.match(p.match(/\$\{LOCAL\.map\([^\n]*/)[0], /required readonly data-local/);
  assert.match(p, /querySelectorAll\('input\[data-local\]'\)/);
  assert.match(p, /open\[0\]\.focus\(\)/);
  assert.doesNotMatch(p, /input\[name=name\]/);
  assert.doesNotMatch(p, /input\[readonly\]'\)\.forEach/);
  // no pencil next to the name: it would suggest the name can be edited
  assert.match(p, /<h2><span dir="auto">\$\{h\(d\.name\)\}<\/span><\/h2>/);
  // the form saves only the local fields; no email check is left for a field nobody can type in
  assert.match(p, /LOCAL\.map\(\(\[k\]\) => \[k, String\(new FormData\(pinfo\)/);
  assert.doesNotMatch(p, /prof\.msg\.email/);
  assert.match(p, /prof\.from_account/);
  assert.match(p, /prof\.local_only/);
});

test('the sign-in guard runs in the page shell only; the login page never loads it', () => {
  const layout = src('../js/ui/layout.js'), login = src('../js/pages/login.js');
  assert.match(layout, /const AWAY = API_MODE \? requireSignIn\(\) : null;/);
  assert.match(layout, /if \(AWAY\) return AWAY;/);
  assert.doesNotMatch(login, /import[^;]*ui\/layout\.js/);
  assert.doesNotMatch(login, /requireSignIn/);
});

test('the Demo data tag: demo data only, every page and the login card', async () => {
  const layout = src('../js/ui/layout.js'), login = src('../js/pages/login.js');
  assert.match(layout, /\$\{API_MODE \? '' : demoTag\(\)\}/);
  // the login page draws it in the demo branch only (CONFIG.dataSource !== 'api')
  const mockBranch = login.slice(login.indexOf("if (CONFIG.dataSource !== 'api')"), login.indexOf('} else {'));
  assert.match(mockBranch, /\$\{demoTag\(\)\}/);
  assert.doesNotMatch(login.slice(login.indexOf('} else {')), /demoTag/);
  const { demoTag } = await import('../js/ui/components.js');
  assert.match(demoTag(), /^<span class="demo-tag" title="[^"]+">Demo data<\/span>$/);
});

test('the Demo data tag is neutral: no accent and no status color, and it never wraps', () => {
  const css = src('../assets/css/style.css');
  const rules = [...css.matchAll(/([^{}]*\.demo-tag[^{}]*)\{([^}]*)\}/g)].map(m => m[2]).join(';');
  assert.ok(rules.length > 0);
  assert.doesNotMatch(rules, /--accent|--p-primary|--info|--avg|--ok|--ctrl|--high|--p-normal|--p-caution|--p-elevated|--p-critical|--good|--man/);
  assert.match(rules, /background:var\(--field\)/);
  assert.match(rules, /color:var\(--text\)/);
  assert.match(rules, /white-space:nowrap/);
  assert.match(rules, /text-overflow:ellipsis/);
  assert.doesNotMatch(css, /testbanner/);
});

test('new texts exist in English and Arabic', () => {
  for (const k of ['demo.badge', 'demo.badge_hint', 'demo.doctor', 'prof.from_account', 'prof.local_only', 'hr.period_only']) {
    assert.equal(typeof en[k], 'string', 'en ' + k);
    assert.equal(typeof ar[k], 'string', 'ar ' + k);
    assert.notEqual(en[k], ar[k], k);
  }
  assert.deepEqual(Object.keys(en).sort(), Object.keys(ar).sort());
});
