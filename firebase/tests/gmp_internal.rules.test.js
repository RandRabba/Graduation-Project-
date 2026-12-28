// Firestore rules tests for the internal GMP (Generate My Plan) collections. They are written ONLY by servers
// (Admin SDK) and firestore.rules has no rule for them, so no app can read, create, update or delete them:
//   gmpServiceAssertions/{sha256(jti)}   single-use service-assertion records (System Backend, durable replay check)
//   gmp_mealplan_*                        GMP Backend plan state, plans, days, snapshots, requests, events, assertions
//                                         (only relevant if the GMP Backend shares this Firebase project)
// Patients see their plans ONLY through the authenticated GMP Backend API (it serves committed plans of the caller).
// SYNTHETIC records only. Run like users_profile.rules.test.js (see firebase/README.md, "Testing the rules").

const { test, before, after, beforeEach } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const { initializeTestEnvironment, assertFails } = require('@firebase/rules-unit-testing');
const { doc, getDoc, setDoc, updateDoc, deleteDoc, collection, getDocs } = require('firebase/firestore');

const RULES_FILE = process.env.RULES_FILE || path.join(__dirname, '..', 'firestore.rules');
let env;

const as = (uid, email) => env.authenticatedContext(uid, { email }).firestore();

// SYNTHETIC documents shaped like the ones the servers write
const DOCS = {
  ['gmpServiceAssertions/' + 'a'.repeat(64)]: { exp: 1, seenAt: 0 },
  'gmp_mealplan_states/p1_00000001': { patient_id: 'p1', revision: 1, active_plan_id: 'mp-test-0001' },
  'gmp_mealplan_headers/mp-test-0001': { patient_id: 'p1', plan_id: 'mp-test-0001', day_count: 7 },
  'gmp_mealplan_days/mp-test-0001_001': { patient_id: 'p1', plan_id: 'mp-test-0001', day_index: 1 },
  'gmp_mealplan_snapshots/snap-test-0001': { patient_id: 'p1' },
  'gmp_mealplan_requests/p1_req-test-0001': { patient_id: 'p1', outcome: 'generated' },
  ['gmp_mealplan_events/p1_' + 'b'.repeat(40)]: { patient_id: 'p1', event_id: 'e1' },
  'gmp_mealplan_regen_inputs/ep-e1': { patient_id: 'p1' },
  ['gmp_mealplan_assertions/' + 'c'.repeat(64)]: { exp: 1, seen_at: 0 },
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

test('no app client can read any internal GMP document or list its collection', async () => {
  for (const [, db] of CLIENTS()) {
    for (const p of Object.keys(DOCS)) {
      await assertFails(getDoc(doc(db, p)));
      await assertFails(getDocs(collection(db, p.split('/')[0])));
    }
  }
});

test('no app client can create, change or delete internal GMP documents (no forged activation or replay record)', async () => {
  for (const [, db] of CLIENTS()) {
    for (const [p, data] of Object.entries(DOCS)) {
      await assertFails(setDoc(doc(db, p), data));
      await assertFails(updateDoc(doc(db, p), { tampered: true }));
      await assertFails(deleteDoc(doc(db, p)));
    }
    await assertFails(setDoc(doc(db, 'gmp_mealplan_states/p1_00000002'),
      { patient_id: 'p1', revision: 2, active_plan_id: 'mp-forged' }));
    await assertFails(setDoc(doc(db, 'gmpServiceAssertions/' + 'd'.repeat(64)), { exp: 1, seenAt: 0 }));
  }
});
