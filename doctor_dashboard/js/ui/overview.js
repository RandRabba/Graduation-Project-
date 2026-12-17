// The patient file's Overview tab (patient.html#t-ov): a quick, calm clinical glance. Top to bottom:
//   1. Unreviewed notifications: the OV_NOTIF_SHOWN newest rows; the title counts all of them
//   2. Open consultation requests (unchanged)
//   3. Four tiles on the last 14 days (now − 14 days → now, the window of the Statistics page): Latest glucose
//      reading, Average glucose (glucoseStats), Readings in range (core/trends readingStats: every reading, the
//      patient's own targets; never "time in range"), Lowest glucose (readingStats) with the level-2 low episodes of
//      core/analytics episodes (the count the old "Low glucose episodes" tile showed under its number)
//   4. Glucose trend – last 14 days: daily averages of the 14 calendar days (charts.js dailyTrendChart, compact, drawn
//      1 unit = 1 px so it stays about 190 px tall) beside Treatment & follow-up (unchanged)
//   5. Diabetes type, protocol and targets (unchanged), beside Weight (ui/weight-card.js: latest weight, height and BMI
//      of that reading, change, and the weight trend once there are 2 weigh-ins)
// Every number comes from the same core functions as before; this module only arranges and draws them.
import { t, tt, ldate, DF } from '../core/i18n.js';
import { h, ic, url } from '../core/dom.js';
import { DAY, now as nowTs, today, addDays } from '../core/time.js';
import { targets, glucoseStats, dailyMinMax } from '../core/clinical.js';
import { episodes } from '../core/analytics.js';
import { readingStats } from '../core/trends.js';
import { readingLabel, card, notifText, notifLink, NICON, UNIT, auto } from './components.js';
import { dailyTrendChart, dailyTrendLegend, wireTips } from './charts.js';
import { treatmentSummary, protocolSummary, wireDisclosures } from './clinical-ui.js';
import { weightSection } from './weight-card.js';
import { listen } from './scope.js';

export const OV_NOTIF_SHOWN = 3;
// A section header's action: a small outline button, its label then an arrow (mirrored in Arabic by the CSS, .ovbtn).
// goto: a tab of this page (wired by clinical-ui wireTabLinks through data-goto); otherwise a link to another page
const hbtn = (href, key, goto = null) => `<a class="btn ghost sm ovbtn" href="${h(href)}"${goto ? ` data-goto="${goto}"` : ''}><span>${tt(key)}</span>${ic('arrowright')}</a>`;
const tone = st => ({ ok: 'c-ok', ctrl: 'c-ctrl', crit: 'c-high', low: 'c-high' }[st] || 'c-info');

// The numbers of the tiles: the same 14-day window and functions as the Statistics page
export function overviewNumbers(p, t0 = nowTs()) {
  const tg = targets(p), f14 = t0 - 14 * DAY, rs14 = p.readings.filter(r => r.at >= f14 && r.at < t0);
  return { tg, rs14, last: p.readings[0] ?? null, s14: glucoseStats(rs14, tg), ep14: episodes(p, f14, t0), rst: readingStats(rs14, tg) };
}
// The trend: daily average of the actual readings of each of the last 14 calendar days (today included), with the
// lowest / highest reading of each day (core/clinical dailyMinMax), for the days' tooltips
export function overviewTrend(p) {
  const mm14 = dailyMinMax(p.readings, 14);
  return Array.from({ length: 14 }, (_, i) => { const day = addDays(today(), i - 13), end = addDays(day, 1);
    const vs = p.readings.filter(r => r.at >= day && r.at < end).map(r => r.v);
    return { day, n: vs.length, avg: vs.length ? Math.round(vs.reduce((a, v) => a + v, 0) / vs.length) : null,
      min: mm14[i][1]?.min ?? null, max: mm14[i][1]?.max ?? null }; });
}

// p: the patient; id: its number; notifs: this patient's notifications (api.js getNotifications). width: the first
// drawing width of the chart (wire() then draws it at the width it really has)
export function overviewView(p, { id, notifs, t0 = nowTs(), width = 720 }) {
  const { tg, last, s14, ep14, rst } = overviewNumbers(p, t0);
  const trend14 = overviewTrend(p);
  const openN = notifs.filter(n => !n.ack).sort((a, b) => b.at - a.at);
  // Consultation requests not handled yet (their notification is not reviewed), urgent first, then newest
  const openReq = p.requests.filter(r => !notifs.find(x => x.id === r.id)?.ack).sort((a, b) => (!!b.urgent - !!a.urgent) || (b.at - a.at));
  const allLink = h(url('notifications.html', { p: id }));
  const none = !rst.count;

  const notifSec = `<section class="ovnotif">${openN.length ? `<div class="bar sub"><h2>${tt('pf.open_notif')} <small class="hint">(${openN.length})</small></h2>
      ${hbtn(allLink, 'ov.all_notif')}</div>
    <div class="list">${openN.slice(0, OV_NOTIF_SHOWN).map(n => { const x = notifText(n);
      return `<a class="row compact ${n.sev === 'crit' ? 'crit' : n.sev === 'warn' ? 'ctrl' : 'info'}" href="${h(notifLink(n))}"><div class="who"><div class="ico">${ic(NICON[n.kind])}</div><div><b>${h(x.title)}</b><small>${h(ldate(DF.DATE_TIME, n.at))}${x.sub ? ' · ' + auto(x.sub) : ''}</small></div></div><span>${tt('common.chev')}</span></a>`; }).join('')}</div>`
    : `<p class="ovnone">${ic('bell')}<span>${tt('n.none_open')}</span>${hbtn(allLink, 'ov.all_notif')}</p>`}</section>`;

  const reqSec = openReq.length ? `<section class="ovreq" aria-labelledby="ov-req"><h2 class="sub" id="ov-req">${tt('com2.req_h')} <small class="hint">(${openReq.length})</small></h2>
      <div class="reqs">${openReq.map(r => `<article class="reqcard rq-${r.urgent ? 'urgent' : 'open'}"><div class="rq-h">${ic('calendar')}<b>${tt('n.request.' + r.kind)}</b>${r.urgent ? `<span class="pill b-ctrl">${tt('n.urgent')}</span>` : ''}</div>
        <small class="rq-at">${h(ldate(DF.DATE_TIME, r.at))}</small>${r.note ? `<p class="rq-note">${auto(r.note)}</p>` : ''}
        <a class="btn sm" href="consultation.html?id=${id}">${tt('com.req_doc')}</a></article>`).join('')}</div></section>` : '';

  const tiles = `<div class="stats ovtiles ov4">
      ${card(last ? tone(last.st) : 'c-info', 'drop', t('home.last'), last ? h(last.v) + UNIT() : '—', last ? `${h(readingLabel(last.st))} · ${h(ldate(DF.DATE_TIME, last.at))}` : tt('empty.readings'))}
      ${card('c-avg', 'activity', t('card.avg'), s14.avg === null ? '—' : s14.avg + UNIT(), s14.total ? tt('ov.avg_sub', { n: s14.total }) : tt('home.14d'))}
      ${card('c-avg', 'report', t('ht.in_range'), none ? '—' : `${h(rst.inRange.toFixed(0))}<span>%</span>`,
        none ? tt('home.14d') : tt('ov.in_range_sub', { n: rst.inN, t: rst.count, r: `${tg.low}–${tg.high}` }))}
      ${card('c-avg', 'trend', t('ov.lowest'), none ? '—' : h(rst.lowest) + UNIT(),
        none ? tt('home.14d') : tt('ov.low_l2', { n: ep14.low.filter(e => e.l2).length, v: tg.vlow }))}
    </div>`;

  // Treatment & follow-up: beside the trend when the patient has active medication, else a slim strip under it
  const noMeds = !p.regimen.active.length;
  const txCard = `<section class="ovbox ovtx"><div class="bar sub"><h2>${tt('ov.tx_fu')}</h2>${hbtn('#t-med', 'ov.to_meds', 't-med')}</div>${treatmentSummary(p, t0)}</section>`;
  const chart = w => dailyTrendChart(trend14, tg, t('ov.trend'), w, { compact: true });
  const html = `${notifSec}
    ${reqSec}
    ${tiles}
    <div class="ovtop${noMeds ? ' solo' : ''}">
      <section class="ovsec ovtrend"><div class="bar sub"><h2>${tt('ov.trend')}</h2>${hbtn('#t-glu', 'ov.to_glu', 't-glu')}</div>
        <div class="ovchart" data-ovchart>${chart(width)}</div>${dailyTrendLegend(tg, trend14, { compact: true })}</section>
      ${noMeds ? '' : txCard}
    </div>
    ${noMeds ? txCard.replace('class="ovbox ovtx"', 'class="ovbox ovtx ovstrip"') : ''}
    <div class="ovgrid">
      <section class="ovbox"><h2 class="sub">${tt('pf.targets')}</h2>${protocolSummary(p, id)}</section>
      ${weightSection(p.weights === undefined ? [] : p.weights)}
    </div>`;

  // The chart is drawn at the width it really has (1 unit = 1 px, so it keeps its height and text size), again when
  // the window is resized or the Overview tab is shown after being hidden
  const wire = root => {
    wireDisclosures(root);   // "View protocol details"
    const fit = () => {
      const box = root.querySelector('[data-ovchart]'), svg = box?.querySelector('svg');
      if (!svg) return;
      const cs = getComputedStyle(svg), pad = ['paddingLeft', 'paddingRight', 'borderLeftWidth', 'borderRightWidth'].reduce((s, k) => s + (parseFloat(cs[k]) || 0), 0);
      const w = Math.round(svg.getBoundingClientRect().width - pad);
      if (w > 0 && Math.abs(w - svg.viewBox.baseVal.width) > 1) { box.innerHTML = chart(Math.max(240, w)); wireTips(box); }
    };
    fit();
    let rt = null;
    listen(globalThis, 'resize', () => { clearTimeout(rt); rt = setTimeout(fit, 120); });
    const tab = root.closest?.('.tab');
    if (tab && typeof MutationObserver !== 'undefined') new MutationObserver(() => { if (!tab.hidden) fit(); }).observe(tab, { attributes: true, attributeFilter: ['hidden'] });
  };
  return { html, wire };
}
