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
let account = { id: 'd1', name: 'Dr. Account', email: 'account@example.com', specialty: '', hospital: '', phone: '', location: '' }, putFails = false;
const puts = [];
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, '');
  calls.push(path);
  if (path === '/doctor' && init.method === 'PUT') {
    if (putFails) return json(503, { detail: 'down' });
    const b = JSON.parse(init.body); puts.push(b);
    account = { ...account, name: b.name, specialty: b.specialty, hospital: b.hospital, phone: b.phone, location: b.location };
    return json(200, account);
  }
  if (path === '/doctor') return json(200, account);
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

test('with the backend the profile details are the backend\'s only: never this browser\'s copies, demo values or the role', async () => {
  const d = api.getDoctor();
  assert.equal(d.hosp, '');
  assert.equal(d.loc, '');
  assert.equal(d.phone, '');
  assert.equal(d.spec, '', 'an older copy kept in this browser (spec: Endocrinology) is not shown');
  assert.equal(d.unit, 'mmol/L', 'display preferences stay in this browser');
  // another account on the same browser sees nothing of d1's
  const keep = mem.get('dms-auth');
  mem.set('dms-auth', JSON.stringify({ idToken: jwt('d2'), refreshToken: 'r-2', exp: Date.now() + 3600e3 }));
  try {
    const o = api.getDoctor();
    assert.deepEqual([o.spec, o.hosp, o.loc, o.phone, o.unit], ['', '', '', '', 'mg/dL']);
    mem.delete('dms-doctor@d2');
  } finally { mem.set('dms-auth', keep); }
  // signed out: no local profile at all, and nothing is saved
  mem.delete('dms-auth');
  try {
    assert.equal(api.getDoctor().spec, '');
    await api.saveDoctor({ unit: 'mg/dL' });
    assert.equal([...mem.keys()].filter(k => k.startsWith('dms-doctor@')).join(), 'dms-doctor@d1');
  } finally { mem.set('dms-auth', keep); }
});

test('before the data arrives there is no name at all, and the photo is initials', () => {
  const d = api.getDoctor();
  assert.equal(d.name, '');
  assert.equal(d.email, '');
  assert.equal(api.docPhoto(d), '');
  assert.equal(d.spec, '');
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

test('saving sends the name and details to PUT /doctor (never the email), and keeps nothing of them in this browser', async () => {
  await api.saveDoctor({ name: 'Dr. Typed Name', email: 'typed@example.com', hosp: 'City Hospital', notif: { crit: 0 } });
  assert.deepEqual(puts.at(-1), { name: 'Dr. Typed Name', specialty: '', hospital: 'City Hospital', phone: '', location: '' });
  assert.ok(!JSON.stringify(puts).includes('typed@example.com'), 'the email is never sent with the profile');
  const s = stored();
  assert.equal('name' in s, false);
  assert.equal('email' in s, false);
  assert.equal('hosp' in s, false, 'the hospital is the backend\'s, not kept here');
  assert.deepEqual(s.notif, { crit: 0 }, 'preferences stay in this browser');
  const d = api.getDoctor();
  assert.equal(d.name, 'Dr. Typed Name');
  assert.equal(d.email, 'account@example.com');
  assert.equal(d.hosp, 'City Hospital');
});

test('a failed save rejects and changes nothing', async () => {
  putFails = true;
  try {
    await assert.rejects(api.saveDoctor({ name: 'Dr. Never Saved', hosp: 'Nowhere' }));
    assert.equal(api.getDoctor().name, 'Dr. Typed Name');
    assert.equal(api.getDoctor().hosp, 'City Hospital');
    assert.equal('hosp' in stored(), false);
  } finally { putFails = false; }
});

test('a name, email or profile detail put into storage by hand is ignored', () => {
  mem.set('dms-doctor@d1', JSON.stringify({ ...stored(), name: 'Injected', email: 'x@y.z', hosp: 'Injected Hospital' }));
  assert.equal(api.getDoctor().name, 'Dr. Typed Name');
  assert.equal(api.getDoctor().email, 'account@example.com');
  assert.equal(api.getDoctor().hosp, 'City Hospital');
});

test('with the backend the bundled picture is never used; an uploaded photo stays a local preference', async () => {
  assert.equal(api.docPhoto({ photo: 'default' }), '');
  await api.saveDoctor({ photo: 'data:image/png;base64,AAAA' });
  assert.equal(api.docPhoto(), 'data:image/png;base64,AAAA');
  await api.saveDoctor({ photo: null });
  assert.equal(api.docPhoto(), '');
});

test('Profile: Edit unlocks the name and details (never the email); Save validates and saves; Cancel restores', () => {
  const p = src('../js/pages/profile.js');
  assert.match(p, /const EDITABLE = API_MODE \? \['name', 'spec', 'hosp', 'phone', 'loc'\] : \['spec', 'hosp', 'phone', 'loc'\];/);
  assert.doesNotMatch(p.match(/const EDITABLE[^\n]*/)[0], /email/);
  // every field starts read-only; typing saves nothing (only the submit handler calls saveDoctor for the profile)
  assert.match(p, /placeholder="\$\{tt\('prof\.not_set'\)\}" readonly/);
  assert.equal((p.match(/await saveDoctor\(v\)/g) ?? []).length, 1);
  assert.doesNotMatch(p, /addEventListener\('input'[^\n]*saveDoctor/);
  assert.match(p, /\$\('#cancel'\)\.onclick = \(\) => \{ restore\(\); msg\('#ierr'\); setEditing\(false\); \};/);
  assert.match(p, /listen\(globalThis, 'beforeunload'/);
  assert.match(p, /guardLeave\(\(\) => !dirty\(\) \|\| confirm\(t\('prof2\.leave_q'\)\)\);/);
  assert.match(p, /if \(bad\) \{/);
  // the summary cards and the sign-out card are gone; Log out stays in the sidebar
  assert.doesNotMatch(p, /prof\.card\.|id="signout"|prof\.signout/);
  assert.match(src('../js/ui/layout.js'), /id="logout"/);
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
