# GMP Arab and Middle Eastern Food Catalogue: Phase 1 Audit and Design

- **Date:** 2026-12-23
- **Type:** audit and design only. No repository file was changed (§13). Everything here comes from reading code and
  data in place (read-only Python runs on the frozen BFCT file).
- **Labels used:** **[VERIFIED]** = checked in code or data now; **[RECOMMENDATION]** = proposed design;
  **[DECISION]** = needs the supervisor or a nutritionist; **UNVERIFIED** = could not be checked.

**Correction of earlier reports.** The Phase 9 and Phase 10A reports said BFCT has "no sodium". That is true only of
the ML loader, which maps 6 nutrients (`dms_ml/food_data/bahrain_fct.py`, `MACRO_KEYS`). The source file itself has
**38 nutrient keys**, including `sodium_mg` (144 records report it). [VERIFIED]

---

## 1. Executive summary

**Where GMP gets food records today [VERIFIED]**
- The meal-plan engine uses a `FoodCatalogue` of `FoodSnapshot`s (`dms_ml/meal_plan/catalogue.py`), built offline by
  `catalogue_build.build_catalogue` from the frozen BFCT 2025 file. An optional reviewed USDA subset is supported,
  but none exists.
- Production catalogues are pinned in `PRODUCTION_CATALOGUES`, which is **empty**.
- Every meal template in existence is **synthetic** (test fixtures). There are no real recipes or snacks in the GMP
  engine.

**BFCT is integrated faithfully but not usefully for planning [VERIFIED]**

What the integration does well:
- IDs, value states (`reported / not_defined / trace / below_limit / excluded / not_reported`) and provenance are
  preserved;
- nothing is converted or zero-filled.

Why it is not usable for planning yet:
- **196 records:** 83 traditional dishes (cooked-dish composition per 100 g, each with a recipe-annex text) and 113
  branded market products.
- **No basic ingredients:** no plain rice, chicken, lentils, chickpeas, olive oil, vegetables or fruit.
- **The printed basis of all 83 dishes is ambiguous** ("per 100 … ml/100, g/100 …").
- No serving sizes.
- No allergen or dietary data.
- 113 records have no Arabic name.
- Only 32 records are usable, unambiguous and complete for five nutrients.
- The licence is **not verified** (internal use only).

**Real recipes and snacks**
- BFCT has *dish compositions*, and recipe-annex text that is fully quantified for only **21 of 83** dishes.
- A separate 79-dish Arab catalogue exists (`dms_ml/recommend/dish_catalog.json`), but it is **synthetic**
  (`synthetic_unvalidated`, generated ingredient values) and must never be used for nutrition.
- Among the requested examples, **maqluba, mansaf, mujaddara and musakhan are not in BFCT**. Hommos, taboula, fatoush,
  falafel, foul and warak enab are.

**What blocks a reliable Arab catalogue**
1. The basis decision for the dishes.
2. No ingredient-level source for recipes BFCT does not contain.
3. No serving definitions.
4. No allergen or dietary review.
5. No reviewed templates or substitutions.
6. No approval workflow or approvers.
7. The BFCT licence.

**Proposed architecture [RECOMMENDATION]:** three layers on top of the existing engine. The engine is not replaced.
1. **Source food records:** unchanged imports (BFCT, plus a reviewed USDA subset for basic ingredients if approved).
2. **A reviewed overlay** that never edits source values: basis decision, allergens (reusing the existing R1 allergen
   framework), dietary attributes, names and aliases, serving definitions, per-record status.
3. **Recipes, meals and snacks:** recipes defined either as an *analysed BFCT dish* or as *documented ingredients and
   quantities*, then published as ordinary `MealTemplate`s. A status lifecycle (imported → incomplete / needs_review →
   reviewed → approved / rejected) controls what can be pinned for production.

---

## 2. Existing food-data architecture [VERIFIED]

| Component | Location | Role | Status |
|---|---|---|---|
| Frozen BFCT 2025 JSON (SHA-256 `8d63f77c…af74a`, 1,296,238 bytes) | `DMS_System_Backend/backend/data/bahrain_food_database.json` | Single nutrition source for dishes and products | Pinned in both the System Backend (`BAHRAIN_FCT_SHA256`) and ML (`bahrain_fct.PINNED_SHA256`) |
| ML BFCT loader | `dms_ml/food_data/bahrain_fct.py` (`load_bahrain_fct`, `usability`, `lookup`) | Read-only; value states; usability verdict | Maps 6 nutrients only (`MACRO_KEYS`) |
| GMP catalogue contract | `dms_ml/meal_plan/contracts.py` (`FoodSnapshot`, `FoodNutrient`), `catalogue.py` (`FoodCatalogue`, `load_catalogue`, `UsdaSubset`, `usda_food_snapshots`, `PRODUCTION_CATALOGUES = {}`, `PRODUCTION_USDA_SUBSET = None`) | What the engine plans with | No production catalogue |
| Offline builder | `dms_ml/meal_plan/catalogue_build.py` (`bahrain_food_snapshots`, `build_catalogue`) | BFCT (+ optional USDA) → FoodCatalogue | Marks the 83 dishes `ambiguous_printed_basis`; allergens `unreviewed`; dietary attributes `unknown` |
| Templates and substitutions | `dms_ml/meal_plan/templates.py` (`MealTemplate`, `TemplateComponent`, `SubstitutionRule`, `TemplateRegistry`, `PRODUCTION_TEMPLATE_REGISTRIES = {}`) | Meals the engine may propose; approved ingredient swaps | Synthetic only (`tests/meal_plan_fixtures.py`, `tests/meal_plan_eval_profiles.py`); test-only templates on real BFCT refs in `tests/test_meal_plan_bahrain.py` |
| Engine use | `restrictions.FoodFilter`, `portions.fit_template_variants`, `preservation.preserve_meal`, `builder`, `validator` (V04–V07, V12, V13, V16) | Filters foods, scales portions, preserves meals, validates | Ready for real data; needs approved inputs |
| Synthetic dish catalogue (recommender, not GMP) | `dms_ml/recommend/dish_catalog.json` (79 dishes), `dish_registry.json`, `catalog.py`; ingredients `data/food_nutrition.csv` (125 ING rows, generated by `scripts/generate_dataset.py`) | Earlier recommendation work | `validation_status: synthetic_unvalidated`; Arabic names null; allergens "not_available" |
| R1 allergen framework | `dms_ml/recommend/allergens.py`, `allergen_vocabulary.json` (14 EU Annex II codes), `ingredient_allergens.json` (all `unreviewed`), `allergen_approvals.py` | Fail-closed allergen review: 4-value scale, pinned approvals, registered reviewers | Covers synthetic ING ids only; not used by GMP |
| FOOD↔ING identity map | `dms_ml/food_data/identity_map.py` | Reviewed mapping contract | **Empty** by design ("no mapping is guessed") |
| System Backend nutrition (meal analysis) | `backend/app/services/nutrition/bahrain.py`, `usda.py` (live USDA FDC client), `matching.py`, `calculation.py` | Matches photographed foods to `bahrain_fct:` / `usda_fdc:` records | Live USDA results are not reproducible; GMP never uses them (`catalogue.py` docstring) |
| DMS Food Registry (separate local project) | `Documents/dms-food-registry` (Stage 1, release 1.0.0) | Canonical, checksum-verified BFCT registry with all value states | Internal only; **licence NOT VERIFIED** (`docs/SOURCES.md`); not integrated |

---

## 3. BFCT 2025 integration findings [VERIFIED; read-only analysis of the frozen file]

**Source:** "Bahrain Food Composition Tables (BFCT), First Edition, 2025", Ministry of Health, Kingdom of Bahrain
(Nutrition Section).
- The JSON has 38 nutrient keys, 15 categories, a search index and value-status codes.
- Each record has: `food_id`, `canonical_name_en`, `canonical_name_ar`, `aliases`, `name_as_printed`, `category`,
  `food_type`, `nutritional_basis`, `nutrients`, `nutrient_annotations`, `printed_values`, `source_information`
  (pages, rows, data source per table, `data_status`, verification), `recipe_ingredients`, `quality_flags`,
  `excluded_values`, `duplicate_group`, `search_terms`.

**Records and names:**

| Aspect | Finding |
|---|---|
| Records | 196: `traditional_dish` 83, `market_product` 113 |
| Arabic names | 83 (all dishes); **0 of 113 products** |
| Aliases | 93 records have aliases (mean 2.44 per record); Arabic and English transliterations included |
| Basis | All stored as per 100 g. **All 83 dishes print "per 100 (column units ml/100, kcal/100, g/100 …)"**, so their basis is ambiguous, flagged `ambiguous_printed_basis` and excluded unless a policy allows it |
| Serving sizes | **None** in the source |
| Recipe annex | Present for all 83 dishes (`ingredients_as_printed` plus `ingredient_items`). Only **21 of 83** have a quantity and unit on every item; 284 of 617 items carry "Ng"; the others have no quantity, a number without a unit ("350 Sweet peppers", "1250 water") or split text ("and coriander"); 229 distinct, unnormalised ingredient names ("onion" / "onions"). It describes the analysed dish; it is **not** a computable recipe. |

**Where the nutrient values come from (per table):**

| Origin | Records |
|---|---|
| MOH direct chemical analysis | 27 |
| FCT Kuwait | 23 |
| FCT Lebanon | 11 |
| FCT Oman | 8 |
| FCT Jordan | 5 |
| Mixed per table | 9 |
| Market products: `NOT_STATED` | 113 |

**Quality:**
- `data_status`: 82 verified, 66 verified_with_warnings, 47 needs_manual_review, 1 no_nutrient_data.
- 6 duplicate groups.
- Quality flags: 38 high, 75 medium, 61 low.

**Nutrient states (196 records; nothing missing without a state, except sodium):**

| Nutrient | Reported | not_defined | below_limit | excluded | No value and no state |
|---|---|---|---|---|---|
| energy_kcal | 181 | 1 | 13 | 1 | 0 |
| carbohydrate_g | 173 | 5 | 17 | 1 | 0 |
| protein_g | 170 | 1 | 24 | 1 | 0 |
| fat_g | 158 | 4 | 32 | 2 | 0 |
| fiber_g | 134 | 17 | 45 | 0 | 0 |
| sugars_g | 109 | 45 | 42 | 0 | 0 |
| sodium_mg | 144 | 7 | 18 | 2 | 25 |

`trace` does not occur in this release (the state is supported).

**Usable for GMP** (`catalogue_build` + `restrictions.FoodFilter` rules):
- 144 records are usable by the loader's verdict;
- 71 are usable *and* have an unambiguous basis (all of them market products);
- 32 of those report all five GMP nutrients, mostly infant cereals, ice creams, flour, syrups and processed meats.
- **No traditional dish is usable today**, because of the basis ambiguity.

**Coverage of the requested dishes:**
- **Present:** Hommos (FOOD with recipe), Taboula, Fatoush, Falafel, Foul Moudamas, Baba Ghanouj, Mahshi Waraq Enab
  bi Zait, Malfouf Mahchi, Mahshi Koosa, Kofta, Shish Tawooq, chicken/meat Shawarma, Fatira (cheese, zaatar,
  spinach…), Machboos (chicken, meat, hamour), Harees, Biryani, Balaleet, Maamoul Tamer, Baqlawa, Kounafa.
- **Absent:** maqluba, mansaf, mujaddara, musakhan, kabsa, plain yogurt/laban, and all basic ingredients and fruit.

**Licence:** "NOT VERIFIED". Use is restricted to the internal graduation project; do not publish
(`dms-food-registry/docs/SOURCES.md`).

**The appendix lists every record:** id, names, aliases, type, nutrient availability, basis, serving, allergen
status, data status and approval.

---

## 4. Current catalogue quality assessment

| Requirement for production generation | State | Evidence |
|---|---|---|
| Real foods with reported targeted nutrients | ⚠️ 32 complete records, not meal-like | §3 |
| Traditional dishes usable | ❌ basis ambiguity (83/83) | `catalogue_build.py` `ambiguous` |
| Basic ingredients for recipes | ❌ none in BFCT; no reviewed USDA subset (`PRODUCTION_USDA_SUBSET = None`) | `catalogue.py` |
| Serving definitions | ❌ none | Source has none; `FoodSnapshot` has no serving field |
| Allergen data | ❌ all `unreviewed`; any patient with a listed allergy gets an empty catalogue | `catalogue_build.py`; `restrictions.FoodFilter` |
| Dietary attributes | ❌ all `unknown`; any restricted patient gets an empty catalogue | Same |
| Arabic names | ⚠️ dishes yes; products no | §3 |
| Real meal templates and snacks | ❌ none (only synthetic) | `templates.py`, tests |
| Approved substitutions | ❌ none; `SubstitutionRule` has no reviewer field | `templates.SubstitutionRule` |
| Approval / pinning | ❌ all production registries empty; no approver defined | `PRODUCTION_*` |
| Licence | ❌ BFCT not verified | Food Registry `SOURCES.md` |
| Confirmed meals from photos are preservable | ⚠️ only if their `bahrain_fct:` refs are in the catalogue; `usda_fdc:` refs need a reviewed subset | SB `matching.py`; ML `preservation.preserve_meal` |

**Conclusion [VERIFIED]:** the integration is correct and safe (nothing is invented, unknowns stay unknown), but the
catalogue is **not sufficient** for reliable production generation.

---

## 5. Food ingredient data model proposal [RECOMMENDATION]

Keep `FoodSnapshot` as the engine-facing record, with no contract change for Phase 2. Add an **offline, reviewed
overlay** keyed by `food_ref` that the builder merges. It never changes source values.

```
FoodReview (one per food_ref, versioned, append-only history)
  food_ref                       "bahrain_fct:FOOD_0038" | "usda_fdc:<id>"
  source_record_sha256           hash of the source record reviewed (a changed source invalidates the review)
  status                         imported | incomplete | needs_review | reviewed | approved | rejected
  basis_decision                 {status: unresolved | confirmed_per_100g | rejected, evidence, reviewer} (BFCT dishes)
  state                          raw | cooked | as_served | unknown (as the source states; never inferred)
  names                          {ar, en} additions with source; aliases[] {text, lang, region, source, reviewed}
  servings[]                     {serving_id, label_ar/en, amount, unit (= basis unit), source, reviewer}
  allergens                      R1 4-value scale per EU code (contains / contains_exempt_derivative / may_contain /
                                 does_not_contain) + reviewer, date, evidence (e.g. BFCT recipe annex page)
  dietary_attributes             vegetarian / vegan / gluten_free / lactose_free: compatible / incompatible / unknown
                                 + reviewer + evidence
  quality_decisions[]            per high/medium quality flag: accepted / value_rejected + reason
  reviewed_by / reviewed_at / approved_by / approved_at
```

How the builder uses the overlay:
- **Source values:** nutrient values and states come from the source only.
- **Basis:** `basis_status = confirmed` only from an approved `basis_decision`.
- **Allergens:** `allergen_data = reviewed` only from an approved review, mapping `does_not_contain` → absent;
  everything else → contains (fail closed, as R1).
- **Usability:** `usable = False` with reasons unless the status is `approved`.
- **No unit conversion:** a g↔ml conversion is never done. A density may only enter as a reviewed, sourced field in
  a later phase **[DECISION]**.

---

## 6. Recipe and meal data model proposal [RECOMMENDATION]

```
RecipeDefinition (versioned, reviewed; one file per recipe)
  recipe_id        "RCP-0001" (stable, never reused)          names {ar, en}; aliases[] {text, lang, region}
  regions          e.g. ["palestine", "levant", "gulf"] (as documented, not inferred)
  meal_types       breakfast / lunch / dinner / snack
  composition_method
    "analysed_dish"            nutrition = ONE BFCT dish record (e.g. FOOD_0038 Taboula), per 100 g as served;
                               ingredients listed for allergen / dietary review only (from the recipe annex)
    "calculated_from_ingredients"  nutrition = sum of documented ingredient records x documented quantities
  ingredients[]    {food_ref, quantity, unit (= record basis unit), state raw/cooked as the record, optional: false,
                    source}                                    (required for calculated recipes)
  batch            {servings: n, total_cooked_weight_g: number | null, yield_source}  (documented, never assumed)
  serving          {label_ar/en, amount, unit, definition: "1/n of batch" | "<g> as served", source}
  method_text      preparation steps (as documented), source
  sources[]        {type: bfct_annex | cookbook | dietitian_recipe | measured, reference, page}
  allergens / dietary_attributes   DERIVED from ingredient reviews (any unreviewed ingredient -> recipe unreviewed)
  status           imported | incomplete | needs_review | reviewed | approved | rejected (+ reviewer / dates)
```

**Publishing into the existing engine (no engine change):**
- **Analysed dish:** a `MealTemplate` with one component (the BFCT dish `food_ref`, `reference_amount` = the approved
  serving), plus optional documented sides (for example bread) as further components.
- **Calculated recipe:** a `MealTemplate` whose components are the ingredient `food_ref`s with per-serving
  quantities. The engine already computes totals with full state propagation (`arithmetic.total`), scales portions
  (`portions.fit_template_variants`) and validates them independently (V07/V08/V16). Each component's `scalable`
  flag follows the recipe (for example salt or spice not scaled) **[DECISION]**.
- **Meal:** a template may combine a recipe with sides (bread, salad, yogurt), each a component with its own
  approved serving.

---

## 7. Snack catalogue proposal [RECOMMENDATION]

Snacks are `MealTemplate`s with `meal_types=["snack"]`:
- (a) a **single food** with an approved serving, for example a fruit portion, a nut portion, yogurt (BFCT has
  "Yogurt full cream – Taibah"; fruit and nuts need an ingredient source);
- (b) a **combination**, for example dates and laban, or vegetables and hommos, with documented quantities per
  component.

Every snack needs the same reviews as a meal (allergens, dietary attributes, serving) before it is approved.
Traditional sweets in BFCT (maamoul, baqlawa, kounafa…) are only candidates: whether sweets belong in a diabetes snack
catalogue is a **[DECISION]**.

---

## 8. Nutritional calculation and validation strategy

| Calculation | Safe now? | Basis |
|---|---|---|
| Portion of one record: value × amount / basis | ✅ implemented (`arithmetic.item_nutrients`; validator recomputes with `Fraction`) | Same unit as the basis only |
| Sum of components with state propagation (unknown → open interval; `below_limit` → [0, limit]) | ✅ implemented (`arithmetic.total`; V08) | Never zero-filled |
| Scaling a template within policy limits | ✅ implemented (`portions`) | Policy grid |
| Calculated recipe per serving = Σ(ingredient values × raw quantities) / servings | ✅ safe if every ingredient record is approved, its state (raw/cooked) matches the quantity, units match, and servings are documented | No yield needed when the serving is defined as a fraction of the batch |
| Per 100 g of cooked recipe | ⚠️ only with a **measured or documented** cooked weight | Never assumed |
| Nutrient retention or yield factors, oil absorption, edible-portion factors | ❌ not without a sourced method approved by a nutritionist **[DECISION]** | — |
| Raw ↔ cooked substitution of records | ❌ never implicit; a recipe states which record (raw or cooked) each quantity refers to | — |
| g ↔ ml | ❌ never without a reviewed density **[DECISION]** | Existing rule (SB `matching.py`, ML contracts) |

**Integrity checks [RECOMMENDATION]**, for a builder/validator in Phase 2:
1. No double counting: a template must not contain an analysed-dish record together with ingredients of that dish's
   own recipe, and a recipe has exactly one composition method.
2. Every component's unit equals its record's basis unit.
3. A recipe with any unapproved ingredient is `incomplete`.
4. Unknown targeted nutrients mark the recipe "not plannable for targets on that nutrient" (the engine already
   refuses such foods).
5. The source-record hash stored in each review must match the source.
6. Every value traces to a source record plus reviewer.

---

## 9. Integration with the existing GMP ML engine

The engine stays as it is. **[VERIFIED]** for what it already supports, **[RECOMMENDATION]** for how the catalogue
plugs in.

| Engine input | Today | With the catalogue |
|---|---|---|
| `FoodCatalogue` (pinned SHA) | `build_catalogue(BFCT, usda?)` | `build_catalogue(BFCT, reviewed USDA subset, overlay)`, then approval, then a `PRODUCTION_CATALOGUES` pin |
| `TemplateRegistry` | Synthetic | Built from approved `RecipeDefinition`s, meals and snacks, then a `PRODUCTION_TEMPLATE_REGISTRIES` pin |
| `SubstitutionRule` | Synthetic; no reviewer field | Reviewed rules (for example white → brown rice, regular → low-fat laban) **with reviewer attribution** (contract change, flagged in Phase 9) |
| Allergens / restrictions (`FoodFilter`, V13) | Fail closed: everything excluded | Overlay-reviewed `contains_allergens`, `dietary_attributes`; R1 review semantics |
| Patient targets, allergies, restrictions | Phase 10B delivers them through the System Backend | Unchanged |
| Meal history (preservation, familiarity) | Uses `bahrain_fct:` / `usda_fdc:` refs from confirmed meals | Preservable once those refs are in the approved catalogue. USDA components need the reviewed subset (or the meal stays non-preservable). |
| Variety / ranking / backtracking | Phase 8 | More approved templates directly improve variety (Phase 8 harness) |

**Not proposed:** no new optimiser, trained model, HMM or time-series model. The existing generator, preservation
order (keep → portion → one substitution → new) and validator are reused unchanged.

---

## 10. Approval and review workflow [RECOMMENDATION + DECISION]

```
imported --(automatic checks)--> incomplete (missing data, listed) | needs_review
needs_review --(reviewer: basis, allergens, dietary, servings, names)--> reviewed
reviewed --(approver)--> approved --(build + pin)--> production catalogue / registry
any --(reviewer/approver)--> rejected (reason)          approved --(new version)--> superseded
```

Rules:
- Statuses live in the overlay and recipe files, with reviewer, approver and dates. A changed source hash
  invalidates approval.
- The production builder includes **only `approved`** entries. Everything else appears in `exclusions_summary` with
  its reason.
- A recipe with unresolved allergens, incomplete targeted nutrients or ambiguous quantities can never reach
  `approved`; this is enforced by the validator.
- The existing R1 pattern (registered reviewers, pinned approvals checksum, fail-closed consumers) is the model.
- **Who** may review or approve is **not defined** in any repository **[DECISION]**.

---

## 11. Missing data and unresolved decisions

**Data gaps:**
- Basic ingredients (rice, legumes, meats, oils, vegetables, fruit, dairy).
- Serving sizes.
- Allergen and dietary data for all 196 records.
- Arabic names for 113 products.
- Quantified recipes for 62 of the 83 dishes.
- Recipes for maqluba, mansaf, mujaddara, musakhan and other Palestinian dishes.
- Cooked yields.

**Decisions needed:**

| # | Decision | Owner |
|---|---|---|
| D1 | Is the BFCT dish basis per 100 **g** (as stored)? Per dish or as a whole? Evidence: the source PDF and the Ministry. | Supervisor / nutritionist |
| D2 | Second source for basic ingredients: USDA FDC Foundation / SR Legacy (CC0, already supported by `UsdaSubset`) or regional FCTs (Kuwait, Lebanon, Jordan: licences unknown) | Supervisor |
| D3 | BFCT licence or permission for use beyond the internal project | Supervisor / Ministry |
| D4 | Who reviews and approves foods, recipes, templates and substitutions; is a second reviewer required? | Supervisor |
| D5 | Serving definitions (household measures, grams) per dish and snack | Nutritionist |
| D6 | The calculation method for recipes BFCT lacks (ingredient sum per serving; whether yield or retention factors are used) | Nutritionist |
| D7 | Which dishes, sweets and branded products are appropriate for a diabetes meal plan | Nutritionist / clinician |
| D8 | Regional scope (Palestinian, Levantine, Gulf) and the source recipes to use (cookbooks, dietitian recipes, measured) | Supervisor |
| D9 | Accept the 21 fully quantified BFCT recipes for allergen/dietary review, and how to treat the other 62 (manual completion from the PDF) | Nutritionist |
| D10 | Whether the synthetic 79-dish list may seed the *names and structure* of candidate recipes (never their values) | Supervisor |

---

## 12. Prioritised implementation roadmap (no clinical content invented)

1. **Phase 2: catalogue foundation (engineering, ML repo, offline tooling).**
   - Overlay and recipe schemas.
   - Status lifecycle.
   - Builder that merges approved overlay entries only.
   - Integrity validator (§8).
   - A coverage report per record and dish.
   - A review worksheet that shows each BFCT recipe annex verbatim, with parsed quantities marked as unverified
     suggestions.
   - Reviewer attribution on `SubstitutionRule` (contract minor version).
   - Tests on synthetic data, plus read-only real-BFCT reports.
2. **Phase 3: data review (nutritionist; needs D1, D4, D5, D9).** Basis decision; allergen and dietary review of the
   83 dishes from the recipe annex and PDF; serving definitions; Arabic names.
3. **Phase 4: ingredient source and calculated recipes (needs D2, D6, D8).**
   - Freeze and review a USDA subset of basic ingredients (the contract exists).
   - Author Palestinian and regional recipes with documented quantities, sources and servings.
   - Calculate per serving.
4. **Phase 5: meals, snacks and substitutions (needs D7).** Author and review templates and snacks; run the Phase 8
   evaluation harness on the real reviewed catalogue for 7/14/30/90 days.
5. **Phase 6: approval and pinning (needs D3, D4).** Pin the catalogue and template registry for production, together
   with the generation policy (Phase 9 blocker).

---

## 13. Repositories and files inspected (read only); no repository files modified

**Repository state at the audit (unchanged after it):**

| Repository | Branch / HEAD | Changed paths |
|---|---|---|
| ML | `ml-improvements` / 59020ae | 85 |
| GMP Backend | `gmp-stage1-contracts` / c5a1ca9 | 58 |
| System Backend | `main` / efd1e25 | 70 (includes the uncommitted Phase 10B work) |
| Food Registry | no commits | 9 untracked |

Latest backups: `DMS_backups/2026-12-23_pre_phase10b`, `2026-12-19_phase9_5`.

**Files inspected:**
- **ML:** `dms_ml/food_data/bahrain_fct.py`, `identity_map.py`; `dms_ml/meal_plan/catalogue.py`, `catalogue_build.py`,
  `templates.py`, `contracts.py` (FoodSnapshot, FoodNutrient); `dms_ml/recommend/catalog.py`, `dish_catalog.json`,
  `dish_registry.json`, `allergens.py` (header), `ingredient_allergens.json` (header); `scripts/generate_dataset.py`
  (search); `data/food_nutrition.csv` (header and row count); `docs/meal_recommendation/GMP_MEAL_PLAN_ENGINE.md`
  (earlier).
- **System Backend:** `backend/data/bahrain_food_database.json` (read-only analysis);
  `backend/app/services/nutrition/bahrain.py`, `usda.py`, `matching.py` (headers).
- **GMP Backend:** none changed or needed beyond the earlier Phase 9/10A inspection (`app/gmp/meal_plans/orchestrator.py`
  `production_engine_config`: catalogue from `DMS_GMP_CATALOGUE_PATH` / `_SHA256`, pinned only).
- **Food Registry:** `README.md`, `docs/SOURCES.md`.

**Not modified:** no repository file was created or changed. The report is outside all repositories, and the BFCT
file was only read (its SHA-256 matches the pin).

---

## Appendix: every BFCT 2025 record

Columns:
- **AR** = Arabic name present; **Alias** = number of aliases.
- **E/C/P/F/Fi/Na** = state of energy / carbohydrate / protein / fat / fibre / sodium:
  - R = reported, ND = not_defined, BL = below_limit, X = excluded, T = trace, – = no value and no state.
- **Basis** = stored basis (`amb` = ambiguous printed basis).
- **Serving:** none in the source for every record.
- **Allergen:** unreviewed for every record.
- **Approval:** none for every record.
- **Status** = the source's `data_status`.

| ID | English name | AR | Alias | Type | E/C/P/F/Fi/Na | Basis | Status |
|---|---|---|---|---|---|---|---|
| FOOD_0001 | Khubz Tanoor | yes | 6 | dish | R/R/R/ND/R/R | 100 g amb | verified_with_warnings |
| FOOD_0002 | Khubz Regag | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0003 | Khubz Mahyawa | yes | 4 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0004 | Chapati | yes | 5 | dish | R/R/R/R/R/ND | 100 g amb | verified_with_warnings |
| FOOD_0005 | Karak Tea | yes | 6 | dish | R/R/R/R/R/R | 100 g amb | needs_manual_review |
| FOOD_0006 | Haloomi Cheese | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0007 | Mahalabia | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | needs_manual_review |
| FOOD_0008 | Machboos Dajaj | yes | 8 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0009 | Biriyani Dajaj | yes | 6 | dish | R/R/R/R/R/X | 100 g amb | needs_manual_review |
| FOOD_0010 | Dajaj Belfren | yes | 6 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0011 | Saloona Dajaj | yes | 6 | dish | R/R/R/R/ND/R | 100 g amb | verified_with_warnings |
| FOOD_0012 | Madroobah Dajaj | yes | 6 | dish | R/R/R/R/BL/R | 100 g amb | verified_with_warnings |
| FOOD_0013 | Harees Chicken | yes | 5 | dish | R/R/R/R/ND/R | 100 g amb | verified_with_warnings |
| FOOD_0014 | Masli Dajaj | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0015 | Shish Tawooq | yes | 6 | dish | R/ND/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0016 | Biryani Meat | yes | 5 | dish | R/R/R/R/ND/R | 100 g amb | verified |
| FOOD_0017 | Machboos Meat | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | needs_manual_review |
| FOOD_0018 | Qouzi | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0019 | Saloona Meat | yes | 6 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0020 | Marag Bamiah | yes | 6 | dish | R/R/R/R/ND/R | 100 g amb | verified_with_warnings |
| FOOD_0021 | Marag Shabzi | yes | 6 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0022 | Macarona Bachamel Meat | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0023 | Harees Meat | yes | 6 | dish | R/R/R/R/ND/R | 100 g amb | verified |
| FOOD_0024 | Kofta | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0025 | Warak Enab with Meat | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0026 | Mahshi Koosa | yes | 9 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0027 | Tikka Meat | yes | 6 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0028 | Machboos Hamour | yes | 7 | dish | R/X/R/R/R/R | 100 g amb | needs_manual_review |
| FOOD_0029 | Momawash Rubyan | yes | 6 | dish | R/R/R/R/ND/R | 100 g amb | needs_manual_review |
| FOOD_0030 | Fried Safi | yes | 5 | dish | R/BL/R/R/BL/R | 100 g amb | verified_with_warnings |
| FOOD_0031 | Grilled Supreme | yes | 4 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0032 | Rubyan Mashwi | yes | 5 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0033 | Fish Saneya | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0034 | Saloona Shuri | yes | 8 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0035 | Hammsat Rubyan | yes | 6 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0036 | Dried Fish | yes | 6 | dish | R/R/R/R/ND/R | 100 g amb | verified_with_warnings |
| FOOD_0037 | Steamed Crabs (Frozen) | yes | 9 | dish | R/BL/R/R/BL/R | 100 g amb | verified_with_warnings |
| FOOD_0038 | Taboula | yes | 6 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0039 | Fatoush | yes | 4 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0040 | Mahshi Waraq Enab bi Zait | yes | 7 | dish | R/ND/R/R/R/R | 100 g amb | verified |
| FOOD_0041 | Malfouf Mahchi | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0042 | Achar Bahraini (Mixed Pickles) | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0043 | Hommos | yes | 6 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0044 | Falafel | yes | 3 | dish | R/R/R/R/ND/R | 100 g amb | verified |
| FOOD_0045 | Foul Moudamas | yes | 4 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0046 | Egg with Tomato | yes | 9 | dish | R/R/R/ND/R/R | 100 g amb | verified_with_warnings |
| FOOD_0047 | Mothbal | yes | 7 | dish | R/ND/R/R/R/R | 100 g amb | verified |
| FOOD_0048 | Baba Ghanouj | yes | 5 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0049 | Sweet Corn | yes | 4 | dish | R/R/R/R/R/R | 100 g amb | needs_manual_review |
| FOOD_0050 | Mathai | yes | 2 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0051 | Fatira with Cheese | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0052 | Fatira with Zaatar | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0053 | Fatira with Chicken | yes | 6 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0054 | Fatira with Meat | yes | 6 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0055 | Cheese Samboosa | yes | 8 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0056 | Fatira with Spinach | yes | 10 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0057 | Chicken Shawarma | yes | 6 | dish | R/R/R/ND/ND/R | 100 g amb | verified_with_warnings |
| FOOD_0058 | Meat Shawarma | yes | 5 | dish | R/R/R/R/ND/R | 100 g amb | verified |
| FOOD_0059 | Cheese Sandwich | yes | 4 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0060 | Egg Sandwich | yes | 3 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0061 | Sausage Sandwich | yes | 4 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0062 | Chicken Sandwich | yes | 3 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0063 | Sandwich Beefburger with Cheese | yes | 6 | dish | R/ND/R/R/R/R | 100 g amb | verified |
| FOOD_0064 | Halwa Bahraini | yes | 6 | dish | R/R/R/R/ND/R | 100 g amb | verified |
| FOOD_0065 | Halwa Almalakia | yes | 5 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0066 | Rahash | yes | 2 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0067 | Rahash Chocolate | yes | 4 | dish | R/R/R/R/ND/R | 100 g amb | verified |
| FOOD_0068 | Nashab | yes | 1 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0069 | Guraiba | yes | 6 | dish | R/R/R/R/R/ND | 100 g amb | verified_with_warnings |
| FOOD_0070 | Samboosa Helwa | yes | 5 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0071 | Zalabiya | yes | 4 | dish | R/R/R/R/ND/R | 100 g amb | verified_with_warnings |
| FOOD_0072 | Gemat | yes | 7 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0073 | Balaleet | yes | 1 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0074 | Simsimia | yes | 5 | dish | R/R/R/R/R/R | 100 g amb | verified |
| FOOD_0075 | Shaar Banaat | yes | 3 | dish | R/R/R/R/BL/R | 100 g amb | verified |
| FOOD_0076 | Qours Okaili | yes | 5 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0077 | Baqlawa | yes | 3 | dish | R/R/R/R/R/ND | 100 g amb | verified_with_warnings |
| FOOD_0078 | Kounafa bil Jeben | yes | 6 | dish | R/R/X/R/R/ND | 100 g amb | needs_manual_review |
| FOOD_0079 | Kounafa Kashta | yes | 5 | dish | R/R/R/R/R/ND | 100 g amb | verified |
| FOOD_0080 | Konafa with Honey | yes | 4 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0081 | Maamoul Tamer | yes | 5 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0082 | Tamrea | yes | 4 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0083 | Rangina | yes | 4 | dish | R/R/R/R/R/R | 100 g amb | verified_with_warnings |
| FOOD_0084 | AL Kaleej Cheese and onion puff | no | 1 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0085 | AL Kaleej Pufak puff | no | 1 | product | R/R/R/R/BL/– | 100 g | needs_manual_review |
| FOOD_0086 | AL Kaleej Barbecue puff | no | 1 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0087 | AL Kaleej Chilli puff | no | 1 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0088 | AL Kaleej tomato puff | no | 1 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0089 | AL Kaleej Cramel popcorn | no | 3 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0090 | Cocktail Chips | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0091 | Cocktail Snacks | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0092 | Cocktail kari kari snack | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0093 | Cocktail twist snack | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0094 | Cocktail ring snack | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0095 | Cocktail ring snack | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0096 | Soft popcorn | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0097 | Milk compound chocolate (chocolate and co.) | no | 0 | product | R/R/R/R/ND/– | 100 g | needs_manual_review |
| FOOD_0098 | DARK compound chocolate (chocolate and co.) | no | 0 | product | R/R/R/R/ND/– | 100 g | needs_manual_review |
| FOOD_0099 | White compound chocolate (chocolate and co.) | no | 0 | product | R/R/R/R/ND/– | 100 g | needs_manual_review |
| FOOD_0100 | Hide and seek biscuits | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0101 | Cookie Dough Brownie (Gulf sea sweets) | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0102 | Banana muffin (Gulf sea sweets) | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0103 | Dark chocolate donut (Gulf sea sweets) | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0104 | Almond cookie (Gulf sea sweets) | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0105 | Milk chocolate doughnut (Gulf sea sweets) | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0106 | Nutricrunch cream crackers (Jupiter product) | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0107 | Parle G gold biscuits (Jupiter product) | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0108 | krack jack (Jupiter product) | no | 0 | product | R/R/R/R/R/– | 100 g | needs_manual_review |
| FOOD_0109 | Fish fillet (Sitra meat factory) | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0110 | Chicken kabab (Bahrain meat factory) | no | 0 | product | R/R/R/R/R/R | 100 g | verified_with_warnings |
| FOOD_0111 | Diet beef burger (Sitra meat factory) | no | 0 | product | R/R/R/R/R/R | 100 g | verified_with_warnings |
| FOOD_0112 | Kunafa prawns (Stra meat factory) | no | 1 | product | R/R/R/R/R/R | 100 g | verified_with_warnings |
| FOOD_0113 | Beef kofta (Sitra meat factory) | no | 0 | product | R/BL/R/R/BL/ND | 100 g | verified_with_warnings |
| FOOD_0114 | Beef salami (Raidan meat factory) | no | 0 | product | R/R/R/X/BL/R | 100 g | needs_manual_review |
| FOOD_0115 | Beef pepperoni (Raidan meat factory) | no | 0 | product | R/R/R/R/BL/R | 100 g | verified |
| FOOD_0116 | Beef kabab - Diet (Alsalwa meat factory) | no | 0 | product | R/R/R/R/BL/R | 100 g | verified |
| FOOD_0117 | Beef Burger Diet (Alsalwa meat factory) | no | 0 | product | R/R/R/R/BL/R | 100 g | verified |
| FOOD_0118 | Beef kebbah (Alsalwa meat factory) | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0119 | Beef kabaab (Alsalwa meat factory) | no | 0 | product | R/BL/R/R/BL/R | 100 g | verified_with_warnings |
| FOOD_0120 | Spicy fish fingers (shell fisheries company) | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0121 | Bahraini Beef Burger (Meat Town) | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0122 | Chicken Mosahab Spicy (Meat Town) | no | 0 | product | R/R/R/R/R/R | 100 g | verified_with_warnings |
| FOOD_0123 | Cocktail drink with added sugar (Areej factorys) | no | 0 | product | R/R/BL/BL/BL/R | 100 g | verified |
| FOOD_0124 | Cardamom & saffron flavored milk (Areej factorys) | no | 0 | product | R/R/R/R/BL/R | 100 g | verified |
| FOOD_0125 | Mrange drink (Areej factorys) | no | 0 | product | R/R/BL/BL/BL/R | 100 g | verified |
| FOOD_0126 | Lemon drink (Areej factorys) | no | 0 | product | R/R/BL/BL/BL/R | 100 g | verified |
| FOOD_0127 | Strawberry drink (Areej factorys) | no | 0 | product | R/R/BL/BL/BL/R | 100 g | verified |
| FOOD_0128 | Mango drink (Areej factorys) | no | 0 | product | R/R/BL/BL/BL/R | 100 g | verified |
| FOOD_0129 | Vimto drink (Areej factorys) | no | 0 | product | R/R/BL/BL/BL/R | 100 g | verified |
| FOOD_0130 | Spanish orange juice with peach flavor (Areej factorys) | no | 0 | product | R/R/R/BL/BL/R | 100 g | verified |
| FOOD_0131 | Alphonso mango juice with peach flavor (Areej factorys) | no | 0 | product | R/R/R/BL/BL/R | 100 g | verified |
| FOOD_0132 | Cola drink (Areej factorys) | no | 0 | product | R/R/BL/BL/BL/R | 100 g | verified |
| FOOD_0133 | Sun fresh cola (Bahrain juice filling factory) | no | 0 | product | R/R/R/BL/BL/R | 100 g | verified_with_warnings |
| FOOD_0134 | Sun fresh Kiwi-lemon (Bahrain juice filling factory) | no | 0 | product | R/R/BL/BL/BL/R | 100 g | verified |
| FOOD_0135 | Sun fresh mixed fruit (Bahrain juice filling factory) | no | 0 | product | R/R/BL/BL/BL/R | 100 g | verified_with_warnings |
| FOOD_0136 | Sun fresh berry mix (Bahrain juice filling factory) | no | 0 | product | R/R/BL/BL/BL/R | 100 g | verified |
| FOOD_0137 | Sun fresh cola (Bahrain juice filling factory) | no | 0 | product | R/R/BL/BL/BL/R | 100 g | verified_with_warnings |
| FOOD_0138 | Iced tea mango (Foulad trading) | no | 0 | product | R/R/R/R/R/R | 100 g | verified_with_warnings |
| FOOD_0139 | Iced tea Lemon (Foulad trading) | no | 0 | product | R/R/R/R/R/R | 100 g | verified_with_warnings |
| FOOD_0140 | Lactose free milk - Awal | no | 0 | product | R/R/R/R/BL/R | 100 g | verified |
| FOOD_0141 | Fabion mango soft serve ice cream - Awal | no | 0 | product | R/R/R/R/BL/R | 100 g | verified |
| FOOD_0142 | Fabion pistachio ice - Awal | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0143 | Light processed cheddar cheese - Kraft | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0144 | Labneh full cream - Taibah | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0145 | Yogurt full cream - Taibah | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0146 | Light processed cheddar spread - Kraft | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0147 | Awal raspberry syrup - Awal | no | 0 | product | R/R/R/BL/BL/R | 100 g | verified |
| FOOD_0148 | Awal caramel syrup - Awal | no | 0 | product | R/R/R/R/BL/R | 100 g | verified |
| FOOD_0149 | Awal chocolate syrup - Awal | no | 0 | product | R/R/R/R/R/R | 100 g | verified_with_warnings |
| FOOD_0150 | Awal chocolate syrup - Awal | no | 0 | product | ND/ND/ND/ND/ND/ND | 100 g | no_nutrient_data |
| FOOD_0151 | Awal strawberry syrup - Awal | no | 0 | product | R/R/R/BL/BL/R | 100 g | verified |
| FOOD_0152 | Fabion strawberry ice-cream - Awal | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0153 | Fabion vanilla ice cream - Awal | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0154 | Fabion mango ice-cream - Awal | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0155 | Fabion lotus ice-cream - Awal | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0156 | Fabion oreo ice cream - Awal | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0157 | Fabion protein ice-cream - Awal | no | 0 | product | X/R/R/R/R/R | 100 g | needs_manual_review |
| FOOD_0158 | Mimix vanilla cone semi-ice milk - Awal | no | 0 | product | R/R/R/X/BL/R | 100 g | needs_manual_review |
| FOOD_0159 | Large white bread - Alosra | no | 0 | product | R/R/R/R/R/R | 100 g | needs_manual_review |
| FOOD_0160 | Large white bloomer - Alosra | no | 0 | product | R/R/R/R/R/R | 100 g | needs_manual_review |
| FOOD_0161 | Wholemeal french stick - Alosra | no | 0 | product | R/R/R/R/R/R | 100 g | needs_manual_review |
| FOOD_0162 | Wholemeal french roll - Alosra | no | 0 | product | R/R/R/R/R/R | 100 g | needs_manual_review |
| FOOD_0163 | Small wholemeal bread - Alosra | no | 0 | product | R/R/R/R/R/R | 100 g | needs_manual_review |
| FOOD_0164 | large wholemeal bloomer - Alosra | no | 0 | product | R/R/R/R/R/R | 100 g | needs_manual_review |
| FOOD_0165 | Sourdough bread - Alosra | no | 0 | product | R/R/R/R/R/R | 100 g | needs_manual_review |
| FOOD_0166 | Large wholemeal bread - Alosra | no | 0 | product | R/R/R/R/R/R | 100 g | needs_manual_review |
| FOOD_0167 | Plain burger bun - Bread town | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0168 | Flour-No1-maida - Lulu | no | 0 | product | R/R/R/R/R/BL | 100 g | verified |
| FOOD_0169 | Flour-No2-maida - Lulu | no | 0 | product | R/R/R/R/R/BL | 100 g | verified |
| FOOD_0170 | Marqadoosh water - Quba | no | 0 | product | BL/BL/BL/BL/BL/R | 100 g | verified |
| FOOD_0171 | Rose water - Quba | no | 0 | product | BL/BL/BL/BL/BL/R | 100 g | verified |
| FOOD_0172 | Palm water - Quba | no | 0 | product | BL/BL/BL/BL/BL/R | 100 g | verified |
| FOOD_0173 | Zamoteh water - Aljesr | no | 0 | product | BL/BL/BL/BL/BL/BL | 100 g | verified |
| FOOD_0174 | Marqadoosh water - Aljesr | no | 0 | product | BL/BL/BL/BL/BL/BL | 100 g | verified |
| FOOD_0175 | Concentrated Special Palm water - Aljesr | no | 0 | product | BL/BL/BL/BL/BL/BL | 100 g | verified |
| FOOD_0176 | Tabikha water - Aljesr | no | 0 | product | BL/BL/BL/BL/BL/BL | 100 g | verified |
| FOOD_0177 | Liban Water - Aljesr | no | 0 | product | BL/BL/BL/BL/BL/BL | 100 g | verified |
| FOOD_0178 | Rose water - Aljesr | no | 0 | product | BL/BL/BL/BL/BL/BL | 100 g | verified |
| FOOD_0179 | Olive water - Aljesr | no | 0 | product | BL/BL/BL/BL/BL/BL | 100 g | verified |
| FOOD_0180 | Alhindiba water - Aljesr | no | 1 | product | BL/BL/BL/BL/BL/BL | 100 g | verified_with_warnings |
| FOOD_0181 | Mint water - Aljesr | no | 0 | product | BL/BL/BL/BL/BL/BL | 100 g | verified |
| FOOD_0182 | Fawtun water - Aljesr | no | 0 | product | BL/BL/BL/BL/BL/BL | 100 g | verified |
| FOOD_0183 | Heinz Rusks original | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0184 | Heinz Rusks orange | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0185 | Heinz Rusks date | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0186 | Cereal Rice (nestle) | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0187 | Cereal apple mango carrot (nestle) | no | 0 | product | R/R/R/BL/R/R | 100 g | verified |
| FOOD_0188 | Cerelac wheat & fruits (nestle) | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0189 | Cerelac wheat & date (nestle) | no | 0 | product | R/R/R/R/R/R | 100 g | verified |
| FOOD_0190 | Cerelac banana, apple, pear & peach | no | 0 | product | R/R/R/R/R/BL | 100 g | verified |
| FOOD_0191 | Cerelac apple & apricot | no | 0 | product | R/R/R/R/R/BL | 100 g | verified |
| FOOD_0192 | Cerelac apple banana strawberry | no | 0 | product | R/R/R/R/R/BL | 100 g | verified |
| FOOD_0193 | Cerelac wheat (nestle) | no | 0 | product | R/R/R/R/R/X | 100 g | needs_manual_review |
| FOOD_0194 | Cerealac banana, apple & oats | no | 2 | product | R/R/R/R/R/BL | 100 g | verified_with_warnings |
| FOOD_0195 | Cerealac banana, apple, pear & orange | no | 2 | product | R/R/R/BL/R/BL | 100 g | needs_manual_review |
| FOOD_0196 | Cerelac pear raspberry cereal | no | 0 | product | R/R/R/BL/R/BL | 100 g | needs_manual_review |
