// Firestore rules tests for users/{uid}: the time zone fields are backend-only, and every
// profile operation the apps already do still works.
//
// Runs against the Firestore emulator (no real project, no deploy):
//   npm install --no-save firebase-tools @firebase/rules-unit-testing firebase   (anywhere)
//   firebase emulators:exec --only firestore --project demo-dms "node --test firebase/tests/"
// RULES_FILE=<path> tests another rules file (default: ../firestore.rules, next to this folder).
//
// Uses only the rules; the backend writes with the Admin SDK, which the rules do not apply to
// (seeded here with withSecurityRulesDisabled).

const { test, before, after, beforeEach, describe } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const {
  initializeTestEnvironment,
  assertFails,
  assertSucceeds,
} = require('@firebase/rules-unit-testing');
const {
  doc,
  getDoc,
  setDoc,
  updateDoc,
  deleteField,
  serverTimestamp,
} = require('firebase/firestore');

const RULES_FILE = process.env.RULES_FILE || path.join(__dirname, '..', 'firestore.rules');

let env;

const P1 = { uid: 'p1', email: 'p1@example.com' };
const P2 = { uid: 'p2', email: 'p2@example.com' };
const CARE = { uid: 'care1', email: 'care@example.com' };
const DOC = { uid: 'doc1', email: 'doctor@example.com' };

function as(user) {
  return env.authenticatedContext(user.uid, { email: user.email }).firestore();
}

before(async () => {
  const [host, port] = (process.env.FIRESTORE_EMULATOR_HOST || '127.0.0.1:8080').split(':');
  env = await initializeTestEnvironment({
    projectId: 'demo-dms',
    firestore: { rules: fs.readFileSync(RULES_FILE, 'utf8'), host, port: Number(port) },
  });
});

after(async () => {
  await env.cleanup();
});

beforeEach(async () => {
  await env.clearFirestore();
  await env.withSecurityRulesDisabled(async (ctx) => {
    const db = ctx.firestore();
    // p1 already saved a zone through the backend; p2 is a profile made before time zones.
    await setDoc(doc(db, 'users/p1'), {
      role: 'patient', email: P1.email, fullName: 'Patient One', phone: '', diabetesType: 'type2',
      dateOfBirth: '1990-06-15', timeZone: 'Asia/Hebron', timeZoneUpdatedAt: new Date('2026-12-15T10:00:00Z'),
    });
    await setDoc(doc(db, 'users/p2'), {
      role: 'patient', email: P2.email, fullName: 'Patient Two', phone: '', diabetesType: '', dateOfBirth: '',
    });
    await setDoc(doc(db, 'users/care1'), { role: 'caregiver', email: CARE.email, fullName: '', phone: '' });
    await setDoc(doc(db, 'users/doc1'), { role: 'doctor', email: DOC.email, fullName: 'Dr. One' });
    await setDoc(doc(db, `links/${CARE.email}`), {
      patientUid: 'p1', caregiverEmail: CARE.email, status: 'active', shareGlucose: true, caregiverUid: 'care1',
    });
    await setDoc(doc(db, 'links/new-care@example.com'), {
      patientUid: 'p2', caregiverEmail: 'new-care@example.com', status: 'pending', shareGlucose: false,
    });
  });
});

// ---------------------------------------------------------------------------------------------
describe('time zone fields are backend-only', () => {
  test('a patient cannot change a saved timeZone', async () => {
    await assertFails(updateDoc(doc(as(P1), 'users/p1'), { timeZone: 'Europe/Rome' }));
  });

  test('a patient cannot add timeZone to a profile without one', async () => {
    await assertFails(updateDoc(doc(as(P2), 'users/p2'), { timeZone: 'Asia/Hebron' }));
  });

  test('a patient cannot write timeZoneUpdatedAt', async () => {
    await assertFails(updateDoc(doc(as(P1), 'users/p1'), { timeZoneUpdatedAt: serverTimestamp() }));
    await assertFails(updateDoc(doc(as(P2), 'users/p2'), { timeZoneUpdatedAt: serverTimestamp() }));
  });

  test('a patient cannot remove the saved fields', async () => {
    await assertFails(updateDoc(doc(as(P1), 'users/p1'), { timeZone: deleteField() }));
    await assertFails(updateDoc(doc(as(P1), 'users/p1'), { timeZoneUpdatedAt: deleteField() }));
  });

  test('an overwrite that drops or changes them is refused', async () => {
    const db = as(P1);
    await assertFails(setDoc(doc(db, 'users/p1'), {
      role: 'patient', email: P1.email, fullName: 'Patient One', phone: '', diabetesType: 'type2', dateOfBirth: '1990-06-15',
    }));
    await assertFails(setDoc(doc(db, 'users/p1'), { timeZone: 'Europe/Rome' }, { merge: true }));
  });

  test('a permitted field together with timeZone is refused as a whole', async () => {
    await assertFails(updateDoc(doc(as(P1), 'users/p1'), { fullName: 'New Name', timeZone: 'Europe/Rome' }));
    const snap = await adminRead('users/p1');
    assert(snap.data().fullName === 'Patient One' && snap.data().timeZone === 'Asia/Hebron');
  });

  test('a new profile cannot be created with them', async () => {
    const p3 = { uid: 'p3', email: 'p3@example.com' };
    const base = { role: 'patient', email: p3.email, fullName: 'Three', phone: '', diabetesType: '', dateOfBirth: '' };
    await assertFails(setDoc(doc(as(p3), 'users/p3'), { ...base, timeZone: 'Asia/Hebron' }));
    await assertFails(setDoc(doc(as(p3), 'users/p3'), { ...base, timeZoneUpdatedAt: serverTimestamp() }));
  });

  test('a caregiver and a doctor cannot write them on their own profiles either', async () => {
    await assertFails(updateDoc(doc(as(CARE), 'users/care1'), { timeZone: 'Asia/Hebron' }));
    await assertFails(updateDoc(doc(as(DOC), 'users/doc1'), { timeZone: 'Asia/Hebron' }));
  });

  test('the patient can still read their own saved zone', async () => {
    const snap = await assertSucceeds(getDoc(doc(as(P1), 'users/p1')));
    assert(snap.data().timeZone === 'Asia/Hebron');
  });
});

// ---------------------------------------------------------------------------------------------
describe('existing profile operations still work', () => {
  test('Patient App updateUser: fullName, phone, diabetesType, dateOfBirth', async () => {
    for (const uid of ['p1', 'p2']) {
      const user = uid === 'p1' ? P1 : P2;
      await assertSucceeds(updateDoc(doc(as(user), `users/${uid}`), {
        fullName: 'Renamed', phone: '0599000000', diabetesType: 'type1', dateOfBirth: '1991-01-01',
      }));
    }
    const snap = await adminRead('users/p1');
    assert(snap.data().timeZone === 'Asia/Hebron'); // kept
  });

  test('Patient App signUp / first sign-in creates the profile', async () => {
    const p3 = { uid: 'p3', email: 'p3@example.com' };
    await assertSucceeds(setDoc(doc(as(p3), 'users/p3'), {
      role: 'patient', email: p3.email, fullName: 'Three', phone: '', diabetesType: '', dateOfBirth: '',
      createdAt: serverTimestamp(),
    }));
  });

  test('an overwrite that keeps the saved zone unchanged is allowed', async () => {
    await assertSucceeds(setDoc(doc(as(P1), 'users/p1'), { fullName: 'Merged' }, { merge: true }));
  });

  test('Caregiver App: invited caregiver creates a profile; uninvited one cannot', async () => {
    const invited = { uid: 'care2', email: 'new-care@example.com' };
    await assertSucceeds(setDoc(doc(as(invited), 'users/care2'), {
      role: 'caregiver', email: invited.email, fullName: '', phone: '', createdAt: serverTimestamp(),
    }));
    const stranger = { uid: 'care3', email: 'stranger@example.com' };
    await assertFails(setDoc(doc(as(stranger), 'users/care3'), {
      role: 'caregiver', email: stranger.email, fullName: '', phone: '',
    }));
  });

  test('Caregiver App saveProfile and saveNotificationPrefs', async () => {
    const db = as(CARE);
    await assertSucceeds(updateDoc(doc(db, 'users/care1'), { fullName: 'Care', phone: '0599' }));
    await assertSucceeds(updateDoc(doc(db, 'users/care1'), { 'notificationPrefs.sos': false }));
  });

  test('role and email still cannot change', async () => {
    await assertFails(updateDoc(doc(as(P1), 'users/p1'), { role: 'doctor' }));
    await assertFails(updateDoc(doc(as(P1), 'users/p1'), { email: 'other@example.com' }));
    await assertFails(updateDoc(doc(as(CARE), 'users/care1'), { role: 'patient' }));
  });

  test('a doctor profile still cannot be created from an app', async () => {
    const d2 = { uid: 'doc2', email: 'doc2@example.com' };
    await assertFails(setDoc(doc(as(d2), 'users/doc2'), { role: 'doctor', email: d2.email }));
  });
});

// ---------------------------------------------------------------------------------------------
describe('nobody else can touch a patient profile', () => {
  test('one patient cannot read or modify another patient', async () => {
    const db = as(P2);
    await assertFails(getDoc(doc(db, 'users/p1')));
    await assertFails(updateDoc(doc(db, 'users/p1'), { fullName: 'Hacked' }));
    await assertFails(updateDoc(doc(db, 'users/p1'), { timeZone: 'Europe/Rome' }));
    await assertFails(setDoc(doc(db, 'users/p1'), { timeZone: 'Europe/Rome' }, { merge: true }));
  });

  test('a linked caregiver can read the patient profile but not write it', async () => {
    const db = as(CARE);
    await assertSucceeds(getDoc(doc(db, 'users/p1')));
    await assertFails(updateDoc(doc(db, 'users/p1'), { fullName: 'Changed' }));
    await assertFails(updateDoc(doc(db, 'users/p1'), { timeZone: 'Europe/Rome' }));
  });

  test('an unlinked caregiver cannot read the profile', async () => {
    await assertFails(getDoc(doc(as(CARE), 'users/p2')));
  });

  test('a doctor client cannot read or write patient profiles (the backend does that)', async () => {
    const db = as(DOC);
    await assertFails(getDoc(doc(db, 'users/p1')));
    await assertFails(updateDoc(doc(db, 'users/p1'), { timeZone: 'Europe/Rome' }));
    await assertSucceeds(getDoc(doc(db, 'users/doc1')));
  });

  test('signed out: nothing', async () => {
    const db = env.unauthenticatedContext().firestore();
    await assertFails(getDoc(doc(db, 'users/p1')));
    await assertFails(updateDoc(doc(db, 'users/p1'), { timeZone: 'Europe/Rome' }));
  });
});

// Reads a document as the backend would (rules off). withSecurityRulesDisabled returns nothing,
// so the snapshot is taken out of the callback.
async function adminRead(docPath) {
  let snap;
  await env.withSecurityRulesDisabled(async (ctx) => {
    snap = await getDoc(doc(ctx.firestore(), docPath));
  });
  return snap;
}

function assert(condition) {
  if (!condition) throw new Error('assertion failed');
}
