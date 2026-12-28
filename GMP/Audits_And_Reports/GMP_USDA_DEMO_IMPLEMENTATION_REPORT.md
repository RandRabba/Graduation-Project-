# GMP Isolated Demo on Real USDA Ingredients: Implementation Report

- **Date:** 2026-12-23
- **Decisions applied:** D1, D2 (with conditions) and D3 (supervisor, 2026-12-23).
- **Repository changed:** GMP ML only (`Downloads\diabetes_ml_dataset\diabetes_ml_dataset`, branch `ml-improvements`,
  HEAD 59020ae, uncommitted).
- **Backup before the change:** `Documents\DMS_backups\2026-12-23_pre_usda_demo\` (485 files, verified, plus a Git
  bundle).
- **Pinned USDA source, kept outside every repository:**
  `Documents\GMP_sources\usda_fdc_sr_legacy_2018-04\FoodData_Central_sr_legacy_food_csv_2018-04.zip`
  (SHA-256 `b80817294b8850530aaedf2e515c02593b1824f763a0ff356e5c2081643e6fd0`).

## 1. Result

GMP's unchanged engine now generates validated 7-, 14-, 30- and 90-day meal plans in an isolated test mode, using
**25 real USDA FoodData Central SR Legacy ingredients** and 18 test-only templates whose amounts are USDA household
measures.

**Five synthetic profiles produce plans:**
- 0 hard-constraint violations;
- independent re-validation passes (22/22 checks);
- deterministic output.

**Three synthetic profiles are refused safely:**
- milk allergy and vegetarian: every food is excluded because USDA allergen and dietary data are unreviewed (fail
  closed);
- no targets: refused (`targets_missing`).

**Production is unchanged and still refused.**

## 2. What was built

| Item | File | Content |
|---|---|---|
| USDA subset (data) | `data/usda_subset/gmp_basic_ingredients_v1.json` (SHA-256 `3994a2d992c4395cc57b32a52aebdbcf9508fb56ee3078e87792f9173f9457f3`) | The 25 approved FDC IDs copied verbatim: description, publication date, 5 engine nutrients plus sugars and sodium with USDA units, **derivation code per value** (5 assumed zero "Z", 37 "not stated"), all household measures with gram weights. Labelled `synthetic_test` (demo only); `allergen_review: unreviewed`. |
| Source sidecar | `data/usda_subset/gmp_basic_ingredients_v1.source.json` | Zip SHA, URL, files, licence (CC0), citation, IDs, subset SHA |
| Reproducible build | `scripts/build_usda_subset.py` | Reads the pinned zip in place (checks its SHA), checks each ID's description, copies values without rounding or conversion, never overwrites. A rebuild is byte-identical (tested). |
| Contract extension (backward compatible) | `dms_ml/meal_plan/catalogue.py` | `UsdaNutrient.unit` and `.derivation` (`UsdaDerivation`: stated, code, description); `UsdaSubsetFood.extra_nutrients` and `.portions` (`UsdaPortion`). Absent fields are not serialised, so existing subsets keep their hash (tested). `usda_food_snapshots` now shows `info:USDA_ASSUMED_ZERO:<nutrient>` and `info:USDA_DERIVATION_NOT_STATED:<nutrient>` as `quality_flags`. Dietary attributes stay `unknown`; unreviewed allergens list nothing. |
| Demo fixtures (tests/, never imported by production) | `tests/gmp_usda_demo.py` | Catalogue via the existing adapter; **18 test-only templates** (5 breakfast, 7 lunch/dinner, 6 snacks); each component recorded as (FDC ID, USDA portion ID, multiplier 1 or 2); no NLEA label servings used. 8 synthetic profiles with synthetic test targets (energy and carbohydrate ranges only); synthetic policy from `tests/meal_plan_fixtures.py`. |
| Tests | `tests/test_gmp_usda_demo.py` | 14 tests (§5) |
| Demo runner | `scripts/demo_gmp_usda.py` | Writes `docs/meal_recommendation/evaluation/gmp_usda_demo_results.md` (all profiles × 7/14/30/90 days, pairwise differences, sample days); never overwrites without `--force` |

**Not changed:** the meal-generation engine (generator, builder, preservation, validator), the Phase 2 catalogue
modules, the GMP Backend and the System Backend.

## 3. Isolation from production (verified)

- **Data use:** every demo input is `data_use: synthetic_test`.
  - A production request with demo inputs is refused with `data_use_mismatch`.
  - The demo catalogue is not production-pinned; `PRODUCTION_CATALOGUES`, `PRODUCTION_TEMPLATE_REGISTRIES`,
    `PRODUCTION_POLICIES` stay `{}` and `PRODUCTION_USDA_SUBSET` stays `None`.
  - The test-only templates are never usable in a production registry.
  - A production-relabelled, unreviewed subset produces no usable foods. *(tested)*
- **GMP Backend's real `production_engine_config()`** was run read-only with `DMS_GMP_CATALOGUE_PATH` /
  `_SHA256` pointing at the demo catalogue, with the correct hash. The result was `catalogue=None, registry=None,
  policy=None`: it is rejected.
- **Demo code location:** all demo code is in `tests/`.

## 4. The three 7-day demonstration plans (actual runs after the full suite passed)

All three are synthetic profiles with synthetic test targets. Every check passed for all three:
- 7 days × 4 slots (breakfast, snack_1, lunch, dinner);
- no missing meals;
- every energy and carbohydrate total exact and non-negative;
- every meal and day target check within range;
- independent re-validation passed (22/22) and plan validation passed;
- deterministic re-run identical;
- every food a `usda_fdc:` record.

| Profile | Daily energy (kcal) | Daily carbohydrate (g) | Distinct meals | Max uses of one meal / 7 days (cap 3) | Same meal on the next day | Same meal at lunch and dinner |
|---|---|---|---|---|---|---|
| a-standard | 1,105–1,201 | 142–188 | 18 | 3 | 0 | 2 days |
| b-lower-carb | 1,009–1,097 | 100–145 | 17 | 3 | 0 | 3 days |
| c-higher-energy | 1,502–1,525 | 178–231 | 14 | 3 | 6 | 2 days |

**Explanations available in each plan:**
- per meal: origin and `target_check`;
- per modified meal: `change` (kind, `fixes`, nutrient effect);
- `missing_information` (here: sex, height and weight "not available; not used by this plan");
- `exclusions_summary` (b and c: one template cannot meet the slot targets at any permitted portion);
- metadata (seed and input hashes) and the validation report.

**Example (a-standard, day 1, 1,133 kcal / 142 g carbohydrate):**
- breakfast: low-fat yogurt 170 g + apple 149 g;
- snack: whole-milk yogurt 113 g;
- lunch: roasted chicken breast 140 g + boiled potato 167 g + cucumber 52 g;
- dinner: chickpea salad (chickpeas 164 g, tomato 123 g, cucumber 52 g, onion 14 g, olive oil 13.5 g, whole-wheat
  pita 28 g).

All seven days for each profile are printed in this session's run output. Samples are also in
`gmp_usda_demo_results.md`.

**Other profiles:**
- **e-meal-history:** keeps the patient's own measured breakfast unchanged, and adjusts their lunch with one portion
  change (cooked rice 316 g → 255 g; reason `carbohydrate_g:above, energy_kcal:above`). V21 independently confirms
  both the reason and that it is the smallest change.
- **d-two-snacks:** 5 slots per day.
- **f (milk allergy), g (vegetarian), h (no targets):** refused for all 4 durations, as intended.

**Durations:** 7, 14, 30 and 90 days are all valid for the five plan profiles, taking at most 0.6 s per 90-day plan
including validation.

## 5. Tests and results (all executed)

| Suite | Result |
|---|---|
| `tests/test_gmp_usda_demo.py` | **14 passed** |
| **Full ML suite** | **2,684 passed, 0 failed, 7 skipped** |
| **GMP Backend with the updated ML library** | **1,691 passed, 87 skipped** (identical to before) |

**What the 14 demo tests cover:**
- the pinned subset and its 25 IDs;
- a byte-identical rebuild from the pinned zip, and refusal to overwrite;
- all 125 engine values, units, derivation presence and portion gram weights verbatim against the USDA CSV;
- derivations visible on engine foods, and unknown dietary attributes;
- unchanged hashes of existing subsets;
- every template amount equal to a USDA measure × multiplier for that same food, and no NLEA servings;
- 7/14/30/90-day plans valid and deterministic for five profiles;
- personalisation differences (mean carbohydrate b < a, energy c > a, 5 slots for d, fewer than 60% identical
  slot-days between any pair);
- meal history kept and minimally adjusted;
- fail-closed refusals;
- isolation from production.

**Full ML suite reconciliation:** the previous result was 2,662 passed; the new total is 2,662 + 14 demo tests + 8
automatic per-file guard tests for the 2 new scripts.

**One failure was found and fixed** during the first full run. The guard
`test_meal_provenance.py::test_only_the_engine_consumes_meal_provenance` forbids the word "provenance" in
`scripts/`, and my build script used it. The guard was not changed: the script's sidecar is now named `.source.json`.
The rerun gave 0 failures.

The 7 skips are the same optional or heavy tests as before.

## 6. Honest observations and limitations

- **Not reviewed for patients:** ingredients have no allergen or dietary review. Profiles with allergies or
  restrictions are therefore refused (fail closed); this is correct, and is not a bug.
- **Small library:** with 18 templates, every profile uses nearly the same meal set over 30 days (meal-set distance
  0–0.4). The plans still differ day by day (2.5–17.5% identical slot-days between pairs) and in totals.
- **The synthetic variety rule** (3 uses per 7 days) allows the same meal at lunch and dinner on one day. The
  higher-energy profile also repeats meals on consecutive days (6 times in 7 days), because fewer templates fit its
  ranges. A stricter rule would be a product decision.
- **Scaled portions:** under the synthetic policy (scale 0.5–1.5, 5 g steps), the engine scales template amounts
  (for example lentils 295 g, chicken 210 g for the higher-energy profile). These are engine portion variants of the
  USDA-measure amounts, validated by V16. They are **not** recommended servings.
- **Raw records** (raw rice, chicken, egg, lentils, chickpeas, potato) are in the subset but used by no template
  (they are for future recipes). There is no raw↔cooked conversion anywhere.
- **Scope of the demo:** it runs at the ML engine level. A run through the GMP Backend API would use the existing
  test-mode override (as in the Phase 5 E2E server), which was not exercised in this step.

## 7. Exact changed files (ML repo)

**New:**
- `data/usda_subset/gmp_basic_ingredients_v1.json`
- `data/usda_subset/gmp_basic_ingredients_v1.source.json`
- `scripts/build_usda_subset.py`
- `scripts/demo_gmp_usda.py`
- `tests/gmp_usda_demo.py`
- `tests/test_gmp_usda_demo.py`
- `docs/meal_recommendation/evaluation/gmp_usda_demo_results.md` (generated)

**Modified:**
- `dms_ml/meal_plan/catalogue.py` (backward-compatible USDA fields and derivation flags)

**Git status:**
- **ML repo:** 87 → 92 changed paths (the 5 new top-level entries above; the others are inside folders that were
  already untracked). Branch and HEAD are unchanged.
- **GMP Backend:** 58 changed paths, not modified.
- **System Backend:** 70 changed paths, not modified.

**Nothing published:** no commits, pushes, resets, cleaning or discarding.
