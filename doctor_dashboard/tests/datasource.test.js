// Which data a tab uses (js/core/datasource.js) and the default of js/config.js. Run: npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import { chooseDataSource, DATA_SOURCE_KEY } from '../js/core/datasource.js';

const memory = () => { const m = new Map(); return { getItem: k => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), m }; };

test('without a choice the fallback is used', () => {
  assert.equal(chooseDataSource({ search: '', storage: memory(), fallback: 'mock' }), 'mock');
  assert.equal(chooseDataSource({ fallback: 'api' }), 'api');
  assert.equal(chooseDataSource(), 'mock');
});

test('?data=api picks the backend and the tab remembers it', () => {
  const storage = memory();
  assert.equal(chooseDataSource({ search: '?data=api', storage }), 'api');
  assert.equal(storage.m.get(DATA_SOURCE_KEY), 'api');
  // another page of the same tab, without the parameter
  assert.equal(chooseDataSource({ search: '', storage }), 'api');
  assert.equal(chooseDataSource({ search: '?id=3&lang=ar', storage }), 'api');
});

test('?data=mock goes back to the test data', () => {
  const storage = memory();
  chooseDataSource({ search: '?data=api', storage });
  assert.equal(chooseDataSource({ search: '?data=mock', storage }), 'mock');
  assert.equal(chooseDataSource({ search: '', storage }), 'mock');
});

test('other values are ignored, in the URL and in storage', () => {
  const storage = memory();
  assert.equal(chooseDataSource({ search: '?data=evil', storage }), 'mock');
  assert.equal(storage.m.has(DATA_SOURCE_KEY), false);
  storage.setItem(DATA_SOURCE_KEY, 'something');
  assert.equal(chooseDataSource({ search: '', storage }), 'mock');
  assert.equal(chooseDataSource({ search: '?data=API', storage }), 'mock');
});

test('works with other parameters and with blocked or missing storage', () => {
  assert.equal(chooseDataSource({ search: '?demo=all&data=api', storage: memory() }), 'api');
  const blocked = { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); } };
  assert.equal(chooseDataSource({ search: '?data=api', storage: blocked }), 'api');
  assert.equal(chooseDataSource({ search: '', storage: blocked }), 'mock');
  assert.equal(chooseDataSource({ search: '?data=api', storage: null }), 'api');
});

test('the committed default of config.js is the test data, never the backend', async () => {
  // This process has no location and no sessionStorage, so CONFIG shows the default.
  // If this fails, js/config.js was committed with another default: put 'mock' back (or use ?data=api instead).
  const { CONFIG } = await import('../js/config.js');
  assert.equal(CONFIG.dataSource, 'mock');
});
