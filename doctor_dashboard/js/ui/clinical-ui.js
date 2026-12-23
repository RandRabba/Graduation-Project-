// Clinical pieces shared by the patient file, Nutrition, Reports and the consultation form.
import { t, tt, tv, ldate, DF, ltr, iso, RTL, chev } from '../core/i18n.js';
import { h, ic } from '../core/dom.js';
import { adherence, syncPayload } from '../core/medications.js';
import { PROTOCOLS } from '../core/protocols.js';
import { LABS, bmi } from '../core/record.js';
import { medDose, medSchedule, medLine, consKind, readingLabel, deletedNote } from './components.js';
import { targets, stRange, statusReason } from '../core/clinical.js';
import { DAY } from '../core/time.js';
import { SYNC_READY } from '../data/api.js';

const dt = ts => ldate(DF.DATE_TIME, ts);

// "Why this status?" for the patient file header: ONE line that also says where the status comes from.
// From core/clinical statusReason (the same steps as overallStatus), at most 2 reasons, most important first:
// "Last 14 days: time in range 60% (goal >70%) · time above 180 mg/dL: 40% (goal <25%)"; the latest-reading and
// no-data reasons are their own sentence. Facts and numbers only. A status sent by the backend keeps its source line
// ("Status sent by the backend"); a calculated reason is shown only when it matches the status.
// Percentages are whole numbers like the tiles and bars, except when the rounded value would equal the goal while
// the goal is not met (69.6% → "70% (goal >70%)"): then one decimal. statusReason's data is not changed
const PERIOD_WHY = ['below', 'above', 'tir_low', 'all_met'];
const whyPct = x => {
  if (x.pct === undefined) return x;
  const r = Math.round(x.pct);
  return { ...x, pct: x.goal !== undefined && r === x.goal ? x.pct.toFixed(1) : r };
};
export function statusWhy(p) {
  if (p.statusSrc === 'backend') return `<small class="why">${tt('status.src.backend')}</small>`;
  const r = statusReason(p, p.readings);
  if (r.status !== (p.status ?? null)) return '';
  // Time in range is not shown anywhere: its reason is left out (the status itself is unchanged)
  const rs = r.reasons.filter(x => x.k !== 'tir_low').slice(0, 2).map(whyPct);
  if (!rs.length) return '';
  const line = PERIOD_WHY.includes(rs[0].k) ? t('why.p14', { r: rs.map(x => t('why.' + x.k, x)).join(' · ') }) : t('why.' + rs[0].k, rs[0]);
  return `<small class="why">${h(line)}</small>`;
}
const para = s => (s ? `<p dir="auto">${h(s).replace(/\n/g, '<br>')}</p>` : `<p class="hint">—</p>`);

// Recorded HbA1c values (any date), newest first, as { v, at }; a lab without its own date uses the date of its
// consultation. Shared by the patient Overview tile and the consultation page snapshot
export function a1cHistory(p) {
  const consAt = cid => p.consultations.find(c => c.id === cid)?.at ?? null;
  return p.labs.filter(l => l.test === 'hba1c' && Number.isFinite(l.v)).map(l => ({ v: l.v, at: Number.isFinite(l.at) ? l.at : consAt(l.cid) }))
    .sort((x, y) => (y.at ?? -Infinity) - (x.at ?? -Infinity));
}

// ===== Protocol and targets =====
export function protocolBox(p) {
  const pr = PROTOCOLS[p.protocolId], tg = p.targets, c = [...p.consultations].reverse().find(x => x.targets || x.protocol);
  return `<div class="kv">
    <div><span>${tt('pf.type')}</span><b>${p.type ? h(tv('ptype.', p.type)) : `${tt('pf.type_unconfirmed')}${p.reportedType ? ' · ' + h(t('pat.reported_type', { v: tv('ptype.', p.reportedType) })) : ''}`}</b></div>
    <div><span>${tt('pf.protocol')}</span><b>${tt('prot.' + pr.id)} <small>v${h(pr.version)}</small></b>${pr.reviewed ? '' : `<span class="pill b-draft">${tt('prot.unreviewed')}</span>`}</div>
    <div><span>${tt('glu.target')}</span><b>${ltr(tg.low + '–' + tg.high + ' mg/dL')}</b></div>
    <div><span>${tt('pf.goals')}</span><b>${ltr(`TBR < ${tg.tbr}% · TAR < ${tg.tar}%`)}</b></div>
    <div><span>${tt('pf.targets_src')}</span><b>${p.indivTargets ? tt('pf.indiv', { d: ldate(DF.DATE, c.at) }) : p.awaiting ? tt('pf.default_await') : tt('pf.default')}</b></div>
  </div>`;
}

// Overview summary: type (confirmed or self-reported), target range and protocol with its review state; goals and
// the source of the targets in a collapsible "View protocol details" (same data as protocolBox)
export function protocolSummary(p, id) {
  const pr = PROTOCOLS[p.protocolId], tg = p.targets, c = [...p.consultations].reverse().find(x => x.targets || x.protocol);
  const dxC = p.consultations.find(x => x.dx?.type);   // the consultation that first documented the type
  const type = p.type ? `${h(tv('ptype.', p.type))} <span class="pill b-ok">${tt('pf.type_confirmed')}</span><small>${tt('pf.confirmed_at', { d: ldate(DF.DATE, dxC.at) })}</small>`
    : p.reportedType ? `${h(tv('ptype.', p.reportedType))} <span class="pill b-none">${tt('pf.type_self')}</span>` : tt('pf.type_unconfirmed');
  return `<div class="kv psum">
    <div><span>${tt('pf.type')}</span><b>${type}</b></div>
    <div><span>${tt('glu.target')}</span><b>${ltr(tg.low + '–' + tg.high + ' mg/dL')}</b></div>
    <div><span>${tt('pf.protocol')}</span><b>${tt('prot.' + pr.id)}</b>${pr.reviewed ? `<span class="pill b-ok">${tt('prot.reviewed')}</span>` : `<span class="pill b-draft">${tt('prot.unreviewed')}</span>`}</div>
  </div>
  <div class="psum-act"><button type="button" class="btn ghost sm pdet-t" data-disclose aria-expanded="false" aria-controls="pdet-${id}">${ic('chevdown')}<span>${tt('pf.proto_details')}</span></button>
    <a class="btn ghost sm" href="consultation.html?id=${id}#targets">${ic('steth')}<span>${tt('pf.edit_targets')}</span></a></div>
  <div class="kv pdet" id="pdet-${id}" hidden>
    <div><span>${tt('pf.goals')}</span><b>${ltr(`TBR < ${tg.tbr}% · TAR < ${tg.tar}%`)}</b></div>
    <div><span>${tt('pf.targets_src')}</span><b>${p.indivTargets ? tt('pf.indiv', { d: ldate(DF.DATE, c.at) }) : p.awaiting ? tt('pf.default_await') : tt('pf.default')}</b></div>
    <div><span>${tt('pf.version')}</span><b>v${h(pr.version)}</b></div>
  </div>`;
}
// Disclosure buttons ([data-disclose], e.g. "View protocol details"): show / hide the element named by aria-controls
// and keep aria-expanded in step. root: wire only the buttons inside it; safe to call again
export function wireDisclosures(root = document) {
  root.querySelectorAll('[data-disclose]').forEach(b => {
    if (b.dataset.discloseOn) return; b.dataset.discloseOn = '1';
    b.addEventListener('click', () => {
      const panel = document.getElementById(b.getAttribute('aria-controls')); if (!panel) return;
      const open = b.getAttribute('aria-expanded') !== 'true';
      b.setAttribute('aria-expanded', open); panel.hidden = !open;
    });
  });
}
// Overview summary: current prescriptions (one line each) and the next follow-up, from the existing records only
// Each active medication with its adherence over the last 14 days: core/medications adherence() with the same window
// and prescription line as the Statistics page; hidden when the medication had no scheduled doses in that period.
// Then the last consultation (date + kind) and the next follow-up
export function treatmentSummary(p, t0) {
  const meds = p.regimen.active, from = t0 - 14 * DAY;
  const adh = v => { const a = adherence(p.doses, from, t0, v.rx); return a.scheduled ? `<small class="adh">${tt('ov.adh_pct', { v: a.pct })}</small>` : ''; };
  const tx = meds.length ? `<ul class="txl">${meds.map(v => `<li><b dir="auto">${h(v.drug)}</b> <span>${h(medDose(v))}</span><small>${h(medSchedule(v))}</small>${adh(v)}</li>`).join('')}</ul>`
    : `<p class="txt">${tt('pf.no_tx')}</p>`;
  const lc = p.consultations.at(-1);
  const lcHtml = lc ? `<b>${h(ldate(DF.DATE, lc.at))}</b> · ${h(consKind(lc.kind))}` : `<span>${tt('pats.no_cons')}</span>`;
  const fu = p.followUp ? `<b class="${p.followUp.at < t0 ? 'late' : ''}">${h(ldate(DF.FOLLOW_UP, p.followUp.at))}</b>${p.followUp.at < t0 ? ` <span class="pill b-ctrl">${tt('pf.overdue')}</span>` : ''}${p.followUp.notes ? `<small dir="auto">${h(p.followUp.notes)}</small>` : ''}`
    : `<span>${tt('pf.no_fu')}</span>`;
  return `<div class="kv tsum"><div><span>${tt('pf.current_tx')}</span><div>${tx}</div></div><div><span>${tt('pats.last_cons')}</span><div class="lc">${lcHtml}</div></div><div><span>${tt('pf.next_fu')}</span><div class="fu">${fu}</div></div></div>`;
}

// ===== Medications =====
export function activeMedsTable(p, compact = false) {
  const t0 = Date.now() / 1000;
  if (!p.regimen.active.length) return `<p class="txt">${p.awaiting ? tt('med.none_await') : tt('med.none')}</p>`;
  // Duration only when at least one prescription has an end (otherwise every row would say "Ongoing").
  // Adherence on one line: 7 days (with doses) · 14 days, the same adherence() windows as before.
  // Sync: every prescription has the same status today (the backend is not connected), so one note under the table
  // instead of the same pill on every row
  const dur = p.regimen.active.some(v => v.end);
  return `<div class="tscroll"><table class="tbl mtbl"><thead><tr><th>${tt('med.col.drug')}</th><th>${tt('med.col.dose')}</th><th>${tt('med.col.schedule')}</th>${compact ? '' : `<th>${tt('med.col.start')}</th>${dur ? `<th>${tt('med.col.duration')}</th>` : ''}<th>${tt('med.col.adh')}</th>`}</tr></thead><tbody>
    ${p.regimen.active.map(v => { const a7 = adherence(p.doses, t0 - 7 * 86400, t0, v.rx), a14 = adherence(p.doses, t0 - 14 * 86400, t0, v.rx);
      return `<tr><td><b dir="auto">${h(v.drug)}</b><small>${h(t('route.' + v.route))}</small></td><td>${h(medDose(v))}</td><td>${h(medSchedule(v))}</td>${compact ? '' : `
        <td>${h(ldate(DF.DATE, v.start))}<small><a href="#c-${h(v.cid)}" data-goto="t-con">${tt('med.from_cons')}</a></small></td>
        ${dur ? `<td>${v.end ? h(t('med.until', { d: ldate(DF.DATE, v.end) })) : tt('med.ongoing')}</td>` : ''}
        <td class="adh1">${a7.pct === null && a14.pct === null ? '—' : tt('med.adh_line', { p7: a7.pct ?? '—', a: a7.taken, b: a7.scheduled, p14: a14.pct ?? '—' })}</td>`}</tr>`; }).join('')}
  </tbody></table></div>${compact ? '' : SYNC_READY ? syncNote(p) : `<p class="hint msync">${tt('med.sync_note')}</p>`}`;
}
// API mode: the treatment reaches the Patient App when a consultation is saved; this button sends it again (patient.js
// wires #resync) for the case where that failed
function syncNote(p) {
  if (!p.regimen.versions.length) return '';
  return `<p class="hint msync">${tt('med.sync_done')} <button type="button" class="lnk" id="resync">${tt('med.sync_again')}</button>
    <span id="resync-msg" role="status"></span></p>`;
}
// Every prescription version, newest first, with what it replaced and why
export function medHistory(p) {
  const vs = [...p.regimen.versions].sort((a, b) => b.start - a.start || b.id.localeCompare(a.id));
  if (!vs.length) return `<p class="txt">${tt('med.no_history')}</p>`;
  const prevOf = v => p.regimen.versions.find(x => x.id === v.prev);
  const items = [];
  for (const v of vs) {
    if (v.stopCid) items.push({ at: v.end, html: `<li class="mh stop"><b>${tt('medact.stop')}: ${h(iso(v.drug))} ${h(medDose(v))}</b><small>${h(dt(v.end))} · <a href="#c-${h(v.stopCid)}" data-goto="t-con">${tt('med.from_cons')}</a></small>${v.stopReason ? `<p>${tt('med.reason')}: <span dir="auto">${h(v.stopReason)}</span></p>` : ''}</li>` });
    const pv = prevOf(v);
    items.push({ at: v.start, html: `<li class="mh ${v.act}"><b>${tt('medact.' + v.act)}: ${h(medLine(v))}</b> <span class="pill b-rx-${v.status}">${tt('rxst.' + v.status)}</span>
      <small>${h(dt(v.start))}${v.end ? ' → ' + h(ldate(DF.DATE, v.end)) : ''} · <a href="#c-${h(v.cid)}" data-goto="t-con">${tt('med.from_cons')}</a></small>
      ${pv ? `<p>${tt('med.prev')}: ${h(medDose(pv))} · ${h(medSchedule(pv))}</p>` : ''}${v.reason ? `<p>${tt('med.reason')}: <span dir="auto">${h(v.reason)}</span></p>` : ''}</li>` });
  }
  return `<ol class="mhist">${items.sort((a, b) => b.at - a.at).map(x => x.html).join('')}</ol>`;
}
export function syncPreview(p) {
  if (!p.regimen.active.length) return '';
  return `<details class="dtable"><summary>${tt('sync.preview')}${chev()}</summary><p class="hint">${tt('sync.preview_note')}</p>
    <pre class="code" dir="ltr">${h(JSON.stringify(p.regimen.active.map(v => syncPayload(p.id, v)), null, 2))}</pre></details>`;
}

// ===== One documented consultation: a compact expandable card (collapsed by default) =====
// Summary: type (Initial / Follow-up), date and time, medication changes, follow-up. Expanded, the record in clinical
// order: reason for visit → examination and vital signs → diagnosis and conditions → laboratory results →
// medication changes with their reasons → treatment plan (with protocol and targets) → follow-up → clinical notes.
// Read-only: records are never edited here (a correction is a new consultation).
export function consultationCard(c, p, open = false) {
  const e = c.exam ?? {}, b = bmi(e.weight, e.height), meds = c.meds ?? [];
  const changed = meds.filter(m => m.act !== 'continue'), kept = meds.filter(m => m.act === 'continue');
  const V = p.regimen.versions;
  const vOf = m => V.find(x => x.id === `${m.rx}@${c.id}`) ?? V.find(x => x.rx === m.rx) ?? m;
  // Version in effect just before this consultation (for "previous" doses); null when not documented
  const before = m => V.filter(x => x.rx === m.rx && x.start < c.at).sort((a, b) => b.start - a.start)[0] ?? null;
  const ND = `<em class="nd">${tt('cs.not_doc')}</em>`;
  const sched = v => (v ? [v.route ? t('route.' + v.route) : null, medSchedule(v)].filter(Boolean).join(' · ') : null);
  // One medication decision: action, name, previous → new dose (only what is documented), route and schedule, reason
  const medRow = m => {
    const v = vOf(m), now0 = V.find(x => x.id === `${m.rx}@${c.id}`), prev = m.act === 'change' ? (V.find(x => x.id === now0?.prev) ?? null) : before(m);
    const drug = iso(v.drug ?? m.drug ?? prev?.drug ?? m.rx);
    const dose = m.act === 'start' ? `<span class="dnew">${h(medDose(v))}</span>`
      : m.act === 'change' ? `<span class="dprev">${prev ? h(medDose(prev)) : ND}</span> <span class="arr" aria-hidden="true">${RTL ? '←' : '→'}</span> <span class="dnew">${now0 ? h(medDose(now0)) : ND}</span>`
      : m.act === 'stop' ? `<span class="dprev">${prev ? h(medDose(prev)) : ND}</span> <span class="arr" aria-hidden="true">${RTL ? '←' : '→'}</span> <span class="dstop">${tt('medact.stop')}</span>`
      : (prev ? `${h(medDose(prev))} <small>(${tt('cs.unchanged')})</small>` : ND);
    const doseLbl = m.act === 'change' || m.act === 'stop' ? 'cs.dose_change' : 'med.col.dose';
    const sc = sched(m.act === 'change' ? now0 : m.act === 'stop' || m.act === 'continue' ? prev : v);
    const why = m.reason ? `<span dir="auto">${h(m.reason)}</span>` : m.act === 'continue' ? '' : ND;
    return `<li class="mrx a-${m.act}"><div class="mrx-h"><span class="act">${tt('medact.' + m.act)}</span><b class="drug">${h(drug)}</b></div>
      <dl class="mrx-d"><div><dt>${tt(doseLbl)}</dt><dd>${dose}</dd></div><div><dt>${tt('cs.route_sched')}</dt><dd>${sc ? h(sc) : ND}</dd></div>
        ${why ? `<div class="w"><dt>${tt('cs.reason_l')}</dt><dd>${why}</dd></div>` : ''}</dl></li>`;
  };
  // Saved records are final (they are not edited afterwards); a record sent as a draft by the backend says so
  const st = c.status === 'draft' ? 'draft' : 'final';
  const FU_ST = ['scheduled', 'completed', 'cancelled'];
  const vital = (k, v) => `<div><span>${tt(k)}</span><b>${v ?? '—'}</b></div>`;
  const sec = (key, body) => `<section class="cs"><h4>${tt(key)}</h4><div>${body}</div></section>`;
  const none = `<p class="hint">—</p>`;
  return `<details class="ccard k-${c.kind === 'initial' ? 'initial' : 'follow_up'}" id="c-${h(c.id)}"${open ? ' open' : ''}>
    <summary><span class="ck">${ic('steth')}</span>
      <span class="cs-t"><b>${h(consKind(c.kind))}</b>${st === 'draft' ? ` <span class="pill rs-draft">${tt('cs.st.draft')}</span>` : ''}${c.urgent ? ` <span class="pill b-ctrl">${tt('cs.urgent')}</span>` : ''}<small>${h(dt(c.at))}${c.mode && c.mode !== 'in_person' ? ' · ' + tt('cons.mode.' + c.mode) : ''}</small></span>
      <span class="cs-m">${changed.length ? `<span class="chg">${ic('pill')} ${(changed.length === 1 ? tt('cons.n_changes_one') : tt('cons.n_changes', { n: changed.length }))}</span>` : `<small>${tt('cons.no_changes')}</small>`}
        ${c.followUp?.at ? `<small>${tt('cs.fu_on', { d: ldate(DF.DATE, c.followUp.at) })}</small>` : ''}</span></summary>
    <div class="cdoc">
      <p class="cmeta"><span>${tt('cs.status')}: <b>${tt('cs.st.' + st)}</b></span><span>${c.by ? tt('cs.by', { n: c.by }) : `${tt('cs.by_l')}: ${ND}`}</span></p>
      ${sec('cs.reason', `${c.complaint ? para(c.complaint) : none}${c.history ? `<h5>${tt('cf.history')}</h5>${para(c.history)}` : ''}`)}
      ${sec('cs.exam', `<div class="kv sm">${vital('cf.weight', e.weight ? ltr(e.weight) + ' ' + tt('u.kg') : null)}${vital('cf.height', e.height ? ltr(e.height) + ' ' + tt('u.cm') : null)}
        ${vital('cf.bmi', b)}${vital('cf.bp', e.sys ? ltr(e.sys + '/' + e.dia) + ' ' + tt('u.mmhg') : null)}${vital('cf.hr', e.hr ? ltr(e.hr) + ' ' + tt('u.bpm') : null)}</div>${e.notes ? para(e.notes) : ''}`)}
      ${sec('cs.dx', c.dx ? `<p><b>${h(tv('ptype.', c.dx.type))}</b>${c.dx.since ? ' · ' + tt('cf.since_v', { y: c.dx.since }) : ''}</p>
        ${c.dx.conditions?.length ? `<p class="chips">${c.dx.conditions.map(k => `<span>${tt('cond.' + k)}</span>`).join('')}</p>` : ''}${c.dx.notes ? para(c.dx.notes) : ''}` : none)}
      ${sec('cs.labs', c.labs?.length ? `<table class="tbl sm"><tbody>${c.labs.map(l => `<tr><td>${tt('lab.' + l.test)}</td><td><b>${ltr(l.v + ' ' + (LABS[l.test] ?? ''))}</b></td><td><small>${h(ldate(DF.DATE, l.at))}</small></td></tr>`).join('')}</tbody></table>` : none)}
      ${sec('cs.meds', `${changed.length ? `<ul class="mrxlist">${changed.map(medRow).join('')}</ul>` : `<p>${tt('cons.no_changes')}</p>`}
        ${kept.length ? `<ul class="mrxlist kept">${kept.map(medRow).join('')}</ul>` : ''}`)}
      ${sec('cs.plan', `${para(c.plan)}<p class="tgt"><small>${c.protocol ? tt('prot.' + c.protocol) : ''}${c.targets ? ' · ' + ltr(`${c.targets.low}–${c.targets.high} mg/dL · TBR < ${c.targets.tbr}%`) : c.protocol ? ' · ' + tt('cf.targets_default') : ''}</small></p>`)}
      ${sec('cs.fu', c.followUp?.at ? `<p><b>${h(ldate(DF.FOLLOW_UP, c.followUp.at))}</b>${FU_ST.includes(c.followUp.status) ? ` <span class="pill fu-${c.followUp.status}">${tt('cs.fu_st.' + c.followUp.status)}</span>` : ''}</p>
        ${c.followUp.notes ? `<p><span class="lbl2">${tt('cs.fu_reason')}:</span> <span dir="auto">${h(c.followUp.notes)}</span></p>` : ''}` : none)}
      ${c.notes ? sec('cf.notes', para(c.notes)) : ''}
    </div></details>`;
}

// ===== Meal log: compact rows, details on demand =====
const IMPCL = { low: 'ok', moderate: 'ctrl', high: 'crit' };
export function mealLog(meals, { patients = null, limit = 20, id = 'mlog' } = {}) {
  if (!meals.length) return `<p class="empty">${tt('meals.none')}</p>`;
  const row = (m, i) => { const d = Number.isFinite(m.after) ? m.after - m.before : null;
    return `<details class="mrow ${IMPCL[m.imp] ?? 'none'}"${i >= limit ? ' hidden data-more' : ''} data-s="${h((m.name + ' ' + m.items.join(' ')).toLocaleLowerCase())}">
      <summary><span class="mt"><b dir="auto">${h(m.name)}</b><small>${patients ? `${h(patients[m.pid]?.name ?? '')} · ` : ''}${h(tv('mealtype.', m.type))} · ${h(ldate(DF.DATE_TIME, m.at))}</small></span>
        <span class="mc"><b>${h(m.carbs)}</b> ${tt('unit.g')}<small>${tt('meals.carbs')}</small></span><span class="mc"><b>${h(m.kcal)}</b><small>${tt('meals.kcal')}</small></span>
        <span class="mg">${ltr(`${m.before} → ${m.after ?? '…'}`)}<small>${d === null ? tt('meals.pending') : ltr((d >= 0 ? '+' : '') + d + ' mg/dL')}</small></span>
        <span>${m.imp ? `<span class="pill b-${IMPCL[m.imp]}">${tt('imp.' + m.imp)}</span>` : `<span class="pill b-none">${tt('imp.none')}</span>`}</span></summary>
      <div class="mdet"><div class="chips"><span><b>${h(m.protein)} ${tt('unit.g')}</b> ${tt('meals.protein')}</span><span><b>${h(m.fat)} ${tt('unit.g')}</b> ${tt('meals.fat')}</span>
        <span>${tt('meals.src_' + (m.src ?? 'cgm'))}</span></div><div class="tags">${m.items.map(i => `<span dir="auto">${h(i)}</span>`).join('')}</div></div></details>`; };
  return `<div class="mlog" id="${id}">${meals.map(row).join('')}</div>${meals.length > limit ? `<button class="btn ghost sm" data-showall="${id}">${tt('meals.show_all', { n: meals.length })}</button>` : ''}`;
}
export function wireMealLog() {
  document.querySelectorAll('[data-showall]').forEach(b => b.onclick = () => {
    document.querySelectorAll(`#${b.dataset.showall} [data-more]`).forEach(x => { x.hidden = false; }); b.remove(); });
}
// Links inside the patient file that jump to another tab (e.g. a medication → its consultation)
export function wireTabLinks() {
  document.querySelectorAll('[data-goto]').forEach(a => a.addEventListener('click', e => {
    const b = document.querySelector(`.tabs button[data-tab="${a.dataset.goto}"]`); if (!b) return;
    e.preventDefault(); b.click();
    const target = document.querySelector(a.getAttribute('href'));
    if (target) { target.open = true; target.scrollIntoView({ block: 'start' }); }
  }));
}

// ===== Why a glucose alert was generated: the rule that fired and the readings of the episode =====
// Read-only view of the same alert (core/clinical.js deriveAlerts or the backend); nothing is recalculated
// differently. An episode = the readings in the same state from its start (a.at) to its end (a.end).
// compact (patient-file alert list only): the collapsed line is just "Details", because the row already shows the
// number of readings; the rule ("Why this alert: …") appears once, inside the expanded part. Default unchanged
export function alertBasis(p, a, open = false, compact = false) {
  const tg = targets(p), end = a.end ?? a.at;
  const lowSide = a.st === 'low' || (a.st === 'crit' && a.v < tg.low);
  const same = r => (a.st === 'crit' ? r.st === 'crit' && (r.v < tg.low) === lowSide : r.st === a.st);
  // a single-reading alert is that one reading (a manual reading); a longer episode is consecutive sensor readings
  const rs = (a.n > 1 ? p.readings.filter(r => r.src === 'cgm' && r.at >= a.at && r.at <= end && same(r))
    : p.readings.filter(r => r.at === a.at && r.v === a.v).slice(0, 1)).sort((x, y) => x.at - y.at);
  const rule = a.st === 'ctrl' ? t('ab.rule_ctrl', { v: tg.high }) : t(a.st === 'crit' ? 'ab.rule_l2' : 'ab.rule', { r: stRange(a.st, tg, a.v) });
  // the patient deleted the reading: there is no row to show, so a sentence says why instead of an empty table
  if (a.deleted) return `<details class="abasis"${open ? ' open' : ''}><summary>${compact ? tt('ab.details') : `${tt('ab.title')} · ${h(rule)} · ${h(deletedNote(a))}`}${chev()}</summary>
    ${compact ? `<p class="abrule">${tt('ab.title')}: ${h(rule)}</p>` : ''}<p class="abdel">${tt('al.deleted_why')}</p></details>`;
  return `<details class="abasis"${open ? ' open' : ''}>${compact ? `<summary>${tt('ab.details')}${chev()}</summary><p class="abrule">${tt('ab.title')}: ${h(rule)}</p>`
    : `<summary>${tt('ab.title')} · ${h(rule)} · ${tt('ab.n', { n: rs.length })}${chev()}</summary>`}
    <div class="tscroll"><table class="tbl sm"><thead><tr><th>${tt('ab.c.time')}</th><th>mg/dL</th><th>${tt('ab.c.src')}</th><th>${tt('ab.c.class')}</th></tr></thead>
    <tbody>${rs.map(r => `<tr><td>${h(ldate(DF.DATE_TIME, r.at))}</td><td><b class="r-${r.st}">${h(r.v)}</b></td><td>${tt(r.src === 'cgm' ? 'glu.sensor' : 'glu.manual')}</td><td>${h(readingLabel(r.st))} ${ltr('(' + stRange(r.st, tg, r.v) + ')')}</td></tr>`).join('')}</tbody></table></div></details>`;
}
