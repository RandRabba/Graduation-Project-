// Which data this browser tab uses: 'mock' (local test data) or 'api' (the FastAPI backend).
//
// `?data=api` or `?data=mock` on any page URL picks one and the tab remembers it (sessionStorage), so js/config.js
// never has to be edited to try the backend, and there is nothing to forget to put back before a commit. Without
// either, `fallback` (js/config.js) decides. Closing the tab forgets the choice.
// Pure (no DOM, no globals) so it can be unit-tested.
export const DATA_SOURCES = ['mock', 'api'];
export const DATA_SOURCE_KEY = 'dms-data-source';

// search: location.search ('?data=api'); storage: sessionStorage or null; fallback: the default of config.js
export function chooseDataSource({ search = '', storage = null, fallback = 'mock' } = {}) {
  let asked = null;
  try { asked = new URLSearchParams(search ?? '').get('data'); } catch (e) { asked = null; }
  if (DATA_SOURCES.includes(asked)) {
    try { storage?.setItem(DATA_SOURCE_KEY, asked); } catch (e) { /* blocked storage: the URL still decides this page */ }
    return asked;
  }
  let kept = null;
  try { kept = storage?.getItem(DATA_SOURCE_KEY); } catch (e) { kept = null; }
  return DATA_SOURCES.includes(kept) ? kept : fallback;
}
