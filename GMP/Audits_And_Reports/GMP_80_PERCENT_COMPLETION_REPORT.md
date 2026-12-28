# GMP — 80% Completion Campaign Report

Date: 2026-12-27. All changes are local and uncommitted.
- No commits, pushes, merges, fetches, remote changes or deployments.
- No approvals recorded.
- Synthetic data only.

## 1. Result

| | Start | **Final (verified)** |
|---|---|---|
| Engineering (E) | 85.0 | **85.7** |
| Clinical / governance (C) | 2.1 | **2.1** |
| Production readiness (P) | 16.7 | **16.7** |
| **Overall = 0.5E + 0.3C + 0.2P** | 46.5% | **42.85 + 0.63 + 3.34 = 46.8%** |

**80% was not reached** (Condition B: genuine external blocker).

The work in this campaign is real and tested. But 70% of the remaining distance sits in two places:
- **C:** decisions only the doctor and the project lead can make;
- **P:** the hard gates and the checklist items that need a real staging/production environment.

**Without those decisions, the ceiling is E 100 → 50 + 0.63 + 10 = 60.6%.**

## 2. Work implemented and verified in this campaign

| ID | Workstream | Change | Files | Evidence |
|---|---|---|---|---|
| W1 | E: backup / recovery | **Consistent export while the service runs.** State revisions (commit points) are read first. | `backend/app/gmp/meal_plans/backup.py` | test `test_an_export_reads_the_commit_points_first` |
| W2 | E | **All-or-nothing restore.** The whole file is checked first; with any conflict nothing is written. Previously a conflicting header could still be followed by its state. | same | `test_with_any_conflict_a_restore_writes_nothing` |
| W3 | E | **Interrupted restore** is completed by re-running it. No plan becomes visible after a crash. | same | `test_an_interrupted_restore_is_completed_by_running_it_again` |
| W4 | E | **Dangling-reference check.** A backup whose state names a plan without its header or all its days is refused. | same | `test_a_backup_with_a_dangling_plan_reference_is_refused[header/day]` |
| W5 | E | `backup check <file>`: a dry run against the target, which writes nothing | same | `test_the_check_command_reports_and_writes_nothing` |
| W6 | H: configuration | **Start-up preflight** `python -m app.gmp.meal_plans.preflight`. It checks: demo mode off; Firebase project and credentials file; System Backend URL (https, non-local); service secret (≥ 32 characters, distinct from other keys); rate limits on and parseable; Firestore timeout; CORS (no `*`, https, real origins, regex); pinned inputs (path + SHA-256 pairs, file exists, hash matches). Secret values are never printed. | `backend/app/gmp/meal_plans/preflight.py` (new) | 22 tests in `backend/tests/test_gmp_preflight.py` (new) |
| W7 | H: CORS | **Bug fixed.** Browsers could not read `Retry-After` on a 429 (header not exposed), so the dashboard and the web app would not know how long to wait. Now `expose_headers=["Retry-After"]`. | `backend/app/main.py` | `test_browsers_can_read_retry_after_on_a_cors_response` |
| W8 | H: docs | Preflight and backup commands; three new runbook rows | `backend/DEPLOYMENT.md`, `backend/RUNBOOK.md` | — |
| W9 | F: load | Extended controlled load and failure test (S1–S7, below) | scratch `campaign/load2.py`, `load3.py` | results below |
| W10 | B: patient app (patch) | Wait / error message is a **screen-reader live region**. More tests: pause duration (server value or 10 s default; none for other errors); no timer left after leaving the screen while paused. A deprecated test matcher replaced. | `patches\GMP_PATCH_patient_app_rate_limit_v2.diff` (6 files) | analyze: no issues; full suite **588 passed / 4 skipped / 0 failed** |
| W11 | C: dashboard (patch) | **Contract test against REAL backend responses**, captured from the backend's own fixtures (hold none / active / after clear, history with a replacement, 403 not-linked, 422 empty reference). Checks every field the view reads, and that each real enum value has English and Arabic text. | `patches\GMP_PATCH_dashboard_hold_history_v2.diff` (12 files) | full suite **405 passed / 0 failed** |
| W12 | G: governance tooling | Decision CLI tested on the **policy** path too: next version + audit file; test identities refused; status stays `candidate` | ML `tests/test_allergen_labels_and_decisions.py` | 10 / 10 in the module |
| W13 | A: ML | **The unexplained +5 ML tests is resolved.** `scripts/apply_review_decisions.py` is picked up by 4 parametrized repository-guard tests, plus the 1 new CLI test. The new script passes all 4 guards. | — | collection diff against the pre-campaign backup (exact test ids recorded) |
| W14 | Task C: E2E | Full replacement E2E **re-run** against the authoritative backend (demo mode, real HTTP), plus a companion script | scratch `e2e80/` | section 6 |
| W15 | Task A | PL-05 app comparison | `GMP_PL05_PATIENT_APP_COMPARISON.md` | file-level evidence |

Both v2 patches pass `git apply --check` against a pristine base copy. After applying, all 18 files equal the tested working copies (8 of them differ only in line endings, because this machine's Git has `core.autocrlf=true`). The original v1 patch files are kept unchanged.

## 3. Load and failure results (in-process, SQLite, one process, synthetic; NOT a production capacity claim)

| Scenario | Result |
|---|---|
| S1 concurrency, 4 / 8 / 16 threads (30-day generation + 3 assessments each) | p50 434 / 407 / 504 ms. p95 2.4 / 4.7 / 9.3 s. Throughput 3.4 / 4.2 / 3.9 req/s. 409s are concurrent requests of the same patient (optimistic concurrency, expected). At 16 threads, **5 × 503 `retry_later`**: SQLite write contention, the fail-safe answer. Generation is CPU-bound in one Python process, so the p95 grows with threads. Production needs several instances, and Firestore instead of a single SQLite file. |
| S2 20 sequential replacements on a 90-day plan | 19 confirmed, 1 options request refused 422. Confirm p50 1,411 ms (first 5) vs 1,384 ms (last 5): **no growth** with versions. Exactly 1 active version. |
| S3 8 threads confirm the same assessment | **1 × 201 replaced, 7 × 200 refused**; 1 active version |
| S4 burst of 15 plan requests, limit generate=10/60 | 10 × 201, 5 × 429, all with Retry-After; another patient unaffected (201) |
| S5 invalid requests (no / bad token, empty / bad body, bad duration / time zone, unknown plan, bad assessment, day out of range) | 401 / 422 / 404 only; **no 5xx** |
| S6 store slowed by 30 ms per operation | generate 30 days 1,843 ms (201); read active 304 ms (200) |
| S7 store outage raised as `StoreUnavailable` | generate **503 `retry_later`**, read **503**. After recovery the same request id gives 201, and read gives 200. (A first run with a bare `TimeoutError` gave 500. That came from the test wrapper: the real store raises `StoreError` types.) |

## 4. Test results (executed in this campaign)

| Suite | Passed | Failed | Skipped | Previous |
|---|---|---|---|---|
| ML (full, ML `.venv`) | **2,889** | 0 | 20 | 2,888 / 0 / 20 (+1 policy CLI test) |
| GMP Backend, SQLite | **1,806** | 0 | 125 | 1,778 / 0 / 119 (+22 preflight, +6 backup; +6 skips = emulator copies of the backup tests) |
| GMP Backend, Firestore emulator | **1,916** | 0 | 15 | 1,882 / 0 / 15 |
| Patient app, patched scratch copy (Flutter 3.44.1) | **588** | 0 | 4 | 586 / 0 / 4 |
| Doctor dashboard, patched scratch copy | **405** | 0 | 0 | 400 / 0 |
| E2E (authoritative backend, demo, HTTP) | all checks as expected | — | — | section 6 |

## 5. Status by area

- **ML:** unchanged apart from one added test. Synthetic results are not clinical validation.
- **Backend:** W1–W8 in the authoritative repository (uncommitted).
- **Patient app:** patch v2 tested in isolation; **not applied** (PL-09). The PL-05 comparison is ready.
- **Android:** an APK of the patched copy was built and installed on the emulator. **Launching it was blocked by the session's permission system, so the on-device 429 check was NOT executed.** The emulator, the demo backend, Gradle and adb were then stopped.
- **Dashboard:** patch v2 tested in isolation; **not applied** (PL-09). The contract test proves it matches the real backend.
- **System Backend:** no change. A trial integration on the local `efd1e25` copy was **deliberately not done**: it is 37 commits behind upstream, and integrating against an unverified baseline is forbidden. The dependency analysis (3 core + 20 router-only DMS files) and the PL-02 options are in the 75% report, section 8.
- **Clinical / governance:** recording tooling verified on both document types. No decision received, none recorded.
- **Production:** checklist still **5 / 15**:
  - PRD-01 configuration is now validated by the preflight, but there are no production values yet.
  - PRD-07: backup tool hardened, but no platform backups.
  - PRD-09: emulator only, no physical device.

  Hard gates: **0 / 6**.

## 6. End-to-end evidence (authoritative backend, demo mode, real HTTP)

| Check | Result |
|---|---|
| Plan generation | 201, validated, 23 checks |
| Meal list | 41 meals, 32 of another category |
| Cross-category without a rule | refused `category_rule_missing` |
| Too much carbohydrate | refused with numbers (47.75 g vs 45 g) |
| Suitable assessment | portion 0.7, item amounts, meal and day totals, checks |
| Client-sent nutrient values | 422 |
| Confirmation | 201. **Exactly one meal changed** (day 2 breakfast); new version active, old version superseded and still readable |
| Idempotent replay | 200 |
| Old assessment after revision | refused `assessment_invalid` |
| Concurrent confirmation (6 HTTP clients) | 1 winner, 5 refused |
| Fabricated / malformed assessment id | refused / 422 |
| Patient isolation | another patient's assessment refused; another patient's plan 404 |
| Milk-allergic synthetic patient | refused (allergen data unreviewed: fail safe); no milk food saved |

The 5-minute expiry is covered by backend tests (clock-controlled), not by this live run.

## 7. Calculation and what 80% needs

E components (fixed weights, as in the earlier reports):

| Component | Weight | Done | Points |
|---|---|---|---|
| Engine + validator | 14 | 100% | 14.0 |
| GMP Backend core | 12 | 100% | 12.0 |
| Meal replacement | 7 | 97% | 6.79 |
| System Backend integration | 9 | 85% | 7.65 |
| Patient app | 8 | 97% | 7.76 |
| Doctor dashboard | 8 | 75% | 6.0 |
| Catalogue / allergen / template / policy / category machinery | 16 | 98% | 15.68 |
| Security, authorization, concurrency | 6 | 98% | 5.88 |
| Consolidation | 8 | 24% | 1.95 |
| Production engineering | 8 | 75% | 6.0 |
| Realistic end-to-end | 4 | 50% | 2.0 |
| **Total** | 100 | | **85.71** |

The patches are not counted as integration. Production engineering 75% covers: backup hardening, preflight, CORS fix, load and failure characterisation; no deployment or monitoring platform. End-to-end 50%: E2E re-run plus the contract test; no staging.

**Overall = 0.5 × 85.7 + 0.3 × 2.1 + 0.2 × 16.7 = 46.8%.**

To reach 80%. Each decision group adds 12.5 points of C, i.e. 3.75 overall.

| Scenario | E | P | C needed | Decision groups |
|---|---|---|---|---|
| Patches applied + System Backend integrated, staging exists, hard gates met | 95 | 70 | (80 − 47.5 − 14) / 0.3 = 61.7% | **5 of 8** |
| Same, but full production checklist | 98 | 100 | (80 − 49 − 20) / 0.3 = 36.7% | 3 of 8 |
| No decisions | 100 | 50 | — | impossible (max 60.6%) |

## 8. Human decisions required (exact)

| ID | Who | Decision | Unblocks / score effect |
|---|---|---|---|
| GOV-1 / GOV-2 | Project lead + doctor | Named approver; how approvals are recorded | every C decision |
| Doctor groups (workbook A–H) | Doctor | D1–D7, FOOD, AL, TPL/POL, CAT, GL, TGT | +3.75 overall each |
| PL-01 | Project lead | Read-only fetch of the upstream repository | verified baseline for the System Backend and app |
| PL-02 | Project lead | Option (a) / (b) / (c) for the DMS files | System Backend integration (E, up to +0.7) |
| PL-05 | Project lead | Canonical app (recommendation: A, see the comparison) | app patch target |
| PL-09 | Project lead | Apply the v2 patches | app + dashboard E (up to +1.2), consolidation |
| PL-04 / PL-10 | Project lead | Hosting, staging project, URLs, secret owner | PRD-01/02/03/07/08, hard gates (P) |
| EXT-04 | Team | A physical Android device | PRD-09 |

## 9. What resumes immediately after each decision

- **PL-09:** apply both v2 patches with `git apply`, re-run the app and dashboard suites, and do the Android 429 check (the APK recipe is in section 5).
- **PL-01 + PL-02:** fetch, recompute the dependency closure on upstream, integrate, run all suites.
- **PL-04 / PL-10:** run the preflight in staging, deploy the indexes, schedule the jobs, platform backups, staging E2E.
- **A doctor decision:** record it with `scripts/apply_review_decisions.py … --write`, verify, then approve through the documented path.
