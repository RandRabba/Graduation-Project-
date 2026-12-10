// The patient file's Glucose Monitoring tab (js/ui/patient-dashboards.js monitoringView, file: true) with the test
// patients: the period / overview / trends / curve container first, then the Glucose alerts of the reporting period,
// then Recent readings. No second trend chart and no 24 hours / 7 / 14 days select. glucose.html's dashboard has none
// of this. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/patient.html', search: '?data=mock', hash: '', replace() {} };   // the demo data, chosen explicitly
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { getPatients } = await import('../js/data/api.js');   // test data (the default data source)
const { monitoringView } = await import('../js/ui/patient-dashboards.js');
const { DAY, now, addDays } = await import('../js/core/time.js');
const { trendRange } = await import('../js/core/trends.js');
const { ALERT_DAYS } = await import('../js/core/clinical.js');

const ps = await getPatients(), p = Object.values(ps).find(x => x.alerts.length) ?? Object.values(ps)[0];
const link = o => 'patient.html?' + new URLSearchParams(Object.entries(o).filter(([, v]) => v !== null && v !== undefined));
const alerts = { href: a => `patient.html?alert=${a.id}`, ackedAt: () => null };
const file = (q = {}, trends = () => {}) => monitoringView(p, { q: new URLSearchParams(q), link, alerts, presets: false, file: true, trends });
const inPeriod = days => { const { from, to } = trendRange(now(), days); return p.alerts.filter(a => a.at >= from && a.at < addDays(to, 1)).length; };
const alertCount = html => Number(html.match(/<summary><h2>[^<]*<small class="hint">\((\d+)\)/)[1]);

test('order: period, overview, trends and curve; then Glucose alerts; then Recent readings', () => {
  const { html } = file(), at = s => html.indexOf(s);
  assert.ok(at('data-htrends') > 0);
  assert.ok(at('data-htrends') < at('galerts'));
  assert.ok(at('galerts') < at('class="gcard grec"'));
});

test('no second trend chart and no old period select in the patient file', () => {
  const { html } = file();
  assert.doesNotMatch(html, /class="gper"|class="gcard gtrend"|class="chart gchart"/);
});

test('the Glucose alerts follow the reporting period (hp) and show its dates', () => {
  for (const days of [7, 30, 90]) {
    const { html } = file(days === 7 ? {} : { hp: String(days) });
    assert.equal(alertCount(html), inPeriod(days), `${days} days`);
    const { from, to } = trendRange(now(), days);
    assert.match(html, new RegExp(`\\(${inPeriod(days)}\\) · [^<]+${new Date(to * 1000).getFullYear()}</small>`));
    // a period longer than the alerts' window says that older days list none (the dashboard derives alerts itself)
    assert.equal(/class="hint galnote"/.test(html), days > ALERT_DAYS, `${days} days note`);
    assert.ok(from <= to);
  }
  assert.doesNotMatch(file().html, /Last 14 Days/);
});

test('alerts keep their review links and severity', () => {
  const { html } = file({ hp: '30' });
  if (!inPeriod(30)) return;
  assert.match(html, /href="patient\.html\?alert=[^"]+"/);
  assert.match(html, /class="pill b-(crit|low|ctrl)"/);
});

test('a new period redraws the alerts in place and keeps them open', () => {
  let onPeriod = null, mounted = 0;
  const v = file({}, (el, cb) => { mounted++; onPeriod = cb; });
  const details = { open: true };
  const box = { innerHTML: '', querySelector: s => (s === 'details' ? details : null) };
  const opened = [];
  details.setAttribute = (k, val) => opened.push([k, val]);
  const root = { querySelector: s => (s === '[data-htrends]' ? { id: 'ht' } : s === '[data-galerts]' ? box : null), querySelectorAll: () => [] };
  v.wire(root);
  assert.equal(mounted, 1);
  onPeriod(90);
  assert.equal(alertCount(box.innerHTML), inPeriod(90));
  assert.match(box.innerHTML, /class="hint galnote"/);
  assert.deepEqual(opened, [['open', '']]);
});

test('Recent readings: the last 24 hours with their source chips and View all', () => {
  const { html } = file(), recent = p.readings.filter(r => r.at >= now() - DAY && r.at <= now());
  assert.match(html, /class="gcard grec"/);
  if (!recent.length) return;
  assert.equal((html.match(/<tr data-src=/g) ?? []).length, recent.length);
  assert.match(html, /class="seg gchips"/);
  assert.match(html, /class="lnk gmore"/);
});

test('glucose.html keeps its own dashboard: presets, sources and the readings chart, without the patient-file parts', () => {
  const { html } = monitoringView(p, { q: new URLSearchParams(), link, alerts });
  assert.doesNotMatch(html, /data-htrends|data-galerts/);
  assert.match(html, /class="chart gchart"/);
  assert.match(html, /24 Hours|24 hours/);
});
