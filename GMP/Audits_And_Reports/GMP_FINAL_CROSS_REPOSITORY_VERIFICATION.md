# GMP — Final Cross-Repository Engineering Completion Verification

Date: 2026-12-24 · Read-only verification · Isolated demo environment and synthetic patients only.

## 1. Decision

**Engineering complete with minor non-blocking limitations.**

- **Verified fresh today:**
  - every suite passes with **0 failures**, and the backends have **0 skips** when fully configured;
  - generation, validation, persistence, isolation and refusal checks pass;
  - release builds expose no demo functionality;
  - production generation stays refused.
- **Not a claim of readiness:** this is not production readiness and not clinical validation (section 9).
- **Urgent, non-engineering risk:** a large share of the work is uncommitted **and not covered by any backup** (section 8).

## 2. Repository states (all identical before and after this verification)

| Repository | Branch / HEAD | Remote | Status entries | Breakdown |
|---|---|---|---|---|
| ML (`Downloads\diabetes_ml_dataset\diabetes_ml_dataset`) | `ml-improvements` / `59020ae` | none | 95 | 1 modified, 94 untracked (266 files when expanded) |
| GMP Backend (`Documents\patient_interface`) | `gmp-stage1-contracts` / `c5a1ca9` | none | 60 | 14 modified, 38 untracked, 8 deleted (89 files when expanded) |
| System Backend (`Documents\DMS_System_Backend`) | `main` / `efd1e25` | `origin` (GitHub; not current) | 75 | 17 modified, 58 untracked (105 files when expanded) |

- **Matches the last recorded states:** ML after the documentation task; GMP Backend after the CRLF fix; System Backend after the variety task.
- **Pre-existing deletions:** the 8 deleted files are `backend/tests/gmp_schemas/*.schema.json`. They were already deleted in this session's first snapshot.
- **Untracked files checked by content, not assumed unchanged:** every modified or untracked file was fingerprinted (SHA-256 and modification time) before and after the verification, and **0 differ**.
- **Files modified on 2026-12-24 match known work exactly:**
  - ML: `builder.py`, `generator.py`, `test_meal_plan_variety_preferences.py` and the 2 evaluation documents;
  - GMP Backend: `gmp_meal_plans.py`, `test_gmp_demo.py`;
  - System Backend: 9 Flutter demo, meal-name and RTL files.

## 3. Test counts (run fresh today; 0 failures anywhere)

| Suite | Configuration | Passed | Failed | Skipped |
|---|---|---|---|---|
| ML full | with `DMS_BAHRAIN_FCT_PATH` and `DMS_SYSTEM_BACKEND_DIR` set | 2,738 | 0 | 7 |
| GMP Backend, with ML (default) | | 1,699 | 0 | 87 |
| GMP Backend, with ML **and** local Firestore emulator | `FIRESTORE_EMULATOR_HOST=127.0.0.1:8085` | **1,786** | 0 | **0** |
| GMP Backend, without ML | | 1,624 | 0 | 30 |
| System Backend (default) | | 1,190 | 0 | 10 |
| System Backend, fully configured | emulator, `DMS_ML_DIR`, `DMS_ML_CONTRACT_SOURCE_DIR` | **1,200** | 0 | **0** |
| Firestore security rules (Node, emulator) | `--test-concurrency=1` | 35 | 0 | 0 |
| Flutter `flutter test` | | 213 | 0 | 2 |
| Flutter `flutter analyze` | | No issues | | |
| Flutter end-to-end test against the real demo backend (test runner, not a visible device) | `GMP_DEMO_E2E_URL` | 1 | 0 | 0 |

**Skip reasons**
- **ML (7, none GMP-related):** `hmmlearn` not installed (1); the ML service tests run in their own virtual environment (2); opt-in long glucose evaluations, ensemble, S5 baseline, S5 ground truth and U4 calibration (4; up to 1.5 hours).
- **GMP Backend without ML (30):** tests that need the ML library or the emulator.
- **Flutter (2):** opt-in end-to-end tests that need a running backend URL. One of them was run separately (above).
- **Emulator:** the isolated jar on 127.0.0.1 with demo project ids, never production.

## 4. Workflow verification

| Workflow | Result | Evidence |
|---|---|---|
| Synthetic patient selection | ✅ | End-to-end test (fresh, test runner); headless-Chrome screenshots (earlier today, historical) |
| 7/14/30/90-day generation, 5 plan profiles | ✅ 20/20 plans, 32/32 cases as expected | Fresh independent checker (`verify_generation.py`) |
| Different profiles → different plans | ✅ 7-day meal Jaccard distance 0.24–0.70 between profiles | Same |
| Same-day snack variety | ✅ 0 same-snack days at every duration | Same; 49 variety tests in the ML suite |
| Avoid yesterday (new main meals) | ✅ remaining consecutive repeats are only profile e's own meals (by design) and higher-energy (1 at 30 days, 5 at 90 days) | Same |
| Meal-history priority | ✅ preserved and modified counts identical to 1.2.0 | Variety tests (golden values) |
| Independent validation | ✅ every plan re-validated (V01–V22), 0 hard violations | Fresh checker |
| Nutritional totals | ✅ item, meal and day totals recomputed from USDA values; every slot and daily target met | Fresh checker |
| Persistence and retrieval | ✅ generate → stored → `GET /active` identical; idempotent retry; 409 on a reused request id with different content | Fresh real-HTTP checks: 18/18 valid checks. The 19th is a known mistake in my script's expectation: HTTP strips the trailing space from a header token, so the token is valid |
| Patient isolation | ✅ A never sees B's plan; unknown or malformed tokens → 401 | Same |
| Safe refusals | ✅ milk allergy and vegetarian → `no_candidate_for_slot`; no targets → `targets_missing`; a refusal is never stored | Same |
| Production refuses | ✅ all production registries and approvals empty; production configuration has no registry or policy; demo catalogue not accepted as production; demo app refuses without its flag | Fresh `prod_locks.py` |

## 5. Version compatibility

- **Engine version:** `ENGINE_VERSION = "1.3.0"`. The plan schemas are unchanged: `MEAL_PLAN_SCHEMA_VERSION 1.0.0`; plan content `1.1.0`, with `1.0.0` still accepted. `engine_version` is a free-form field in both the ML and backend contracts.
- **Stored-plan compatibility (fresh, on a scratch copy of the database):**
  - a plan **stored by engine 1.2.0** still loads (200, validation passed, schema 1.1.0) with correct meal names;
  - a new 1.3.0 plan generated into the same store coexists with it, and the 1.2.0 plan stays readable.
- **Meal names:** the template id **and** version must match. Verified fresh (28 names = exactly the plan's templates) and by tests (a version mismatch gives no name). `name_ar` is withheld for unreviewed templates.
- **Flutter:** shows the names, falls back to English in Arabic, and still works with older responses that have no `meal_names` (widget tests).
- **Documentation:** the 1.2.0 results stay labelled "engine 1.2.0" in both evaluation documents; the 1.3.0 results are in separate dated sections.

## 6. Demo isolation

| Claim | Evidence |
|---|---|
| Release builds expose no demo | **Fresh:** release web build **with** `GMP_DEMO=true` → 0 occurrences of `gmp_demo_entry`, `demo-token-`, `GMP demo (debug only)`, `demo-a-standard`, `127.0.0.1:8200`; positive controls present. (Without the flag: historical, from the final verification phase.) |
| Demo tokens cannot authenticate against production | **Fresh:** production app, Firebase not configured → 503 "not configured". With a placeholder project id and the network blocked → **401** "Invalid or expired Firebase ID token" (a demo token is not a JWT) |
| No demo data sent to Firebase or Firestore | **Historical** (final verification, headless Chrome): 0 requests to Auth, Firestore or `dmsa-d5604`. **Structural (fresh read):** the demo app replaces storage with SQLite and the data source with local demo patients |
| No production configuration changed | No configuration file was modified today (fingerprints). `dmsa-d5604` was never contacted. Production locks are empty |

## 7. Documentation protection: `gmp_usda_demo_results.md`

Inspected [demo_gmp_usda.py](../../Downloads/diabetes_ml_dataset/diabetes_ml_dataset/scripts/demo_gmp_usda.py); not executed.

- **What a run produces:** the whole document (title, label, profile list, results table, 30-day pairwise table, sample days for a, b, c and e).
- **Normal run (no `--force`):** it still generates and **prints** the table, but if the file exists it prints "exists - not overwritten" and writes nothing (lines 86–88). **The 1.3.0 history section survives.**
- **With `--force`:** `write_text` replaces the **entire file** (line 90). The "Document history" note, the "Engine 1.3.0 variety update" section and the "engine 1.2.0" heading labels are lost, and the new numbers appear under unlabelled headings, so the history is silently erased.
- **Safest process:**
  1. Never use `--force` on this file.
  2. Run `--out <new file>` (for example `gmp_usda_demo_results_engine_X.md`).
  3. Review it, then add it as a new dated, labelled section or a separate file, keeping the 1.2.0 and 1.3.0 sections intact.
- `gmp_meal_plan_evaluation.md` is hand-written; `evaluate_meal_plans.py` writes only with `--json`.

## 8. Remaining engineering blockers

**None blocking the engineering demo.** Non-blocking limitations:

- **No visible device:** no Android emulator or phone run; the browser verification was headless Chrome.
- **Untranslated names:** no Arabic names for the 25 USDA foods; the 41 template Arabic drafts are unreviewed and withheld.
- **Higher-energy repeats:** 1 at 30 days and 5 at 90 days, caused by too few eligible dinner templates. Under 1.2.0 these repeats were all dinners; the 1.3.0 counts were not broken down by slot.
- **Same food twice a day:** the same food can appear in two main meals of a day (no ingredient-repetition rule).
- **Evaluation script:** `evaluate_meal_plans.py` exits 1 because p05 is refused by the variety pre-check, as documented. This was already true before 1.3.0.
- **End-to-end test:** it assumes a fresh demo database (it fails on a database holding a non-7-day plan).
- **Risk: work is not committed and not backed up.** Nothing is committed (no remote for the ML and GMP repositories; GitHub is not current). The newest backups are:
  - ML: `2026-12-23_pre_usda_demo`;
  - GMP Backend: `2026-12-19_phase9_5`;
  - System Backend: `2026-12-24_pre_flutter_demo`.

  As a result, the **USDA demo and `data/gmp_demo`, engine 1.3.0, the backend demo launcher, `meal_names`, the Flutter demo, the RTL fixes and the updated documents exist only in the working folders.** A verified backup of all three repositories should be made before any other action.

## 9. Production and clinical limitations (separate)

- **Production generation is refused:** no reviewed catalogue, template registry, policy or target-approval method exists, and every approval registry is empty.
- **All demo inputs are synthetic:** patients, targets, policy and test-only templates. The USDA foods are not reviewed for allergens or diets, so the engine fails closed.
- **Household measures are not recommended servings.** No glucose-based personalisation. No insulin, medication or dose advice.
- **No clinical validation** of any kind has been performed, and no clinician has approved any target, portion, template or rule.

## 10. Confirmation

- **No repository file was modified:** all fingerprints, status lists, branches, HEADs and stash counts are identical before and after.
- **Flutter registrant files:** Flutter's test and build tooling rewrote the 7 desktop registrant files, as it does on every run. They were restored byte-for-byte from `DMS_System_Backend_2026-12-18_pre_flutter_phase.zip` and show no change.
- **Pytest:** ran with `-B -p no:cacheprovider`.
- **Builds and databases:** went to the scratch folder only.
- **Not run:** no generator was executed with `--force`, and no document was regenerated.
- **No Git operations:** no commit, push, deploy, reset, clean, stash, discard or branch change.
- **Processes:** all started processes (demo backend, emulator) are stopped.
- **The only new file is this report,** which is outside every repository.

**Final verdict: Engineering complete with minor non-blocking limitations.**
