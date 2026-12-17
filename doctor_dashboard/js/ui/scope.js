// The lifetime of one dashboard page. The dashboard keeps its shell and its loaded data when the doctor moves between
// pages (ui/layout.js navigate): only the content area changes. So a page must hand back what it started when the
// doctor leaves it: its timers and its listeners on window / document. A page registers them here and they are removed
// at the next navigation (leavePage). No DOM work at import time, so unit tests can load modules that use it.
let cleanups = [], guards = [], navigator = null;

// fn runs when the doctor leaves this page
export function onLeave(fn) { cleanups.push(fn); return fn; }
// setInterval for this page only
export function every(fn, ms) { const id = setInterval(fn, ms); onLeave(() => clearInterval(id)); return id; }
// addEventListener for this page only (window, document, a MediaQueryList…)
export function listen(target, type, fn, opts) {
  if (!target?.addEventListener) return;
  target.addEventListener(type, fn, opts);
  onLeave(() => target.removeEventListener(type, fn, opts));
}
// A check before leaving this page (e.g. unsaved edits): fn() answers true to leave, false to stay
export function guardLeave(fn) { guards.push(fn); onLeave(() => { guards = guards.filter(g => g !== fn); }); }
export const canLeave = () => guards.every(g => { try { return g() !== false; } catch { return true; } });
export function leavePage() { const c = cleanups; cleanups = []; guards = []; for (const f of c) { try { f(); } catch { /* already gone */ } } }

// Opening another dashboard page: through the shell (layout.js registers it) or, without it, a normal page load
export function setNavigator(fn) { navigator = fn; }
export function navigateTo(href, opts) {
  if (navigator) return navigator(href, opts);
  globalThis.location.href = new URL(href, globalThis.location.href).href;
}
