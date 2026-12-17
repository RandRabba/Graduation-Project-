// Statistics, all linked patients (statistics.html without ?p=). Top to bottom:
//  0. Period and patient filter (Last 7 / 14 / 30 days, or a custom range of up to 90 days; all patients or one).
//     Every section below uses the same period and the same patients. Kept in the address (?r=&from=&to=&pf=).
//  1. Patient overview: Total / Normal / Abnormal / Critical. PATIENT status, the calculated CURRENT status (last 14
//     days, core/clinical.js); it does not change with the period, and the cards say so.
//  2. Patients: every linked patient ONCE, as a card (search, status filter, sort). Default order: clinical priority
//     (priorityCompare). A patient who requires attention (the same rule as Home, core/analytics.js requiresAttention:
//     Critical or Abnormal status, or a clinical warning flag) is marked so; each card shows the reason as the status
//     rules give it (statusWhy), the warning flags, the latest reading and its time, and the readings in the period.
//     The whole card opens the patient's statistics.
//  3. Glucose analytics of the period, READING statistics (each reading against its own patient's targets,
//     core/population.js): distribution in four classes, overview (average, in / above / below target, how many
//     readings and patients), and the comparison with the previous period of the same length.
//  4. Glucose trend: the daily average of the period's readings (a calculated value), each day's lowest and highest
//     actual reading, days without readings left as gaps.
// Readings come from the page data when it covers the period, otherwise from the readings route (data/api.js
// periodReadings); when even that cannot reach the start of the period the page says so, and the comparison uses only
// patients whose readings cover both periods. Nothing is estimated or filled in.
import { t, tt, ldate, DF, ltr } from '../core/i18n.js';
import { $, $$, h, ic, url, params } from '../core/dom.js';
import { DAY, now, startOfDay, addDays, ymd, parseYmd } from '../core/time.js';
import { DEFAULT_TG } from '../core/clinical.js';
import { requiresAttention, reviewFlags } from '../core/analytics.js';
import { statusCounts, inPeriod, readingCounts, distribution, overview, compare, dailySeries, commonTargets } from '../core/population.js';
import { periodReadings } from '../data/api.js';
import { statusPill, awaitingPill, avatar, emptyState, errorState, UNIT, readingLabel, flagChips } from './components.js';
import { statusWhy } from './clinical-ui.js';
import { tableControls, filterPatients, wirePatientTable, typeText } from './patient-table.js';
import { dailyTrendChart, wireTips } from './charts.js';
import { listen } from './scope.js';

export const RANGES = { '7d': 7, '14d': 14, '30d': 30 };
export const MAX_CUSTOM_DAYS = 90;

// The period from the address. Last N days: [now − N days, now). Custom: from the start of the first day to the end of
// the last one (never after now), at most MAX_CUSTOM_DAYS days. Anything invalid: the last 14 days
export function readPeriod(q, t0 = now()) {
  const r = q.get('r');
  if (r === 'custom') {
    const a = parseYmd(q.get('from') ?? ''), b = parseYmd(q.get('to') ?? '');
    if (a !== null && b !== null && a <= b && a <= t0) {
      const from = startOfDay(a), to = Math.min(addDays(startOfDay(b), 1), t0), days = Math.round((addDays(startOfDay(b), 1) - from) / DAY);
      if (days <= MAX_CUSTOM_DAYS && to > from) return { key: 'custom', from, to, days };
    }
  }
  const key = RANGES[r] ? r : '14d', days = RANGES[key];
  return { key, from: t0 - days * DAY, to: t0, days };
}
const periodText = per => (per.key === 'custom' ? '' : t(`st2.r.${per.key}`) + ' · ') + `${ldate(DF.DATE, per.from)} – ${ldate(DF.DATE, per.to - 1)}`;

// The small loading line of one section (the same look as the page's first load)
const loadingHtml = () => `<div class="ld" role="status" aria-live="polite"><div class="ld-bar"></div><span class="ld-t">${tt('ui.loading')}</span></div>`;
const kpi = (cls, icon, label, n, sub) => `<div class="kpi ${cls}"><span class="kpi-ico">${ic(icon)}</span><div><small>${label}</small><b>${n}</b>${sub ? `<span>${sub}</span>` : ''}</div></div>`;
const pct0 = (n, of) => (of ? Math.round(n / of * 100) : 0);
const fmtPct = v => (v === null ? '—' : ltr(`${v.toFixed(1)}%`));

export function mountStatsOverview(root, { list }) {
  const q = params();
  let per = readPeriod(q), pf = Number(q.get('pf')) || 0, loadSeq = 0;
  if (pf && !list.some(p => p.id === pf)) pf = 0;
  const chosen = () => (pf ? list.filter(p => p.id === pf) : list);
  const keepInAddress = () => history.replaceState(null, '', url('statistics.html', { r: per.key === '14d' ? null : per.key,
    from: per.key === 'custom' ? ymd(per.from) : null, to: per.key === 'custom' ? ymd(per.to - 1) : null, pf: pf || null }));

  root.innerHTML = `
  <div class="sfilters" role="group" aria-label="${tt('st6.filters')}">
    <div class="seg srange" role="group" aria-label="${tt('st6.period')}">
      ${[...Object.keys(RANGES), 'custom'].map(k => `<button type="button" data-r="${k}" aria-pressed="${per.key === k}" class="${per.key === k ? 'on' : ''}">${tt(k === 'custom' ? 'st6.custom' : 'st6.r.' + k)}</button>`).join('')}
    </div>
    <form class="scustom" id="scustom"${per.key === 'custom' ? '' : ' hidden'} novalidate>
      <label><span>${tt('st6.from')}</span><input type="date" name="from" value="${ymd(per.key === 'custom' ? per.from : addDays(startOfDay(), -13))}" max="${ymd(now())}"></label>
      <label><span>${tt('st6.to')}</span><input type="date" name="to" value="${ymd(per.key === 'custom' ? per.to - 1 : now())}" max="${ymd(now())}"></label>
      <button type="submit" class="btn sm">${tt('st6.apply')}</button>
      <small class="errmsg" id="scustom-err" role="alert" hidden></small>
    </form>
    <p class="speriod-line" id="speriod"></p>
    <label class="tsel spf"><span>${tt('n2.patient')}</span><select id="spf"><option value="0">${tt('common.all_patients')}</option>
      ${list.map(p => `<option value="${p.id}"${p.id === pf ? ' selected' : ''}>${h(p.name)}</option>`).join('')}</select></label>
  </div>
  <section class="ssec2" aria-labelledby="s-ov"><div class="sechead"><h2 id="s-ov">${tt('st5.overview')}</h2><p class="hint">${tt('st6.ov_note')}</p></div><div id="s-kpi"></div></section>
  <section class="ssec2" aria-labelledby="s-pl"><div class="sechead"><h2 id="s-pl">${tt('st7.patients')}</h2><p class="hint">${tt('st7.patients_note')}</p></div>
    ${tableControls('s', { withNone: true, sorts: ['priority', 'reading', 'name'] })}<div id="scards" aria-live="polite"></div></section>
  <section class="ssec2" aria-labelledby="s-an"><div class="sechead"><h2 id="s-an">${tt('st5.analytics')}</h2><p class="hint">${tt('st6.an_note')}</p></div><div id="s-anl"></div></section>
  <section class="ssec2" aria-labelledby="s-tr"><div class="sechead"><h2 id="s-tr">${tt('st6.trend')}</h2></div><div id="s-trl" class="spanel strend"></div></section>`;

  // ---- 1 and 2: from the patients' current data (no period) ----
  function renderStatus() {
    const ps = chosen(), c = statusCounts(ps), n = c.total;
    $('#s-kpi').innerHTML = `<div class="kpis">
      ${kpi('k-info', 'users', tt('st2.card.total'), n, tt(pf ? 'st6.one_patient' : 'st6.linked'))}
      ${kpi('k-ok', 'check', tt('st2.card.ok'), c.ok, tt('st2.of_total', { v: pct0(c.ok, n) }))}
      ${kpi('k-ctrl', 'activity', tt('st2.card.ctrl'), c.ctrl, tt('st2.of_total', { v: pct0(c.ctrl, n) }))}
      ${kpi('k-crit', 'alert', tt('st2.card.crit'), c.crit, c.crit ? tt('st2.of_total', { v: pct0(c.crit, n) }) : tt('st5.no_crit'))}
    </div>${c.none ? `<p class="hint snote">${tt('st7.no_readings_sum', { n: c.none, ok: c.ok, ctrl: c.ctrl, crit: c.crit, total: n })}</p>` : ''}`;
    renderCards();
  }

  // ---- 3, 4 and 5: the readings of the period ----
  let counts = new Map();
  async function renderPeriod() {
    const my = ++loadSeq, ps = chosen(), span = per.to - per.from, prevFrom = per.from - span;
    $('#speriod').innerHTML = `${ic('calendar')}<span>${h(periodText(per))}</span>`;
    // Only when a request is really needed: a small loading line inside these sections (never the whole page)
    const slow = setTimeout(() => { if (my === loadSeq) ['#s-anl', '#s-trl'].forEach(s => { $(s).innerHTML = loadingHtml(); }); }, 120);
    let got;
    try { got = await Promise.all(ps.map(p => periodReadings(p.id, prevFrom))); }
    catch (e) {
      clearTimeout(slow); if (my !== loadSeq) return;
      $('#s-anl').innerHTML = errorState('st6.load_fail', 'st-retry'); $('#s-trl').innerHTML = '';
      $('#st-retry').onclick = () => renderPeriod();
      return;
    }
    clearTimeout(slow);
    if (my !== loadSeq) return;
    const cur = ps.map((p, i) => ({ p, rs: inPeriod(got[i].readings, per.from, per.to) }));
    const curShort = ps.filter((p, i) => !got[i].complete && got[i].from > per.from);
    const both = ps.map((p, i) => ({ p, i })).filter(({ i }) => got[i].complete || got[i].from <= prevFrom);
    counts = new Map(cur.map(({ p, rs }) => [p.id, rs.length]));
    const c = readingCounts(cur), ov = overview(c), dist = distribution(c);
    const cmp = compare(overview(readingCounts(both.map(({ p, i }) => ({ p, rs: inPeriod(got[i].readings, per.from, per.to) })))),
      overview(readingCounts(both.map(({ p, i }) => ({ p, rs: inPeriod(got[i].readings, prevFrom, per.from) })))));
    const partial = curShort.length ? `<p class="state-line warn" role="status">${ic('info')}<span>${tt('st6.partial', { n: curShort.length, names: curShort.map(p => p.name).join(', ') })}</span></p>` : '';

    // A. distribution (four classes of READINGS)
    const C = { crit: 't-vlow', low: 't-low', in: 't-in', high: 't-high' };
    const distCard = `<section class="spanel" aria-labelledby="s-dist"><h3 id="s-dist">${tt('st6.dist')}</h3>
      ${c.n ? `<div class="distbar" role="img" aria-label="${h(dist.map(d => `${t('st6.k.' + d.k)}: ${d.n} (${d.pct}%)`).join(', '))}">${dist.filter(d => d.n).map(d => `<i class="${C[d.k]}" style="flex:${d.n}"><span>${d.pct >= 8 ? ltr(Math.round(d.pct) + '%') : ''}</span></i>`).join('')}</div>
        <ul class="distleg dl4">${dist.map(d => `<li><span class="lg ${C[d.k]}"></span><span>${tt('st6.k.' + d.k)}<small>${tt('st6.k.' + d.k + '_d')}</small></span><b>${d.n}</b><small>${fmtPct(d.pct)}</small></li>`).join('')}</ul>
        <p class="hint">${tt('st6.dist_note', { n: c.n })}</p>`
        : emptyState('drop', 'st5.glu_none', 'st6.none_sub')}</section>`;
    // B. overview
    const bar = (k, v, n) => `<div class="sbarrow"><span>${tt('st6.ov.' + k)}</span><b>${fmtPct(v)}</b><i class="sbar-t"><i class="${{ in: 't-in', above: 't-high', below: 't-low' }[k]}" style="width:${v ?? 0}%"></i></i><small>${tt('st5.n_readings', { n })}</small></div>`;
    const ovCard = `<section class="spanel" aria-labelledby="s-glu"><h3 id="s-glu">${tt('st5.glu')}</h3>
      ${c.n ? `<div class="sov-avg"><span>${tt('card.avg')}</span><b>${ov.average}${UNIT()}</b></div>
        ${bar('in', ov.inPct, ov.inN)}${bar('above', ov.abovePct, ov.aboveN)}${bar('below', ov.belowPct, ov.belowN)}
        <div class="sov-n"><div><b>${ov.n}</b><span>${tt('st6.readings')}</span></div><div><b>${ov.patients}</b><span>${tt('st6.patients_contrib', { n: ps.length })}</span></div></div>`
        : emptyState('drop', 'st5.glu_none', 'st6.none_sub')}</section>`;
    // C. comparison with the previous period
    const excluded = ps.length - both.length;
    const row = m => {
      const unit = m.key === 'avg' ? ' mg/dL' : ' pp', val = m.key === 'avg' ? `${m.v}${UNIT()}` : fmtPct(m.v);
      const chg = m.dir === 'same' ? tt('stats.same') : `${m.dir === 'up' ? '↑' : '↓'} ${ltr(Math.abs(m.d) + unit)}`;
      const badge = m.verdict === 'neutral' ? (m.key === 'avg' && m.dir !== 'same' ? `<span class="sv sv-n">${tt(m.dir === 'up' ? 'st6.higher' : 'st6.lower')}</span>` : '')
        : m.verdict === 'small' ? `<span class="sv sv-n">${tt('st6.small')}</span>`
        : `<span class="sv sv-${m.verdict}">${tt('st6.' + m.verdict)}</span>`;
      const was = t('st6.was', { v: m.key === 'avg' ? `${m.pv} mg/dL` : `${m.pv.toFixed(1)}%` });
      return `<li><span>${tt('st6.cmp.' + m.key)}</span><b>${val}</b><small><span class="sd">${chg}</span>${badge}<span class="sp">${h(was)}</span></small></li>`;
    };
    const cmpCard = `<section class="spanel" aria-labelledby="s-cmp"><h3 id="s-cmp">${tt('st5.trend')}</h3>
      ${cmp ? `<ul class="trlist scmp">${cmp.map(row).join('')}</ul>
        <p class="hint">${tt('st6.cmp_note', { a: ldate(DF.DATE, prevFrom), b: ldate(DF.DATE, per.from - 1) })}${excluded ? ' ' + tt('st6.cmp_excluded', { n: excluded }) : ''}</p>`
        : emptyState('trend', 'st5.trend_none', 'st6.cmp_none_sub')}</section>`;
    $('#s-anl').innerHTML = `${partial}<div class="sgrid3">${distCard}${ovCard}${cmpCard}</div>`;

    // 4. trend: daily averages (calculated) with each day's actual lowest / highest reading
    const days = dailySeries(cur, per.from, per.to), common = commonTargets(ps), tg = common ?? DEFAULT_TG;
    // narrow screens: the chart's compact form (only as many date labels as fit, so they never overlap)
    const draw = w => dailyTrendChart(days, tg, t('st6.trend'), w, { compact: w < 640 });
    $('#s-trl').innerHTML = c.n ? `<div class="strend-c" data-strend>${draw(960)}</div>
      <div class="legend"><span><i class="lg s-glu"></i>${tt('st6.lg_avg')}</span><span><i class="lg whiskk"></i>${tt('st6.lg_range')}</span>
        <span><i class="lg bandk"></i>${common ? tt('st6.lg_band', { r: `${tg.low}–${tg.high}` }) : tt('st6.lg_band_std', { r: `${tg.low}–${tg.high}` })}</span>
        ${days.some(d => d.avg === null) ? `<span><i class="lg nodk"></i>${tt('ov.tr.lg_none')}</span>` : ''}</div>
      <p class="hint">${tt('st6.trend_note', { n: c.n })}</p>`
      : emptyState('trend', 'st5.glu_none', 'st6.none_sub');
    fitTrend = () => { const box = root.querySelector('[data-strend]'), svg = box?.querySelector('svg');
      if (!svg) return; const w = Math.round(svg.getBoundingClientRect().width);
      if (w > 0 && Math.abs(w - svg.viewBox.baseVal.width) > 1) { box.innerHTML = draw(Math.max(320, w)); wireTips(box); } };
    fitTrend(); wireTips(root);
    renderCards();
  }
  let fitTrend = () => {};
  let rt = null;
  listen(globalThis, 'resize', () => { clearTimeout(rt); rt = setTimeout(() => fitTrend(), 150); });

  // ---- 2. every patient once, as one card: clinical priority first (Critical, Abnormal, then the clinical warnings) ----
  // The whole card opens the patient's statistics (its name is the card's link, for the keyboard and middle-click)
  function card(p) {
    const l = p.readings[0] ?? null, att = requiresAttention(p), to = h(url('statistics.html', { p: p.id }));
    const flags = flagChips(reviewFlags(p).filter(f => f.k !== 'crit_status'), 3), why = statusWhy(p) || '';
    const info = [p.age != null ? t('pat.years', { n: p.age }) : null, typeText(p), counts.has(p.id) ? t('st7.n_period', { n: counts.get(p.id) }) : null].filter(Boolean).join(' · ');
    return `<li class="satt-i scard st-${p.status ?? 'none'}${att ? ' att' : ''}" data-href="${to}">
      <div class="satt-who">${avatar(p.name)}<div><a class="pt-name" href="${to}" dir="auto">${h(p.name)}</a>
        <span class="stblock">${statusPill(p.status)}${p.awaiting ? awaitingPill() : ''}</span><small class="sinfo">${h(info)}</small></div></div>
      <div class="satt-why">${att ? `<span class="pill b-attn">${ic('alert')}${tt('st7.attention')}</span>` : ''}${why}${flags}${!att && !why && !flags ? `<small class="nd">${tt('st7.no_warnings')}</small>` : ''}</div>
      <div class="satt-last">${l ? `<bdi class="qty"><b class="v r-${l.st}">${h(l.v)}</b>${UNIT()}</bdi><small>${h(readingLabel(l.st))} · ${h(ldate(DF.DATE_TIME, l.at))}</small>` : `<small class="nd">${tt('pats.no_readings')}</small>`}</div>
      <span class="scard-go" aria-hidden="true">${ic('arrowright')}</span>
    </li>`;
  }
  function renderCards() {
    const rows = filterPatients(chosen(), { q: $('#sq').value.trim(), st: $('#sst').value, sort: $('#ssort').value });
    $('#scards').innerHTML = rows.length ? `<ul class="satt">${rows.map(card).join('')}</ul>` : emptyState('search', 'pats.none_match');
  }
  $('#sq').oninput = renderCards; $('#sst').onchange = renderCards; $('#ssort').onchange = renderCards;
  wirePatientTable($('#scards'));

  // ---- filters: every section follows the same period and patients ----
  const setPeriod = p => { per = p; keepInAddress();
    $$('.srange button').forEach(b => { const on = b.dataset.r === per.key; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
    renderPeriod(); };
  $$('.srange button').forEach(b => b.onclick = () => {
    if (b.dataset.r === 'custom') { $('#scustom').hidden = false; $('#scustom').elements.from.focus(); return; }
    $('#scustom').hidden = true; setPeriod(readPeriod(new URLSearchParams({ r: b.dataset.r })));
  });
  $('#scustom').onsubmit = e => {
    e.preventDefault();
    const f = e.target, a = f.elements.from.value, b = f.elements.to.value, err = $('#scustom-err');
    const p = readPeriod(new URLSearchParams({ r: 'custom', from: a, to: b }));
    const A = parseYmd(a), B = parseYmd(b);
    const bad = A === null || B === null ? 'st6.err.dates' : A > B ? 'st6.err.order' : A > now() ? 'st6.err.future' : p.key !== 'custom' ? 'st6.err.long' : null;
    if (bad) { err.textContent = t(bad, { n: MAX_CUSTOM_DAYS }); err.hidden = false; return; }
    err.hidden = true; setPeriod(p);
  };
  $('#spf').onchange = e => { pf = Number(e.target.value) || 0; keepInAddress(); renderStatus(); renderPeriod(); };

  renderStatus();
  return renderPeriod();
}
