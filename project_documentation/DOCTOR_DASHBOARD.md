# Doctor Dashboard (`doctor_dashboard/`)

A static website: HTML pages, one CSS file (`assets/css/style.css`) and JavaScript ES modules. It has no
framework and no build step. Serve the folder with any static server (for example VS Code Live Server on port
5500, which the backend's CORS list allows). Languages: English and Arabic (RTL) (`js/i18n/en.js`,
`js/i18n/ar.js`).

## 1. Data modes (`js/config.js`, `js/core/datasource.js`)

* **`api` (the default):** real data from the FastAPI backend at `CONFIG.apiBaseUrl` =
  `http://127.0.0.1:8000/api/v1`. This address is hard-coded in `config.js`. The doctor must sign in.
* **`mock`:** opened with `?data=mock` (the tab remembers it; `?data=api` switches back). Demo patients come from
  `js/data/mock/`, and nothing is sent anywhere. A "Demo data" tag is shown.

Every page reads data only through `js/data/api.js`. In API mode `api.js` calls `js/data/http.js`, which adds
`Authorization: Bearer <Firebase ID token>`. A 401 answer signs the doctor out and redirects to login.

`js/data/cache.js` keeps the loaded page data in `sessionStorage` for at most 30 seconds, for the same tab and the
same doctor uid. SOS calls, the Notifications page and health reports are always read fresh, and every write
clears the cache.

## 2. Doctor authentication (`js/data/auth.js`, `js/pages/login.js`)

* `login.html` posts email and password to Firebase's public REST endpoint
  `identitytoolkit.googleapis.com/v1/accounts:signInWithPassword`. The ID and refresh tokens are kept in
  `sessionStorage` (this tab only) and refreshed through `securetoken.googleapis.com`.
* The dashboard then calls `GET /doctor`. The backend checks the token and that `users/{uid}.role == 'doctor'`;
  otherwise it answers 403.
* Doctor accounts exist only if created with `backend/scripts/make_doctor.py`.

## 3. User journey: from login to a patient's information

1. Open any page. Without a token the browser goes to `login.html?next=…`.
2. Sign in. The dashboard returns to the requested page (default `index.html`, Home).
3. `loadFromApi()` (`http.js`) loads, in parallel:
   * `GET /doctor` and `GET /patients`;
   * for every linked patient: `readings`, `meals` (always empty), `consultations`, `doses`, `requests` (always
     empty), `instructions`, `chat`, `sos` and `weights`;
   * `GET /reminders`.

   If one request fails, the whole page load fails (weights are the exception: they may fail per patient).
4. `api.js` "enriches" each patient in the browser: clinical status from readings and targets (`core/clinical.js`),
   alerts, treatment regimen from consultations (`core/medications.js`), notifications (`core/notify.js`),
   flags, and the in-browser weekly reports (`autoReports`).
5. **Home** (`index.html`) shows counts and a patient list with status tabs and sorting. **My Patients**
   (`patients.html`) shows searchable patient cards and the **Link a patient** panel.
6. Clicking a patient opens `patient.html?id=<number>`. The number is the per-doctor `seq`.

## 4. Pages

| Page | File | What it does | Backend data in API mode |
|---|---|---|---|
| Home | `index.html` / `pages/home.js` | Counts and the prioritised patient list | `/patients` + per-patient data |
| My Patients | `patients.html` / `pages/patients.js` | Patient directory; **create, list and cancel link codes** | `/patients`, `/doctor/link-codes` |
| Patient file | `patient.html` / `pages/patient.js` | Tabs: Overview (with weight card and SOS), Glucose Monitoring, Nutrition, Medications, Consultations, **Reports** | all per-patient routes |
| Glucose Monitoring | `glucose.html` | Standalone version of the monitoring tab, plus a clinic-wide list | readings |
| Nutrition | `meals.html` | Standalone nutrition view | meals (**always empty in API mode**) |
| Statistics | `statistics.html` | Population and per-patient statistics over a fixed period | readings, doses, consultations |
| Reports (in-browser) | `reports.html` | Weekly glucose reports **calculated in the browser** (first after 14 days, then weekly), printable | readings, doses, consultations |
| Notifications | `notifications.html` (`alerts.html` only redirects here) | Unreviewed notifications, then an archive | computed in the browser; review → `POST /patients/{n}/notifications/{nid}/ack` |
| Chat | `chat.html` | Messages and medical instructions per patient | `/patients/{n}/chat`, `/instructions` |
| Reminders | `reminders.html` | Patient, system and doctor reminders; add and delete the doctor's own | `/reminders`, `POST`/`DELETE /patients/{n}/reminders` |
| Consultation | `consultation.html` | Document a consultation; the only place medication changes; drafts in `localStorage` | `POST /patients/{n}/consultations`, then `POST /prescriptions/sync` |
| Profile | `profile.html` | Name and email read-only from `/doctor`; other fields (photo, hospital, preferences) **saved only in this browser** | `/doctor` |

## 5. Patient linking and link codes

* In My Patients › Link a patient, the doctor enters a label (a private note) and gets a code
  `DMS-XXXX-XXXX-XX` (`POST /doctor/link-codes`).
  * Codes are single-use, for one patient, and never expire.
  * A pending code can be cancelled (`DELETE`).
  * A doctor can hold at most 50 pending codes.
* The patient types the code in the Patient App. A patient appears in the dashboard only after redeeming
  (`core/linking.js`: "a patient without linkedAt is never shown").
* **Unlinking: there is no UI** in the dashboard (nor in the Patient App). The only way is the admin script
  `python -m scripts.link_patient <doctorEmail> <patientEmail> --remove`. After an unlink, every per-patient
  route answers 404, so the patient disappears from the dashboard.

## 6. Health reports (PDF) — `js/ui/health-reports.js`

The dashboard has two different "reports" features:

1. **In-browser weekly reports** (older): `reports.html` and the list at the bottom of the Reports tab.
   * They are calculated in the browser from the loaded data and printed with the browser.
   * They are not stored anywhere.
   * Their "seen" state is saved locally and, in API mode, sent to `POST /patients/{n}/reports/{rid}/seen`.
     **The backend has no such route** (see Known bugs in `FEATURE_STATUS_AND_TESTING.md`).
2. **Automatic 14-day PDF reports from the backend** (new): the section "Health reports (PDF)" at the top of the
   patient file's Reports tab.
   * List: `GET /patients/{n}/reports`, which returns `[{id, patientId, firstDay, lastDay, generatedAt,
     deliveredAt, reviewed, test}]`.
   * Each row shows the period, the creation date, a **New** badge (not yet reviewed) and a **Test report**
     badge. The Reports tab label shows "N new".
   * **Open** previews the PDF in an `<iframe>` on the page. **Download** saves it as
     `health-report-<first>-<last>.pdf` (or `test-report-…`).
   * The PDF is fetched with `fetch` and the token in the **header**, with `cache: 'no-store'`. The response must
     start with `%PDF-`. It is shown through a temporary `blob:` URL, revoked when another report opens or the page
     closes. No public link exists.
   * The PDF comes in the dashboard's language (`?lang=en|ar`).
   * Opening or downloading marks the report reviewed via
     `POST /patients/{n}/notifications/report-{id}/ack`.
   * A 404 (for example after an unlink) shows "no longer available" and reloads the list, which is then empty.
   * In mock mode the section only says the backend is needed.

Authorization is enforced by the backend on every request (see `BACKEND_AND_FIREBASE.md` §5).

## 7. Clinical features

* Consultations are stored by the backend under `doctors/{d}/patients/{p}/consultations`.
  * Kinds: initial, follow-up, urgent.
  * Each records history, exam, diagnosis, labs, protocol, targets, medication actions, plan and follow-up.
  * Records are never edited afterwards.
* The medication regimen is derived in the browser from consultations, then synced to the Patient App
  (`prescriptions/sync`).
* Adherence comes from `GET /patients/{n}/doses`.
* Medical instructions and chat use `conversations/{d}_{p}`.
* Doctor reminders are written to `patients/{p}/reminders` with `source:'doctor'`.
* A weight card is shown (`GET /weights`): latest weight, BMI, change and trend.
* SOS calls (`GET /sos`) appear as critical notifications.
* Protocols (`core/protocols.js`) are bundled **drafts**. There is no backend `/protocols` route.
* The clinical status and patterns are rule-based summaries, not decision support (stated in the README).

## 8. Tests

`npm test` runs 23 `node:test` files: **307 tests, all passing** (re-run 2026-12-16). The tests use a fake `fetch`
and fake storage; there are no browser tests. The new health-reports UI was **not opened in a real browser**
during this work.

## 9. Documentation drift

`doctor_dashboard/README.md`, section "Not functional yet (needs the FastAPI backend)", still lists the
synchronisation of prescriptions, instructions, messages, readings, dose logs and storing consultations. These are
**now implemented through the backend**. The section is out of date; meals, consultation requests, protocols and
QR scanning are still missing.
