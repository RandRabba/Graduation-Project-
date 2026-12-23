// Shared HTML pieces. Each returns an HTML string.
import { t, tt, tv, ldate, DF, ltr, iso, chev } from '../core/i18n.js';
import { h, ic, initials, dash } from '../core/dom.js';
import { DAY, now, today, addDays, addHours, ymd, parseYmd, startOfDay } from '../core/time.js';
import { targets, stRange, dailyAverages } from '../core/clinical.js';
import { docPhoto, SYNC_READY } from '../data/api.js';
import { targetLines } from './charts.js';

export const PST = { ok: t('st.ok'), ctrl: t('st.ctrl'), high: t('st.high'), crit: t('st.crit'), low: t('st.low') };
// Label of a single READING. Same as PST except 'ctrl': a reading of 181–250 is "Above target"; "Abnormal" is only
// the patient's overall status (badge, status history, statistics), which can also come from a low reading (54–69)
// when there is no sensor data, so it is not called "Above target"
export const readingLabel = st => (st === 'ctrl' ? t('st.reading.ctrl') : PST[st]);
export const GSRC = { manual: [ic('drop'), t('src.manual')], cgm: [ic('activity'), t('src.cgm')] };
export const RTYPE = { med: [ic('pill'), t('rtype.med')], glu: [ic('drop'), t('rtype.glu')], meal: [ic('meal'), t('rtype.meal')], visit: [ic('calendar'), t('rtype.visit')], appt: [ic('calendar'), t('rtype.appt')], custom: [ic('note'), t('rtype.custom')] };
export const RREP = { once: t('rrep.once'), daily: t('rrep.daily'), weekly: t('rrep.weekly') };
export const RST = { up: t('rst.up'), done: t('rst.done'), missed: t('rst.missed') };
const RCL = { up: 'info', done: 'ok', missed: 'high' };
export const UNIT = () => ` <span>${tt('unit.mgdl')}</span>`;
export const lower = s => String(s).toLocaleLowerCase();

// ===== Patient search (Home, Patients, Statistics): one rule everywhere, independent of the UI language =====
// Normalized for comparison: trimmed, Latin lower-case, spaces collapsed, Arabic diacritics (tashkeel, superscript
// alef) and tatweel removed, أ إ آ ٱ → ا, ى → ي, ة → ه, bidi control marks removed
const AR_MARKS = /[ؐ-ًؚ-ٰٟۖ-ۭـ‎‏⁦-⁩]/g;
export const normSearch = s => String(s ?? '').normalize('NFC').replace(AR_MARKS, '').toLowerCase()
  .replace(/[أإآٱ]/g, 'ا').replace(/ى/g, 'ي').replace(/ة/g, 'ه').replace(/\s+/g, ' ').trim();
// Every stored name of a patient: the displayed name plus, when present, both language versions
// (p.names = { en, ar }). No transliteration: "Sobhi" finds صبحي only when both names are stored
const nameKeys = new WeakMap();
const keysOf = p => {
  if (!nameKeys.has(p)) nameKeys.set(p, [...new Set([p.name, p.names?.en, p.names?.ar].filter(Boolean).map(normSearch))]);
  return nameKeys.get(p);
};
// True when the query is empty, matches part of any stored name, or is a patient ID (or its start, "#12" works too)
export function matchesPatient(p, query) {
  const q = normSearch(query).replace(/^#/, '');
  if (!q) return true;
  if (/^\d+$/.test(q) && String(p.id).startsWith(q)) return true;
  return keysOf(p).some(k => k.includes(q));
}
// Text of unknown language (typed by a person) gets automatic direction; text built by the dashboard is already
// isolated (core/i18n.js bidi) and must inherit the page direction, because automatic direction ignores isolates
export const auto = s => (/[\u2066-\u2069]/.test(String(s ?? '')) ? `<span>${h(s)}</span>` : `<bdi>${h(s)}</bdi>`);

// "52 years · Male · Type 2 · Insulin". Before the initial consultation the type is self-reported
export function patientMeta(p) {
  const a = [];
  if (p.age !== null && p.age !== undefined) a.push(t('pat.years', { n: p.age }));
  // 'M' / 'F' (also 'male' / 'female'); anything else is left out rather than shown as an untranslated key
  const sx = { m: 'M', male: 'M', f: 'F', female: 'F' }[String(p.sex ?? '').toLowerCase()];
  if (sx) a.push(t('sex.' + sx));
  if (p.type) a.push(tv('ptype.', p.type));
  else if (p.reportedType) a.push(t('pat.reported_type', { v: tv('ptype.', p.reportedType) }));
  if (p.treat) a.push(tv('treat.', p.treat));
  return a.length ? a.join(' · ') : t('pat.no_profile');
}
export const statusPill = st => (st && PST[st] ? `<span class="pill b-${st}">${h(PST[st])}</span>` : `<span class="pill b-none">${tt('common.no_data')}</span>`);
export const awaitingPill = () => `<span class="pill b-await">${ic('calendar')} ${tt('cons.awaiting')}</span>`;
// Status with where it comes from, so a status is never shown without saying how it was obtained
export const statusSource = p => (p.statusSrc === 'backend' ? tt('status.src.backend') : tt('status.src.calc'));
export function statusBlock(p) {
  return `<span class="stblock">${statusPill(p.status)}${p.awaiting ? awaitingPill() : ''}<small>${statusSource(p)}</small></span>`;
}
export const flagText = f => t('flag.' + f.k, { ...(f.a ?? {}), at: f.a?.at ? ldate(DF.DATE, f.a.at) : '' });
// Time in range is not shown anywhere: its flag is left out of the chips (the flag itself and the sorting are unchanged)
export const flagChips = (all, max = 4) => { const flags = all.filter(f => f.k !== 'tir_low'); return flags.length ? `<span class="flags">${flags.slice(0, max).map(f => `<span class="flag f-${f.sev}">${h(flagText(f))}</span>`).join('')}${flags.length > max ? `<span class="flag f-info">+${flags.length - max}</span>` : ''}</span>` : ''; };

// Medication helpers
// The dose and its unit stay together, and an English drug name keeps its own direction, in Arabic text
export const medDose = v => iso(`${v.dose} ${t('unit.' + v.unit)}`);
export const medSchedule = v => [t('freq.' + v.freq), ...(v.timing ?? []).map(k => t('timing.' + k))].join(' · ');
export const medLine = v => `${iso(v.drug)} ${medDose(v)} · ${t('route.' + v.route)} · ${medSchedule(v)}`;

export const alertTitle = a => t('al.title.' + a.st, { v: a.v ?? '—' }) + (a.n > 1 ? ' · ' + t('al.episode', { n: a.n }) : '');
// "Patient deleted this reading" for such an alert (core/notify.js withDeletedAlerts), '' for every other one
export const deletedNote = a => (a.deleted ? t('al.deleted') : '');
// One alert in a medical report (reports.html). sev: crit_hi | crit_lo | low | ctrl
export const reportAlertItem = (a, sev) => `<li class="r-${a.st === 'crit' ? 'crit' : a.st}"><b>${tt('al.sev.' + sev)}</b> · ${ltr(`${a.v ?? '—'} ${t('unit.mgdl')}`)}${a.n > 1 ? ` · ${tt('ab.n', { n: a.n })}` : ''} · ${h(ldate(DF.DATE_TIME, a.at))}${a.deleted ? ` · ${h(deletedNote(a))}` : ''}</li>`;
// Consultation type as displayed: only Initial or Follow-up. An older record stored as 'urgent' is a follow-up visit;
// the record itself (kind, date, notes, treatment changes) is unchanged. Urgency is a separate flag (c.urgent)
export const consKind = k => t(k === 'initial' ? 'cons.kind.initial' : 'cons.kind.follow_up');
export const reportTitle = r => t('rep.title.' + r.kind);

// ===== One design system for navigation and page states (every page) =====
// Back: a quiet text button, arrow then label (the arrow points back in the reading direction, mirrored in Arabic)
export const backLink = (href, key, vars) => `<a class="btn-back" href="${h(href)}">${ic('arrowleft')}<span>${tt(key, vars)}</span></a>`;
// Empty state of one section (never the whole page): icon, title, optional line, optional action
export const emptyState = (icon, titleKey, subKey = '', action = '', vars = {}) => `<div class="state state-empty" role="status">${ic(icon)}<div><b>${tt(titleKey, vars)}</b>${subKey ? `<p>${tt(subKey, vars)}</p>` : ''}</div>${action}</div>`;
// Error state of one section: what failed, and a Retry button (id given by the caller)
export const errorState = (titleKey, retryId, subKey = 'ui.try_again') => `<div class="state state-err" role="alert">${ic('alert')}<div><b>${tt(titleKey)}</b><p>${tt(subKey)}</p></div>${retryId ? `<button type="button" class="btn secondary sm" id="${retryId}">${ic('refresh')}<span>${tt('ui.retry')}</span></button>` : ''}</div>`;
export const avatar = (name, cls = 'avatar', tag = 'div') => `<${tag} class="${cls}">${h(initials(name))}</${tag}>`;
export const card = (cls, icon, label, value, sub = '') =>
  `<div class="card ${cls}"><div class="ico">${ic(icon)}</div><div><small>${h(label)}</small><b>${value}</b>${sub ? `<small class="csub">${sub}</small>` : ''}</div></div>`;

// ===== Notifications: icon, title and detail line =====
export const NICON = { glucose: 'alert', sos: 'alert', request: 'calendar', message: 'chat', treatment: 'pill', followup: 'clock', adherence: 'xcircle' };
export function notifText(n) {
  const a = n.a;
  switch (n.kind) {
    case 'glucose': return { title: alertTitle(a), sub: deletedNote(a) };
    case 'sos': return { title: t('n.sos'), sub: [a.note, t(a.seen ? 'n.sos.seen' : a.notified ? 'n.sos.notified' : 'n.sos.alone')].filter(Boolean).join(' · ') };
    case 'request': return { title: t('n.request.' + a.kind), sub: a.note };
    case 'message': return { title: t('n.message'), sub: a.text };
    case 'treatment': return { title: t('n.treatment'), sub: a.ch.map(c => c.act === 'change' && c.prev ? `${iso(c.drug)} ${medDose(c.prev)} → ${medDose(c)}` : `${t('medact.' + c.act)}: ${iso(c.drug)} ${medDose(c)}`).join(' · ') + (SYNC_READY ? '' : ' · ' + t('sync.pending_short')) };
    case 'followup': return { title: t(a.over ? 'n.fu_over' : 'n.fu_due'), sub: ldate(DF.FOLLOW_UP, a.at) };
    case 'adherence': return { title: t('n.adherence', { n: a.n }), sub: '' };
    default: return { title: n.kind, sub: '' };
  }
}
// Where the action of a notification leads
export function notifLink(n, back = 0) {
  switch (n.kind) {
    case 'glucose': return `patient.html?id=${n.pid}&alert=${encodeURIComponent(n.id)}${back ? '&p=' + back : ''}#t-glu`;
    case 'request': return `consultation.html?id=${n.pid}`;
    case 'message': return `chat.html?p=${n.pid}`;
    case 'sos': return `chat.html?p=${n.pid}`;   // write to the patient; the patient's name in the row opens the file
    case 'treatment': return `patient.html?id=${n.pid}#t-med`;
    case 'followup': return `consultation.html?id=${n.pid}`;
    default: return `patient.html?id=${n.pid}#t-med`;
  }
}

// Notifications page row. A row is one card: its title is the row's only link to the notification (a "stretched link": its ::after covers the
// row, see .nrow in style.css), so a click anywhere on the card opens it, and Ctrl/Cmd/middle-click and Enter work.
// The link only navigates; nothing is marked reviewed by opening. The patient's name and the "Mark reviewed" button
// sit above the link and keep their own action; "Mark reviewed" is the row's only visible control. A small chevron at
// the end of the row (like the patient cards' .pc-go) hints that the card opens. Only SOS rows keep the faint tint.
export function notifRow(n, pt = '', back = 0) {
  const x = notifText(n), lnk = notifLink(n, back);
  const handled = n.ack && n.auto && n.ack === n.auto;
  return `<div class="row nrow ${n.sev === 'crit' ? 'crit' : n.sev === 'warn' ? 'ctrl' : 'info'}${n.kind === 'sos' ? ' sos' : ''}" data-t="${n.kind}" data-s="${h(lower(x.title + ' ' + x.sub + ' ' + pt))}">
    <div class="who"><div class="ico">${ic(NICON[n.kind])}</div><div><b><a class="nopen" href="${h(lnk)}">${h(x.title)}</a></b><small><a class="npat" href="patient.html?id=${n.pid}" dir="auto">${h(pt)}</a>${x.sub ? ` · ${auto(x.sub)}` : ''}</small></div></div>
    <div class="val"><span>${h(ldate(DF.DATE_TIME, n.at))}</span></div>
    <div class="stat"><span class="pill">${tt('nk.' + n.kind)}</span>${n.sev === 'crit' ? `<span class="rng">${tt('n.urgent')}</span>` : ''}</div>
    <div class="act">${n.ack ? `<small>${handled ? tt('n.handled', { d: ldate(DF.DATE_TIME, n.ack) }) : tt('al.reviewed', { d: ldate(DF.DATE_TIME, n.ack) })}</small>`
      : n.kind === 'glucose' ? ''
      : `<button class="btn sm" data-ack="${h(n.id)}" data-pid="${n.pid}">${tt('n.mark')}</button>`}</div>
    <span class="nchev" aria-hidden="true">${tt('common.chev')}</span>
  </div>`;
}

// Demo data marker (every page, the login page included, while the demo data is in use): neutral, no accent and no
// status color, so it never reads as a status or as something to press
export const demoTag = () => `<span class="demo-tag" title="${tt('demo.badge_hint')}">${tt('demo.badge')}</span>`;

// Doctor's photo, or initials without "Dr."
export function docAvatar(d, cls = 'avatar') {
  const p = docPhoto(d);
  return p ? `<img class="${cls} pic" src="${h(p)}" alt="${h(d.name)}">` : `<span class="${cls}">${h(initials(String(d.name).replace(/^Dr\.?\s*/i, '')))}</span>`;
}

// ===== Daily average chart (kept for the status history and reports) =====
// Daily averages; days without readings are shaded "No data" and break the line (nothing is drawn between them)
export function avgChart(series, label) {
  const n = series.length, step = n > 1 ? 600 / (n - 1) : 0, pts = [], segs = [];
  let o = `<svg class="chart" viewBox="0 0 700 200" role="img" aria-label="${h(label)}"><rect x="0" y="${170 - (180 - 60) / 200 * 140}" width="700" height="${(180 - 70) / 200 * 140}" class="band"/>`;
  let cur = [];
  series.forEach(([day, v], i) => {
    const x = Math.round((50 + i * step) * 10) / 10;
    if (n <= 7 || i % 5 === 0) o += `<text x="${x}" y="195" text-anchor="middle" class="ax">${h(ldate(n > 7 ? DF.SHORT : DF.WEEKDAY, day))}</text>`;
    if (v === null) {
      if (cur.length) segs.push(cur); cur = [];
      const w = Math.max(8, step || 40);
      o += `<rect x="${Math.round((x - w / 2) * 10) / 10}" y="30" width="${Math.round(w * 10) / 10}" height="140" class="nodata"><title>${h(ldate(DF.SHORT, day) + ' · ' + t('chart.no_data_day'))}</title></rect>`;
      return;
    }
    const q = [x, Math.round((170 - (Math.max(60, Math.min(260, v)) - 60) / 200 * 140) * 10) / 10, v, day];
    pts.push(q); cur.push(q);
  });
  if (cur.length) segs.push(cur);
  if (pts.length) {
    o += segs.filter(sg => sg.length > 1).map(sg => `<polyline class="line" points="${sg.map(q => q[0] + ',' + q[1]).join(' ')}"/>`).join('');
    // Values on the first, last, highest and lowest points only; every point has a tooltip
    const lab = new Set([pts[0], pts.at(-1), pts.reduce((a, q) => (q[2] > a[2] ? q : a)), pts.reduce((a, q) => (q[2] < a[2] ? q : a))]);
    for (const q of pts) o += `<circle cx="${q[0]}" cy="${q[1]}" r="5" class="dot"><title>${h(ldate(DF.SHORT, q[3]) + ' · ' + q[2] + ' mg/dL')}</title></circle>${lab.has(q) || n <= 7 ? `<text x="${q[0]}" y="${q[1] - 12}" text-anchor="middle">${q[2]}</text>` : ''}`;
  } else o += `<text x="350" y="60" text-anchor="middle" class="ax">${tt('empty.readings')}</text>`;
  return o + '</svg>';
}

export function readingRow(r, tg) {
  const s = GSRC[r.src];
  return `<div class="row ${r.st}" data-s="${h(lower(s[1] + ' ' + (r.type ?? '') + ' ' + r.v + ' ' + readingLabel(r.st)))}"><div class="who"><div class="ico">${s[0]}</div><div><b>${h(s[1])}</b><small>${h(r.type ?? '')}</small></div></div><div class="val"><bdi class="qty"><b>${h(r.v)}</b> <span>${tt('unit.mgdl')}</span></bdi><div class="when">${h(ldate(DF.DATE_TIME, r.at))}</div></div><div class="stat"><span class="pill">${h(readingLabel(r.st))}</span><span class="rng">(${ltr(stRange(r.st, tg, r.v))})</span></div><span></span></div>`;
}

// ===== Glucose through one day =====
export function selectedDay(p) { return parseYmd(new URLSearchParams(location.search).get('day')) ?? p.focus_day ?? today(); }
export function dayTimeline(p, url) {
  const tg = targets(p), day = selectedDay(p), end = addDays(day, 1);
  const rs = p.readings.filter(r => r.at >= day && r.at < end).reverse();
  let o = `<div class="seg daysel" role="group" aria-label="${tt('tl.days')}">`;
  for (let i = 6; i >= 0; i--) {
    const d = addDays(today(), -i), on = d === day;
    o += `<a href="${h(url(ymd(d)))}" class="${on ? 'on' : ''}"${on ? ' aria-current="true"' : ''}>${h({ 0: t('day.today'), 1: t('day.yesterday') }[i] ?? ldate(DF.SHORT, d))}</a>`;
  }
  o += '</div>';
  if (!rs.length) return o + `<p class="empty">${tt('tl.none')}</p>`;
  const counts = {}; for (const r of rs) counts[r.st] = (counts[r.st] ?? 0) + 1;
  o += '<div class="tlsum">' + Object.entries(counts).map(([st, n]) => `<span class="pill b-${st}">${h(readingLabel(st))} · ${n}</span>`).join('') + '</div>';
  const L = 50, R = 704, T = 14, B = 204, V0 = 40, V1 = 320;
  const X = ts => Math.round((L + (ts - day) / (end - day) * (R - L)) * 10) / 10;
  const Y = v => Math.round((B - (Math.max(V0, Math.min(V1, v)) - V0) / (V1 - V0) * (B - T)) * 10) / 10;
  o += `<svg class="chart gchart tl" viewBox="0 0 720 232" role="img" aria-label="${tt('tl.title')}"><rect x="${L}" y="${Y(tg.high)}" width="${R - L}" height="${Y(tg.low) - Y(tg.high)}" class="band"/>`;
  o += targetLines(tg, L, R, Y) + `<line x1="${L}" x2="${R}" y1="${B}" y2="${B}" class="grid"/>`;
  for (let hr = 0; hr < 24; hr += 3) { const ts = addHours(day, hr);
    o += `<line x1="${X(ts)}" x2="${X(ts)}" y1="${B}" y2="${B + 4}" class="grid"/><text x="${X(ts)}" y="${B + 18}" text-anchor="middle" class="ax">${h(ldate(DF.HOUR, ts))}</text>`; }
  o += `<polyline class="tline" points="${rs.map(r => X(r.at) + ',' + Y(r.v)).join(' ')}"/>`;
  for (const r of rs) {
    const x = X(r.at), y = Y(r.v), tip = `<title>${h(`${r.v} mg/dL · ${ldate(DF.TIME, r.at)} · ${GSRC[r.src][1]} · ${readingLabel(r.st)}`)}</title>`;
    o += r.src === 'cgm' ? `<circle cx="${x}" cy="${y}" r="5" class="p-${r.st}">${tip}</circle>` : `<rect x="${x - 5}" y="${y - 5}" width="10" height="10" class="p-${r.st}">${tip}</rect>`;
    if (rs.length <= 16) o += `<text x="${x}" y="${y - 10}" text-anchor="middle" class="mm">${h(r.v)}</text>`;
  }
  o += `</svg><small class="note"><span class="lg dotk"></span> ${tt('src.cgm')} &nbsp; <span class="lg sqk"></span> ${tt('glu.manual')}</small>`;
  return o + `<details class="dtable"><summary>${tt('tl.list', { n: rs.length })}${chev()}</summary><section class="list tllist">${rs.map(r => readingRow(r, tg)).join('')}</section></details>`;
}
export { targetLines };

// ===== Reminders =====
export function remWhen(ts) {
  const d = Math.round((startOfDay(ts) - today()) / DAY);
  const day = { [-1]: 'day.yesterday', 0: 'day.today', 1: 'day.tomorrow' }[d];
  return (day ? t(day) : ldate(DF.DATE, ts)) + ' · ' + ldate(DF.TIME, ts);
}
// One reminder row; the title is a button that opens the reminder details (reminders.js)
// Where a reminder comes from, from its own data (data/api.js derivedReminders builds the automatic ones by fixed rules,
// no model): medication reminders from the active prescription and the dose log (src 'prescription'), the follow-up
// visit from the consultation that planned it (type 'visit'); src 'doctor' otherwise = added by the doctor with the
// form; 'patient' = set in the Patient App; 'system' = the follow-up protocol. [kind, icon, label]
export function remOrigin(r) {
  if (r.src === 'prescription') return ['auto', 'pill', t('rorig.rx')];
  if (r.type === 'visit') return ['auto', 'steth', t('rorig.cons')];
  if (r.src === 'doctor') return ['you', 'user', t('rorig.you')];
  if (r.src === 'patient') return ['patient', 'users', t('rorig.patient')];
  if (r.src === 'system') return ['auto', 'calendar', t('rorig.system')];
  return null;
}
const originChip = r => { const o = remOrigin(r); return o ? `<span class="rorig o-${o[0]}">${ic(o[1])}<span>${h(o[2])}</span></span>` : ''; };
// act: extra controls of the row (Delete for the doctor's own reminders); the origin chip is always the last column
export function remRow(r, pt = '', act = '') {
  const ty = RTYPE[r.type] ?? RTYPE.custom;
  const meta = (pt !== '' ? `<a href="patient.html?id=${r.pid}">${h(pt)}</a> · ` : '') + h(ty[1] + ' · ' + RREP[r.rep]);
  return `<div class="row rrow ${RCL[r.st]}" data-rem="${h(r.id)}" data-t="${r.st}" data-s="${h(lower(r.title + ' ' + pt + ' ' + ty[1] + ' ' + RST[r.st]))}"><div class="who"><div class="ico">${ty[0]}</div><div><b><button type="button" class="rtitle" aria-haspopup="dialog">${auto(r.title)}</button></b><small>${meta}</small></div></div><div class="val"><span>${h(remWhen(r.at))}</span></div><div class="stat"><span class="pill">${h(RST[r.st])}</span></div><div class="act">${act}${originChip(r)}</div></div>`;
}

// Range presets and custom dates shared by Home, Monitoring, Nutrition and Statistics (?r=7d|14d|30d or ?from=&to=)
export const RANGES = { '24h': 1, '7d': 7, '14d': 14, '30d': 30 };
const KEYS = ['7d', '14d', '30d'];
export function readRange(q, def = '14d', keys = KEYS) {
  const f = parseYmd(q.get('from')), tt0 = parseYmd(q.get('to'));
  if (f !== null && tt0 !== null && tt0 >= f) return { key: 'custom', from: f, to: Math.min(addDays(tt0, 1), now()), fromS: q.get('from'), toS: q.get('to') };
  const key = keys.includes(q.get('r')) ? q.get('r') : def, to = now();
  return { key, from: to - RANGES[key] * DAY, to, fromS: ymd(to - RANGES[key] * DAY), toS: ymd(to) };
}
// Preset buttons + from/to dates. link(o) builds the URL with the given query changes.
// keys = [] shows the From / To dates only. The end date is inclusive (readRange counts the whole day)
export function rangeControls(rg, link, keys = KEYS) {
  return `${keys.length ? `<div class="seg" role="group" aria-label="${tt('glu.range')}">${keys.map(k =>
    `<a href="${h(link({ r: k, from: null, to: null }))}" class="${rg.key === k ? 'on' : ''}"${rg.key === k ? ' aria-current="true"' : ''}>${tt('glu.r.' + k)}</a>`).join('')}</div>` : ''}
    <form class="dates" data-range novalidate>
      <label><span>${tt('range.from')}</span><input type="date" name="from" value="${h(rg.fromS)}" max="${h(rg.toS)}" required></label>
      <label><span>${tt('range.to')}</span><input type="date" name="to" value="${h(rg.toS)}" min="${h(rg.fromS)}" max="${ymd(now())}" required></label>
      <button class="btn sm" type="submit">${tt('range.apply')}</button>
      <small class="derr" role="alert" hidden>${tt('range.invalid')}</small></form>`;
}
// root: wire only the forms inside this element (a page with two independent ranges, e.g. the patient file)
export function wireRange(link, root = document) {
  root.querySelectorAll('form[data-range]').forEach(f => {
    const { from, to } = f.elements, err = f.querySelector('.derr');
    const mark = bad => { f.classList.toggle('bad', bad); [from, to].forEach(i => i.setAttribute('aria-invalid', bad)); if (err) err.hidden = !bad; };
    // each date limits the other in the picker, so From can't be set after To
    const sync = () => { to.min = from.value; if (to.value) from.max = to.value; mark(false); };
    from.oninput = sync; to.oninput = sync;
    f.onsubmit = e => {
      e.preventDefault();
      const a = from.value, b = to.value;
      if (!a || !b || b < a) { mark(true); return; }
      location.href = link({ r: null, from: a, to: b });
    };
  });
}

export const empty = (key, a) => `<p class="empty">${tt(key, a)}</p>`;
export { dash, now };
