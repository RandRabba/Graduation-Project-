// Health reports (PDF) in the patient file's Reports tab: the automatic 14-day reports the backend delivered to this
// doctor while the patient is linked (backend/app/api/v1/reports.py). Each row: period, creation date, New (not yet
// reviewed), Test report; Open shows the PDF in the page, Download saves it. The PDF is fetched with the doctor's
// token (data/http.js fetchPdf) and shown from a temporary blob: URL that only this page can use, dropped when
// another report is opened or the page closes. Nothing is cached. Opening or downloading marks the report reviewed.
import { t, tt, ldate, DF, dateRange } from '../core/i18n.js';
import { h, ic } from '../core/dom.js';
import { API_MODE, getHealthReports, healthReportPdf, markHealthReportReviewed } from '../data/api.js';
import { listen, onLeave } from './scope.js';

const day = iso => { const [y, m, d] = String(iso).split('-').map(Number); return Math.floor(Date.UTC(y, m - 1, d, 12) / 1000); };

/** The rows of the list (pure: tested in tests/health-reports.test.js). */
export function healthReportRows(list) {
  if (!list.length) return `<p class="txt" id="hrp-empty">${tt('hrp.empty')}</p>`;
  return list.map(r => `<div class="row pl hrp-row" data-rid="${h(r.id)}">
    <div class="who"><div class="ico">${ic('report')}</div><div>
      <b>${h(dateRange(day(r.firstDay), day(r.lastDay)))}</b>
      <small>${tt('hrp.created', { d: ldate(DF.DATE_TIME, r.generatedAt) })}</small>
      <span class="hrp-tags">${r.reviewed ? '' : `<span class="pill b-new">${tt('hrp.new')}</span>`}${r.test ? ` <span class="pill b-test">${tt('hrp.test')}</span>` : ''}</span>
    </div></div>
    <span class="hrp-act"><button class="btn sm" data-open="${h(r.id)}">${tt('hrp.open')}</button>
      <button class="btn sm ghost" data-dl="${h(r.id)}">${tt('hrp.download')}</button></span>
  </div>`).join('');
}

/** Static frame of the section, filled by mountHealthReports. */
export const healthReportsFrame = () => `<section class="card hrp" id="hrp" aria-labelledby="hrp-h">
  <div class="bar"><h2 id="hrp-h">${tt('hrp.title')}</h2></div>
  <p class="note">${tt('hrp.intro')}</p>
  <div id="hrp-list" aria-live="polite">${API_MODE ? `<p class="txt">${tt('hrp.loading')}</p>` : `<p class="txt">${tt('hrp.demo')}</p>`}</div>
  <p class="errmsg" id="hrp-err" role="alert" hidden></p>
  <div id="hrp-view" hidden><iframe title="${h(t('hrp.preview'))}" id="hrp-frame"></iframe></div>
</section>`;

export async function mountHealthReports(root, { pid, onChange } = {}) {
  if (!API_MODE || !root) return;
  const $ = s => root.querySelector(s);
  const list = $('#hrp-list'), err = $('#hrp-err'), view = $('#hrp-view'), frame = $('#hrp-frame');
  let reports = [], shownUrl = null;
  const fail = key => { err.textContent = t(key); err.hidden = false; };
  const drop = () => { if (shownUrl) URL.revokeObjectURL(shownUrl); shownUrl = null; };
  listen(globalThis, 'pagehide', drop); onLeave(drop);

  async function load() {
    err.hidden = true;
    try {
      reports = await getHealthReports(pid);
      list.innerHTML = healthReportRows(reports);
      onChange?.(reports.filter(r => !r.reviewed).length);
    } catch {
      list.innerHTML = `<button class="btn sm ghost" id="hrp-retry">${tt('hrp.retry')}</button>`;
      fail('hrp.load_fail');
      $('#hrp-retry').onclick = load;
    }
  }

  async function pdf(rid, button) {
    err.hidden = true; button.disabled = true;
    try {
      const blob = await healthReportPdf(pid, rid);
      const r = reports.find(x => x.id === rid);
      if (r && !r.reviewed) {
        await markHealthReportReviewed(pid, rid).catch(() => {});
        r.reviewed = true;
      }
      return blob;
    } catch (e) {
      // 404: the patient is no longer linked (or the report is not this doctor's): reload the list, which empties
      fail(e?.status === 404 ? 'hrp.gone' : 'hrp.open_fail');
      if (e?.status === 404) await load();
      return null;
    } finally { button.disabled = false; }
  }

  list.addEventListener('click', async ev => {
    const open = ev.target.closest?.('[data-open]'), dl = ev.target.closest?.('[data-dl]');
    if (!open && !dl) return;
    const rid = (open || dl).dataset[open ? 'open' : 'dl'];
    const blob = await pdf(rid, open || dl);
    if (!blob) return;
    drop();
    shownUrl = URL.createObjectURL(blob);
    if (open) { frame.src = shownUrl; view.hidden = false; view.scrollIntoView?.({ behavior: 'smooth' }); }
    else {
      const a = document.createElement('a');
      const r = reports.find(x => x.id === rid);
      a.href = shownUrl; a.download = `${r?.test ? 'test-report' : 'health-report'}-${r?.firstDay}-${r?.lastDay}.pdf`;
      document.body.appendChild(a); a.click(); a.remove();
    }
    list.innerHTML = healthReportRows(reports);
    onChange?.(reports.filter(r => !r.reviewed).length);
  });

  await load();
}
