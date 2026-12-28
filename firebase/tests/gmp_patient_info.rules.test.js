// Firestore rules tests for GMP patient information (Phase 10B). These records are written ONLY by the System
// Backend (Admin SDK) with server-recorded provenance, and firestore.rules has no rule for them, so no app client can
// read, create, update or delete them - otherwise a client could forge "clinician_reviewed" allergies or "approved"
// nutrition targets:
//   patients/{uid}/gmpPatientInfo/{allergies|dietary_restrictions|sex}
//   patients/{uid}/gmpPatientInfoHistory/{id}
//   patients/{uid}/gmpMeasurements/{id}
//   patients/{uid}/gmpNutritionTargets/{id}
// Patients and doctors use them only through the authenticated API (backend/app/api/v1/patient_info.py).
// The existing client paths next to them (patients/{uid}/readings) keep their rules (checked below).
// SYNTHETIC records only. Run like users_profile.rules.test.js (see firebase/README.md, "Testing the rules").

const { test, before, after, beforeEach } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const { initializeTestEnvironment, assertFails, assertSucceeds } = require('@firebase/rules-unit-testing');
const { doc, getDoc, setDoc, updateDoc, deleteDoc, collection, getDocs } = require('firebase/firestore');

const RULES_FILE = process.env.RULES_FILE || path.join(__dirname, '..', 'firestore.rules');
let env;

const as = (uid, email) => env.authenticatedContext(uid, { email }).firestore();

const DOCS = {
  'patients/p1/gmpPatientInfo/allergies': { data: { confirmed_none: true }, review_status: 'clinician_reviewed' },
  'patients/p1/gmpPatientInfo/dietary_restrictions': { data: { confirmed_none: true }, review_status: 'patient_reported' },
  'patients/p1/gmpPatientInfo/sex': { data: { value: 'female' }, review_status: 'patient_reported' },
  'patients/p1/gmpPatientInfoHistory/h1': { section: 'allergies', review_status: 'patient_reported' },
  'patients/p1/gmpMeasurements/m1': { kind: 'weight', value: 70, unit: 'kg', measured_on: '2026-12-01' },
  'patients/p1/gmpNutritionTargets/t1': { status: 'approved', created_by_uid: 'doc1', approved_by_uid: 'doc2' },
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
    await setDoc(doc(db, 'users/p1'), { role: 'patient', email: 'p1@example.com' });
    await setDoc(doc(db, 'users/doc1'), { role: 'doctor', email: 'doc1@example.com' });
    await setDoc(doc(db, 'doctors/doc1/patients/p1'), { patientUid: 'p1', seq: 1 });
    for (const [p, data] of Object.entries(DOCS)) await setDoc(doc(db, p), data);
  });
});

const CLIENTS = () => [
  ['the patient the records are about', as('p1', 'p1@example.com')],
  ['another patient', as('p2', 'p2@example.com')],
  ['the linked doctor (app client)', as('doc1', 'doc1@example.com')],
  ['a signed-out user', env.unauthenticatedContext().firestore()],
];

test('no app client can read GMP patient information or list its collections', async () => {
  for (const [, db] of CLIENTS()) {
    for (const p of Object.keys(DOCS)) {
      await assertFails(getDoc(doc(db, p)));
      await assertFails(getDocs(collection(db, p.split('/').slice(0, 3).join('/'))));
    }
  }
});

test('no app client can create, change or delete it (no forged review, approval or measurement)', async () => {
  for (const [, db] of CLIENTS()) {
    for (const [p, data] of Object.entries(DOCS)) {
      await assertFails(setDoc(doc(db, p), data));
      await assertFails(updateDoc(doc(db, p), { review_status: 'clinician_reviewed', status: 'approved' }));
      await assertFails(deleteDoc(doc(db, p)));
    }
    await assertFails(setDoc(doc(db, 'patients/p1/gmpNutritionTargets/forged'),
      { status: 'approved', created_by_uid: 'doc1', approved_by_uid: 'doc1' }));
    await assertFails(setDoc(doc(db, 'patients/p1/gmpPatientInfo/allergies'),
      { data: { confirmed_none: true }, review_status: 'clinician_reviewed', reviewed_by_uid: 'doc1' }));
  }
});

test('the existing patient readings rules are unchanged next to the new paths', async () => {
  await assertSucceeds(setDoc(doc(as('p1', 'p1@example.com'), 'patients/p1/readings/r1'),
    { value: 100, at: new Date(), source: 'manual' }));
  await assertFails(setDoc(doc(as('p2', 'p2@example.com'), 'patients/p1/readings/r2'),
    { value: 100, at: new Date(), source: 'manual' }));
});
