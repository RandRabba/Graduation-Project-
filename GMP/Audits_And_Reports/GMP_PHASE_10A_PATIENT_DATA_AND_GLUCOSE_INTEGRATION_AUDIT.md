# GMP Phase 10A: Patient Data and Glucose Intelligence Integration Audit

- **Date:** 2026-12-19
- **Type:** audit only. No repository file was changed. All findings come from reading the current working trees.
  Findings that could not be confirmed from code are marked **UNVERIFIED**.

The repositories inspected (state as recorded in Phase 9.5; no commits since):

| Short name | Path | Branch / HEAD |
|---|---|---|
| System Backend (SB) | `Documents\DMS_System_Backend` | `main` / efd1e25 |
| GMP Backend (GB) | `Documents\patient_interface\backend` | `gmp-stage1-contracts` / c5a1ca9 |
| GMP ML library (ML) | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `ml-improvements` / 59020ae |

Inside SB: the patient Flutter app is `patient_interface/` and the doctor web dashboard is `doctor_dashboard/`.

---

## 1. Executive summary

**Patient information**
- GMP **does receive real patient information**, through a strict, well-validated path: Firestore → SB
  `gmp_patient_data.collect` → `GET /api/v1/gmp/patient-data-bundle` → GB `SystemBackendClient.fetch_bundle` → ML
  `PatientDataBundle` → `assess_patient` / `generate_meal_plan`.
- That path is correct about identity: the patient's own token, a bound service assertion, and an equality check on
  the patient id.
- It never defaults missing data: every field carries an explicit status.

**What actually reaches GMP**

| Arrives with a real value | Always `not_collected` |
|---|---|
| Date of birth (patient-reported) | Allergies |
| Diabetes type (patient-reported) | Dietary restrictions |
| Conditions (doctor-entered) | Sex |
| Active medication names (doctor-entered) | Height |
| Glucose readings (90-day window) | Weight |
| Confirmed meals (90-day window) | Nutrition targets |

The Phase 9 finding is confirmed, and the reason for each `not_collected` field is now established:
- No source exists anywhere for allergies, dietary restrictions and sex.
- Height and weight have empty placeholders in the doctor dashboard (always saved as `null`).
- There is no clinician entry point for nutrition targets. The dashboard's per-patient "targets" are **glucose**
  targets (low/high/time in range), not nutritional targets.

**Glucose readings**
- GMP **receives real readings**: value, UTC time and timing context, from `patients/{uid}/readings`.
- Every reading arrives as `unclassified`.

**Why readings are `unclassified` (root cause verified)**
- The SB bundle builder **deliberately** writes `classification="unclassified"`
  (`app/services/gmp_patient_data.py::readings`), because SB has **no authoritative, clinically approved classifier**.
- Classifiers do exist elsewhere, but only outside the server and only as unapproved defaults:
  1. the **patient app** (`lib/common.dart` `GlucoseLevel.of`, fixed 54/70/180/250 mg/dL), which writes alert
     documents;
  2. the **doctor dashboard** (`js/core/clinical.js::classify`), with per-patient protocol and individual targets,
     labelled "CONFIGURABLE DEFAULTS, NOT CLINICALLY APPROVED", shown on screen only;
  3. the **older GMP Backend safety configuration** (`clinical_safety_config.json`), the same four numbers marked
     `existing_app_value_requires_clinical_validation`.
- SB never classifies a reading. It also never sees a reading arrive, because the app writes directly to Firestore.
  The glucose-event client (`app/services/gmp_events.py`) is explicitly **NOT WIRED**.

**Personalisation today**
- Generation is personalised **only** by:
  - the nutrition targets (none exist for real patients);
  - allergies and dietary restrictions (none exist for real patients);
  - eligibility gates (diabetes type, conditions, medications, per policy);
  - the patient's own confirmed meals (preservation and familiarity).
- **Glucose readings do not influence plan content at all.** In the ML engine they produce explanatory notes only
  (`glucose.py::adjustment_notes`).
- In GB, glucose only drives the critical-event lifecycle: one regeneration, then a hold. It acts on classified
  events, which nothing sends today. A "critical regeneration" would rebuild the plan from the same targets and rules.
- DOB, sex, height and weight are checked for presence only and never change a meal.

**Bottom line:** the plumbing is sound and safe, but the clinical inputs that would make plans genuinely personal are
either never collected or not approved, so every real request is refused today. Glucose-informed personalisation does
not exist yet. It needs an approved classifier and an explicit, approved rule linking glucose context to nutritional
decisions; neither may be invented.

---

## 2. Current architecture (implemented components only)

```
 PATIENT APP (SB/patient_interface, Flutter)                     DOCTOR DASHBOARD (SB/doctor_dashboard, JS)
  register/profile -> users/{uid}: fullName, phone,               consultation form -> POST /api/v1/... clinical
    dateOfBirth, diabetesType, timeZone                             consultations: dx{type,conditions}, exam{weight:null,
  manual reading  -> patients/{uid}/readings/{id}:                  height:null,...}, targets{low,high,tir,tbr} (GLUCOSE,
    value (mg/dL, no unit field), at, source, sensor?, timing?      only if individualised), protocol id, meds
    + client-side band check (54/70/180/250) ->                   prescriptions (active, drugName, endDate)
      patients/{uid}/alerts/{readingId} (critical_low/low/        classify(v, targets) on screen only (draft protocols)
      high/critical_high)                                         [never stored, never sent to GMP]
  meal photo -> meal analyses -> confirmed meals
     (portion source ai_visual_estimate | user_entered)
            |                                                              |
            v                       FIRESTORE (shared)                     v
 ------------------------------------------------------------------------------------------------------------
  SYSTEM BACKEND (FastAPI)
   app/repositories/gmp_data_repository.py  GmpDataRepository: profile(users/{uid}), linked_doctors,
       consultations (<=50), prescriptions, readings(since=now-90d, newest first, <=2000), confirmed_meals(<=500)
   app/services/gmp_patient_data.py         build_bundle(): DOB, diabetes type (patient-reported),
       conditions (latest consultation dx.conditions), medications (active names), readings ->
       classification="unclassified", meals (fully matched only), sex/height/weight/allergies/restrictions/
       targets = not_collected
   app/api/v1/gmp_data.py  GET /api/v1/gmp/patient-data-bundle (patient token + service assertion, replay-safe)
   app/services/gmp_events.py  send_glucose_event()  ** NOT WIRED (no caller) **
 ------------------------------------------------------------------------------------------------------------
            | HTTPS (bundle JSON, schema 1.0.0)
            v
  GMP BACKEND (patient_interface/backend)
   meal_plans/data_source.py  SystemBackendClient.fetch_bundle -> ML PatientDataBundle.model_validate,
       patient-id equality check (SourceInvalid otherwise)
   meal_plans/orchestrator.py request_plan -> _generate: snapshot (hash-bound, stored) -> assessment ->
       approvals -> generation -> verify_meal_plan -> atomic activation
   POST /gmp/internal/glucose-events (service assertion) -> record_glucose_event -> lifecycle.py
       (critical episode: one regeneration, then hold until doctor clearance)  [receives nothing today]
            | in-process
            v
  GMP ML (dms_ml/meal_plan)
   assessment.assess_patient (eligibility.check_eligibility, targets.check_targets)
   restrictions.FoodFilter (allergies, restrictions) -> builder.slot_options (preservation, templates)
   -> builder.build_days -> generator (glucose.glucose_context -> notes only) -> validator.validate_plan
```

---

## 3. Patient information field matrix

**Column legend:**
- **SB** = SB `gmp_patient_data.py` function;
- **GB** = how GB handles it (always: strict contract validation in `data_source.fetch_bundle`; snapshot in
  `orchestrator._generate`);
- **ML** = what the engine does with it.

| Field | Original source | SB | GB | ML engine | Current status / reason |
|---|---|---|---|---|---|
| Patient id | Firebase uid of the token | `collect(patient_uid=patient.uid)` | `bundle.patient_id == identity.uid`, else `SourceInvalid` | Snapshot binding; `check_eligibility` patient match | ✅ Correct |
| Date of birth | `users/{uid}.dateOfBirth` (app `auth.dart` registration; profile edit) | `date_of_birth()`: provided / not_collected; unparsable → unknown | Validated | `assessment`: presence (optional, or required if the policy lists it); future date → invalid. **Never used for generation.** | ✅ Arrives when entered; patient-reported |
| Sex | **No source.** Not in app registration or profile; dashboard `api.js` has a `sex: null` placeholder | Hard-coded `not_collected` | Validated | Presence only (undetermined without a policy) | ❌ Does not exist in source |
| Height | **No real value.** Dashboard `consultation.js` saves `exam.height: null` (form section removed); app has no field | Hard-coded `not_collected` | Validated | Presence only | ❌ Placeholder only; never captured |
| Weight | **No real value.** Dashboard `exam.weight: null`; app `summary_screen.dart` weight card is a placeholder with no data source | Hard-coded `not_collected` | Validated | Presence only | ❌ Placeholder only; never captured |
| Diabetes type | (a) `users/{uid}.diabetesType`, patient-reported (`type1`…); (b) **doctor-confirmed** `consultations[].dx.type` ("Type 1"/"Type 2") | `diabetes_type()` reads **only (a)**; `patient_reported=True` | Validated | `check_eligibility` vs `policy.eligible_diabetes_types` (policy None → `undetermined`, blocks) | ⚠️ Arrives, but the doctor-confirmed value **exists and is not retrieved**. The dashboard treats the latest `dx.type` as authoritative (`api.js`). |
| Conditions | `consultations[].dx.conditions` (dashboard checkboxes; codes in `js/core/record.js` CONDITIONS) | `conditions()`: latest consultation that has a `dx`; empty list = provided/none | Validated | `check_eligibility`: each code needs `policy.condition_rules` (`no_dietary_rule_needed` or blocks); no dietary effect | ✅ Arrives (only from **currently linked** doctors) |
| Medications | Prescriptions (doctor), status `active`, `endDate` | `medications()`: active, not ended; names only | Validated | `check_eligibility`: `medication_rule` (block / approved-no-rule); no dietary effect | ✅ Arrives (names only, by design) |
| Allergies | **No source** in app, dashboard or SB schemas | Hard-coded `not_collected` | Validated | **Required** (`check_eligibility`) → refusal; also `FoodFilter` and validator V13 | ❌ Does not exist in source → every real request is refused |
| Dietary restrictions / preferences | **No source** | Hard-coded `not_collected` | Validated | `check_eligibility` (if the policy requires them), `FoodFilter`, V13 | ❌ Does not exist in source |
| Nutrition targets | **No source.** Dashboard `consultation.targets` = glucose targets `{low, high, tir, tbr}`, not nutritional | Hard-coded `not_collected` | Validated; slots derive from targets (`assessment.slot_configuration_for`) | **Required**: drives slots, portion fitting, daily search bounds, V10/V11; missing → `targets_missing` | ❌ Does not exist in source → every real request is refused |
| Confirmed meals | Meal analyses (photo + confirmation); portion source `ai_visual_estimate` / `user_entered` only (SB `schemas/meal_analysis.py`) | `confirmed_meals()`: only meals whose every component is matched to `bahrain_fct`/`usda_fdc` with g/ml; `skipped` count **discarded** | Validated | Preservation and familiarity; estimated portions are preservable only if `policy.preservation.accept_estimated_portions` | ⚠️ Arrives, but **no real meal is ever "measured"**, so preservation depends entirely on a policy decision |
| Patient time zone | `users/{uid}.timeZone` (`account_repository.set_time_zone`) | **Not in the bundle** | GB uses the `time_zone` sent by the app with the request | Plan dates, start-date window | ⚠️ Exists; not transmitted (client value used instead) |

---

## 4. Glucose reading field matrix and classification

| Aspect | Source (patient app) | SB bundle (`readings()`) | GB | ML | Finding |
|---|---|---|---|---|---|
| Storage | `patients/{uid}/readings/{id}`, written **directly by the app** (`firestore_repositories.dart::FirestoreGlucoseRepository.add`) | Read by `DoctorRepository.readings(limit=2000, since=now-90d)`, newest first | — | — | ✅ Correct patient path (uid document) |
| Patient association | Document under the patient's uid | Query by the token's uid | Bundle id check | Snapshot binding | ✅ |
| Value / unit | `value` (number); **no unit field**. App and dashboard work in mg/dL; no mmol/L entry found in the app. | Kept as `value_mg_dl` if 20–600, else **silently dropped** | Contract `20 ≤ v ≤ 600` | Counted only | ⚠️ The unit is implicit. A mmol/L value of 20–33 would be misread (no such write path found: **UNVERIFIED** for future sensors). Dropped readings are not counted. |
| Timestamp | `at` (Firestore Timestamp, UTC) | Aware datetime; a string without zone → dropped | `UtcDatetime` | Future-dated → invalid | ✅ Preserved in UTC |
| Patient time zone | `users/{uid}.timeZone` | Not included | Request `time_zone` | Plan dates only | ⚠️ See §3 |
| Timing context | `timing`: fasting / before_meal / after_meal / random (`manual_reading.dart` `kReadingTypes`) | `TIMING_CONTEXT` → fasting / pre_meal / post_meal / random; unknown → `unknown` | Validated | Not used | ✅ Mapping complete for current values |
| Source / reliability | `source` (manual / dexcom / meter), `sensor`, `note` | **Not transmitted** (no field in the contract) | — | — | ⚠️ Reliability unknown to GMP; Dexcom appears only in `demo_data.dart` (real CGM import **UNVERIFIED**) |
| Classification | App: `GlucoseLevel.of` (54/70/180/250, **ignores** per-patient targets) → alert docs `patients/{uid}/alerts/{readingId}` with `type`. Dashboard: `classify(v, targets(p))` → ok / low / ctrl / crit (per-patient, **draft** protocols), not stored. | Hard-coded `"unclassified"`, `classification_source="no authoritative classifier in the System Backend"` | `GlucoseEvent.classification` (from events only) | `glucose_context` counts by classification | ❌ **Intentionally unclassified**: no authoritative classifier. The app's alerts and the dashboard's targets are not read. |
| Window | — | 90 days before bundle time (`GMP_READINGS_WINDOW_DAYS`), **not** tied to the plan start; cap 2000 | Stored in the snapshot | `window_days` informational | ⚠️ `window_days=90` is reported even if the 2000 cap truncates (at 5-minute CGM rates about 7 days) |
| Empty history | — | No readings in the window → `status="not_collected"` | — | Optional field: warning only | ⚠️ "No readings in the window" is indistinguishable from "no data source" |
| Event path | — | `gmp_events.send_glucose_event`: **NOT WIRED** (no caller; SB never sees readings arrive) | `POST /gmp/internal/glucose-events` → `lifecycle.py` | — | ❌ The lifecycle is idle on real data |

**Root cause of `unclassified` (verified):**
1. **Classification is missing at the source in an authoritative form.**
   - SB has no classifier.
   - The two client classifiers are unapproved defaults. Their outputs are either not persisted (dashboard) or
     persisted only as alert documents (app).
2. **It is intentionally not mapped.**
   - `gmp_patient_data.readings` writes `unclassified` with an explicit reason.
   - It does not read `patients/{uid}/alerts` or consultation glucose targets.
3. **It is not lost in transmission and not mis-mapped.** GB and ML receive exactly what SB sends.
4. **There is a vocabulary gap.**
   - GMP's classes are `normal / abnormal_controlled / critical`.
   - The dashboard has five states: `ok / low / ctrl / crit`, plus `high` in `READING_ST`.
   - Mapping "low (54–69)" and the app's `low` / `high` to GMP classes is a **clinical decision**.

---

## 5. Personalisation analysis: what actually influences the plan

**Key to the table:**
- **E** = eligibility gate (assessment / `check_eligibility`);
- **A** = assessment item only (presence, validity);
- **T** = target selection;
- **F** = food filtering (`FoodFilter`);
- **P** = portion selection (fit to slot targets);
- **S** = substitution / preservation;
- **R** = ranking / variety;
- **V** = independent validator.

| Input | E | A | T | F | P | S | R | V | Influence on meals |
|---|---|---|---|---|---|---|---|---|---|
| Nutrition targets | ✔ (required) | ✔ | ✔ (only source) | ✔ (targeted nutrients must be reported) | ✔ | ✔ (fit check) | ✔ (daily bounds) | ✔ V10/V11/V15 | **Primary driver** |
| Allergies | ✔ (required) | ✔ | — | ✔ | — | ✔ (filtered foods) | — | ✔ V13 | Excludes foods |
| Dietary restrictions | ✔ (if the policy requires) | ✔ | — | ✔ | — | ✔ | — | ✔ V13 | Excludes foods |
| Diabetes type | ✔ | ✔ | — | — | — | — | — | — | Gate only |
| Conditions | ✔ (rule per code) | ✔ | — | — | — | — | — | — | Gate only (no condition-specific diet rule exists) |
| Medications | ✔ (policy rule) | ✔ | — | — | — | — | — | — | Gate only |
| DOB / sex / height / weight | ✔ only if the policy requires presence | ✔ | — | — | — | — | — | — | **None** (no approved target method: `targets.APPROVED_METHODS = {}`) |
| Confirmed meals | — | ✔ (future-dated → invalid) | — | — | ✔ (adjustment) | ✔ (keep / adjust / substitute) | ✔ (familiarity) | ✔ V21 | Preservation and familiarity |
| Glucose readings | — | ✔ (optional; future → invalid) | — | — | — | — | — | — | **None.** `glucose_context` → `adjustment_notes` (notes in the plan); `APPROVED_ADJUSTMENT_RULES = {}` |
| Glucose events (GB) | — | — | — | — | — | — | — | — | Lifecycle only: critical → one regeneration with the same rules; still critical → hold. Content is not glucose-informed. |

The four kinds of data:
- **Collected:** DOB, diabetes type (self), conditions, medications, readings, meals, time zone; plus the doctor's
  glucose targets, `dx.type` and the app alerts, which never reach GMP.
- **Validated:** everything in the bundle (strict contracts in SB and ML, identity checks in GB).
- **Influences generation:** targets, allergies, restrictions, confirmed meals; eligibility gates (diabetes type,
  conditions, medications). For real patients only the gates and the meals carry real data.
- **Stored or displayed only:** glucose readings (plan notes), DOB, sex, height, weight, the snapshot copy.

---

## 6. Integration gaps

Every gap below gives its description, repository, file and function, evidence, root cause, impact and recommended
correction.

**G1. No allergy data anywhere.**
- **Repo / file / function:** SB `patient_interface/lib/auth.dart` and `profile_screen.dart` (no field);
  `doctor_dashboard/js/pages/consultation.js` (no field); `backend/app/services/gmp_patient_data.py::build_bundle`
  (`AllergyField(status="not_collected")`).
- **Evidence:** a repository-wide search finds no allergy storage. The bundle hard-codes the status.
- **Root cause:** a collection point was never built (verified).
- **Impact:** every real plan is refused (`allergy_information_missing`).
- **Correction:**
  - SB: add a structured allergy record using the 14 ML allergen codes plus `confirmed_none`, recording who entered
    it and when (decide whether the patient, the doctor or both may enter it);
  - SB: map it in `build_bundle`.
  - No GB/ML change is needed.

**G2. No nutrition-target entry; glucose targets could be mistaken for nutritional ones.**
- **Repo / file:** SB dashboard `consultation.js` (`targets = {low, high, tir, tbr}`); SB `build_bundle`.
- **Evidence:** the target fields are glucose ranges only.
- **Root cause:** no clinician entry point exists (verified).
- **Impact:** `targets_missing` on every request; no plan.
- **Correction:**
  - SB: clinician entry of daily and per-slot nutrient ranges in the dashboard, with the approval fields that
    `TargetProvenance` already requires (supplied_by, role, approved_by, approved_at);
  - SB: map them to `TargetsField`.
  - Clinical: the content of the targets.

**G3. No authoritative glucose classification.**
- **Repo / file / function:** SB `gmp_patient_data.py::readings`; app `lib/common.dart::GlucoseLevel.of` and
  `lib/alert_rules.dart::alertFor`; dashboard `js/core/clinical.js::classify` and `js/core/protocols.js`; GB
  `app/gmp/contracts/config/clinical_safety_config.json`.
- **Evidence:** three unapproved copies of 54/70/180/250 exist. The dashboard uses per-patient targets; the app
  ignores them.
- **Root cause:** no approved protocol and no server-side classifier (verified).
- **Impact:** every reading is `unclassified`. The lifecycle can never trigger. App alerts and the doctor's view can
  disagree for patients with individual targets.
- **Correction:**
  - Clinical: approve the protocol(s) and the mapping to `normal / abnormal_controlled / critical`, including how
    to classify "low".
  - Engineering (SB): one server-side classifier that uses the approved protocol plus the doctor's individual
    targets from the latest consultation (the same resolution as dashboard `api.js` `effectiveTargets`), recording
    `classification_source` = protocol id and version plus targets source.
  - Later: make the app and dashboard read the same result.

**G4. Readings never pass through the server.**
- **Repo / file:** SB `patient_interface/lib/firestore_repositories.dart::add` (direct Firestore write);
  `backend/app/services/gmp_events.py` ("NOT WIRED", no caller).
- **Root cause:** verified.
- **Impact:** no glucose events reach GB; the critical lifecycle is unused.
- **Correction:** after G3, an ingestion point (an SB reading endpoint or a Firestore-triggered function) that
  classifies and calls `send_glucose_event`.

**G5. The doctor-confirmed diabetes type is ignored.**
- **Repo / file / function:** SB `gmp_patient_data.py::diabetes_type` (reads only `users.diabetesType`); dashboard
  `js/data/api.js` (latest `dx.type` wins).
- **Evidence:** `consultations[].dx.type` is available in `collect()` (consultations are already fetched) but unused.
- **Impact:** an eligibility decision may rest on self-report when a confirmed value exists.
- **Correction:**
  - SB: prefer the latest `dx.type`, mapped "Type 1" → `type1`, with `patient_reported=False` and source
    `doctor_consultation`; fall back to self-report.
  - The precedence needs supervisor confirmation (the dashboard already applies it).

**G6. Height and weight are never captured.**
- **Repo / file:** dashboard `consultation.js` (`exam: {weight: null, height: null,…}`, "the section was removed");
  app `summary_screen.dart::_weight` (placeholder).
- **Impact:** none today, because no approved policy requires them. They would block once a policy requires them.
- **Correction:** decide (product/clinical) whether they are needed; if so, restore the exam fields with a
  measured-on date, and map them in SB.

**G7. Sex is not collected.**
- **Repo:** SB (app and dashboard).
- **Impact and correction:** as G6.

**G8. Dietary restrictions are not collected.**
- **Repo:** SB.
- **Impact:** restricted patients cannot be served safely (the catalogue's dietary attributes are also unknown, see
  Phase 9).
- **Correction:** as G1, using the 4 ML restriction codes.

**G9. Real meals are never "measured".**
- **Repo / file:** SB `schemas/meal_analysis.py` (`source: Literal["ai_visual_estimate", "user_entered"]`);
  `gmp_patient_data.PORTION_SOURCES`; ML `preservation.preserve_meal`.
- **Impact:** with `accept_estimated_portions=False`, no real meal can be preserved, so the "keep the patient's
  meal" principle is inactive on real data.
- **Correction:** a clinical/product decision on estimated portions (a policy field already exists). No code change
  is needed until then.

**G10. Data that was dropped is invisible.**
- **Repo / file / function:** SB `gmp_patient_data.py::build_bundle` (`meals, _ = confirmed_meals(...)` discards
  `skipped`); `readings()` drops invalid values silently.
- **Impact:** GMP cannot tell the patient that N meals or readings were not usable.
- **Correction:** add counts (`skipped_meals`, `dropped_readings`) as provenance to the bundle. This is a contract
  minor version in SB and ML.

**G11. Reading provenance is not transmitted.**
- **Repo / file:** SB `readings()`; ML `contracts.GlucoseReadingEntry` (no source field).
- **Impact:** reliability unknown; must be fixed before any glucose-informed nutrition rule.
- **Correction:** add `source` (manual / meter / cgm) and optionally `device` to the contract.

**G12. The unit is implicit.**
- **Repo / file:** app `readingToData` (no unit); SB `readings()`.
- **Impact:** low today (mg/dL-only entry); a risk with future sensors or imports (**UNVERIFIED**).
- **Correction:** store `unit` at write time; SB refuses or converts only with an explicit unit (conversion
  factor = a documented standard, needs sign-off).

**G13. Window anchoring and silent truncation.**
- **Repo / file / function:** SB `gmp_patient_data.collect` (`since=now-90d`); `gmp_data_repository` `MAX_READINGS
  = 2000`.
- **Impact:** coverage is overstated if truncated. The window does not depend on the plan start or duration
  (acceptable while glucose is unused).
- **Correction:** report the actual covered period (first and last reading) and a `truncated` flag. The window
  length itself is a product/clinical decision.

**G14. Empty history versus not collected.**
- **Repo / file / function:** SB `readings()` / `confirmed_meals()` (empty → `not_collected`).
- **Impact:** ambiguity in assessments and notes.
- **Correction:** use `provided` with zero items when the source exists and the window is empty. The contract
  already allows this.

**G15. Glucose has no effect on plan content.**
- **Repo / file:** ML `generator.py` (only `adjustment_notes`); `glucose.APPROVED_ADJUSTMENT_RULES = {}`; GB
  `lifecycle.CONTROLLED_UPDATE_RULE = None`.
- **Impact:** a "critical regeneration" produces a plan with the same rules (a different seed only).
  Stakeholders must not be told plans are glucose-personalised.
- **Correction:**
  - Clinical: decide whether and how glucose context should change targets or meal choices.
  - Engineering then plugs approved rules into the existing `APPROVED_ADJUSTMENT_RULES` interface. No model is
    needed.

**G16. The patient time zone is not in the bundle.**
- **Repo / file:** SB `build_bundle`; GB uses the request's `time_zone`.
- **Impact:** low; device and profile zones could differ.
- **Correction:** include `users.timeZone` in the bundle; GB compares it and reports a mismatch.

**G17. Clinical data only from currently linked doctors.**
- **Repo / file / function:** SB `collect()` (`linked_doctors` → consultations, prescriptions).
- **Impact:** history from unlinked doctors is invisible. The latest dx is treated as the complete condition list.
- **Correction:** product decision; document it.

**G18. Duplicate band definitions.**
- **Repo:** SB app `common.dart`; GB `app/config.py` and `clinical_safety_config.json`; SB dashboard
  `clinical.js`/`protocols.js`.
- **Impact:** consistency and approval-tracking risk.
- **Correction:** one approved source served by SB (the dashboard comment already plans `GET /protocols`).

---

## 7. Test coverage

| Area | What exists | Type | Real or synthetic |
|---|---|---|---|
| SB bundle builder field mapping, explicit statuses, data minimisation, unmatched meals skipped, unknown profile values | `backend/tests/test_gmp_data.py` (15 tests incl. a golden fixture) | Unit / API (TestClient) | Synthetic dicts |
| SB real Firestore queries, patient isolation, replay protection, doctor link, revocation | `backend/tests/test_gmp_data_firestore.py` (6, opt-in emulator) | Integration (local emulator) | Synthetic documents |
| SB ↔ ML contract | ML `tests/test_meal_plan_bundle_sync.py` validates SB's golden bundle | Cross-repository contract | Synthetic golden fixture |
| GB bundle fetch, identity, errors | `tests/test_gmp_meal_plans.py`, `test_gmp_assessment.py` (fake data source, real ML library in-process) | Integration with mocks | Synthetic |
| GB glucose lifecycle (controlled, first critical, still critical, late readings, resolution, clearance, service assertion) | `tests/test_gmp_meal_plans.py` (about 12 tests) | Integration with mocks | Synthetic events |
| ML assessment, missing/invalid/contradictory data, controlled readings noted not used | `tests/test_meal_plan*.py` | Unit | Synthetic |
| Flutter GMP client and screens | `test/gmp_meal_plan_test.dart` (MockClient); opt-in `test/gmp_e2e_test.dart` against a local test-mode GB | Widget / E2E (local) | Synthetic |

**Not verified anywhere:**
- a real patient end to end (app → Firestore → SB → GB → plan);
- classification of real readings (none exists);
- reading ingestion → glucose event (not wired);
- units and provenance of readings;
- truncation at the reading cap;
- the doctor-confirmed diabetes type;
- the influence of glucose on generation (there is none to test);
- that patient fields reach the assessment from real Firestore documents. The emulator test covers the SB side only,
  and GB tests use fake bundles.

Mocked tests must not be described as real integration. The emulator tests verify real query behaviour on synthetic
data only.

---

## 8. Prioritised recommendations

**Engineering tasks (no clinical content invented):**

| Priority | Task | Repo |
|---|---|---|
| P0 | G1/G8: structured allergy and dietary-restriction records (patient and/or doctor entry, provenance) + bundle mapping | SB (app, dashboard, backend) |
| P0 | G2: clinician nutrition-target entry (daily and per slot) with approval metadata + bundle mapping | SB (dashboard, backend) |
| P1 | G5: use the doctor-confirmed diabetes type (after supervisor confirmation of precedence) | SB backend |
| P1 | G10/G13/G14: bundle provenance (skipped meals, dropped readings, covered period, truncation, "provided, empty") | SB + ML contract (minor version) |
| P1 | G11/G12: reading source and unit stored at write time and transmitted | SB app + backend + ML contract |
| P1 | G4: reading ingestion point (endpoint or trigger) ready to call a classifier and `send_glucose_event`; deliver behind a disabled flag until G3 is approved | SB |
| P2 | G16: patient time zone in the bundle, mismatch report in GB | SB + GB |
| P2 | G18: serve one protocol and band source from SB (`GET /protocols`) to the app and dashboard | SB |
| P2 | Real-data integration test: emulator-seeded patient → SB → GB → assessment (no mocks between services) | SB + GB |

**Clinical or supervisor decisions (must come from people, not code):**

| Priority | Decision |
|---|---|
| P0 | Approved glucose classification protocol(s) and the mapping to `normal / abnormal_controlled / critical` (including "low") |
| P0 | Nutrition target content per patient (or an approved method) |
| P1 | Whether glucose context may change nutrition targets or meal choices, and how (G15) |
| P1 | Whether estimated meal portions may be preserved (G9) |
| P1 | Source precedence for diabetes type; who may enter allergies and restrictions |
| P2 | Whether height, weight and sex are required; the glucose history window; staleness limits |

---

## 9. Recommended implementation plan (preserves the architecture and Phases 6–8)

1. **Phase 10B: complete the real patient record (SB engineering, P0).**
   - Allergy and restriction records (app and/or dashboard) and clinician nutrition-target entry with approval
     metadata.
   - Map all of them in `gmp_patient_data.build_bundle`.
   - No GB or ML change: the existing contract already carries them.
   - Tests: SB unit and emulator tests; the golden fixture updated; ML bundle-sync test.
2. **Phase 10C: bundle fidelity and provenance (SB + ML contract minor version, P1).**
   - Doctor-confirmed diabetes type, reading source and unit, skipped/dropped counts, covered period and truncation,
     "provided, empty", patient time zone.
   - Versioned contract (`PatientDataBundle` 1.1.0, still accepting 1.0.0, as plan content 1.0.0/1.1.0 does today).
3. **Phase 10D: glucose classification service (SB, only after clinical approval).**
   - A server-side classifier from the approved protocol and individual targets.
   - The ingestion point classifies each new reading and sends a glucose event (activates the existing GB
     lifecycle).
   - Classified readings appear in the bundle with `classification_source` = protocol and version.
4. **Phase 10E: approved glucose-informed planning (ML, only if clinicians approve a rule).**
   - Implement approved rules through `glucose.APPROVED_ADJUSTMENT_RULES` (the existing interface) and the validator
     (independent re-check).
   - No HMM, time-series or trained model unless a requirement and real data are demonstrated.
5. **Phase 10F: real-data integration verification.**
   - An emulator-seeded patient end to end (SB → GB → ML → plan), no mocks between services.
   - Then a pilot with consented real accounts under supervisor oversight.

---

## 10. Final assessment

**1. Does GMP currently receive real patient information?**
Yes, partly. DOB, self-reported diabetes type, doctor-entered conditions and active medication names arrive correctly
and are validated. Allergies, restrictions, sex, height, weight and nutrition targets always arrive as `not_collected`
because no source exists (height and weight are empty placeholders).

**2. Does GMP receive real glucose readings?**
Yes: values, UTC times and timing context from the last 90 days (capped at 2,000). They arrive without source or
unit, and only inside the bundle. No glucose events are sent.

**3. Are readings correctly classified?**
No. They are explicitly `unclassified`. This is honest, not a hidden default: SB has no authoritative classifier.
Unapproved classifiers exist only in the patient app (fixed bands) and the doctor dashboard (draft per-patient
protocols), and their results are not used.

**4. Does the ML engine use patient glucose information?**
No, not for plan content. It counts classifications for plan notes. The GB lifecycle reacts to classified critical
events (one regeneration, then a hold), but it receives none, and a regeneration would use the same rules.

**5. Which patient details influence meal generation today?**
- **In code:** nutrition targets, allergies and dietary restrictions (food filtering), the patient's confirmed meals
  (preservation and familiarity), and eligibility gates (diabetes type, conditions, medications, required fields).
- **With real data:** only the gates and confirmed meals have values. Without targets and allergies every real
  request is refused before any meal is chosen.

**6. What prevents genuinely personalised plans?**
- The missing patient inputs (allergies, restrictions, nutrition targets).
- No approved generation policy, templates or catalogue (Phase 9).
- No approved glucose classification.
- No approved rule linking glucose context to nutrition.
- Real meals cannot be preserved unless estimated portions are accepted.

**7. Most important technical improvement next.**
Phase 10B: build the System Backend collection and transmission path for allergies, dietary restrictions and
clinician-entered nutrition targets, with provenance and approval metadata. It needs no invented clinical content, uses
the existing contract, and removes the two refusals that stop every real request.

In parallel, request the clinical approval of a glucose classification protocol, so that Phase 10D (a server-side
classifier plus reading ingestion) can make glucose context real.

---

## Appendix: files inspected (read only)

**System Backend:**
- `backend/app/services/gmp_patient_data.py`, `backend/app/services/gmp_events.py`;
- `backend/app/repositories/gmp_data_repository.py`, `backend/app/repositories/doctor_repository.py` (`readings`,
  alerts), `backend/app/repositories/account_repository.py` (header);
- `backend/app/api/v1/gmp_data.py`, `backend/app/core/config.py` (`GMP_READINGS_WINDOW_DAYS`);
- `backend/app/schemas/gmp_patient_data.py`, `backend/app/schemas/clinical.py` (`ConsultationIn`),
  `backend/app/schemas/meal_analysis.py` / `services/meal_analysis/records.py` (portion sources);
- `backend/tests/test_gmp_data.py`, `backend/tests/test_gmp_data_firestore.py` (test lists);
- `patient_interface/lib/auth.dart`, `profile_screen.dart`, `firestore_repositories.dart`, `alert_rules.dart`,
  `common.dart`, `manual_reading.dart`, `summary_screen.dart`, `health_trends.dart`, `demo_data.dart` (search);
- `doctor_dashboard/js/pages/consultation.js`, `js/core/clinical.js`, `js/core/protocols.js`, `js/core/record.js`,
  `js/data/api.js`.

**GMP Backend:**
- `app/gmp/meal_plans/data_source.py`, `orchestrator.py`, `lifecycle.py`, `state.py`;
- `app/routers/gmp_meal_plans.py` (glucose-events route), `app/routers/glucose.py`;
- `app/gmp/contracts/safety_config.py`, `app/gmp/contracts/config/clinical_safety_config.json`, `app/config.py`;
- `tests/test_gmp_meal_plans.py` (test list).

**GMP ML:**
- `dms_ml/meal_plan/contracts.py`, `assessment.py`, `eligibility.py`, `targets.py`, `glucose.py`, `generator.py`,
  `restrictions.py`, `preservation.py`;
- `tests/test_meal_plan_bundle_sync.py`, `tests/test_meal_plan.py` (glucose test).
