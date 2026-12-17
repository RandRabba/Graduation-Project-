// Run: npm test (Node 18+, no packages needed).
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  SCENARIOS,
  isTestPatient,
  parseCustomValue,
  randomValue,
  readingData,
  readingId,
} from './values.js';

const RANGES = {
  normal: [70, 180],
  low: [54, 69],
  high: [181, 250],
  critical_low: [40, 53],
  critical_high: [251, 350],
};

test('there are exactly the five buttons of the plan', () => {
  assert.deepEqual(Object.keys(SCENARIOS), Object.keys(RANGES));
});

for (const [key, [min, max]] of Object.entries(RANGES)) {
  test(`${key} stays within ${min}-${max}, both ends included`, () => {
    assert.equal(randomValue(key, () => 0), min);
    assert.equal(randomValue(key, () => 0.999999), max);
    for (let i = 0; i < 500; i++) {
      const v = randomValue(key);
      assert.ok(Number.isInteger(v) && v >= min && v <= max, `${v}`);
    }
  });
}

test('an unknown scenario is refused', () => {
  assert.throws(() => randomValue('dexcom'));
});

test('an exact value is a whole number from 20 to 600', () => {
  for (const ok of ['20', '53', '54', '180', '181', ' 250 ', '600']) {
    assert.equal(parseCustomValue(ok), Number(ok));
  }
  for (const bad of ['', '19', '601', '-60', '70.5', '1e2', 'abc']) {
    assert.equal(parseCustomValue(bad), null, bad);
  }
});

test('disabled unless the account is a test patient', () => {
  assert.equal(isTestPatient({ role: 'patient', testAccount: true }), true);
  for (const profile of [
    undefined,
    {},
    { role: 'patient' },
    { role: 'patient', testAccount: false },
    { role: 'patient', testAccount: 'true' },
    { role: 'caregiver', testAccount: true },
    { role: 'doctor', testAccount: true },
  ]) {
    assert.equal(isTestPatient(profile), false, JSON.stringify(profile));
  }
});

test('a reading is stored with source simulator, never cgm or dexcom', () => {
  const at = new Date('2026-12-17T12:00:00.900Z');
  assert.deepEqual(readingData(45, at), { value: 45, at, source: 'simulator' });
  assert.equal(readingId(at), `simulator-${Date.parse('2026-12-17T12:00:00Z') / 1000}`);
});
