# GMP — Patient Information UI (Flutter patient app)

Date: 2026-12-24 · Repository changed: System Backend (`Documents\DMS_System_Backend`, Flutter app in `patient_interface/`) · GMP Backend and ML engine untouched · No commit, push or deploy.

## 1. Implementation map (from the initial investigation)

| Area | Found | Used as |
|---|---|---|
| Flutter app | `DMS_System_Backend/patient_interface` (branch `main` / `efd1e25`). Plain `StatefulWidget`s, `AppScope` / `AuthSession`, `l10n.dart` (English and Arabic, RTL), widgets in `common.dart` | Same architecture, same widgets (`SubPage`, `AppCard`, `StatusPill`, `PrimaryButton`, `LoadingState`, `ErrorState`, `ErrorBanner`, `SettingsTile`) |
| API client pattern | `DoctorLinkService` / `TimeZoneService`: `idToken`, injectable `http.Client`, `kBackendUrl` (`BACKEND_URL` define), failures as `AppException(l10nKey)` | New `PatientInfoService` follows it exactly |
| Profile | `ProfileScreen` "Health" group; `_PersonalInfoPage` already edits the patient's own `diabetesType` (`users/{uid}`) | New tile "Information for meal plans"; diabetes type stays edited there (no duplicate) |
| Backend (Phase 10B) | `backend/app/api/v1/patient_info.py`, `schemas/patient_info.py`, `services/patient_info.py`, `repositories/patient_info_repository.py` | Integrated as-is |
| Firestore rules | `patients/{uid}/gmpPatientInfo`, `gmpPatientInfoHistory`, `gmpMeasurements`, `gmpNutritionTargets` have **no rule**, so every client is denied (`gmp_patient_info.rules.test.js`) | The app uses **only** the backend API; it never touches these paths |

**Endpoints and contracts integrated** (all with the patient's Firebase ID token; the uid comes from the token)

| Endpoint | Request | Response used |
|---|---|---|
| `GET /me/patient-info` | — | `sections.{allergies, dietary_restrictions, sex}` (`data`, `supplied_by_role`, `supplied_at`, `review_status`, `reviewed_at`), `measurements[]` (`kind`, `value`, `unit`, `measured_on`, `recorded_by_role`, `recorded_at`), `gmp_view.{field}.{status, source}`, `gmp_view.diabetes_type.sources.{patient_reported, doctor_confirmed}` |
| `GET /me/nutrition-targets` | — | `current.status` (`approved` / `pending_approval`), `approved_at`, `submitted_at`. Read only |
| `PUT /me/patient-info/allergies` | `{confirmed_none, allergens:[{code, details}], other_allergies:[]}` | becomes `patient_reported` |
| `PUT /me/patient-info/dietary-restrictions` | `{confirmed_none, restrictions:[{code, kind, details}], other_restrictions:[]}` | becomes `patient_reported` |
| `PUT /me/patient-info/sex` | `{value: female\|male\|declined}` | — |
| `POST /me/patient-info/measurements` | `{kind: height\|weight, value, unit: cm\|kg, measured_on: YYYY-MM-DD}` | 201 |

**Contract mismatches:** none found. No backend change was needed.

**Unresolved dependencies:**
- the patient cannot change the doctor's diabetes-type record (by design);
- the Arabic labels need review by a native speaker (section 5).

## 2. What was implemented

**Information for meal plans** (Profile → Health → *Information for meal plans*): one screen with a card per field, plus a form page per editable field.

- **Allergies:**
  - the patient must choose explicitly between "No known allergies" (sent as `confirmed_none: true`) and "I have one or more allergies" (at least one is required); nothing is preselected;
  - an empty or unanswered answer is never sent and shows as "Not answered";
  - the 14 supported groups, each with optional details;
  - "Other" entries are recorded, with the backend's consequence shown ("meal plans can only check the listed items…").
- **Dietary restrictions:**
  - the same explicit choice;
  - only the 4 supported codes;
  - for each restriction, "Personal preference" or "Medically required" must be chosen (no default);
  - "Other" entries are allowed.
- **Sex:** Female / Male / Prefer not to say (`declined`). Never preselected or inferred.
- **Height (cm) and weight (kg):**
  - each save adds a new measurement with its date;
  - the patient must choose the date (no default; no future dates; from 1900);
  - values are checked only against the backend's own rule (0 < value ≤ 500); no clinical range;
  - Arabic-Indic digits are accepted;
  - the card shows the measurement GMP uses (latest measurement date, then latest recording time, the backend's own rule) with its date and recorder.
- **Diabetes type (read only):**
  - shows "Your answer" and "Your doctor's record" separately;
  - the pill follows the backend's status: from your answer / confirmed by your doctor / **answers differ** (`conflict_patient_vs_doctor`) / unrecognised / missing;
  - nothing is chosen in the app;
  - it explains where to change the patient's own answer.
- **Nutrition targets (read only):** Approved (with the date) or Waiting for approval, **only** when `GET /me/nutrition-targets` reports it; otherwise "not set yet" or "still being prepared". No editing and no self-approval.
- **Statuses everywhere:**
  - review status (Waiting for doctor review / Reviewed by your doctor / Entered by your care team / Not answered);
  - provenance (who entered it, the date, the review date);
  - a "meal plans" note driven by `gmp_view` (needs review / not answered / other items / declined).
- **Intro:** says that completing the form does **not** by itself make a meal plan available.
- **States:**
  - loading spinner;
  - load error with Retry (session expired / no connection / server);
  - pull-to-refresh;
  - per-form validation messages;
  - backend refusals (422 → "server didn't accept", 403 → "patient account only", 401 → session expired, network) shown in the form, with the form kept open for retry;
  - "Saved." and a full reload after every save, so statuses always come from the backend.
- **Warning before changing reviewed information:** changing a reviewed or care-team answer warns that it needs a new review, which is how the backend behaves.
- **Arabic / RTL:** all 102 new texts are in English and Arabic; layouts were checked at 360 and 390 px in both directions.

## 3. Files (System Backend repository only)

| File | Status | Change |
|---|---|---|
| `patient_interface/lib/gmp_patient_info.dart` | **new** | Codes mirror, models, `PatientInfoService`, `parseMeasurement`, `diabetesTypeCode` |
| `patient_interface/lib/gmp_patient_info_screen.dart` | **new** | Overview screen and 4 forms |
| `patient_interface/test/gmp_patient_info_test.dart` | **new** | 23 tests |
| `patient_interface/test/gmp_patient_info_e2e_test.dart` | **new** | 3 opt-in end-to-end tests (`PI_E2E_URL`) |
| `patient_interface/lib/profile_screen.dart` | modified (was clean) | +7 lines: import and tile |
| `patient_interface/lib/l10n.dart` | modified (already had uncommitted changes) | +208 lines: 102 keys × 2 languages + comments; 0 lines removed; CRLF kept |

- **Deleted:** nothing.
- **Pre-existing uncommitted work:** all other 75 status entries, unchanged.
- **Line endings:** my scripted edit briefly converted `l10n.dart` to LF; I restored CRLF immediately and verified it.
- **ML and GMP Backend:** no change (fingerprints identical).

## 4. Tests (exact commands, run in this session)

| Command | Result |
|---|---|
| `fl.sh test test/gmp_patient_info_test.dart` | **23 passed** |
| `PI_E2E_URL=http://127.0.0.1:8010/api/v1 fl.sh test test/gmp_patient_info_e2e_test.dart`, against the **real System Backend code** over HTTP (scratch launcher `scratchpad\patientinfo\sb_local_server.py`: the backend's own in-memory FakeFirestore and test-token verifier, `lifespan="off"` so no Firebase initialisation, synthetic data) | **3 passed** |
| `fl.sh test` (whole app) | **236 passed, 0 failed, 3 skipped** (opt-in: `GMP_E2E_URL`, `GMP_DEMO_E2E_URL`, `PI_E2E_URL`) |
| `fl.sh analyze` | **No issues found** |
| `backend/.venv python -m pytest tests/test_patient_info.py tests/test_gmp_data.py` with `DMS_ML_DIR` set | **40 passed** (39 + 1 skipped without `DMS_ML_DIR`) |
| `backend/.venv python -m pytest` (whole System Backend) | **1,190 passed, 10 skipped** (emulator / env opt-ins), unchanged |

**Coverage** (requested case → test)
- **Loading existing information:** provenance, review status, latest measurement.
- **Saving each category:** allergies none / with details and other, restrictions with kind, sex, height.
- **Invalid and missing inputs:** no answer, empty list, missing kind, values 0 / 501 / abc, missing date; and, through the real backend, a future date and 900 cm.
- **"No known allergies" versus an empty list:** explicit confirmation is sent as `confirmed_none: true`; an empty list without it is never sent.
- **Pending / unreviewed information:** Waiting for doctor review; targets pending.
- **Authentication and authorization:** 401 on load, 403 and 422 on save, plus a real backend 403 for a doctor token and 401 for a bad token.
- **Diabetes type:** doctor-confirmed, patient-only and conflict.
- **Network errors and retry:** network error while saving, then resend; load failure, then Retry.
- **Approval:** shown only with evidence.
- **Arabic RTL and narrow screens:** Arabic RTL at 360 and 390 px, and English at 360 px; no overflow.
- **Drift protection:**
  - a contract test compares the Dart code lists with `backend/app/schemas/patient_info.py`;
  - an English/Arabic parity test covers every new key.

**Bugs found by the tests and fixed:**
- the restriction-kind radio row overflowed at 360 px (now full-width radio tiles);
- dates without a year (now `formatFullDate`).

## 5. Remaining blockers and limitations

- **None for this feature.**
- **Arabic labels** (allergen groups, restrictions, statuses) are standard UI translations, but need review by a native speaker before release.
- **Not exercised against a real Firebase project:** no real Firebase sign-in or production backend was used (by rule). The end-to-end test used the real backend code with test tokens and the in-memory store.
- **No visible device:** no Android emulator or phone run; widget tests and the HTTP end-to-end test only.
- **No link from the meal-plan screen:** the GMP meal-plan screen does not yet link to this screen when information is missing. Not requested; not added.

## 6. Manual test procedure (patient app)

1. Run the System Backend with real Firebase credentials in a **test** project (not `dmsa-d5604` production data).
2. Start the app: `flutter run --dart-define=BACKEND_URL=http://<host>:8000/api/v1` (Android emulator: `http://10.0.2.2:8000/api/v1`).
3. Sign in as a test patient → **Profile → Information for meal plans**. Check the spinner, then every card shows "Not answered".
4. **Allergies:**
   1. press Save without choosing → "Please choose an answer";
   2. choose "I have one or more allergies" with nothing ticked → error;
   3. tick Sesame, add details, Save → "Saved.". The card shows "Waiting for doctor review" and "Meal plans can't use this until your doctor reviews it".
5. **Restrictions:** tick Vegetarian, then Save → error asking for preference / medical; choose one, then Save.
6. **Sex:** check nothing is preselected; choose "Prefer not to say" → the note "Not shared with meal plans".
7. **Height:**
   1. enter 0, then 501 → error;
   2. enter 172.5, pick a date (future days are disabled), Save → the card shows 172.5 cm with the date and "Entered by you".
8. **Diabetes type:** set your own type in Personal information. As the linked doctor, record a different type in a consultation, then refresh → "Answers differ", with both values shown.
9. **Doctor review:** in the dashboard, the doctor reviews the allergies → refresh → "Reviewed by your doctor" with the date.
10. **Arabic:** switch to Arabic → right-to-left layout, Arabic labels, no clipped text.
11. **Network:** turn off networking → error with "Try again"; turn it back on → Retry loads.

## 7. Safety and demo confirmation

- **No clinical approval fabricated:** approval is shown only from `GET /me/nutrition-targets`; patient input is shown as patient-reported and waiting for review.
- **No self-approval:** the app has no target editing or approving.
- **No defaults:** nothing is defaulted or inferred (no preselected sex, kind, date or answer). Missing stays missing.
- **No calculations:** no targets, BMI, glucose classification or meal selection; no clinical thresholds (only the backend's 0–500 storage rule).
- **Backend only:** protected Firestore paths are never accessed by the app; all reads and writes go through the authenticated backend.
- **Production refusal unchanged:** the backend's `gmp_view` and its refusal of unreviewed or incomplete data are unchanged and are what the UI displays. The intro states that completing the form does not make a meal plan available.
- **GMP demo intact:** the demo, meal-plan screens and their tests all pass in the 236; demo code is untouched.
- **No Git operations:** no commit, push, deploy, reset, clean, stash or branch change. The 7 Flutter registrant files rewritten by the tooling were restored from backup.
- **Processes:** the scratch backend process is stopped.
