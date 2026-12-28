# GMP Phase 3 Preparation — Approved Food Catalogue & Meal Templates

**Date:** 27 December 2026 · **Type:** inspection and planning only (no file was modified) · **Single-doctor system**
**Basis:** the actual files were inspected:
- the candidate (`Documents\DMS_shared_baseline_candidate`);
- the ML engine `dms_ml.meal_plan` 1.3.0 (`Downloads\diabetes_ml_dataset\diabetes_ml_dataset`, read-only);
- the GMP Backend (read-only);
- the Food Registry project (read-only);
- the official USDA FoodData Central site (licence).

The earlier reports were used only as pointers.

## Bottom line

1. **Most of the catalogue and template foundation already exists** in the ML engine and is well guarded:
   - source records kept separate from human reviews;
   - a review lifecycle, approved-only publishing, and an independent consistency checker;
   - allergy and dietary fail-closed filters;
   - portion scaling;
   - template ↔ slot meal-type checks;
   - 7/14/30/90-day generation.

   What is missing is mostly **approved content**, not code: there are no reviewed foods, no reviewed templates, no approved policy, and no named reviewer.
2. **Licensing:**
   - **USDA FoodData Central is verified CC0 1.0 (public domain)** on the official site, and is suitable as the primary source.
   - **Bahrain Food Composition Tables: no licence, and "rights reserved"** on the Ministry site. They cannot be used without written permission, and the file also contains values from other countries' tables.
3. **Meal categories:**
   - Current model: four meal types (breakfast, lunch, dinner, snack); a template can carry several; the slots come from the doctor's approved targets.
   - **Missing:** the three distinct snack categories (morning, afternoon, evening), recorded reasons for category assignments, and any meal structure other than "breakfast, lunch and dinner exactly once + 0–4 snacks".
4. **Location blocker:** the catalogue, templates and engine live in the **ML repository** and the **GMP Backend**. Both are active repositories outside the authorized candidate, so Phase 3 implementation needs a decision on where the work happens (section 12).

---

## 1. Current repository state

| Item | State (verified) |
|---|---|
| Candidate | `DMS_shared_baseline_candidate`, branch `candidate/gmp-shared-baseline` @ `b1d2ee2`, 127 status entries, 0 commits |
| Candidate contents | DMS System Backend + patient Flutter app + doctor dashboard. It does **not** contain the ML engine or the GMP Backend. |
| Phase 2 | Present: `review.html`, `js/data/clinical-review.js`, `js/ui/clinical-review-ui.js`, `js/pages/review.js`, tests, README section (final report 27 Dec) |
| B1 fix | Present, manifest SHA-256 `fdaf3ecf…` |
| Bahrain file in candidate | Excluded (`backend/data/` has no `bahrain_food_database.json`); the copy is in scratch |
| ML engine (`dms_ml.meal_plan`, 1.3.0) | 24 modules, about 4,440 lines. Catalogue: `catalogue.py`, `catalogue_source.py`, `catalogue_review.py`, `catalogue_recipes.py`, `catalogue_publish.py`, `catalogue_check.py`, `catalogue_build.py`. Templates: `templates.py`. Engine: `builder.py`, `portions.py`, `restrictions.py`, `validator.py` (V01–V22), `generator.py`, `policy.py`, `assessment.py`. |
| GMP Backend | `production_engine_config()` always passes `policy=None`, `registry=None`, and a catalogue only if it is listed as production-approved (none), so every real request is refused |

## 2. Existing food catalogue implementation

| Requirement | What exists | Gap |
|---|---|---|
| Canonical IDs | `food_ref = "<source>:<source_record_id>"` (`usda_fdc:171477`, `bahrain_fct:FOOD_0038`). Sources are never merged or compared. | — |
| Aliases / alternative names | `FoodReview` holds display names and **aliases with their sources**; BFCT source records keep their aliases and printed names | Aliases are **not** carried into the engine's `FoodSnapshot` (only `name_en`, `name_ar`); USDA records have none |
| Nutritional values | `FoodNutrient` with explicit **states**: `reported / not_defined / trace / below_limit / excluded / not_reported`. A state never becomes a number. BFCT layer: all 38 nutrients. USDA subset: 5 engine nutrients + sugars and sodium. | The engine targets only 5 nutrients (energy, carbohydrate, protein, fat, fibre) |
| Serving units | Basis per `g` / `ml` only, with no conversion. `FoodReview` holds **serving definitions**. USDA household measures are kept as measures, not servings. | No reviewed serving definitions yet |
| Ingredient-level data | Generic foods; `catalogue_recipes.py` supports `calculated_from_ingredients`, `analysed_dish`, `single_food` and `food_combination`, with unlinked ingredients blocking publication | No cooking-yield or retention factor (none approved), so raw and cooked records must be chosen explicitly |
| Source attribution | `CatalogueSource` (source, version, SHA-256); USDA subset source file with URL, zip SHA-256, release and citation | — |
| Data quality / validation | `catalogue_check.py` C1–C10 (independent); `food_review_problems()` blocks review and approval while anything is unresolved; source records immutable and round-trip tested | — |
| Verified vs estimated | USDA derivation codes surface as `quality_flags` (e.g. `USDA_ASSUMED_ZERO`, `USDA_DERIVATION_NOT_STATED`); BFCT keeps its data status and verification fields; the nutrition review must accept every medium/high flag | No single, engine-level **analysed / calculated / imputed / assumed-zero / estimated** label per value; flags are free text |
| Approval | `FoodReview` lifecycle `imported → … → reviewed → approved`; `PRODUCTION_CATALOGUES = {}`, `PRODUCTION_USDA_SUBSET = None`, `CATALOGUE_REVIEWERS` **empty** | No reviewer named, so nothing can be approved |

**Existing data:**
- **USDA subset `gmp_basic_ingredients_v1`:** 25 SR Legacy foods, built from the pinned zip `Documents\GMP_sources\usda_fdc_sr_legacy_2018-04` (SHA-256 `b8081729…`), 100 household portions. Labelled **"ENGINEERING DEMO ONLY"**: allergen review "unreviewed" for all 25, and dietary attributes "unknown" for all.
- **Demo catalogue (`data/gmp_demo`):** 25 foods, `data_use = synthetic_test`.

## 3. Existing meal-template implementation

| Requirement | What exists | Gap |
|---|---|---|
| Ingredients and quantities | `TemplateComponent` (food_ref, reference_amount, unit, scalable); 1–12 components | — |
| Portion calculation | `portions.py`: one scale on the policy grid; amounts rounded half-even; candidates that miss targets are dropped, never stretched | Grid values come from the (unapproved) policy |
| Nutritional totals | Always **derived from the catalogue** (`template_totals`), never stored, using exact fraction arithmetic; validator V07–V11 recompute | — |
| Meal categories | `meal_types: tuple[MealType]`, with `MealType = breakfast / lunch / dinner / snack`; multiple allowed; builder and validator (V14) require `slot.meal_type ∈ template.meal_types` | See section 6: only 4 categories |
| Allergy / restriction validation | `restrictions.py` hard filters before ranking (unreviewed allergen data → excluded when the patient has allergies; unknown dietary attribute → excluded); validator V13 | Needs reviewed food data to ever pass |
| Approved targets | Slot and daily targets from the doctor's approved target set; validator V10/V11 | — |
| Reuse in 7/14/30/90 days | Builder with variety rules, avoid-yesterday, within-day variety, preservation; tested for all durations | — |
| Source attribution / review | `source` text, `ReviewRecord`, `approval: approved / pending / test_only`; `PRODUCTION_TEMPLATE_REGISTRIES` **empty** | No reviewed template exists |

**Existing templates:**
- **41 templates in the demo:** all `test_only` and `synthetic_test`, written by the engineering team from USDA household measures, and not reviewed. Categories: 9 breakfast, 9 lunch, 12 dinner, 11 snack, **each with exactly one category**.
- **Names:** Arabic names are withheld (unreviewed).

## 4. Data-source and licensing assessment

| Source | Publisher | Licence (verified where) | Suitability |
|---|---|---|---|
| **USDA FoodData Central**: SR Legacy (final release April 2018) and Foundation Foods (releases to Oct 2026) | USDA Agricultural Research Service | **"USDA FoodData Central data are in the public domain and they are not copyrighted. They are published under CC0 1.0 Universal (CC0 1.0)"**; "No permission is needed for their use, but we request that users list FoodData Central as the source" (fdc.nal.usda.gov/api-guide, Licensing section, checked 27 Dec 2026). The FAQ lists commercial software as an intended use. | **Recommended primary source.** Generic foods, analytical and derivation metadata, portions. **No allergen data** and **no dietary attributes**: both must be reviewed by a person. Regional dishes are weak (mostly US foods). Foundation Foods is current but smaller; SR Legacy is broad but frozen in 2018. Branded Foods is a separate public–private dataset whose terms were not checked: excluded. |
| **Bahrain Food Composition Tables (BFCT), First Edition 2025** (the title text also mentions 2023) | Ministry of Health, Kingdom of Bahrain (Nutrition Section) | **Not verified.** The Food Registry `docs/SOURCES.md` (R0, 14 Dec) found no licence; the Ministry site states its materials are protected, rights reserved. This phase's fetch: moh.gov.bh 403; the FAO INFOODS page 404. | **Not usable** beyond the internal project **without written Ministry permission.** Additional issues: the project file is a structured copy, not an official dataset; some values come from Kuwait, Oman, Lebanon, Jordan and UAE tables (separate licences); dish basis is ambiguous. Strong cultural relevance if permission is obtained. |
| Other regional tables (Kuwait, Oman, Lebanon, Jordan, UAE) | Various | Unknown | Not assessed; would each need a licence check |
| System Backend live USDA API client (`app/services/nutrition/usda.py`, `USDA_FDC_API_KEY`) | — | CC0 data | **Not for generation** (live results are not reproducible or pinned); meal analysis only |

**Recommendation (for approval):** USDA FDC as the Phase 3 source, with Foundation Foods first and SR Legacy for gaps, pinned by checksum and attributed as USDA requests. Request written Bahrain permission in parallel, and add BFCT only after it arrives.

## 5. Nutritional data quality assessment

- **Strengths:**
  - values are kept exactly as published, with states and no fill-in;
  - nothing is converted;
  - the USDA derivation code is kept (e.g. 3 fibre and 2 carbohydrate values in the demo subset are "assumed zero"; 12–13 values have "derivation not stated");
  - exact fraction arithmetic in totals;
  - an independent recomputation (validator, checker).
- **Weaknesses for patient use:**
  1. no allergen data in USDA, so every food is currently excluded for patients with allergies (fail-closed, correct);
  2. dietary attributes unknown, so vegetarian, vegan, gluten-free and lactose-free patients are refused;
  3. estimated values (imputed, calculated, assumed zero) are flagged but not uniformly labelled, and the engine may use them for targeted nutrients;
  4. no approved serving sizes;
  5. raw versus cooked choice without approved yield factors;
  6. names: Arabic names not reviewed, and no aliases in the engine.

## 6. Missing functionality (including the meal-category requirement)

**Meal categories (additional requirement): what exists vs. what is missing**

| # | Requirement | Current support | Missing |
|---|---|---|---|
| 1 | Each template has ≥ 1 category | ✅ `meal_types` has min length 1 | — |
| 2 | A meal can belong to several categories | ✅ tuple of meal types (no demo template uses it yet) | — |
| 3 | GMP selects by the slot's category | ✅ builder filters `slot.meal_type ∈ template.meal_types`; validator V14 rejects otherwise | — |
| 4 | Categories not random / not name-based | ⚠️ categories are entered by the template author; no rule infers them | **No recorded reason or reviewer per category**; demo categories were assigned by engineers, unreviewed |
| 5 | Template has ingredients, quantities, servings, nutrition, source | ✅ components and amounts, derived nutrients, `source`; ⚠️ "serving" = reference amount | Explicit serving definition on the template (exists for recipe definitions, not carried to `MealTemplate`) |
| 6 | Different daily structures; not always six meals | ✅ snacks 0–4 per patient; slots derived from the doctor's approved targets (`assessment.slot_configuration_for`) | **Breakfast, lunch and dinner are always required exactly once** (`SlotConfiguration`), so 2-meal or other structures are impossible |
| 7 | Number and timing follow the approved plan | ✅ number: the target set's `per_slot` decides the slots; ⚠️ timing: only an order (breakfast 1, snack_1 2, lunch 3, snack_2 4, dinner 5, snack_3 6, snack_4 7) | No clock times; snack timing is implicit in the slot number |
| 8 | Validate each meal vs allergies, restrictions, targets | ✅ `restrictions.py` + V10/V11/V13 | Reviewed food data (section 5) |
| 9 | Preserve the category across 7/14/30/90 days | ✅ slots are fixed per plan; V03 checks slot ids and meal types every day | — |
| — | **Six categories** (Breakfast, Morning Snack, Lunch, Afternoon Snack, Dinner, Evening Snack) | ❌ only `breakfast / lunch / dinner / snack`; every snack template fits every snack slot | A category vocabulary with three snack categories; a slot → category mapping; templates tagged per snack category; migration of existing data (no automatic tagging) |

**Other missing functionality:**
- **Catalogue:**
  - a USDA source layer with all nutrients and derivation codes (equivalent to `catalogue_source.py` for BFCT);
  - USDA `FoodReview`s;
  - a uniform value-basis label (analysed vs estimated) carried to the engine and the UI;
  - aliases in `FoodSnapshot` (or a lookup) for search and display.
- **Templates:**
  - a reviewed template set (dietitian or doctor authored), culturally appropriate;
  - per-category reasons;
  - template serving definition;
  - reviewed Arabic names.
- **Policy:**
  - an approved `GenerationPolicy` (portion grid, variety, eligible diabetes types, condition and medication rules);
  - `PRODUCTION_POLICIES` registration.
- **Wiring:**
  - production pinning of catalogue, registry and policy;
  - GMP Backend `production_engine_config()` reading them (GMP Backend change);
  - System Backend meal analysis must produce `usda_fdc:` references that match the catalogue so preservation can use confirmed meals.
- **UI (later):** category labels in the patient app and dashboard (e.g. "Snack 1" → "Morning snack") once the vocabulary is decided.

## 7. Clinical decisions requiring approval (single doctor)

| # | Decision | Why it matters |
|---|---|---|
| C1 | **Who reviews foods and templates.** Is the single doctor the catalogue and template reviewer, or is a dietitian involved? Register the reviewer id(s) (`CATALOGUE_REVIEWERS`, template `reviewed_by`). | Nothing can be approved until a reviewer exists |
| C2 | **Allergen review method** for USDA foods (evidence used; the R1 scale contains / may_contain / does_not_contain for 14 groups) | Without it, patients with any allergy always get a refusal |
| C3 | **Dietary attribute review** (vegetarian, vegan, gluten-free, lactose-free) per food | Same, for restrictions |
| C4 | **Generation policy values:** portion scale range and step, variety window and limits, eligible diabetes types, condition rules, medication rule | `PRODUCTION_POLICIES` is empty, so production is refused |
| C5 | **Snack categories:** are morning, afternoon and evening snacks clinically different (e.g. different suitable foods)? How do slots map (proposed: snack_1 = morning, snack_2 = afternoon, snack_3 and snack_4 = evening)? | Defines the category model and template tagging |
| C6 | **Daily structure:** must breakfast, lunch and dinner always be present? Are 2-main-meal days (or Ramadan / fasting patterns) required? | Currently impossible; changing it is a contract change |
| C7 | **Use of estimated values:** may imputed, calculated or assumed-zero values be used for **targeted** nutrients (energy, carbohydrate), or only analysed ones? | Directly affects carbohydrate accuracy for diabetes |
| C8 | **Serving sizes** per food and per template (who defines them; household measures acceptable?) | Portion scaling starts from the serving |
| C9 | **Template set:** which meals, cuisine, and categories (with reasons); who authors them | Content of Phase 3 |
| C10 | **Additional nutrients:** target sugars, sodium or saturated fat, or display them only? | Engine targets 5 nutrients today |
| C11 | **Raw vs cooked records** and yield factors (none approved) | Correct nutrient amounts for cooked dishes |

No clinical threshold, value or approval is proposed here; all of these are decisions for the doctor or team.

## 8. Technical dependencies

| # | Dependency | Detail |
|---|---|---|
| T1 | **Work location** | Catalogue, templates and engine are in the ML repo; production wiring is in the GMP Backend. Both are active and outside the candidate. Options: (a) isolated candidate copies of both repos (as done for DMS), or (b) authorization to work in them. **Recommended: (a).** |
| T2 | Contract change for categories | `MealType` / template schema 1.0.0 → 1.1.0. Effects: content hashes and golden files; `SlotSpec` gains a category; `assessment.slot_configuration_for` mapping; validator V03/V14; System Backend target slot ids (`snack_1..4`) can stay; Flutter and dashboard labels |
| T3 | USDA data acquisition | SR Legacy zip already pinned locally; **Foundation Foods needs a new download** (needs approval; checksum-pin; attribution) |
| T4 | Reviewer identity | Reviewer ids for `CATALOGUE_REVIEWERS` and templates; how reviews are recorded (files reviewed in Git, or a future UI) |
| T5 | Production registration | `PRODUCTION_CATALOGUES`, `PRODUCTION_TEMPLATE_REGISTRIES`, `PRODUCTION_POLICIES`, then the GMP Backend `production_engine_config()` |
| T6 | Meal analysis alignment | System Backend confirmed meals must reference the same `usda_fdc:` ids for preservation |
| T7 | Isolated Flutter SDK in `Temp` | Loses files (seen twice); move it before UI work |

## 9. Proposed implementation stages (smallest safe sequence)

| Stage | Content | Output | Needs |
|---|---|---|---|
| **S0** | Decisions and authorizations (sections 7, 8, 12); no code | Signed-off decisions | Doctor / team |
| **S1** | **Source pinning:** USDA FDC Foundation (+ SR Legacy) with checksums, provenance and citation file | Pinned source manifests | L1, T3 |
| **S2** | **USDA source layer:** all nutrients and derivation codes, plus a uniform **value-basis label** (analysed / calculated / imputed / assumed_zero / not_stated). Immutable records, round-trip tests. | `catalogue_source_usda` (new module); no engine change | T1 |
| **S3** | **Food review tooling for USDA:** review worksheet; aliases and servings in `FoodReview`; allergen and dietary review fields (existing lifecycle); publishing via the existing builder and checker. Aliases and value basis exposed read-only. | Reviews are files reviewed by the named reviewer | C1–C3, C7, C8 |
| **S4** | **Meal categories:** a 6-value category vocabulary; slot → category mapping from the approved targets; template `categories` (multi) with a **reason per category**; validator checks; backward-compatible reading of 1.0.0 (legacy `snack` is **not** auto-tagged); daily-structure rule per C6 | Contract 1.1.0, tests | C5, C6, T2 |
| **S5** | **Template definitions:** authoring format and worksheet; publishing through the existing approved-only builder; serving per template; Arabic names only when reviewed | Reviewed registry (empty until approvals) | C9 |
| **S6** | **End-to-end test mode:** generate 7/14/30/90 days with the new catalogue and templates under a synthetic policy; evaluation report; refusal paths | Evidence | S2–S5 |
| **S7** | **Production pinning:** only after approvals. Register catalogue, registry and policy; GMP Backend wiring; GMP↔DMS harness rerun | First real-patient-capable configuration | C4, T5, GMP Backend authorization |

Each stage is independently testable. Nothing reaches patients before S7, and S7 requires explicit approvals.

## 10. Test strategy (defined before implementation)

| Stage | Tests (written first) |
|---|---|
| S1 | Checksum pinning refuses a changed file; manifest has URL, release, licence (CC0) and citation; nothing downloaded at test time |
| S2 | Every USDA record round-trips losslessly; every nutrient state preserved (no number for a missing value); derivation code → value-basis mapping is total and explicit (unknown codes refused); engine nutrients equal the raw values (independent recompute); no unit conversion |
| S3 | Review lifecycle cannot skip steps; approval refused while any problem remains; allergen review needs all 14 codes; unreviewed → fail-closed; aliases carry their source; servings in the food's basis unit; checker C1–C10 passes on a reviewed fixture and fails on each single defect (mutation tests) |
| S4 | A template is selectable only for its categories; multi-category template appears in each category; a morning-snack-only template is never placed in an evening slot; slot mapping follows the approved targets (2–7 slots, 0–4 snacks); legacy `snack` templates are not auto-tagged (explicit refusal or migration list); category preserved on every day of 7/14/30/90-day plans (V03/V14); a category without a reason is refused |
| S5 | Template totals recomputed from the catalogue; serving definition required; unknown food reference refused; unreviewed template never in a production registry; medication text screen |
| S6 | Plans for all durations with synthetic patients covering allergies, restrictions, snack counts and targets; refusals (no candidate, unreviewed data, estimated values when disallowed by C7); determinism (same input → same plan); golden hashes updated only through an explicit step |
| S7 | Production configuration loads only pinned, approved items; production refuses synthetic data; GMP↔DMS harness 15/15; GMP Backend and System Backend suites green |

Regression at every stage: ML suite (about 2,738 tests), GMP Backend suite, candidate System Backend suite, Flutter and dashboard where touched.

## 11. Risks and safeguards

| Risk | Safeguard |
|---|---|
| Using a source without a licence | Only USDA (CC0, verified) until written Bahrain permission; licence recorded in the pinned manifest |
| Estimated values treated as measured | Value-basis label per value; decision C7 enforced by a filter and the validator |
| Allergen false negatives | Fail-closed (unknown = excluded); R1 scale; reviewer named; checker C4 |
| Categories assigned by name or guesswork | Category reason and reviewer required; no inference; tests |
| Silent substitution | Existing rule: substitutions only from approved rules, recorded in the plan (V21) |
| Contract change breaking stored plans | Versioned schema 1.1.0 with 1.0.0 still readable; golden-hash updates are explicit |
| Scope creep into ML | Deterministic engine only; ML forecasting never overrides safety filters |
| Multi-doctor creep | One reviewer role for the single doctor (or a named dietitian, if decided); no assignment workflows |
| Work in active repositories | Isolated candidates (T1); backups before each stage; no commits |
| Cultural mismatch of US foods | Template authoring with local meals from USDA generic ingredients; BFCT added when licensed |

## 12. Exact prerequisites before Phase 3 implementation can begin

1. **Authorization of the work location (T1):** create isolated candidate copies of the ML repository and the GMP Backend (recommended), or authorize changes in them.
2. **Source decision (L1):** approve USDA FDC as the Phase 3 source (Foundation Foods and/or SR Legacy), and **approve downloading Foundation Foods** (checksum-pinned).
3. **Bahrain (L2):** either request written permission from the Bahrain Ministry of Health, or confirm that BFCT stays excluded.
4. **Reviewer (C1):** name the reviewer(s) of foods and templates (the single doctor and/or a dietitian) and their ids.
5. **Category model (C5, C6):** approve the six-category vocabulary, the snack-slot mapping, and whether breakfast, lunch and dinner remain mandatory.
6. **Estimated-value rule (C7)** and **serving-size ownership (C8).**
7. **Template content owner (C9):** who authors the initial template set, and in which cuisine.
8. **Policy values (C4):** can be decided later, but are required before S7 (production).
9. **Backups:** a fresh verified backup of each repository touched, before any change.
10. **Your explicit authorization** to start implementation (stage S1).

**Phase 3 implementation has not started.** This report changes nothing in any repository.
