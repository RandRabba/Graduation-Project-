# GMP ML Integration — Phase 1 (M1–M6): Report

**Date:** 27 December 2026 · **Status:** integrated into the working tree of the authoritative ML repository on a new branch; **not committed** · waiting for Rand's review

Nothing was committed, pushed, merged or deployed. Nothing was staged (index empty). No file was deleted. The candidate repository, the GMP Backend, the System Backend and all backups are unchanged. No clinical data, rule, threshold or approval status was changed: all four candidate data files are still labelled `candidate`, and every production registry is still empty.

## 1. Backup and verification

Location: `Documents\DMS_backups\2026-12-27_1927_pre_ml_integration_phase1`

| Item | Result |
|---|---|
| `ml_active_worktree.zip` + `ml_active_worktree.manifest.json` | 499 files (working tree incl. `.git`; `.venv` and caches excluded); zip SHA-256 `b2c075ade3b266f4…` |
| `ml_active.bundle` | `git bundle verify`: **okay**; test clone in scratch restored `main` and `ml-improvements`, HEAD `59020ae` |
| `ml_candidate_34_files.zip` + manifest | 34 candidate source files; zip SHA-256 `b8df79bd2ed75076…`; equal to the checksums recorded before the transfer: **True** |
| Verification | `testzip` OK for both archives; every archived file re-hashed against its manifest: **0 mismatches** |

Earlier backups (e.g. `2026-12-27_pre_phase3_ML`, `2026-12-27_pre_readiness_workstreams`) were not touched.

## 2. Pre-integration state (re-verified, not assumed)

| Repository | Path | Branch | HEAD | Status entries |
|---|---|---|---|---|
| Active ML | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `ml-improvements` | `59020ae` | 266 |
| ML candidate | `Documents\GMP_ML_candidate` | `ml-improvements` | `59020ae` | 289 |

A fresh three-way comparison (base = the backup manifest taken when the candidate was created) gave the same result as the plan: 23 new + 11 modified candidate files, **0 changes in the active repo since the copy, 0 conflicts**. The 34-file list from the comparison was **identical** to the list in section 4.1 of `GMP_REPOSITORY_INTEGRATION_PLAN.md`. Before writing, every destination file was re-checked against its recorded state (unchanged / absent for new files) and every candidate file against its checksum - no discrepancy, so the transfer proceeded.

## 3. Integration branch

`integration/gmp-phase3-replacement-readiness`, created with `git switch -c` from `ml-improvements` @ `59020ae`.

- `main` (`c032642`) and `ml-improvements` (`59020ae`) refs: **unchanged** (verified before / after).
- Branch creation did not change the working tree (status identical before / after).
- Note: the integration lives in the shared working tree as **uncommitted** changes (like the existing uncommitted work it builds on - the meal-plan package itself is uncommitted in this repo). A separate worktree was not used because a clean checkout of `59020ae` lacks that uncommitted base. Switching branches does not move uncommitted files, so they become part of a branch only when committed (not authorized here).

## 4. Migrated files (34, byte-identical to the candidate; each verified by SHA-256 after writing)

| Group | Kind | File | SHA-256 |
|---|---|---|---|
| M1 | new | `data/usda_foundation/usda_fdc_foundation_2026-10-29.source.json` | `50e4bdbf9349…` |
| M1 | new | `dms_ml/meal_plan/catalogue_source_usda.py` | `7a65a0eea28b…` |
| M1 | new | `scripts/build_usda_foundation_source.py` | `772bcee85cc3…` |
| M2 | modified | `dms_ml/meal_plan/assessment.py` | `30aba1f6017c…` |
| M2 | modified | `dms_ml/meal_plan/builder.py` | `7a7ad3356482…` |
| M2 | modified | `dms_ml/meal_plan/catalogue_check.py` | `b75eef1a4675…` |
| M2 | modified | `dms_ml/meal_plan/catalogue_publish.py` | `f29e2ae267c6…` |
| M2 | modified | `dms_ml/meal_plan/catalogue_recipes.py` | `b587828ec80c…` |
| M2 | modified | `dms_ml/meal_plan/contracts.py` | `1ebbd378714b…` |
| M2 | modified | `dms_ml/meal_plan/generator.py` | `372e20d76e1a…` |
| M2 | modified | `dms_ml/meal_plan/templates.py` | `c73e5ed3aa96…` |
| M3 | modified | `dms_ml/meal_plan/__init__.py` | `c71db6bd4ca5…` |
| M3 | new | `dms_ml/meal_plan/category_rules.py` | `1c441be16f42…` |
| M3 | new | `dms_ml/meal_plan/replacement.py` | `1cc405a06284…` |
| M3 | modified | `dms_ml/meal_plan/validator.py` | `4def64edb952…` |
| M4 | new | `dms_ml/meal_plan/allergen_evidence.py` | `eaaca5ae2134…` |
| M4 | new | `dms_ml/meal_plan/catalogue_candidate.py` | `af2b935da08e…` |
| M4 | new | `dms_ml/meal_plan/policy_proposal.py` | `7e545609ba26…` |
| M4 | new | `dms_ml/meal_plan/template_candidate.py` | `b924637bca41…` |
| M5 | new | `data/allergen_evidence/gmp_allergen_evidence_candidate_v1.json` | `2e6bb66b514c…` |
| M5 | new | `data/candidate_catalogue/gmp_candidate_catalogue_v1.json` | `0de973612dc0…` |
| M5 | new | `data/candidate_policy/gmp_policy_proposal_v1.json` | `ff8f0de0d621…` |
| M5 | new | `data/candidate_templates/gmp_template_validation_v1.json` | `b574888dfc6a…` |
| M5 | new | `data/category_rules/gmp_category_matrix_candidate_v1.json` | `e4ef3ac3c423…` |
| M5 | new | `data/phase3_drafts/food_reviews_draft.json` | `b50ab3c33100…` |
| M5 | new | `data/phase3_drafts/template_definitions_draft.json` | `fbfbae63d2a1…` |
| M5 | new | `docs/food_data/phase3_review/PHASE3_REVIEW_WORKSHEET.md` | `2b127e434ddf…` |
| M5 | new | `scripts/build_allergen_evidence_candidate.py` | `f50814569f94…` |
| M5 | new | `scripts/build_phase3_drafts.py` | `19cf1c56874f…` |
| M5 | new | `scripts/build_readiness_packages.py` | `051549ab2c45…` |
| M6 | modified | `tests/test_meal_plan.py` | `26b31ec0a5b8…` |
| M6 | new | `tests/test_meal_replacement.py` | `75ee5e559e93…` |
| M6 | new | `tests/test_phase3_catalogue_categories.py` | `1238766b1571…` |
| M6 | new | `tests/test_readiness_workstreams.py` | `695de8a8045a…` |

Totals: 23 new, 11 modified, 0 deleted, 0 renamed.

## 5. Changes made

- Exactly the 34 files above were written. A full working-tree comparison against the backup manifest found **34 changed files, all in the manifest, 0 outside it, 0 deleted**; the only `.git` changes are the new branch (`HEAD`, its ref and reflog).
- Content: Phase 3 (USDA Foundation source layer, categories, optional main meals, publish / checker incl. D7 provenance), meal replacement (engine, category rules, validator V23), the four readiness workstreams (allergen evidence, candidate catalogue, template validation, policy proposal, category matrix), their scripts, candidate data and tests. No DMS functionality was introduced.
- Safety state after integration (checked): `PRODUCTION_CATALOGUES`, `PRODUCTION_POLICIES`, `PRODUCTION_TEMPLATE_REGISTRIES`, `PRODUCTION_CATEGORY_RULE_SETS` all empty; validator has 23 checks; candidate data files `status: candidate`; imports resolve to the active repository (`dms_ml\meal_plan\__init__.py` of the active repo).

## 6. Test results (active repository, ML `.venv`, bytecode and pytest cache disabled)

| Suite | Result | Expected |
|---|---|---|
| Full ML suite | **2,867 passed, 0 failed, 20 skipped** (11 min 40 s) | 2,867 / 0 / 20 - **met** |
| Repository guards (`test_improvement_registry`, `test_meal_provenance`, `test_meal_plan_architecture`) | **340 passed** | included in the full suite; re-run separately |

## 7. Repository status after integration

| Repository | Branch | HEAD | Status entries | Change |
|---|---|---|---|---|
| Active ML | `integration/gmp-phase3-replacement-readiness` | `59020ae` | 289 | +23 untracked new files; the 11 modified files were already uncommitted entries (their content changed); index empty |
| ML candidate | `ml-improvements` | `59020ae` | 289 | none (34 source files re-hashed: unchanged) |
| GMP Backend (`Documents\patient_interface`) | `gmp-stage1-contracts` | `c5a1ca9` | 93 | none |
| System Backend (`Documents\DMS_System_Backend`) | `main` | `efd1e25` | 110 | none |
| GMP Backend candidate / shared candidate | unchanged | `c5a1ca9` / `b1d2ee2` | 96 / 130 | none |

## 8. Remaining issues

1. **Not committed** (as instructed). Until a commit is authorized, the integrated files are uncommitted changes in the working tree; committing them is decision PL-04 of the integration plan (together with the repo's existing uncommitted work they depend on).
2. The active GMP Backend (`Documents\patient_interface`) does not yet contain B1–B3 (Phase 3 config, replacement API). Its tests import `dms_ml.meal_plan`; with this ML integration they would now see the new contracts (e.g. 23 validator checks), so `test_gmp_demo` in the ACTIVE backend expects 22 checks until B3 is integrated. The backend was not run or changed in this phase.
3. The large USDA source file (7.8 MB) is now in the working tree as an untracked file; whether to commit it is decision PL-08.
4. No remote exists for this repository; the new backup is its only off-repository copy (PL-09).

## 9. Confirmation

- `main` and `ml-improvements` of the active ML repository: unchanged refs (`c032642`, `59020ae`).
- Candidate repository: unchanged (status 289; all 34 source files identical to their recorded checksums).
- GMP Backend, System Backend and both other candidates: unchanged (HEAD and status counts as before).
- No commit, push, merge, deploy, deletion, staging, configuration or clinical-data change. Integration stopped after M1–M6; no further group was started.
