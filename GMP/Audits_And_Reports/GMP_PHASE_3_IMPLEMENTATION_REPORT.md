# GMP Phase 3 — Approved Food Catalogue & Meal Templates: Implementation Report

**Date:** 27 December 2026 · **Scope:** candidate copies only · **Single-doctor system**
**Status:** **Implementation and tests are done in the candidates. Phase 3 is NOT complete:** no food or template has been reviewed or approved by the doctor (the acceptance criterion "only reviewed and approved foods and templates become eligible" can only be met by the doctor). Nothing was enabled for production.

---

## 1. Candidate repositories and baselines

| Candidate | Copied from (active, untouched) | Branch @ HEAD | Baseline at copy |
|---|---|---|---|
| `Documents\GMP_ML_candidate` | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `ml-improvements` @ `59020ae` | 266 status entries (identical to the source); content of every changed/untracked file byte-identical |
| `Documents\GMP_Backend_candidate` | `Documents\patient_interface` | `gmp-stage1-contracts` @ `c5a1ca9` | 93 status entries (identical); byte-identical |

**Independence:** each candidate has its own `.git` (absolute git dir inside the candidate), no `objects/info/alternates`, and one worktree.

**Excluded from the copies:** caches, the ML `.venv`, and the Flutter `build/` and `.dart_tool/`. ML tests run with the active ML `.venv` interpreter (read-only; verified that it imports the candidate's `dms_ml`).

**Baseline tests (before any change):**
- **ML candidate:** **2,688 passed, 20 skipped, 0 failed** (78 min; `tests/test_glucose_experiments.py` excluded, Bahrain file not provided).
- **GMP Backend candidate:** **1,727 passed, 102 skipped, 0 failed** (with the ML candidate on the path).

**The other candidate** (`DMS_shared_baseline_candidate`) was not modified (identical to the end of Phase 2).

## 2. Backup verification

| Backup (new, nothing overwritten) | Files | Archive SHA-256 | Bundle |
|---|---|---|---|
| `DMS_backups\2026-12-27_pre_phase3_ML` | 499 | `43cec3f3…41ca1894` (re-verified at the end) | okay |
| `DMS_backups\2026-12-27_pre_phase3_GMP` | 582 | `1b67bd40…44091f344` (re-verified at the end) | okay |

## 3. Files changed and why

**ML candidate (`GMP_ML_candidate`):**

| File | Change | Reason |
|---|---|---|
| `dms_ml/meal_plan/contracts.py` | `MealCategory` (6), `CATEGORY_MEAL_TYPE`; `SlotSpec.category` (optional); `SlotConfiguration`: breakfast/lunch/dinner **at most once** (none mandatory), ≥ 1 slot, ≤ 4 snacks; `SlotCategoryMapping`; `CategoryAssignment` (category, reason, proposed/reviewed, reviewer, date); `PlanSlot.category`; `PlanDay` ≥ 1 slot. New optional fields are left out of the serialised form when empty, so existing hashes are unchanged. | Categories, optional main meals |
| `dms_ml/meal_plan/assessment.py` | `APPROVED_SLOT_CATEGORY_MAPPING` (snack_1 → morning, snack_2 → afternoon, snack_3/4 → evening) as a **versioned configuration object**; `slot_configuration_for(ts, mapping)` and `assess_plan_request(..., slot_mapping)`. An unmapped slot is refused; no mapping = behaviour before Phase 3. | Configurable snack mapping |
| `dms_ml/meal_plan/templates.py` | `MealTemplate.categories`; consistency with `meal_types`; **an approved template must have reviewed categories with reasons**; reasons pass the medication text screen; `fits_slot()` | Category matching |
| `dms_ml/meal_plan/builder.py`, `validator.py`, `generator.py` | Builder and V14 use `fits_slot` (meal type plus category); V03 checks slot id, meal type **and category** on every day; plans carry the slot category | Categories preserved over 7/14/30/90 days |
| `dms_ml/meal_plan/catalogue_recipes.py` | `RecipeDefinition.categories` | Draft and approved definitions carry categories |
| `dms_ml/meal_plan/catalogue_publish.py` | Production definitions need reviewed categories (`categories_missing`, `category_not_reviewed:*`); categories copied into published templates; USDA records published with their own identity; the catalogue declares **only the sources of its published foods** (a USDA-only catalogue never names Bahrain) | Review workflow for USDA |
| `dms_ml/meal_plan/catalogue_check.py` | Independent checks C2/C3/C5 read the raw facts of either source (BFCT layout, or a USDA record's `raw_basis` / `raw_engine_value`) | Independent check for USDA |
| `dms_ml/meal_plan/catalogue_source_usda.py` **(new)** | USDA Foundation source layer (section 4) | Import |
| `scripts/build_usda_foundation_source.py` **(new)** | Reproducible build from the two official zips (checksum-pinned) | Import |
| `data/usda_foundation/usda_fdc_foundation_2026-10-29.source.json` **(new, 8 MB)** | 424 Foundation foods with every published value | Import |
| `scripts/build_phase3_drafts.py` **(new)**; `data/phase3_drafts/template_definitions_draft.json`, `food_reviews_draft.json`; `docs/food_data/phase3_review/PHASE3_REVIEW_WORKSHEET.md` **(new)** | Draft package for the doctor (section 7) | Draft content for review |
| `tests/test_meal_plan.py` | The old "dinner mandatory" assertion replaced by the new rule (authorized change) | Optional main meals |
| `tests/test_phase3_catalogue_categories.py` **(new)** | 28 tests | Tests |

**GMP Backend candidate (`GMP_Backend_candidate`):**

| File | Change | Reason |
|---|---|---|
| `backend/app/gmp/meal_plans/orchestrator.py` | `EngineConfig.slot_mapping`; `production_engine_config()` now loads a **pinned and production-registered** template registry and policy (path + SHA-256 from environment, like the catalogue; anything else → not used → refusal) and applies the approved slot mapping; a broken catalogue pin is refused instead of raising; the mapping is passed to both assessment calls | Production configuration and policy integration |
| `backend/tests/test_gmp_phase3_production_config.py` **(new)** | 7 tests | Tests |

The ML/GMP separation is unchanged: the GMP Backend still uses the ML engine as an in-process library and the System Backend only through its existing APIs.

## 4. USDA dataset and import

| Item | Value |
|---|---|
| Dataset | USDA FoodData Central **Foundation Foods, release 2026-10-29** (newest on fdc.nal.usda.gov) |
| File | `Documents\GMP_sources\usda_fdc_foundation_2026-10-29\FoodData_Central_foundation_food_csv_2026-10-29.zip`, 4,209,875 bytes, SHA-256 `c3158a5d1b758f56ef20ec76d93603d2bf872e739d51f5f3079e3ef46181351a`; zip integrity OK; read directly, never extracted into a repository |
| Licence | CC0 1.0 (public domain), verified on fdc.nal.usda.gov/api-guide; attribution recorded as requested |
| Derivation descriptions | Not in the Foundation zip; taken from the pinned SR Legacy 2018-04 zip (same FDC derivation ids, SHA-256 `b8081729…`) |
| Output | `data/usda_foundation/usda_fdc_foundation_2026-10-29.source.json`, **424 foods**; content pin (canonical JSON SHA-256) `159a58ee…5a777a0d` (independent of line endings) |
| Kept per value | USDA nutrient id, number, name, unit, amount **as published**, data points, min, max, median, footnote, derivation id, code and description |
| Kept per food | FDC id, NDB number, description, USDA category, publication date, basis 100 g, household portions (measures, not servings), **source decision** (USDA primary for international/generic foods; Bahrain excluded pending permission; no cross-source matching, fallback or averaging; a USDA record is not a verified match for a regional dish) |

**Actual fields and data-quality findings (verified):**

| Finding | Detail | Handling |
|---|---|---|
| Energy (208 kcal) published for only **95 / 424** foods | 374 have Atwater general (957), 289 Atwater specific (958) | Engine energy = 208, else 958, else 957; **the nutrient used is recorded per food** and any alternative is a *medium* flag the reviewer must accept. 49 foods have no energy at all (not usable). |
| Carbohydrate | 205 (by difference) for 374 foods; 205.2 (by summation) for 30 | 205, else 205.2 (flagged); 60 foods have none |
| Mostly calculated values | Energy (NC), protein (NC, nitrogen × factor) and carbohydrate (NC, by difference) are "Calculated" by USDA's standard methods; fat and fibre are mostly "Analytical" | Value basis per value: **measured / calculated / estimated / not_stated** from USDA's own 64 codes (explicit, total mapping; unknown → not_stated). Calculated = visible *info* flag; estimated / not stated = *medium* flag requiring explicit acceptance. |
| **10 negative published values** | Carbohydrate by difference below 0 for raw meats and fish (e.g. −0.43 g) | Kept exactly in the record; **never used and never set to 0**: the engine sees `not_reported`, plus a *medium* flag |
| Nutrient id 2066 missing from USDA's own `nutrient.csv` | Used in `food_nutrient.csv` | Kept with name and unit empty; listed in the file; never guessed |
| Fibre published for 234 / 424; sugars for 5 | — | Missing stays missing |
| Household portions for 83 / 424 foods | — | Measures only; serving sizes are a reviewer decision |
| Grains, pulses, pasta and oats only **dry / raw** | No cooked records | Drafts state **dry weight** (no yield factor; none approved); fish and potatoes **raw weight** |
| Usable for engine targets today | 364 foods publish both energy and carbohydrate | All still unreviewed |

## 5. Food catalogue implementation status

| Capability | Status |
|---|---|
| Canonical IDs `usda_fdc:<fdcId>`, source identity, source decision | ✅ |
| Every published value with unit, derivation and basis (measured / calculated / estimated / not stated) | ✅ |
| Missing values stay missing; negative values never used; nothing converted or computed | ✅ (tested) |
| Aliases and display names | ✅ in the existing `FoodReview` (doctor-entered); none invented |
| Review lifecycle for USDA foods (imported → needs_review → reviewed → approved / rejected; every step with reviewer and time) | ✅ existing lifecycle, now accepting USDA records; approval refused while allergens, diet, servings or nutrition (incl. every *medium* flag) are open |
| Publish (approved only) and independent check C1–C10 for USDA | ✅ (tested end to end with synthetic `test-` reviews) |
| Production catalogue | ❌ none: no food reviewed; `PRODUCTION_CATALOGUES` empty |
| Bahrain | Excluded: not read, imported or declared |

## 6. Meal categories and snack mapping

| Requirement | Status |
|---|---|
| Six categories (breakfast, morning_snack, lunch, afternoon_snack, dinner, evening_snack) | ✅ `MealCategory` |
| ≥ 1 category per template; several allowed | ✅ (drafts include multi-category templates) |
| Reason and reviewer per category | ✅ `CategoryAssignment` (reason ≥ 10 characters; reviewed ⇒ reviewer and date) |
| Selection by the requested slot | ✅ builder and validator use the category when both slot and template carry one |
| Categories preserved over 7/14/30/90 days | ✅ V03 checks slot id, meal type and category on every day (tested for all four durations) |
| Not six meals for everyone; breakfast/lunch/dinner optional | ✅ ML engine and GMP Backend. **System Backend still requires breakfast/lunch/dinner in nutrition targets** (section 10, B1) |
| Configurable snack mapping (1 → morning, 2 → afternoon, 3/4 → evening) | ✅ versioned `SlotCategoryMapping`, passed in by the GMP Backend; a different mapping can be supplied; an unmapped slot is refused |
| Order only, no clock times | ✅ (order from the existing `SLOT_ORDER`) |
| Templates written before Phase 3 (test-only) | Matched on meal type only, never auto-tagged; they can never be approved (approved templates require reviewed categories) |

## 7. Template implementation status (drafts for the doctor)

`scripts/build_phase3_drafts.py` produced **19 draft templates** (12 meals, 7 snacks) from **39 USDA Foundation foods**, covering all six categories (breakfast 5, lunch 7, dinner 7, morning snack 3, afternoon snack 5, evening snack 4; 12 templates have 2 categories). Each draft has:
- a unique template ID (`MT-RCP-0101` … `MT-SNK-0107`), name, meal types;
- **proposed** categories, each with its reason (status `proposed`, no reviewer);
- ingredients with exact gram amounts and **the basis of each amount**: "usda: 1 cup = 246 g" where USDA publishes a household measure, otherwise "PROPOSED DRAFT amount … requires review", naming the USDA measures when they exist; dry or raw weight stated where relevant;
- the preparation assumption (e.g. "boiled in water; no added fat or salt");
- source attribution (USDA Foundation 2026-10-29, CC0) plus the note "PROPOSED DRAFT … not clinically approved";
- status `needs_review`, and **no serving decision** (the serving definition is the doctor's).

The **food reviews** (39) are status `imported`: allergens, dietary attributes, nutrition and servings are all unreviewed.

**Recalculated draft totals** per proposed portion are computed from the USDA values in the worksheet. A missing value makes the total "incomplete", never zero; for example, chicken publishes no fibre value.

**Allergy and dietary review status** is shown as "not done". Publishing the drafts as production yields **nothing** (verified by test).

The worksheet for the doctor is `docs/food_data/phase3_review/PHASE3_REVIEW_WORKSHEET.md` in the ML candidate.

## 8. Review and approval workflow

- **Foods:** the existing `FoodReview` lifecycle, now also for USDA records. The reviewer:
  - enters allergen values for the 14 groups (R1 scale; only `does_not_contain` clears);
  - enters dietary attributes;
  - accepts the nutrition, **including every *medium* flag** (alternative energy nutrient, estimated or unstated values, negative published values);
  - defines servings in grams;
  - then moves the review needs_review → reviewed → approved, or rejects it with a reason.

  Each step records the reviewer and time. Nothing can be approved while anything is open.
- **Templates:** the existing definition lifecycle. Approval requires an approved definition, published foods only, a serving definition, and **reviewed categories with reasons** (production). The published template carries the categories.
- **Reviewer:** the single GMP doctor is the designated reviewer. **`CATALOGUE_REVIEWERS` stays empty** because the doctor's reviewer identifier is not known and none was invented, so no production decision is possible yet. There is one reviewer role and no assignment or second approval. The nutrition-target approval settings were not touched.
- **How the doctor records decisions:** there is no user interface for food and template review. Decisions are recorded through the library lifecycle (`catalogue_review.transition` and the definition fields), from the worksheet. A doctor-facing screen would be new UI work (section 10).

## 9. Tests executed and exact results

| Suite | Result |
|---|---|
| **New** `tests/test_phase3_catalogue_categories.py` (ML candidate) | **28 passed** |
| ML meal-plan and catalogue suites after the changes (`test_meal_plan*`, `test_food_catalogue`, `test_gmp_usda_demo`, `test_meal_plan_bahrain`) | **232 passed, 10 skipped, 0 failed** (the skips need the excluded Bahrain file) |
| **ML candidate full suite (final)** | **2,728 passed, 20 skipped, 0 failed** (18 min). Baseline 2,688: the +40 are the 28 new Phase 3 tests plus 12 existing repo-wide parametrized checks that now also cover the new module and scripts (`test_improvement_registry` +3, `test_meal_provenance` +3, `test_recommend_architecture` +6), all passing |
| **New** `backend/tests/test_gmp_phase3_production_config.py` (GMP Backend candidate) | **7 passed** |
| GMP Backend candidate full suite (final) | **1,734 passed, 102 skipped, 0 failed** (= 1,727 baseline + 7 new) |
| GMP↔DMS integration harness (GMP Backend candidate ↔ DMS candidate backend ↔ ML candidate) | **15 / 15 passed**; the harness confirmed it used the candidate paths |

**What the new tests cover:**
- **Import and source attribution:** pinned file; refusal of changed content; the pin is independent of formatting and line endings; exact values and source identity; source decision on every record; Bahrain excluded.
- **Missing and estimated values:** missing stays missing; negative values are kept but never used or zeroed; measured / calculated / estimated / not stated; every estimated or unstated engine value needs explicit acceptance.
- **Food review:** an imported review decides nothing; unregistered reviewers are refused; medium flags block approval until accepted; a full synthetic review publishes and passes the independent check, with a USDA-only source declaration.
- **Template review:** production definitions need reviewed categories; the draft package is complete, traceable and unapproved.
- **Categories:** multiple categories; slot and category matching; the configurable mapping; unmapped slots refused; optional breakfast, lunch and dinner; generation over 7/14/30/90 days with categories on every day and independent re-validation; a slot whose category no template has is refused, never filled with another category.
- **GMP Backend policy enforcement:** no pinned input means refusal; pinned but unregistered, wrong hash, synthetic or unreadable inputs are never used; the accept path (test-only registration); the approved mapping in the production request; categories reach the stored and served plan through the API.
- **Allergy and dietary exclusions, recalculation and portion scaling:** covered by the existing suites, unchanged and passing.

**Not used as evidence of approval:** every review in the tests is synthetic (`test-` reviewers, `synthetic_test` data use).

## 10. Remaining blockers and decisions

| # | Blocker / decision | Owner |
|---|---|---|
| B1 | **System Backend** `NutritionTargetsIn` (DMS candidate) still **requires breakfast, lunch and dinner**, and the dashboard target form labels snacks "Snack 1–4". Optional main meals work in the ML engine and GMP Backend, but end to end need a DMS candidate change (outside this authorization) | Separate authorization |
| B2 | **The doctor's reviewer identifier** for `CATALOGUE_REVIEWERS` (and template / category reviews) | Team (no id invented) |
| B3 | **The doctor's review of the 39 foods** (allergens, diet, servings, nutrition and flags) and **19 templates** (amounts, serving, categories) | Doctor |
| B4 | Confirm the **energy and carbohydrate source rule** (208 → 958 → 957; 205 → 205.2) and whether USDA **calculated** values are acceptable for clinical targets (estimated values already need explicit acceptance) | Doctor |
| B5 | Confirm **dry / raw weights** for grains, pulses and fish (no yield factors approved) | Doctor |
| B6 | **Fibre** missing for many foods (meat, dairy): if fibre is targeted, such foods are excluded | Doctor / policy |
| B7 | A **doctor-facing review screen** for foods and templates does not exist (decisions go through the library); building one is new UI work | Separate authorization |
| B8 | **Regional / Arabic foods** cannot be covered until Bahrain permission (no USDA substitution); no Arabic names | Ministry permission |
| B9 | Production registration (`PRODUCTION_CATALOGUES`, `PRODUCTION_TEMPLATE_REGISTRIES`, `PRODUCTION_POLICIES`) and the **policy values** (C4) after approvals; then the pinned environment variables in the GMP Backend | Doctor / team; separate production step |
| B10 | ML engine version is still **1.3.0** (the changes are backward-compatible); bump at the first production release | Engineering |

## 11. Current production-readiness limitations

- Real-patient generation is still **refused**: no reviewed foods, templates or policy are registered (verified: `production_engine_config()` returns no catalogue, registry or policy).
- Nothing is approved; the drafts are proposals. No serving size is clinically approved.
- The other open items from the real-patient audit remain: glucose classifier and wiring; the nutrition-target approver decision; deployment configuration; a real end-to-end run with a non-production Firebase project.

## 12. Exact remaining work before Phase 3 can be considered complete

1. Decide **B2** (the doctor's reviewer id) and **B4–B6** (nutrient source rule, calculated values, weights, fibre).
2. The doctor reviews the 39 foods and 19 templates using the worksheet. Decisions are recorded through the lifecycle: approve, edit, or reject with reasons. Categories are kept or removed with reasons.
3. Publish the approved items, run `check_published` (must be empty) and the full test suites.
4. **B1** (System Backend optional main meals and snack labels) and **B7** (review screen), if wanted, under a separate authorization.
5. Production registration and policy approval remain a separate production step; they are not part of completing Phase 3 in the candidates.

**Code completion (Phase 3 scope):** implementation and tests done in the candidates.
**Overall GMP product readiness:** still about **60 %**. No clinical approval, approved food data, glucose integration or real-patient generation has changed. Phase 3 has built the structure and drafts, not approvals.
