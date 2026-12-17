// Notifications rows (one stretched link per row, the buttons outside it, calm background) and the reminders' origin
// chip (js/ui/components.js notifRow / remRow / remOrigin). Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/notifications.html', search: '?data=mock', hash: '', replace() {} };   // the demo data, chosen explicitly
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { notifRow, notifLink, remRow, remOrigin } = await import('../js/ui/components.js');
const { getNotifications } = await import('../js/data/api.js');
// real notifications of the demo data (every kind it has, in its real shape), plus an SOS call
const REAL = await getNotifications();
const en = (await import('../js/i18n/en.js')).default, ar = (await import('../js/i18n/ar.js')).default;
const css = readFileSync(new URL('../assets/css/style.css', import.meta.url), 'utf8');

const N = (kind, extra = {}) => ({ id: kind + '-1', pid: 3, kind, sev: kind === 'sos' || kind === 'glucose' ? 'crit' : 'warn', at: 1790000000,
  a: kind === 'glucose' ? { v: 600, cls: 'crit_high' } : kind === 'sos' ? { note: 'help', notified: true, seen: false } : { text: 'hi', d: 1 }, ...extra });
const links = html => [...html.matchAll(/<a\b[^>]*>/g)].map(m => m[0]);
// every <a …>…</a> span: nothing interactive may sit inside a link
const anchors = html => [...html.matchAll(/<a\b[^>]*>([\s\S]*?)<\/a>/g)].map(m => m[1]);

test('each notification row has exactly one link to the notification, and the buttons are not inside any link', () => {
  const sample = [N('sos'), ...Object.values(Object.fromEntries(REAL.map(n => [n.kind, n])))];
  assert.ok(new Set(sample.map(n => n.kind)).size >= 4, 'several kinds are covered');
  for (const base of sample) {
    for (const ack of [null, 1790000100]) {
      const n = { ...base, ack }, kind = n.kind, html = notifRow(n, 'Sobhi', 0);
      const open = links(html).filter(a => a.includes('class="nopen"'));
      assert.equal(open.length, 1, kind);
      assert.match(open[0], new RegExp(`href="${notifLink(n, 0).replace(/[?&#.]/g, c => '\\' + c).replace(/&/g, '&amp;')}"`), kind);
      // the only other link is the patient's name (its own action); no second link to the notification
      assert.deepEqual(links(html).filter(a => !a.includes('class="nopen"')).map(a => /class="npat"/.test(a)), [true], kind);
      for (const inner of anchors(html)) assert.doesNotMatch(inner, /<(a|button|input|select)\b/, kind);
      // no "Open" / "Review" cue: the card itself opens; a chevron (hidden from screen readers) is the only hint
      assert.doesNotMatch(html, /\bOpen\b|ncue|>Review</, kind);
      assert.match(html, /<span class="nchev" aria-hidden="true">›<\/span>\s*<\/div>$/, kind);
      assert.equal(/data-ack=/.test(html), !ack && kind !== 'glucose', `${kind} ack button`);
      if (/data-ack=/.test(html)) assert.match(html, /<\/a>[\s\S]*<button class="btn sm" data-ack=/);
    }
  }
});

test('the row link only navigates: opening never marks anything reviewed', () => {
  const page = readFileSync(new URL('../js/pages/notifications.js', import.meta.url), 'utf8');
  // the only state change on the page is the explicit "Mark reviewed" button
  assert.match(page, /\$\$\('\[data-ack\]'\)\.forEach\(b => b\.onclick = async \(\) => \{/);
  assert.match(page, /try \{ await ackNotification\(Number\(b\.dataset\.pid\), b\.dataset\.ack\); \}/);
  assert.equal((page.match(/ackNotification\(/g) ?? []).length, 1);
  assert.doesNotMatch(page, /\.nopen|\.nrow/);   // no script on the row or its link
});

test('only SOS rows are marked for the faint tint; the row link covers the card with the buttons above it', () => {
  assert.match(notifRow(N('sos'), 'Sobhi'), /class="row nrow crit sos"/);
  assert.match(notifRow(N('glucose'), 'Sobhi'), /class="row nrow crit"/);
  assert.match(notifRow(N('request'), 'Sobhi'), /class="row nrow ctrl"/);
  assert.match(css, /\.nrow \.nopen::after\{content:'';position:absolute;inset:0;border-radius:inherit;z-index:0\}/);
  assert.match(css, /\.nrow :is\(\.npat,button\)\{position:relative;z-index:1\}/);
  assert.match(css, /\.nrow:has\(\.nopen:focus-visible\)\{outline:2px solid var\(--accent\)/);
  assert.match(css, /\.row\.nrow:not\(\.sos\),\[data-theme=dark\] \.row\.nrow:not\(\.sos\),:root:not\(\[data-theme=dark\]\) \.row\.nrow:not\(\.sos\)\{background:var\(--panel\)\}/);
  assert.match(css, /\.row\.nrow\{position:relative;cursor:pointer;grid-template-columns:minmax\(0,1fr\) 9em 8em 14em 1em;/);   // same column widths in every row
  // the hover is neutral: border and background only, no movement and no new color
  const hover = [...css.matchAll(/\.row\.nrow[^{]*:hover[^{]*\{([^}]*)\}/g)].map(m => m[1]).join(';');
  assert.doesNotMatch(hover, /--accent|--ok|--info|--avg/);
  assert.match(hover, /transform:none/);
});

const R = (extra) => ({ id: 'r1', pid: 3, type: 'med', title: 'Metformin 500 mg', at: 1790000000, rep: 'daily', st: 'up', ...extra });

test('one origin chip per reminder, from its real data', () => {
  const cases = [
    [R({ src: 'prescription' }), 'auto', 'Auto · Prescription'],
    [R({ type: 'visit', src: 'doctor' }), 'auto', 'Auto · Consultation'],
    [R({ type: 'glu', src: 'doctor' }), 'you', 'Set by you'],
    [R({ type: 'custom', src: 'patient' }), 'patient', 'Set by patient'],
    [R({ type: 'glu', src: 'system' }), 'auto', 'Auto · Follow-up protocol'],
  ];
  for (const [r, kind, label] of cases) {
    assert.deepEqual(remOrigin(r).filter((_, i) => i !== 1), [kind, label]);
    const html = remRow(r, 'Sobhi');
    assert.equal([...html.matchAll(/class="rorig /g)].length, 1, label);
    assert.match(html, new RegExp(`<span class="rorig o-${kind}"><svg[^]*?</svg><span>${label}</span></span>`));
    assert.doesNotMatch(html, /class="rng"/);   // no second origin text under the status pill
    assert.doesNotMatch(html, /\bAI\b|sparkle/i);
  }
  assert.equal(remOrigin(R({ src: 'unknown' })), null);
  assert.equal([...remRow(R({ src: 'doctor', type: 'glu' }), 'S', '<button class="lnk del">Delete</button>').matchAll(/rorig|del/g)].length, 2);
});

test('the origin chip is neutral (no status or accent color)', () => {
  const rules = [...css.matchAll(/([^{}]*\.rorig[^{}]*)\{([^}]*)\}/g)].map(m => m[2]).join(';');
  assert.match(rules, /background:var\(--field\)/);
  assert.match(rules, /color:var\(--mute\)/);
  assert.doesNotMatch(rules, /--accent|--ok|--ctrl|--high|--info|--avg|--p-/);
});

test('the reminders wording is in English and Arabic, and the old origin texts are gone', () => {
  for (const k of ['rorig.rx', 'rorig.cons', 'rorig.you', 'rorig.patient', 'rorig.system']) {
    assert.equal(typeof en[k], 'string', k); assert.equal(typeof ar[k], 'string', k);
  }
  for (const k of ['rem.from_rx', 'rem.from_cons', 'rem.view_only', 'rsrc.doctor', 'rsrc.prescription', 'n.open']) assert.equal(k in en || k in ar, false, k);
  assert.deepEqual(Object.keys(en).sort(), Object.keys(ar).sort());
});
