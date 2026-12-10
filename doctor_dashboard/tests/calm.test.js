// "Color only carries meaning" (assets/css/style.css, the Calm color block): stat tiles and patient cards / rows are
// neutral (no accent fill or border), status shows in the stripe + pill (+ icon / number), and the status text on the
// lighter light-mode tint keeps WCAG AA. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/patients.html', search: '?data=mock', hash: '', replace() {} };   // the demo data, chosen explicitly
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const here = new URL('.', import.meta.url);
const css = readFileSync(new URL('../assets/css/style.css', here), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
const homeJs = readFileSync(new URL('../js/pages/home.js', here), 'utf8');

// Every rule in file order (inside @media too): { sel, decls: {prop: value} }
const rules = [];
for (const m of css.matchAll(/([^{}@]+)\{([^{}]*)\}/g)) {
  const sel = m[1].trim(), decls = {};
  for (const d of m[2].split(';')) { const i = d.indexOf(':'); if (i > 0) decls[d.slice(0, i).trim()] = d.slice(i + 1).trim(); }
  rules.push({ sel, decls });
}
// The last value of a property among the rules whose selector mentions every token of `needles` and none of `exclude`.
// Dark-only rules ([data-theme=dark] ...) are left out unless asked for; a descendant part (a space) only counts when
// a needle asks for one
function last(prop, needles, { exclude = [/^\[data-theme=dark\]/] } = {}) {
  let v = null;
  for (const r of rules) {
    const parts = r.sel.split(/,(?![^(]*\))/).map(s => s.trim());
    const desc = needles.some(n => /\s/.test(n.trim()) || n.startsWith(' ') || n.startsWith(':root'));
    if (!parts.some(p => needles.every(n => p.includes(n)) && !exclude.some(x => x.test(p)) && (desc || !/\s/.test(p)))) continue;
    if (r.decls[prop] !== undefined) v = r.decls[prop];
  }
  return v;
}
const ACCENTISH = /var\(--(accent|avg|avg-b|info|info-b|await|await-bg|accent-soft)\)/;

test('stat tiles are neutral cards: panel fill, one hairline border, no accent fill or border', () => {
  for (const cls of ['.c-avg', '.c-info', '.c-await', '.c-ok', '.c-ctrl', '.c-high']) {
    assert.equal(last('background', ['.card', cls]), 'var(--panel)', `${cls} background`);
    assert.equal(last('border', ['.card', cls]), '1px solid var(--line)', `${cls} border`);
  }
  // after the neutral rule, nothing gives a tile an accent fill or border again (light)
  const start = rules.findIndex(r => r.sel.startsWith('.card:is(.c-avg,.c-info,.c-await,.c-ok,.c-ctrl,.c-high)'));
  assert.ok(start > 0);
  for (const r of rules.slice(start)) {
    if (!/\.c-(avg|info|await|ok|ctrl|high)/.test(r.sel) || / \.ico/.test(r.sel)) continue;
    for (const p of ['background', 'border', 'border-color', 'border-inline-start-color']) assert.doesNotMatch(r.decls[p] ?? '', ACCENTISH, `${r.sel} ${p}`);
  }
  // the information tiles show the accent only in the icon, on its soft surface
  assert.equal(last('background', ['.card', '.c-info', ' .ico']), 'var(--accent-soft)');
  assert.equal(last('color', ['.card', '.c-info', ' .ico']), 'var(--accent)');
});

test('only a status tile keeps its status: a 4px status stripe, the status icon circle and number', () => {
  for (const [cls, t] of [['.c-ok', 'ok'], ['.c-ctrl', 'ctrl'], ['.c-high', 'high']]) {
    assert.equal(last('border-inline-start', ['.card', cls]), `4px solid var(--${t}-t)`);
    assert.equal(last('background', ['.card', cls, ' .ico']), `var(--${t}-p)`);
    assert.equal(last('color', [`.card${cls} b`], { exclude: [/^\[data-theme=dark\]/, /span/] }), `var(--${t}-t)`);
  }
  // the Home tiles: Critical patients is the only status tile; Total / Awaiting / Needing review are neutral
  assert.match(homeJs, /sumCard\('crit', 'c-high'/);
  for (const k of ["'all', 'c-info'", "null, 'c-await'", "null, 'c-avg'"]) assert.ok(homeJs.includes(k), k);
  // the selected filter tile: a thin accent ring only
  assert.equal(last('outline', ['.sumcard.on']), '1px solid var(--accent)');
});

test('patient cards and Home rows: hairline border, 4px status stripe, faint 5% tint in light (5.5% on hover)', () => {
  for (const [st, t] of [['.st-crit', 'high'], ['.st-ctrl', 'ctrl'], ['.st-ok', 'ok']]) {
    for (const el of ['.pr', '.pcard']) {
      assert.equal(last('border-color', [':is(.pr,.pcard):is(.st-crit,.st-ctrl,.st-ok)']), 'var(--line)');
      assert.equal(last('border-inline-start-color', [`:is(.pr,.pcard)${st}`]), `var(--${t}-t)`);
      assert.equal(last('background', [':root:not([data-theme=dark])', `:is(.pr,.pcard)${st}`], { exclude: [/:hover/] }), `color-mix(in srgb,var(--${t}-t) 5%,var(--panel))`, `${el}${st}`);
    }
    assert.equal(last('background', [':root:not([data-theme=dark])', `:is(.pr,.pcard)${st}:hover`]), `color-mix(in srgb,var(--${t}-t) 5.5%,var(--panel))`);
    // hovering a Home row keeps its status stripe (no accent border over it)
    assert.equal(last('border-inline-start-color', [`.pr${st}:hover`]), `var(--${t}-t)`);
    assert.equal(last('border-inline-start-color', ['[data-theme=dark]', ` .pr${st}:hover`], { exclude: [] }), `var(--${t}-t)`);
  }
  assert.equal(last('border-inline-start-width', [':is(.pr,.pcard)']), '4px');
});

test('the card and row markup keeps the stripe class and the status pill', async () => {
  const { getPatients } = await import('../js/data/api.js');
  const { patientCard } = await import('../js/ui/patient-card.js');
  for (const p of Object.values(await getPatients())) {
    const html = patientCard(p);
    assert.match(html, new RegExp(`<article class="pcard st-${p.status ?? 'none'}"`));
    assert.match(html, /<span class="pill b-(ok|ctrl|crit|none)">/);
  }
  assert.match(homeJs, /class="pr st-\$\{p\.status \?\? 'none'\}"/);
  assert.match(homeJs, /statusPill\(p\.status\)/);
});

test('pills are soft in light (no solid red); "Awaiting initial consultation" and avatars are not status colored', () => {
  for (const [sel, t] of [['.pill.b-ok', 'ok'], ['.pill.b-ctrl', 'ctrl'], ['.pill:is(.b-crit,.b-high,.b-low)', 'high']]) {
    assert.equal(last('background', [':root:not([data-theme=dark])', sel]), `color-mix(in srgb,var(--${t}-t) 5%,var(--panel))`, sel);
    assert.equal(last('color', [':root:not([data-theme=dark])', sel]), `var(--${t}-t)`, sel);
  }
  assert.equal(last('background', ['.pill.b-await']), 'var(--field)');
  assert.equal(last('color', ['.pill.b-await']), 'var(--mute)');
  assert.equal(last('background', ['.avatar:not(.pic)']), 'var(--accent-soft)');
  assert.equal(last('color', ['.avatar:not(.pic)']), 'var(--accent)');
});

// ===== Contrast of the new tints (light): the same resolver idea as tests/palette.test.js =====
const tok = {};
for (const r of rules) if (r.sel === ':root') Object.assign(tok, Object.fromEntries(Object.entries(r.decls).filter(([k]) => k.startsWith('--'))));
const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const val = v => { v = v.trim(); if (v.startsWith('var(')) return val(tok[v.slice(4, -1)]); if (v.startsWith('#')) return hex(v); throw new Error(v); };
const mix = (a, p, b) => a.map((x, i) => x * p + b[i] * (1 - p));
const lum = c => { const l = x => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }; return 0.2126 * l(c[0]) + 0.7152 * l(c[1]) + 0.0722 * l(c[2]); };
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const panel = val('var(--panel)');

test('light: Normal and Critical text on the 5% (and 5.5% hover) tint meet WCAG AA 4.5', () => {
  for (const t of ['--ok-t', '--high-t']) for (const p of [0.05, 0.055]) {
    const c = val(`var(${t})`), r = ratio(c, mix(c, p, panel));
    assert.ok(r >= 4.5, `${t} on ${p * 100}%: ${r.toFixed(2)}`);
  }
  // the neutral "Awaiting" pill: muted text on the field color
  assert.ok(ratio(val('var(--mute)'), val('var(--field)')) >= 4.5);
});

test('KNOWN LIMIT of the Patient palette: Controlled (caution) text cannot reach 4.5 on any light surface (4.35 on white, 4.10 on its 5% tint), still at least 3', () => {
  const c = val('var(--ctrl-t)'), onWhite = ratio(c, panel), onTint = ratio(c, mix(c, 0.05, panel));
  assert.ok(Math.abs(onWhite - 4.35) < 0.02 && Math.abs(onTint - 4.10) < 0.02, `${onWhite.toFixed(2)} / ${onTint.toFixed(2)}`);
  assert.ok(onTint >= 3);
});

test('KNOWN LIMIT of the Patient palette: the avatar initial (accent on its soft surface) is 4.00:1, below 4.5, at least 3', () => {
  const r = ratio(val('var(--accent)'), val('var(--accent-soft)'));
  assert.ok(Math.abs(r - 4.0) < 0.02 && r >= 3, r.toFixed(2));
});
