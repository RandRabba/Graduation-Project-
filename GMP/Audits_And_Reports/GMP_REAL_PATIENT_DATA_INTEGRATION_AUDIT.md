# GMP Final Verification — Real Patient Data Integration Audit

**Date:** 26 December 2026 · **Type:** audit only (no code changed)
**Code audited:**
- DMS System Backend + patient app + doctor dashboard: shared baseline candidate `Documents\DMS_shared_baseline_candidate` (branch `candidate/gmp-shared-baseline`, with the B1 fix)
- GMP Backend: `Documents\patient_interface\backend`
- ML engine: `dms_ml.meal_plan` 1.3.0 in the ML repository

## Bottom line

**The data path from real patient records to GMP is built and correct, but a real patient cannot get a meal plan today.**

What works:
- GMP receives the patient's real System Backend data through an authenticated, patient-bound API, never touching the database directly.
- Every field carries an explicit status and source. Missing data stays missing and is never filled in.

What does not happen yet:
1. **Production generation always refuses.** The running service configures no approved generation policy, template registry or food catalogue. Every real request ends with `policy_not_approved` (plus catalogue/template refusals). This is by design, because none of these inputs has been clinically approved.
2. **Glucose readings do not influence the plan.**
   - The readings (up to 90 days of history) reach GMP correctly.
   - Every reading is `unclassified`, because the System Backend has no approved classifier.
   - No glucose adjustment rule is approved.
   - The critical-glucose lifecycle (one regeneration, hold, doctor clearance) is built and tested in GMP, but **not wired** to real readings.
3. **Clinician approvals have no user interface.** Nobody can approve nutrition targets or review allergies from the doctor dashboard; the endpoints exist only as an API. Without approved targets and confirmed allergies, every real patient is refused.
4. **Every plan seen so far was synthetic.** All plans shown on Android, in the browser or in tests came from the isolated demo or test mode, which replaces identity, the patient-data source, the engine configuration and the store.

**Real patient integration is therefore NOT complete.** Synthetic tests confirm the plumbing, not real-patient use.

---

## 1. Patient-data flow

```
 PATIENT APP (Flutter, candidate)                         DOCTOR DASHBOARD (candidate)
 ─ manual / sensor readings ──► Firestore patients/{uid}/readings      ─ consultations (dx.type, dx.conditions)
 ─ registration: dateOfBirth, diabetesType ──► users/{uid}             ─ prescriptions (drugName, status, endDate)
 ─ Patient Information screen ──► PUT /api/v1/me/patient-info/*        ✗ NO screen for nutrition targets,
   (allergies, restrictions, sex, height/weight)                         allergy review, or GMP hold clearance
 ─ meal photos ──► meal analysis ──► confirmed meals                     (API only: /patients/{id}/nutrition-targets…)
        │ (needs the Bahrain FCT: excluded → fails closed)
        ▼
 ┌──────────────────────── DMS SYSTEM BACKEND (owner of patient data) ────────────────────────┐
 │ GET /api/v1/gmp/patient-data-bundle      app/api/v1/gmp_data.py                              │
 │   checks: patient role + Firebase token (re-checked with revocation) + single-use service    │
 │           assertion (purpose gmp.patient_bundle, sub = the same uid)                         │
 │   reads:  GmpDataRepository → users/{uid}, linked doctors' consultations + prescriptions,    │
 │           patients/{uid}/readings (90-day window, ≤2000), confirmed meals, patients/{uid}/gmp*│
 │   builds: services/gmp_patient_data.build_bundle + services/patient_info.* (status per field)│
 │ glucose-event client services/gmp_events.py ─ ✗ NOT WIRED (no ingestion point, no classifier)│
 └───────────────────────────────────────────┬─────────────────────────────────────────────────┘
                                             │ HTTPS, PatientDataBundle 1.0.0 (JSON)
                                             ▼
 ┌──────────────────────────── GMP BACKEND (separate service) ────────────────────────────────┐
 │ routers/gmp_meal_plans.py   POST /gmp/meal-plans · GET /gmp/meal-plans/assessment|active|    │
 │                             history|status|{id} · clinician preview · hold clear · internal │
 │ identity.py      verifies the patient's Firebase ID token (uid ONLY from the token)          │
 │ data_source.py   SystemBackendClient.fetch_bundle → validates against the dms_ml contract,   │
 │                  rejects a bundle for another patient                                        │
 │ orchestrator.py  idempotency → hold check → bundle → snapshot (hash-bound, stored) →         │
 │                  assessment → generation → independent re-validation → atomic activation     │
 │ production_engine_config(): policy=None, registry=None, catalogue only if production-approved│
 │                  → TODAY EVERY REAL REQUEST IS REFUSED (policy_not_approved …)               │
 │ plan_store.py / lifecycle.py   plans, versions, holds, glucose episodes (Firestore in prod)  │
 └───────────────────────────────────────────┬─────────────────────────────────────────────────┘
                                             │ in-process library
                                             ▼
 ML ENGINE dms_ml.meal_plan 1.3.0: assessment.py · eligibility.py · restrictions.py · targets.py ·
           builder.py · generator.py · validator.py · glucose.py (APPROVED_ADJUSTMENT_RULES = {})
                                             │
                                             ▼
 PATIENT APP: "Next plan" card → GmpMealPlanScreen.forSession → GmpMealPlanService
   (Bearer = the signed-in patient's Firebase ID token; GMP_BACKEND_URL build define, default 127.0.0.1:8100)
```

The two backends talk **only** through the two authenticated HTTP endpoints (`patient-data-bundle`, `doctor-authorization`) and the GMP internal endpoints (glucose events, regeneration retry). GMP never opens the System Backend's database. **VERIFIED.**

## 2. Exact APIs and files

| Step | API | Files |
|---|---|---|
| Readings written | Firestore `patients/{uid}/readings` (`value` mg/dL, `at` Timestamp, `timing`, `source`) | candidate `patient_interface/lib/firestore_repositories.dart` (`readingToData`), `manual_reading.dart` (20–600 mg/dL) |
| Patient info written | `PUT /api/v1/me/patient-info/{allergies,dietary-restrictions,sex}`, `POST /me/patient-info/measurements` | candidate `backend/app/api/v1/patient_info.py`, `services/patient_info.py`, `repositories/patient_info_repository.py`; app `lib/gmp_patient_info*.dart` |
| Clinician data | `/api/v1/patients/{id}/patient-info/*`, `…/review`, `/patients/{id}/nutrition-targets` (create/submit/approve/reject) | same files, **API only** |
| Bundle | `GET /api/v1/gmp/patient-data-bundle` | `api/v1/gmp_data.py`, `services/gmp_patient_data.py`, `repositories/gmp_data_repository.py`, `schemas/gmp_patient_data.py`, `auth/service_assertions.py` |
| Doctor link | `GET /api/v1/gmp/doctor-authorization` | `api/v1/gmp_data.py` |
| Glucose events (not wired) | `POST /gmp/internal/glucose-events` (GMP side exists) | candidate `services/gmp_events.py`; GMP `routers/gmp_meal_plans.py`, `gmp/meal_plans/lifecycle.py` |
| GMP client | — | GMP `app/gmp/meal_plans/data_source.py`, `identity.py`, `service_auth.py` |
| Generation | `POST /gmp/meal-plans`, `GET /gmp/meal-plans/assessment` | GMP `orchestrator.py`, `routers/gmp_meal_plans.py`; ML `assessment.py`, `eligibility.py`, `generator.py`, `builder.py`, `validator.py` |
| Storage / retrieval | `GET /gmp/meal-plans/active · history · status · {plan_id}` | GMP `plan_store.py`, `state.py`, `app/store` (Firestore in prod) |
| Delivery | — | candidate `lib/gmp_meal_plan.dart`, `gmp_meal_plan_screen.dart`, `next_plan.dart` |

## 3. Glucose-reading integration

| Question | Finding | Status |
|---|---|---|
| Where stored | Firestore `patients/{uid}/readings`, written by the patient app (manual and sensor) and the simulator. The patient app and the System Backend use the same path and field names. | **VERIFIED** (code) |
| Which API gives them to GMP | `GET /api/v1/gmp/patient-data-bundle` → `glucose_readings` | **VERIFIED** |
| History or latest only | **History**: all readings in the last `GMP_READINGS_WINDOW_DAYS` = 90 days (max 2000), oldest first | **VERIFIED** (code + probe 1) |
| Correct patient | Query path `patients/{uid}` where uid = the authenticated patient. GMP rejects a bundle whose `patient_id` differs. | **VERIFIED** (code + integration s11) |
| Timestamps | Firestore Timestamp → timezone-aware UTC. Strings without a timezone are dropped, never guessed. Readings dated after the bundle are marked invalid by the ML assessment. | **VERIFIED** (probe 1) |
| Units | mg/dL only. The app accepts 20–600 mg/dL; the System Backend drops values outside 20–600, booleans and non-numbers (e.g. an mmol-like 6.1 is dropped, never converted). | **VERIFIED** (probe 1) |
| Timing context | `fasting / before_meal / after_meal / random` → `fasting / pre_meal / post_meal / random`; missing → `unknown` | **VERIFIED** |
| Classification | Always `unclassified` ("no authoritative classifier in the System Backend"). The doctor dashboard's colour bands are display-only and unapproved. | **NOT IMPLEMENTED** (needs an approved clinical classifier) |
| Patterns influence generation | **No.** With the tie-break seed fixed, 20 readings including `critical` give **identical meals** to no readings (probe 2). `glucose.APPROVED_ADJUSTMENT_RULES` is empty, so readings only produce a "not adjusted" note. | **NOT IMPLEMENTED** (by design until rules are approved) |
| Missing, outdated or incomplete readings | Missing → `not_collected`, and the plan can still be generated (readings are not a required field). Readings older than 90 days are excluded. There is no staleness rule, and none is needed while readings don't influence plans. | **VERIFIED** |
| Abnormal-controlled and critical safety rules | Fully implemented and tested in GMP: one regeneration per critical episode, hold if still critical, doctor clearance, abnormal-controlled = normal operation (`test_gmp_meal_plans.py`, 7 lifecycle tests passed). **But no real event can reach it:** `services/gmp_events.py` is "NOT WIRED" (readings go straight from the app to Firestore, and no classifier exists). | Lifecycle **VERIFIED** (synthetic) · real wiring **NOT IMPLEMENTED / BLOCKED** (classifier approval) |

## 4. Patient-information integration

"Sent" means the System Backend puts it in the bundle; "Used" means GMP's ML engine acts on it (probe 2, with the tie-break seed fixed).

| Field | Source in System Backend | Sent to GMP | Used by GMP | Status |
|---|---|---|---|---|
| Glucose readings | `patients/{uid}/readings` | yes, 90-day history, `unclassified` | presence and validity only; **meals unchanged** | Transfer **VERIFIED**; use **NOT IMPLEMENTED** |
| Glucose classification | — | always `unclassified` | lifecycle only with classified events (none arrive) | **NOT IMPLEMENTED** |
| Age (date of birth) | `users/{uid}.dateOfBirth` (patient registration) | yes | **not used** (meals unchanged 1950 vs 1970); required only if a policy lists it | Transfer **VERIFIED**; use **NOT IMPLEMENTED** (policy decision) |
| Sex | `patients/{uid}/gmp…` (Phase 10B) | yes | **not used** | same |
| Height / weight | Phase 10B measurements (latest; provenance patient/clinician; **no approval step**). Scale weigh-ins kept separate and **not sent** (user decision). | yes | **not used** (meals unchanged) | Transfer **VERIFIED**; approval decision open |
| BMI | — | no | no | **NOT IMPLEMENTED** (not computed anywhere; not invented) |
| Diabetes type | registration + latest consultation `dx.type`; a conflict → `unknown` | yes | **eligibility gate** (unknown → refuse); meals unchanged | **VERIFIED** |
| Conditions | latest consultation `dx.conditions` | yes | gate: a condition without an approved rule → refuse | **VERIFIED** (synthetic) |
| Medications | active, unexpired prescriptions; **names only, no doses** | yes | gate per policy (`block_when_active` → refuse; otherwise meals unchanged). No medication-specific meal logic. | **VERIFIED** (gate); no meal logic by design |
| Allergies | Phase 10B; unreviewed patient-reported → `unknown` (default setting) | yes | **hard gate and filter**: unknown → refuse; an allergen with unreviewed food data → every food excluded → refuse (fails closed) | **VERIFIED**; real use **BLOCKED** (reviewed allergen data and a review UI) |
| Dietary restrictions | same as allergies | yes | filter; unknown food attributes → refuse (fails closed) | same |
| Nutrition targets | clinician target sets; newest **approved**, else newest pending (pending → GMP refuses) | yes | **drives meal choice and portions** (different targets → different meals) | **VERIFIED**; real use **BLOCKED** (no approval UI; `GMP_NUTRITION_TARGET_APPROVER_UIDS` is empty by default, so nobody can approve) |
| Confirmed meal history | confirmed meal analyses where every component has a matched food record | yes | **preservation** (different history → different plan) | **PARTIALLY VERIFIED**: meal analysis fails closed without the excluded Bahrain file, so no real confirmed meals exist, and the GMP catalogue must contain the same food references |
| Name, email, phone, doses | — | **no** (data minimisation; probe 1: no leak) | — | **VERIFIED** |

## 5. ML input verification

- GMP validates every bundle against the pinned `dms_ml` `PatientDataBundle` contract and stores a hash-bound `PatientDataSnapshot` before assessment. Generation reads **only** from that snapshot. **VERIFIED.**
- The **real candidate System Backend `build_bundle`**, fed realistic synthetic Firestore documents, produces JSON that the GMP contract accepts unchanged: readings, medications, conditions, diabetes type and date of birth all survive, and invalid values are dropped (probe 1). **VERIFIED.**
- Over the **real HTTP connection** (integration harness, candidate System Backend ↔ GMP Backend): allergies, restrictions, sex, height, weight, diabetes type and all target states are carried correctly. **Readings, prescriptions, conditions and confirmed meals are NOT seeded in the harness**, so those have crossed the real connection only in unit-level form. **PARTIALLY VERIFIED** (an evidence gap, not a known defect).
- Missing data → explicit `not_collected` or `unknown`, reported to the patient as "not provided". It is never defaulted or zeroed (harness s04, probe 1). **VERIFIED.**

## 6. Meal-generation integration

| Check | Finding | Status |
|---|---|---|
| Real request from the Android app to GMP | The app sends the signed-in patient's Firebase ID token (`GmpMealPlanScreen.forSession`), and GMP verifies it and uses its uid | Code **VERIFIED**; on a device **BLOCKED** (needs production Firebase Auth) |
| GMP fetches the real bundle | Yes, with the patient's own token plus a service assertion. Exercised against the real candidate System Backend code (harness 15/15). | **VERIFIED** (test instance with test tokens) |
| Production generation | `production_engine_config()` → `policy=None`, `registry=None`, catalogue only if production-approved (none). **Every real request is refused.** Harness refusal codes include `policy_not_approved` for every patient, even with complete, approved data. | **BLOCKED** (clinical approvals) |
| Plans seen on Android, web and in tests | Produced by `demo/gmp_demo.py` / test fixtures, which **replace** the token verifier, data source, doctor authority, engine configuration (test-only USDA templates, synthetic policy, **synthetic targets**) and store | Synthetic only, as designed |
| Which fields change the plan (probe 2, seed fixed) | **Change meals:** nutrition targets, confirmed meal history. **Gates (refuse or allow):** allergies, restrictions, diabetes type, conditions, medications (per policy). **No effect:** glucose readings (any classification), height, weight, sex, age. | **VERIFIED** (synthetic) |
| Seed note | The variety tie-break seed hashes the **whole** bundle, so *any* data change reshuffles equally good choices. Without fixing the seed, every field looked "influential". The validator recomputes the seed and rejects a tampered plan (`validation_failed`). | Observation, not a defect |
| Storage and retrieval | Atomic activation, one active plan, history, plan by id restricted to the caller's own state; Firestore store verified on the emulator in earlier phases | **VERIFIED** (synthetic) |
| Delivery to Android | Plan, ingredients, quantities, 7/14/30/90 days, refusal and error states shown correctly (Android report). Production `GMP_BACKEND_URL` not set: default `http://127.0.0.1:8100`, and release builds block cleartext HTTP, so an HTTPS URL is needed at build time. | Display **VERIFIED** (demo); deployment config **NOT IMPLEMENTED** |

## 7. Missing, mocked, hardcoded or unused fields

| Item | Kind | Where |
|---|---|---|
| Generation policy, template registry, production catalogue | **Hard-wired to `None`** in production (refusal by design) | GMP `orchestrator.production_engine_config` |
| Glucose classification | **Hardcoded `unclassified`** | candidate `services/gmp_patient_data.readings` |
| Glucose adjustment rules | **Empty** | ML `glucose.APPROVED_ADJUSTMENT_RULES` |
| Glucose event sending | **Not wired** (client exists) | candidate `services/gmp_events.py`, `GMP_BACKEND_BASE_URL=""` |
| Age, sex, height, weight | **Sent but unused** (no policy requires them; targets come from the clinician) | ML `eligibility.py` note "not used: the plan follows the supplied nutritional targets" |
| BMI | **Not computed** | — |
| Medications | **Gate only**, names only | ML `eligibility.py` |
| Confirmed meals | **Empty in practice** (meal analysis fails closed without the Bahrain file) | candidate meal analysis |
| Doctor UI: target entry/approval, allergy/restriction review, hold clearance, assessment preview | **Missing** (API only) | `doctor_dashboard/` has no calls to these endpoints |
| Target approvers | **Empty by default** (`GMP_NUTRITION_TARGET_APPROVER_UIDS=[]`) | candidate `core/config.py` |
| Unreviewed patient allergies and restrictions | **Not accepted by default** (`GMP_ACCEPT_UNREVIEWED_…=False`) | candidate `core/config.py` |
| GMP backend URL in the app | **Default `127.0.0.1:8100`** | candidate `lib/gmp_meal_plan.dart` |
| Demo, synthetic targets and test templates | **Mock**, isolated: debug builds only; 0 strings in release; needs `DMS_GMP_DEMO_MODE=1` | GMP `demo/`, candidate `lib/gmp_demo.dart` |

Nothing clinical is fabricated. Every gap ends in a refusal or a "not provided" note, never a guess. **VERIFIED.**

## 8. Security and patient isolation

| Check | Finding | Status |
|---|---|---|
| Identity authenticated | GMP verifies the Firebase ID token (RS256, Google certificates, aud/iss = project, exp/iat). Without `DMS_FIREBASE_PROJECT_ID` → 503, so nothing is accepted unverified. | **VERIFIED** (code + unit tests); real Firebase **BLOCKED** |
| Patient bound to request | uid always comes from the token, never from the request body. The System Backend requires the patient role, re-checks revocation, and requires a single-use assertion whose subject equals the token's uid. | **VERIFIED** (harness s07–s09, System Backend `test_patient_isolation_uid_must_match`) |
| Cross-patient access | Patient routes read only the caller's own state; `GET /meal-plans/{id}` searches only the caller's versions; a foreign bundle is rejected; clinician routes require a System Backend–confirmed doctor link | **VERIFIED** (`test_patient_isolation`, harness s11, `test_doctor_authorization`) |
| Bypass of System Backend APIs | GMP has no System Backend database access; its data source is the HTTP client only | **VERIFIED** |
| Sensitive logging | GMP logs fixed messages and exception class names only; no tokens, ids or values. The System Backend test-instance log contained only synthetic test ids. | **VERIFIED** |
| Missing data never fabricated | Explicit statuses; refusals with structured reasons | **VERIFIED** |
| Safety rules intact | Allergy fail-closed, unapproved targets refused, one active plan, critical-episode rules (synthetic) | **VERIFIED** |
| Residual note | GMP read routes (`active`, `history`, `status`) don't check the patient role; it is enforced when GMP fetches the bundle. A non-patient account would only see its own (empty) state, so nothing leaks. | Observation |
| Residual note | GMP stores the full bundle snapshot (including the 90-day readings) for auditability; this is intended, but it is sensitive data at rest in GMP | Observation |

## 9. Tests and evidence (this audit)

| Evidence | Result |
|---|---|
| GMP↔DMS integration harness, real candidate System Backend code ↔ real GMP app over HTTP (test tokens, in-memory store) | **15 / 15 passed** (bundle median 0.33 s). Refusal codes: `policy_not_approved` + `targets_missing` / `targets_not_approved`. |
| Candidate System Backend `tests/test_gmp_data.py` + `tests/test_patient_info.py` | **39 passed, 1 skipped** |
| GMP Backend `test_gmp_meal_plans` (isolation, critical lifecycle, holds), `test_gmp_assessment`, `test_gmp_system_backend_client`, `test_gmp_reading_safety`, `test_gmp_demo`, `test_gmp_h4_bypasses` | **143 passed** |
| Probe 1: real `build_bundle` → GMP contract (synthetic Firestore docs) | history kept, invalid readings dropped, all `unclassified`, medications names only, no name/email/dose leak |
| Probe 2: field sensitivity, engine 1.3.0, seed fixed | results in section 6 |
| Repository integrity | ML, GMP Backend and DMS System Backend **identical**; candidate **identical** to its post-B1 state |

Probe scripts and outputs are in `<local temporary folder>` (temporary folder). No production Firebase access; no real patient data used.

## 10. Remaining tasks before GMP is complete

### A. Clinical and governance decisions (not code; these block real plans)

| # | Task |
|---|---|
| A1 | Approve a production **generation policy** (eligible diabetes types, required patient fields, condition and medication rules, portion and variety rules) |
| A2 | Approve a **template registry** (reviewed meal templates) and a **production food catalogue** with reviewed allergen and diet attributes (USDA or licensed Bahrain) |
| A3 | Approve a **glucose classifier** (normal / abnormal-controlled / critical) and decide whether any **glucose adjustment rule** applies. If none, record that glucose does not change meals. |
| A4 | Name the **target approvers** (`GMP_NUTRITION_TARGET_APPROVER_UIDS`), and decide on **measurement approval** and whether age, sex, height, weight or BMI are required |
| A5 | Bahrain FCT licence, or confirm a USDA-only meal analysis, so confirmed meals exist |

### B. Engineering (can be built now; small to medium)

| # | Task | Size |
|---|---|---|
| B1 | **Doctor dashboard screens**: nutrition targets (create/submit/approve/reject), allergy and restriction review, GMP assessment preview and hold clearance (APIs already exist) | Medium |
| B2 | **Glucose ingestion and event wiring**: a backend reading endpoint or Firestore trigger → classify (once A3 exists) → `send_glucose_event` → GMP; configure `GMP_BACKEND_BASE_URL` | Medium, needs A3 |
| B3 | Wire the **approved policy, registry and catalogue** into `production_engine_config()` (pinned by hash, like the catalogue) | Small, needs A1/A2 |
| B4 | **Deployment configuration**: HTTPS `GMP_BACKEND_URL` for the app build; `DMS_SYSTEM_BACKEND_URL`, `DMS_FIREBASE_PROJECT_ID`, shared service secrets, Firestore store, CORS | Small |
| B5 | Extend the integration harness to seed **readings, prescriptions, conditions and confirmed meals** (close the evidence gap) | Small, test only |
| B6 | One **real end-to-end run** with a non-production Firebase project: real sign-in → bundle → plan → Android | Small, needs a project |

## 11. Updated GMP completion estimate

| Area | Weight | Done | Notes |
|---|---|---|---|
| System Backend patient-data API and contract | 15 % | 90 % | evidence gap B5 |
| GMP Backend (identity, orchestration, lifecycle, storage) | 20 % | 95 % | |
| ML engine code (assessment, generation, validation) | 15 % | 95 % | |
| Approved production inputs (policy, templates, catalogue) | 15 % | 0 % | A1/A2, B3 |
| Glucose integration (transfer, classification, wiring, rules) | 10 % | 30 % | transfer + lifecycle done; A3, B2 missing |
| Clinician workflows in the doctor dashboard | 10 % | 10 % | APIs only (B1) |
| Patient app delivery and deployment | 10 % | 80 % | B4 |
| Real-environment verification (real Firebase, device, deployment) | 5 % | 10 % | B6 |
| **Overall** | 100 % | **≈ 60 %** | |

- **Engineering (code) completion: about 85–90 %.**
- **Readiness to generate plans for real patients: about 60 %.** The remaining 40 % is mostly the clinical approvals (A1–A5) plus the doctor screens and glucose wiring (B1, B2), which depend on them.
- The earlier "engineering complete" verdict described the code paths tested with synthetic data. It did not cover real-patient generation, which this audit shows is blocked.
