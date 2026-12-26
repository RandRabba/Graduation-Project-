# DMS - Firebase backend (shared by all three apps)

One Firebase project serves the patient app, the caregiver app and the doctor
website. There is no server of our own: **Firebase Auth** identifies people and
**Firestore** stores the data. `firestore.rules` is the permission system, so
it is the one file to review whenever "who can see what" changes. Changing how
a screen looks never touches it.

## One-time setup

1. Firebase console, project of the new account:
   - Authentication > Sign-in method > enable **Email/Password**.
   - Firestore Database > **Create database** (production mode, pick a region
     close to you; it cannot be changed later).
2. In this folder:
   ```
   npm install -g firebase-tools
   firebase login
   firebase use --add          # choose the project
   firebase deploy --only firestore
   ```
   The deploy checks the rules syntax and publishes them with the indexes.
3. In each Flutter app folder (once per app):
   ```
   dart pub global activate flutterfire_cli
   flutterfire configure       # choose the project, tick the platforms you run
   flutter pub add firebase_core firebase_auth cloud_firestore
   ```
   `flutterfire configure` writes `lib/firebase_options.dart`. It holds public
   app identifiers, not secrets.

## Data model

Field names are camelCase. Times are Firestore timestamps.

| Path | Written by | Fields |
|---|---|---|
| `users/{uid}` | the account owner | `role` (`patient` or `caregiver`; `doctor` is created with `backend/scripts/make_doctor.py`), `email` (lower case), `fullName`, `phone`, `dateOfBirth`, `diabetesType`, `doctorId`, `createdAt` |
| `links/{caregiverEmail}` | the patient | `patientUid`, `caregiverEmail`, `status` (`pending` until the caregiver registers, then `active`), `shareGlucose`, `createdAt`, `caregiverUid`, `claimedAt` |
| `patients/{uid}/readings/{id}` | the patient | `value` (mg/dL), `at` (timestamp of the measurement), `source` (`manual`, `dexcom`, ...), `sensor`, `note`, `timing` (`fasting`, `before_meal`, `after_meal`, `random`), `createdAt`. The id is `<source>-<unix seconds>`, so the same reading cannot be stored twice |
| `patients/{uid}/reminders/{id}` | the patient | as the patient app's `Reminder` (`assignedBy` marks doctor reminders) |
| `patients/{uid}/alerts/{id}` | the patient | the patient's own alert history: `type` (`critical_low`, `low`, `high`, `critical_high`, or `emergency` for an SOS), `message`, `at`, `read`, `glucose`, `readingAt`, `caregiverNotified`, `createdAt`. The id is the id of the reading that raised it, or `sos-<unix ms>` for an SOS |
| `caregiverNotifications/{id}` | the patient app, one per caregiver | `patientUid`, `caregiverEmail`, `kind` (`critical_low`, `critical_high`, `sos`), `readingId`, `readingAt`, `glucose` (only when the patient shares glucose), `message`, `createdAt`, `read` (the caregiver can only change `read`). The id is `<patientUid>_<id of the patient's alert>`: `<patientUid>_<readingId>` for a glucose notification, `<patientUid>_sos-<unix ms>` for an SOS. That is how the patient app finds the notification to see whether the caregiver has opened it. The patient can delete a `critical_low` or `critical_high` one whose `readingId` is a `manual-` or `simulator-` reading, only together with that reading or after it; never an SOS |
| `doctors/{doctorUid}/patients/{patientUid}` | the backend only (redeeming a link code; `scripts/link_patient`) | `patientUid`, `patientEmail`, `linkedAt`, `seq` (the patient's number for this doctor, the id the dashboard uses). "This doctor follows this patient." `doctors/{doctorUid}.lastSeq` is the last number given out. The rules never match `doctors/...`, so no app can read or write it |
| `conversations/{doctorUid}_{patientUid}` | the backend (made when the patient is linked); the patient only sets `patientReadAt` | `doctorUid`, `patientUid`, `doctorName` (shown in the Patient App), `createdAt`, `patientReadAt` (when the patient last opened the chat). The Patient App finds its conversation with `where('patientUid', '==', uid)` |
| `conversations/{id}/instructions/{instructionId}` | the backend only (the doctor's medical instructions) | `doctorUid`, `text` (1 to 2000 characters), `createdAt` (server time). The patient of the conversation can read; nobody writes from an app |
| `doctors/{doctorUid}/patients/{patientUid}/consultations/{id}` | the backend only (the doctor's consultations) | the consultation as the dashboard sends it (`at`, `kind`, `mode`, `complaint`, `history`, `exam`, `dx`, `labs`, `protocol`, `targets`, `meds`, `plan`, `followUp`, `notes`, ...) plus `createdAt`. Private to the doctor: no rule opens `doctors/...` to any app |
| `conversations/{id}/prescriptions/{versionId}` | the backend only (copied from the consultations when the doctor saves a treatment change) | `doctorUid`, `prescriptionId`, `versionId`, `consultationId`, `drugName`, `dose`, `unit`, `route`, `frequency`, `times` (`"HH:MM"` texts), `startDate`, `endDate` (`"YYYY-MM-DD"` texts, `endDate` null when it has no end), `status` (`active`, `replaced`, `stopped`, `completed`), `startAt` (timestamp of the consultation that started it, when known), `updatedAt`. One document per version (a changed dose is a new one). The patient of the conversation can read; nobody writes from an app |
| `patients/{uid}/doses/{doseId}` | the patient | `versionId` (the prescription version), `day` (`"YYYY-MM-DD"`), `time` (`"HH:MM"`), `taken` (true, or false when the patient un-marks it), `at` (server time). The id is `{versionId}_{day}_{time}`, so a dose is one record (the rule checks it). Only the patient reads and writes; the backend reads them for the doctor's adherence (`GET /patients/{id}/doses`) |
| `patients/{uid}/weights/{id}` | the patient | body weight: `kg` (2 to 300), `heightCm` (optional, 50 to 250: the height given with this reading, so each reading has its own BMI), `at` (timestamp of the measurement), `source` (`mi_scale_2` for the Mi Smart Scale 2 over Bluetooth, `manual` when typed in), `steady` (scale readings: the app saw the value hold before the patient confirmed it), `raw` (scale readings: the Bluetooth payload as hex, to check the scale's protocol later), `createdAt` (server time). The id is `<source>-<unix seconds>`, so a reading cannot be stored twice. BMI is not stored: it is worked out from `kg` and `heightCm`. Only the patient reads and creates them (never changed or deleted); **caregivers have no access**; the doctor reads them through the backend (`GET /patients/{id}/weights`) |
| `conversations/{id}/messages/{messageId}` | the doctor's messages: the backend; the patient's: the Patient App | `senderRole` (`doctor` or `patient`), `senderUid`, `text` (1 to 2000 characters), `createdAt` (server time). Never edited or deleted. The patient can write only while still linked to the doctor (the rules check `doctors/{doctorUid}/patients/{patientUid}`) |
| `linkCodes/{code}` | the backend only | `doctorUid`, `label` (the doctor's note), `status` (`pending` or `used`), `createdAt`, `usedAt`, `usedBy` (the patient's uid). The id is the code itself (`DMS-2345-6789-AB`), so a code cannot exist twice. The rules never match `linkCodes/...` |

The id of a `links` document is the caregiver's **lower-case email**.

The delete rule of `caregiverNotifications` was published to the live project on 2026-12-26. In another Firebase project,
publish the rules **before** installing the app: without this rule, a reading that has a notification cannot be deleted.

### Caregiver onboarding, as the rules enforce it

1. The patient adds an email: the app creates `links/{email}` with `status: pending`.
2. The caregiver registers with that email and a password (Firebase Auth). The
   app creates `users/{uid}` with `role: caregiver`. The rules refuse this if no
   link exists for the email, and the app then removes the new account.
3. The app sets the link to `active` and stores the caregiver's uid. There is
   no accept step and no email verification.
4. Either side can end the link by deleting it (the patient removes the
   caregiver, or the caregiver taps Disconnect). Access ends immediately.

What a linked caregiver can read: the patient's profile, reminders, and, only
when `shareGlucose` is true, readings. Never the patient's weight records. They get their own notifications from
`caregiverNotifications`. They can write nothing but `read` on those.

## Patient app (real flow)

The patient app signs up with Firebase Auth and creates `users/{uid}` with
`role: patient`. "Add caregiver" writes `links/{caregiverEmail}` (status
`pending`, `shareGlucose` true), and "Remove caregiver" deletes it. The SOS
button writes, in one batch, an `emergency` alert in the patient's own list and (when a caregiver was
added) a `caregiverNotifications` document (`kind: sos`). The patient's alert list then shows "Seen by
your caregiver" once the caregiver has opened the notification (the patient may read their own
notifications; it refreshes when the list is reopened or pulled down). Run it with
the same Firebase project: copy `lib/firebase_options.dart` from the caregiver
app, or run `flutterfire configure` in the patient app.

The doctor dashboard sees SOS calls through the backend (`GET /patients/{id}/sos`), which reads the patient's
`emergency` alerts and the matching `caregiverNotifications` document with the Admin SDK: no rule changes.

Glucose readings (manual entries) are written to `patients/{uid}/readings`.
The caregiver app listens to the newest 500 of them while `shareGlucose` is
true and builds the latest reading, the history, the chart and the summary
from them. A reading out of range also writes an alert for the patient. A
critical one (below 54 or above 250 mg/dL, taken in the last 3 hours) also
writes a notification for the caregiver who has registered, and the caregiver
app shows it as an alert; an SOS is shown the same way, with the note the
patient typed (`message`). The caregiver's "Emergency contact" is the patient's
`phone` from `users/{patientUid}`, which a linked caregiver may read. Opening an
alert, or "Mark all as read", sets `read: true` on the notification: the only
field the rules let the caregiver change. Reminders and reports are not
connected yet.

A caregiver email and a patient email must be different accounts: one email is
one Firebase account.

## Try the caregiver app before the patient app is connected

Create these in the Firestore console (console writes ignore the rules):

- `users/patient-demo` : `role` "patient", `email` "omar@example.com",
  `fullName` "Omar Haddad", `diabetesType` "Type 2"
- `links/nour@example.com` : `patientUid` "patient-demo", `caregiverEmail`
  "nour@example.com", `status` "pending", `shareGlucose` false (boolean)

Then register `nour@example.com` in the caregiver app. (With the patient app
connected you do not need these documents: sign up as a patient and add the
caregiver from the app.)

## Known limits

- **No email verification** (by design): whoever registers an invited email
  first gets that caregiver's access. Adding `request.auth.token.email_verified`
  to the rules later is a one-line change.
- **Push when the app is closed** needs Cloud Functions + FCM, which need the
  Blaze plan. Until then the caregiver sees notifications live while the app
  is open.
- **Doctor website**: it cannot use these client rules. It calls the FastAPI
  backend (`backend/`) with the doctor's Firebase ID token. The backend uses the
  Admin SDK, which bypasses the rules, so its own checks are in `backend/app/auth`
  (the token and the `doctor` role) and `backend/app/access` (only the doctor's
  linked patients).
- One caregiver email follows one patient.
- The `/caregiverNotifications` rules (create, read, mark read, delete) were run on the local Firestore emulator on
  2026-12-26: 37 checks, each against the new rules and the previous ones, 74 of 74 passed. That run did not cover the
  other rules. Check them with `firebase deploy --only firestore`, then try the flow above. The chat, instruction and prescription rules
  (`conversations/...`) are new: after deploying, send a message from the Patient App
  and from the dashboard, give an instruction, and save a consultation with a medication
  (see `backend/README.md`, "Chat" and "Consultations and prescriptions").
