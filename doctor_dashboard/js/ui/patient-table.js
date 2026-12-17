// Structured patient list (My Patients and the Statistics overview): one compact row per patient instead of large
// cards, so patients are easy to compare. Columns: Patient (name, ID) · Age · Diabetes type · Status · Latest glucose
// · Last updated · Action. A click anywhere on a row opens it (the name is the row's real link, for the keyboard,
// middle-click and screen readers; the action button is a second link to the same place). On small screens the same
// table becomes a compact list of labelled rows (CSS, .ptbl), nothing is hidden.
// Sorting: clinical priority (Critical → Abnormal → Normal → not assessed, then the most urgent flags; the same
// order as Home) or last updated (newest first), then name. Status values are the calculated ones; nothing here
// changes a classification.
import { t, tt, tv, ldate, DF } from '../core/i18n.js';
import { h, ic } from '../core/dom.js';
import { priorityCompare } from '../core/analytics.js';
import { statusPill, awaitingPill, avatar, UNIT, readingLabel, matchesPatient } from './components.js';
import { navigateTo } from './scope.js';

const maxAt = xs => xs.reduce((m, x) => (Number.isFinite(x?.at) && (m === null || x.at > m) ? x.at : m), null);
// The newest thing the patient recorded or sent: a glucose reading, a weight, a meal, a dose confirmation, a
// consultation request or an SOS call. null when there is nothing yet
export function lastUpdated(p) {
  const all = [p.readings?.[0], ...(p.weights ?? []), ...(p.meals ?? []), ...(p.doses ?? []), ...(p.requests ?? []), ...(p.sos ?? [])];
  return maxAt(all);
}
const byName = (a, b) => a.name.localeCompare(b.name) || a.id - b.id;
export const PT_SORTS = {
  priority: (a, b) => priorityCompare(a, b) || byName(a, b),
  updated: (a, b) => ((lastUpdated(b) ?? -Infinity) - (lastUpdated(a) ?? -Infinity)) || byName(a, b),
  name: byName,
  // latest glucose reading first (Statistics)
  reading: (a, b) => ((b.readings?.[0]?.at ?? -Infinity) - (a.readings?.[0]?.at ?? -Infinity)) || byName(a, b),
};
// The rows to show: search (any stored name or the patient ID), status filter ('' = all, 'none' = not assessed), sort
export function filterPatients(list, { q = '', st = '', sort = 'priority' } = {}) {
  return list.filter(p => (!st || (st === 'none' ? !p.status : p.status === st)) && matchesPatient(p, q)).sort(PT_SORTS[sort] ?? PT_SORTS.priority);
}
export const typeText = p => (p.type ? tv('ptype.', p.type) : p.reportedType ? t('pat.reported_type', { v: tv('ptype.', p.reportedType) }) : '—');

// opts.href(p): where a row leads; opts.action: label key of the row's button, or null for none (the whole row opens
// it: My Patients). Statistics: opts.counts (Map of patient id →
// readings in the selected period) adds that column, and opts.lastReading shows the time of the latest glucose reading
// instead of "Last updated"
export function patientTable(rows, { href = p => `patient.html?id=${p.id}`, action = 'pt.view', caption = '', counts = null, lastReading = false } = {}) {
  const L = k => tt('pt.col.' + k), lastKey = lastReading ? 'last_reading' : 'updated';
  const row = p => {
    const l = p.readings?.[0] ?? null, up = lastReading ? (l?.at ?? null) : lastUpdated(p), to = h(href(p));
    return `<tr class="st-${p.status ?? 'none'}" data-href="${to}">
      <td class="pt-who" data-l="${L('patient')}"><div>${avatar(p.name)}<span><a class="pt-name" href="${to}" dir="auto">${h(p.name)}</a><small>${tt('st2.pid', { id: p.id })}</small></span></div></td>
      <td data-l="${L('age')}">${p.age != null ? h(t('pat.years', { n: p.age })) : '<span class="nd">—</span>'}</td>
      <td data-l="${L('type')}">${h(typeText(p))}</td>
      <td data-l="${L('status')}"><span class="stblock">${statusPill(p.status)}${p.awaiting ? awaitingPill() : ''}</span></td>
      <td data-l="${L('glucose')}">${l ? `<bdi class="qty"><b class="v r-${l.st}">${h(l.v)}</b>${UNIT()}</bdi><small>${h(readingLabel(l.st))}</small>` : `<span class="nd">${tt('pats.no_readings')}</span>`}</td>
      <td data-l="${L(lastKey)}">${up !== null ? `<span class="when">${h(ldate(DF.DATE, up))}</span><small>${h(ldate(DF.TIME, up))}</small>` : '<span class="nd">—</span>'}</td>
      ${counts ? `<td data-l="${L('in_period')}"><b class="pt-n">${counts.get(p.id) ?? 0}</b></td>` : ''}
      ${action ? `<td class="pt-act"><a class="btn sm outline" href="${to}" tabindex="-1" aria-hidden="true">${tt(action)}${ic('arrowright')}</a></td>` : `<td class="pt-go" aria-hidden="true">${ic('arrowright')}</td>`}
    </tr>`;
  };
  return `<div class="ptbl-wrap"><table class="ptbl">${caption ? `<caption class="sr">${h(caption)}</caption>` : ''}
    <thead><tr><th scope="col">${L('patient')}</th><th scope="col">${L('age')}</th><th scope="col">${L('type')}</th><th scope="col">${L('status')}</th>
      <th scope="col">${L('glucose')}</th><th scope="col">${L(lastKey)}</th>${counts ? `<th scope="col">${L('in_period')}</th>` : ''}<th scope="col"><span class="sr">${action ? L('action') : ''}</span></th></tr></thead>
    <tbody>${rows.map(row).join('')}</tbody></table></div>`;
}

// The toolbar above the table: search, status filter, sort. ids: q, st, sort (prefixed)
export function tableControls(pre, { sort = 'priority', withNone = false, sorts = ['priority', 'updated', 'name'] } = {}) {
  return `<div class="tctl" role="search">
    <label class="tsearch">${ic('search')}<span class="sr">${tt('pats.search')}</span><input type="search" id="${pre}q" placeholder="${tt('pats.search')}" autocomplete="off" dir="auto"></label>
    <label class="tsel"><span>${tt('pats.filter')}</span><select id="${pre}st"><option value="">${tt('pats.all_status')}</option>
      ${['crit', 'ctrl', 'ok'].map(k => `<option value="${k}">${tt('st.' + k)}</option>`).join('')}${withNone ? `<option value="none">${tt('pt.not_assessed')}</option>` : ''}</select></label>
    <label class="tsel"><span>${tt('pt.sort')}</span><select id="${pre}sort">${sorts.map(k => `<option value="${k}"${k === sort ? ' selected' : ''}>${tt('pt.sort.' + k)}</option>`).join('')}</select></label>
  </div>`;
}

// A click anywhere on a row or card (not on a link or a button) opens it
export function wirePatientTable(root) {
  root.addEventListener('click', e => {
    if (e.target.closest('a, button, input, select, label')) return;
    const row = e.target.closest('[data-href]');   // a table row (My Patients) or a card (Statistics)
    if (row && root.contains(row)) navigateTo(row.dataset.href);
  });
}
