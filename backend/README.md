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
| `GET /me/time-zone` (**patient** token) | `{timeZone, source: saved\|fallback, fallbackReason: not_set\|invalid_saved\|null}`: the zone used for this patient's local dates (see Patient time zone) |
| `PUT /me/time-zone` body `{timeZone}` (**patient** token) | the same answer: saves the patient's own IANA time zone in `users/{uid}.timeZone`; a name that is not in the IANA database is `422` and nothing changes |
| `GET /patients` | `{"1": {name, age, sex, reportedType, linkedAt}, "2": ...}` keyed by the patient's number |
| `GET /patients/{id}/readings?limit=500&since=<unix s>` | `[{id, v, at, src: cgm\|manual, type: FBS\|RBS\|PPBS}]`, newest first |
| `GET /patients/{id}/sos?limit=50` | `[{id, at, note, notified, seen}]` newest first: the SOS calls the patient sent (the `emergency` alerts of `patients/{uid}/alerts`). `id` is `sos-<unix ms>`, `at` is Unix seconds, `note` is what the patient wrote (may be empty), `notified` is whether a caregiver was told, and `seen` whether that caregiver has opened it (read from `caregiverNotifications/{uid}_{id}`) |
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
| `POST /link-codes/redeem` body `{code}` (**patient** token) | `{alreadyLinked, doctorName}`: uses the code up and links this patient to the doctor |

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

## Patient time zone

Every moment stays stored in UTC. A patient's **local date** (for example, which day a meal belongs to) is worked out
with the patient's IANA time zone, in `app/services/patient_time_zone.py`:

- The Patient App reads the phone's zone (`flutter_timezone`) after sign-in and, when it differs from the saved one,
  sends it to `PUT /me/time-zone` (`patient_interface/lib/time_zone_sync.dart`). Only the signed-in patient's own
  `users/{uid}.timeZone` (and `timeZoneUpdatedAt`) is written; there is no patient id in the request.
- A name is valid when it is a key of the IANA time zone database this server has (`tzdata`), spelled exactly:
  `Asia/Hebron` yes, `asia/hebron`, `+03:00` or `GMT+3` no (`Etc/GMT+3` is the IANA name).
- No saved zone (every profile made before this), or a saved value that is not valid (the app can also write
  `users/{uid}` straight to Firestore, so the stored value is checked again when read): the backend uses the temporary
  fallback **`Asia/Hebron`** and says so: `source: "fallback"` with `fallbackReason` `not_set` or `invalid_saved`.
  This fallback is fixed in the code and separate from `CLINIC_TIMEZONE`, which the dose schedule keeps using.
- `local_date(moment, zone)` converts a UTC moment to the local day with the zone's daylight-saving rules (00:30 in
  Hebron in July is 21:30 UTC the day before). `local_day_bounds(day, zone)` gives the UTC start and end of a local
  day, 23 or 25 hours long on the days the clocks change. A time without a time zone is refused, never guessed.
- Accepted names are `Area/Location` keys (`Asia/Hebron`, `Etc/GMT+3`) and `UTC`. The database's old one-word aliases
  (`EST`, `EET`, `CET`, `GMT`, `Zulu`...) are refused: they read as abbreviations, not as a place's zone.

### Meal time zone snapshot

Every confirmed meal keeps the zone it was confirmed in, so a later change of the patient's zone (travel) never moves
an older meal to another local day. `PUT /meals/analyses/{id}/confirmation` takes an optional `device_time_zone` (the
phone's IANA zone); the backend decides and stores `confirmation.time_zone` and `confirmation.time_zone_source`:

1. `device`: the phone's zone, when it is a valid IANA name;
2. `profile`: otherwise the patient's own saved `users/{uid}.timeZone`, when valid;
3. `fallback`: otherwise `Asia/Hebron`.

An invalid or missing phone zone is not an error (the next source is used). The client cannot send `time_zone` or
`time_zone_source` (422). Confirming again with the same `eaten_at` (the same moment) keeps the earlier snapshot;
another `eaten_at` gets a new one. `eaten_at` and `confirmedEatenAt` are unchanged (UTC moment).

Meals confirmed before snapshots existed are not rewritten: they read as `time_zone: null`,
`time_zone_source: "zone_unknown"`, and keep it when re-confirmed with the same `eaten_at`. Each record answer also
has `eaten_local_date` and `eaten_local_date_basis`: `time_zone` (from the snapshot), `original_offset` (an old meal
whose `eaten_at` was sent with a non-UTC offset: its own date, no zone is made up), `unknown` (never guessed with
the current or the fallback zone) or `not_confirmed`.

## Meal history (D1)

`GET /meals/history?since=<unix s>&limit=500` (**patient** token, own records only, read only) lists the patient's
**confirmed** meals by local day (`app/services/meal_analysis/history.py`, shape in `app/schemas/meal_history.py`):

- Only `confirmed` records; pending, processing and discarded analyses are not eaten meals. A document with a
  confirmed time that is not confirmed, not the patient's, or cannot be read is listed in `excluded_records` with
  the reason, never dropped silently.
- Each meal is put on the local day of **its own** time zone snapshot; the patient's current zone is never used. A
  meal from before snapshots uses the non-UTC offset it was sent with, otherwise it is in `undated_meals`.
- One record is one meal: a re-confirmed record appears once, with its latest `revision`.
- Possible duplicates (same set of foods within 60 minutes) are only flagged (`possible_duplicates`,
  `possible_duplicate_of`); nothing is removed or merged.
- Each meal carries its confirmation exactly as stored (missing nutrition stays null, partial totals stay partial).
  No day totals (that is D2). A day without any recorded meal is not listed: unknown, not a skipped meal.
- `all_records_retrieved` on a day: every record that could belong to it (in any zone, UTC-12 to UTC+14) is inside
  `since`, the `limit` and the current time. False for days at the edges of the answer.
  This is **technical retrieval completeness only**: it never means the patient recorded every meal they ate.
- Each meal also lists `unidentified_items` from the AI result (food seen but not identified, so not in the totals).

## Daily nutrition (D2)

`GET /meals/daily-nutrition?date=YYYY-MM-DD` (**patient** token, own records only, read only) sums the D1 history
for one local day (`app/services/meal_analysis/daily_nutrition.py`, shape in `app/schemas/daily_nutrition.py`).
`scope` is always `recorded_confirmed_meals_only`: meals the patient did not record are unknown.

- Same meals as D1: confirmed only, each on the day of its own snapshot, a re-confirmed meal once.
- `energy_kcal`, `carbohydrate_g`, `protein_g`, `fat_g` and `fiber_g` are kept separate. For each, `known_amount`
  adds the **known** values only; a missing value is never counted as 0 (the meal is listed in
  `meals_without_value`), and values in another unit are never added. `status` is `complete` only when every meal
  has a complete value and the day's records are complete, `partial` when some value is known, otherwise `unknown`.
  Unidentified items make a meal's values partial.
- `records_status` is `incomplete` with `records_uncertainties` for: no recorded meals, records not fully
  retrieved (including a day still going on in some zone), undated old meals near the day, excluded records in the
  day's time span, possible duplicates (counted, never removed) and meal data issues.
- Portions: `portion_sources` counts `ai_visual_estimate` and `user_entered`; `measured` is always 0 and every
  amount from them is an estimate (`from_estimated_portions`).
- Targets come only from an approved, patient-specific source (`DailyTargetSource`). **No approved source exists
  yet**, so production answers `targets_status: not_available`, reason `no_approved_daily_target_source`, and every
  `remaining` value is `not_computed`. No default targets, and nothing is inferred from sex, age or weight. Targets
  for another patient, or a failing source, are never used.
- When targets exist (tests use `synthetic_test` targets only), `remaining` is computed only when the consumed
  value is `complete`: `minimum_minus_consumed` / `maximum_minus_consumed`, always marked `is_estimate`.
  Information only: not a recommendation, meal plan, glucose prediction or medication advice.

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
