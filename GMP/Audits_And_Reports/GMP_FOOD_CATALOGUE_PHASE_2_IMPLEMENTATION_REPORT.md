# GMP Food Catalogue Phase 2: Review Layer and Catalogue Infrastructure

- **Date:** 2026-12-23
- **Repository changed:** GMP ML only (`Downloads\diabetes_ml_dataset\diabetes_ml_dataset`, branch `ml-improvements`,
  HEAD 59020ae, uncommitted).
- **Backup before the change:**
  `Documents\DMS_backups\2026-12-23_pre_catalogue_phase2\gmp_ml_workspace_2026-12-23_pre_catalogue_phase2.zip`
  (474 files, verified, SHA-256 `058b81f2ef18efc24850c6c1c2fdeed185adcbb8c751eaa159b3f2691d5fc3e1`, plus a Git bundle).
  The Phase 9.5 (2026-12-19) and pre-10B (2026-12-23) backups are untouched.

---

## 1. Executive summary

GMP now has the **technical infrastructure** to manage a reviewed Arab and Middle Eastern food catalogue safely:
1. an immutable source layer exposing all 38 BFCT nutrients;
2. a separate human-review layer with a recorded lifecycle;
3. recipe and snack definitions;
4. a builder that publishes only approved, complete items, as the engine's existing `FoodSnapshot` / `MealTemplate`
   contracts, with an exclusion reason for everything else;
5. an independent checker;
6. a review worksheet and coverage report for all 196 records;
7. named reviewers on substitution rules.

**The catalogue is empty and stays empty by design.**
- No review, recipe, snack, serving or allergen value was created.
- The reviewer registry is empty.
- Today all 196 records are excluded with `no_review`, and the builder publishes nothing.

The engine is unchanged. All existing tests pass.

## 2. Implementation architecture

```
frozen BFCT JSON (read only, pinned SHA)
      | catalogue_source.load_bfct_source
      v
SourceFoodRecord x196  (all 38 nutrients + states/units/printed text, recipe annex verbatim, raw record)  -- immutable
      |                                   FoodReview (separate files, human decisions, lifecycle, history)
      |                                   RecipeDefinition (recipes / snacks, structure only)
      v                                   SubstitutionRule (+ named reviewer)
catalogue_publish.publish ----> FoodCatalogue (FoodSnapshot)  +  TemplateRegistry (MealTemplate, SubstitutionRule)
      |                         or None when nothing is approved;  + exclusions with reasons
      v
catalogue_check.check_published (independent, C1-C10)        existing engine (generator / validator) - unchanged
```

All new modules use only the standard library, pydantic and the package (no pandas). The architecture guard test
passes.

## 3. Files created and modified (ML repo only)

**Created:**

| File | Purpose |
|---|---|
| `dms_ml/meal_plan/catalogue_source.py` | Source food record layer |
| `dms_ml/meal_plan/catalogue_review.py` | Food review layer, lifecycle, reviewer registry (empty) |
| `dms_ml/meal_plan/catalogue_recipes.py` | Recipe and snack definitions |
| `dms_ml/meal_plan/catalogue_publish.py` | Safe builder |
| `dms_ml/meal_plan/catalogue_check.py` | Independent checker |
| `scripts/catalogue_review_worksheet.py` | Worksheet and coverage generator |
| `tests/test_food_catalogue.py` | 30 tests |
| `docs/food_data/catalogue/bfct_review_worksheet.json` and `.md` | Generated review worksheet |
| `docs/food_data/catalogue/catalogue_coverage.json` and `.md` | Generated coverage report |

**Modified:**

| File | Change |
|---|---|
| `dms_ml/meal_plan/templates.py` | `SubstitutionRule.review` (optional `ReviewRecord`; required for `approved`); serialisation unchanged when absent |
| `docs/meal_recommendation/GMP_MEAL_PLAN_ENGINE.md` | Section 3c; test table |

## 4. Source-data preservation results

Results on the real frozen BFCT file (read only; its SHA-256 is unchanged before and after, `8d63f77c…`):
- **Lossless:** all 196 records load and round-trip exactly (`raw()` equals the original record, every field).
- **Complete nutrients:** each record exposes **38 nutrients**, each with state (`reported / not_defined / trace /
  below_limit` + limit `/ excluded / not_reported`), value, source unit (`None` where the source gives none: `water`,
  `vitamin_a_retinol`), printed text, and whether the source publishes it for that food type. There is no zero-fill and
  no conversion.
- **Backward compatible:** `engine_nutrients()` gives **0 differences** from the existing 6-nutrient path
  (`catalogue_build.bahrain_food_snapshots`) for all 196 records. `FoodSnapshot` and `NUTRIENT_KEYS` (5) are
  unchanged.
- **Same basis ambiguity:** 83 dishes are flagged, identical to `catalogue_build`.
- **Immutable:** records are frozen models; nested source data is reachable only as copies.
- **Recipe annex:** the text is kept verbatim. 284 of 617 lines carry a readable quantity, **marked `unverified`**;
  the other lines are labelled "no quantity" or "number without a unit".

## 5. Review-layer implementation (`catalogue_review.py`)

`FoodReview` records:
- `food_ref`, the `source_record_sha256` it was made for, version, data use;
- display names and aliases (each with its source);
- the measurement-basis decision (`unresolved / confirmed_as_stored / rejected`);
- serving definitions (amount and unit in the record's basis unit only);
- the **allergen review on the project's R1 scale** (same 14 codes and order, same 4 values as
  `dms_ml/recommend/allergens.AllergenPresence`, tested). All 14 codes are required; it is fail-closed: only
  `does_not_contain` clears a code;
- the dietary review (4 restrictions);
- the nutrition review: acceptance of the source values, with every medium/high quality flag listed, and explicit
  acceptance of a `needs_manual_review` status. `no_nutrient_data` can never be accepted;
- decisions (who, when, evidence) for every item; reviewed / approved / rejection records;
- the full status history.

**Lifecycle (`transition`):**
- `imported → incomplete | needs_review | rejected`
- `incomplete → needs_review | rejected`
- `needs_review → reviewed | incomplete | rejected`
- `reviewed → approved | needs_review | rejected`
- `rejected → needs_review`
- `approved` is final for its version.

`reviewed` and `approved` are refused while `food_review_problems` lists anything. A rejection requires a reason.

**Reviewers:** `CATALOGUE_REVIEWERS = {}`. Production decisions are only accepted from registered reviewers (none
exist); synthetic tests use `test-` reviewers. No role, permission or second-person rule is invented.

## 6. Recipe and snack schemas (`catalogue_recipes.py`)

`RecipeDefinition` records:
- `RCP-nnnn` or `SNK-nnnn`, version, kind;
- Arabic and English names, regional aliases, documented regions, meal types;
- `composition_method`:
  - `analysed_dish`: one BFCT dish plus optional sides;
  - `calculated_from_ingredients`: batch quantities divided by servings;
  - `single_food`;
  - `food_combination`;
- components (`food_ref`, role, quantity or `None` if not documented, unit, quantity source, scalable);
- `unlinked_ingredients`, serving (definition, servings per batch, labels, source, decision), method text, sources;
- status with reviewed / approved / rejection records.

The model checks **structure only** (so drafts can be stored). Completeness is judged by the builder and checker.
Synthetic `ING###` ids from the 79-dish catalogue are refused as food references (tested).

## 7. Catalogue builder behaviour (`catalogue_publish.publish`)

**Foods** are published only if all of these hold:
- the review is `approved` with an empty problem list;
- the source hash is unchanged;
- the basis is decided;
- servings are in the basis unit;
- allergens, dietary attributes and nutrition are reviewed;
- energy and carbohydrate are reported;
- reviewers are permitted.

The published snapshot keeps the source values, and its allergens are fail-closed.

**Recipes and snacks** are published only if:
- the definition is approved;
- every component is a **published** food;
- quantities are documented;
- each unit is g/ml and equals the food's basis unit (no conversion);
- no food appears twice, and an analysed dish has no ingredient components (no double counting);
- nothing is unlinked;
- the serving is complete;
- amounts fit the template contract;
- the energy and carbohydrate of one serving are exact.

Published recipes and snacks are ordinary `MealTemplate`s (`MT-RCP-…`). The engine's own `template_problems` and
portioning accept them (tested).

**Substitutions** are published only if usable (approved **with a named reviewer**, or test-only) and both foods are
published.

**Exclusions:** every item not published is listed with its reasons, for example `no_review`,
`review_not_approved:needs_review`, `basis_ambiguous_unresolved`, `quality_flag_not_accepted:…`,
`required_nutrient_not_reported:…`, `source_changed_since_review`, `quantity_missing:c1`, `unit_unsupported:c1:cup`,
`unit_differs_from_basis:c1`, `duplicate_food:…`, `double_counting_or_missing_dish`, `food_not_published:…`,
`food_not_in_source:…`, `unlinked_ingredients:…`, `serving_missing`, `serving_incomplete:…`.

**Empty result:** with nothing publishable, `catalogue` and `registry` are `None`.

## 8. Independent validation behaviour (`catalogue_check.check_published`)

The checker does not import the builder. It re-derives everything from the raw source records with its own code and
`Fraction` arithmetic:

| Check | What it verifies |
|---|---|
| C1 | One approved review for the current source hash |
| C2 | Basis decided or unambiguous; serving and basis units |
| C3 | 5 nutrients equal the raw source |
| C4 | Allergens fail-closed; dietary attributes exact |
| C5 | Nutrition accepted; flags accepted; status acceptance; required nutrients |
| C6 | Every template has one approved definition |
| C7 | Component references, documented quantities and units, per-serving amounts |
| C8 | No double counting, unlinked ingredients or incomplete servings |
| C9 | Reviewer permissions |
| C10 | Substitutions |

It returns problems and never approves. Tampered nutrients, allergens or template amounts, missing definitions and
missing reviews are all detected (tested).

## 9. Review worksheet location

`Downloads\diabetes_ml_dataset\diabetes_ml_dataset\docs\food_data\catalogue\bfct_review_worksheet.md` (for people) and
`bfct_review_worksheet.json` (all fields). It covers all 196 records:
- ID, Arabic and English names, aliases;
- all 38 source nutrients, basis as stored and as printed (ambiguity marked), source status and flags;
- recipe text verbatim, parsed lines marked **unverified**, missing quantities;
- serving, allergen, dietary and review status;
- the human decisions required for that record.

**Internal only:** the BFCT licence is not verified.

## 10. Coverage report location

`docs\food_data\catalogue\catalogue_coverage.md` and `.json`:

| Measure | Count |
|---|---|
| Total source records | 196 (83 dishes, 113 products) |
| Complete records (all 5 engine nutrients reported) | 122 |
| Incomplete records | 74 |
| Energy and carbohydrate reported | 172 |
| Need a measurement-basis decision | 83 |
| Need serving-size review | 196 |
| Need allergen review | 196 |
| Need dietary review | 196 |
| With source issues needing specific nutritional review (status or medium/high flags) | 98 |
| Need nutrition acceptance before approval | 196 |
| No Arabic name | 113 |
| Recipes in the annex | 83 |
| Recipes with every line quantified (unverified) | 21 |
| Approved records | **0** |
| Published records | **0** |
| Published templates | **0** |
| Exclusion reasons | `no_review`: 196 |

## 11. Substitution reviewer changes

- `SubstitutionRule.review: ReviewRecord | None` reuses the existing shared `ReviewRecord`; it is not a new mechanism.
- An `approved` rule **must** carry `review.status == "reviewed"` with a reviewer. Synthetic reviews are only allowed
  on synthetic rules.
- Nothing is approved automatically, and no reviewer is invented.
- A rule without a review serialises exactly as before. The fixture and extended registry hashes are proven
  identical to their pre-change values (`a17fa6da…`, `86d7c6ab…`), so existing stored plans still verify (V14).
- The minimal-change order (keep → portion → one approved substitution → new) is unchanged in
  `preservation.py`, `builder.py` and validator V21.

## 12. Tests and results (all executed)

| Suite | Result |
|---|---|
| `tests/test_food_catalogue.py` with `DMS_BAHRAIN_FCT_PATH` (28 synthetic engineering tests + 2 read-only real-BFCT tests) | **30 passed** |
| Meal-plan suites + catalogue tests | 176 passed, 2 skipped (cross-repo test without `DMS_SYSTEM_BACKEND_DIR`; run in the full suite) |
| **Full ML suite** (`DMS_BAHRAIN_FCT_PATH` + `DMS_SYSTEM_BACKEND_DIR`) | **2,662 passed, 7 skipped** |
| **GMP Backend with the changed ML library** | **1,691 passed, 87 skipped** (identical to before) |

**Full ML suite reconciliation:** the previous result was 2,608 passed, 7 skipped. The difference of 54 is 30 new
tests plus 24 automatic per-file guard tests for the 6 new code files. The 7 skips are the same optional or heavy
tests as before.

**Test coverage:**
- source immutability and losslessness;
- every value state preserved, units never invented;
- the six-nutrient path and the 5-key engine view;
- the review lifecycle (no skipping, completeness, rejection reason);
- the empty production reviewer registry;
- approved-only publication and exclusion reasons;
- a changed source invalidating a review;
- ambiguous basis, flags and status acceptance, required nutrients;
- fail-closed allergens and the R1 scale;
- recipe references, missing quantities, unsupported and different units, duplicate counting, analysed dish plus
  ingredients;
- unlinked ingredients, missing or incomplete servings, unapproved definitions;
- calculated per-serving division;
- single-food and combination snacks;
- `ING` refusal;
- the independent checker on tampering;
- named substitution reviewers and unchanged hashes;
- empty-catalogue behaviour;
- the real worksheet (196 records, verbatim recipe text, unverified parsing) and real coverage.

**These synthetic tests prove software behaviour, not nutrition or clinical validity.**

## 13. Existing test regressions

None. The ML suite, the GMP Backend with ML, and the meal-plan, architecture and validator tests all pass.

## 14. Remaining supervisor and nutritionist decisions (technical support for each now exists)

| # | Decision | Where it would be recorded |
|---|---|---|
| D1 | BFCT dish basis | `FoodReview.basis` |
| D2 | Basic-ingredient source (USDA subset or other) | New source; the layer is BFCT-only today |
| D3 | BFCT licence | Outside code |
| D4 | Who reviews and approves; whether two people are needed | `CATALOGUE_REVIEWERS` |
| D5 | Serving sizes | `ServingDefinition` |
| D6 | Calculation method | `calculated_from_ingredients` = batch ÷ servings; no yield or retention factor is supported until one is approved |
| D7 | Which dishes, sweets and products suit diabetic patients | Not encoded anywhere (deliberately) |
| D8 | Regional scope and recipe sources | `RecipeDefinition.sources` / `regions` |
| D9 | Completing the 62 recipes lacking quantities | Worksheet lists them |
| D10 | Use of the 79-dish names (never values) | Not used |

## 15. Known limitations

- **BFCT only:** the source layer reads BFCT. A reviewed USDA or other ingredient source needs its own source adapter
  (the `UsdaSubset` contract already exists in `catalogue.py`).
- **No storage location for real reviews and recipes yet:** they are Python/JSON models; loading them from versioned
  files and pinning approvals by checksum (as R1 does) is the next technical step.
- **No production pins:** publishing produces a catalogue and registry, but nothing is pinned in
  `PRODUCTION_CATALOGUES` or `PRODUCTION_TEMPLATE_REGISTRIES` (approvals required).
- **No unit, yield or density factors** of any kind are supported.
- **Allergen limits:** the R1 *data files* are not reused (they cover synthetic ING ingredients); the vocabulary and
  value scale are shared.
- **Worksheet parsing** is naive by design (unverified suggestions only).
- **Licence:** the worksheet files contain BFCT data and are internal only.

## 16. Repositories modified

- **Modified:** GMP ML only (files in §3). Status went from 85 to 87 changed paths (2 new top-level untracked
  entries; the other new files are inside directories that were already untracked).
- **GMP Backend:** not modified. All 576 files are byte-identical to the Phase 9.5 manifest.
- **System Backend:** not modified. Only the earlier Phase 10B changes are present (70 changed paths); the BFCT file
  is unchanged (SHA-256 `8d63f77c…`).
- **Phase 10B work:** untouched.

## 17. Commits, pushes and deployments

None.
