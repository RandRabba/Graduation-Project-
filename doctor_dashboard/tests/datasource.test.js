// Which data a tab uses (js/core/datasource.js) and the default of js/config.js. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { chooseDataSource, DEMO_KEY, LEGACY_KEY } from '../js/core/datasource.js';

const memory = () => { const m = new Map(); return { getItem: k => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k), m }; };

test('without a choice the backend is used and nothing is stored', () => {
  const storage = memory();
  assert.equal(chooseDataSource({ search: '', storage }), 'api');
  assert.equal(chooseDataSource({ search: '?id=3&lang=ar', storage }), 'api');
  assert.equal(chooseDataSource(), 'api');
  assert.equal(storage.m.size, 0);
});

test('?data=mock turns the demo data on and the tab remembers it', () => {
  const storage = memory();
  assert.equal(chooseDataSource({ search: '?data=mock', storage }), 'mock');
  assert.equal(storage.m.get(DEMO_KEY), 'mock');
  // another page of the same tab, without the parameter
  assert.equal(chooseDataSource({ search: '', storage }), 'mock');
  assert.equal(chooseDataSource({ search: '?id=3&lang=ar', storage }), 'mock');
});

test('?data=api clears a stored demo choice, and the backend is never stored', () => {
  const storage = memory();
  chooseDataSource({ search: '?data=mock', storage });
  assert.equal(chooseDataSource({ search: '?data=api', storage }), 'api');
  assert.equal(storage.m.has(DEMO_KEY), false);
  assert.equal(chooseDataSource({ search: '', storage }), 'api');
  assert.equal(storage.m.size, 0);
});

test('the old key is deleted on the first read and never honoured', () => {
  for (const old of ['mock', 'api']) {
    const storage = memory();
    storage.setItem(LEGACY_KEY, old);   // a tab from before the backend was the default
    assert.equal(chooseDataSource({ search: '', storage }), 'api');
    assert.equal(storage.m.has(LEGACY_KEY), false);
    assert.equal(storage.m.size, 0);
  }
  // also when the URL decides
  const storage = memory();
  storage.setItem(LEGACY_KEY, 'mock');
  assert.equal(chooseDataSource({ search: '?data=mock', storage }), 'mock');
  assert.deepEqual([...storage.m.keys()], [DEMO_KEY]);
});

test('other values are ignored, in the URL and in storage', () => {
  const storage = memory();
  assert.equal(chooseDataSource({ search: '?data=evil', storage }), 'api');
  assert.equal(storage.m.size, 0);
  storage.setItem(DEMO_KEY, 'something');
  assert.equal(chooseDataSource({ search: '', storage }), 'api');
  assert.equal(chooseDataSource({ search: '?data=MOCK', storage }), 'api');
});

test('works with other parameters and with blocked or missing storage', () => {
  assert.equal(chooseDataSource({ search: '?demo=all&data=mock', storage: memory() }), 'mock');
  const blocked = { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); }, removeItem() { throw new Error('blocked'); } };
  assert.equal(chooseDataSource({ search: '?data=mock', storage: blocked }), 'mock');
  assert.equal(chooseDataSource({ search: '', storage: blocked }), 'api');
  assert.equal(chooseDataSource({ search: '?data=mock', storage: null }), 'mock');
  assert.equal(chooseDataSource({ search: '', storage: null }), 'api');
});

test('the committed default of config.js is the backend, and it has no doctor name', async () => {
  // This process has no location and no sessionStorage, so CONFIG shows the default.
  const { CONFIG } = await import('../js/config.js');
  assert.equal(CONFIG.dataSource, 'api');
  assert.equal('doctorName' in CONFIG, false);
});
