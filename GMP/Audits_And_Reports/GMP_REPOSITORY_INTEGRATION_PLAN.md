# GMP — Repository Integration Plan (preparation only)

**Date:** 27 December 2026 · **Type:** read-only preparation · **Status:** waiting for Rand's review

Nothing was changed. No branch was created, no file staged, committed, pushed, merged, deleted or renamed, and no configuration, clinical data or approval was touched. Repositories were read only with `git --no-optional-locks`.
The comparison used:
- read-only scripts in the session scratch folder (`scratchpad\integration\`);
- the per-file SHA-256 manifests of the backups taken when each candidate was created.

**GMP vs DMS:** GMP is the meal-plan system (ML `dms_ml.meal_plan`, GMP Backend, GMP screens, the GMP APIs of the System Backend). Glucose forecasting, meal photo analysis and other DMS features are **not GMP**. They appear below only because they sit uncommitted in the same System Backend working tree, and they are kept in their own integration group.

## Summary

| Measure | Count |
|---|---|
| Files proposed for migration (copied / applied from candidates) | **172** (ML 34, GMP Backend 8, System Backend monorepo 130) |
| of which new files | 130 |
| of which modifications of existing files | **42** |
| Deletions / renames | 0 |
| System Backend files that are DMS, not GMP (already uncommitted in the active repo, identical) | 59 |
| Upstream GitHub `main` files the System Backend must first catch up with (37 commits, brought by git, not by copying) | 242 |
| Unresolved content conflicts (three-way: base manifest / candidate / active) | **0** |
| Already-resolved 3-way merges to re-review (active local change merged onto GitHub main) | 17 |
| Structural conflicts / risks needing a decision | 7 (section 6) |
| Unresolved project-lead decisions | **9** (section 10) |
| Recommended first integration group | **M1 → M6 (ML library) in an integration branch of the active ML repo** (section 5) |

## 1. Repository inventory

| Repository | Path | Branch @ HEAD | Remote | Working tree (`status -uall`) | Backups |
|---|---|---|---|---|---|
| ML (authoritative) | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `ml-improvements` @ `59020ae` (local `main` exists) | **none** (local only) | 266 entries | `DMS_backups\2026-12-27_pre_phase3_ML` (zip + bundle + manifest), earlier |
| GMP Backend (authoritative) | `Documents\patient_interface` | `gmp-stage1-contracts` @ `c5a1ca9` (local `main` exists) | **none** (local only) | 93 entries | `DMS_backups\2026-12-27_pre_phase3_GMP`, earlier |
| System Backend monorepo (authoritative) | `Documents\DMS_System_Backend` | `main` @ `efd1e25` (2026-12-10) | `origin` = GitHub `RandRabba/Graduation-Project-` | 110 entries | `DMS_backups\2026-12-26_pre_shared_baseline` (zip + bundle + manifest) |
| ML candidate | `Documents\GMP_ML_candidate` | copy at `59020ae` | — | 289 entries | `2026-12-27_pre_meal_replacement`, `2026-12-27_pre_readiness_workstreams` |
| GMP Backend candidate | `Documents\GMP_Backend_candidate` | copy at `c5a1ca9` | — | 96 entries | same |
| Shared baseline candidate | `Documents\DMS_shared_baseline_candidate` | `candidate/gmp-shared-baseline` @ `b1d2ee2` (= GitHub `main`) | origin (GitHub) | 130 entries | `2026-12-26_candidate_pre_phase2_doctor_review`, `2026-12-27_candidate_phase2_partial_doctor_review`, `2026-12-27_pre_meal_replacement` |

**Key facts:**
- The active System Backend `main` (`efd1e25`) is an **ancestor** of GitHub `main` (`b1d2ee2`) and **37 commits behind** it. The active clone does not contain `b1d2ee2`, so a `git fetch` is needed (authorization).
- The ML and GMP Backend repositories have **no remote**: the backups are their only off-repository copy.
- **Dependencies:**
  - The ML library needs only pydantic at runtime; the full ML test suite needs the ML `.venv` (scikit-learn, joblib).
  - The GMP Backend imports `dms_ml.meal_plan` in-process (PYTHONPATH or package install).
  - The System Backend has its own `backend\.venv`.
  - The Flutter apps build with Flutter 3.44.1; the shared candidate's lockfile needs Dart ≥ 3.12.

## 2. Candidate versus active (three-way, base = backup manifest at candidate creation)

| Pair | Same | Candidate new | Candidate modified | Active changed since the copy | Both changed (conflict) |
|---|---|---|---|---|---|
| ML | 344 | 23 | 11 | 0 | 0 |
| GMP Backend | 269 | 3 | 5 | 0 | 0 |
| System Backend monorepo | see below | 104 | 26 (vs GitHub `main`) | 0 | 0 |

**System Backend in detail:**
- The candidate = GitHub `main` `b1d2ee2` + the active repo's uncommitted work (already 3-way merged) + the candidate's own work.
- Of the active repo's 110 uncommitted entries:
  - **92** are byte-identical in the candidate (after line-ending normalisation);
  - **17** were merged onto GitHub `main` (they differ by design: `.env.example`, `README.md`, `me.py`, `patients.py`, `router.py`, `config.py`, `requirements.txt`, `fake_firestore.py`, `firebase/README.md`, `firestore.rules`, `auth.dart`, `auth_screen.dart`, `l10n.dart`, `next_plan.dart`, `profile_screen.dart`, `gmp_meal_plan.dart`, `gmp_meal_plan_screen.dart`);
  - **1** is absent on purpose: `backend/data/bahrain_food_database.json` (BFCT, excluded by decision; it must stay untouched and untracked in the active repo).
- The active repo has **not** changed since the 26 Dec snapshot (0 `active_newer`).

## 3. Flutter canonical-app recommendation

| Aspect | Older app (`Documents\patient_interface\lib`) | Shared candidate app (`DMS_shared_baseline_candidate\patient_interface`) |
|---|---|---|
| Files | 26 lib, 3 tests | 58 lib, 43 tests (580 passing) |
| Authentication | own JWT via `api.dart` against the legacy `patient_interface/backend` `/auth` routes, `flutter_secure_storage` | **Firebase Auth** (same identity as the System Backend and GMP Backend) |
| Data | legacy REST backend | Cloud Firestore + System Backend API + GMP Backend API |
| GMP | **none** (`next_plan.dart` is a static demo with hard-coded values) | request, assessment, plan, history, hold, patient information, **meal replacement**, debug demo |
| Other features | AI chat tab (`ai_screen.dart`) | doctor link, medications / doses, reminders, weight + BLE scale, health reports (PDF), push (B1 fix), help, time-zone sync |
| Dependencies | http, secure storage, notifications, image_picker | + firebase_core / auth / messaging, cloud_firestore, flutter_blue_plus, printing |
| Lineage | separate local repo | the GitHub monorepo app (`origin` main) |

**Recommendation:** the shared candidate app is suitable as the canonical patient app.
- It is the only app with the GMP screens.
- It uses the same Firebase identity the GMP Backend verifies.
- It is on the GitHub lineage, and it is the tested one (580 tests; Android emulator 26 Dec; replacement screen pending on Android).

**Losses if adopted:**
- the **AI chat tab** (`ai_screen.dart`);
- the legacy JWT client (`api.dart`), which is obsolete with Firebase.

Decision PL-05 decides whether the AI chat is ported or retired. Until then the older app stays untouched (as required).

## 4. File-by-file migration manifest

Destination path = the same relative path in the authoritative repository (no renames). "new" files do not exist in the destination. For "modify", the destination file equals the base, so the candidate file replaces it with no lost active work: the destination's own uncommitted changes since the base are **0** (three-way check).

### 4.1 ML → `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` (integration groups M1–M6)

| Group | Kind | Path | Feature / phase |
|---|---|---|---|
| M1 | new | `data/usda_foundation/usda_fdc_foundation_2026-10-29.source.json` | Phase 3 USDA source (CC0, 7.8 MB, canonical pin) |
| M1 | new | `dms_ml/meal_plan/catalogue_source_usda.py` | Phase 3 USDA source layer |
| M1 | new | `scripts/build_usda_foundation_source.py` | Phase 3 USDA source builder |
| M2 | modify | `dms_ml/meal_plan/assessment.py` | Phase 3 slot-category mapping, optional B/L/D |
| M2 | modify | `dms_ml/meal_plan/builder.py` | Phase 3 category-aware slots |
| M2 | modify | `dms_ml/meal_plan/catalogue_check.py` | Phase 3 checker + D7 C3 provenance check |
| M2 | modify | `dms_ml/meal_plan/catalogue_publish.py` | Phase 3 USDA publish + D7 provenance |
| M2 | modify | `dms_ml/meal_plan/catalogue_recipes.py` | Phase 3 recipe categories |
| M2 | modify | `dms_ml/meal_plan/contracts.py` | Phase 3 categories + replacement record + NutrientSource (D7) |
| M2 | modify | `dms_ml/meal_plan/generator.py` | Phase 3 slot categories in plans |
| M2 | modify | `dms_ml/meal_plan/templates.py` | Phase 3 template categories / fits_slot |
| M3 | modify | `dms_ml/meal_plan/__init__.py` | module list |
| M3 | modify | `dms_ml/meal_plan/validator.py` | Independent validator: V23 + cross-category V14 |
| M3 | new | `dms_ml/meal_plan/category_rules.py` | Category rules + doctor-review matrix |
| M3 | new | `dms_ml/meal_plan/replacement.py` | Meal replacement engine |
| M4 | new | `dms_ml/meal_plan/allergen_evidence.py` | Workstream 1 allergen evidence |
| M4 | new | `dms_ml/meal_plan/catalogue_candidate.py` | Workstream 2 candidate catalogue |
| M4 | new | `dms_ml/meal_plan/policy_proposal.py` | Workstream 3 policy proposal |
| M4 | new | `dms_ml/meal_plan/template_candidate.py` | Workstream 3 template validation |
| M5 | new | `data/allergen_evidence/gmp_allergen_evidence_candidate_v1.json` | Workstream 1 candidate data |
| M5 | new | `data/candidate_catalogue/gmp_candidate_catalogue_v1.json` | Workstream 2 candidate data |
| M5 | new | `data/candidate_policy/gmp_policy_proposal_v1.json` | Workstream 3 candidate data (all clinical values empty) |
| M5 | new | `data/candidate_templates/gmp_template_validation_v1.json` | Workstream 3 report data |
| M5 | new | `data/category_rules/gmp_category_matrix_candidate_v1.json` | Workstream 4 candidate matrix |
| M5 | new | `data/phase3_drafts/food_reviews_draft.json` | Phase 3 drafts (candidate, nothing approved) |
| M5 | new | `data/phase3_drafts/template_definitions_draft.json` | Phase 3 drafts (candidate, nothing approved) |
| M5 | new | `docs/food_data/phase3_review/PHASE3_REVIEW_WORKSHEET.md` | Phase 3 review worksheet |
| M5 | new | `scripts/build_allergen_evidence_candidate.py` | Workstream 1 builder |
| M5 | new | `scripts/build_phase3_drafts.py` | Phase 3 drafts builder |
| M5 | new | `scripts/build_readiness_packages.py` | Workstreams 2-4 builder |
| M6 | modify | `tests/test_meal_plan.py` | Phase 3 (optional main meals assertion) |
| M6 | new | `tests/test_meal_replacement.py` | Replacement tests |
| M6 | new | `tests/test_phase3_catalogue_categories.py` | Phase 3 tests |
| M6 | new | `tests/test_readiness_workstreams.py` | Workstream tests |

### 4.2 GMP Backend → `Documents\patient_interface` (groups B1–B3)

| Group | Kind | Path | Feature / phase |
|---|---|---|---|
| B1 | modify | `backend/app/gmp/meal_plans/library.py` | expose replacement + category_rules modules |
| B1 | modify | `backend/app/gmp/meal_plans/orchestrator.py` | Phase 3 pinned registry / policy / slot mapping + category rules config |
| B2 | modify | `backend/app/gmp/meal_plans/plan_store.py` | replacement assessment collection |
| B2 | modify | `backend/app/routers/gmp_meal_plans.py` | 4 replacement endpoints (API contract addition) |
| B2 | new | `backend/app/gmp/meal_plans/replacements.py` | meal replacement workflow |
| B3 | modify | `backend/tests/test_gmp_demo.py` | check count 22 -> 23 |
| B3 | new | `backend/tests/test_gmp_meal_replacement.py` | replacement tests |
| B3 | new | `backend/tests/test_gmp_phase3_production_config.py` | Phase 3 production-config tests |

### 4.3 System Backend monorepo → `Documents\DMS_System_Backend` (S0 git catch-up, then S1–S5)

**S0:** bring the integration branch to GitHub `main` `b1d2ee2` with git (fetch + branch). This is a fast-forward of `efd1e25` (37 commits, 242 files: 106 added, 129 modified, 7 deleted upstream). It is done by git on a **clean** integration worktree, never by copying files over the dirty `main` working tree.

**Then apply the candidate working-tree delta.** Origin column:
- `identical` = already present, uncommitted, in the active repo;
- `merged` = the active local change 3-way merged onto GitHub main;
- `new` = candidate-only work.

| Group | Kind | Path | Origin | Feature |
|---|---|---|---|---|
| S1 | new | `backend/app/api/v1/glucose_forecast.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/repositories/glucose_forecast_repository.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/schemas/glucose_forecast.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/README.md` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/__init__.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/client.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/contract_v1_0/ErrorResponse.schema.json` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/contract_v1_0/FastingForecastRequest.schema.json` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/contract_v1_0/FastingForecastResponse.schema.json` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/errors.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/outcomes.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/provenance.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/records.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/schemas.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/selection.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/services/glucose_forecast/transport.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/tests/fixtures/ml_glucose_a1_responses.json` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/tests/ml_client_fakes.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/tests/test_glucose_forecast_api.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/tests/test_glucose_forecast_client.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/tests/test_glucose_forecast_outcomes.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/tests/test_glucose_forecast_persistence_api.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/tests/test_glucose_forecast_records.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/tests/test_glucose_forecast_selection.py` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `firebase/tests/glucose_forecasts.rules.test.js` | identical | DMS (NOT GMP): glucose forecasting client |
| S1 | new | `backend/app/api/v1/meal_analyses.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/repositories/meal_analysis_repository.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/schemas/daily_nutrition.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/schemas/meal_analysis.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/schemas/meal_history.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/meal_analysis/__init__.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/meal_analysis/daily_nutrition.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/meal_analysis/history.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/meal_analysis/image.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/meal_analysis/records.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/meal_analysis/schemas.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/meal_analysis/service.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/meal_analysis/vision.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/nutrition/__init__.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/nutrition/bahrain.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/nutrition/calculation.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/nutrition/matching.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/nutrition/models.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/services/nutrition/usda.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/tests/meal_fakes.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/tests/test_daily_nutrition.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/tests/test_meal_analyses_api.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/tests/test_meal_analysis_service.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/tests/test_meal_analysis_vision.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/tests/test_meal_history.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/tests/test_meal_time_zone_snapshot.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/tests/test_nutrition_bahrain.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/tests/test_nutrition_matching_calculation.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/tests/test_nutrition_usda.py` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `firebase/tests/meal_analyses.rules.test.js` | identical | DMS (NOT GMP): meal photo analysis / nutrition |
| S1 | new | `backend/app/schemas/time_zone.py` | identical | DMS (NOT GMP; GMP reuses the patient time zone) |
| S1 | new | `backend/app/services/patient_time_zone.py` | identical | DMS (NOT GMP; GMP reuses the patient time zone) |
| S1 | new | `backend/tests/test_patient_time_zone.py` | identical | DMS (NOT GMP; GMP reuses the patient time zone) |
| S1 | new | `backend/tests/test_time_zone_api.py` | identical | DMS (NOT GMP; GMP reuses the patient time zone) |
| S2 | modify | `backend/.env.example` | merged | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | modify | `backend/README.md` | merged | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/app/api/v1/gmp_data.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | modify | `backend/app/api/v1/me.py` | merged | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/app/api/v1/patient_info.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | modify | `backend/app/api/v1/patients.py` | merged | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | modify | `backend/app/api/v1/router.py` | merged | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/app/auth/service_assertions.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | modify | `backend/app/core/config.py` | merged | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | modify | `backend/app/repositories/account_repository.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/app/repositories/gmp_data_repository.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/app/repositories/patient_info_repository.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/app/schemas/gmp_patient_data.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/app/schemas/patient_info.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/app/services/gmp_events.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/app/services/gmp_patient_data.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/app/services/patient_info.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | modify | `backend/requirements.txt` | merged | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | modify | `backend/tests/fake_firestore.py` | merged | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/tests/fixtures/gmp/patient_data_bundle_complete_golden.json` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/tests/fixtures/gmp/patient_data_bundle_golden.json` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/tests/test_gmp_data.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/tests/test_gmp_data_firestore.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/tests/test_patient_info.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S2 | new | `backend/tests/test_patient_info_firestore.py` | identical | GMP patient-data API, patient info, service assertions, gmp_events client, config |
| S3 | modify | `firebase/README.md` | merged | Firestore rules / indexes / rules tests (GMP server-only collections + DMS) |
| S3 | modify | `firebase/firestore.indexes.json` | identical | Firestore rules / indexes / rules tests (GMP server-only collections + DMS) |
| S3 | modify | `firebase/firestore.rules` | merged | Firestore rules / indexes / rules tests (GMP server-only collections + DMS) |
| S3 | new | `firebase/tests/gmp_internal.rules.test.js` | identical | Firestore rules / indexes / rules tests (GMP server-only collections + DMS) |
| S3 | new | `firebase/tests/gmp_patient_info.rules.test.js` | identical | Firestore rules / indexes / rules tests (GMP server-only collections + DMS) |
| S3 | new | `firebase/tests/users_profile.rules.test.js` | identical | Firestore rules / indexes / rules tests (GMP server-only collections + DMS) |
| S4 | modify | `doctor_dashboard/README.md` | merged | Doctor dashboard Phase 2 clinical review |
| S4 | modify | `doctor_dashboard/assets/css/style.css` | merged | Doctor dashboard Phase 2 clinical review |
| S4 | new | `doctor_dashboard/js/data/clinical-review.js` | new | Doctor dashboard Phase 2 clinical review |
| S4 | modify | `doctor_dashboard/js/data/http.js` | merged | Doctor dashboard Phase 2 clinical review |
| S4 | modify | `doctor_dashboard/js/i18n/ar.js` | merged | Doctor dashboard Phase 2 clinical review |
| S4 | modify | `doctor_dashboard/js/i18n/en.js` | merged | Doctor dashboard Phase 2 clinical review |
| S4 | new | `doctor_dashboard/js/pages/review.js` | new | Doctor dashboard Phase 2 clinical review |
| S4 | new | `doctor_dashboard/js/ui/clinical-review-ui.js` | new | Doctor dashboard Phase 2 clinical review |
| S4 | modify | `doctor_dashboard/js/ui/layout.js` | merged | Doctor dashboard Phase 2 clinical review |
| S4 | modify | `doctor_dashboard/package.json` | merged | Doctor dashboard Phase 2 clinical review |
| S4 | new | `doctor_dashboard/review.html` | new | Doctor dashboard Phase 2 clinical review |
| S4 | new | `doctor_dashboard/tests/clinical-review-ar.test.js` | new | Doctor dashboard Phase 2 clinical review |
| S4 | new | `doctor_dashboard/tests/clinical-review-integration.test.js` | new | Doctor dashboard Phase 2 clinical review |
| S4 | new | `doctor_dashboard/tests/clinical-review-mock.test.js` | new | Doctor dashboard Phase 2 clinical review |
| S4 | new | `doctor_dashboard/tests/clinical-review.test.js` | new | Doctor dashboard Phase 2 clinical review |
| S4 | new | `doctor_dashboard/tests/support/review_test_server.py` | new | Doctor dashboard Phase 2 clinical review |
| S5 | modify | `patient_interface/android/app/src/debug/AndroidManifest.xml` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | modify | `patient_interface/android/app/src/main/AndroidManifest.xml` | merged | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | modify | `patient_interface/lib/auth.dart` | merged | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | modify | `patient_interface/lib/auth_screen.dart` | merged | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/lib/gmp_demo.dart` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/lib/gmp_meal_plan.dart` | merged | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/lib/gmp_meal_plan_screen.dart` | merged | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/lib/gmp_meal_replacement_screen.dart` | new | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/lib/gmp_patient_info.dart` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/lib/gmp_patient_info_screen.dart` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | modify | `patient_interface/lib/l10n.dart` | merged | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | modify | `patient_interface/lib/next_plan.dart` | merged | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | modify | `patient_interface/lib/profile_screen.dart` | merged | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/lib/time_zone_sync.dart` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/test/gmp_demo_e2e_test.dart` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/test/gmp_demo_test.dart` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/test/gmp_e2e_test.dart` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/test/gmp_meal_plan_test.dart` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/test/gmp_meal_replacement_test.dart` | new | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/test/gmp_patient_info_e2e_test.dart` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/test/gmp_patient_info_test.dart` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/test/gmp_replacement_demo_e2e_test.dart` | new | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/test/push_auto_init_test.dart` | new | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |
| S5 | new | `patient_interface/test/time_zone_sync_test.dart` | identical | Patient app: GMP screens, patient info, replacement, B1 FCM fix, time-zone sync |

Upstream (S0) file list: `git diff --name-status efd1e25 b1d2ee2` (saved as `scratchpad\integration\sb_upstream.txt`; not repeated here because git applies it).

## 5. Dependency graph and migration order

```
M1 USDA source layer + data  ->  M2 Phase 3 engine changes (contracts, templates, assessment, builder, generator,
                                   recipes, publish, check)  ->  M3 validator V23 + category rules + replacement
                                ->  M4 readiness modules (allergen evidence, candidate catalogue, template
                                   validation, policy proposal)  ->  M5 scripts + candidate data + worksheet
                                ->  M6 tests            [targeted ML tests after each; full ML suite after M6]
M6 done  ->  B1 Phase 3 production config (orchestrator, library)  ->  B2 replacement (plan_store, replacements,
            router)  ->  B3 tests                         [backend suite with the integrated ML on PYTHONPATH]
S0 git catch-up to b1d2ee2  ->  S1 DMS uncommitted work (separate commits, NOT GMP; only if PL-02 says so)
                           ->  S2 GMP System Backend APIs  ->  S3 Firebase rules / indexes  ->  S4 dashboard
                           ->  S5 patient app (needs B2 contract for replacement screens)
                                                          [System Backend, rules, npm, Flutter suites]
All groups done -> cross-repo checks: GMP<->System Backend harness (15), demo E2E, Flutter opt-in E2E, Firestore
emulator suites (GMP 100+, System Backend), Android replacement screen
```

**Order rationale:**
1. The ML library is the dependency of everything else and has 0 conflicts. **M1–M6 is the recommended first group.**
2. Then the GMP Backend, which imports it.
3. Then the System Backend monorepo, whose patient app depends on the backend replacement contract (B2).

## 6. Conflicts and risks

| # | Risk | Evidence | Mitigation / decision |
|---|---|---|---|
| R1 | System Backend `main` is 37 commits behind GitHub; its working tree has 110 uncommitted entries | git ancestry; status | S0 on a separate clean worktree / branch; never fast-forward the dirty `main`; PL-01 authorizes the fetch |
| R2 | 17 active local changes were 3-way merged by hand onto GitHub main | section 2 | Review each diff before committing S2 / S5; run the suites |
| R3 | DMS (non-GMP) uncommitted work, 59 files (forecasting, meal analysis, time zone), is mixed into the same tree | grouping | Separate commits (S1), labelled DMS; or leave uncommitted (PL-02) |
| R4 | BFCT database must not be committed (licence) and must not be lost | absent from the candidate by decision | Keep untracked; add an ignore rule only if PL-03 agrees |
| R5 | Two Flutter apps; the older one has an AI chat tab and legacy JWT auth | section 3 | PL-05; keep the older app untouched until decided |
| R6 | The GMP Backend repo also hosts legacy DMS routes (auth, alerts, caregivers, chat, reminders, glucose) duplicating System Backend functions | `backend/app/main.py` routers | PL-06: keep as-is (no change in this integration) or retire later |
| R7 | GMP Firestore indexes (FIRESTORE.md) are not in the monorepo `firestore.indexes.json` (0 `gmp_mealplan` entries); the new replacement-assessment collection is undocumented | grep | PL-07 decides the Firebase project for GMP; add indexes in the right repo afterwards (separate task) |
| R8 | API contract additions: 4 replacement endpoints, `MealPlan` optional `replacement`, `FoodSnapshot.nutrient_sources`, validator V23 (23 checks), new refusal codes, `PlanVersion.trigger` value | candidate code | Additive and backward compatible (optional fields dropped when absent, so content hashes are unchanged); ML and Backend must be integrated together (B after M) |
| R9 | Environment variables: GMP Backend adds `DMS_GMP_CATEGORY_RULES_PATH` / `_SHA256` (optional, unset = fail safe); the System Backend `.env.example` does not document `GMP_SERVICE_SECRET` / `GMP_BACKEND_BASE_URL` | config grep | No secret is in any file; document the variables (separate task) |
| R10 | Test incompatibilities: `test_gmp_demo` expects 23 checks after M3; ML full suite needs the ML `.venv`; a repo guard forbids the word `provenance` in scripts and a function named `_build` | earlier runs | Already satisfied in the candidates; run the suites in the same environments |
| R11 | Large data file (7.8 MB USDA source) | file size | Commit as data (CC0) or keep outside git with its pin (PL-08) |
| R12 | Safety rules changed? | review | No safety check was removed: replacement adds checks, V23 is new, all production registries remain EMPTY, all candidate data are labelled candidate |
| R13 | ML / GMP Backend repos have no remote | git | Backups before and after integration are the only off-machine protection (PL-09: a remote) |

**Features that cannot be integrated safely without a decision:**
- the S1 DMS work (PL-02);
- dropping the older app's AI chat (PL-05);
- Firestore index placement (PL-07).

No candidate feature needs a **doctor** decision to be integrated as code: every clinical item stays candidate / empty.

## 7. Backup and rollback procedure

1. **Before each repository's integration**, take a fresh verified snapshot (zip + git bundle + per-file manifest, the existing `snapshot_backup.py` procedure) of the authoritative repo **and** of the corresponding candidate. Verify extraction.
2. Integrate on a **new branch** (or a separate `git worktree`) so `main` / `ml-improvements` / `gmp-stage1-contracts` and their uncommitted working trees are never touched.
3. **Rollback** = delete the integration branch / worktree. The original branches, working trees, candidates and backups are unchanged.
4. **If a working tree is ever damaged**, restore it from the snapshot zip, verify against the manifest, and restore git from the bundle.
5. **Keep** all candidate copies and all backups until the integration is merged and verified, plus one release cycle.

## 8. Branch strategy (after authorization only)

| Repository | Base | Integration branch | Merge target (later, separate authorization) |
|---|---|---|---|
| ML | `ml-improvements` @ `59020ae` (+ its uncommitted work, see PL-04) | `integration/gmp-phase3-replacement-readiness` | `ml-improvements` |
| GMP Backend | `gmp-stage1-contracts` @ `c5a1ca9` | `integration/gmp-phase3-replacement` | `gmp-stage1-contracts` |
| System Backend | GitHub `main` `b1d2ee2` (after fetch) | `integration/gmp-shared-baseline` (separate worktree) | GitHub `main` via pull request |

**Commit grouping** (one commit per group, message naming the group and stating that nothing clinical is approved):
- ML: M1 … M6;
- GMP Backend: B1 … B3;
- System Backend: S1 (DMS, if authorized), S2, S3, S4, S5.

**Restrictions:** no force-push, no rebase of existing branches, no history rewrite.

**Uncommitted work already in the active trees:** the active ML and GMP repos have uncommitted work that the candidates contain identically. Committing that work is part of the same decision (PL-04).

## 9. Test plan and acceptance criteria

| After | Tests | Acceptance |
|---|---|---|
| each M group | targeted ML tests (`test_meal_plan*`, `test_phase3_catalogue_categories`, `test_meal_replacement`, `test_readiness_workstreams`, `test_improvement_registry`, `test_meal_provenance`) | green |
| M6 | full ML suite (ML `.venv`) | ≥ 2,867 passed, 0 failed (20 skipped as now) |
| B3 | full GMP Backend suite with the integrated ML | ≥ 1,762 passed, 0 failed; Firestore-emulator suite re-run green |
| S2–S3 | System Backend suite (+ emulator), Firestore rules suite | ≥ 1,360 passed; rules 35 / 35 (`--test-concurrency=1`) |
| S4 | dashboard npm + integration | 392 / 392, 11 / 11 |
| S5 | `flutter analyze`, `flutter test`, the 7 registrant files restored after `pub get` | 580 passed, 3 opt-in skipped; analyze clean |
| all | GMP ↔ System Backend harness, demo E2E (replacement script), Flutter opt-in E2E, Android emulator (replacement screen) | all pass; evidence recorded |
| all | three-way recheck: every integrated file equals its candidate; no destination file changed unexpectedly; BFCT untouched | 0 differences |

## 10. Decisions still required from the project lead

| ID | Decision |
|---|---|
| PL-01 | Authorize `git fetch` of GitHub `main` into the active System Backend clone and an integration branch / worktree based on `b1d2ee2` |
| PL-02 | Integrate the 59 DMS (non-GMP) uncommitted files (forecasting, meal analysis, time zone) as separate S1 commits, or leave them uncommitted |
| PL-03 | BFCT database: keep untracked only, or also add an ignore rule |
| PL-04 | Commit the active repos' existing uncommitted work (identical in the candidates) together with the integration |
| PL-05 | Older app's AI chat tab: port to the canonical app, or retire (the older app stays untouched until then) |
| PL-06 | Legacy DMS routes in the GMP Backend repo: leave unchanged now (recommended) or plan their retirement |
| PL-07 | Firebase project for the GMP Backend and where GMP Firestore indexes live |
| PL-08 | Commit the 7.8 MB USDA source file to git, or keep it outside with its pin |
| PL-09 | Add a remote (backup) for the ML and GMP Backend repositories |

