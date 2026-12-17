// The patient file's Weight section (Overview tab, patient.html#t-ov): the body weights the patient stored in the
// Patient App (Mi Smart Scale 2 over Bluetooth, or typed in). Shows the latest weight, the height given with that
// reading, its BMI and the change since the previous weigh-in, and a weight trend once there are at least
// WEIGHT_TREND_MIN weigh-ins (every value also in a data table). Data: GET /patients/{id}/weights
// ([{id, kg, heightCm, bmi, at, src}], newest first), only for this doctor's linked patients. Caregivers never see
// weights. Weight is not part of the glucose-only Glucose Monitoring tab. liveWeights (below) keeps it up to date
// while the file is open.
import { t, tt, ldate, DF, ltr } from '../core/i18n.js';
import { h, ic } from '../core/dom.js';
import { DAY } from '../core/time.js';
import { weightSummary, kgText } from '../core/weights.js';
import { timeTicks, dataTable } from './charts.js';

export const WEIGHT_TREND_MIN = 2;
const r1 = v => Math.round(v * 10) / 10;
const signed = v => (v === 0 ? '0.0' : `${v > 0 ? '+' : '−'}${kgText(Math.abs(v))}`);
const srcLabel = src => t('wt.src.' + src);
const tipOf = w => [ldate(DF.DATE_TIME, w.at), `${kgText(w.kg)} ${t('u.kg')}`,
  w.bmi !== null ? `${t('cf.bmi')} ${w.bmi.toFixed(1)}` : null, srcLabel(w.src)].filter(Boolean).join('\n');

// Line of the weigh-ins, oldest to newest, on a time axis (left to right in both languages). One y-axis (kg).
// Every point has a tooltip (data-tip, charts.js wireTips) and is focusable.
export function weightChart(ws, label, width = 480) {
  const pts = [...ws].sort((a, b) => a.at - b.at);
  const W = width, L = 44, R = W - 12, T = 18, B = 150, H = 176;
  const to = pts.at(-1).at, from = Math.min(pts[0].at, to - DAY);
  const vs = pts.map(p => p.kg), lo = Math.min(...vs), hi = Math.max(...vs);
  const step = [1, 2, 5, 10, 20].find(s => (Math.ceil(hi + 1) - Math.floor(lo - 1)) / s <= 5) ?? 50;
  const V0 = Math.floor((lo - 1) / step) * step, V1 = Math.ceil((hi + 1) / step) * step;
  const X = ts => r1(L + (ts - from) / (to - from) * (R - L)), Y = v => r1(B - (v - V0) / (V1 - V0) * (B - T));
  let o = `<svg class="chart w2 wtrend" viewBox="0 0 ${W} ${H}" role="img" aria-label="${h(label)}">`;
  for (let v = V0; v <= V1; v += step) o += `<line x1="${L}" x2="${R}" y1="${Y(v)}" y2="${Y(v)}" class="grid faint"/><text x="${L - 6}" y="${Y(v) + 4}" text-anchor="end" class="ax">${v}</text>`;
  o += `<text x="${L - 6}" y="${T - 6}" text-anchor="end" class="ax">${h(t('u.kg'))}</text><line x1="${L}" x2="${R}" y1="${B}" y2="${B}" class="grid"/>`;
  for (const [ts, lb] of timeTicks(from, to)) o += `<text x="${X(ts)}" y="${H - 4}" text-anchor="middle" class="ax">${h(lb)}</text>`;
  if (pts.length > 1) o += `<polyline points="${pts.map(p => `${X(p.at)},${Y(p.kg)}`).join(' ')}" class="s-wt-line"/>`;
  for (const p of pts) { const tip = tipOf(p);
    o += `<g class="pt" tabindex="0" data-tip="${h(tip)}" aria-label="${h(tip.replace(/\n/g, ' · '))}"><circle cx="${X(p.at)}" cy="${Y(p.kg)}" r="${pts.length > 30 ? 3 : 4}" class="s-wt-dot"/></g>`; }
  return o + '</svg>';
}

const vital = (k, v, sub = '') => `<div><span>${tt(k)}</span><b>${v ?? '—'}${sub ? ` <small>${sub}</small>` : ''}</b></div>`;

// The section's HTML. weights: core/weights cleanWeights (null: they could not be loaded). width: the chart's drawing
// width. state: '' (fresh) | 'stale' (the newest refresh failed: the weights shown are the last ones loaded) | 'lost'
// (the backend no longer gives this doctor the patient's data: nothing is shown). updatedAt: when they were loaded (ms)
export function weightSection(weights, { width = 480, state = '', updatedAt = null } = {}) {
  const live = updatedAt ? `<small class="wt-upd" id="wt-upd">${tt('wt.updated', { t: ldate(DF.TIME, Math.floor(updatedAt / 1000)) })}</small>` : '';
  const head = `<div class="bar sub wt-head"><h2 class="sub">${tt('wt.title')}</h2>${live}<button type="button" class="btn text sm" id="wt-refresh">${ic('refresh')}<span>${tt('wt.refresh')}</span></button></div>`;
  const box = inner => `<section class="ovbox ovweight" id="wt-sec" aria-live="polite">${head}${inner}</section>`;
  if (state === 'lost') return box(`<p class="state-line err">${tt('wt.lost')}</p>`);
  if (weights === null) return box(`<p class="state-line err" role="alert">${tt('wt.failed')}</p>`);
  const staleNote = state === 'stale' ? `<p class="state-line warn" role="status">${tt('wt.stale')}</p>` : '';
  if (!weights.length) return box(`${staleNote}<p class="state-line">${ic('scale')}<span>${tt('wt.none')}</span></p>`);
  const { latest, previous, change } = weightSummary(weights);
  const kv = `<div class="kv sm">
      ${vital('wt.latest', `${ltr(kgText(latest.kg))} ${tt('u.kg')}`, `${h(ldate(DF.DATE_TIME, latest.at))} · ${h(srcLabel(latest.src))}`)}
      ${vital('wt.height', latest.heightCm !== null ? `${ltr(r1(latest.heightCm))} ${tt('u.cm')}` : null)}
      ${vital('cf.bmi', latest.bmi !== null ? ltr(latest.bmi.toFixed(1)) : null)}
      ${vital('wt.change', change !== null ? `${ltr(signed(change))} ${tt('u.kg')}` : null, previous ? h(t('wt.since', { d: ldate(DF.DATE, previous.at) })) : '')}
    </div>`;
  const trend = weights.length >= WEIGHT_TREND_MIN
    ? `<h3 class="sub">${tt('wt.trend')}</h3>${weightChart(weights, t('wt.trend'), width)}
      ${dataTable([t('wt.col.date'), `${t('wt.col.kg')} (${t('u.kg')})`, `${t('wt.col.height')} (${t('u.cm')})`, t('cf.bmi'), t('wt.col.src')],
        weights.map(w => [ldate(DF.DATE_TIME, w.at), kgText(w.kg), w.heightCm !== null ? r1(w.heightCm) : null, w.bmi !== null ? w.bmi.toFixed(1) : null, srcLabel(w.src)]))}`
    : `<p class="hint">${tt('wt.trend_few')}</p>`;
  return box(`${staleNote}${kv}${trend}`);
}

// Keeps the Weight section of an open patient file up to date (patient.js): new weigh-ins from the Patient App appear
// without the doctor reloading. It asks the backend (load = api.js getWeights: always fresh, the same doctor-patient
// check) when the file opens, when the doctor comes back to the tab or window, every WEIGHT_POLL_MS while the page is
// visible (never while hidden), and on the Refresh button. A failed refresh keeps the weights already shown and says
// they may be out of date (never "no weight recorded"); a 404 (the patient is no longer linked to this doctor) clears
// the section and stops. Returns a stop function.
export const WEIGHT_POLL_MS = 60_000;
export function liveWeights(root, { load, width = 480, onWeights, win = globalThis, doc = globalThis.document } = {}) {
  let last = null, stopped = false, busy = false, timer = null;
  const draw = (ws, state = '', at = null) => {
    const el = root.querySelector('#wt-sec'); if (!el) return;
    el.outerHTML = weightSection(ws, { width, state, updatedAt: at });
    root.querySelector('#wt-refresh')?.addEventListener('click', () => refresh(true));
    onWeights?.(ws, state);
  };
  async function refresh(force = false) {
    if (stopped || busy || (!force && doc?.hidden)) return;
    busy = true;
    try { last = await load(); draw(last, '', Date.now()); }
    catch (e) {
      if (e?.status === 404) { stopped = true; clearInterval(timer); last = null; draw(null, 'lost'); }
      else draw(last, last === null ? '' : 'stale', null);
    } finally { busy = false; }
  }
  root.querySelector('#wt-refresh')?.addEventListener('click', () => refresh(true));
  const onVisible = () => { if (!doc?.hidden) refresh(); };
  doc?.addEventListener?.('visibilitychange', onVisible);
  win?.addEventListener?.('focus', onVisible);
  win?.addEventListener?.('pageshow', onVisible);
  timer = setInterval(() => refresh(), WEIGHT_POLL_MS);
  timer?.unref?.();   // (Node, unit tests only: an open file never keeps a test process alive)
  refresh(true);
  return () => { stopped = true; clearInterval(timer); doc?.removeEventListener?.('visibilitychange', onVisible); win?.removeEventListener?.('focus', onVisible); win?.removeEventListener?.('pageshow', onVisible); };
}
