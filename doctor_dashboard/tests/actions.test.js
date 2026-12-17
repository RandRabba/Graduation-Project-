// Failures are visible: saveThen (continue only on success), the error banner after a page is drawn
// (js/ui/actions.js), and the reminder form (js/pages/reminders.js). Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/reminders.html', search: '?data=mock', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { saveThen, showErrorBanner, installErrorBanner, errorBannerHtml } = await import('../js/ui/actions.js');
const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;
const src = rel => readFileSync(new URL(rel, import.meta.url), 'utf8');

// A tiny page: optional #boot (still loading) and a top bar the banner goes under
const fakeDoc = ({ loading = false } = {}) => {
  const inserted = [], clicks = [];
  const top = { insertAdjacentHTML: (where, html) => inserted.push([where, html]) };
  return { inserted, clicks,
    getElementById: id => (id === 'boot' && loading ? {} : null),
    querySelector: sel => (sel === 'main > .top' ? top : sel === '.errbar' ? (inserted.length ? {} : null) : null),
    addEventListener: (type, fn) => clicks.push([type, fn]) };
};

test('saveThen continues only on success; a failure calls fail and never continues', async () => {
  const log = [];
  assert.equal(await saveThen(async () => { throw new Error('POST /reminders: 405'); }, { done: () => log.push('done'), fail: () => log.push('fail') }), false);
  assert.deepEqual(log, ['fail']);
  log.length = 0;
  assert.equal(await saveThen(async () => {}, { done: () => log.push('done'), fail: () => log.push('fail') }), true);
  assert.deepEqual(log, ['done']);
});

test('the reminder form: a rejected save shows the message, keeps the values and does not navigate', () => {
  const p = src('../js/pages/reminders.js');
  const submit = p.slice(p.indexOf("$('#rform').onsubmit"));
  assert.match(submit, /await saveThen\(\(\) => addReminder\(\{ pid, type, title, at: ts, rep, \.\.\.\(notes \? \{ notes \} : \{\}\) \}\),\s*\{ done: \(\) => go\(back\), fail: \(\) => \{ show\('rem\.err_save'\); btn\.disabled = false; \} \}\);/);
  // the only navigation after saving is inside done; the form is not reset on failure
  assert.equal([...submit.split('\n};')[0].matchAll(/go\(back\)/g)].length, 1);
  assert.doesNotMatch(submit.split('\n};')[0], /\.reset\(\)/);
  assert.match(submit, /btn\.disabled = true;/);
});

test('the reminder form can be disabled with a note behind one switch (off with real data only); demo data unchanged', () => {
  const p = src('../js/pages/reminders.js');
  assert.match(p, /^const REMINDER_SEND_READY = (true|false);$/m);
  assert.match(p, /const canSend = !API_MODE \|\| REMINDER_SEND_READY, off = canSend \? '' : ' disabled';/);
  assert.match(p, /\$\{canSend \? '' : `<p class="hint rnote" id="rnote">\$\{tt\('rem\.send_na'\)\}<\/p>`\}/);
  // every control of the form, the button included, is disabled when sending is not available
  const form = p.slice(p.indexOf('<form class="rform"'), p.indexOf('</form>'));
  assert.equal([...form.matchAll(/<(select|input|textarea|button)\b/g)].length, [...form.matchAll(/\$\{off\}/g)].length);
  assert.match(p, /if \(!canSend\) return show\('rem\.send_na'\);/);
});

test('the error banner waits while the page loads, then shows once under the top bar', () => {
  const loading = fakeDoc({ loading: true });
  assert.equal(showErrorBanner(loading), false);
  assert.deepEqual(loading.inserted, []);
  const d = fakeDoc();
  assert.equal(showErrorBanner(d), true);
  assert.equal(showErrorBanner(d), true);   // not twice
  assert.equal(d.inserted.length, 1);
  assert.equal(d.inserted[0][0], 'afterend');
  const html = d.inserted[0][1];
  assert.match(html, /^<div class="errbar" role="alert"><span>Something went wrong\. Your change was not saved\.<\/span><button type="button" class="errbar-x" aria-label="Dismiss"/);
});

test('an unhandled failure after the page is drawn shows the banner, without any error details', () => {
  const handlers = {}, win = { addEventListener: (type, fn) => { handlers[type] = fn; } }, d = fakeDoc();
  installErrorBanner(win, d);
  assert.ok(handlers.unhandledrejection && handlers.error);
  handlers.unhandledrejection({ reason: new Error('POST http://127.0.0.1:8000/api/v1/reminders: 405 Bearer abc') });
  assert.equal(d.inserted.length, 1);
  assert.doesNotMatch(d.inserted[0][1], /405|http|Bearer|reminders/);
  assert.ok(d.clicks.some(([type]) => type === 'click'), 'the banner can be dismissed');
  // installed once the page's content is drawn (mount), so a failure before that shows the content-area error instead
  assert.match(src('../js/ui/layout.js'), /\$\('#page'\)\.innerHTML = body;\r?\n[^\n]*scrollTop[^\n]*\r?\n\s*wireTabs\(\);\r?\n\s*\/\/[^\n]*\r?\n\s*installErrorBanner\(\);/);
  assert.equal(errorBannerHtml(), errorBannerHtml());
});

test('the banner uses palette tokens only; new texts exist in English and Arabic', () => {
  const css = src('../assets/css/style.css');
  const rules = [...css.matchAll(/([^{}]*\.errbar[^{}]*)\{([^}]*)\}/g)].map(m => m[2]).join(';');
  assert.ok(rules.length > 0);
  assert.doesNotMatch(rules, /#[0-9a-f]{3,8}\b|rgb\(|hsl\(/i);
  for (const k of ['err.not_saved', 'err.dismiss', 'rem.err_save', 'rem.send_na']) {
    assert.equal(typeof en[k], 'string', k); assert.equal(typeof ar[k], 'string', k); assert.notEqual(en[k], ar[k], k);
  }
  assert.deepEqual(Object.keys(en).sort(), Object.keys(ar).sort());
});
