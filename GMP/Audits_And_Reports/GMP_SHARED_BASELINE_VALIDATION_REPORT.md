# Shared baseline candidate — final validation report

Date: 2026-12-26 · Candidate `Documents\DMS_shared_baseline_candidate`, branch `candidate/gmp-shared-baseline` · **0 commits; nothing pushed, deployed or synchronised.**

## 1. Verdict

**The candidate is validated.** With real dependencies (no import stand-ins):
- every test that passes on GitHub `main` also passes on the candidate;
- every local feature test passes;
- the GMP ↔ DMS integration passes;
- release builds keep the GMP demo isolated.

**No candidate regression was found.** The only non-passing results come from:
- your Bahrain-file exclusion, which is expected;
- one pre-existing flaky emulator test, which also fails on the active local DMS.

It is ready for your review before any synchronisation.

## 2. What was done (items 1 and 2, plus your decisions)

| Item | Result |
|---|---|
| Isolated Python environment | `backend\.venv` inside the candidate (git-ignored), from the same Python 3.14.3 base. It reproduces the active DMS environment's **66 packages at identical versions** (from its `pip freeze`, read-only) **plus exactly** `reportlab 4.5.1`, `arabic-reshaper 3.1.0`, `python-bidi 0.6.12`. Nothing was installed into the active DMS environment |
| Isolated Flutter packages | `pub get --enforce-lockfile` downloaded the 23 missing locked packages into the **isolated** pub cache (session scratch). All 91 locked packages are now present at the lockfile versions |
| SDK font gap (found during testing) | 3 GitHub layout tests need Roboto font files that the isolated Flutter SDK lacks. Copied (not downloaded) `roboto-regular/medium/bold.ttf` from your existing Flutter 3.38.5 installation into the **scratch** SDK cache; same SHA-256 |
| **Decision: Bahrain database excluded** | the candidate's copy of `backend/data/bahrain_food_database.json` was moved to scratch (`validate\excluded_from_candidate\`). The original in the active DMS is untouched (same SHA-256 `8d63f77c…`). The candidate now has 91 new files |
| **Decision: separate weight sources** | no change needed. GMP's bundle reads height and weight **only** from Phase 10B `gmpMeasurements` (`patient_info_repository.py`); GitHub's `patients/{pid}/weights` is never read by the GMP services. See the note in section 6 |
| **Decision: doctor-alert commit excluded** | commit `7040630` (`feature/doctor-sees-deleted-alerts`) is **not** in the candidate's history |

## 3. Backend results (candidate `.venv`, real dependencies, local Firestore emulator)

| Run | Passed | Failed | Errors | Skipped | Classification |
|---|---|---|---|---|---|
| **(a) Candidate as decided** (no Bahrain file) | 1,153 | 3 | 212 | 0 | 212 errors + 2 failures: **"Bahrain dataset cannot be read: no such file"**, the expected effect of the exclusion (7 meal-analysis / nutrition test files; the loader fails closed). 1 failure: the flaky concurrency test (below) |
| **(b) The same 7 Bahrain-dependent files** with `BAHRAIN_FCT_PATH` pointing read-only at the original file | **287** | 0 | 0 | 0 | proves the merged meal-analysis code is correct |
| **(c) Untouched GitHub `main`** (same environment) | **449** | 0 | 0 | 0 | upstream baseline. Its 16 PDF-report tests pass with the real libraries |
| **(d) Candidate, full suite** (original Bahrain file read-only, emulator, contract paths set) | **1,368** | 0 | 0 | 0 | — |
| Comparison by test ID, (c) against (d) | **every upstream test passes on the candidate**; 919 additional candidate-only tests (local work) | | | | — |
| Firestore rules (emulator) | **35** | 0 | | | — |
| **GMP ↔ DMS harness** (the unmodified `run_dms_integration.py`, `--dms-dir` = candidate backend, using its `.venv`) | **15** | 0 | | | DMS instance confirmed running from the candidate folder |

**The flaky test:** `test_gmp_data_firestore::test_concurrent_reuse_of_one_assertion_is_accepted_once`.
- **What it does:** 5 threads race to reuse one service token against the emulator.
- **Why it's flaky:** the emulator sometimes answers `ABORTED: Transaction lock timeout`, so one thread raises before recording its status.
- **Reruns:** candidate 5/5 pass; **active local DMS 2/5 fail**; identical test file in both trees.
- **Classification:** pre-existing test fragility (the code still fails safe: never a second acceptance), **not** a candidate regression.

## 4. Flutter results (candidate)

| Check | Result |
|---|---|
| `flutter analyze` | **No issues found** |
| `flutter test` (complete, after the font fix) | **568 passed, 0 failed, 3 skipped** (opt-in end-to-end tests, run separately below) |
| Untouched GitHub `main`, `flutter test` | **497 passed**. The 3 layout files failed there too before the font fix (identical setup error), then **107/107 passed on both** |
| Opt-in GMP demo end-to-end (isolated GMP demo backend) | **1 passed** |
| Opt-in patient-information end-to-end, against a local DMS test instance started **from the candidate** (in-memory store, test tokens, no Firebase) | **3 passed** |
| `flutter build web --release` (no flag) | ✅. Demo strings: 0. Positive controls: `pi_tile`, `gmp_meal_name_` (local), `help_emergency_title` (GitHub) present |
| `flutter build web --release --dart-define=GMP_DEMO=true` | ✅. **Demo strings: 0** (debug-only guard holds) |
| `flutter build web --debug --dart-define=GMP_DEMO=true` | ✅. Demo entry present, as intended. This also confirms the relocated demo button compiles in `LoginScreen` |
| Tracked files rewritten by the tooling | the usual 7 desktop plugin registrants, **restored**; all 213 tracked Flutter files are identical to the reviewed state |

Not run: Android or iOS builds (Android SDK licences are not accepted on this machine; unchanged from earlier phases).

## 5. Upstream issues versus candidate regressions

| Result | Category |
|---|---|
| 16 PDF-report tests (earlier, under the import stand-in) | **resolved**: they pass with the real libraries, on both GitHub `main` and the candidate |
| 3 Flutter layout tests (before the font fix) | **environment** (incomplete isolated SDK), identical on GitHub `main`; resolved by copying the fonts |
| 212 errors + 2 failures without the Bahrain file | **decision consequence** (licence exclusion); the code passes when the file is supplied (287/287) |
| Concurrency emulator test | **pre-existing flakiness** (also fails on the active local DMS) |
| **Candidate regressions** | **none** |

## 6. Remaining items for your review

1. **Meal analysis without the Bahrain file:**
   - the candidate's meal-analysis feature and its 7 test files need the database;
   - in the shared baseline, that feature will fail closed until the licence is verified, or until a different, licensed source is configured;
   - its tests will error rather than skip. Decide whether to mark them to skip when the file is absent; that would be a code change, not done.
2. **Measurement "approval status":**
   - Phase 10B measurements carry **provenance** (`patient_reported` / `clinician_recorded`, with date and recorder), and GMP receives that source;
   - there is **no approval workflow for measurements** in Phase 10B (only for nutrition targets), and GMP currently treats height and weight as optional unless a policy requires them;
   - if "according to its approval status" means a reviewed / approved state for measurements, that is new scope and needs a decision. Nothing was changed.
3. **The flaky emulator concurrency test** could be made robust (retry or tolerate an emulator `ABORTED`). Not changed.
4. **GitHub's new rules** (`weights`, notification deletion) still have no emulator tests.
5. **`PUSH_NOTIFICATIONS` defaults to `True`** (GitHub). Deployment review.
6. **Synchronisation** (commit, push or pull request) only with your approval.

## 7. Protection

- **Active repositories untouched:** DMS (`main`@`efd1e25`), GMP Backend (`gmp-stage1-contracts`@`c5a1ca9`) and ML (`ml-improvements`@`59020ae`) have identical status lists and content fingerprints.
- **Backups:** 155 files; nothing overwritten. The pre-integration backup `2026-12-26_pre_shared_baseline` is intact.
- **Processes:** all test processes (emulator, DMS test instances, GMP demo backend) are stopped.
- **No Git operations:** no commit, push, deploy, pull, merge, reset, clean or stash anywhere. No branch switched in any active repository.
