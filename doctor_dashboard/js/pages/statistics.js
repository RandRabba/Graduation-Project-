// Statistics over ONE fixed period: the last STATS_DAYS days (below). There is no date-range control on this page;
// older links with ?r= or &from=&to= still open and simply use the fixed period.
//  - Opens on the All Patients overview: the four status cards (current population, not date-dependent), the mean
//    Time in Range by status group, and short population warnings that link to the patients concerned.
//  - A patient search at the top (name or patient ID) opens one patient's statistics (?p=<id>): overview, glucose
//    trend (events on demand), meals and glucose change, medication adherence, and glucose around consultations.
// All values are calculated from the recorded data (core/analytics.js); nothing is filled in or invented.
import { mount } from '../ui/layout.js';
import { t, tt, ldate, DF, ltr, chev } from '../core/i18n.js';
import { $, $$, h, ic, qint, url } from '../core/dom.js';
import { DAY, now } from '../core/time.js';
import { targets, tirBreakdown } from '../core/clinical.js';
import { adherence } from '../core/medications.js';
import { mealImpact, findings, mean, tirByStatus, reliableTir, episodes, aroundConsultation } from '../core/analytics.js';
import { getPatients } from '../data/api.js';
import { LABS } from '../core/record.js';
import { PST, card, statusPill, awaitingPill, patientMeta, avatar, empty, consKind, normSearch, matchesPatient } from '../ui/components.js';
import { glucoseTimeChart, glucoseLegend, hbars, dataTable, tirStatusBars, carbBandChart, consultChart, consultLegend, wireTips } from '../ui/charts.js';

const all = await getPatients(), list = Object.values(all);
let sel = qint('p', 0); if (sel && !all[sel]) sel = 0;
// The period of every number and chart on this page, in ONE place: change 14 to 7 or 30 here (the label below uses the
// matching "Last N days" text). "vs previous period" compares with the STATS_DAYS days before it
const STATS_DAYS = 14;
const to = now(), from = to - STATS_DAYS * DAY, span = to - from, nd = STATS_DAYS;
const link = o => url('statistics.html', { p: sel, ...o });
// The period shown once as plain text under the page title (not a control): "Last 14 days · Nov 14 – Nov 27, 2026"
const periodText = `${t(`st2.r.${STATS_DAYS}d`)} · ${ldate(DF.DATE, from)} – ${ldate(DF.DATE, to - 1)}`;
const head = { page: 'stats', title: t('nav.stats'), heading: t('nav.stats'), sub: periodText };
const pct = (n, of) => (of ? Math.round(n / of * 100) : 0);

// ===== Top: patient search, then one date range for the whole page =====
// Searchable selector: filters in memory by name or patient ID and lists at most 8 matches, so it stays usable with
// hundreds of patients (the full list is never rendered)
const searchBar = p => `<div class="psel">
  <label for="pq">${tt('st3.search')}</label>
  <div class="combo"><input id="pq" type="search" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="pql" autocomplete="off" dir="auto" placeholder="${tt('st2.pick_ph')}">
    <ul id="pql" role="listbox" aria-label="${tt('st2.pick')}" hidden></ul></div>
  ${p ? `<div class="pchosen">${avatar(p.name)}<div><b><bdi>${h(p.name)}</bdi></b><small>${tt('st2.pid', { id: p.id })} · ${h(patientMeta(p))}</small></div>
    <span class="stblock">${statusPill(p.status)}${p.awaiting ? awaitingPill() : ''}</span><a class="lnk" href="patient.html?id=${p.id}">${tt('st2.open_file')}${chev()}</a></div>
    <a class="btn ghost sm back" href="${h(link({ p: null }))}">${tt('st3.back')}</a>` : ''}
</div>`;
// One-patient view (no patient search): one box with the patient chip, status, "Open patient file" and Back at the
// far end. The period is the fixed one shown under the page title (no range controls)
const patientHead = p => `<div class="psel phead">
  <div class="phrow"><div class="pchosen">${avatar(p.name)}<div><b><bdi>${h(p.name)}</bdi></b><small>${tt('st2.pid', { id: p.id })} · ${h(patientMeta(p))}</small></div>
    <span class="stblock">${statusPill(p.status)}${p.awaiting ? awaitingPill() : ''}</span><a class="lnk" href="patient.html?id=${p.id}">${tt('st2.open_file')}${chev()}</a></div>
    <a class="btn ghost sm back" href="${h(link({ p: null }))}">${tt('st3.back')}</a></div>
</div>`;

// A key measure with its change against the previous period of the same length, in neutral grey: arrow + amount
// + "vs previous period" (no better / worse wording and no colour)
const tile = (label, v, pv, unit, { digits = 0, note = '', na = '' } = {}) => {
  const d = v !== null && pv !== null ? Math.round((v - pv) * 10 ** digits) / 10 ** digits : null;
  const chg = d === null ? tt('stats.no_prev') : d === 0 ? tt('stats.same') : `${d > 0 ? '↑' : '↓'} ${ltr(Math.abs(d) + unit)} ${tt('stats.vs_prev')}`;
  return `<div class="tile"><small>${h(label)}</small><b>${v === null ? `<span class="na">${h(na || t('common.no_data'))}</span>` : ltr(v + unit)}</b>
    ${v === null ? '' : `<span class="delta">${chg}</span>`}
    ${note ? `<small class="tnote">${note}</small>` : ''}</div>`;
};

// ===== All patients =====
function allPatients() {
  const n = list.length, cnt = st => list.filter(p => p.status === st).length, unc = list.filter(p => !p.status).length;
  const statusCard = (cls, icon, st) => card(cls, icon, t('st2.card.' + st), cnt(st), tt('st2.of_total', { v: pct(cnt(st), n) }));
  const goals = new Set(list.map(p => targets(p).tir)), goal = goals.size === 1 ? [...goals][0] : null;
  const groups = tirByStatus(list, from, to);
  // Population warnings: who, not how many (the cards already give the counts). Shown only when someone matches
  const rep = list.filter(p => { const e = episodes(p, from, to); return [...e.high, ...e.low].filter(x => x.l2).length >= 2; });
  const tbr = list.filter(p => { const r = reliableTir(p, from, to); return r && r.tbr >= r.tbrGoal; });
  const chips = ps => ps.slice(0, 12).map(p => `<a class="pchip" href="${h(link({ p: p.id }))}"><bdi>${h(p.name)}</bdi></a>`).join('') + (ps.length > 12 ? `<span class="pchip more">+${ps.length - 12}</span>` : '');
  const warn = [['st3.w.rep', rep, 'crit'], ['st3.w.tbr', tbr, 'warn']].filter(([, ps]) => ps.length);
  return `
  <section class="stats four" aria-label="${tt('st2.cards')}">
    ${card('c-info', 'users', t('st2.card.total'), n, tt('st2.current'))}
    ${statusCard('c-ok', 'check', 'ok')}${statusCard('c-ctrl', 'activity', 'ctrl')}${statusCard('c-high', 'alert', 'crit')}
  </section>
  ${unc ? `<p class="hint snote">${tt('st2.unclassified', { n: unc })}</p>` : ''}
  ${warn.length ? `<section class="pwarn" aria-label="${tt('st3.w.title')}">${warn.map(([k, ps, sev]) => `<div class="pw pw-${sev}">${ic('alert')}<b>${tt(k)}</b><span class="pchips">${chips(ps)}</span></div>`).join('')}</section>` : ''}
  <section class="spanel single"><h2>${tt('st2.tir')}</h2><p class="hint">${tt('st3.tir_note')}</p>
    <div class="tirwrap">${tirStatusBars(groups, goal, t('st2.tir'))}
    ${dataTable([t('home.col.status'), t('st2.col_tir'), t('st2.col_eligible')], groups.map(g => [PST[g.st], g.tir === null ? t('st2.insufficient') : g.tir + '%', `${g.n} / ${g.total}`]), undefined, true)}</div></section>`;
}

// Time in ranges: the five bands from tirBreakdown (core/clinical.js) on the period's readings, the same function,
// readings and eligibility as reliableTir (shown only when reliableTir returns a value), so 70–180 equals the TIR
// tile. Band limits come from the patient's own targets. Lowest band first (on the right in Arabic)
const BANDS = ['vlow', 'low', 'in', 'high', 'vhigh'];
const bandRange = (k, tg) => ({ vlow: '< ' + tg.vlow, low: tg.vlow + '–' + (tg.low - 1), in: tg.low + '–' + tg.high, high: (tg.high + 1) + '–' + tg.vhigh, vhigh: '> ' + tg.vhigh }[k]);
// inRange: the TIR already computed by reliableTir, shown in the bar header (the TIR tile was removed)
function tirBandsBar(pct, tg, inRange) {
  const item = k => `${t('glu.t.' + k)} ${bandRange(k, tg)} mg/dL: ${Math.round(pct[k])}%`;
  return `<div class="tirbands"><small>${tt('st4.tir_bands')} · <b>${tt('glu.t.in')} ${ltr(inRange + '%')}</b></small>
    <div class="tirbar" role="img" aria-label="${h(t('st4.tir_bands') + ': ' + BANDS.map(item).join(', '))}">${BANDS.filter(k => pct[k] > 0).map(k =>
      `<i class="t-${k}${pct[k] < 7 ? ' thin' : ''}" style="flex:${Math.round(pct[k] * 10) / 10}" title="${h(item(k))}"><span>${Math.round(pct[k])}%</span></i>`).join('')}</div>
    <div class="legend">${BANDS.map(k => `<span><i class="lg t-${k}"></i>${tt('glu.t.' + k)} ${ltr(bandRange(k, tg))} · <b>${ltr(Math.round(pct[k]) + '%')}</b></span>`).join('')}</div></div>`;
}
// Latest HbA1c from the recorded labs (any date, not only the selected period), with the previous value if any.
// A lab recorded without its own date uses the date of its consultation
function a1cTile(p) {
  const consAt = cid => p.consultations.find(c => c.id === cid)?.at ?? null;
  const a = p.labs.filter(l => l.test === 'hba1c' && Number.isFinite(l.v)).map(l => ({ v: l.v, at: Number.isFinite(l.at) ? l.at : consAt(l.cid) }))
    .sort((x, y) => (y.at ?? -Infinity) - (x.at ?? -Infinity));
  const u = LABS.hba1c, when = x => (Number.isFinite(x.at) ? ldate(DF.DATE, x.at) : '—');
  return `<div class="tile"><small>${tt('st4.a1c')}</small><b>${a.length ? ltr(a[0].v + u) : `<span class="na">${tt('st4.a1c_none')}</span>`}</b>
    ${a.length ? `<span class="delta">${h(when(a[0]))}</span>` : ''}
    ${a.length > 1 ? `<small class="tnote">${tt('st4.a1c_prev', { v: a[1].v + u, d: when(a[1]) })}</small>` : ''}</div>`;
}

// ===== One patient =====
function onePatient(p) {
  const tg = targets(p), inP = x => x.at >= from && x.at < to, pf = from - span, inPrev = x => x.at >= pf && x.at < from;
  const rs = p.readings.filter(inP), prs = p.readings.filter(inPrev);
  const avg = v => (v.length ? Math.round(mean(v.map(r => r.v))) : null);
  const tir = reliableTir(p, from, to);
  const ep = episodes(p, from, to), pep = episodes(p, pf, from);
  const cgmDays = new Set(rs.filter(r => r.src === 'cgm').map(r => Math.floor((r.at - from) / DAY))).size;
  const fnd = findings(p, from, to).filter(f => ['f.night_lows', 'f.fasting_high'].includes(f.k));
  const meals = p.meals.filter(inP), mi = mealImpact(meals), doses = p.doses.filter(inP);
  // Adherence per medication from the dose log (taken = confirmed by the patient)
  const byRx = [...new Set(doses.map(d => d.rx))].map(rx => { const a = adherence(p.doses, from, to, rx), v = p.regimen.versions.filter(x => x.rx === rx).at(-1);
    return { label: v?.drug ?? rx, sub: t('med.adh_7', { a: a.taken, b: a.scheduled }), value: a.pct, cls: 's-adh' }; });
  // Consultations in the period (or the latest one before it), up to the 4 most recent, oldest first
  const cons = [...p.consultations].sort((a, b) => a.at - b.at);
  let shown = cons.filter(c => c.at >= from && c.at < to);
  if (!shown.length && cons.some(c => c.at < from)) shown = [cons.filter(c => c.at < from).at(-1)];
  const prog = shown.slice(-4).map(c => ({ label: consKind(c.kind), at: c.at, ...aroundConsultation(p, c, cons[cons.indexOf(c) + 1]) }));

  // Glucose Trend with a side column: "What stands out" (findings, only when present), then the compact medication
  // adherence (only when the patient has prescriptions). From 1280px: chart about 2/3 | side column; below: stacked
  // side first (findings, adherence), then the chart. Without side content the chart is capped (not too tall)
  const sideHtml = (fnd.length ? `<section class="pside"><h2>${tt('st4.stands_out')}</h2><ul class="findings">${fnd.map(f => `<li class="fi-${f.sev}">${h(t(f.k, f.a))}</li>`).join('')}</ul></section>` : '')
    + (p.regimen.active.length ? `<section class="pside padh"><h2>${tt('st2.p.adh')}</h2><p class="hint">${tt('st3.adh_note')}</p>
      ${byRx.length ? hbars(byRx, { unit: '%', max: 100 }) : `<p class="txt">${tt('st2.p.no_doses')}</p>`}</section>` : '');
  // No side content: one column, the chart full width. On wide screens (≥1280px when the page opens) it is drawn
  // on a wider canvas (960 instead of 720 units), so at full width it is ~380px tall instead of ~510px, without
  // stretching; narrower screens keep 720 so the axis text stays readable
  const wideSolo = !sideHtml && matchMedia('(min-width:1280px)').matches;
  const trendBlock = `<section class="ssec"><div class="ptrend${sideHtml ? '' : ' solo'}">
    ${sideHtml ? `<div class="ptrend-side">${sideHtml}</div>` : ''}
    <div class="ptrend-main"><div class="bar"><h2>${tt('st2.p.trend')}</h2></div>
      ${glucoseTimeChart({ rs: p.readings, tg, from, to, label: t('st2.p.trend'), events: false, width: wideSolo ? 960 : 720 })}
      ${glucoseLegend(tg, false)}</div>
  </div></section>`;

  // Secondary analyses: one tab block, one panel visible at a time (shared .tabs / .tab, wired by layout.js
  // wireTabs; the open tab is kept in the #hash). A tab without data is disabled and its panel not rendered; the
  // default is the first tab with data; without any data the block is not rendered
  const PANELS = [
    { id: 't-meals', tab: 'st4.tab.meals', has: mi.bands.some(b => b.n), empty: 'st2.p.no_rise',
      body: () => `<div class="ptab-txt"><h2>${tt('st2.p.nutrition')}</h2><p class="hint">${tt('ch.carb_note')}</p></div><div class="ptab-vis">${carbBandChart(mi.bands, t('st2.p.nutrition'))}</div>` },
    { id: 't-cons', tab: 'st4.tab.cons', has: prog.length > 0, empty: 'st2.p.no_cons',
      body: () => `<div class="ptab-txt"><h2>${tt('st3.prog')}</h2><p class="hint">${tt('st3.prog_note')}</p></div><div class="ptab-vis">${consultChart(prog, tg, t('st3.prog'))}${consultLegend(tg)}</div>` },
  ];
  const first = PANELS.find(x => x.has);
  const moreBlock = !first ? '' : `<section class="ssec pmore" aria-label="${tt('st4.tabs')}">
    <div class="tabs stx" role="tablist" aria-label="${tt('st4.tabs')}">${PANELS.map(x => { const on = x === first;
      return `<button type="button" role="tab" id="tb-${x.id}" data-tab="${x.id}"${x.has ? ` aria-controls="${x.id}"` : ` disabled title="${tt(x.empty)}"`} class="${on ? 'on' : ''}" aria-selected="${on}" tabindex="${on ? 0 : -1}">${tt(x.tab)}</button>`; }).join('')}</div>
    ${PANELS.filter(x => x.has).map(x => `<section class="tab spanel ptab" id="${x.id}" role="tabpanel" aria-labelledby="tb-${x.id}"${x === first ? '' : ' hidden'}>${x.body()}</section>`).join('')}
  </section>`;

  return `
  <section class="ssec first"><h2>${tt('st2.p.overview')}</h2>
    <p class="hint">${tt('glu.coverage', { d: cgmDays, n: nd })}</p>
    <section class="tiles t3">
      ${tile(t('card.avg'), avg(rs), avg(prs), ' mg/dL')}
      ${tile(t('st2.p.low_ep'), ep.low.length, pep.low.length, '', { note: tt('st2.p.l2_lo', { n: ep.low.filter(e => e.l2).length, v: tg.vlow }) })}
      ${a1cTile(p)}
    </section>
    ${tir ? tirBandsBar(tirBreakdown(rs, tg).pct, tg, tir.tir) : `<p class="hint snote">${tt('st4.tir_bands')}: ${tt('st2.insufficient')} (${tt('st2.tir_rule')})</p>`}
  </section>

  ${trendBlock}
  ${moreBlock}`;
}

if (!list.length) {
  await mount(head, empty('empty.patients'));
} else {
  const p = sel ? all[sel] : null;
  await mount(head, p ? `${patientHead(p)}${onePatient(p)}` : `${searchBar(null)}${allPatients()}`);

  wireTips();
  // Tab block: wireTabs (layout.js) already switches the panels and the hash; here the ARIA state, the roving
  // tabindex, and Arrow keys / Home / End over the enabled tabs (mirrored in Arabic)
  const tl = $('.pmore [role=tablist]');
  if (tl) {
    const tabs = $$('.pmore [role=tab]');
    const sync = () => {
      tabs.forEach(b => { const on = b.classList.contains('on'); b.setAttribute('aria-selected', on); b.tabIndex = on ? 0 : -1; });
    };
    tl.addEventListener('click', sync);
    tl.addEventListener('keydown', e => {
      const en = tabs.filter(b => !b.disabled), i = en.indexOf(document.activeElement), rtl = document.dir === 'rtl';
      const step = { ArrowRight: rtl ? -1 : 1, ArrowLeft: rtl ? 1 : -1 }[e.key];
      const to = e.key === 'Home' ? 0 : e.key === 'End' ? en.length - 1 : step && i >= 0 ? (i + step + en.length) % en.length : null;
      if (to === null || !en.length) return;
      e.preventDefault(); en[to].click(); en[to].focus();
    });
    addEventListener('hashchange', sync);
    sync();
  }

  // Patient search (combobox): arrow keys move, Enter opens, Escape closes
  // Matching: components.js matchesPatient (any stored name in either language, or the patient ID)
  const inp = $('#pq'), box = $('#pql'), MAX = 8;
  let hits = [], cur = -1;
  const close = () => { box.hidden = true; inp.setAttribute('aria-expanded', 'false'); inp.removeAttribute('aria-activedescendant'); cur = -1; };
  const choose = x => { location.href = link({ p: x.id }); };
  const mark = () => { $$('#pql [role=option]').forEach((o, i) => o.setAttribute('aria-selected', i === cur)); if (cur >= 0) inp.setAttribute('aria-activedescendant', 'po-' + cur); };
  const render = () => {
    const v = inp.value;
    if (!normSearch(v).replace(/^#/, '')) { close(); return; }
    const m = list.filter(x => matchesPatient(x, v));
    hits = m.slice(0, MAX); cur = hits.length ? 0 : -1;
    box.innerHTML = hits.map((x, i) => `<li role="option" id="po-${i}" data-id="${x.id}"><b><bdi>${h(x.name)}</bdi></b><small>${tt('st2.pid', { id: x.id })}</small>${statusPill(x.status)}</li>`).join('')
      + (!m.length ? `<li class="none">${tt('st2.pick_none')}</li>` : m.length > MAX ? `<li class="none">${tt('st2.pick_more', { n: m.length - MAX })}</li>` : '');
    box.hidden = false; inp.setAttribute('aria-expanded', 'true'); mark();
  };
  // The search box is only on the All Patients view (the one-patient header has no search)
  if (inp) {
  inp.addEventListener('input', render);
  inp.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (hits.length) { cur = (cur + (e.key === 'ArrowDown' ? 1 : hits.length - 1)) % hits.length; mark(); } }
    else if (e.key === 'Enter') { e.preventDefault(); if (hits[cur]) choose(hits[cur]); }
    else if (e.key === 'Escape') close();
  });
  box.addEventListener('mousedown', e => { const o = e.target.closest('[data-id]'); if (o) { e.preventDefault(); choose(all[o.dataset.id]); } });
  inp.addEventListener('blur', () => setTimeout(close, 120));
  }
}
