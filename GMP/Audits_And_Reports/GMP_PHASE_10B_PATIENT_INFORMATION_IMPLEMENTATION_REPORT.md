# GMP Phase 10B: Patient Information Collection and Clinical Target Management

- **Date:** 2026-12-23
- **Repository changed:** System Backend only (`Documents\DMS_System_Backend`, branch `main`, HEAD
  efd1e25, uncommitted).
- **Backup before the change:**
  `Documents\DMS_backups\2026-12-23_pre_phase10b\dms_system_backend_2026-12-23_pre_phase10b.zip`
  (643 files, verified, SHA-256 `016ac65976dec17857705e1a6b06688fd2260161d80aff0f02f16bd2ab0da6d5`, plus a Git
  bundle).
- **Not changed:** GMP Backend and GMP ML (§10).
- **Not done:** no commit, push, merge or deploy.

---

## 1. Summary of implemented functionality

The System Backend can now **store and transmit to GMP** allergies, dietary restrictions, sex, height, weight and
clinician-entered **nutrition** targets, each with server-recorded provenance. GMP also receives the doctor-confirmed
diabetes type, with conflicts preserved instead of resolved.

| Feature | Implemented | Entry point |
|---|---|---|
| A. Allergies | Structured records (14 contract allergen groups + free-text details + "other" allergies); confirmed-none vs list vs not collected vs unknown; patient-reported vs clinician-entered vs clinician-reviewed | Patient and linked-doctor API |
| B. Dietary restrictions | Structured records (4 contract codes), each with `kind` = `preference` or `medical` (as given, never inferred); confirmed-none; review | Patient and linked-doctor API |
| C. Nutrition targets | Dedicated structure (contract nutrients and units only); lifecycle draft → pending_approval → approved / rejected, older approved sets → superseded; no automatic generation | Linked-doctor API |
| D. Height / weight | Measurements in cm / kg only, with measured-on date, recorder and role; the newest **measurement** is sent with its own date | Patient and linked-doctor API |
| E. Sex | Optional record, female / male / declined, with provenance | Patient and linked-doctor API |
| E. Diabetes type | Bundle uses the doctor-confirmed type (latest consultation `dx.type`) when there is no conflict; a conflict → `unknown`, both values shown | Bundle + patient-info view |
| F. GMP data service | `build_bundle` / `collect` map all of the above through one module; existing contract (1.0.0) unchanged; actual serialised response tested | `GET /api/v1/gmp/patient-data-bundle` |

**Not implemented in this phase:**
- **No screens yet.** There are no patient-app or doctor-dashboard *screens* for these records: they exist as
  authenticated API endpoints only. The app's weight card and the dashboard's empty `exam.weight/height` fields are
  unchanged. Building the screens is the next step (§9).
- No glucose classification, no glucose influence on meals, no target computation.

## 2. Files changed (System Backend only)

**New files:**

| File | Purpose |
|---|---|
| `backend/app/schemas/patient_info.py` | Request models: `AllergiesIn`, `RestrictionsIn`, `SexIn`, `MeasurementIn`, `NutritionTargetsIn`, `RejectIn`. Codes, units and slots are exactly the GMP contract's. |
| `backend/app/repositories/patient_info_repository.py` | Server-only Firestore storage: current record + append-only history; measurements; target sets; the approval transitions run in a Firestore transaction |
| `backend/app/services/patient_info.py` | Provenance, review, target lifecycle and approval checks, and the **single mapping** from stored records to bundle fields (including diabetes-type conflict handling) |
| `backend/app/api/v1/patient_info.py` | The 18 routes (§3) |
| `backend/tests/test_patient_info.py` | 25 API / bundle tests (1 opt-in: validation against the real ML contract) |
| `backend/tests/test_patient_info_firestore.py` | 2 opt-in real-Firestore-emulator tests |
| `backend/tests/fixtures/gmp/patient_data_bundle_complete_golden.json` | Contract example of a bundle with every new field |
| `firebase/tests/gmp_patient_info.rules.test.js` | 3 rules tests: no client can read or write the new paths |

**Modified files:**

| File | Change |
|---|---|
| `backend/app/core/config.py` | 4 settings, all with safe defaults (§4) |
| `backend/app/api/v1/router.py` | Registers the router |
| `backend/app/services/gmp_patient_data.py` | `build_bundle(..., patient_info=None)` and `collect()` use `services/patient_info`. Without stored information the output is byte-identical to before (the existing golden test is unchanged and passes). |
| `backend/app/repositories/gmp_data_repository.py` | `patient_info(uid)` (read only) |
| `backend/tests/test_gmp_data.py` | Test `FakeRepo.patient_info` |
| `backend/tests/fake_firestore.py` | `stream()` accepts a `transaction` argument (ignored by the fake) |

`firebase/firestore.rules` is **not** changed: the new paths have no rule, so Firestore denies every client (proved
by the rules test).

## 3. Data structures and API

**Storage (server-written only):**
- `patients/{uid}/gmpPatientInfo/{allergies|dietary_restrictions|sex}` holds the current record:
  - `data` (as entered);
  - `supplied_by_uid`, `supplied_by_role`, `supplied_at`;
  - `review_status`;
  - `reviewed_by_uid`, `reviewed_at`.
- `patients/{uid}/gmpPatientInfoHistory/{id}`: every version (audit trail).
- `patients/{uid}/gmpMeasurements/{id}`: `kind`, `value`, `unit`, `measured_on`, `recorded_by_uid`,
  `recorded_by_role`, `recorded_at`.
- `patients/{uid}/gmpNutritionTargets/{id}`:
  - content: `daily` and `per_slot` ranges with units, `effective_from` / `effective_until`, `notes`;
  - lifecycle: `status`, `created_by_uid`, `created_at`, `updated_at`, `submitted_at`, `approved_by_uid` /
    `approved_at`, `rejected_by_uid` / `rejected_at` / `reject_reason`, `superseded_at` / `superseded_by`.

**Routes (prefix `/api/v1`):**
- **Patient:**
  - `GET /me/patient-info`
  - `PUT /me/patient-info/allergies | dietary-restrictions | sex`
  - `POST /me/patient-info/measurements`
  - `GET /me/nutrition-targets` (read only)
- **Linked doctor:**
  - `GET /patients/{n}/patient-info`
  - `PUT /patients/{n}/patient-info/allergies | dietary-restrictions | sex`
  - `POST /patients/{n}/patient-info/allergies/review | dietary-restrictions/review` with
    `{"supplied_at": <the version reviewed>}`
  - `POST /patients/{n}/patient-info/measurements`
  - `GET|POST /patients/{n}/nutrition-targets`
  - `PUT /patients/{n}/nutrition-targets/{id}` (edit own draft)
  - `POST /patients/{n}/nutrition-targets/{id}/submit | approve | reject`

`GET …/patient-info` includes `gmp_view`: exactly what GMP would receive for each field, including both
diabetes-type sources, so nothing is hidden from patient or doctor.

**Validation:**
- An empty allergy or restriction list is refused (422); "none" must be an explicit `confirmed_none`.
- Unknown codes, a missing restriction `kind`, duplicates, wrong units (`mg`, `ft`, `lb`; never converted),
  non-positive values, future measurement dates, targets without breakfast/lunch/dinner, ranges without a bound,
  minimum above maximum, and arithmetically impossible targets are all refused (422).
- Request bodies cannot carry provenance fields (`extra="forbid"`).

## 4. Authorization and provenance

- **Identity:** the author, reviewer or approver is always taken from the verified Firebase token, never from the
  body.
- **Access:** patients act only on themselves (`require_patient`). Doctors act only on their own linked patients
  (`linked_patient_uid`; another doctor's patient answers 404). Caregivers and signed-out users are refused (403 /
  401).
- **Firestore:** clients cannot read or write any of the new records (rules test), so a client can never forge
  "clinician_reviewed" or "approved".
- **Review:** a doctor confirms the patient's record **unchanged** and must name the version they saw
  (`supplied_at`). If the patient changed it meanwhile, the answer is 409. The original author is kept and the
  reviewer is added.

**Safe defaults (each is a decision for the clinical team, §8):**

| Setting | Default | Effect of the default |
|---|---|---|
| `GMP_ACCEPT_UNREVIEWED_PATIENT_ALLERGIES` | False | Unreviewed patient-entered allergies reach GMP as `unknown` (`patient_reported_unreviewed`), so GMP refuses instead of treating them as confirmed |
| `GMP_ACCEPT_UNREVIEWED_PATIENT_RESTRICTIONS` | False | The same for dietary restrictions |
| `GMP_NUTRITION_TARGET_APPROVER_UIDS` | `[]` | Nobody can approve targets; submitted targets reach GMP as `pending_approval` (GMP refuses: "awaiting approval") |
| `GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL` | False | The author of a target set cannot approve it |

## 5. Nutrition-target lifecycle

```
POST (linked doctor) -> draft --(author) submit--> pending_approval --(configured approver, not the author) approve--> approved
                        (author edits)                              \--(configured approver) reject {reason}--> rejected
approve also marks every older approved set "superseded" (one Firestore transaction)
```

- **Immutable after submission:** a submitted set is never edited; a change is a new set.
- **Never computed:** no value is generated or derived from age, weight, readings or anything else.
- **Glucose targets are separate:** the consultation's glucose targets (`low/high/tir/tbr`) are never read or
  changed (tested).

What GMP receives:

| Stored target sets | Bundle `nutrition_targets` |
|---|---|
| At least one approved set | The newest approved set (`approval_status: approved`, `approved_by`, `approved_at`) |
| No approved set, at least one pending | The newest pending set (`pending_approval`) |
| Only drafts | `unknown` (`nutrition_targets_not_submitted`) |
| Only rejected sets | `unknown` (`nutrition_targets_rejected`) |
| Nothing | `not_collected` |

Units are checked on entry and are not part of the GMP contract (they are fixed per nutrient). Missing bounds stay
`null`, never 0.

## 6. GMP patient-data response: before and after

**Before (every real patient):**
- `sex`, `height`, `weight`, `allergies`, `dietary_restrictions`, `nutrition_targets` = `{"status": "not_collected"}`;
- `diabetes_type` = patient-reported only.

**After (actual serialised response; `tests/fixtures/gmp/patient_data_bundle_complete_golden.json`, SYNTHETIC):**
```json
"allergies":            {"status": "provided", "source": "clinician_entered", "confirmed_none": false, "allergens": ["milk", "peanuts"]},
"dietary_restrictions": {"status": "provided", "source": "clinician_entered", "items": ["vegetarian"]},
"sex":                  {"status": "provided", "source": "patient_reported", "value": "male"},
"height":               {"status": "provided", "source": "patient_reported", "value": 175.0, "unit": "cm", "measured_on": "2026-12-10"},
"weight":               {"status": "provided", "source": "clinician_recorded", "value": 78.4, "unit": "kg", "measured_on": "2026-12-21"},
"nutrition_targets":    {"status": "provided", "source": "clinician_entered", "target_set": {
    "target_set_id": "nt-…", "version": "1.0.0", "patient_id": "p1", "data_use": "production",
    "effective_from": "2026-12-20", "effective_until": null,
    "daily": {"energy_kcal": {"minimum": 1500.0, "maximum": 1900.0}, "carbohydrate_g": {"minimum": 150.0, "maximum": 220.0}},
    "per_slot": {"breakfast": {...}, "lunch": {...}, "dinner": {..., "fiber_g": {"minimum": 5.0, "maximum": null}}, "snack_1": {...}},
    "provenance": {"kind": "clinician_entered", "supplied_by": "doc1", "supplier_role": "clinician",
                   "approval_status": "approved", "approved_by": "doc2", "approved_at": "…Z", ...}}}
```

- **Other states that can appear:**
  - `allergies`: `{"status": "unknown", "source": "patient_reported_unreviewed"}` or
    `"allergy_outside_supported_codes"`;
  - `diabetes_type`: `{"status": "unknown", "source": "conflict_patient_vs_doctor"}`;
  - `sex`: `{"status": "unknown", "source": "declined"}`.
- **Compatibility:** the schema version is still 1.0.0, and no field was added or renamed.
- **Data minimisation kept:** notes, details, names and e-mails are never sent (tested).

## 7. Test results (all actually executed)

| Suite | Kind | Result |
|---|---|---|
| System Backend full suite | Unit / API on the in-memory fake | **1,190 passed, 10 skipped** (Phase 7 baseline: 1,166 passed, 7 skipped; +24 new tests, no regression). The 10 skips are opt-in tests, run below. |
| `test_patient_info.py` with `DMS_ML_DIR` | API + **validation of the real serialised bundle against the authoritative ML contract** (ML imported read-only) + ML assessment construction | 25 passed. The ML assessment sees allergies and targets as available and still blocks with `policy_not_approved`. |
| `test_gmp_data.py` + `test_patient_info.py` with `DMS_ML_DIR` | — | 40 passed |
| `test_patient_info_firestore.py` + `test_gmp_data_firestore.py` | **Real Firestore emulator** (v1.22.0, local, demo project): real repositories, the real approval transaction, the real collection-group link query, the actual bundle endpoint | 8 passed (2 new + 6 existing) |
| Firestore rules, all files | Real emulator | **35 passed** (32 existing + 3 new) |
| ML repo `test_meal_plan_bundle_sync.py` (reads the System Backend golden fixture; ML not modified) | Cross-repository contract | 2 passed |

Coverage of the required areas:
- **Allergies:** known, confirmed none (after review), missing, unreviewed (default) and explicitly accepted,
  outside the supported codes, stale review (409), unauthorized writes and reviews, forged provenance.
- **Restrictions:** patient preference, clinician medical, explicit none, missing, invalid code or kind,
  authorization.
- **Targets:** valid draft, missing, invalid units, 7 kinds of invalid targets, draft / pending / approved / rejected
  / superseded, unauthorized and self approval, patient isolation, no generation, glucose targets untouched.
- **Measurements:** entry by patient and doctor, units, dates, recorder, an old measurement never replacing a newer
  one, stale dates preserved, invalid values, missing.
- **Diabetes type:** patient-reported only, doctor only, agreement, conflict, unrecognised doctor value, missing,
  never overwritten.
- **Integration:** the actual bundle response, serialisation, golden fixture, ML contract, isolation.

**Honest limits:**
- Firebase ID-token verification is a test double in every test (no Auth emulator).
- The fake-Firestore tests are not real-Firestore verification; the emulator tests are, but on synthetic data.
- No test with a real deployed project.

## 8. Unresolved clinical or product decisions

| # | Decision | Current safe behaviour |
|---|---|---|
| 1 | May unreviewed patient-reported allergies and restrictions be treated as confirmed? | No (settings default False) |
| 2 | Who may approve nutrition targets, and is a second person required? | No approvers configured; self-approval off |
| 3 | Who may enter allergies and restrictions (patient, doctor, both)? Both are implemented with distinct provenance. | Both allowed; patient entries need review |
| 4 | Precedence of diabetes type when the doctor and patient disagree | Conflict → `unknown` (GMP refuses; both values shown) |
| 5 | Whether a doctor-entered sex value outranks the patient's | The latest record wins, with its source |
| 6 | Maximum age of a height or weight measurement for planning | Not decided; the date is always sent and never re-dated |
| 7 | Allergies or restrictions outside the supported codes (for example kiwi, halal) | Recorded; GMP receives `unknown` and refuses |
| 8 | Whether a dietitian role exists (the contract allows `dietitian`; the System Backend has only doctors) | Doctors only (`supplier_role: clinician`) |

## 9. Remaining blockers to genuine personalised meal-plan generation

1. **Entry screens.** The patient-app and doctor-dashboard screens for these records do not exist yet (API only).
   Proposed next step: a patient-app health-profile screen (allergies, restrictions, sex, height and weight, EN/AR)
   and a dashboard section (review, entry, nutrition targets), replacing the weight placeholder.
2. **Clinical decisions in §8,** especially the approvers and acceptance of patient-reported information.
3. **From Phase 9 (unchanged):** no approved generation policy, meal templates or food catalogue. Every production
   plan is still refused (`policy_not_approved` first; verified in the ML-contract test).
4. **Glucose:** readings are still `unclassified` (no approved classifier) and do not influence meals. Nothing in
   this phase changes that.
5. **Real meals:** they are still never "measured", so preservation depends on the estimated-portions policy
   decision.

**GMP is not clinically ready, and glucose-based personalisation is not implemented.**

## 10. Confirmation: GMP Backend and ML not modified

- **GMP Backend** (`Documents\patient_interface`): all 576 files are byte-identical to the Phase 9.5 backup
  manifest. Status 58 changed paths and HEAD c5a1ca9, both unchanged.
- **GMP ML** (`Downloads\diabetes_ml_dataset\diabetes_ml_dataset`): all 474 files are byte-identical to the Phase 9.5
  backup manifest. Status 85 and HEAD 59020ae, both unchanged.
  - The ML library was only **imported read-only** by one opt-in System Backend test.
  - Its existing bundle-sync test was run.
- **No glucose rules:** no glucose threshold, classifier or glucose-to-meal rule was added or connected.
- **Nothing published:** no commit, push, merge or deploy was performed.
