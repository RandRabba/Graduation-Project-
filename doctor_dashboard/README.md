# DMS — Doctor Dashboard (static frontend)

The Doctor Dashboard of the Diabetes Management System as plain **HTML, CSS and JavaScript**.
No PHP and no build step. It runs on local test data and is ready to be connected to a FastAPI backend later.
The Patient Interface is not part of this project.

## Run it

1. Open this `doctor_dashboard` folder in VS Code.
2. Right-click `index.html`, then **Open with Live Server**.

Any static web server works. Opening the files directly from disk (`file://`) does not: browsers block
JavaScript modules there, and the page says so.

After updating the code, hard-refresh the page (Ctrl+Shift+R): the browser can keep old JavaScript files.

Tests (Node 18 or later, nothing to install):

```
npm test
```

## Using the backend (doctor sign-in)

With the data source set to `api` the dashboard reads from the FastAPI backend instead of test data. Open any page
with `?data=api` (for example `index.html?data=api`): the tab remembers it, `?data=mock` goes back, and `js/config.js`
stays on `'mock'`, so there is nothing to put back before a commit (`dataSource` in `js/config.js` is only the default,
see `js/core/datasource.js`). In API mode
every page first asks the doctor to sign in (`login.html`, Firebase email and password, `js/data/auth.js`). The
sign-in lives in this browser tab (sessionStorage) and ends with **Sign out** in Profile > Security, or with
**Log out** in the sidebar, or when the tab closes. The default stays `'mock'`: then `login.html` shows only a
**Sign in** button and no account is needed. How to start the backend and what it answers today: `backend/README.md`.

Not connected yet (these fail or stay empty with the backend): consultations, prescriptions, instructions,
reports and reminders.

Chat works with the backend: **Chat** shows the conversation with each patient, shared with the Patient App
(**Profile > Care team > Chat with your doctor**). The doctor's reply is sent through the backend, the patient's
messages arrive from the app, and the page looks for new ones every 15 seconds (never while a reply is being typed).
Opening a conversation reviews its message notifications (`POST /patients/{id}/notifications/{nid}/ack`). Patient ids are the numbers the backend gives (1, 2, 3...).

Consultations and prescriptions work with the backend: **Document a consultation** saves the record through the
backend (`POST /patients/{id}/consultations`, private to the doctor), and when it changes the treatment the
prescriptions are sent to the Patient App (`POST /patients/{id}/prescriptions/sync`), where the patient sees them in
**Profile > Care team > My medications**. If that send fails the consultation is still saved and the page says so;
the **Send again** button on the **Medications** tab repeats it. In API mode the page shows only what the backend
returns, with no copy kept in the browser.

Medical instructions work with the backend too: the **Medical instruction** mode of the composer on a patient's
Communication tab stores the instruction through the backend (`POST /patients/{id}/instructions`), and the patient
sees it in **Profile > Care team > Doctor's instructions**. In API mode the page shows only what the backend returns,
with no copy kept in the browser.

SOS calls from the Patient App reach the dashboard (`GET /patients/{id}/sos`): each one is a critical notification
("SOS call from the patient") in the **Critical medical alerts** box of **Notifications**, with the patient's note and
whether a caregiver was notified or has seen it, and it counts in the bell. **Open** goes to the chat with that
patient and **Mark reviewed** records it (`POST /patients/{id}/notifications/sos-<unix ms>/ack`). The page does not
refresh by itself: a new SOS shows after reloading it (F5). Test data has no SOS calls.

When the patient deletes a critical reading they typed, its alert stays, labelled **"Patient deleted this reading"**
(Arabic: "حذف المريض هذه القراءة"), in **Notifications**, in the patient file and in the in-browser report
(`GET /patients/{id}/deleted-alerts`, normally through `GET /dashboard`). "Why this alert" then shows a sentence instead
of a table. The alert keeps its id, so one already reviewed stays reviewed. The deleted reading is not in the averages,
charts or status. Only critical alerts of typed readings from the last 10 days: a deleted Low or High reading still
takes its alert with it. If the list cannot be loaded, the normal alerts still show. Code: `js/core/notify.js`
`withDeletedAlerts`; tests: `tests/deleted-alerts.test.js`.

Link codes work with the backend: **Patients > Link a patient** asks the backend for a single-use code for one
patient. The patient types it in the Patient App (**Profile > Link with your doctor**), which sends it to the backend
with the patient's own sign-in, and the patient then appears in the list (reload the page). Scanning the QR code in
the app is not built yet; the code is typed. Without the backend, see "Testing the link flow without the backend" below.

## Health reports (PDF) from the backend

In the patient file, **Reports** tab, the section *Health reports (PDF)* lists the automatic 14-day reports the
backend delivered to this doctor (`GET /patients/{id}/reports`): period, creation date, **New** until opened, and
**Test report** for reports of the backend's test mode. **Open** shows the PDF in the page, **Download** saves it;
both fetch it with the doctor's token in the header (`js/data/http.js` `fetchPdf`, `Cache-Control: no-store`, never a
public link) in the dashboard's language, and mark the report reviewed (`report-{id}` notification ack). When the
patient is no longer linked the backend answers 404 and the section empties. The in-browser weekly reports below it
are unchanged. Demo data has no PDF reports. Code: `js/ui/health-reports.js`; tests: `tests/health-reports.test.js`.

## Pages

| Page | File | Script |
|---|---|---|
| Home: four counts; patient list with tabs All Patients (always the default) / Critical / Abnormal / Normal, Sort By Name / Reading / Time / Date (latest reading), and name search (`?sort=&q=`); rows tinted by status | `index.html` | `js/pages/home.js` |
| Patients: one structured table (Patient · Age · Diabetes type · Status · Latest glucose · Last updated · View patient), search, status filter, sort by clinical priority or last updated; a compact labelled list on small screens | `patients.html` | `js/pages/patients.js` |
| Patient file (`?id=`): Overview (open consultation requests at the top), Glucose Monitoring, Nutrition (per meal), Medications, Consultations, Reports; alert review with `&alert=` | `patient.html` | `js/pages/patient.js` |
| Consultation form (`?id=`): initial face-to-face consultation, follow-ups, the only place treatment changes | `consultation.html` | `js/pages/consultation.js` |
| Statistics (last 14 days, shown on the page): Patient overview (Total / Normal / Abnormal / Critical), Glucose analytics (status distribution, glucose overview, comparison with the previous 14 days), Patients table; a row opens one patient (`?p=id`) | `statistics.html` | `js/pages/statistics.js` |
| Monitoring (from the patient file, not in the sidebar): glucose with meals, doses, consultations; daily trend panels; patterns (`?p=&r=24h…&src=&day=`) | `glucose.html` | `js/pages/glucose.js` |
| Nutrition (from the patient file, not in the sidebar): carbohydrate/calorie trends, meal impact, meal log | `meals.html` | `js/pages/meals.js` |
| Reports, report detail with print / PDF (`?p=&r=`; worked out in the browser, opening one sends nothing; a report-specific error with Retry if the data cannot load) | `reports.html` | `js/pages/reports.js` |
| Chat: conversation list (newest first, unanswered counts, search); no conversation opens by itself (`?p=` opens one); one pane at a time with Back on small screens. Also the chat icon beside the bell in the top bar | `chat.html` | `js/pages/chat.js` |
| Reminders (medication reminders come from prescriptions; a row opens its details; types include Appointment) | `reminders.html` | `js/pages/reminders.js` |
| Notifications: one list of unreviewed notifications (critical first); reviewed ones move to the Archive; `alerts.html` redirects here | `notifications.html` | `js/pages/notifications.js` |
| Profile | `profile.html` | `js/pages/profile.js` |
| Sign in (mock mode: a Sign in button; with the backend: email and password) | `login.html` | `js/pages/login.js` |

## Structure

```
js/
├── config.js              data source (mock / api), API URL, Test Mode on/off
├── core/                  pure logic, no DOM, unit-tested
│   ├── clinical.js        classification, TIR, status, alerts (one per episode), reports
│   ├── protocols.js       Type 1 / Type 2 monitoring protocols (DRAFT defaults, need clinical approval)
│   ├── medications.js     prescriptions rebuilt from consultations, doses, adherence, Patient App sync payload
│   ├── analytics.js       daily/weekly series, 24-hour profile, meal impact, patterns, intervention flags
│   ├── notify.js          notifications of every kind with stable ids
│   ├── record.js          consultation vocabulary (labs, conditions, visit kinds), BMI
│   ├── weights.js         the patient's body weights from the Patient App (Mi Smart Scale 2 or manual)
│   ├── population.js      Statistics overview numbers (status counts, glucose overview, change vs previous period)
│   └── i18n.js, theme.js, storage.js, time.js, dom.js
├── data/
│   ├── api.js             the only data module pages use (enrichment is the same for mock and API data)
│   ├── http.js            FastAPI client + the list of expected endpoints and data shapes
│   ├── auth.js            doctor sign-in with the backend (Firebase email + password, token for http.js)
│   └── mock/                 TEST DATA ONLY: demo-patients.js (default demo: Sobhi, Soso, Fofo),
│                             sample-data.js (detailed single-patient scenarios for development and tests)
├── ui/                    layout (persistent shell: sidebar and top bar drawn first, content loads in place),
│                          components (incl. backLink / emptyState / errorState), charts.js, clinical-ui.js,
│                          patient-table.js (the structured patient table of Patients and Statistics),
│                          weight-card.js (the Overview's Weight section; liveWeights keeps it up to date)
└── pages/                 one script per page
```

## Clinical rules in the frontend

- **Statistics** (`core/population.js`, `core/analytics.js`): the status tiles are the current population;
  unclassified patients are counted separately. The glucose overview counts every reading of the last 14 days, each
  against its patient's own targets (not sensor time in range); the comparison uses the 14 days before. A section
  without data shows its own empty state; no number is filled in.
- **Weight** (patient file): read fresh from `GET /patients/{id}/weights` when the file opens, when the doctor returns
  to the tab or window, every 60 seconds while it is visible, and on Refresh. A failed refresh keeps the last weights
  with a note; a 404 (no longer linked) clears the section.
- **Status is always calculated** from the readings (last 14 days) unless the backend sends one, and the page
  says which ("Calculated from readings · last 14 days"). Test Mode never sets a status by hand.
- **Treatment changes only in a consultation.** Each consultation holds medication actions
  (start / change / stop / continue, each with a reason); prescriptions are rebuilt from them, so every
  version keeps its consultation, reason and the version it replaced. Records are not edited afterwards.
- **Awaiting initial consultation** until the first (face-to-face) consultation is documented: the type is
  self-reported, default targets apply, no treatment.
- **Diabetes type matters**: the consultation sets the type, the protocol and optional individual targets.
  Protocols in `core/protocols.js` are drafts (`reviewed: false`) and the UI says so until approved.
- **Monitoring never changes treatment.** Patterns and flags are labelled as associations for clinical review.
- Glucose alerts are one per episode of consecutive abnormal sensor readings, not one per reading.

## Test data and Test Mode

- Three fictional test patients (`js/data/mock/demo-patients.js`, ids 1–3):
  **Sobhi** (صبحي, Critical) — his complete original record from `sample-data.js` (scenario `all`), unchanged:
  3 weeks of readings and meals, 4 consultations, prescriptions and doses, instructions, messages, requests,
  reminders and 2 health reports. **Soso** (سوسو, Normal) and **Fofo** (فوفو, Abnormal) — kept minimal: 16 days of
  hourly sensor readings, meals on the last 3 days, awaiting their initial consultation (so no prescriptions yet).
  Test data is loaded only when `dataSource: 'mock'` and `testMode: true` in `js/config.js`. Real (API) data never mixes with it.
- No status is set by hand: statuses, alerts, notifications and reports are calculated from the data with the
  normal rules, and the unit tests check the result (and that Sobhi is identical to the original record).
- Reports follow the generation rule: the first one 14 days after the first reading, then weekly. Sobhi has 2
  (first + weekly), Soso and Fofo 1 each (their data starts 16 days ago).
- Notifications are generated normally (Sobhi's history produces about 40). The demo also carries the review
  state, like the backend will (`demoReviewed`): everything is already reviewed except 2 open items, Sobhi's latest
  critical glucose alert and his urgent appointment request. Anything the doctor does in the session creates new,
  unreviewed notifications as usual.
- The interface has no scenario selector, warning banner or test-data indicator: no visible text mentions test
  data. A fourth test patient, **Lulu** (لولو, id 4), is registered but not linked, so the dashboard hides her
  until a link code is redeemed (see "Testing the link flow without the backend").
- For development, `?demo=` on any page URL switches to a detailed single-patient scenario of
  `sample-data.js` (Sobhi only, 3 weeks, used by the unit tests): `all` (Normal → Abnormal → Critical),
  `ok`, `ctrl`, `crit` or `new`; `?demo=demo` returns to the three demo patients. The choice lasts for the tab's session.
- What you do with sample data (consultations, reviews, messages, reminders) lasts for the browser tab's
  session; switching the scenario clears it. Language, appearance and the profile stay in `localStorage`.

## Testing the link flow without the backend

Only patients linked through a code appear in the dashboard (`js/core/linking.js`). In mock mode, with no Patient
App, a code can be redeemed from the browser console:

1. My Patients → **Link a patient** → **Generate code**.
2. In the console: `dmsLinkNext('DMS-XXXX-XXXX-XX')` (or `dmsLinkNext()` for the newest pending code). The code
   becomes *Used*, the next unlinked test patient is linked, and an open My Patients page refreshes; the patient
   shows "Awaiting initial consultation". `dmsLinkNext` does not exist in API mode.

Reset: remove `dms-linked` and `dms-link-codes` from the browser's localStorage.

## Arabic and right-to-left

- Arabic sets `dir="rtl"` on the page (`boot.js`); layout uses logical CSS properties, so the sidebar, cards,
  tables, forms and drawers mirror automatically. Charts keep time running left to right in both languages.
- Mixed text is handled in one place, `core/i18n.js`: in Arabic, `t()` and `ldate()` isolate numbers, units,
  abbreviations and English names ("318 mg/dL", "HbA1c", "70–180") so they never reorder, and dates use
  Arabic order ("7 نوفمبر 2026"). Use `iso()` for pieces built outside `t()` (e.g. a drug name and its dose),
  `.qty` for a number followed by its unit, and `auto()` (components) for text typed by people.
- Do not put `dir="auto"` on text produced by `t()`/`ldate()`: automatic direction ignores isolated text.
- Status terms: Normal = طبيعي, Abnormal = غير طبيعي (outside the target range without reaching the critical level; the
  internal value stays `ctrl`), Critical = حرج. A single reading of 181–250 is labelled Above target = أعلى من الهدف.

## Not available yet

- Scanning the link code's QR in the Patient App (the code can be typed there).
- Storing the doctor's profile on the backend (`PUT /doctor` does not exist; the profile stays in this browser).
- Clinically approved protocols (`GET /protocols` does not exist); the bundled ones are drafts.
- None of the dashboard's patterns or flags is clinical decision support; they summarize recorded data.

## Connecting FastAPI later

1. Implement the endpoints listed at the top of `js/data/http.js` (same shapes as the mock data, Unix seconds).
2. In `js/config.js`, set `dataSource: 'api'` and `apiBaseUrl`.

Pages don't change: `js/data/api.js` loads from the API and applies the same enrichment.

## Tests

`npm test` runs the unit tests (clinical rules, medication history, protocols, analytics, notifications and
the consistency of every Test Mode scenario).
