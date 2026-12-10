// Which data this browser tab uses: 'api' (the FastAPI backend, the default) or 'mock' (local demo data).
//
// The backend is the default: a page opened without anything special shows real data and asks the doctor to sign in.
// The demo data is only ever an explicit choice: `?data=mock` on any page URL turns it on and the tab remembers it
// (sessionStorage DEMO_KEY = 'mock'), `?data=api` turns it off again. Only 'mock' is ever stored; the backend needs
// no stored value. Closing the tab forgets the choice.
// Migration: the old key LEGACY_KEY ('dms-data-source', which could hold 'mock' from before the backend was the
// default) is deleted on the first read and never honoured, so an old tab returns to the backend on its next load.
// Pure (no DOM, no globals) so it can be unit-tested.
export const DATA_SOURCES = ['mock', 'api'];
export const DEMO_KEY = 'dms-demo';
export const LEGACY_KEY = 'dms-data-source';

// search: location.search ('?data=mock'); storage: sessionStorage or null
export function chooseDataSource({ search = '', storage = null } = {}) {
  try { storage?.removeItem(LEGACY_KEY); } catch (e) { /* blocked storage: nothing to clean */ }
  let asked = null;
  try { asked = new URLSearchParams(search ?? '').get('data'); } catch (e) { asked = null; }
  try {
    if (asked === 'mock') storage?.setItem(DEMO_KEY, 'mock');
    else if (asked === 'api') storage?.removeItem(DEMO_KEY);
  } catch (e) { /* blocked storage: the URL still decides this page */ }
  if (DATA_SOURCES.includes(asked)) return asked;
  let kept = null;
  try { kept = storage?.getItem(DEMO_KEY); } catch (e) { kept = null; }
  return kept === 'mock' ? 'mock' : 'api';
}
