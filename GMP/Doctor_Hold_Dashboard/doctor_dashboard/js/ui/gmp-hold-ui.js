// GMP Critical Glucose Hold screens as HTML strings (pure: unit-tested without a browser; js/pages/gmp-hold.js wires
// them). Scope decision D1 = (b), 2026-12-28: this is the ONLY GMP doctor interface - view the hold, its information and
// history, the plan / replacement history (read only), and clear the hold with a documented decision reference after
// the doctor's evaluation. It contains NO approval of meal plans, replacements, nutrition targets, allergies or
// dietary restrictions, and it imports nothing from the clinical-review (approval) modules.
import { t, tt, tv, ldate, DF, ltr } from '../core/i18n.js';
import { h, ic, url } from '../core/dom.js';
import { emptyState } from './components.js';

const seconds = v => { const ms = typeof v === 'string' ? Date.parse(v) : NaN; return Number.isFinite(ms) ? Math.floor(ms / 1000) : null; };
const when = v => { const s = seconds(v); return s === null ? tt('gh.not_recorded') : h(ldate(DF.DATE_TIME, s)); };

export function resultHtml(kind, key, detail = '') {
  const role = kind === 'ok' ? 'status' : 'alert';
  return `<div class="cr-msg cr-${kind}" role="${role}">${ic(kind === 'ok' ? 'check' : 'alert')}<div><b>${tt(key)}</b>${detail ? `<p dir="auto">${h(detail)}</p>` : ''}</div></div>`;
}
export const gmpErrorHtml = (kind, detail) => resultHtml('err', 'gh.err.' + kind, detail ?? '');

export function gmpNotConfiguredHtml() {
  return `<div class="state state-empty cr-hold" role="note">${ic('info')}<div><b>${tt('gh.not_configured')}</b>
  <p>${tt('gh.not_configured_why')}</p></div></div>`;
}

// The doctor's linked patients; each opens its hold page. Nothing is requested from GMP here.
export function patientListHtml(patients) {
  const ids = Object.keys(patients ?? {}).map(Number).filter(Number.isInteger)
    .sort((a, b) => String(patients[a]?.name ?? '').localeCompare(String(patients[b]?.name ?? '')));
  if (!ids.length) return emptyState('users', 'gh.no_patients', 'gh.no_patients_sub');
  return `<p class="hint" data-gh-scope>${tt('gh.scope_note')}</p><ul class="cr-list" data-gh-patients>${ids.map(i =>
    `<li><bdi>${h(patients[i]?.name ?? t('gh.patient_n', { n: i }))}</bdi> <a class="btn secondary sm" href="${h(url('gmp-hold.html', { id: i }))}">${ic('arrowright')}<span>${tt('gh.open')}</span></a></li>`).join('')}</ul>`;
}

// The hold as the GMP Backend reports it. The clear form appears ONLY for an active hold. It needs the doctor's
// confirmation that the patient was evaluated, a typed documented reference and an explicit confirmation
// (js/pages/gmp-hold.js) - nothing is cleared automatically.
export function gmpHoldHtml(hold) {
  const active = hold?.active;
  const ep = hold?.episode;
  const past = (hold?.history ?? []).filter(x => x.status === 'cleared');
  return `
  ${active ? `<div class="cr-msg cr-err" role="alert" data-gmp-hold="active">${ic('alert')}<div><b>${tt('gh.active')}</b>
      <p>${tt('gh.reason.' + (active.reason || 'unknown'))}</p><p class="hint">${tt('gh.set_at')}: ${when(active.setAt)}</p></div></div>`
    : `<p class="empty" data-gmp-hold="none">${tt('gh.none')}</p>`}
  ${ep ? `<p class="hint">${tt('gh.episode')}: ${h(tv('gh.ep.', ep.status) || ep.status)} · ${tt('gh.regeneration')}: ${h(tv('gh.rg.', ep.regeneration) || ep.regeneration)} · ${when(ep.openedAt)}</p>` : ''}
  ${active ? `<form id="gh-clear" class="cr-form" novalidate>
      <label class="chk"><input name="evaluated" type="checkbox" required> ${tt('gh.evaluated')}</label>
      <label>${tt('gh.reference')}<input name="reference" type="text" minlength="3" maxlength="200" required dir="auto" autocomplete="off"></label>
      <p class="hint">${tt('gh.reference_hint')}</p>
      <button type="submit" class="btn">${ic('check')}<span>${tt('gh.clear')}</span></button></form>` : ''}
  ${past.length ? `<details class="msec adv"><summary><h4>${tt('gh.past')}</h4></summary><ul class="cr-list">${past.map(x =>
      `<li>${when(x.setAt)} → ${when(x.clearedAt)}${x.reference ? ` · <bdi>${h(x.reference)}</bdi>` : ''}</li>`).join('')}</ul></details>` : ''}`;
}

// Plan versions (newest first) and what each patient replacement changed - READ ONLY; nothing here can be approved.
export function gmpHistoryHtml(hist) {
  const vs = hist?.versions ?? [];
  if (!vs.length) return `<h4>${tt('gh.plans_h')}</h4><p class="empty" data-gmp-history="none">${tt('gh.plans_none')}</p>`;
  return `<h4>${tt('gh.plans_h')}</h4><div class="ptbl-wrap"><table class="ptbl cr-tbl"><caption class="sr">${tt('gh.plans_h')}</caption>
    <thead><tr><th scope="col">${tt('gh.col.version')}</th><th scope="col">${tt('gh.col.status')}</th><th scope="col">${tt('gh.col.trigger')}</th><th scope="col">${tt('gh.col.dates')}</th><th scope="col">${tt('gh.col.change')}</th></tr></thead>
    <tbody>${vs.map(v => `<tr data-version="${h(String(v.number ?? ''))}"><td>${h(String(v.number ?? ''))}</td><td>${h(tv('gh.vs.', v.status) || v.status)}</td>
      <td>${h(tv('gh.tr.', v.trigger) || v.trigger)}</td><td>${v.start ? ltr(v.start) : ''} – ${v.end ? ltr(v.end) : ''}</td>
      <td>${v.replacement?.unreadable ? tt('gh.unreadable') : v.replacement ? `${t('gh.replaced', { day: v.replacement.day, slot: v.replacement.slot })}<br><small dir="ltr">${h(v.replacement.previousTemplate ?? '—')} → ${h(v.replacement.newTemplate ?? '—')}</small>` : ''}</td></tr>`).join('')}</tbody></table></div>`;
}
