// Doctor profile: a compact header (photo, name, specialization, email), then four tabs.
//  - Profile: one vertical form (full name, email, specialization, hospital / clinic, phone, location). The fields are
//    read-only until Edit profile; typing changes nothing saved; Save changes validates and saves, Cancel puts the saved
//    values back. Leaving the page with unsaved edits asks first.
//    Where it is stored (data/api.js saveDoctor): with the backend, the name and the details go to PUT /doctor (the
//    doctor's own users document in Firestore: fullName + doctorProfile); the email is the Firebase Authentication
//    sign-in email, changed only in Security. Demo data: this browser.
//  - Security: change password, and change the sign-in email (both confirm the current password with Firebase
//    Authentication, data/auth.js). Log out stays in the sidebar.
//  - Notifications and Preferences: as before (kept in this browser; display settings only).
import { mount } from '../ui/layout.js';
import { t, tt, LANG, setLang } from '../core/i18n.js';
import { $, $$, h, ic } from '../core/dom.js';
import { setFlash, takeFlash } from '../core/storage.js';
import { setTheme } from '../core/theme.js';
import { loadDoctor, getDoctor, saveDoctor, docPhoto, API_MODE } from '../data/api.js';
import { changePassword, requestEmailChange } from '../data/auth.js';
import { go } from '../ui/nav.js';
import { docAvatar } from '../ui/components.js';
import { listen, guardLeave } from '../ui/scope.js';

// Only the doctor is needed here (not the patients' data), so the page shows as soon as GET /doctor answers
let d = await loadDoctor();
const flash = takeFlash();
// The form's fields, top to bottom. name: editable only with the backend (it is the account's name); email: never here
const FIELDS = [['name', 'text', 'name'], ['email', 'email', 'email'], ['spec', 'text', 'organization-title'], ['hosp', 'text', 'organization'],
  ['phone', 'tel', 'tel'], ['loc', 'text', 'address-level2']];
const EDITABLE = API_MODE ? ['name', 'spec', 'hosp', 'phone', 'loc'] : ['spec', 'hosp', 'phone', 'loc'];
const TABS = { 't-info': 'prof.tab.info', 't-sec': 'prof.tab.sec', 't-not': 'prof.tab.not', 't-pref': 'prof.tab.pref' };
const done = (key, tab) => { setFlash(key); go('profile.html#' + tab); };
const req = `<abbr class="req" title="${tt('cf3.required')}">*</abbr>`;
const NA = !API_MODE ? `<p class="state-line">${ic('info')}<span>${tt('prof2.demo_na')}</span></p>` : '';

const header = () => `<div class="pinfo">
      <h2><span dir="auto">${h(d.name || t('prof.not_set'))}</span></h2>
      <p dir="auto">${d.spec !== '' ? h(d.spec) : tt('prof.spec_unset')}</p>
      <div class="pmeta">${[['mail', d.email], ['building', d.hosp], ['pin', d.loc]].filter(([, v]) => v).map(([i, v]) => `<span>${ic(i)}<bdi>${h(v)}</bdi></span>`).join('')}</div>
      ${docPhoto(d) ? `<div class="nophoto"><button type="button" class="btn text sm del" id="nophoto">${tt('prof.remove_photo')}</button></div>` : ''}
      <p class="warn" id="perr" hidden></p>
    </div>`;

await mount({ page: 'profile', title: t('nav.profile'), heading: t('nav.profile'), sub: '' }, `
  <section class="pro">
    <form class="pav" onsubmit="return false">
      ${docAvatar(d, 'avatar xl')}
      <label class="cam" title="${tt('prof.change_photo')}">${ic('camera')}<input type="file" id="photo" accept="image/jpeg,image/png,image/webp" aria-label="${tt('prof.change_photo')}"></label>
    </form>
    <div id="phead">${header()}</div>
  </section>

  ${flash ? `<p class="okmsg" role="status">${tt(flash)}</p>` : ''}
  <div class="tabs pills">
    ${Object.entries(TABS).map(([k, v]) => `<button data-tab="${k}" class="${k === 't-info' ? 'on' : ''}">${tt(v)}</button>`).join('')}
  </div>

  <section class="tab" id="t-info">
    <section class="psec" aria-labelledby="pi-h">
      <div class="psec-h"><div><h2 id="pi-h">${tt('prof2.info')}</h2><p class="hint">${tt(API_MODE ? 'prof2.info_note' : 'prof2.info_note_demo')}</p></div>
        <button type="button" class="btn outline" id="edit">${ic('pencil')}<span>${tt('prof.edit_btn')}</span></button></div>
      <form class="vform" id="pinfo" novalidate>
        <p class="okmsg" id="iok" role="status" hidden></p>
        <p class="warn" id="ierr" role="alert" hidden></p>
        ${FIELDS.map(([k, type, ac]) => `<label class="vf"><span>${tt('prof.f.' + k)}${k === 'name' && API_MODE ? ` ${req}` : ''}</span>
          <input type="${type}" name="${k}" value="${h(d[k] ?? '')}" dir="auto" autocomplete="${ac}" placeholder="${tt('prof.not_set')}" readonly
            maxlength="${k === 'phone' ? 30 : 120}"${EDITABLE.includes(k) ? ' data-edit' : ' aria-readonly="true"'}${k === 'name' && API_MODE ? ' required minlength="2"' : ''}>
          ${k === 'email' ? `<small class="hint">${tt(API_MODE ? 'prof2.email_note' : 'prof2.email_note_demo')}</small>` : ''}
          ${k === 'name' && !API_MODE ? `<small class="hint">${tt('prof2.name_demo')}</small>` : ''}</label>`).join('')}
        <div class="vact" hidden><button type="button" class="btn text" id="cancel">${tt('prof.cancel')}</button><button type="submit" class="btn" id="save">${tt('prof.save')}</button></div>
      </form>
    </section>
  </section>

  <section class="tab" id="t-sec" hidden>
    <section class="psec" aria-labelledby="pw-h">
      <div class="psec-h"><div><h2 id="pw-h">${tt('prof.pw.btn')}</h2><p class="hint">${tt('prof.pw.hint')}</p></div></div>
      ${NA}
      <form class="vform editing" id="pw" novalidate>
        <p class="okmsg" id="pwok" role="status" hidden></p>
        <p class="warn" id="pwerr" role="alert" hidden></p>
        <input type="text" name="username" autocomplete="username" value="${h(d.email)}" hidden>${/* for password managers */ ''}
        <label class="vf"><span>${tt('prof.pw.cur')}</span><input type="password" name="cur" required autocomplete="current-password"${API_MODE ? '' : ' disabled'}></label>
        <label class="vf"><span>${tt('prof.pw.new')}</span><input type="password" name="new" required minlength="8" autocomplete="new-password"${API_MODE ? '' : ' disabled'}></label>
        <label class="vf"><span>${tt('prof.pw.conf')}</span><input type="password" name="conf" required minlength="8" autocomplete="new-password"${API_MODE ? '' : ' disabled'}></label>
        <div class="vact"><button type="submit" class="btn"${API_MODE ? '' : ' disabled'}>${tt('prof.pw.btn')}</button></div>
      </form>
    </section>
    <section class="psec" aria-labelledby="em-h">
      <div class="psec-h"><div><h2 id="em-h">${tt('prof2.email_h')}</h2><p class="hint">${tt('prof2.email_how')}</p></div></div>
      ${NA}
      <form class="vform editing" id="em" novalidate>
        <p class="okmsg" id="emok" role="status" hidden></p>
        <p class="warn" id="emerr" role="alert" hidden></p>
        <label class="vf"><span>${tt('prof2.email_cur')}</span><input type="email" value="${h(d.email)}" readonly aria-readonly="true" dir="ltr"></label>
        <label class="vf"><span>${tt('prof2.email_new')}</span><input type="email" name="email" required autocomplete="email" dir="ltr"${API_MODE ? '' : ' disabled'}></label>
        <label class="vf"><span>${tt('prof.pw.cur')}</span><input type="password" name="cur" required autocomplete="current-password"${API_MODE ? '' : ' disabled'}></label>
        <div class="vact"><button type="submit" class="btn"${API_MODE ? '' : ' disabled'}>${tt('prof2.email_btn')}</button></div>
      </form>
    </section>
  </section>

  <section class="tab" id="t-not" hidden>
    <form class="pform editing one" id="notif">
      ${['crit', 'msg', 'req', 'fu', 'rem', 'email'].map(k => `<label class="sw"><span><b>${tt('prof.n.' + k)}</b><small>${tt('prof.n.' + k + '_d')}</small></span><input type="checkbox" name="${k}"${d.notif?.[k] ? ' checked' : ''}><i></i></label>`).join('')}
      <div class="pact"><button type="submit" class="btn">${tt('prof.n.save')}</button></div>
    </form>
  </section>

  <section class="tab" id="t-pref" hidden>
    <form class="pform editing" onsubmit="return false">
      <div class="pref"><span id="lbl-lang">${tt('prof.lang')}</span>
        <!-- Choosing a language saves it and reloads the page in that language -->
        <div class="seg" role="group" aria-labelledby="lbl-lang">
          ${Object.entries({ en: 'English', ar: 'العربية' }).map(([l, name]) => `<a href="profile.html#t-pref" data-lang="${l}" lang="${l}" class="${LANG === l ? 'on' : ''}"${LANG === l ? ' aria-current="true"' : ''}>${name}</a>`).join('')}
        </div></div>
      <div class="pref"><span id="lbl-theme">${tt('prof.theme')}</span>
        <div class="seg" role="group" aria-labelledby="lbl-theme" aria-describedby="theme-hint" id="themeSeg">${['system', 'light', 'dark'].map(v => `<button type="button" data-v="${v}">${tt('prof.' + v)}</button>`).join('')}</div>
        <small class="hint" id="theme-hint">${tt('prof.theme_hint')}</small></div>
      <!-- The glucose unit is saved as soon as it changes, like language and appearance -->
      <label>${tt('prof.unit')}<select id="unit">${['mg/dL', 'mmol/L'].map(u => `<option${d.unit === u ? ' selected' : ''}>${u}</option>`).join('')}</select></label>
    </form>
  </section>`);

const msg = (sel, key, vars) => { const el = $(sel); if (!key) { el.hidden = true; el.textContent = ''; return; } el.textContent = t(key, vars); el.hidden = false; };
const showErr = (sel, key) => msg(sel, key);

// Photo: JPG, PNG or WEBP up to 2 MB; the type is checked by decoding the image, not by the file name (this browser)
$('#photo').onchange = e => {
  const f = e.target.files[0];
  if (!f) return showErr('#perr', 'prof.msg.photo_choose');
  if (f.size > 2 * 1024 * 1024) return showErr('#perr', 'prof.msg.photo_size');
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(f.type)) return showErr('#perr', 'prof.msg.photo_type');
  const reader = new FileReader();
  reader.onerror = () => showErr('#perr', 'prof.msg.photo_upload');
  reader.onload = () => {
    const img = new Image();
    img.onerror = () => showErr('#perr', 'prof.msg.photo_type');
    img.onload = async () => {
      await saveDoctor({ photo: reader.result });
      // Browser storage can be full: then the photo isn't kept
      if (getDoctor().photo !== reader.result) return showErr('#perr', 'prof.msg.photo_save');
      done('prof.msg.photo_ok', 't-info');
    };
    img.src = reader.result;
  };
  reader.readAsDataURL(f);
};
const wireNoPhoto = () => { const np = $('#nophoto'); if (np) np.onclick = async () => { await saveDoctor({ photo: null }); done('prof.msg.photo_removed', 't-info'); }; };
wireNoPhoto();

// ===== Profile information: explicit Edit → Save / Cancel =====
const pinfo = $('#pinfo'), editBtn = $('#edit'), act = pinfo.querySelector('.vact');
const inputs = () => EDITABLE.map(k => pinfo.elements.namedItem(k));
const savedValues = () => Object.fromEntries(EDITABLE.map(k => [k, String(d[k] ?? '')]));
const current = () => Object.fromEntries(EDITABLE.map(k => [k, String(pinfo.elements.namedItem(k).value).trim()]));
const dirty = () => pinfo.classList.contains('editing') && Object.entries(current()).some(([k, v]) => v !== String(d[k] ?? '').trim());
const setEditing = on => {
  pinfo.classList.toggle('editing', on); act.hidden = !on; editBtn.hidden = on;
  inputs().forEach(i => { i.readOnly = !on; i.removeAttribute('aria-invalid'); });
  if (on) inputs()[0].focus();
};
const restore = () => { const v = savedValues(); inputs().forEach(i => { i.value = v[i.name]; }); };
editBtn.onclick = () => { msg('#iok'); msg('#ierr'); setEditing(true); };
$('#cancel').onclick = () => { restore(); msg('#ierr'); setEditing(false); };
// Validation (the same limits as the backend): name 2–120 characters; phone digits, spaces and + ( ) -; others ≤ 120
const PHONE_RE = /^[0-9+()\-\s]*$/;
function invalid(v) {
  if (API_MODE && v.name.length < 2) return ['name', 'prof2.err.name'];
  if (v.phone && (!PHONE_RE.test(v.phone) || v.phone.length > 30)) return ['phone', 'prof2.err.phone'];
  for (const k of ['name', 'spec', 'hosp', 'loc']) if (v[k] !== undefined && v[k].length > 120) return [k, 'prof2.err.long'];
  return null;
}
pinfo.onsubmit = async e => {
  e.preventDefault();
  if (!pinfo.classList.contains('editing')) return;
  msg('#iok'); msg('#ierr');
  const v = current(), bad = invalid(v);
  if (bad) { const f = pinfo.elements.namedItem(bad[0]); f.setAttribute('aria-invalid', 'true'); f.focus(); return msg('#ierr', bad[1]); }
  const save = $('#save'); save.disabled = true;
  try {
    await saveDoctor(v);
  } catch (err) {
    save.disabled = false;
    return msg('#ierr', 'prof2.err.save');   // nothing was changed: the form keeps the doctor's edits
  }
  save.disabled = false;
  d = getDoctor();
  restore(); setEditing(false);
  $('#phead').innerHTML = header(); wireNoPhoto();
  const u = $('#top-user b'); if (u) u.textContent = d.name;
  msg('#iok', 'prof.msg.updated');
};
// Unsaved edits are not lost silently: the browser asks before leaving the page
listen(globalThis, 'beforeunload', e => { if (dirty()) { e.preventDefault(); e.returnValue = ''; } });
// ... and moving to another dashboard page asks too
guardLeave(() => !dirty() || confirm(t('prof2.leave_q')));

// ===== Security: password and sign-in email (Firebase Authentication) =====
const AUTH_MSG = { INVALID_LOGIN_CREDENTIALS: 'prof.msg.pw_cur', WEAK_PASSWORD: 'prof.msg.pw_rule', TOO_MANY_ATTEMPTS_TRY_LATER: 'prof2.err.many',
  SESSION: 'prof2.err.session', NETWORK: 'prof2.err.network', EMAIL_EXISTS: 'prof2.err.email_used', INVALID_EMAIL: 'prof.msg.email',
  SAME_EMAIL: 'prof2.err.email_same', USER_DISABLED: 'prof2.err.session' };
const authMsg = e => AUTH_MSG[e?.code] ?? 'prof2.err.auth';
$('#pw').onsubmit = async e => {
  e.preventDefault();
  if (!API_MODE) return;
  const form = e.target, f = new FormData(form), cur = String(f.get('cur') ?? ''), nw = String(f.get('new') ?? '');
  msg('#pwok'); msg('#pwerr');
  if (!cur) return msg('#pwerr', 'prof2.err.cur');
  if (nw.length < 8 || !/[A-Z]/.test(nw) || !/\d/.test(nw)) return msg('#pwerr', 'prof.msg.pw_rule');
  if (nw !== f.get('conf')) return msg('#pwerr', 'prof.msg.pw_match');
  if (nw === cur) return msg('#pwerr', 'prof2.err.pw_same');
  const btn = form.querySelector('button[type=submit]'); btn.disabled = true;
  try { await changePassword(cur, nw); form.reset(); msg('#pwok', 'prof.msg.pw_ok'); }
  catch (err) { msg('#pwerr', authMsg(err)); }
  finally { btn.disabled = false; }
};
$('#em').onsubmit = async e => {
  e.preventDefault();
  if (!API_MODE) return;
  const form = e.target, f = new FormData(form), email = String(f.get('email') ?? '').trim(), cur = String(f.get('cur') ?? '');
  msg('#emok'); msg('#emerr');
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return msg('#emerr', 'prof.msg.email');
  if (!cur) return msg('#emerr', 'prof2.err.cur');
  const btn = form.querySelector('button[type=submit]'); btn.disabled = true;
  try { await requestEmailChange(cur, email); form.reset(); msg('#emok', 'prof2.email_sent', { e: email }); }
  catch (err) { msg('#emerr', authMsg(err)); }
  finally { btn.disabled = false; }
};

$('#notif').onsubmit = async e => {
  e.preventDefault();
  const f = new FormData(e.target);
  await saveDoctor({ notif: Object.fromEntries(['crit', 'msg', 'req', 'fu', 'rem', 'email'].map(k => [k, f.has(k) ? 1 : 0])) });
  done('prof.msg.notif_ok', 't-not');
};

// Language: saved and applied by reloading in the new language
// (a full reload: the language is chosen when the dashboard's scripts start)
$$('[data-lang]').forEach(a => a.onclick = e => { e.preventDefault(); setLang(a.dataset.lang); history.replaceState(null, '', 'profile.html#t-pref'); location.reload(); });
// Appearance changes at once and is saved automatically, without a Save button
const seg = $$('#themeSeg button');
const mark = () => seg.forEach(x => { const on = x.dataset.v === document.documentElement.dataset.themePref; x.classList.toggle('on', on); x.setAttribute('aria-pressed', on); });
seg.forEach(b => b.onclick = () => { setTheme(b.dataset.v); mark(); });
listen(globalThis, 'storage', mark);
mark();
$('#unit').onchange = async e => { await saveDoctor({ unit: e.target.value === 'mmol/L' ? 'mmol/L' : 'mg/dL' }); done('prof.msg.prefs_ok', 't-pref'); };
