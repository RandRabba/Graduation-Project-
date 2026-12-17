# sensor_simulator

A page that plays the role of a glucose sensor: each button sends one fake reading to a
**test patient**. It holds no glucose rules; the Patient App decides what a reading means.

## Run

Open it through a local web server (a double-clicked file does not work):

- VS Code **Go Live**, then `http://127.0.0.1:5500/sensor_simulator/`, or
- `python -m http.server 5500` in the repository root, then the same address.

Sign in with a patient account whose `users/{uid}` document has `testAccount: true`
(boolean, added in the Firebase console). Any other account is signed out again.

## What a button writes

`patients/{uid}/readings/simulator-<unix seconds>` with `value`, `at`, `source: "simulator"`
and `createdAt`. These are real documents in the project's Firestore, under the test account.

## Current limits

- Alerts and caregiver notifications come from the Patient App, so it has to be open and signed
  in as the same test patient. It applies its usual rules and marks the reading "Simulator".
- Alerts and notifications from these readings are labelled "Simulator" in the Patient and
  Caregiver apps.
- The doctor dashboard shows them as sensor (CGM) readings until the backend is updated.
- The `testAccount` check prevents mistakes; it is not a security boundary.

## Tests

```
npm test
```

They cover the value ranges, the test-account check and the stored fields. Sign-in and
writing to Firestore are checked by hand.
