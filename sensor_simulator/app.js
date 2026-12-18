import { initializeApp } from 'https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js';
import {
  browserSessionPersistence,
  getAuth,
  onAuthStateChanged,
  setPersistence,
  signInWithEmailAndPassword,
  signOut,
} from 'https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js';
import {
  doc,
  getDoc,
  getFirestore,
  onSnapshot,
  runTransaction,
  serverTimestamp,
} from 'https://www.gstatic.com/firebasejs/11.10.0/firebase-firestore.js';
import { firebaseConfig } from './firebase-config.js';
import {
  SCENARIOS,
  isTestPatient,
  parseCustomValue,
  randomValue,
  readingData,
  readingId,
} from './values.js';

const MAX_ROWS = 30;

const app = initializeApp(firebaseConfig);
const auth = getAuth(app);
const db = getFirestore(app);
const $ = (id) => document.getElementById(id);

let patient = null; // { uid, email } of the signed-in test patient
let sending = false;
const rows = []; // { element, stop } newest first

function clearRows() {
  for (const row of rows.splice(0)) {
    row.stop();
    row.element.remove();
  }
}

function showSignedOut() {
  patient = null;
  clearRows();
  $('panel').hidden = true;
  $('login').hidden = false;
}

function showSignedIn(user) {
  patient = { uid: user.uid, email: user.email };
  $('who').textContent = user.email;
  $('login-error').textContent = '';
  $('send-error').textContent = '';
  $('password').value = '';
  $('login').hidden = true;
  $('panel').hidden = false;
}

onAuthStateChanged(auth, async (user) => {
  if (!user) {
    showSignedOut();
    return;
  }
  try {
    const profile = (await getDoc(doc(db, 'users', user.uid))).data();
    if (auth.currentUser?.uid !== user.uid) return;
    if (!isTestPatient(profile)) {
      $('login-error').textContent =
        'This is not a test patient account (it needs role "patient" and testAccount: true). Nothing was sent.';
      await signOut(auth);
      return;
    }
    showSignedIn(user);
  } catch (e) {
    $('login-error').textContent = `Could not read the account: ${e.code ?? e.message}`;
    await signOut(auth);
  }
});

$('login-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  $('login-error').textContent = '';
  try {
    await setPersistence(auth, browserSessionPersistence);
    await signInWithEmailAndPassword(auth, $('email').value.trim(), $('password').value);
  } catch (e) {
    $('login-error').textContent = `Sign-in failed: ${e.code ?? e.message}`;
  }
});

$('logout').addEventListener('click', () => signOut(auth));

function setBusy(busy) {
  sending = busy;
  for (const button of document.querySelectorAll('[data-send]')) button.disabled = busy;
}

async function send(value, sentAs) {
  if (!patient || sending) return;
  setBusy(true);
  $('send-error').textContent = '';
  const { uid } = patient;
  const at = new Date();
  const id = readingId(at);
  const ref = doc(db, 'patients', uid, 'readings', id);
  try {
    // The id is one per second: never overwrite a reading that is already there.
    await runTransaction(db, async (tx) => {
      if ((await tx.get(ref)).exists()) throw new Error('duplicate');
      tx.set(ref, { ...readingData(value, at), createdAt: serverTimestamp() });
    });
    if (patient?.uid === uid) addRow(uid, id, value, sentAs, at);
  } catch (e) {
    $('send-error').textContent =
      e.message === 'duplicate'
        ? 'Only one reading per second. Press again.'
        : `Not sent: ${e.code ?? e.message}`;
  } finally {
    setBusy(false);
  }
}

function addRow(uid, id, value, sentAs, at) {
  const element = document.createElement('tr');
  const cell = (text) => {
    const td = document.createElement('td');
    td.textContent = text;
    element.append(td);
    return td;
  };
  cell(at.toLocaleTimeString());
  cell(`${value} mg/dL`);
  cell(sentAs);
  cell('simulator');
  const result = cell('No alert recorded');

  // What the Patient App did with this reading. This page never decides it.
  const stop = onSnapshot(
    doc(db, 'patients', uid, 'alerts', id),
    (snapshot) => {
      if (!snapshot.exists()) return;
      const alert = snapshot.data();
      result.textContent = `Alert: ${alert.type}${alert.caregiverNotified ? ' · caregiver notified' : ''}`;
    },
    () => {
      result.textContent = 'Alert status unavailable';
    },
  );

  $('rows').prepend(element);
  rows.unshift({ element, stop });
  for (const old of rows.splice(MAX_ROWS)) {
    old.stop();
    old.element.remove();
  }
}

for (const button of document.querySelectorAll('[data-scenario]')) {
  const key = button.dataset.scenario;
  const scenario = SCENARIOS[key];
  button.querySelector('small').textContent = `${scenario.min}–${scenario.max} mg/dL`;
  button.addEventListener('click', () => send(randomValue(key), scenario.label));
}

$('custom-form').addEventListener('submit', (event) => {
  event.preventDefault();
  const value = parseCustomValue($('custom').value);
  if (value === null) {
    $('send-error').textContent = 'Type a whole number from 20 to 600.';
    return;
  }
  send(value, 'Exact value');
});
