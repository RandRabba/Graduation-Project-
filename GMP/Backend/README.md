# DMS backend

FastAPI service for the DMS patient app and the web Care Portal (doctors and caregivers).

## Run

```
cd backend
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

- API docs: http://localhost:8000/docs
- Care Portal (doctors reply to patients; caregivers accept invitations and see alerts): http://localhost:8000/portal

Point the app at it with `flutter run --dart-define=API_BASE_URL=http://<your-pc-ip>:8000`
(the default `http://10.0.2.2:8000` works from the Android emulator). Debug builds allow plain HTTP; release builds need HTTPS.

## Accounts

- Patients sign up in the app. Caregivers sign up in the Care Portal.
- Doctors can't self-register. Create them with:
  `python -m app.manage create-doctor --name "Dr. Sara Ali" --email sara@clinic.org --specialty Endocrinology`

## Settings (environment variables)

| Variable | Purpose |
|---|---|
| `DMS_FIREBASE_CREDENTIALS` | Path to a Firebase service-account JSON. When set, data is stored in Firestore; otherwise in `dms.db` (SQLite). |
| `DMS_JWT_SECRET` | Token signing secret. **Set this in production.** Without it, a random one is kept in `.jwt_secret`. |
| `DMS_TOKEN_TTL_DAYS` | Session length (default 14). |
| `DMS_SQLITE_PATH` | SQLite file location when Firestore isn't configured. |

### Firestore

Only the backend (Admin SDK) touches Firestore, so client rules should deny everything:

```
rules_version = '2';
service cloud.firestore { match /databases/{db}/documents { match /{doc=**} { allow read, write: if false; } } }
```

Firestore will ask for composite indexes the first time each query runs (the error contains a one-click link):
`glucose_readings(patient_id, timestamp desc)`, `alerts(user_id, created_at desc)`, `alerts(user_id, read)`,
`reminders(user_id, due_at)`, `messages(conversation_id, created_at)`.

Collections: `users`, `user_emails`, `glucose_readings`, `alerts`, `reminders`, `conversations`, `messages`, `caregiver_links`.

## Generate My Plan storage

Code: `app/gmp/storage.py` (uses only the `Store` API above). Contracts: `app/gmp/contracts/` (copy of the ML
workspace's `dms_ml/plan`; the two copies must stay identical). No endpoints use this storage yet.

| Collection | Contents | Document id | Writes |
|---|---|---|---|
| `gmp_plans` | `Plan` | `plan_` + first 24 hex of sha256(`patient_id\|request_id`) — one id per request, forever | Created once by `start_plan`; never changed (plan mutations need an approved versioning design first) |
| `gmp_cycle_states` | `PlanCycleState` | `<patient_id>_<revision, 8 digits>` | **Append-only**: one new document per revision; the highest revision is the current state |
| `gmp_checkins` | `AdherenceEvidence` + `patient_id` + `contract_version` | `chk_` + random hex | **Append-only**: a correction is a new submission; the newest per (task, due date) wins, older ones stay as history |
| `meals` | `MealRecord` + `contract_version` | `meal_id` | Save, replace, delete (see `docs/generate_my_plan/MEAL_ANALYSIS_CONTRACT.md` in the ML workspace) |

Patient profiles, care team, glucose readings and alerts are **not copied**: they stay in `users`, `caregiver_links`,
`glucose_readings` and `alerts` and are referenced by id. `PatientSnapshot`s are **not stored**; they are rebuilt from
these records when needed. Every document carries `patient_id`, and every read filters on it.

**Concurrency and orphans.** Starting a plan writes the plan document first, then cycle-state revision N+1 with
`Store.create()`. That create is the commit point: of two concurrent writers exactly one succeeds; the other reloads
and decides again (for example "active plan exists"). A plan document whose revision was never saved is an **orphan**:
it is never returned as a plan (`get_plan` / `list_plans` only return plans recorded in the current state's
`processed_request_ids`), it is kept for audit (`list_orphan_plans`), and a retry with the same `request_id` reuses it
instead of building a new one. If the orphan no longer fits the current state, that `request_id` is used up
(`request_id_already_used`); the client sends a new one.

**Versions.** Plans and cycle states carry their contract's `schema_version`; `meals` and `gmp_checkins` documents
carry the storage key `contract_version`. On read, a document of the current version is validated strictly; an older
version is upgraded in memory only through an upgrade step registered in `storage.UPGRADES`; a version listed in
`storage.REJECTED_VERSIONS`, any other version, or **no version at all** raises `UnsupportedContractVersion` — a missing
version is never assumed. Rejected documents are never changed or deleted; `unsupported_documents()` lists them.
Released contract structures are frozen in `tests/gmp_schemas/<version>/` with fingerprints in
`tests/gmp_schemas/RELEASED.json`; see `tests/test_gmp_schema_drift.py` for the steps a contract change requires.

Firestore composite indexes for these collections:
`gmp_plans(patient_id, created_at desc)`, `gmp_cycle_states(patient_id, revision desc)`,
`gmp_checkins(patient_id, plan_id, recorded_at)`, `meals(patient_id, eaten_at desc)`.

## Tests

`python -m pytest -q`
