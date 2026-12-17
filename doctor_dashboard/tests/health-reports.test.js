// Health reports (PDF) in the dashboard (js/data/api.js getHealthReports / healthReportPdf / markHealthReportReviewed,
// js/data/http.js fetchPdf, js/ui/health-reports.js): always from the backend with the doctor's token, never a public
// link, nothing after an unlink, a test report is marked, "new" until reviewed. fetch and storage are fakes. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
const store = () => ({ getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k), clear: () => mem.clear() });
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.location = { pathname: '/doctor_dashboard/patient.html', search: '', hash: '', replace() {} };
globalThis.document = globalThis.document ?? { documentElement: {}, cookie: '' };

const { CONFIG } = await import('../js/config.js');
const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
const pdfRes = (status, bytes) => ({ ok: status >= 200 && status < 300, status, blob: async () => new Blob([bytes], { type: 'application/pdf' }) });
const REPORTS = [
  { id: 'test_u1_20261215T1800', patientId: 1, firstDay: '2026-12-02', lastDay: '2026-12-15', generatedAt: 1797359060, deliveredAt: 1797359060, reviewed: false, test: true },
  { id: 'u1_2026-11-17', patientId: 1, firstDay: '2026-11-17', lastDay: '2026-11-30', generatedAt: 1796090400, deliveredAt: 1796090400, reviewed: true, test: false },
];
let calls = [], linked = true, body = '%PDF-1.7 report';
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace(CONFIG.apiBaseUrl, ''), method = init.method ?? 'GET';
  calls.push({ path, method, auth: init.headers?.Authorization, cache: init.cache });
  if (path === '/patients/1/reports') return linked ? json(200, REPORTS) : json(404, { detail: 'Patient not found' });
  if (path.startsWith('/patients/1/reports/') && path.includes('/pdf')) return linked ? pdfRes(200, body) : json(404, { detail: 'Report not found' });
  if (path.startsWith('/patients/1/notifications/') && method === 'POST') return json(204, null);
  return json(404, { detail: 'not found' });
};
let n = 0;
const page = () => import(`../js/data/api.js?hr=${++n}`);
const reset = () => { mem.clear(); calls = []; linked = true; body = '%PDF-1.7 report';
  mem.set('dms-auth', JSON.stringify({ idToken: 'id-1', refreshToken: 'r-1', exp: Date.now() + 3600e3 })); };

test('the list comes from the backend with the doctor token, test reports flagged', async () => {
  reset();
  const a = await page();
  const list = await a.getHealthReports(1);
  assert.deepEqual(list.map(r => [r.id, r.test, r.reviewed]), [['test_u1_20261215T1800', true, false], ['u1_2026-11-17', false, true]]);
  assert.deepEqual(calls.map(c => [c.method, c.path, c.auth]), [['GET', '/patients/1/reports', 'Bearer id-1']]);
});

test('the PDF is fetched with the token in the header, in the dashboard language, never cached', async () => {
  reset();
  const a = await page();
  const blob = await a.healthReportPdf(1, 'u1_2026-11-17');
  assert.equal(blob.type, 'application/pdf');
  const ar = await a.healthReportPdf(1, 'u1_2026-11-17', 'ar');
  assert.ok(ar);
  const [en, arCall] = calls;
  assert.equal(en.path, '/patients/1/reports/u1_2026-11-17/pdf?lang=en');
  assert.equal(arCall.path, '/patients/1/reports/u1_2026-11-17/pdf?lang=ar');
  assert.equal(en.auth, 'Bearer id-1');
  assert.equal(en.cache, 'no-store');
  assert.ok(!en.path.includes('id-1'), 'the token is never in the address');
});

test('something that is not a PDF is refused', async () => {
  reset(); body = '<html>login</html>';
  const a = await page();
  await assert.rejects(a.healthReportPdf(1, 'u1_2026-11-17'), /not a PDF/);
});

test('after an unlink nothing is listed or opened (404)', async () => {
  reset();
  const a = await page();
  linked = false;
  await assert.rejects(a.getHealthReports(1), /404/);
  await assert.rejects(a.healthReportPdf(1, 'u1_2026-11-17'), e => e.status === 404);
});

test('opening marks the report reviewed through the notification review', async () => {
  reset();
  const a = await page();
  await a.markHealthReportReviewed(1, 'test_u1_20261215T1800');
  const post = calls.find(c => c.method === 'POST');
  assert.equal(post.path, '/patients/1/notifications/report-test_u1_20261215T1800/ack');
});

test('the rows show period, creation date, New and Test report; empty list says so', async () => {
  reset();
  const { healthReportRows } = await import('../js/ui/health-reports.js');
  const html = healthReportRows(REPORTS);
  assert.equal((html.match(/class="row pl hrp-row"/g) || []).length, 2);
  assert.equal((html.match(/b-new/g) || []).length, 1, 'only the unreviewed one is new');
  assert.equal((html.match(/b-test/g) || []).length, 1, 'only the test report is marked');
  assert.match(html, /data-open="u1_2026-11-17"/);
  assert.match(html, /data-dl="test_u1_20261215T1800"/);
  assert.match(html, /2026/);
  assert.match(healthReportRows([]), /id="hrp-empty"/);
});
