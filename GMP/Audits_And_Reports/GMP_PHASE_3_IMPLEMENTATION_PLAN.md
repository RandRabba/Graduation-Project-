# GMP Phase 3 — Implementation Plan (candidate copies only)

**Date:** 27 December 2026 · Written before any code change, after inspecting the actual files.

## Workspaces (created and verified)

| Candidate | Copied from (active, untouched) | Branch / HEAD | Baseline |
|---|---|---|---|
| `Documents\GMP_ML_candidate` | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `ml-improvements` @ `59020ae` | 266 status entries, identical; own `.git`, no alternates, one worktree |
| `Documents\GMP_Backend_candidate` | `Documents\patient_interface` | `gmp-stage1-contracts` @ `c5a1ca9` | 93 status entries, identical; own `.git`, no alternates, one worktree |

**Excluded from the copies:** caches, the ML `.venv`, and the Flutter `build/` and `.dart_tool/`. ML tests use the active ML `.venv` interpreter read-only; verified that it imports the candidate's `dms_ml`.

**Backups (new, verified):**
- `DMS_backups\2026-12-27_pre_phase3_ML`: 499 files, SHA-256 `43cec3f3…`, bundle OK.
- `DMS_backups\2026-12-27_pre_phase3_GMP`: 582 files, SHA-256 `1b67bd40…`, bundle OK.

**USDA Foundation Foods:** `Documents\GMP_sources\usda_fdc_foundation_2026-10-29\FoodData_Central_foundation_food_csv_2026-10-29.zip`, SHA-256 `c3158a5d…`. It is read directly from the zip; nothing is extracted into a repository.

## Smallest safe changes (reuse first)

| # | Change | Where | Reuses |
|---|---|---|---|
| P1 | `MealCategory` (6 values) and `CategoryAssignment` (category, reason, proposed or reviewed, reviewer, date) | `contracts.py` | — |
| P2 | `SlotSpec.category` (optional); `SlotConfiguration`: breakfast, lunch and dinner each **at most once** (no longer mandatory), at least 1 slot, 0–4 snacks | `contracts.py` | existing slot model |
| P3 | Configurable, versioned `SlotCategoryMapping` (the approved default: snack_1 → morning, snack_2 → afternoon, snack_3/4 → evening), passed into `slot_configuration_for` / `assess_plan_request` | `assessment.py` | existing slot derivation from the approved targets |
| P4 | `MealTemplate.categories` and `RecipeDefinition.categories` (optional, left out of the serialised form when empty, so existing hashes and golden files are unchanged); consistency with `meal_types`; production templates require reviewed categories with reasons | `templates.py`, `catalogue_recipes.py`, `catalogue_publish.py` | `_drop_absent` pattern |
| P5 | Slot ↔ template matching: by **category** when both sides carry one; otherwise by meal type (legacy test templates, never production) | `builder.py`, `validator.py` (V14) | existing filter |
| P6 | Source-record interface for publish and check (identity, raw basis, raw engine value), implemented by the BFCT record (unchanged behaviour) and a new USDA record | `catalogue_source.py`, `catalogue_publish.py`, `catalogue_check.py` | the whole review, publish and check workflow |
| P7 | USDA Foundation import: pinned zip → immutable `UsdaFoodRecord`s with every published nutrient (USDA id, number, unit, amount, n, min/max), the derivation code, a **value basis** (measured / calculated / estimated / not_stated), the energy and carbohydrate source nutrient used, and a **source decision** per food (USDA primary for international/generic foods; Bahrain excluded pending permission; no fallback for regional foods) | new `catalogue_source_usda.py` | `FoodNutrient` states, `FoodReview` |
| P8 | Estimated or unstated derivation of an engine nutrient → a `medium:` quality flag that the reviewer must accept explicitly (existing rule in `food_review_problems`); calculated → an `info:` flag, shown | P7 | existing flag acceptance |
| P9 | Draft review package: draft food reviews (status `imported` / `needs_review`, nothing decided) and draft template definitions (proposed portions labelled as proposed, proposed categories with reasons, status `needs_review`); a worksheet for the doctor; a script that applies the doctor's decisions only through the existing lifecycle (`transition`) | `data/phase3_drafts/`, `scripts/` | `transition`, `publish`, `check_published` |
| P10 | Reviewer registry: stays **empty** (the doctor's reviewer id is not known; it is added by the team); single reviewer, no assignment | — | `CATALOGUE_REVIEWERS` |
| P11 | GMP Backend: `production_engine_config()` loads a pinned registry and policy (path + SHA-256 from environment), accepts them only if registered as production in the ML library, and passes the slot mapping; default stays "refuse" | `GMP_Backend_candidate/backend/app/gmp/meal_plans/orchestrator.py` | existing catalogue pinning pattern |

## Out of this authorization (to be documented, not done)

- **System Backend** (`DMS_shared_baseline_candidate`): `NutritionTargetsIn` still requires breakfast, lunch and dinner. Truly optional main meals end to end need that schema change and the dashboard form, which need a separate authorization.
- Bahrain data (excluded), production registration, enabling real-patient generation, and any clinical approval.

## Tests (written with each change)

- **Categories:** a template with several categories is selectable in each; a morning-snack-only template is never placed in an evening slot; the mapping is configurable (a different mapping changes the slot categories); days without breakfast, lunch or dinner work; categories are identical on every day of 7/14/30/90-day plans; production templates without a reviewed category and reason are refused.
- **USDA import:** pinned checksum refused on change; record count and identity; every value preserved with its state (missing stays missing, no zero); value-basis mapping total, with unknown codes treated as not stated; energy and carbohydrate source nutrient recorded; source decision recorded; Bahrain never read.
- **Review:** the lifecycle is unchanged; USDA foods can't be approved while estimated flags are unaccepted or allergens/diet are unreviewed; the BFCT behaviour of publish and check is unchanged; a USDA catalogue built from fixture reviews passes `check_published`; drafts are never approved.
- **Engine:** generation with the categorised fixture registry for 7/14/30/90 days; allergy and restriction exclusions; recalculated totals and portion scaling.
- **GMP Backend:** production config refuses unpinned, unregistered or synthetic inputs; accepts registered fixtures only in tests.
- **Regression:** full ML suite (baseline before changes), GMP Backend suite, GMP↔DMS harness.
