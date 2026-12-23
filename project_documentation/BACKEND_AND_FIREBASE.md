# Backend, API, Firebase and Security

## 1. Backend overview (`backend/`)

* Python FastAPI app (`app/main.py`). Run locally with
  `.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`. There is **no hosted
  deployment** and no Dockerfile or cloud configuration in the repo.
* Requirements: `fastapi`, `uvicorn`, `pydantic-settings`, `firebase-admin`, `python-dotenv`, `pytest`, `httpx`,
  `tzdata`, `reportlab`, `arabic-reshaper`, `python-bidi`.
* Firestore is accessed with the **Firebase Admin SDK**, using the service-account key at
  `backend/secrets/firebase-service-account.json` (git-ignored, never printed). The Admin SDK **bypasses
  Firestore rules**, so the backend enforces access itself.
* All API routes are under `/api/v1`. There are also `GET /`, `GET /health` and `GET /health/firebase`
  (no authentication).
* CORS: explicit origins (ports 5500 and 8080 on localhost/127.0.0.1) plus a regex for any localhost port.
  Credentials are allowed. Methods: GET, POST, PUT, DELETE.

### Configuration (environment variable names only; values never documented)

| Variable | Purpose | Default |
|---|---|---|
| `FIREBASE_CREDENTIALS_PATH` | Path of the service-account key (secret file) | `backend/secrets/firebase-service-account.json` |
| `CORS_ORIGINS`, `CORS_ORIGIN_REGEX` | Browser origins allowed to call the API | localhost list / localhost regex |
| `CLINIC_TIMEZONE` | Zone for dose times and report periods | `Asia/Hebron` |
| `FIREBASE_WEB_API_KEY` | Only for `scripts/get_token.py` (public web key) | empty |
| `REPORTS_JOB_TOKEN` | Shared secret for `POST /internal/reports/run`; empty disables the route (404) | empty |
| `REPORTS_PATIENT_ALERTS` | Write a `report_ready` alert into the patient's notifications | `false` |
| `REPORTS_MAX_ATTEMPTS` | Attempts per report before `failed` | `5` |
| `REPORTS_TEST_MODE` | Must be `true` for the 30-minute test runner to start | `false` |
| `PUSH_NOTIFICATIONS` | Send the patient's Android phone a private push notification when the doctor writes in the chat (always off against the Firestore emulator) | `true` |

`backend/.env` **does not exist** on this computer, so all defaults apply.

### Authentication middleware (`app/auth/deps.py`)

1. The client sends `Authorization: Bearer <Firebase ID token>`. If it is missing, the answer is 401.
2. `firebase_admin.auth.verify_id_token` checks it. An invalid or expired token gives 401; if the check service
   is unreachable, the answer is 503. Revocation is not checked (`check_revoked=False`).
3. The role is read from `users/{uid}.role`. If there is no profile, the answer is 403.
4. `require_doctor` / `require_patient` answer 403 for any other role.
5. `linked_patient_uid` (`app/access/doctor_access.py`) turns the URL's patient **number** (the doctor's own
   `seq`) into a uid. A number that does not belong to this doctor answers **404**, exactly like a patient that
   does not exist.

## 2. API endpoints

Auth: **D** = doctor token; **P** = patient token; **any** = any DMS account; **token header** = shared job
secret. Per-patient doctor routes (`/patients/{n}/…`) also require the patient to be linked to that doctor,
otherwise 404.

| Method | Path | Auth | Purpose | Request | Response | Used by |
|---|---|---|---|---|---|---|
| GET | `/me` | any | Who the token belongs to | — | `{uid,email,role,name}` | scripts / testing |
| GET | `/doctor` | D | Doctor identity | — | `{id,name,email}` | Dashboard |
| PUT | `/me/email` | P | Change sign-in email (Auth and profile together) | `{email}` | `{email, token}` (custom token) | Patient App |
| GET | `/patients` | D | Linked patients keyed by number | — | `{"1": {name, age, sex (always null), reportedType, linkedAt}}` | Dashboard |
| GET | `/patients/{n}/readings` | D | Glucose readings, newest first | `limit` (≤2000), `since` | `[{id, v, at, src: cgm\|manual, type: FBS\|RBS\|PPBS}]` | Dashboard |
| GET | `/patients/{n}/weights` | D | Body weights | `limit` (≤1000), `since` | `[{id, kg, heightCm, bmi, at, src}]` | Dashboard |
| GET | `/patients/{n}/sos` | D | SOS calls | `limit` (≤200) | `[{id, at, note, notified, seen}]` | Dashboard |
| GET | `/patients/{n}/deleted-alerts` | D | Critical glucose alerts of the last 10 days whose reading the patient deleted (only typed readings, ids `manual-…`), newest first | `limit` (≤200, default 50) | `[{id, v, at, type: critical_low\|critical_high}]` | Dashboard (normally through `/dashboard`) |
| GET | `/dashboard` | D | Everything a dashboard page needs for all linked patients, in one answer. Includes `deletedAlerts`: `null` for a patient whose list could not be read (the rest still loads). It adds a few Firestore reads per load: each patient's alerts of the last 10 days, plus one check per critical typed one | — | per-patient parts `{"1": [...]}`, as the separate routes answer | Dashboard |
| GET | `/patients/{n}/meals`, `/requests` | D | **Placeholders: always `[]`** | — | `[]` | Dashboard |
| GET / POST | `/patients/{n}/chat` | D | Read / send chat (a new doctor message also sends a private push notification to the patient's phone) | POST `{text}` | `[[who, text, at]]` / one message | Dashboard |
| GET / POST | `/patients/{n}/instructions` | D | Read / add medical instructions | POST `{text}` | `[[text, at]]` | Dashboard |
| POST | `/patients/{n}/notifications/{nid}/ack` | D | Mark a notification reviewed (also `report-{id}`) | — | 204 | Dashboard |
| GET / POST | `/patients/{n}/consultations` | D | Read / save consultations | `ConsultationIn` | consultation with `id` | Dashboard |
| POST | `/patients/{n}/prescriptions/sync` | D | Copy derived prescriptions where the Patient App reads them | one or a list (≤200) of `PrescriptionIn` | `{synced: n}` | Dashboard |
| GET | `/patients/{n}/doses` | D | Doses due and taken | `days` (1–90, default 30) | `[{rx, ver, at, slot, taken}]` | Dashboard |
| POST | `/patients/{n}/reminders` | D | Create a doctor reminder (future time) | `{type: glu\|meal\|appt\|custom, title, at, rep: once\|daily\|weekly, notes}` | stored reminder | Dashboard |
| GET | `/reminders` | D | This doctor's reminders, all linked patients | — | list | Dashboard |
| DELETE | `/patients/{n}/reminders/{rid}` | D | Delete one of this doctor's own reminders | — | 204 | Dashboard |
| POST | `/doctor/link-codes` | D | New single-use code (max 50 pending) | `{label}` | `{id, label, code, at, st, usedAt}` (201) | Dashboard |
| GET | `/doctor/link-codes` | D | This doctor's codes | — | list | Dashboard |
| DELETE | `/doctor/link-codes/{code}` | D | Cancel a pending code | — | 204 / 404 / 409 | Dashboard |
| POST | `/link-codes/redeem` | P | Link the patient to the code's doctor | `{code}` | `{alreadyLinked, doctorName}`; 404 for an invalid/used code; 429 after 5 failures in 15 min; **409 `already_linked_to_another_doctor`** when the patient already has a different doctor (the code stays pending and the failure counter is not charged) | Patient App |
| POST | `/me/doctor/unlink` | P | The patient ends the link with their doctor (the doctor then gets 404 for this patient; the conversation is kept) | — | `{unlinked: n}`; always 200, repeating it is safe | Patient App |
| PUT | `/me/devices` | P | Register this phone for push notifications (for the caller's own uid only) | `{token, lang: en\|ar, platform: android}` | 204 | Patient App |
| POST | `/me/devices/remove` | P | Sign-out: this phone stops getting the patient's notifications | `{token}` | 204 | Patient App |
| GET | `/me/reports` | P | The patient's reports (real + test) | — | `[{id, firstDay, lastDay, generatedAt, sentToDoctor, test}]` | Patient App |
| GET | `/me/reports/{id}/pdf` | P | PDF | `lang=en\|ar` | `application/pdf`, `Cache-Control: no-store` | Patient App |
| GET | `/reports` | D | Every report this doctor may open now | — | `[{id, patientId, firstDay, lastDay, generatedAt, deliveredAt, reviewed, test}]` | Dashboard (API exists; not used by the current UI) |
| GET | `/patients/{n}/reports` | D | Reports of one linked patient | — | same shape | Dashboard |
| GET | `/patients/{n}/reports/{id}/pdf` | D | PDF | `lang=en\|ar` | PDF, `no-store` | Dashboard |
| POST | `/internal/reports/run` | token header | Run the report job (for a hosted scheduler) | header `X-Reports-Token` | job counts | nobody (disabled: token empty) |

**Not in the backend, although the dashboard calls it:** `POST /patients/{n}/reports/{rid}/seen` (see the bugs in
`FEATURE_STATUS_AND_TESTING.md`). There is also no `/protocols` route and no `/notifications` route.

### Admin scripts (`backend/scripts/`, run from the backend folder)

| Script | Purpose |
|---|---|
| `make_doctor.py email "Name"` | Create a doctor account or make an account a doctor (the only way) |
| `link_patient.py doctor patient [--remove]` | Link or unlink a patient by hand. It refuses to link a patient who already has another doctor, and `--remove` leaves the same state as the patient's own unlink (`POST /me/doctor/unlink`) |
| `get_token.py` | Get an ID token for testing in Swagger (needs `FIREBASE_WEB_API_KEY`) |
| `run_reports.py [--dry-run]` / `run_reports.cmd` | The production report job (one run; intended for Windows Task Scheduler) |
| `run_test_reports.py --patient-email … [--once] [--test-accounts]` | The 30-minute TEST REPORT runner |

## 3. Firebase services

| Service | Used | Notes |
|---|---|---|
| Firebase Authentication (email/password) | Yes, by all parts | Dashboard via REST, the apps via SDK, the backend for verification and the email change |
| Cloud Firestore | Yes | The only database |
| Firestore security rules | Yes (`firebase/firestore.rules`) | Protect app access; the backend bypasses them |
| Firestore indexes | One composite index: `caregiverNotifications` (`caregiverEmail` asc, `createdAt` desc) | |
| Firebase Storage | **No** | Report PDFs are stored as Firestore chunks |
| Cloud Messaging (push) | Yes, sent by the backend (Admin SDK) | Android only, and for one thing: the patient's phone gets a private "new message from your doctor" notification when the doctor writes (`app/services/push.py`). No push for caregivers, SOS or reports |
| Cloud Functions, Hosting | **No** | |

## 4. Firestore collections

| Path | Content | Written by | Read by |
|---|---|---|---|
| `users/{uid}` | `role`, `email`, `fullName`, `phone`, patient: `diabetesType`, `dateOfBirth`; caregiver: `notificationPrefs`; test accounts: `testAccount` | Apps (own profile; role and email cannot change), backend (email change, `make_doctor`) | Owner; linked caregiver (patient profile); backend |
| `links/{caregiverEmail}` | `patientUid`, `caregiverEmail`, `status` pending/active, `shareGlucose`, `caregiverUid`, `claimedAt`, `createdAt` | Patient App (create/delete), Caregiver App (claim/delete) | Both sides, rules lookups, backend (email-change check, glucose notification) |
| `patients/{uid}/readings/{source-unixSec}` | `value`, `at`, `source`, `timing?`, `note?`, `sensor?`, `createdAt` | Patient App | Patient; caregiver if `shareGlucose`; backend |
| `patients/{uid}/alerts/{id}` | `type`, `message`, `at`, `read`, `glucose?`, `readingAt?`, `caregiverNotified?`; SOS `sos-{ms}` | Patient App; backend (`report_ready`, only when enabled) | Patient; backend (SOS, critical alerts of deleted readings) |
| `patients/{uid}/reminders/{id}` | reminder fields, `source` patient/doctor, `assignedBy`, `assignedByUid` | Patient App (own), backend (doctor's) | Patient; linked caregiver (rule allows; the app does not use it); backend |
| `patients/{uid}/doses/{versionId_day_time}` | `versionId`, `day`, `time`, `taken`, `at` | Patient App | Patient; backend |
| `patients/{uid}/weights/{source-unixSec}` | `kg`, `heightCm?`, `at`, `source`, `steady?`, `raw?`, `createdAt` | Patient App (create only) | Patient; backend. **Caregivers denied** |
| `caregiverNotifications/{patientUid_alertId}` | `patientUid`, `caregiverEmail`, `kind` (critical_low/high, sos), `message`, `glucose?`, `read`, `createdAt` | Patient App | Caregiver (by email; may set `read`), patient, backend |
| `doctors/{doctorUid}` | `lastSeq` | Backend | Backend |
| `doctors/{d}/patients/{p}` | **The doctor–patient link**: `patientUid`, `patientEmail`, `linkedAt`, `seq` | Backend only | Backend; rules (`exists` check for chat) |
| `doctors/{d}/patients/{p}/consultations/{id}` | consultation records | Backend | Backend |
| `doctors/{d}/patients/{p}/acks/{key}` | reviewed notifications | Backend | Backend |
| `fcmDevices/{sha256(token)[:40]}` | `uid`, `token`, `lang`, `platform`, `updatedAt` (at most 10 devices per patient; a phone belongs to one patient at a time) | Backend only | Backend only (no rule) |
| `linkCodes/{code}` | `doctorUid`, `label`, `status`, `createdAt`, `usedAt`, `usedBy` | Backend only (transactions) | Backend only (no rule) |
| `conversations/{d}_{p}` | `doctorUid`, `patientUid`, `doctorName`, `createdAt`, `patientReadAt`, `unlinkedAt?` (a timestamp means the patient unlinked; missing or null means linked) | Backend (create, `unlinkedAt`), patient (`patientReadAt` only) | Patient; backend |
| `…/messages/{id}` | `senderRole`, `senderUid`, `text` (≤2000), `createdAt` | Patient (own, only while linked), backend (doctor's) | Patient; backend |
| `…/instructions/{id}`, `…/prescriptions/{versionId}` | doctor's instructions / prescriptions | Backend only | Patient; backend |
| `reportEnrollment/{patientUid}` | `anchorDay` (written once) | Backend | Backend only |
| `healthReports/{patientUid}_{firstDay}` | report record (see §6) | Backend | Backend only (no rule) |
| `healthReports/{id}/pdfChunks_en`, `pdfChunks_ar`, `deliveries/{doctorUid}`, `events/{auto}` | PDF chunks, deliveries, audit trail | Backend | Backend |
| `testHealthReports/…` | Same layout, test reports only | Backend (test runner) | Backend |

## 5. Security rules summary (`firebase/firestore.rules`)

* Everything is denied by default.
* `users`: an owner reads and writes their own profile; a linked caregiver may read the patient's profile.
  * Profiles can only be created with role `patient` or `caregiver`.
  * A caregiver profile requires an invitation `links/{myEmail}`.
  * Role and email can never change.
* `links`: only a **patient** can create one (status pending, shareGlucose bool).
  * The patient may change only `shareGlucose`.
  * The invited caregiver may only claim it (pending → active with own uid).
  * Either side may delete it.
* Patient health data:
  * Only the owner writes.
  * Readings can be read by a caregiver only if `shareGlucose == true`.
  * Reminders can be read by any linked caregiver.
  * Doses, weights and alerts are owner-only. Weights have strict field validation and are create-only.
* Conversations: the patient reads their own and may write their own messages, **only while
  `doctors/{d}/patients/{me}` exists**. Instructions and prescriptions are read-only for the patient. After an
  unlink the patient can still read everything in the conversation but cannot send.
* `caregiverNotifications`: the patient can create one only for their own linked caregiver email. The caregiver
  can read their own and change only `read`.
* `linkCodes`, `doctors`, `fcmDevices`, `reportEnrollment`, `healthReports` and `testHealthReports` have **no rules**, so
  apps cannot read or write them. Only the backend can.
* The rules header says "There is no server in between". **This is out of date**: the backend now exists and
  bypasses the rules.
* **Deployment status:** the rules in the working tree include uncommitted changes (the `weights` block).
  Whether the live Firebase project has these rules is **Unknown — check in the Firebase console.** If not
  deployed, weight saves from the Patient App would be denied in production.
* The emulator rules tests used during development are kept in a temporary folder outside the repo, so the repo
  has **no committed rules tests**.

## 6. Health reports in the backend (`app/reports/`) — detailed

### 6.1 Period and enrollment

* **Enrollment** (`enrollment.py`): the first time the job sees a patient with any stored health record (a
  reading, a weight, or a dose marked taken), it writes `reportEnrollment/{uid}.anchorDay`. This is the local day
  (clinic zone) of the earliest record. It is written once and never moves.
* **Periods** (`periods.py`): consecutive **14-day** blocks of local days from the anchor
  (`PERIOD_DAYS = 14`). The report id is `{uid}_{firstDay}`, so it is always the same for the same period.
* **Settling** (`collect.settled_at`): a period is reported only once it has ended **plus 3 hours** (the dose
  grace: a 22:00 dose may still be marked until 01:00).

### 6.2 Data included (`collect.py`, `summary.py`)

* **Profile:** name, date of birth (age), diabetes type. Gender is not stored. Height comes from the latest weight
  that has one.
* **Glucose:** count, mean, lowest, highest, ranges (<54, 54–69, 70–180, 181–250, >250), statistics by timing,
  daily means, the detailed readings table (up to 400 manual rows plus daily sensor summaries), and time in range
  only with enough sensor data.
* **Weight:** first, latest, change, BMI (calculated, marked as such).
* **Medications:** from the prescriptions in the patient's conversation with the doctor, per medicine: dose, frequency, times, scheduled, taken,
  missed, adherence %. This uses the same dose schedule as the dashboard.
* **Patient notes:** reading notes.
* **Comparison** with the previous period.
* **Factual observations** (no diagnosis).
* **A list of missing data.** Meals and symptoms are always "not recorded", because the system does not store
  them.

### 6.3 PDF (`pdf.py`)

* reportlab, A4. The font is IBM Plex Sans Arabic, embedded (SIL OFL licence, `fonts/OFL.txt`).
* Arabic uses `arabic-reshaper` and `python-bidi`, with a fix that keeps number groups and ranges in reading
  order.
* **Both English and Arabic** PDFs are rendered for every report.
* Design: a DMS navy header band, the purple/green/amber palette, section headings, tables with repeated header
  rows, charts (daily glucose, weight), a missing-data box, and a ruled box for doctor notes.
* A test report shows a TEST REPORT banner and a label on every page.

### 6.4 Storage (`store.py`)

* PDFs are stored in Firestore as 700 KB chunks:
  `healthReports/{id}/pdfChunks_en/{000…}` and `pdfChunks_ar/{000…}`.
* The report record keeps `pdfs: {en:{size,chunks,sha256,part}, ar:{…}}`.
* Loading re-checks the size, the chunk count and the SHA-256. A mismatch gives 503.
* PDFs over 8 MB are refused.

### 6.5 Job and reliability (`job.py`)

* `run_due_reports` goes through every `users` document with role `patient`, then through every completed,
  settled period.
* **Claiming:** a period is claimed with create-if-absent, so it runs exactly once even when two runs happen
  together.
* **Failures:** a failed attempt is retried after 5, 10, 20, 40 minutes… (at most 6 hours). After
  `REPORTS_MAX_ATTEMPTS` the report is marked `failed`.
* **Other states:**
  * a stalled run is re-claimed after a 15-minute lease;
  * a period with no data becomes `skipped_no_data`, with no PDF.
* **Audit:** every step is recorded in `events`. Logs never contain health values.

### 6.6 Delivery and authorization (`access.py`)

* **Delivery:** when a report is generated, it is delivered to the doctor **currently linked** to the patient
  whose link existed at generation time (`linkedAt <= generatedAt`). Doctors are found through
  `conversations where patientUid ==`, then checked against `doctors/{d}/patients/{p}`. A patient has at most
  one doctor (a second is refused when linking), so in practice this is one doctor; the report code itself
  still handles a list.
  * Each delivery `deliveries/{doctorUid}` stores the link's number `linkSeq`.
  * Each delivery is create-if-absent, so nothing is delivered twice.
* **Doctor access**, checked on **every request** against current data. All three must hold:
  1. the doctor is linked now;
  2. a delivery exists;
  3. `delivery.linkSeq == link.seq` (the same link it was delivered under).
* **Unlink** (the patient's **Unlink Doctor** button, or `link_patient.py --remove`): the link document is
  deleted, so the doctor immediately loses every report of that patient (404). The conversation is marked
  `unlinkedAt`. Nothing is deleted.
* **Relink:** the doctor gets a new `seq`, so old deliveries never match again. The doctor receives only reports
  generated after the new link.
* **Patient access:** always to their own `ready` reports, with or without a doctor.
* A report the caller may not read answers 404, the same as one that does not exist.
* **No public or signed URL exists.** Every PDF is served with `Cache-Control: no-store` and
  `X-Content-Type-Options: nosniff`. Opening a PDF is recorded in the audit trail (`viewed` / `downloaded`).
* The earlier "consent / sharing switch" design was **removed** (`consent.py` deleted, the
  `/me/report-sharing` endpoints removed). Any old `patients/{uid}/reportSharing` documents in Firestore are no
  longer read.

### 6.7 Test mode (`TestReportJob`, `scripts/run_test_reports.py`)

* A 30-minute cycle (slots at :00 and :30 UTC). Ids look like `test_{uid}_{YYYYMMDDTHHMM}`.
* Test reports use a separate collection, `testHealthReports`. The window is the last 14 local days up to now.
* They are labelled TEST REPORT. Claim, retry and delivery work as for real reports, and patient alerts are never
  sent.
* **Safety gate:** the runner refuses to start unless `REPORTS_TEST_MODE=true` **and** either
  `FIRESTORE_EMULATOR_HOST` is set, or `--test-accounts` is given and the patient has `testAccount: true`. In the
  test-accounts case only doctors with `testAccount: true` receive test reports.
* It runs only while the command runs. Ctrl+C stops it; `--once` runs one cycle.

### 6.8 What is actually running

* **The job is scheduled on one computer only.** The Windows Task Scheduler query on 2026-12-16 found no
  "DMS Health Reports" task; the project owner reports that she has since created it on her laptop (hourly, see
  `backend/README.md`; not checked from this repository). It runs only while that laptop is on, there is no hosted
  scheduler, and `REPORTS_JOB_TOKEN` is empty, so the HTTP trigger is disabled.
* **Reports exist in the live Firebase project.** While removing a stray doctor account on 2026-12-19, a report
  delivery for the period starting 2026-11-27 was found there. How many reports exist, and whether all belong to
  test accounts, is **Unknown** (not inspected, to avoid touching production data).
* Delivery, access, unlink, relink and the newly-linked-doctor rule were verified:
  * by unit tests (fake Firestore);
  * by an **end-to-end run on the Firebase emulators**: link code created and redeemed through the real
    endpoints, test cycle run, the doctor downloaded the EN and AR PDFs through the authenticated API, and the
    unlink was checked. All 22 checks passed on 2026-12-15.

  This is **emulator evidence, not production evidence.**
* The patient's own unlink (`POST /me/doctor/unlink`) is covered by unit tests (`tests/test_patient_unlink.py`)
  and was tried by hand on a phone against the real Firebase project on 2026-12-19: unlink, the patient
  disappears from the doctor's dashboard, relink with a new code, the same conversation comes back. The 409
  refusal for a second doctor was **not** tried by hand (it needs a second doctor account).
