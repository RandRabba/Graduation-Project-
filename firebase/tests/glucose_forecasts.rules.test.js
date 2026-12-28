// Firestore rules tests for patients/{uid}/glucoseForecasts (Phase 5.5, decision R0): stored glucose forecasts are
// written ONLY by the backend (Admin SDK) and firestore.rules has no rule for them, so no app can read, create,
// update or delete them - not the owner, not a linked caregiver (even with glucose sharing on), not a doctor client,
// not another patient, not a signed-out user. The patient's history will be served by an authenticated API route.
// SYNTHETIC records only. Run like users_profile.rules.test.js (see firebase/README.md, "Testing the rules").

const { test, before, after, beforeEach } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const {
  initializeTestEnvironment,
  assertFails,
  assertSucceeds,
} = require('@firebase/rules-unit-testing');
const { doc, getDoc, setDoc, updateDoc, deleteDoc, collection, getDocs, addDoc } = require('firebase/firestore');

const RULES_FILE = process.env.RULES_FILE || path.join(__dirname, '..', 'firestore.rules');
const RECORD_ID = 'a1-' + '0'.repeat(64);
const FORECAST = `patients/p1/glucoseForecasts/${RECORD_ID}`;
let env;

const as = (uid, email) => env.authenticatedContext(uid, { email }).firestore();

// a SYNTHETIC ready record as the backend stores it (app/services/glucose_forecast/records.py)
const RECORD = {
  recordVersion: 1, patientUid: 'p1', method: 'a1', status: 'ready', predictionId: 'pred_' + 'a'.repeat(32),
  contractVersion: '1.0', methodId: 'a1_fasting_mean_last_7', methodVersion: '1.0.0', methodKind: 'statistical_rule',
  requestId: 'a1-synthetic-0001', correlationId: 'synthetic-correlation-0001',
  requestedAt: '2026-03-16T08:30:00Z', generatedAt: '2026-03-16T08:30:01Z', timeZone: 'UTC',
  dataUse: 'synthetic_test', syntheticBasis: true, clinicalUse: false, readingIds: ['manual-1'],
  inputFingerprint: 'f'.repeat(64), olderReadingsNotSent: 0, labelNote: 'SYNTHETIC DATA ONLY',
  valueMgDl: 102, unit: 'mg/dL', readingsUsed: 1, historyReadings: 1, latestReadingAt: '2026-03-16T06:30:00Z',
  latestReadingAgeHours: 2, spanOfReadingsUsedDays: 0, evaluationReference: { basis: 'synthetic_test_set' },
};

before(async () => {
  const [host, port] = (process.env.FIRESTORE_EMULATOR_HOST || '127.0.0.1:8080').split(':');
  env = await initializeTestEnvironment({
    projectId: 'demo-dms',
    firestore: { rules: fs.readFileSync(RULES_FILE, 'utf8'), host, port: Number(port) },
  });
});

after(async () => env.cleanup());

beforeEach(async () => {
  await env.clearFirestore();
  await env.withSecurityRulesDisabled(async (ctx) => {
    const db = ctx.firestore();
    await setDoc(doc(db, 'users/p1'), { role: 'patient', email: 'p1@example.com', timeZone: 'UTC' });
    await setDoc(doc(db, 'users/p2'), { role: 'patient', email: 'p2@example.com' });
    await setDoc(doc(db, 'users/care1'), { role: 'caregiver', email: 'care@example.com' });
    await setDoc(doc(db, 'links/care@example.com'), {
      patientUid: 'p1', caregiverEmail: 'care@example.com', status: 'active', shareGlucose: true,
    });
    await setDoc(doc(db, 'doctors/doc1/patients/p1'), { patientUid: 'p1', seq: 1 });
    await setDoc(doc(db, 'patients/p1/readings/manual-1'), {
      value: 101, at: new Date('2026-03-16T06:30:00Z'), source: 'manual', timing: 'fasting',
    });
    await setDoc(doc(db, FORECAST), RECORD);
  });
});

test('the owner cannot read their stored forecasts directly (an API route will serve them)', async () => {
  const db = as('p1', 'p1@example.com');
  await assertFails(getDoc(doc(db, FORECAST)));
  await assertFails(getDocs(collection(db, 'patients/p1/glucoseForecasts')));
});

test('the owner cannot create, overwrite, change or delete a forecast (no impersonating the backend)', async () => {
  const db = as('p1', 'p1@example.com');
  await assertFails(setDoc(doc(db, `patients/p1/glucoseForecasts/a1-${'1'.repeat(64)}`), RECORD));
  await assertFails(addDoc(collection(db, 'patients/p1/glucoseForecasts'), RECORD));
  await assertFails(setDoc(doc(db, FORECAST), { ...RECORD, valueMgDl: 300 }));
  await assertFails(updateDoc(doc(db, FORECAST), { valueMgDl: 300 }));
  await assertFails(updateDoc(doc(db, FORECAST), { invalidatedAt: new Date(), invalidationReason: 'x' }));
  await assertFails(deleteDoc(doc(db, FORECAST)));
});

test('a linked caregiver with glucose sharing on gets nothing (but still reads the readings as before)', async () => {
  const db = as('care1', 'care@example.com');
  await assertFails(getDoc(doc(db, FORECAST)));
  await assertFails(getDocs(collection(db, 'patients/p1/glucoseForecasts')));
  await assertFails(setDoc(doc(db, FORECAST), RECORD));
  await assertSucceeds(getDoc(doc(db, 'patients/p1/readings/manual-1')));          // existing rule unchanged
});

test('another patient, a doctor client and a signed-out user get nothing', async () => {
  for (const db of [as('p2', 'p2@example.com'), as('doc1', 'doctor@example.com'),
    env.unauthenticatedContext().firestore()]) {
    await assertFails(getDoc(doc(db, FORECAST)));
    await assertFails(getDocs(collection(db, 'patients/p1/glucoseForecasts')));
    await assertFails(setDoc(doc(db, FORECAST), RECORD));
    await assertFails(deleteDoc(doc(db, FORECAST)));
  }
});

test('nobody can write a forecast into their OWN path either', async () => {
  const db = as('p2', 'p2@example.com');
  await assertFails(setDoc(doc(db, `patients/p2/glucoseForecasts/${RECORD_ID}`), { ...RECORD, patientUid: 'p2' }));
});

test('existing owner permissions on readings are unchanged', async () => {
  const db = as('p1', 'p1@example.com');
  await assertSucceeds(getDoc(doc(db, 'patients/p1/readings/manual-1')));
  await assertSucceeds(setDoc(doc(db, 'patients/p1/readings/manual-2'), {
    value: 99, at: new Date('2026-03-17T06:30:00Z'), source: 'manual', timing: 'fasting',
  }));
});
