// One card of the My Patients list (js/pages/patients.js). The whole card opens the patient's file: the name is the
// card's only link to patient.html (a "stretched link": its ::after covers the card, see .pcard in style.css), so
// keyboard, middle-click, "open in new tab" and screen readers use one real link, with no nested links and no click
// handler. The New consultation button sits above that overlay and stays its own link. The chevron at the inline
// end is decorative (aria-hidden; '›' in English, '‹' in Arabic).
import { t, tt, tv, ldate, DF } from '../core/i18n.js';
import { h, ic } from '../core/dom.js';
import { statusPill, awaitingPill, avatar, UNIT, consKind } from './components.js';

// Age, diabetes type and treatment only (the directory line)
export const patientCardMeta = p => [p.age != null ? t('pat.years', { n: p.age }) : null, p.type ? tv('ptype.', p.type) : p.reportedType ? t('pat.reported_type', { v: tv('ptype.', p.reportedType) }) : null,
  p.treat ? tv('treat.', p.treat) : null].filter(Boolean).join(' · ') || t('pat.no_profile');

export function patientCard(p) {
  const l = p.readings[0], lc = p.consultations.at(-1), st = p.status ?? 'none';
  return `<article class="pcard st-${st}" aria-label="${h(p.name)}">
    <div class="pc-id">${avatar(p.name)}<div><a class="pc-name" href="patient.html?id=${p.id}" dir="auto">${h(p.name)}</a>
      <small>${tt('st2.pid', { id: p.id })} · ${h(patientCardMeta(p))}</small></div></div>
    <div class="pc-st"><span class="pc-l">${tt('home.col.status')}</span><span class="stblock">${statusPill(p.status)}${p.awaiting ? awaitingPill() : ''}</span></div>
    <div class="pc-gl"><span class="pc-l">${tt('home4.col.last')}</span>${l
      ? `<bdi class="qty"><b class="v r-${l.st}">${h(l.v)}</b>${UNIT()}</bdi><small>${h(ldate(DF.DATE_TIME, l.at))}</small>`
      : `<small>${tt('pats.no_readings')}</small>`}</div>
    <div class="pc-cons"><span class="pc-l">${tt('pats.last_cons')}</span>${lc
      ? `<span>${h(ldate(DF.DATE, lc.at))}</span><small>${h(consKind(lc.kind))}</small>` : `<small>${tt('pats.no_cons')}</small>`}
      <small class="fu">${tt('pats.next_fu', { d: p.followUp ? ldate(DF.DATE, p.followUp.at) : t('pf.no_fu') })}</small></div>
    <div class="pc-act"><a class="btn ghost sm" href="consultation.html?id=${p.id}">${ic('steth')} ${p.awaiting ? tt('cons.new_initial') : tt('cons.new')}</a>
      <span class="pc-go" aria-hidden="true">${tt('common.chev')}</span></div>
  </article>`;
}
