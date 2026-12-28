# GMP — Final Engineering Completion Campaign: Report

**Date:** 27 December 2026 · **Status:** campaign finished as far as it can go without human decisions; waiting for
Rand's review

Nothing was committed, pushed, merged, fetched or deployed. No remote was changed, no candidate copy was modified, no
real patient data was used and no clinical data or approval was created. All new work is **uncommitted** on the
integration branches of the authoritative repositories.

---

## 1. Executive summary

- **GMP Backend integrated into its authoritative repository** (B1–B3, 8 files). The 22 / 23 validator-check
  incompatibility is resolved by the approved B3 test update; the 23-check validator is unchanged.
  - Full suite: **1,771 passed, 0 failed, 102 skipped**.
  - With the local Firestore emulator: **1,858 passed, 0 failed, 15 skipped**. This is the first emulator run since 18 Dec, and it now covers the replacement storage.
- **Production engineering added and tested** in the GMP Backend: per-user rate limiting, assessment retention purge, doctor read-only hold and plan / replacement-history endpoints, GMP health check, request and audit logs without patient data, Firestore schema documentation, a deployment guide, a container definition (not built) and a runbook.
- **ML infrastructure added and tested:** product-label allergen import (format, validation, conversion; no data), and a decision recorder with versioning and audit history for the policy proposal and the category matrix.
  - Full ML suite: **2,883 passed, 0 failed, 20 skipped**.
- **Android emulator verification of the replacement screen: PASSED.** Real app (debug demo build) against the authoritative backend.
  - Flow: 7-day plan → replace → cross-category refusal → checked alternative → confirm → exactly one meal changed, new version active, old version superseded, history shown.
  - No physical device was available.
- **End-to-end on the authoritative repositories (real HTTP):** every replacement check passed, with results identical to the candidate run.
- **Reviews completed:**
  - all 17 hand-merged System Backend files were re-reviewed: 17 / 17 preserve the active work;
  - the missing glucose-classification review package was written;
  - a consolidated decision register was written.
- **Blocked, not done:**
  - System Backend, doctor-dashboard UI and patient-app integration (they need the authorized GitHub fetch, PL-01);
  - every clinical approval;
  - deployment.
- **Overall GMP completion: about 45%** (section 17). Engineering is **about 84%**; clinical / governance decisions are **about 2%**; production readiness is **0 of 6 gates**. 90% overall is not reachable without the doctor's and the project lead's decisions; no amount of engineering can substitute for them.

---

## 2. Starting repository state (verified before any change)

| Repository | Branch | HEAD | Status entries |
|---|---|---|---|
| ML (authoritative) | `integration/gmp-phase3-replacement-readiness` | `59020ae` | 289 (incl. the 34 integrated files, verified intact by SHA-256) |
| GMP Backend (authoritative, `Documents\patient_interface`) | `gmp-stage1-contracts` | `c5a1ca9` | 93 |
| System Backend (`Documents\DMS_System_Backend`) | `main` | `efd1e25` | 110 |
| ML candidate / GMP Backend candidate / shared candidate | — | `59020ae` / `c5a1ca9` / `b1d2ee2` | 289 / 96 / 130 |

Nothing was staged in any repository.

## 3. Completed integration groups

| Group | Repository | Files | Result |
|---|---|---|---|
| M1–M6 (previous phase) | ML | 34 | unchanged, intact |
| **B1–B3 (this campaign)** | GMP Backend | 8 (3 new, 5 modified) | transferred byte-identical, pre-flight and post-checks clean, 0 files outside the manifest |
| S0–S5 | System Backend monorepo | 130 + 242 upstream | **BLOCKED**: needs the GitHub fetch (PL-01). Preparation done (section 16) |

**Before B1–B3:**
- Backup `DMS_backups\2026-12-27_1947_pre_gmp_backend_integration_b1_b3` (worktree zip of 586 files + manifest + git bundle, `bundle verify` OK, 0 hash mismatches).
- The incompatibility was **proven first**: the active `test_gmp_demo` failed with "23 == 22" against the integrated ML library.

## 4. Files changed per repository (relative to the pre-change backups)

**GMP Backend (`Documents\patient_interface`, branch `integration/gmp-phase3-replacement`)**

| File | Change | Why |
|---|---|---|
| `backend/app/gmp/meal_plans/library.py` | B1 | expose replacement + category rules |
| `backend/app/gmp/meal_plans/orchestrator.py` | B1 | pinned production config + category rules |
| `backend/app/gmp/meal_plans/plan_store.py` | B2 + campaign | assessment collection + `purge_expired_assessments` |
| `backend/app/gmp/meal_plans/replacements.py` | B2 (new) | replacement workflow |
| `backend/app/routers/gmp_meal_plans.py` | B2 + campaign | replacement endpoints; rate limits; doctor hold / history views; purge; `/gmp/health`; audit logs |
| `backend/tests/test_gmp_demo.py` | B3 | check count 23 |
| `backend/tests/test_gmp_meal_replacement.py` | B3 (new) | replacement tests |
| `backend/tests/test_gmp_phase3_production_config.py` | B3 (new) | production-config tests |
| `backend/app/gmp/meal_plans/rate_limit.py` | new | sliding-window per-user limiter |
| `backend/app/gmp/meal_plans/service_auth.py` | modified | purpose `gmp.assessment_purge` |
| `backend/app/main.py` | modified | `/gmp` request log (route template, status, ms only) |
| `backend/tests/conftest.py` | modified | functional suites opt out of rate limiting explicitly (`DMS_GMP_RATE_LIMITS=off`) |
| `backend/tests/test_gmp_production_engineering.py` | new | 9 tests |
| `backend/app/gmp/meal_plans/FIRESTORE.md` | modified | replacement collection, retention, rules, re-verification |
| `backend/DEPLOYMENT.md`, `backend/RUNBOOK.md`, `backend/Dockerfile` | new | operations (no deployment) |

**ML (`Downloads\diabetes_ml_dataset\diabetes_ml_dataset`, branch `integration/gmp-phase3-replacement-readiness`)**

| File | Change |
|---|---|
| `dms_ml/meal_plan/allergen_label_import.py` | new |
| `dms_ml/meal_plan/review_decisions.py` | new |
| `tests/test_allergen_labels_and_decisions.py` | new (8 tests) |
| `data/allergen_evidence/LABEL_CAPTURE_TEMPLATE.json` | new: template, not data (placeholders fail validation by design) |
| `dms_ml/meal_plan/__init__.py` | module list |

Backup before these: `DMS_backups\2026-12-27_*_ml_before_campaign_additions` (524 files, 0 mismatches).

**Documents (`GMP_audits`):**
- `GMP_GLUCOSE_CLASSIFICATION_REVIEW_PACKAGE.md`
- `GMP_DECISION_REGISTER.md`
- this report.

**Not changed:** System Backend, all three candidates, all backups, the Doctor Approval Package and tracker, all clinical data.

## 5. Engineering tasks completed (with evidence)

| Task (audit id) | Evidence |
|---|---|
| ENG-01 (part): ML + GMP Backend in authoritative repos | integration branches; suites green |
| GMP Backend ↔ 23-check validator compatibility | failing-before / passing-after evidence |
| ENG-02 (backend part): doctor hold view | `GET /gmp/clinician/patients/{uid}/hold`; linked-doctor only; 401 / 403 tests; audit log |
| Doctor plan / replacement history view (backend part) | `GET /gmp/clinician/patients/{uid}/plans/history`; tests |
| ENG-07 assessment retention | `purge_expired_assessments` + `POST /gmp/internal/assessments/purge` (single-use service assertion); tests |
| ENG-08 / PRD-12 rate limiting | limiter + 429 / Retry-After; unit + API tests; **observed live**: a bulk run on the real server got 429 Retry-After 28 |
| ENG-09 / PRD-05 (part) logging | request log + audit log, pseudonymous ids; test proves no uid or token in the log lines |
| Health check | `/gmp/health` (no secrets; reports whether approved inputs are configured) |
| PRD-03 (docs) | FIRESTORE.md updated; GMP collections server-only confirmed |
| PRD-10 Firestore emulator re-run | 1,858 passed with the emulator |
| PRD-09 Android (emulator) | section 8 |
| ENG-12 (infrastructure) | label import + validation + conflict detection, tests (no data: EXT-01) |
| Policy / category versioning and audit history | `review_decisions.py`; decisions bump the version and log who / when / old / new; approval is a separate explicit step; approved documents are frozen; test identities refused in production |
| R2: re-review of the 17 hand-merges | 15 keep every active line; `router.py` import is a superset (adds upstream `dashboard`, `devices`, `reports`); `gmp_meal_plan_screen.dart`'s 5 differing lines are the intended replacement extensions. **17 / 17 preserve active work** |
| Glucose review package (missing before) | `GMP_GLUCOSE_CLASSIFICATION_REVIEW_PACKAGE.md` (interfaces, data contract, GL-1 … GL-7; no threshold proposed) |

## 6. Remaining engineering tasks

| Task | Status | Blocked by |
|---|---|---|
| S0–S5 System Backend, dashboard and patient-app integration | BLOCKED | PL-01 (GitHub fetch) |
| Dashboard UI for hold view / clear and history (backend APIs exist now) | BLOCKED | the dashboard lives in the System Backend monorepo (PL-01) |
| Allergy-reject API + UI, section-history API | BLOCKED | System Backend (PL-01) |
| ENG-05 optional main meals in the System Backend | BLOCKED | GOV-5, PL-01 |
| ENG-06 glucose ingestion | BLOCKED | GL-1, PL-12 |
| ENG-10 activation (pinning approved inputs, reviewer) | BLOCKED | clinical approvals, GOV-1 |
| ENG-11 evidence → food reviews | BLOCKED | AL decisions, GOV-1 |
| Monitoring platform / alerting, index deployment, backups, staging | BLOCKED | PL-07, PL-10, PL-13 |
| Container build | not run | no Docker on this machine; the Dockerfile is unverified |
| Shared (multi-instance) rate limiter | open | depends on hosting |

## 7. Test results

| Component | Result | Previous baseline | Difference explained |
|---|---|---|---|
| ML full (authoritative, ML `.venv`) | **2,883 passed, 0 failed, 20 skipped** | 2,867 / 0 / 20 | +8 new tests, +8 repository-wide checks over the 2 new modules |
| GMP Backend full (authoritative ML on PYTHONPATH) | **1,771 passed, 0 failed, 102 skipped** | 1,762 / 0 / 102 | +9 new tests |
| GMP Backend + local Firestore emulator | **1,858 passed, 0 failed, 15 skipped** | 100 emulator passed (18 Dec, smaller suite) | the 87 emulator tests now run; 15 skipped = opt-in GMP↔System Backend harness tests |
| Flutter | not re-run: no Dart code changed; last run 580 / 0 / 3 | 580 / 0 / 3 | — |
| System Backend / dashboard | not re-run: not changed (blocked) | 1,360 / 0 / 8 and 392 / 392 | — |

## 8. End-to-end results

**Authoritative backend, real HTTP** (demo launcher, synthetic data, localhost; `DMS_GMP_RATE_LIMITS=assess=300/60` for this bulk script only):

| Check | Result |
|---|---|
| Milk-allergic patient | refused (`no_candidate_for_slot`; all foods allergen-unknown) |
| Standard patient | 7-day plan 201, validated, 23 checks |
| Cross-category meal | `category_rule_missing` |
| High-carbohydrate meal | refused with "47.75 g … Approved maximum: 45 g" |
| Client-sent values | 422 |
| Confirm | 201, validated, exactly [(2, breakfast)] changed |
| History | v2 active `patient_meal_replacement`, v1 superseded |
| Replay | 200 |
| Old assessment / another patient | refused |

**Android emulator** (`Medium_Phone_API_36.1`, read-only AVD, DNS blocked, debug demo APK built from a scratch copy of the candidate app, authoritative backend at 10.0.2.2:8200):
- **Plan:** 7-day plan generated and validated ("Checked"); a Replace button on today's meals.
- **Replacement screen:** 3 checked suggestions with energy / carbohydrates, and the catalogue list with an "Usually for another meal time" marker.
- **Cross-category meal:** "Does not fit your plan", with:
  - the reasons "No approved rule allows this kind of meal at this meal time" and the variety limit;
  - the full portion (grams) and the nutrition table with target ranges;
  - the day totals, the fibre note, and alternatives.
- **Alternative:** "Fits your plan" → **Replace with this meal** → "The meal was replaced. The rest of your plan is unchanged."; "Replaced at your request" badge; history "Meal replaced at your request" (Active).
- **API cross-check:** 2 versions; exactly one meal changed (day 1 breakfast); the new plan validated with 23 checks.
- **Screenshots:** `scratchpad\campaign\android_shots\r01…r13`.

**Covered by automated tests rather than run by hand** (backend / ML suites):
- unknown allergens, missing values;
- expired and invalidated assessments (patient data, plan, catalogue, rules, hold);
- concurrent confirmations;
- invalid / foreign ids, unauthorized requests;
- critical readings → one regeneration → hold → clearance;
- failed regeneration, storage failures.

**Not run:** a real staging environment (none exists), real Firebase authentication, a physical device.

## 9. Security and clinical-safety findings

- No safety check was removed or weakened:
  - production registries are all still empty;
  - candidate data stay `candidate`;
  - validator V01–V23 are unchanged;
  - the 22 policy settings are still undecided;
  - the 30 matrix cells are still undecided;
  - no fibre target was introduced.
- New protections:
  - per-user rate limits;
  - retention clean-up;
  - single-use service assertion for the purge job;
  - linked-doctor authorization on both new doctor views (tested 401 / 403);
  - logs carry route templates and pseudonymous ids only (tested).
- **Finding:** the in-memory rate limiter is per instance. A gateway-level limiter is needed for multiple instances (documented).

## 10. Production engineering status

| Area | Status |
|---|---|
| Implemented and tested | health check, request / audit logging, rate limiting, retention purge, server-side authorization, input validation (ids-only bodies) |
| Documented, not executed | deployment guide, container file, runbook, environment variables, scheduled jobs, rollback |
| Not done (decisions / external) | hosting, staging, index deployment, monitoring platform, backups, secret distribution |

## 11. Clinical decisions pending

D1–D7; FOOD-1 / FOOD-2; AL-0 … AL-3, AL-5; TPL-1; POL-1; CAT-1; GL-1 … GL-4, GL-6; TGT-1. Full list with packages: `GMP_DECISION_REGISTER.md`.

## 12. Project-lead decisions pending

GOV-1, GOV-2, GOV-3, GOV-5, PL-01 … PL-14 (`GMP_DECISION_REGISTER.md`). **The first unblocking one is PL-01** (authorize the GitHub fetch).

## 13. External dependencies

- Product-label data (15 processed foods).
- A staging Firebase project and credentials.
- A hosting platform.
- A physical Android device.
- The doctor's review time.
- Bahrain permission (only if wanted).

## 14. Backup and rollback

| Backup | Contents | Verified |
|---|---|---|
| `2026-12-27_1927_pre_ml_integration_phase1` | ML before M1–M6 | yes (bundle restore-tested) |
| `2026-12-27_1947_pre_gmp_backend_integration_b1_b3` | GMP Backend before B1–B3 (zip + manifest + bundle) | yes (`bundle verify` OK, 0 mismatches) |
| `2026-12-27_*_ml_before_campaign_additions` | ML before the 2 new modules | yes (0 mismatches) |

**Rollback:**
- restore the working-tree zip, and delete the integration branch;
- the original branches never moved: GMP Backend `main` `cb5c9b8`, `gmp-stage1-contracts` `c5a1ca9`; ML `main` `c032642`, `ml-improvements` `59020ae`.

## 15. Branch and working-tree status (end)

| Repository | Branch | HEAD | Status entries | Staged |
|---|---|---|---|---|
| ML | `integration/gmp-phase3-replacement-readiness` | `59020ae` | 293 | 0 |
| GMP Backend | `integration/gmp-phase3-replacement` | `c5a1ca9` | 102 | 0 |
| System Backend | `main` | `efd1e25` | 110 (unchanged) | 0 |
| Candidates | unchanged | `59020ae` / `c5a1ca9` / `b1d2ee2` | 289 / 96 / 130 (unchanged) | 0 |

## 16. Blocked tasks and exact reasons

- **System Backend integration (S0–S5) and everything inside the monorepo** (dashboard UI, patient app, allergy-reject / history APIs):
  - the active `main` lacks GitHub commit `b1d2ee2` (37 commits);
  - fetching needs your authorization (PL-01).
  - Done meanwhile: the GMP vs DMS split (71 GMP files / 59 DMS files), the 17-merge review, the BFCT exclusion confirmed, and the dependency order.
- **Glucose ingestion:** no approved classification method (GL-1) and no ingestion design (PL-12). No threshold was invented.
- **Activation:** no approved catalogue, templates or policy, no registered reviewer, no G4 decision.
- **Deployment:** no hosting platform, staging project or credentials.

## 17. Completion percentages

### 17.1 Engineering completion: **about 84%**

Same components and weights as the final audit (fixed before scoring). "Done" counts only tested work in the authoritative repositories, or in the candidates where integration is blocked.

| Component | Weight | Done | Points | Change since the audit |
|---|---|---|---|---|
| Engine + validator | 14 | 100% | 14.0 | — |
| GMP Backend core | 12 | 100% | 12.0 | now in the authoritative repo; emulator re-verified |
| Meal replacement | 7 | 97% | 6.79 | Android emulator verified; no physical device |
| System Backend integration | 9 | 85% | 7.65 | unchanged (blocked) |
| Patient app | 8 | 97% | 7.76 | Android replacement verified |
| Doctor dashboard | 8 | 75% | 6.0 | backend APIs for hold view and history; UI and reject API blocked |
| Catalogue / allergen / template / policy / category machinery | 16 | 98% | 15.68 | label importer, decision recorder |
| Security, authorization, concurrency | 6 | 97% | 5.82 | rate limiting, audit logs |
| Consolidation into the authoritative repos | 8 | 24% | 1.95 | 42 of 172 manifest files integrated and tested; uncommitted; System Backend blocked |
| Production engineering | 8 | 55% | 4.4 | rate limit, retention, health, logs, docs, container file; no deployment / monitoring platform / backups |
| Realistic end-to-end | 4 | 40% | 1.6 | authoritative demo E2E, Android emulator, Firestore emulator; no staging |
| **Total** | **100** | | **83.65** | |

### 17.2 Clinical and governance completion: **about 2%**

The same 8 decision groups as the audit. Decided: only G6 (Bahrain excluded), 1 of 6 governance items → 0.17 / 8 ≈ **2%**. Review packages are now prepared for **8 of 8** groups (the glucose package added); prepared is not decided.

### 17.3 Production readiness

- **Hard gates: 0 of 6** (approved catalogue, templates, policy; registered reviewer; G4; allergen data).
- **Checklist: 4 of 15 completed (27%):**
  - PRD-04 API communication (harness);
  - PRD-10 emulator re-run;
  - PRD-12 rate limiting;
  - PRD-15 refusal of unapproved inputs.
- PRD-05 (logging done, monitoring platform not) and PRD-09 (emulator yes, device no) are partial and not counted.

### 17.4 Overall GMP completion: **about 45%**

**Model** (weights set before calculating):
- Engineering 50%.
- Clinical & governance 30%. Approved content only; prepared packages are not counted.
- Production readiness 20%, scored as 50% hard gates + 50% checklist = 0.5 × 0% + 0.5 × 27% = 13.5%.

**Calculation:** 0.50 × 83.65 + 0.30 × 2.1 + 0.20 × 13.5 = 41.8 + 0.6 + 2.7 = **45.1%**.

**Assumptions and anti-double-counting:**
- Each piece of work is counted once, in the component that owns it (e.g. replacement code is not counted again under "consolidation", which counts only the transfer into authoritative repositories).
- Blocked or unverified items score their verified part only.
- Candidate data and documents score 0 in the clinical component.

**Why 90% is not reachable now:**
- 30% of the weight is clinical / governance decisions that only the doctor and project lead can make.
- 10% of the remaining weight depends on deployment decisions.
- Even with engineering at 100%, overall would be ≈ 54% until decisions are made.

**What moves the number most:**
1. The doctor's decisions: each decided group adds ≈ 3.75 points.
2. PL-01, which unblocks consolidation (+≈ 6 engineering points ≈ +3 overall).
3. A staging environment.
