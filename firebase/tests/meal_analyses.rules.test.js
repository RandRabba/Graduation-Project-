// Firestore rules tests for patients/{uid}/mealAnalyses: written only by the backend (Admin SDK), so no app can
// write a meal or its time zone snapshot (time_zone, time_zone_source) directly, or read them.
// Run like users_profile.rules.test.js (see firebase/README.md, "Testing the rules").

const { test, before, after, beforeEach } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const {
  initializeTestEnvironment,
  assertFails,
} = require('@firebase/rules-unit-testing');
const { doc, getDoc, setDoc, updateDoc, deleteDoc, collection, getDocs } = require('firebase/firestore');

const RULES_FILE = process.env.RULES_FILE || path.join(__dirname, '..', 'firestore.rules');
const MEAL = 'patients/p1/mealAnalyses/req-0001-abcdef';
let env;

const as = (uid, email) => env.authenticatedContext(uid, { email }).firestore();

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
    await setDoc(doc(db, 'users/p1'), { role: 'patient', email: 'p1@example.com' });
    await setDoc(doc(db, 'users/care1'), { role: 'caregiver', email: 'care@example.com' });
    await setDoc(doc(db, 'links/care@example.com'), {
      patientUid: 'p1', caregiverEmail: 'care@example.com', status: 'active', shareGlucose: true,
    });
    // a SYNTHETIC confirmed record as the backend stores it
    await setDoc(doc(db, MEAL), {
      status: 'confirmed', patientUid: 'p1',
      confirmation: { meal_type: 'lunch', eaten_at: '2026-12-11T06:00:00Z', revision: 1,
        time_zone: 'Asia/Hebron', time_zone_source: 'device' },
    });
  });
});

test('the owner cannot write the snapshot or the meal directly', async () => {
  const db = as('p1', 'p1@example.com');
  await assertFails(updateDoc(doc(db, MEAL), { 'confirmation.time_zone': 'Europe/Rome' }));
  await assertFails(updateDoc(doc(db, MEAL), { 'confirmation.time_zone_source': 'profile' }));
  await assertFails(setDoc(doc(db, 'patients/p1/mealAnalyses/new-meal-0001'), {
    status: 'confirmed', patientUid: 'p1',
    confirmation: { time_zone: 'Europe/Rome', time_zone_source: 'device' },
  }));
  await assertFails(deleteDoc(doc(db, MEAL)));
});

test('the owner cannot read meal records directly either (the API serves them)', async () => {
  const db = as('p1', 'p1@example.com');
  await assertFails(getDoc(doc(db, MEAL)));
  await assertFails(getDocs(collection(db, 'patients/p1/mealAnalyses')));
});

test('another patient, a caregiver, a doctor client and a signed-out user get nothing', async () => {
  for (const db of [as('p2', 'p2@example.com'), as('care1', 'care@example.com'), as('doc1', 'doctor@example.com'),
    env.unauthenticatedContext().firestore()]) {
    await assertFails(getDoc(doc(db, MEAL)));
    await assertFails(updateDoc(doc(db, MEAL), { 'confirmation.time_zone': 'Europe/Rome' }));
  }
});
