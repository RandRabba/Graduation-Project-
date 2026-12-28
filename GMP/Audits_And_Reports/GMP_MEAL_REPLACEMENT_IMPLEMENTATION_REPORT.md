# GMP — Patient Meal Replacement: Implementation Report

**Date:** 27 December 2026 · **Authorization:** "GMP Meal Replacement — implementation and testing" (cross-category
decision, 5-minute assessment lifetime, D6 and D7 kept) · **Status:** implemented and tested in the candidate copies;
waiting for Rand's review

Nothing was committed, pushed, merged, synced or deployed. No production system, Firebase project, System Backend,
active repository or backup was changed. No clinical rule, target, allergen value, portion limit or category rule
was invented or approved: production registries stay empty, so production behaviour is unchanged (fail safe).

---

## 1. Summary

| Requirement | Result |
|---|---|
| Patient replaces one meal (choose a meal, or take a suggestion) | **Done**: engine, backend API, patient app |
| Assessment from ingredients and catalogue values, not from the name or category | **Done** |
| Patient-specific portion within the approved limits; full nutrition (energy, carbs, protein, fat, fibre) | **Done** |
| Per-meal and daily targets, allergies, restrictions, eligibility rules, variety | **Done**; every check runs on every ingredient |
| Unsuitable → reasons with real numbers, nothing added, checked alternatives, "Try another" | **Done** |
| Confirm → reload, recalculate, recheck everything, independent whole-plan validation, atomic save | **Done** |
| The rest of the plan is preserved; replacement recorded | **Done**: validator V23 checks exactly one meal changed |
| Decision 1, cross-category: allowed only by an approved rule; prohibited → refused; missing → refused | **Done**; production rule set is empty, so production refuses every cross-category request |
| Decision 2: 5-minute lifetime, revoked by any relevant change, confirmation always re-checks | **Done** |
| D6 fibre: shown, missing = "Not available", never a reason by itself, no fibre target added | **Done** |
| D7 provenance: measured / calculated / estimated kept through calculation, assessment and saved plan | **Done** for USDA Foundation foods; values without a classification are labelled "not classified", never "measured" |

**Tests (all executed):**

| Suite | Result |
|---|---|
| ML full suite | **2,809 passed, 20 skipped, 0 failed** |
| GMP Backend full suite | **1,762 passed, 102 skipped, 0 failed** |
| Flutter full suite | **580 passed, 3 skipped (opt-in end-to-end), 0 failed** |
| End-to-end, real demo backend (HTTP) | **all checks passed** (section 6) |
| Dart client end-to-end, opt-in | **passed** |
| Existing demo UI end-to-end, opt-in | **passed** |

---

## 2. Verification of the revision 2 report against the code (before implementing)

All findings of `GMP_MEAL_REPLACEMENT_INSPECTION_AND_PLAN.md` were confirmed:
- No single-meal replacement existed anywhere.
- The only substitution was an ingredient swap inside the patient's own meal, used only when targets fail.
- V21 and V14 would have rejected a replaced meal.
- Plans are immutable, validated versions with an atomic supersede.
- `GMP_Backend_candidate/lib/next_plan.dart` is a static demo.
- The real GMP screens are in `DMS_shared_baseline_candidate/patient_interface`.

Additional constraints found and handled:

| Constraint | Handling |
|---|---|
| The patient-data bundle carries a delivery timestamp (`generated_at`), so its hash changes on every fetch | The assessment binding hashes the bundle without `generated_at` and without glucose readings (section 3.5) |
| A validation refusal must list the failed checks | Fixed in the backend confirm path (found by a test) |
| A repository guard test forbids calling a function named `_build` | The helper was renamed `_build_plan` |
| A backend demo test asserted exactly 22 validator checks | Updated to 23 (V23 added) |
| The existing food filter treats a nutrient as "targeted" when ANY slot has a target for it | Existing rule kept. A food without fibre is therefore excluded for a patient who has a fibre target on any meal. With no approved fibre target (D6), missing fibre never excludes a food. |

---

## 3. Implementation details

### 3.1 ML engine (`GMP_ML_candidate/dms_ml/meal_plan`)

**`replacement.py`** (new):
- `assess_replacement(inputs, day_index, slot_id, template_id)` runs, in order:
  1. current-data eligibility (`assess_patient`);
  2. the meal must be in the approved registry;
  3. category check;
  4. every ingredient through the hard food filter (allergen groups named in the reason);
  5. the portion: one permitted scale (P01–P04), closest to the reference amounts, that meets the slot targets AND the daily targets with the other meals unchanged;
  6. full nutrition per ingredient, meal and day;
  7. comparison with every target;
  8. variety for every window containing the day;
  9. if all pass, the complete new plan is built (every other meal copied unchanged) and validated by the independent validator.
- Result: `suitable` / `unsuitable` / `cannot_assess`, with closed reason codes, the calculated value and the approved limit.
  - Example (end-to-end run): *"Carbohydrate of this meal at the smallest permitted portion: 47.75 g. Approved maximum: 45 g."*
  - If every portion is too large, the smallest permitted portion is shown.
  - If the meal fits but the day does not, the reason is day-level, among the portions that fit the meal.
- `replacement_alternatives(...)`: up to 3 meals, each having passed every check including whole-plan validation, in a deterministic order (same category first).
- `binding_sha256`: binds the patient, plan id and content, day, slot, meal, portion, and every input version (patient data, targets, catalogue, templates, policy, category rules).
- Missing values stay missing. A missing **targeted** value refuses the meal (existing rule). Missing fibre without a target only produces the note `fiber_not_available_not_targeted`.

**`category_rules.py`** (new): `CategoryRuleSet` / `CrossCategoryRule`.
- Each rule is: slot category + meal category → permitted or prohibited, with a reason and an approval.
- `evaluate(...)` returns:
  - prohibited, if any rule prohibits;
  - permitted, if a rule permits;
  - **rule_missing**, if no rule applies, the slot or template has no category, or no rule set exists;
  - **not_approved**, if the rule set is not approved for this data use.
- **`PRODUCTION_CATEGORY_RULE_SETS = {}`**: no rule exists or was invented.

**`contracts.py`** (all additions optional and dropped from serialisation when absent, so existing content hashes are unchanged):
- `PlanTrigger` now also includes `patient_meal_replacement`.
- `MealReplacement` record on `PlannedMeal.replacement`. It records: kind, time, previous plan, a summary of the replaced meal, category basis and rule, and assessment id.
- `NutrientSource` (`source_nutrient`, `basis`, `derivation_code`) on `FoodSnapshot.nutrient_sources` (D7).
- Six new refusal codes.

**`validator.py`**:
- New **V23_replacement**: a replaced meal is a template meal. With `previous_plan`, exactly one meal differs, its record points at the previous plan and describes the replaced meal exactly, and every other meal is identical.
- V14 now accepts a template outside its own categories only with a cross-category record AND the approved rule set that permits it. Without the rule set, validation fails, as tested.

**D7 provenance:**
- `catalogue_publish` copies each USDA engine value's source nutrient, basis and derivation code into the snapshot.
- `catalogue_check` independently re-derives them from the raw record (C3); a relabelled basis is reported.
- `catalogue_source_usda` gained `raw_engine_source`.
- The provenance flows into assessment items and is saved in the plan's `foods` table (V05 compares it with the catalogue).
- Estimated / not-stated values produce the notes `contains_estimated_values` / `contains_values_without_stated_derivation` and are never presented as approved.

### 3.2 GMP Backend (`GMP_Backend_candidate/backend`)

**`app/gmp/meal_plans/replacements.py`** (new):
- `list_meals`, `assess`, `options`, `confirm`.
- **Assess** fetches fresh patient data from the System Backend source. It refuses if the plan is not the active plan, during an active Critical Glucose Hold, or for a past day. *(2026-12-28: "during an open critical glucose episode" was removed in the backend candidate, per your scope decision; see §3.5 item 2.)* A suitable result is stored as an assessment; an unsuitable one comes with checked alternatives (each stored).
- **Confirm**:
  1. idempotency by request id;
  2. the stored assessment must belong to the patient and plan and be **under 5 minutes old**;
  3. everything is reloaded and recomputed; the recomputed binding must equal the stored one;
  4. the backend independently re-runs `verify_meal_plan` (with category rules and the previous plan);
  5. snapshot and plan are staged;
  6. **one atomic state revision** re-checks active plan / hold (candidate, 2026-12-28: no longer the episode) *inside* the compare-and-set commit, then activates the new version (trigger `patient_meal_replacement`; the previous version is superseded and kept in history).

**Storage** (`plan_store.py`): new collection `gmp_mealplan_replacement_assessments` (owner, plan, day, slot, meal, binding hash, created, expires). An assessment is never a plan.

**Configuration** (`orchestrator.py`): `EngineConfig.category_rules`. Production loads a rule set only if it is pinned (path + SHA-256) **and** registered as production-approved; today it is never loaded (tested). `library.py` exposes the two new ML modules.

**API** (`app/routers/gmp_meal_plans.py`):
- `GET /gmp/meal-plans/{plan_id}/replacements/meals`
- `POST …/replacements/assess`
- `POST …/replacements/options`
- `POST …/replacements` (confirm)

Request bodies accept ids only (`extra="forbid"`): any amount, nutrient value, suitability flag or override field returns 422, as tested. Responses include the meal names (Arabic only for reviewed templates).

### 3.3 Patient app (`DMS_shared_baseline_candidate/patient_interface`)

- **`lib/gmp_meal_plan.dart`**: replacement models (`GmpReplacementAssessment`, `GmpTargetCheck`, `GmpAssessmentEntry`, outcomes) and service calls (`replacementMeals`, `assessReplacement`, `replacementOptions`, `confirmReplacement`). `GmpMeal` now carries `templateId` and `replacedByPatient`.
- **`lib/gmp_meal_replacement_screen.dart`** (new):
  - lists the suggested meals (already checked) and "Or choose a meal" (meals of other categories marked "Usually for another meal time");
  - shows the result screen: name, **Fits / Does not fit your plan**, reasons with the backend's numbers, the portion, nutrition tables for the meal and the day with target comparisons ("Not available" for missing values), notes for fibre and estimated values, **Replace with this meal** (only when suitable), checked alternatives, and **Try another meal**;
  - shows the confirmation outcomes: replaced / re-checked because information changed / expired / paused.
  - Only code-mapped English and Arabic texts are shown, never the backend's technical detail.
- **`lib/gmp_meal_plan_screen.dart`**:
  - a **Replace** button on each meal of today and future days, hidden on past days and during a hold;
  - the new plan is shown after confirmation, with "The meal was replaced. The rest of your plan is unchanged.";
  - a "Replaced at your request" badge on the meal;
  - a history line "Meal replaced at your request".
- **`lib/l10n.dart`**: 52 new keys in English and Arabic. Allergen labels reuse the existing `pi_allergen_*`.

### 3.4 Decisions applied exactly as approved

- **Cross-category:** assessed normally; allowed only when an approved rule permits; prohibited → refused; missing or unresolved → refused. The patient has no override.
- **Lifetime:** `ASSESSMENT_LIFETIME = 5 minutes`. Expiry is checked first; confirmation always recomputes.
- **D6:** no fibre target was introduced.
- **D7:** the value-selection order is unchanged, and classification is copied, never inferred.

### 3.5 Engineering choices to review (not clinical rules)

1. **Binding scope.** The binding ignores the bundle's delivery time and glucose readings.
   - Every other bundle field (allergies, restrictions, targets, conditions, medications, measurements, confirmed meals …) invalidates an assessment.
   - Glucose readings are excluded because the replacement checks do not use them. A critical reading reaches GMP as a safety event, which blocks replacement separately.
   - Including them would invalidate every assessment at each sensor reading.
2. ~~An open critical glucose episode blocks replacement, not only an active hold.~~ **Superseded 2026-12-28** by your scope decision (D1 = (b) / D2 = (a)): **only an active Critical Glucose Hold blocks replacement.** Corrected in the GMP Backend candidate (`GMP_Backend_candidate`, `replacements._state_problem`). The active repository is not changed. An open episode's owed regeneration still runs exactly once afterwards and supersedes the then-active plan (kept in history). See `GMP_D2_IMPLEMENTATION_AUDIT.md` §9.
3. **Today's meals can be replaced** (the plan has no meal times); past days cannot.
4. **Each replacement writes a complete new plan version** (header + every day document; up to 90 small writes for a 90-day plan).

---

## 4. Files

**ML candidate:**

| File | Change |
|---|---|
| `dms_ml/meal_plan/replacement.py` | new (608 lines) |
| `dms_ml/meal_plan/category_rules.py` | new (122 lines) |
| `dms_ml/meal_plan/contracts.py` | PlanTrigger, NutrientSource, MealReplacement / ReplacedMeal / ReplacedItem, optional fields, refusal codes |
| `dms_ml/meal_plan/validator.py` | V23, cross-category V14, optional `category_rules` / `previous_plan` |
| `dms_ml/meal_plan/catalogue_publish.py` | D7 provenance copied into USDA snapshots |
| `dms_ml/meal_plan/catalogue_check.py` | C3 provenance check |
| `dms_ml/meal_plan/catalogue_source_usda.py` | `raw_engine_source` |
| `dms_ml/meal_plan/__init__.py` | module list |
| `tests/test_meal_replacement.py` | new (656 lines) |

**GMP Backend candidate:**

| File | Change |
|---|---|
| `backend/app/gmp/meal_plans/replacements.py` | new (305 lines) |
| `backend/app/gmp/meal_plans/orchestrator.py` | `category_rules` config |
| `backend/app/gmp/meal_plans/plan_store.py` | assessment collection |
| `backend/app/gmp/meal_plans/library.py` | module exposure |
| `backend/app/routers/gmp_meal_plans.py` | 4 endpoints + docs |
| `backend/tests/test_gmp_meal_replacement.py` | new (448 lines) |
| `backend/tests/test_gmp_demo.py` | check count 22 → 23 |

**Shared baseline candidate (patient app):**

| File | Change |
|---|---|
| `lib/gmp_meal_replacement_screen.dart` | new (352 lines) |
| `lib/gmp_meal_plan.dart` | models + service |
| `lib/gmp_meal_plan_screen.dart` | Replace button, badge, history line |
| `lib/l10n.dart` | 52 keys × 2 languages |
| `test/gmp_meal_replacement_test.dart` | new, 9 tests |
| `test/gmp_replacement_demo_e2e_test.dart` | new, opt-in |

**Not changed:** `next_plan.dart` (static demo), doctor dashboard, System Backend, Firebase rules, the Doctor Approval Package, the tracker, and every active repository.

The 7 generated Flutter plugin-registrant files had their line endings rewritten by `flutter pub get`. Their content was identical, and they were restored with `git checkout` to their previous state.

---

## 5. Test results

| Suite | Interpreter / SDK | Result |
|---|---|---|
| New ML replacement tests (`test_meal_replacement.py`) | Python 3.14 | **36 passed** |
| ML full suite, first run | ML `.venv` | 2,808 passed, 20 skipped, **1 failed**: repository guard (`_build` name); fixed by renaming, then the affected files re-ran with 212 passed |
| ML full suite, final run | ML `.venv` | **2,809 passed, 20 skipped, 0 failed** (includes the 36 new replacement tests) |
| New backend tests (`test_gmp_meal_replacement.py`) | Python 3.14 + ML candidate on PYTHONPATH | **28 passed** |
| Backend full suite | same | **1,762 passed, 102 skipped, 0 failed** (1,733 + 28 new + 1 updated) |
| New Flutter tests | isolated Flutter 3.44.1 | **9 passed** |
| Flutter full suite | isolated Flutter 3.44.1 | **580 passed, 3 skipped (opt-in), 0 failed** (571 before + 9 new) |
| `flutter analyze` (4 changed / new lib files) | 3.44.1 | **No issues found** |

### Required tests → where they are

| Requirement | Tests |
|---|---|
| S1 catalogue data only; client values refused | ML `test_a_suitable_chosen_meal_is_fully_calculated…`; backend `test_clients_cannot_send_amounts…` |
| S2 full nutrition, "not available", never 0 | ML `…fully_calculated…`, `…targeted_nutrient_missing…`; backend `test_assessing_a_suitable_meal…`; Flutter `a suitable meal shows portion and full nutrition…` |
| S3 every failed check with value and limit; not added | ML `test_a_high_energy_meal…`; backend `test_a_high_energy_meal_is_explained…` |
| S4 alternatives passed every check | ML `test_alternatives_have_all_passed…`; backend high-energy and options tests |
| S5 confirm recomputes; foreign / expired id refused | backend `…patient_information…`, `…belong_to_their_patient…`, `…expires…` |
| S6 validator failure → nothing saved | backend `test_within_five_minutes_confirmation_still_recomputes_and_revalidates` |
| S7 meal outside the catalogue | ML `test_a_meal_outside_the_approved_catalogue…` |
| S8 targeted nutrient missing / fibre | ML `…targeted_nutrient_missing…`, `test_missing_fibre_without_a_fibre_target…` |
| S9 permitted scale only | ML `test_the_portion_is_one_permitted_scale…` |
| S10 other category fully assessed | ML `test_cross_category_replacement_rejected…` (items still shown) |
| 1 cross-category permitted by a rule | ML `test_cross_category_replacement_permitted…` (+ the validator refuses it without the rule set); backend `test_cross_category_requests…[permitted]` |
| 2 rejected by a prohibiting rule | ML `…rejected_by_a_prohibiting_rule`; backend `[prohibited]` |
| 3 missing rule → safe refusal | ML `test_a_missing_or_unapproved_category_rule…` (3 cases), `test_category_rule_evaluation_fails_safe`; backend `[None]`; production loader test |
| 4 expiry after 5 minutes | backend `test_an_assessment_expires_after_five_minutes`; Flutter expired message |
| 5 invalidated by patient data changes | ML binding test (allergies, restrictions, conditions, targets); backend `test_a_change_of_patient_information…` (4 cases) |
| 6 invalidated by plan revision | ML `test_the_binding_changes_after_a_plan_revision`; backend `test_a_plan_revision_invalidates…`; end-to-end |
| 7 invalidated by catalogue / rule version | ML binding test (catalogue, templates, policy, category rules); backend `test_a_catalogue_or_rule_version_change…` (4 cases) |
| 8 invalidated by a safety hold | backend candidate (2026-12-28): `test_an_open_episode_alone_does_not_block_but_an_active_hold_does`, `test_an_owed_regeneration_does_not_block_and_still_runs_exactly_once_afterwards`, `test_after_the_doctor_clears_the_hold_replacements_are_possible_again`. The former test `test_a_safety_condition_invalidates_the_assessment_and_a_hold_blocks_new_ones` asserted the old rule and was replaced. |
| 9 confirmation revalidates inside the window | backend `test_within_five_minutes…` (assessment recomputed once, validator called once, forced failure → nothing saved) |
| 10 concurrency: no partial or inconsistent save | backend `test_concurrent_changes_never_produce…` (a competing confirmation commits between staging and commit → the second is refused; exactly one new version) |
| 11 missing fibre without a target does not reject | ML `test_missing_fibre_without_a_fibre_target_does_not_refuse_a_meal`; Flutter fibre note |
| 12 measured / calculated / estimated preserved | ML `test_usda_provenance_is_copied…` (real USDA records, checker catches relabelling), `test_measured_calculated_and_estimated_values_keep_their_class…` |
| Allergy (secondary ingredient, not by name, unknown never safe, new allergy) | ML tests A1–A5; backend `test_an_allergy_recorded_after_generation…`; Flutter allergy message |
| Preserve the rest of the plan | ML `_changed_meals == [(day, slot)]` in several tests; V23 tamper tests; backend `test_confirming_activates…`; end-to-end |

---

## 6. End-to-end verification evidence

**Setup:**
- the real GMP Backend app (`demo/gmp_demo.py`, `DMS_GMP_DEMO_MODE=1`, 127.0.0.1:8201 only);
- the real orchestrator, the real ML library, a SQLite store;
- the synthetic demo patients and demo inputs (USDA SR Legacy, test-only templates, synthetic policy).

Real HTTP calls: `scratchpad\rep_e2e\e2e_replacement.py`; the evidence is in `scratchpad\rep_e2e\evidence.json`. The server was stopped afterwards.

| Step | Evidence |
|---|---|
| Milk-allergic demo patient requests a plan | **Refused** (`no_candidate_for_slot`). All 25 demo foods and 41 templates are excluded because their allergen data are unreviewed: unknown is never treated as safe |
| Standard demo patient: 7-day plan | 201, validated, **23 checks** |
| Meal list for day 2 breakfast | 41 catalogue meals, 32 of another category |
| Cross-category meal (dinner template for breakfast), no rule set | **unsuitable**, `category_rule_missing` |
| Too much carbohydrate | **unsuitable**, `meal_target_exceeded` carbohydrate **47.75 g vs approved maximum 45 g** at the smallest permitted portion |
| Suitable meal | assessment id, expires 5 minutes later; portion scale 0.7; 4 ingredients with grams; meal 288.88 kcal / 44.46 g carbs / 12.55 g protein / 7.91 g fat / 10.5 g fibre; meal and day checks "within"; notes `fiber_not_targeted`, `some_values_not_classified` |
| Client sends `energy_kcal` with the assess request | **422** |
| Confirm | **201**; new plan validated; changed meals = **[(2, breakfast)] only**; replacement record with the previous plan and the exact replaced meal |
| After confirm | active plan = the new plan; history v2 `active` / `patient_meal_replacement`, v1 `superseded` |
| Same request id again | 200 replay (no third version) |
| The old assessment on the revised plan | refused `assessment_invalid` |
| Another patient uses the assessment | refused |
| Dart client end-to-end (`gmp_replacement_demo_e2e_test.dart`) | **passed**: real `GmpMealPlanService` → plan, meal list, assessments (unsuitable meals have no id), confirm, exactly 1 meal changed, `replacedByPatient`, history trigger, reuse refused |
| Existing demo UI end-to-end (`gmp_demo_e2e_test.dart`) | **passed** (existing app flow unaffected) |

Not done in this phase: Android device / emulator verification of the new screen. Flutter widget tests and the web/Dart end-to-end run cover the code; on-device verification remains for the next regression.

---

## 7. Remaining blockers

| # | Blocker | Effect | Who / what |
|---|---|---|---|
| B1 | **No food has allergen data** (USDA publishes none) | Allergic patients get no plan and no replacement (fail safe; shown end-to-end) | Allergen data source decision (identity-based classification for single-ingredient foods, label data for processed foods), already listed in the earlier reports |
| B2 | **No approved production catalogue, template registry or policy** | Production refuses every plan and replacement (unchanged) | Doctor approvals (package) + reviewer governance (G1/G2) |
| B3 | **No approved cross-category rules** (`PRODUCTION_CATEGORY_RULE_SETS` empty) | Cross-category requests are always refused in production (as decided: fail safe) | Doctor, if any cross-category rule is wanted; a pinned rule set is then loaded via `DMS_GMP_CATEGORY_RULES_PATH` / `_SHA256` |
| B4 | Doctor dashboard does not show replacement records | The doctor cannot see replacements yet | Decision D-R5 (read-only view) |
| B5 | The engineering choices in 3.5 need confirmation | none until confirmed | Rand |
| B6 | Android verification of the new screen not yet done | — | Next regression |

No requirement was blocked by an implementation constraint. The four constraints found (section 2) were resolved.

---

## 8. Completion

- **Meal-replacement feature (engineering, candidate copies): about 90%.** Engine, backend, API, app, tests and end-to-end are done. Remaining: Android on-device check, doctor-dashboard view (if decided), and review of the section 3.5 choices.
- **Overall GMP readiness: about 65%** (previously about 60%). The main remaining work is clinical and governance, not engineering: allergen data (B1), doctor approvals of catalogue / templates / policy / targets (B2), reviewer governance, and the decisions still open from the earlier reports.

---

## 9. Integrity

| Item | Result |
|---|---|
| Backups before changes | `Documents\DMS_backups\2026-12-27_pre_meal_replacement\` (3 zips, verified with `testzip`, SHA-256 in `backup.sha256.json`); earlier backups untouched |
| Candidate status entries | ML 274 → 277 (+3 new files); Backend 94 → 96 (+2 new files); shared 127 → 130 (+3 new files); the other changes are edits to files already in the candidates' change sets |
| Active repositories | unchanged: ML `ml-improvements` @ 59020ae (95 entries), patient_interface `gmp-stage1-contracts` @ c5a1ca9 (63), DMS_System_Backend `main` @ efd1e25 (80) |
| Doctor Approval Package / tracker | not modified |
| Production / Firebase / System Backend | not contacted (demo server on 127.0.0.1 only, stopped afterwards; port closed) |
| Commits, pushes, deploys | none |
| Clinical content | none invented or approved; no doctor approval recorded or implied |
