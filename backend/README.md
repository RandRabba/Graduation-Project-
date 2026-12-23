# DMS backend (FastAPI)

The doctor's API. The patient and caregiver apps talk to Firestore directly
(`firebase/firestore.rules` is their permission system). Doctors cannot, so the
dashboard calls this server, which checks who is asking and then reads
Firestore with the Admin SDK.

```
Authorization: Bearer <Firebase ID token>   ->   verified in app/auth
users/{uid}.role == "doctor"                 ->   require_doctor
doctors/{doctorUid}/patients/{patientUid}    ->   only the doctor's own patients (app/access)
```

## Doses and adherence

A prescription says "08:00 and 19:00 every day", so the backend works out the schedule itself
(`app/services/dose_service.py`): every time of every prescription version, from the consultation that started it
until the next version of the same medicine, its end day or the stop. The Patient App only records what the patient
did: **My medications > Today's doses** marks a dose as taken in `patients/{uid}/doses` (one document per dose,
named `{versionId}_{day}_{time}`). `GET /patients/{id}/doses` puts the two together for the dashboard's adherence.

- A dose later today is not listed yet. One the patient has not marked counts as **missed** only 3 hours after its
  time, so 08:05 is not a missed dose. A medicine "as needed" has no schedule; a weekly one is due on the weekday it
  started.
- Times are read in `CLINIC_TIMEZONE` (default `Asia/Hebron`, set it in `.env` for another clinic). The log says the
  day and the clock time of the dose, not an absolute moment, so a patient whose phone is in another time zone still
  matches. On Windows the zone names need the `tzdata` package (in `requirements.txt`, so run
  `pip install -r requirements.txt` after updating); without it UTC is used and a warning is logged.
- A dose whose patient has no prescriptions yet is `[]`, like before.
- Each prescription version stores `startAt`, the moment of the consultation that started it (set when the dashboard
  sends it). The Patient App uses it to hide the doses of the first day that were due before the consultation.
  Versions sent before this existed get it when the doctor presses **Send again** on the Medications tab.

## Run

```
cd backend
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

It needs the service-account key at `backend/secrets/firebase-service-account.json`
(git-ignored; never share or commit it). Swagger: http://127.0.0.1:8000/docs

## Endpoints (`/api/v1`, doctor token required unless noted)

| Method and path | Answer |
|---|---|
| `GET /me` (any signed-in account) | `{uid, email, role, name}` |
| `GET /doctor` | `{id, name, email}` |
| `GET /patients` | `{"1": {name, age, sex, reportedType, linkedAt}, "2": ...}` keyed by the patient's number |
| `GET /patients/{id}/readings?limit=500&since=<unix s>` | `[{id, v, at, src: cgm\|manual, type: FBS\|RBS\|PPBS}]`, newest first |
| `GET /patients/{id}/weights?limit=200&since=<unix s>` | `[{id, kg, heightCm, bmi, at, src: mi_scale_2\|manual}]`, newest first: the body weights the Patient App stored (`patients/{uid}/weights`, from the Mi Smart Scale 2 or typed in). `heightCm` is the height given with that reading and `bmi` is worked out from it (both null without a height). Doctors only, linked patients only; caregivers never see weights |
| `GET /patients/{id}/sos?limit=50` | `[{id, at, note, notified, seen}]` newest first: the SOS calls the patient sent (the `emergency` alerts of `patients/{uid}/alerts`). `id` is `sos-<unix ms>`, `at` is Unix seconds, `note` is what the patient wrote (may be empty), `notified` is whether a caregiver was told, and `seen` whether that caregiver has opened it (read from `caregiverNotifications/{uid}_{id}`) |
| `GET /patients/{id}/deleted-alerts?limit=50` | `[{id, v, at, type: critical_low\|critical_high}]` newest first: the critical glucose alerts whose reading the patient deleted (the Patient App keeps the alert in `patients/{uid}/alerts`). "Deleted" means `patients/{uid}/readings/{id}` no longer exists. `id` is the deleted reading's id, `v` is mg/dL and `at` is when the reading was taken. Only readings the patient typed in (ids starting with `manual-`: never the simulator's or an unknown origin) and only the last 10 days. An alert without a glucose value or reading time is skipped |
| `GET /dashboard` | everything a dashboard page needs for all linked patients in one answer; each per-patient part is `{"1": [...], "2": [...]}`, the same as its separate route. `deletedAlerts` holds the `deleted-alerts` lists; it is `null` for a patient whose list could not be read (the error is logged and the rest still loads, as for `weights`). The separate `deleted-alerts` route fails normally |
| `GET /patients/{id}/{meals,requests}` | `[]` for now: not stored anywhere yet, but the dashboard asks for them on load |
| `POST /patients/{id}/reminders` body `{type: glu\|meal\|appt\|custom, title, at, rep: once\|daily\|weekly, notes?}` | `201 {id, pid, type, title, at, rep, src: "doctor", st: "up", notes?}`: a reminder for a linked patient (see Reminders). `title` 1 to 120 characters, `at` Unix seconds in the future, `notes` up to 500 characters; other fields are ignored |
| `GET /reminders` | `[{id, pid, type, title, at, rep, src: "doctor", st: up\|done\|missed, notes?}]` soonest first: the reminders this doctor set, for the patients linked now (at most 100 per patient) |
| `DELETE /patients/{id}/reminders/{reminderId}` | `204`: deletes one of this doctor's own reminders; the patient's own or another doctor's answer `404` |
| `GET /patients/{id}/doses?days=30` | `[{rx, ver, at, slot, taken}, ...]` oldest first: the doses that were due in the last `days` days (1 to 90) and whether the patient marked each as taken (see Doses and adherence) |
| `GET /patients/{id}/chat?limit=200` | `[["doctor"\|"patient", text, at], ...]` oldest first: the conversation with this patient (see Chat) |
| `POST /patients/{id}/chat` body `{text}` | `201 ["doctor", text, at]`: the doctor writes to the patient (1 to 2000 characters) |
| `GET /patients/{id}/consultations?limit=500` | `[{id, at, kind, mode, ...}, ...]` oldest first: this doctor's consultations with the patient, as the dashboard saved them (see Consultations and prescriptions) |
| `POST /patients/{id}/consultations` body: the consultation | `201 {id, ...}`: saves it (private to the doctor) and answers with the stored record and its new `id` |
| `POST /patients/{id}/prescriptions/sync` body: one prescription or a list (at most 200), the dashboard's `syncPayload` | `200 {synced: n}`: copies the prescription versions where the Patient App reads them; a version sent again replaces the stored one |
| `GET /patients/{id}/instructions?limit=200` | `[[text, at], ...]` newest first: this doctor's medical instructions to the patient |
| `POST /patients/{id}/instructions` body `{text}` | `201 [text, at]`: the doctor gives the patient an instruction (1 to 2000 characters); the Patient App shows it |
| `POST /patients/{id}/notifications/{nid}/ack` | `204`; records that the doctor reviewed a notification (opening a conversation reviews its messages) |
| `POST /doctor/link-codes` body `{label}` | `201 {id, label, code, at, st: "pending", usedAt: null}`: a new single-use code for one patient (at most 50 unused: more is 409) |
| `GET /doctor/link-codes` | this doctor's codes, pending and used, newest first |
| `DELETE /doctor/link-codes/{id}` | `204`; cancels an unused code (404 unknown or not yours, 409 already used) |
| `POST /link-codes/redeem` body `{code}` (**patient** token) | `{alreadyLinked, doctorName}`: uses the code up and links this patient to the doctor; `409` `already_linked_to_another_doctor` when the patient already has a different doctor (the code stays pending) |
| `POST /me/doctor/unlink` (**patient** token) | `{unlinked: n}`; always `200`, repeating it is safe: deletes the patient's link (the doctor then gets `404` for this patient) and marks the conversation `unlinkedAt`; nothing else is deleted |
| `PUT /me/devices` body `{token, lang, platform}`, `POST /me/devices/remove` body `{token}` (**patient** token) | `204`; this phone starts / stops getting the patient's push notifications |

**Cost of `deletedAlerts`.** It adds a few Firestore reads per dashboard load. For each linked patient: one read per
stored alert of the last 10 days (at most the newest 500), plus one read per critical `manual-` alert to check whether
its reading still exists.

**Patient numbers.** `{id}` is a small whole number (1, 2, 3...) that belongs to
the calling doctor, not the patient's Firebase uid: the dashboard uses whole
numbers as ids everywhere. `scripts/link_patient` hands out the next number
(never reusing one after an unlink) and keeps it in
`doctors/{doctorUid}/patients/{uid}.seq`. Links made before numbers existed get
theirs the first time the doctor's patients are listed.

A number that is not the calling doctor's answers **404**, the same as a patient
that does not exist. No token: 401. A patient or caregiver token on a doctor
route: 403. Patient type codes from the app (`type1`, `type2`...) are sent as
`Type 1`, `Type 2`... as the dashboard names them.

Shapes follow `doctor_dashboard/js/data/http.js`. Times are Unix seconds.

## Link codes

The doctor makes a code in the dashboard (**Patients > Link a patient**), the patient redeems it, and the patient
joins that doctor's list with the next number. Codes look like `DMS-2345-6789-AB`, work **once**, for one account,
and never expire (the doctor can cancel an unused one). They live in `linkCodes/{code}`, which the Firestore rules
never match, so apps cannot read them; only this server can.

- A wrong, used or cancelled code all answer the same `404`. After 5 wrong codes in 15 minutes an account is
  answered `429` until the oldest wrong attempt is 15 minutes old (kept in memory per server process; a hosted
  deployment should also limit requests per IP address).
- Only a **patient** token may redeem (doctor and caregiver tokens: 403). Typing is forgiving: `dms 2345 6789 ab` works.
- If the link cannot be stored, the code is given back so the patient can try again.
- **One doctor per patient.** A valid code of a different doctor, for a patient who already has one, answers `409`
  `already_linked_to_another_doctor` (the code stays pending and the attempt is not counted as a wrong code).
  `scripts/link_patient` refuses it too. The patient ends a link from the app (**Unlink Doctor**, which calls
  `POST /me/doctor/unlink`) or the admin runs `scripts/link_patient --remove`; both leave the same state (see
  `app/services/patient_links.py`). The conversation is kept and marked `unlinkedAt`; linking the same doctor
  again reuses it.

The Patient App has the screen for it (**Profile > Link with your doctor**). To try the endpoint without the app, use
Swagger: make a code in the dashboard, run `python -m scripts.get_token patient@example.com`, **Authorize** with that
token and call `POST /api/v1/link-codes/redeem` with `{"code": "DMS-..."}`. Reload the dashboard: the patient is there.

The Patient App on Chrome runs on a different port each time, so `CORS_ORIGIN_REGEX` lets any port of `localhost` /
`127.0.0.1` call the API (a hosted server should set it empty and list its real addresses in `CORS_ORIGINS`).

## Chat

The conversation of one doctor and one patient is in Firestore, `conversations/{doctorUid}_{patientUid}` and its
`messages` (see `firebase/README.md`). The **doctor** reads and writes it here, with the doctor's token. The
**patient** reads it and writes their own messages straight from the Patient App, with the patient's own token,
under the rules in `firebase/firestore.rules` (only while still linked to that doctor). Nothing is polled here: the
dashboard's Chat page reloads every 15 seconds in API mode, and the app polls every 5 seconds.

The conversation document is made when the patient redeems a code (and by `scripts/link_patient`); for a link made
before chat existed, the first `GET /patients/{id}/chat` makes it. The Patient App finds its doctor through it.
**Deploy the rules after updating** (`firebase deploy --only firestore`, from the `firebase` folder), or the Patient
App cannot read or write the chat.

The doctor's **medical instructions** are in the same conversation, `conversations/{id}/instructions`. Only this
backend writes them; the patient reads them in **Profile > Care team > Doctor's instructions** (not behind the paid
chat). A patient who relinks with the same doctor keeps the history.

## Consultations and prescriptions

A **consultation** is the doctor's own record (complaint, examination, diagnosis, plan, medication actions...). The
dashboard saves it with `POST /patients/{id}/consultations`; it is stored under the admin-only `doctors/...` tree,
so no app, the patient's included, can read it. Its fields are checked where the dashboard depends on them (the
time, the medication actions, text lengths, at most 200,000 characters in all, no list inside a list) and what
else it sends is kept as it came.

The **prescriptions** are not stored by the consultation. The dashboard works them out of the consultations (the
same `deriveRegimen` it shows in **Medications**, so a changed dose is a new version and the old one stays) and sends
them to `POST /patients/{id}/prescriptions/sync` after every consultation that changes the treatment, and from the
**Send again** button of the Medications tab. The backend copies them to `conversations/{id}/prescriptions`, one
document per version, where the Patient App reads them (**Profile > Care team > My medications**). The doctor's
consultation is never copied there. **Deploy the rules after updating** (`firebase deploy --only firestore`).

## Create a doctor and try the API

Create the doctor, link a patient, get a token (each prompts for what it needs):

```
python -m scripts.make_doctor roa@example.com "Dr. Roa Daraghmeh"
python -m scripts.link_patient roa@example.com patient1@example.com
python -m scripts.get_token roa@example.com
```

`get_token` needs `FIREBASE_WEB_API_KEY` in `backend/.env`: the web `apiKey`
from `patient_interface/lib/firebase_options.dart`. In Swagger press
**Authorize** and paste the token (it lasts one hour), then try `GET /me`,
`GET /patients` and `GET /patients/1/readings` (use a number from `/patients`).

## Health reports (automatic, every 14 days)

Code: `app/reports/` (periods, enrollment, collect, summary, pdf, store, access, job, `fonts/`),
`app/api/v1/reports.py`, `scripts/run_reports.py`, `scripts/run_test_reports.py`. Tests: `tests/test_reports_*.py`.

**What happens.** Every patient account with stored health data (a glucose reading, a weight or a dose marked as
taken) is enrolled automatically: the local day of the earliest stored record is the patient's anchor
(`reportEnrollment/{uid}`, written once, never moved). Periods are 14 local days (`CLINIC_TIMEZONE`) from the
anchor. When a period has ended **and** 3 more hours have passed (the dose grace: a 22:00 dose may still be marked
until 01:00), the job makes its report: a summary of the stored data only (a value is shown only with enough data;
missing data is listed) and two PDFs, English and Arabic, kept in private Firestore documents
(`healthReports/{patientUid}_{firstDay}`, PDFs in `pdfChunks_en` / `pdfChunks_ar`, 700 KB chunks, SHA-256 checked on
every read). A period without any health data is recorded as skipped: no PDF, no notification.

**The PDF** (A4, reportlab; IBM Plex Sans Arabic embedded, SIL OFL, `app/reports/fonts/OFL.txt`; Arabic shaped with
`arabic-reshaper` and ordered with `python-bidi`): DMS header, patient information (name, report reference, date of
birth and age, diabetes type, height, linked doctor, period, generation time, time zone; never a Firebase id),
summary tiles, blood glucose (count, lowest, highest, mean, ranges, by timing, daily chart), every reading in a table
that repeats its header on each page, weight and BMI (measured values and the calculated BMI marked as such, chart),
medications (dose, frequency and times, scheduled / taken / missed / adherence per medicine), patient notes, the
comparison with the previous period, factual observations (no diagnosis), the data not available, and a space for
the doctor's notes. A test report says TEST REPORT on every page.

**Delivery: the link is the authorization.** Redeeming the doctor's link code (`POST /link-codes/redeem`, the
Patient App says at that step that reports will be shared) is the only authorization: there is no other consent
step. A report goes automatically to the doctor linked to the patient when it is made (a patient has at most one); each delivery keeps the
link's number (`linkSeq`; a new link always gets a new number). A doctor can open a report only while **still
linked under that same link** (checked on each request): unlinking (the patient's **Unlink Doctor** button, or `python -m scripts.link_patient <doctor>
<patient> --remove`) hides every report from that doctor at once, and linking
again later does not bring back earlier reports. A doctor linked after a report was made never receives it. The
patient always keeps their reports, with or without a linked doctor. Nothing is deleted. (The `reportSharing`
documents of the earlier consent design, if any exist, are no longer read.)

**Reliability.** Exactly once: the report id is fixed per period and claimed with create-if-absent; deliveries and the
patient's alert are create-if-absent too. A failed attempt waits 5, 10, 20, 40 min... (at most 6 h) and the report
is marked `failed` after `REPORTS_MAX_ATTEMPTS` (5). A run after downtime makes every missed period, oldest first.
Every step is in the report's `events` (claimed, generated, skipped_no_data, attempt_failed, failed, delivered,
not_delivered, patient_alert, viewed, downloaded); logs carry ids and statuses only. Doctors are found through the
patient's conversations (one is made with every link); if making it failed when linking, the dashboard makes it on
its next load and delivery starts from the next run.

**Notifications.** In-app only. The patient's "report ready" alert (`patients/{uid}/alerts/report-{id}`) is written
when `REPORTS_PATIENT_ALERTS=true`: keep it `false` until the Patient App version that knows this alert type is
installed (the current app has no text for it). The dashboard lists received reports with `GET /reports`
(`reviewed` follows the existing `POST /patients/{n}/notifications/report-{id}/ack`). Push notifications are not
part of the reports. The only push this backend sends is the patient's "new message from your doctor" one, when the
doctor writes in the chat (`app/services/push.py`; switch it off with `PUSH_NOTIFICATIONS=false`).

**Endpoints** (`/api/v1`): patient: `GET /me/reports`, `GET /me/reports/{id}/pdf?lang=en|ar`; doctor:
`GET /reports`, `GET /patients/{n}/reports`, `GET /patients/{n}/reports/{id}/pdf?lang=en|ar`. Lists include test
reports with `"test": true`. A report the caller may not read answers 404. PDFs are sent with `Cache-Control: no-store`. `POST /internal/reports/run` (header
`X-Reports-Token`) is for a hosted scheduler and is disabled (404) unless `REPORTS_JOB_TOKEN` is set.

### Test mode: a TEST REPORT every 30 minutes (manual, off by default)

For trying reports end to end without waiting 14 days. Nothing is scheduled: it runs only while the command runs,
and stops with Ctrl+C (or `--once` for a single cycle). Each 30-minute cycle (:00 / :30 UTC) makes one report of the
last 14 local days up to now for **one** patient, labelled TEST REPORT, kept apart (`testHealthReports`, ids
`test_<uid>_<YYYYMMDDTHHMM>`), with the same claim / retry / delivery / access rules as real reports. The real job
never sees these reports and the production period stays 14 days.

It refuses to start unless `REPORTS_TEST_MODE=true` **and** either the Firestore emulator is used
(`FIRESTORE_EMULATOR_HOST`), or `--test-accounts` is given and the patient's `users` document has `testAccount: true`
(then only doctors with `testAccount: true` receive test reports; a real patient or doctor never does). Example on
the emulator (Command Prompt, backend folder):
```
set FIRESTORE_EMULATOR_HOST=127.0.0.1:8181
set REPORTS_TEST_MODE=true
python -m scripts.run_test_reports --patient-email test.patient@example.com          (Ctrl+C stops)
python -m scripts.run_test_reports --patient-email test.patient@example.com --once
```

### Running the job: Windows Task Scheduler (development)

The job is `python -m scripts.run_reports` (it does not need the API server). `scripts\run_reports.cmd` runs it from
the backend folder with `.venv` and appends to `logs\reports.log` (kept out of git).

**Limit:** it runs only while this computer is on, awake and signed in to the network. Missed hours are not lost: the
next run makes every period that became due meanwhile. For production use a managed scheduler (below).

1. Check it by hand first (writes nothing):
   ```
   python -m scripts.run_reports --dry-run
   ```
   It prints one JSON line; `due` lists the report ids that a real run would make now.
2. Create an hourly task (Command Prompt, from the `backend` folder; nothing is deployed):
   ```
   schtasks /Create /TN "DMS Health Reports" /SC HOURLY /MO 1 /TR "\"%CD%\scripts\run_reports.cmd\"" /RL LIMITED /F
   ```
   `%CD%` is replaced only by Command Prompt (`cmd`). In PowerShell it stays as the literal text and the task points
   at a wrong path: run the line in `cmd`, or write the full path of the `backend` folder instead of `%CD%`.
   In Task Scheduler (taskschd.msc), task properties: **Conditions**: untick "Start the task only if the computer is
   on AC power" for a laptop, and tick "Wake the computer to run this task" if wanted; **Settings**: tick "Run task as
   soon as possible after a scheduled start is missed" and "If the task is already running: Do not start a new
   instance".
3. Test it: `schtasks /Run /TN "DMS Health Reports"`, then read `logs\reports.log` and
   `schtasks /Query /TN "DMS Health Reports" /V /FO LIST` ("Last Result" 0 = success).
4. Remove it: `schtasks /Delete /TN "DMS Health Reports" /F`.

A real run (not `--dry-run`) writes reports to the Firebase project of `secrets/firebase-service-account.json`. To try
it without touching that project, start the Firestore emulator (`firebase emulators:start --only firestore` in
`firebase/`) and set `FIRESTORE_EMULATOR_HOST=127.0.0.1:8080` in the same Command Prompt before running the script.

### Production: Cloud Run + Cloud Scheduler (not set up)

Deploy the backend (or only the job, as a Cloud Run job) and let Cloud Scheduler call it every hour: either run the
job container, or `POST /api/v1/internal/reports/run` with the header `X-Reports-Token` set to `REPORTS_JOB_TOKEN`
(store it in Secret Manager). Both need billing on the Google Cloud project; the job code does not change.

## Tests

```
python -m pytest
```

They use an in-memory stand-in for Firestore and a fake token check: nothing
touches Firebase.

## Connecting the doctor dashboard

The dashboard (`doctor_dashboard/`) talks to this API when its data source is `api`
(`?data=api` in the URL, or `dataSource` in `doctor_dashboard/js/config.js`; the default stays
`'mock'`, its test data).
It has a sign-in page (`login.html`): the doctor signs in with the Firebase
email and password, and every request carries the ID token.

1. Start this server (`uvicorn app.main:app --reload`).
2. Open the dashboard with Live Server and add `?data=api` to any page, for example
   `http://127.0.0.1:5500/doctor_dashboard/index.html?data=api`. The tab remembers it
   (`?data=mock` goes back to the test data), so `config.js` stays on `'mock'` and there
   is nothing to put back before a commit. Port 5500 is allowed by default (any port of
   `localhost` / `127.0.0.1` is, see `CORS_ORIGIN_REGEX`).
3. Sign in as the doctor made with `scripts/make_doctor`.

What works: sign-in and sign-out, the doctor's patients, their readings and the
status and alerts the dashboard calculates from them. What does not exist yet,
so it fails or stays empty: consultations, prescriptions, instructions,
reports, and saving the doctor's profile (it stays in the browser).

### Reminders

A reminder the doctor sets is stored in `patients/{patientUid}/reminders`, the
collection the Patient App reads and schedules on the phone
(`patient_interface/lib/firestore_reminders.dart`), with exactly its fields:
`title`, `description` (the notes, or `''`), `category` (`glu` -> `glucose`,
`meal` -> `meal`, `appt` -> `appointment`, `custom` -> `general`), `dueAt`
(Timestamp), `repeat` (`once` -> `none`, `daily`, `weekly`), `enabled: true`,
`completed: false`, `source: "doctor"`, `assignedBy` (the doctor's name, or the
email without a name: the app shows it as "Doctor"), `createdAt` and `updatedAt`
(server times). One more field, `assignedByUid` (the doctor's uid, which the
app ignores), says which doctor set it, so a doctor lists and deletes only
their own. The patient must be linked to the doctor (otherwise `404`).
`scripts/link_patient` still links a patient straight from the terminal.
