# GMP Phase 9: Production Readiness and Clinical Rules Gap Analysis

**Audit only.** No source code, configuration, documentation, tests or data were changed. The figures below come
from reading the code and from read-only, in-memory runs (the Bahrain catalogue statistics). Anything that could not
be checked is marked **UNVERIFIED**.

- **Audit date:** 2026-12-19
- **ML engine version:** 1.2.0
- **Plan content schema:** 1.1.0

## 0. Repository state at audit time

| Repository | Root | Branch / HEAD | Working tree | Remote |
|---|---|---|---|---|
| ML library | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `ml-improvements` / 59020ae | 85 changed paths (1 modified tracked, 84 untracked). The whole of `dms_ml/meal_plan/` is untracked. | **none configured** |
| GMP Backend | `Documents\patient_interface` (backend in `backend/`) | `gmp-stage1-contracts` / c5a1ca9 | 58 changed (14 modified, 36 untracked) | **none configured** |
| System Backend and patient app | `Documents\DMS_System_Backend` | `main` / efd1e25 | 63 changed (14 modified, 49 untracked) | `origin` = GitHub `RandRabba/Graduation-Project-` |

- **None of the GMP meal-plan work is committed.** It exists only in these working trees and in the backups.
  GitHub cannot contain it.
- **The newest backups predate Phase 8.** They are `ml_workspace_2026-12-18_pre_phase8.zip` and
  `patient_interface_2026-12-18_pre_phase8.zip` (both verified when they were created). The Phase 8 changes
  (engine 1.2.0, `evaluation.py`, the evaluation tests and the script) exist **only** in the working tree.

## 1. Executive summary

GMP's meal-plan engine is **engineering-complete for its current scope** and **fails safely**. Specifically:

- It assesses the patient and builds 7/14/30/90-day plans from approved targets only.
- It preserves the patient's own meals using the agreed order: keep, one portion change, one substitution, new.
- An independent validator (22 checks, its own exact arithmetic) must pass before a plan can exist or be stored.
- Every production path is blocked by design.

GMP is **not production-ready**, and the blockers are mostly **clinical and data** ones, not engineering ones:

- **No clinical approvals exist.** The production approval registries for the generation policy, the meal
  templates, the food catalogue and target methods are all empty.
- **The real data path cannot supply what the engine needs.** In production, the System Backend sends allergies,
  dietary restrictions, sex, height, weight and nutrition targets as `not_collected` for every patient. Every real
  request is therefore refused at the assessment stage, even before the missing approvals are considered.
- **The real food data is not sufficient.** Of the 196 Bahrain records, only 32 are usable, unambiguous and report
  all five nutrients, and most of those are infant cereals, ice creams, flour and syrups. The 83 traditional dishes
  have an ambiguous printed basis. No record has reviewed allergen data or known dietary attributes, and there are no
  serving sizes.

Engineering work remains, but it is smaller:

- a loading path for an approved policy and template registry in the GMP Backend;
- re-verification of stored plans when they are read;
- reviewer attribution on substitution rules;
- an independent eligibility re-check in the validator;
- independent "golden" test cases;
- a performance benchmark on a realistic catalogue.

No learned model, HMM or time-series model is justified by any current requirement or data. Section 7 explains why.

## 2. Verified existing capabilities

All paths below are relative to the ML repo unless they start with `backend/` (GMP Backend) or `System Backend`.

| Capability | Where (file / function) | Verified behaviour |
|---|---|---|
| Patient assessment | `dms_ml/meal_plan/assessment.py`: `assess_patient`, `assess_plan_request`, `_without_policy`, `target_contradictions` | Each field is classified as required, optional, not used or undetermined, and as available, missing, invalid, contradictory or not approved. Requirements come only from the TargetSet. With no policy (production), policy-dependent fields are `undetermined` and `policy_not_approved` blocks. |
| Eligibility rules | `eligibility.py`: `check_eligibility` | Allergies, diabetes type, policy-required fields, conditions, medications and restrictions are read from explicit statuses. Unknown is never treated as "none". |
| Target checks | `targets.py`: `check_targets`, `compute_targets` | Presence, patient, data use, approval, effective dates and slot coverage are checked. Path B (`APPROVED_METHODS`) is empty, so it refuses. |
| Explicit nutrient states | `contracts.py`: `FoodNutrient`, `NutrientInterval`; `arithmetic.py`: `item_nutrients`, `total` | `reported` is exact. `below_limit` is the interval [0, limit rounded up]. `trace`, `not_defined`, `excluded` and `not_reported` are [0, unknown] and never 0. A targeted total must be exact. |
| No unit conversion | `catalogue.py` docstring; `preservation.preserve_meal`; `templates.template_problems`; validator V06 | A g/ml mismatch makes the meal or template unusable. Nothing is converted. |
| Hard food filters | `restrictions.py`: `FoodFilter._reason` | Unusable foods, ambiguous basis (unless the policy allows it), unreported targeted nutrients, unconfirmed allergies, unreviewed allergen data for allergic patients, contained allergens and restrictions not confirmed compatible are all filtered out. |
| Meal preservation | `preservation.py`: `preserve_meal`, `preservation_options` | Kept unchanged, else one portion adjustment (smallest relative change), else one approved substitution, else not preservable. Estimated portions need policy permission. Each change records `fixes` and its nutrient effect. |
| Portion variants | `portions.py`: `fit_template_variants`, `grid`, `scaled_amount` | Policy grid only; distinct portions; never stretched past the grid. |
| Ranking | `builder.py`: `_rank` | Origin first, then patient-meal change size, familiarity, recent use, new-meal portion distance, rotation hash, key. No numeric weights. |
| Feasibility pre-check | `builder.py`: `build_days` (proof in the module docstring) | A proven necessary condition. It is tested against exhaustive enumeration (`tests/test_meal_plan_evaluation.py`). |
| Multi-day search | `builder.py`: `build_days`, `place`, `day_solutions` | Exhaustive depth-first search per day with bound pruning, cross-day backtracking and a no-good cache. Step-limit exhaustion gives `search_limit_reached`. |
| Determinism | `contracts.derive_seed`; `generator.generate_meal_plan` | The seed comes from the request id and the snapshot hash. Phase 8 runs reproduced identical content. |
| Independent validator | `validator.py`: `validate_plan`, `verify_meal_plan` (V01–V22) | Uses its own `Fraction` arithmetic and does not import the generator, builder or arithmetic modules (`tests/test_meal_plan_architecture.py`). V21 includes the reason and minimal-change checks. |
| Plan cannot exist unvalidated | `contracts.MealPlan._validated` | A `MealPlan` requires a passed report bound to the content hash. |
| Backend gate | `backend/app/gmp/meal_plans/orchestrator.py`: `_generate` | Order: snapshot, assessment, approval checks, generation, `verify_meal_plan` re-run, then atomic activation (`_commit`). A refusal is never stored as a plan. |
| Production lock | `policy.PRODUCTION_POLICIES`, `templates.PRODUCTION_TEMPLATE_REGISTRIES`, `catalogue.PRODUCTION_CATALOGUES`, `targets.APPROVED_METHODS`, `glucose.APPROVED_ADJUSTMENT_RULES` (all `{}`); `catalogue.PRODUCTION_USDA_SUBSET = None`; `backend/.../orchestrator.production_engine_config` (policy and registry are `None`) | Empty-registry declarations are guarded by `tests/test_meal_plan_architecture.py`. |
| Synthetic/production separation | `DataUse` checks in `generator.generate_meal_plan`, `FoodCatalogue._v`, `MealTemplate._v`, `SubstitutionRule._v`, `TargetSet._consistent`, `MealPlanDraft._structure`, validator V04/V14/V15/V17 | Mixed data uses are refused. Production catalogues and plans reject synthetic foods. |
| Glucose interface | `glucose.py`; `backend/.../lifecycle.py` | GMP never classifies readings. One regeneration per critical episode, then a hold until doctor clearance (backend). |
| Evaluation tooling | `dms_ml/meal_plan/evaluation.py`; `scripts/evaluate_meal_plans.py`; `tests/meal_plan_eval_profiles.py` | Hard checks are kept separate from soft indicators. Before/after comparison against an older engine copy is possible. |

## 3. Gap analysis

Priorities:
- **P0** blocks production;
- **P1** is needed before or alongside production;
- **P2** is an improvement or a decision.

| # | Area | Current state | Missing requirement | Evidence | Priority |
|---|---|---|---|---|---|
| 1 | Nutrition targets (source) | The contract supports clinician-entered, approved targets (path A) | A clinician entry and approval workflow in the System Backend; today it always sends `not_collected` | System Backend `app/services/gmp_patient_data.py` (header line 15; `nutrition_targets=TargetsField(status="not_collected")`) | P0 |
| 2 | Target calculation method (path B) | Interface only; `APPROVED_METHODS = {}` | Either an approved method (energy equation, activity factor, macronutrient split, meal distribution) or a documented decision to use path A only | `targets.py` | P1 (clinical) |
| 3 | Generation policy | `PRODUCTION_POLICIES = {}`; the backend passes `policy=None` | Approved portion limits, variety rule, preservation settings (including whether estimated portions are accepted), eligible diabetes types, required fields, condition and medication rules, search limits | `policy.py`; `backend/.../orchestrator.production_engine_config` | P0 |
| 4 | Loading an approved policy and registry | Only the catalogue has a pinned-file loader (`DMS_GMP_CATALOGUE_PATH`/`_SHA256`); policy and registry are hard-coded to `None` | A pinned-file, SHA-verified loader for the policy and the template registry, mirroring the catalogue loader (no clinical content needed) | `orchestrator.production_engine_config` | P1 (engineering) |
| 5 | Meal templates | `PRODUCTION_TEMPLATE_REGISTRIES = {}`; only synthetic templates exist | Dietitian-reviewed templates built from real catalogue foods | `templates.py` | P0 |
| 6 | Substitution rules | No approved rules. `SubstitutionRule` can be `approved` **without a review record or named reviewer** (templates require one). | Reviewed substitution rules; reviewer/approval attribution on the rule contract | `templates.SubstitutionRule` (fields and `_v`) | P0 (content); P1 (contract) |
| 7 | Food catalogue coverage | 196 Bahrain records: 144 usable, 83 ambiguous printed basis, 71 usable and unambiguous, 32 of those with all five nutrients, 56 with energy and carbohydrate (read-only run) | A reviewed catalogue release pinned in `PRODUCTION_CATALOGUES`; a decision on the printed-basis question for traditional dishes; a reviewed USDA subset if needed (`PRODUCTION_USDA_SUBSET = None`) | `catalogue_build.bahrain_food_snapshots`; `catalogue.py` | P0 |
| 8 | Allergen data | All 196 records `unreviewed`; any patient with a listed allergy has every record excluded | Allergen review (R2) per record | `catalogue_build.py` (`allergen_data="unreviewed"`); `restrictions.FoodFilter`; `tests/test_meal_plan_bahrain.py::test_allergic_patient_is_refused…` | P0 |
| 9 | Dietary attributes | All records `unknown`, so any patient with a restriction is refused | Reviewed vegetarian/vegan/gluten-free/lactose-free attributes | `catalogue_build.py` | P0 |
| 10 | Patient data collection | Allergies, restrictions, sex, height and weight are always `not_collected`. Diabetes type is patient-reported. Conditions and medications come from doctor records. | Collection points in the System Backend (allergies at minimum: required by `eligibility.py`) | System Backend `gmp_patient_data.py` header lines 5–9 and the bundle builder | P0 |
| 11 | Serving sizes and household measures | No serving-size field; amounts are only g/ml per basis | Decide whether plans must show household measures; reviewed serving data if so | `contracts.FoodSnapshot` (no serving field); engine doc §5 | P1 (product/data) |
| 12 | Arabic names and aliases | `name_ar` present for 83 of 196 records (none for the 113 packaged products). Bahrain `aliases` and `recipe_text` exist but are not carried into `FoodSnapshot`. | Arabic names for all plan-visible foods; a decision whether aliases or ingredients are needed | Read-only run; `catalogue_build.py` | P1 (data) |
| 13 | g vs ml | All Bahrain records store a 100 g basis; 83 print ml (flagged `ambiguous_printed_basis`). No conversion anywhere (correct). Drinks such as "Iced tea" are stored per 100 g; whether that is correct is **UNVERIFIED**. | Source-level resolution of the printed basis | `catalogue_build.py` (`ambiguous` detection) | P0 (part of #7) |
| 14 | Glucose classification | Every real reading is `unclassified` ("no authoritative classifier"), so the critical-regeneration lifecycle cannot trigger from real data. `APPROVED_ADJUSTMENT_RULES = {}`. | An authoritative classifier and ingestion point; a decision whether any glucose-based meal adjustment exists | System Backend `gmp_patient_data.readings`; `glucose.py` | P1 |
| 15 | Outdated data | Only future-dated data are marked invalid. There is no staleness rule for weight, height, conditions, medications or meals (only the N most recent meals per type). | Product/clinical staleness rules (not invented here) | `assessment.assess_patient` (`invalidate`); `preservation_options` | P2 (clinical) |
| 16 | Nutrient coverage | Five nutrients (energy, carbohydrate, protein, fat, fibre). Bahrain also has `sugar_g`, which is not carried. No sodium or saturated fat. No percent-of-energy targets (absolute ranges only). | A clinical decision on which nutrients and target forms are needed | `contracts.NUTRIENT_KEYS`; read-only Bahrain key count | P2 (clinical) |
| 17 | Estimated portions | Real confirmed meals carry `ai_visual_estimate` / `user_entered` / `measured`. Preservation needs measured portions unless `accept_estimated_portions`. | A product/clinical decision; without it few real meals can be preserved (**UNVERIFIED** count: no real meal data was inspected) | `preservation.preserve_meal`; System Backend `gmp_patient_data._meal` | P1 (decision) |
| 18 | Preservation across slots | The per-day search is lexicographic in slot order, so keeping breakfast outranks keeping two later meals. The day with the most kept meals is not guaranteed. | A product decision on how to compare days with patient meals in different slots; then a small ranking change | `builder.day_solutions` / `dfs` | P2 |
| 19 | Repetition of kept meals | Kept meals are used on consecutive days up to the variety cap (Phase 8 p06: 130 consecutive repeats in 90 days) | A product decision on spacing | `docs/meal_recommendation/evaluation/gmp_meal_plan_evaluation.md` | P2 (decision) |
| 20 | Ingredient repetition | Measured only (salad appears daily with the synthetic templates) | A product/clinical decision on whether a rule exists | Same evaluation document | P2 (decision) |
| 21 | Stored-plan integrity | Backend re-validates before storage. On read, only the contract is re-checked (hash binding); the hash is not a signature, and the validator is not re-run on read. | Re-run `verify_meal_plan` on read (inputs are pinned and stored), or sign the report (HMAC with a service key) | `contracts.MealPlan._validated`; `backend/.../plan_store.load_plan`, `visible_plan` | P1 (engineering) |
| 22 | Validator scope | The validator re-checks foods, allergens, restrictions, targets, portions, preservation and variety. It does **not** re-check patient eligibility (diabetes type, condition and medication rules, required fields). | An independent eligibility re-check in the validator (same inputs, its own code) | `validator._run` (no eligibility block) | P2 (engineering) |
| 23 | Shared code between generator and validator | They share the contracts, `TemplateRegistry.usable_templates/usable_substitutions`, `derive_seed` and `text_screen`; arithmetic is independent | Accept and document, or give the validator its own approval filter | `validator.py` imports | P2 |
| 24 | Evaluation independence | Phase 8 hard checks use the same validator that gates generation (circular for validator bugs). The arithmetic cross-check against the generator is independent. There are no hand-computed golden plans. | A small set of hand-computed golden cases (fixed inputs, expected totals and decisions) | `evaluation.hard_checks`; `tests/test_meal_plan_evaluation.py` | P2 |
| 25 | Real-data evaluation | One real-data test file: Bahrain references with test-only templates (`tests/test_meal_plan_bahrain.py`, 6 tests) | A real-catalogue evaluation once a reviewed catalogue and templates exist | — | P1 (after #5, #7) |
| 26 | Performance at real scale | About 0.2–0.5 s per synthetic 90-day plan including validation. Behaviour with hundreds of templates is **UNVERIFIED**. | A benchmark with a realistic library size and a step-limit sizing decision | Phase 8 harness | P2 |
| 27 | Legacy GMP code | Older task-plan GMP modules and routers (`app/gmp/contracts`, `plan_requests`, routers `gmp`, `gmp_plan_requests`) are still mounted under `/gmp` next to the meal-plan router | A team decision: retire, isolate or document | `backend/app/main.py` router loop; `app/gmp/contracts/plan.py` | P2 (operational) |
| 28 | Operations | No production secrets, Firebase project configuration or deployment. Work is uncommitted with no remote for two repos. | Ops configuration; commits and remotes; backups after Phase 8 | Engine doc §6 item 9; §0 above | P0 (ops) / P1 (backup) |

## 4. Clinical and data dependencies (need a doctor, dietitian, supervisor or reviewed data)

**Clinical approvals:**
1. Nutrition targets per patient (path A), or an approved calculation method (path B), with an approval workflow
   (approver and date are already required by `TargetProvenance`).
2. The generation policy:
   - portion scale and adjustment limits and steps;
   - the variety window and maximum uses;
   - preservation settings, including whether estimated portions may be kept;
   - eligible diabetes types;
   - which patient fields are required;
   - condition rules (`condition_rules`) and the medication rule;
   - the search limit (a technical value, but part of the approved policy document).
3. Meal templates and substitution rules (dietitian review).
4. Whether any glucose-based meal adjustment exists (`APPROVED_ADJUSTMENT_RULES`), and the authoritative glucose
   classification.
5. Which nutrients are targeted (for example sugar or sodium), and whether percent-of-energy targets are needed.
6. Staleness limits for patient data.
7. Product decisions:
   - spacing of kept meals;
   - ingredient repetition;
   - cross-slot preservation preference;
   - household measures.

**Reviewed data:**
8. A food catalogue release:
   - the Bahrain printed-basis question;
   - quality-flag and "needs manual review" records (47 + 38 + 4 + 1 unusable reasons);
   - Arabic names;
   - serving sizes if required.
9. Allergen review (R2) and dietary attributes per food.
10. A reviewed USDA subset, if USDA foods are to be used.

**Data collection in the System Backend:**
11. Allergies (required), dietary restrictions, and sex/height/weight if the policy requires them.

Everything in this section must come from people or sources outside the engineering team. None of it may be
invented in code.

## 5. Technical improvements (no clinical rules needed)

| Improvement | Why | Existing implementation | Benefit | Regression risk | Dependencies |
|---|---|---|---|---|---|
| T1. Pinned loader for the policy and template registry | Approved documents must be loadable without code edits other than the pin | `production_engine_config` (catalogue loader pattern: path + SHA-256 + `is_production_*`) | Production can be enabled by configuration once approvals exist; unapproved files are still rejected | Low (the same pattern as the catalogue); must keep `policy=None` when unpinned | None (the registries stay empty) |
| T2. Re-verify stored plans on read (or sign reports) | The hash binding detects accidental mismatch, not deliberate edits | `plan_store.load_plan` / `visible_plan`; `verify_meal_plan` | Tampered or corrupted plans are never shown | Medium: read latency (validation of a 90-day plan is about 1 s in tests); stored snapshot, catalogue and registry versions must stay available | The pinned inputs must be retained |
| T3. Reviewer attribution on `SubstitutionRule` | Approved substitutions currently carry no reviewer | `templates.SubstitutionRule` | Same auditability as templates | Low: a new required field for `approved` only; synthetic rules unchanged | Contract version bump |
| T4. Independent eligibility re-check in the validator | Defence in depth if the assessment is bypassed or regresses | `validator._run`; `eligibility.check_eligibility` (must not be imported, own code) | The validator catches ineligible plans | Low to medium (logic duplicated on purpose; needs tests) | None |
| T5. Golden test cases | Evaluation hard checks share the validator | `tests/test_meal_plan_evaluation.py` | Detects bugs common to both arithmetic paths | Low | None |
| T6. Realistic-scale benchmark | Behaviour with large libraries is unverified | `scripts/evaluate_meal_plans.py`, `SearchStats` | Data for sizing `max_search_steps` and detecting slow paths | None (test only) | Synthetic large library |
| T7. Carry `aliases` (and optionally `sugar_g`) into the catalogue snapshot as data only | Source information is dropped today | `catalogue_build.bahrain_food_snapshots` | Better food matching and display; sugar is available if a target is later approved | Low to medium: catalogue hash changes; nutrient-key change touches contracts and validator | A decision for sugar (#16) |
| T8. Expose the reason a kept meal was not used (variety cap, day combination) in the evaluation report | Explains preservation behaviour to reviewers | `evaluation.plan_metrics` | Clearer review of preservation | None | None |
| T9. Commit / remote / backup hygiene | The work exists only locally | — | Protects about 4 phases of uncommitted work | None | Team authorisation |

## 6. Production blockers (exact)

1. **Targets:** no clinician target entry or approval in the System Backend. The bundle always says
   `not_collected`.
2. **Allergy collection:** the bundle always says `not_collected`, and the engine always refuses without confirmed
   allergy information (correctly).
3. **Generation policy:** none approved (`PRODUCTION_POLICIES = {}`; the backend passes `None`).
4. **Templates and substitutions:** none approved (`PRODUCTION_TEMPLATE_REGISTRIES = {}`).
5. **Food catalogue:**
   - none pinned (`PRODUCTION_CATALOGUES = {}`);
   - the real data is insufficient (32 complete, unambiguous, usable records; traditional dishes ambiguous);
   - no reviewed allergen data or dietary attributes.
6. **Glucose:** no authoritative classification (all readings `unclassified`), so the critical-glucose lifecycle
   cannot work on real data.
7. **Operations:** no production configuration or deployment; uncommitted work; no remote for the ML and GMP
   Backend repos.

## 7. Recommended next phases (ordered)

1. **Phase 10: secure the work (operations, no code change).** Back up the post-Phase-8 state; agree commits and
   remotes for the ML and GMP Backend repos.
2. **Phase 11: engineering hardening without clinical content.** T1 policy/registry loader, T2 stored-plan
   re-verification, T3 substitution attribution, T4 validator eligibility re-check, T5 golden cases, T6 benchmark.
3. **Clinical workstream (parallel, owned by the supervisor / dietitian):**
   - approve the generation policy document;
   - approve the target entry method (path A) and workflow;
   - review templates and substitutions;
   - make the product decisions in §4 item 7.
4. **Data workstream (parallel):**
   - resolve the Bahrain printed basis;
   - allergen and dietary-attribute review;
   - Arabic names;
   - decide on a USDA subset;
   - build and pin a reviewed catalogue release.
5. **System Backend integration (separate project, needs authorisation):**
   - collection of allergies, restrictions and measurements;
   - clinician target entry;
   - an authoritative glucose classification source.
6. **Pilot evaluation on reviewed data:** rerun the Phase 8 harness with the real catalogue and approved templates;
   clinician review of sample plans.
7. **Production enablement:** pin the approved documents, configure secrets, deploy, and monitor refusal reasons.

**On learned models:** no trained model, HMM or time-series model is recommended. The engine's decisions are
constraint satisfaction over approved rules, and the deterministic approach is exact, explainable and independently
validated. A learned ranker could only become relevant for soft preferences (for example meal acceptance). It would
need real accept/reject or adherence data, a defined target variable and an agreed offline and online evaluation.
None of these exist, and it would still have to sit under the same hard constraints and validator.

## 8. Final assessment (qualitative, no percentages)

| Dimension | Assessment |
|---|---|
| **ML engineering completeness** | **High for the defined scope.** Assessment, preservation, portion variants, an exhaustive bounded search with a proven pre-check, determinism, independent validation and evaluation tooling are implemented and tested. Remaining items are hardening (T1–T6), not missing core logic. |
| **Generation quality** | **Good on synthetic data, unproven on real data.** Phase 8 showed 0 hard violations, deterministic output and improved variety, but only on made-up profiles and templates. The preservation behaviour is correct but has open product decisions (slot bias, spacing of kept meals). |
| **Data readiness** | **Low.** The real catalogue is too small once ambiguous and incomplete records are excluded. Allergen data and dietary attributes are absent. There are no serving sizes, Arabic names are partial, and real patient fields are uncollected. |
| **Clinical approval readiness** | **Not started in the system.** Every approval registry is empty and no approval workflow exists. The contracts are ready to record approvals (approver, date, reviewer). |
| **Production readiness** | **Not ready, and safely blocked.** Every production request is refused with explicit reasons. Engineering, clinical and operational readiness must all be completed; synthetic success does not imply readiness. |

## Appendix: files inspected (read only)

- **ML library, `dms_ml/meal_plan/`:** `assessment.py`, `eligibility.py`, `targets.py`, `policy.py`,
  `catalogue.py`, `catalogue_build.py`, `templates.py`, `restrictions.py`, `portions.py`, `preservation.py`,
  `builder.py`, `arithmetic.py`, `generator.py`, `validator.py`, `glucose.py`, `text_screen.py`, `contracts.py`,
  `evaluation.py`.
- **ML library, other:** `dms_ml/food_data/bahrain_fct.py` (loader, read only).
- **ML tests:** `tests/meal_plan_fixtures.py`, `tests/meal_plan_eval_profiles.py`, `tests/test_meal_plan_*.py`.
- **ML docs:** `docs/meal_recommendation/GMP_MEAL_PLAN_ENGINE.md`,
  `docs/meal_recommendation/evaluation/gmp_meal_plan_evaluation.md`.
- **GMP Backend:** `backend/app/gmp/meal_plans/orchestrator.py`, `plan_store.py`, `backend/app/main.py`,
  `backend/app/routers/gmp.py`, `gmp_plan_requests.py`, `backend/app/gmp/contracts/plan.py` (header), and the
  `backend/tests/test_gmp_*` file list.
- **System Backend:** `backend/app/services/gmp_patient_data.py`.
- **Data:** the frozen Bahrain JSON, loaded in memory only (`DMS_System_Backend/backend/data/bahrain_food_database.json`).
