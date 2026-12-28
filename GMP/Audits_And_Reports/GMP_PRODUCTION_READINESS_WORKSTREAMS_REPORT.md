# GMP — Four Production-Readiness Workstreams: Final Report

**Date:** 27 December 2026 · **Scope:** allergen data, food catalogue, meal templates and policies, meal-category
rules · **Status:** implemented and tested in `GMP_ML_candidate`; waiting for Rand's review

**Approval boundary.** Nothing below is clinically reviewed or approved, and no doctor approval is recorded or implied.
- Every new data artefact is labelled **candidate**.
- Every production registry is still empty: catalogues, template registries, policies and category rule sets.
- Production generation and replacement therefore behave exactly as before: they refuse.
- Nothing was committed, pushed, deployed or written to production data.

**Companion review documents** (generated from the same data by `scripts/build_readiness_packages.py`):
- `GMP_ALLERGEN_DATA_APPROVAL_PACKAGE.md`
- `GMP_CANDIDATE_CATALOGUE_REPORT.md`
- `GMP_TEMPLATES_AND_POLICY_REVIEW.md`
- `GMP_CATEGORY_RULE_MATRIX.md`

---

## 1. What already existed before this work (verified by inspection)

| Area | Existing (unchanged) |
|---|---|
| Food source | Pinned USDA Foundation Foods 2026-10-29 source layer (424 foods, CC0), value basis per nutrient, D1/D3 selection order |
| Food reviews | Review lifecycle (`catalogue_review.py`): 14-group allergen review, dietary review, flag acceptance, servings; the reviewer list is empty |
| Publishing | `catalogue_publish.py` publishes only APPROVED reviews and definitions; independent checker `catalogue_check.py` (C1–C10) |
| D7 provenance | `FoodSnapshot.nutrient_sources` + checker C3 (meal-replacement phase) |
| Drafts | 39 food reviews (`imported`, nothing decided), 19 template definitions (`needs_review`, proposed categories), worksheet |
| Engine | Generation 1.3.0, personalised portion scaling (P01–P04), allergen / restriction hard filter, validator V01–V23, meal replacement |
| Category rules | `category_rules.py`: `CategoryRuleSet`, `evaluate` (permitted / prohibited / rule_missing / not_approved), production set empty; V14 / V23 enforcement |
| Policy | `GenerationPolicy` (no defaults) and the `PRODUCTION_POLICIES` registry (empty) |
| R1 allergen layer | `dms_ml/recommend/ingredient_allergens.json`: 125 ingredients, all unreviewed, no reviewers. A different catalogue (the recommendation dishes); not reused as evidence |
| Review package | `GMP_DOCTOR_APPROVAL_PACKAGE.md` v4 + tracker (D1–D7, F01–F39, templates, P01–P22, G1–G6) |

Nothing was rebuilt or duplicated. The new modules sit **in front of** the existing review → publish → engine path.

---

## 2. What was implemented

### Workstream 1 — Allergen data

**Sources researched:**

| Source | Finding | Used |
|---|---|---|
| USDA FoodData Central Foundation Foods ([documentation](https://fdc.nal.usda.gov/Foundation_Foods_Documentation)) | No allergen, ingredient-statement or cross-contact data | Only for the documented identity of the record |
| USDA FDC Branded Foods ([GBFPD documentation](https://fdc.nal.usda.gov/GBFPD_Documentation)) | Manufacturer-submitted ingredient lists for specific branded products; no structured allergen fields; not linked to the generic Foundation records | No (no product link) |
| Regulation (EU) No 1169/2011 Annex II ([legislation.gov.uk](https://www.legislation.gov.uk/eur/2011/1169/annex/II)) | Defines the 14 groups GMP already uses; no per-food data | Group definitions only |
| US FALCPA + FASTER Act ([FDA](https://www.fda.gov/food/food-allergies/faster-act-sesame-ninth-major-food-allergen)) | 9 major allergens incl. sesame (since 1 Jan 2023); no per-food data | Cross-check only |
| Open Food Facts ([licence](https://openfoodfacts.github.io/openfoodfacts-server/api/tutorials/license-be-on-the-legal-side)) | ODbL; crowdsourced; no independent validation of allergen fields found | **Rejected** (never evidence of absence) |
| Product label / manufacturer declaration | The only source for the ingredients and "may contain" labelling of processed foods | Not available for any food |

**Conclusion:** no authoritative per-food allergen dataset exists for these generic foods.

**New model — `dms_ml/meal_plan/allergen_evidence.py`:**
- Source-attributed evidence items per food and group: `present` / `may_contain` / `absent`, plus a cross-contact field (`not_assessed` / `possible` / `excluded`).
- Each item has a source, a method, a reference, and who recorded it and when.

**Resolution is fail-closed:**
- **conflict:** present and absent statements disagree (blocks; listed for review).
- **present** or **may_contain:** blocks.
- **absent:** only with an APPROVED source AND method AND cross-contact answered.
- **unknown:** everything else.

**Further rules:**
- Presence statements count while still candidates, because they can only exclude a food.
- Missing evidence is never absence, and a name is never evidence: the classification is an explicit per-food table with a reason for each entry, never runtime name matching.
- Crowdsourced and regulatory-definition sources are never evidence of absence (validator).
- `proposed_allergen_values` fills the existing 14-group food review **only when all 14 groups are resolved**. It never sets a review to "reviewed".

**Candidate data:**
- File: `data/allergen_evidence/gmp_allergen_evidence_candidate_v1.json`, built by `scripts/build_allergen_evidence_candidate.py`.
- 346 statements for the 39 foods: 15 presence statements, plus candidate absence statements for 24 single-commodity records.
- Processed foods have no absence statement.

### Workstream 2 — Food catalogue

`dms_ml/meal_plan/catalogue_candidate.py` builds one review view per food, from the existing single sources of truth. It is not an engine input, so it adds no second catalogue.

**Fields per food:**
- canonical id, name, aliases, documented ingredients, composition class;
- USDA household measures (labelled as measures, not servings) and basis;
- the 5 nutrients with value, unit, source nutrient, basis, derivation code and the needs-acceptance flag;
- 14 allergen statuses with evidence ids;
- quality flags and completeness counts;
- review status and approval status (`approved` only if the food review is approved), and `production_usable` = false.

**Independent validator `validate_candidate_catalogue`** checks for:
- duplicate ids, records and names;
- wrong basis or units;
- values or provenance that differ from the raw record;
- a missing value carrying a number;
- allergen status that differs from the evidence;
- approval status that differs from the review;
- any production-usable candidate;
- evidence for foods that are not in the catalogue.

**Artefact:** `data/candidate_catalogue/gmp_candidate_catalogue_v1.json`. Validation result: **0 problems**.

### Workstream 3 — Templates and policies

- **`dms_ml/meal_plan/template_candidate.py`** validates each draft definition against the candidate catalogue. Per template it reports:
  - ingredients and reference amounts (draft amounts flagged);
  - scalable components (portions are personalised per patient within P01–P04; no fixed quantity);
  - reference totals (missing stays missing) and value bases;
  - derived allergen status (fail-closed union over all ingredients);
  - categories with their status, and every review item.
- **Artefact:** `data/candidate_templates/gmp_template_validation_v1.json`. **0 problems, 0 approved.**
- **`dms_ml/meal_plan/policy_proposal.py`** holds the P01–P22 proposal:
  - every clinical, product and text setting is **empty** (`awaiting_decision`);
  - only the two technical search settings (P20, P21) carry an engineering proposal, to be confirmed;
  - `to_generation_policy` refuses until every setting is decided (with who and when) AND the proposal is approved;
  - even then the result is not production-active until registered in `PRODUCTION_POLICIES`.
- **Artefact:** `data/candidate_policy/gmp_policy_proposal_v1.json`.
- **No nutritional target exists anywhere.** Targets stay patient-specific (D2/D4). D6 and D7 are unchanged.

### Workstream 4 — Category rules

- Added to `dms_ml/meal_plan/category_rules.py`:
  - `CategoryRuleMatrix` and `MatrixEntry`: all 36 pairs. The 6 diagonal pairs are `same_category`, governed by the template's approved categories. The other 30 start `undecided`.
  - `candidate_matrix()`: everything undecided; the 6 snack↔snack pairs are marked high review priority, with nothing proposed.
  - `rule_set_from_matrix()`: an unapproved matrix never yields rules; undecided pairs become no rule, so they are refused.
- The existing `evaluate`, server-side checks and validator V14 / V23 are unchanged and consume the resulting rule set.
- **Artefact:** `data/category_rules/gmp_category_matrix_candidate_v1.json`.

### Integration

- **One path:**
  1. evidence → food review (14 groups);
  2. `catalogue_publish` → `FoodSnapshot`;
  3. **the same** `restrictions.FoodFilter` is used by plan generation and by meal replacement.
  - An integration test runs this path: with synthetic approval, a fresh apple becomes admissible for a milk-allergic patient; with the real candidate evidence it stays blocked.
- Generation and replacement read the same `EngineConfig` (catalogue, registry, policy, category rules), loaded only when pinned **and** registered as production-approved.
- No API, contract or GMP Backend / System Backend boundary was changed. Patient data isolation is unchanged.

---

## 3. Files

**Created (ML candidate):**

| File | Purpose |
|---|---|
| `dms_ml/meal_plan/allergen_evidence.py` | allergen evidence model, resolution, validation |
| `dms_ml/meal_plan/catalogue_candidate.py` | candidate catalogue view + validator |
| `dms_ml/meal_plan/template_candidate.py` | template validation |
| `dms_ml/meal_plan/policy_proposal.py` | P01–P22 proposal and the guarded conversion |
| `scripts/build_allergen_evidence_candidate.py` | builds the evidence set |
| `scripts/build_readiness_packages.py` | builds artefacts + the 4 review documents |
| `tests/test_readiness_workstreams.py` | 34 tests |
| `data/allergen_evidence/gmp_allergen_evidence_candidate_v1.json` | candidate |
| `data/candidate_catalogue/gmp_candidate_catalogue_v1.json` | candidate |
| `data/candidate_templates/gmp_template_validation_v1.json` | report |
| `data/candidate_policy/gmp_policy_proposal_v1.json` | candidate, all clinical values empty |
| `data/category_rules/gmp_category_matrix_candidate_v1.json` | candidate, all cross pairs undecided |

**Modified:** `dms_ml/meal_plan/category_rules.py` (matrix appended; existing functions unchanged).

**Documents created in `GMP_audits`:** the four review documents above and this report.

**Not changed:**
- GMP Backend candidate, patient app, System Backend;
- the Doctor Approval Package v4 and its tracker;
- active repositories and backups.

**Backup:** `DMS_backups\2026-12-27_pre_readiness_workstreams\` (ML + Backend candidates, `testzip` OK, SHA-256 recorded).

---

## 4. Catalogue completeness and allergen coverage

**Foods:** 39.
- 16 fresh single commodities;
- 8 other raw / dry single commodities (egg, haddock, salmon, walnuts, lentils, 2 rices, oats);
- 15 processed or multi-ingredient foods.

**Nutrients:**
- 177 of 195 engine values reported. 18 missing, all fibre; they are kept missing and, with no fibre target (D6), never exclude a food by themselves.
- 18 values need explicit acceptance, all D1 energy fallbacks (958 / 957). No estimated or "not stated" planning value.

**Household measures:** 21 of 39 foods.

**Allergen status today:** 15 present, 531 unknown, 0 absent, 0 conflicts. So **0 of 39 foods are usable for a patient with any allergy** (fail-safe, as before).

**If the USDA identity source (AL-0) and both absence methods (AL-1, AL-2) were approved (preview only, not applied):**
- 16 foods (the fresh produce) would have all 14 groups resolved.
- The 8 other raw commodities would keep unknown groups, because cross-contact is not assessed.
- The 15 processed foods need label data.

**Ambiguities:**
- pasta (grain not stated: gluten recorded as present only as a fail-safe);
- oats (named in Annex II);
- possible cross-contact for pulses, grains and nuts;
- every processed food.

**Approval status:** 0 of 39 foods approved; all are review status `imported`.

---

## 5. Templates and policy status

- **Templates:** 19 candidates. Coverage by meal type: breakfast 5, lunch 7, dinner 7, snack 7. By category: breakfast 5, morning snack 3, afternoon snack 5, evening snack 4, lunch 7, dinner 7.
- **Open review items:** 29 draft reference amounts, 23 ingredient values needing acceptance, every category still `proposed`, 0 approved.
- **Allergens:** every template has at least one unknown allergen group, because its ingredients do.
- **Policy:** 22 of 22 settings undecided. P20 and P21 carry engineering proposals of 8 and 200,000 (technical search effort; the values the engine is tested with).

---

## 6. Category-rule status

- The matrix has 36 pairs: 6 same-category pairs (governed by template categories) and 30 cross-category pairs, all undecided, 6 of them high priority (snack↔snack).
- Production rule sets: 0. All cross-category replacements are therefore refused in production, as decided (fail safe).
- Tests cover permitted, prohibited and missing rules, an unapproved matrix, undecided pairs, the diagonal invariant, and a decision without a reason.

---

## 7. Tests

| Suite | Result |
|---|---|
| New `tests/test_readiness_workstreams.py` | **34 passed** |
| ML full suite (ML `.venv`) | **2,867 passed, 20 skipped, 0 failed** (2,809 before + 34 new tests + 24 repository-wide checks that run once per new module or script) |
| GMP Backend full suite (ML candidate on PYTHONPATH) | **1,762 passed, 102 skipped, 0 failed** (unchanged) |
| Flutter | not re-run: no Dart file and no API changed in this phase (last run: 580 passed, 3 skipped) |

**Required test areas → tests** (in `test_readiness_workstreams.py` unless noted):

| Area | Tests |
|---|---|
| Allergen present | `test_allergen_present…` |
| Absent with reliable evidence | `test_allergen_absent_needs_reliable_evidence…`, `test_absence_from_a_candidate…` |
| Unknown | `test_unknown_allergen_information…` |
| Conflicting sources | `test_conflicting_allergen_sources…` |
| May contain | `test_may_contain…` |
| Missing nutritional values | `test_candidate_catalogue_is_complete…`, tamper `missing_as_zero` |
| Provenance | `test_catalogue_provenance…`, tamper `provenance`, integration test |
| Unit consistency | tamper `unit` |
| Duplicate ids | tamper `duplicate` |
| Unapproved food rejection | `test_unapproved_foods_are_never_published` |
| Unapproved template rejection | `test_unapproved_templates_are_rejected_by_the_engine` |
| Unapproved policy rejection | `test_the_policy_proposal_decides_nothing…`, `test_a_decided_but_unapproved_proposal…` |
| Permitted / prohibited / missing cross-category rules | `test_an_approved_matrix_yields_rules…`; existing `test_meal_replacement.py` and the backend replacement tests |
| Meal replacement and generation regressions | full ML and backend suites |

---

## 8. Items awaiting doctor approval (consolidated)

| Area | Decisions |
|---|---|
| Allergen data | AL-0 accept the USDA identity source for absence statements; AL-1 and AL-2 approve or reject the two absence methods; AL-3 cross-contact rule for raw / dry commodities; AL-5 confirm the 15 presence statements |
| Foods | 18 value acceptances (D1 fallbacks); dietary attributes (no source); approval of each food through the existing lifecycle |
| Templates | 29 draft reference amounts, category keep / remove, approval of each template |
| Policy | P01–P19 and P22 (clinical / product / text); confirm P20–P21 |
| Category matrix | 30 cross-category cells (permit / prohibit / leave undecided) |
| Earlier, still open | D1–D7 positions, G1–G6 governance (reviewer identifier, self-approval of targets, optional main meals, Bahrain data) |

**Project lead (not the doctor):** AL-4, the source of label data for processed foods.

---

## 9. Remaining production blockers

1. **Allergen data:** blocked until AL-0 to AL-2 are decided. Even then, processed foods need product label data, which no current source provides.
2. **No approved food, template or policy.** Production refuses every plan and replacement.
3. **Reviewer governance:** the reviewer list is empty. G1 / G2 need the doctor's identifier and an authorized one-line configuration change.
4. **Patient targets approval with one doctor:** G4 (self-approval) is undecided, so no production target set can be approved.
5. **System Backend still requires breakfast, lunch and dinner** in a target set (G5).
6. **Doctor dashboard gaps:** no allergy-reject API, no history read, no GMP hold read / clear.
7. **Android verification** of the replacement screen is not done.

---

## 10. Completion estimate (transparent)

Two separate numbers, because they measure different things. The earlier "about 65%" blended the two, and I replace it with these.

### A. Engineering completion: code and tests needed for production, excluding clinical decisions

Weights are my judgement; "done" counts only verified, tested work.

| Component | Weight | Done | Weighted | Basis |
|---|---|---|---|---|
| Generation engine + independent validator | 15 | 100% | 15.0 | full ML suite |
| GMP Backend (API, lifecycle, storage, glucose, Firestore) | 15 | 100% | 15.0 | backend suite + earlier emulator runs |
| Meal replacement (engine, API, app) | 8 | 95% | 7.6 | tests + end-to-end; Android not verified |
| System Backend integration (bundle, patient info) | 10 | 90% | 9.0 | B/L/D still mandatory; allergy-reject and history APIs missing |
| Patient app | 10 | 95% | 9.5 | 580 tests; Android replacement not verified |
| Doctor dashboard review | 10 | 70% | 7.0 | blockers B-1 to B-3 (hold read / clear endpoint) |
| Catalogue pipeline (source, review, publish, checker, candidate view) | 10 | 100% | 10.0 | tests |
| Allergen evidence pipeline | 6 | 80% | 4.8 | no label-data importer (no source exists to import) |
| Templates + policy machinery | 6 | 100% | 6.0 | tests |
| Category rules + matrix | 4 | 100% | 4.0 | tests |
| Production activation tooling (reviewer registration, pinning procedure, deployment configuration, final regression) | 6 | 30% | 1.8 | pinned loaders exist; reviewer registry and deployment untouched |
| **Total** | **100** | | **≈ 90%** | |

### B. Production readiness: can a real patient receive a plan today?

**No. 0 of 6 required gates are met:**
1. an approved catalogue;
2. approved templates;
3. an approved policy;
4. a registered reviewer;
5. a target-approval governance decision (G4);
6. allergen data, for patients with allergies.

None of the candidate data or documents count as approved functionality. The remaining work is mainly clinical decisions and governance, plus the engineering items in table A that are not at 100%.
