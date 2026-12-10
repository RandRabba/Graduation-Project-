// Making failures visible after a page is drawn.
// saveThen: run an action that saves something; only on success continue (done), on failure call fail and stop.
// The error banner: any unhandled failure once the page is drawn (a rejected promise or an uncaught error in a
// button's handler) shows one plain, dismissible message at the top of the page instead of failing silently. Never the
// raw error text, a token or a URL. While the page is still loading, js/boot.js shows its own message in #boot.
import { tt } from '../core/i18n.js';

export async function saveThen(action, { done, fail }) {
  try { await action(); } catch (e) { fail(e); return false; }
  done();
  return true;
}

export const errorBannerHtml = () =>
  `<div class="errbar" role="alert"><span>${tt('err.not_saved')}</span><button type="button" class="errbar-x" aria-label="${tt('err.dismiss')}" title="${tt('err.dismiss')}">×</button></div>`;

// Shows the banner (once) under the page's top bar. Returns false while the page is still loading (#boot is there).
export function showErrorBanner(doc = globalThis.document) {
  if (!doc || doc.getElementById('boot')) return false;
  if (doc.querySelector('.errbar')) return true;
  const top = doc.querySelector('main > .top');
  if (!top) return false;
  top.insertAdjacentHTML('afterend', errorBannerHtml());
  return true;
}

let installed = false;
export function installErrorBanner(win = globalThis, doc = globalThis.document) {
  if (installed) return;
  installed = true;
  win.addEventListener('unhandledrejection', () => showErrorBanner(doc));
  win.addEventListener('error', () => showErrorBanner(doc));
  doc.addEventListener('click', e => { const x = e.target?.closest?.('.errbar-x'); if (x) x.closest('.errbar')?.remove(); });
}
