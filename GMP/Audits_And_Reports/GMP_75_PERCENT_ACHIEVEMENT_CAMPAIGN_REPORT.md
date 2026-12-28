# GMP — 75% Overall Completion Achievement Campaign Report

Date: 2026-12-27
Scope: GMP (Generate My Plan) meal-plan feature: ML package, GMP Backend, patient app, doctor dashboard, governance, production readiness.

All changes are local and uncommitted. There were no commits, pushes, merges, pull requests, remote changes or network Git operations, and no deployment. No approvals were recorded.

---

## 1. Executive summary

| Item | Result |
|---|---|
| Target | ≥ 75% verified overall completion |
| **Achieved** | **≈ 46.5% overall** (previous baseline ≈ 45%) |
| Target met? | **No** |
| Why not | Clinical/governance completion (weight 30%) is still 2.1% because no doctor or project-lead decisions have been made. Production hard gates (weight 10% of overall) are still 0. Engineering alone cannot raise the overall score above about 61%, even at 100% engineering. |
| What was done | Backup/restore tool, verified on SQLite and on the Firestore emulator. Latency and concurrency measured. Patient-app 429 handling and dashboard hold/history prepared as tested patches. Decision workbook and a decision-recording CLI. Exact System Backend dependency closure (3 core DMS files). |
| Regression | ML: 2,888 / 0 / 20. Backend: 1,778 / 0 / 119 (SQLite), 1,882 / 0 / 15 (Firestore emulator). Patched app (scratch copy): 586 / 0 / 4. Patched dashboard (scratch copy): 400 / 0. |

Crossing 75% needs real decisions: roughly 6–7 of the 8 clinical/governance decision groups (section 15).

## 2. Work actually implemented

| # | Work | Where | Verified by |
|---|---|---|---|
| 1 | GMP plan-data **backup / verify / restore** tool. Exports JSONL with a per-document sha256 and a total checksum. Restore is create-only and never overwrites; conflicts are reported. States are restored last. The CLI refuses to overwrite an existing file. | GMP Backend `backend/app/gmp/meal_plans/backup.py` (new) | 7 tests (SQLite); the same tests plus production-engineering tests on the Firestore emulator (24 passed) |
| 2 | Production-engineering tests (rate limit, health, purge, audit log) now also run against the **Firestore emulator**. This covers the purge range+order query on Firestore. | `backend/tests/test_gmp_production_engineering_firestore.py` (new) | Firestore emulator run (in the 1,882 total) |
| 3 | **Decision-recording CLI** for the policy proposal and the category matrix. Dry run by default. `--write` writes the next version plus its audit log to **new** files only. The status stays `candidate`, so nothing is approved. | ML `scripts/apply_review_decisions.py` (new); 1 test added to `tests/test_allergen_labels_and_decisions.py` | 9 / 9 in that module; full ML suite |
| 4 | **PRD-11 latency and concurrency** measurement (in-process demo backend, SQLite, synthetic demo patients) | scratch `campaign/latency.py`, `load.py` | Measured (section 13) |
| 5 | **Patient-app HTTP 429 handling** as a patch: `GmpRateLimited` exception, Retry-After parsing (1–3600 s), Generate/Replace disabled while limited, EN/AR text | `GMP_audits/patches/GMP_PATCH_patient_app_rate_limit.diff` | Flutter analyze clean; 586 passed / 4 skipped / 0 failed on a scratch copy; 6 new tests |
| 6 | **Dashboard hold view / clear / history** as a patch: `gmp-clinician.js` data module; the clear form needs a reference plus confirmation; EN/AR (54 keys each) | `GMP_audits/patches/GMP_PATCH_dashboard_hold_history.diff` | `npm test` 400 passed / 0 failed on a scratch copy; 8 new tests |
| 7 | **System Backend dependency closure** for the GMP files | scratch `campaign/sb_dep_core.json`, `sb_dep_closure.json` | Static import analysis (section 8) |
| 8 | **Decision workbook**: every open clinical/governance decision, with evidence, options, safety and the consequence of no decision | `GMP_audits/GMP_DECISION_WORKBOOK.md` | Document (not counted as implementation) |

Not done in this campaign:
- PL-05 app comparison;
- re-running the authoritative E2E replacement script (last verified in the previous campaign).

## 3. Repository and branch details

| Repository | Branch | HEAD | Status entries (`-uall`) before → after | Staged | Remote |
|---|---|---|---|---|---|
| ML `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `integration/gmp-phase3-replacement-readiness` | `59020ae` | 293 → 294 | 0 | none |
| GMP Backend `Documents\patient_interface` | `integration/gmp-phase3-replacement` | `c5a1ca9` | 102 → 105 | 0 | none |
| System Backend `Documents\DMS_System_Backend` | `main` | `efd1e25` | 110 → 110 (untouched) | 0 | origin (not contacted) |
| ML candidate | `ml-improvements` | `59020ae` | 289 → 289 (untouched) | 0 | none |
| GMP Backend candidate | `gmp-stage1-contracts` | `c5a1ca9` | 96 → 96 (untouched) | 0 | none |
| Shared candidate | `candidate/gmp-shared-baseline` | `b1d2ee2` | 130 → 130 (untouched) | 0 | origin (not contacted) |

There were no branch switches.

## 4. Files added and modified

**ML (authoritative repository):**
- added `scripts/apply_review_decisions.py`;
- modified `tests/test_allergen_labels_and_decisions.py` (one test appended; this file was already untracked from the previous integration).

**GMP Backend (authoritative repository):**
- added `backend/app/gmp/meal_plans/backup.py`;
- added `backend/tests/test_gmp_backup.py`;
- added `backend/tests/test_gmp_production_engineering_firestore.py`.

**Patches (not applied to any active repository).** These live in `Documents\GMP_audits\patches\`:
- `GMP_PATCH_patient_app_rate_limit.diff` + manifest (6 files):
  - `lib/gmp_meal_plan.dart`;
  - `lib/gmp_errors.dart` (new);
  - `lib/gmp_meal_plan_screen.dart`;
  - `lib/gmp_meal_replacement_screen.dart`;
  - `lib/l10n.dart`;
  - `test/gmp_rate_limit_test.dart` (new).
- `GMP_PATCH_dashboard_hold_history.diff` + manifest (10 files):
  - `js/config.js`;
  - `js/data/gmp-clinician.js` (new);
  - `js/ui/clinical-review-ui.js`;
  - `js/pages/review.js`;
  - `js/i18n/en.js`, `js/i18n/ar.js`;
  - `package.json`;
  - `tests/gmp-clinician.test.js` (new);
  - two existing tests updated, because they asserted the "unavailable" notice that the patch replaces.

Both patches pass `git apply --check` against a pristine copy of the shared candidate's `patient_interface/` and `doctor_dashboard/`.

**Documents:**
- `GMP_DECISION_WORKBOOK.md`;
- this report.

## 5. Backup and recovery verification

| Backup | Files | Verification |
|---|---|---|
| `DMS_backups\2026-12-27_2057_pre_75pct_campaign_ml` | 528 | 0 hash mismatches against the source at backup time; taken before any ML change |
| `DMS_backups\2026-12-27_2057_pre_75pct_campaign_gmp_backend` | 596 | 0 hash mismatches; git bundle verify OK |

All earlier backups are preserved.

To recover:
1. Delete the files listed in section 4 (all of them are new untracked files, apart from the one appended test).
2. Or copy the backup folder back.

The new **plan-data** backup tool (item 1) is a separate thing, for Firestore/SQLite GMP data. Restoring from it was verified: a round trip into an empty store, idempotent repeat, tamper detection, damaged-file refusal, and states restored last.

## 6. ML results

- Full suite: **2,888 passed, 0 failed, 20 skipped** (ML `.venv`, 68 min). The recorded baseline is 2,883 / 0 / 20. This campaign added 1 test; the other +4 come from ML files already present before this campaign (the baseline figure was likely taken before the last previous-phase test additions). No test failed.
- New CLI: changes nothing unless `--write` is given. It refuses to overwrite and refuses invalid decisions (e.g. a same-category row), returning exit 1. The output document stays `status: candidate`.
- No catalogue foods, templates, allergen evidence or thresholds were changed or approved.

## 7. Backend results

| Run | Passed | Failed | Skipped |
|---|---|---|---|
| Full suite, SQLite (no emulator) | **1,778** | 0 | 119 (102 + 17 emulator-only) |
| Full suite, local Firestore emulator 127.0.0.1:8085 | **1,882** | 0 | 15 |
| Baselines | 1,771 / 0 / 102 and 1,858 / 0 / 15 | | |

- The emulator was local only, with no production Firebase.
- It was stopped after the run.

## 8. System Backend integration readiness

The 71 GMP files that would need to go into the System Backend depend on DMS files as follows.

**Needed by GMP code itself (3 core):**
- `backend/app/repositories/meal_analysis_repository.py`;
- `backend/app/schemas/time_zone.py`;
- `backend/app/services/patient_time_zone.py`.

**Needed only because the shared `router.py` registers DMS routes (20 more).** That makes 23 in total.

Options for PL-02 (project lead decides):
- **(a)** Integrate the 3 core DMS files with GMP, and keep the router registering only GMP routes until the DMS work lands.
- **(b)** Land the DMS work first as its own separate commits, then GMP on top.
- **(c)** Wait for PL-01 (fetch the newer upstream `b1d2ee2`, 37 commits ahead) and re-run the closure against it.

Nothing has been integrated. The System Backend is untouched. The local `efd1e25` is **not** used as a substitute for upstream.

## 9. Patient-app results

The patch is prepared and tested; it is **not applied** to the active app. It was tested on a scratch copy of the canonical app in the shared candidate, with Flutter 3.44.1 (isolated):

| Check | Result |
|---|---|
| analyze | No issues found |
| full test suite | 586 passed / 4 skipped / 0 failed |
| new tests | 6 |

**Behaviour:**
- On a 429 the app shows "Too many requests, try again in {s} s", or a generic wait text.
- Generate and Replace are disabled until Retry-After passes. The default pause is 10 s when the server sends no usable value.
- The timer is cancelled on dispose.

The older app's chat placeholder was not touched (PL-05 open).

## 10. Doctor-dashboard results

The patch is prepared and tested; it is **not applied**. On a scratch copy, `npm test` gives 400 passed / 0 failed (8 new tests).

**Behaviour:**
- The GMP tab shows the hold (active or none) and the plan history (limit 1–50).
- Clearing needs a written reference (3–200 characters) and a confirmation, and is shown only for an active hold.
- Not-configured and error states are explicit.
- `gmpBaseUrl` is `null` until the real URL is supplied. No production URL was invented.

## 11. End-to-end verification

| Path | This campaign |
|---|---|
| Generate (7/14/30/90 days) → assess → options → confirm, synthetic demo patients | Exercised by the latency/load runs. 0 errors over 24 concurrent requests plus the per-length measurements. |
| Backup → restore on the Firestore emulator | Verified (tests) |
| Rate limit → 429 → app lock-out | Backend tested. App logic tested by unit/widget tests in the scratch copy. **Not** run on the Android emulator this campaign. |
| Dashboard hold/history against the live backend | Unit-tested with an injected fetch. **Not** run against a running backend. |

All data was synthetic. None of it counts as production data.

## 12. Clinical/governance progress

- Prepared the decision workbook. It lists every open decision (GOV-1/2/3/5, D1–D7, FOOD-1/2, AL-0…AL-5, TPL-1, POL-1, CAT-1, GL-1/2/3/4/6, TGT-1) with:
  - the evidence;
  - the options;
  - the safety implication;
  - what happens if no decision is made.
- Built the recording tool (ML CLI) so a real decision can be applied with an audit trail once it exists.
- **No decision was made or recorded.** C stays at **2.1%**.

## 13. Production-readiness progress

**PRD-11 latency** (in-process demo, SQLite, synthetic):

| Operation | Median |
|---|---|
| Generate 14 days | ~204 ms |
| Generate 30 days | 358 ms |
| Generate 90 days | 943 ms |
| Assess (90 days) | 284 ms (max 764 ms) |
| Options (90 days) | 743 ms |
| Confirm (90 days) | 880 ms |

Concurrency: 4 threads × 24 requests, 0 errors, median 476 ms, max 1,428 ms.

These are local figures, not production figures.

| Item | Status |
|---|---|
| PRD-04, PRD-10, PRD-12, PRD-15 | Done earlier |
| PRD-11 | Done locally (this campaign) |
| PRD-07 backups | **Partial.** The tool exists and is verified; platform backups and point-in-time recovery need a deployment target. |
| Hard gates (deploy target, secrets, production URL, monitoring, sign-off) | 0 (they need project-lead decisions) |

Checklist: 5 / 15 complete.

## 14. Remaining blockers

1. **PL-01:** GitHub fetch not authorized, so the upstream baseline cannot be verified.
2. **PL-02:** handling of the DMS dependency files (section 8).
3. **PL-04:** deployment target and production URL.
4. **PL-05:** which patient app is canonical, and what happens to the older app's chat placeholder.
5. **PL-09:** applying the app and dashboard patches to the active repositories.
6. **GOV-1/2:** who the authorized clinical approver is, and how approval is recorded.
7. **Doctor review sessions** for D1–D7, foods, allergens, templates, policy, category matrix, glucose and targets.
8. **Production hard gates** (secrets, monitoring, platform backups, sign-off).

## 15. Updated completion calculations

Formula (fixed): **Overall = E × 0.50 + C × 0.30 + P × 0.20**

| Component | Before | Now | Basis |
|---|---|---|---|
| E (engineering) | 83.7 | **85.0** | Backup tool plus emulator verification, latency evidence, decision CLI. The two patches count only as prepared work, not as integration. |
| C (clinical/governance) | 2.1 | **2.1** | No decisions made |
| P (production) | 13.5 | **16.7** | 0.5 × hard gates 0 + 0.5 × checklist 5/15 (33.3) |
| **Overall** | ≈ 45.1 | **42.50 + 0.63 + 3.34 = 46.5%** | |

**Ceiling without human decisions:** E = 100 and P = 50 (hard gates still 0) give 50 + 0.63 + 10 = **60.6%**. So 75% cannot be reached by engineering alone.

**What crossing 75% needs.** Each of the 8 decision groups in the workbook is worth 3.75 overall points.

| Scenario | E | P | C needed | Decision groups needed |
|---|---|---|---|---|
| Engineering only | 90 | 16.7 | 86.8 points of C (≈ 88.9%) | ≈ 7 of 8 |
| PL decisions unblock integration and staging | 95 | 40 | (75 − 47.5 − 8) / 0.3 = 65% | 6 of 8 (5.03 groups → 6) |
| Also hard gates met | 95 | 70 | (75 − 47.5 − 14) / 0.3 = 45% | 4 of 8 (3.43 groups → 4) |

## 16. Exact decisions and authorizations required

| ID | Who | Decision | Unlocks |
|---|---|---|---|
| PL-01 | Project lead | Authorize a GitHub fetch (read only) of `RandRabba/Graduation-Project-` | A verified upstream baseline |
| PL-02 | Project lead | Choose option (a), (b) or (c) in section 8 | System Backend integration |
| PL-04 | Project lead | Deployment target, production URL, secrets owner | Hard gates, PRD-07 platform backups, `gmpBaseUrl` |
| PL-05 | Project lead | Canonical patient app; what to do with the old chat placeholder | Applying the app patch |
| PL-09 | Project lead | Apply the two patches to the active repositories | Counting the patches as integration (E) |
| GOV-1 / GOV-2 | Project lead + doctor | Named approver and recording method | Every clinical decision |
| D1–D7, FOOD, AL, TPL/POL, CAT, GL, TGT | Doctor | The workbook decisions | C (3.75 overall points per group) |

## 17. Next steps to reach or exceed 75%

1. The project lead decides GOV-1/2 and PL-01/02/04/05/09.
2. Hold doctor sessions using `GMP_DECISION_WORKBOOK.md`. Record each decision with `scripts/apply_review_decisions.py --write` (next-version files plus an audit log), then approve through the existing approval path.
3. Once PL-09 is decided, apply both patches. Verify the app on the Android emulator and the dashboard against a running backend.
4. Once PL-02 is decided, integrate the System Backend files. Re-run all suites.
5. Once PL-04 is decided, set up staging, platform backups and monitoring, and repeat the PRD-11 measurement on staging.
6. Recalculate. With about 6 decision groups plus steps 3–5, overall reaches about 75–77%.
