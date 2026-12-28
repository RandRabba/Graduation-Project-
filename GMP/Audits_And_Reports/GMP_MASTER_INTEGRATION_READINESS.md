# GMP — Integration Readiness (System Backend, patient app, dashboard)

Date: 2026-12-28.
- Read-only for the System Backend, the candidates and the active app / dashboard.
- No fetch, no Git write.
- Every finding below comes from local files and local Git objects.

## 1. System Backend baseline (local metadata only)

| Fact | Value | How verified |
|---|---|---|
| Active repo | `Documents\DMS_System_Backend`, `main` @ `efd1e25`, 110 status entries, 0 staged | `git status`, `rev-parse` |
| Upstream reference | `b1d2ee2` (present as a local object in the shared candidate; `origin/main` of that copy) | `for-each-ref` |
| Relationship | `efd1e25` **is an ancestor** of `b1d2ee2` (fast-forward possible) | `git merge-base --is-ancestor` in the shared candidate |
| Gap | **37 commits, 242 files** (+29,684 / −3,689 lines) | `rev-list --count`, `diff --stat` |

The local `efd1e25` must not be used as an integration base (it is outdated). The S0 catch-up needs **PL-01** (read-only fetch), or the project lead's explicit approval to use the `b1d2ee2` object already present in the shared candidate.

## 2. Dependency graph of the 130 changed files (recomputed 2026-12-28)

Method:
- the per-file classification of `GMP_REPOSITORY_INTEGRATION_PLAN.md` §4.3 (71 GMP / 59 DMS);
- an AST import graph of every changed backend module, resolved against the shared candidate tree;
- transitive closure through changed DMS files.

Script and data: scratch `campaign/sb_graph_classified.json`.

| Class | Files | Content |
|---|---|---|
| **A. GMP-specific** | 61 | GMP patient-data API, patient info, service assertions, gmp_events client; patient-app GMP screens; dashboard clinical review |
| **B. Shared infrastructure (changed)** | 10 | `backend/app/api/v1/router.py`, `core/config.py`, `requirements.txt`, `.env.example`, `firebase/firestore.rules`, `firestore.indexes.json`, 3 rules tests, `firebase/README.md` |
| **B'. Shared infrastructure already upstream (unchanged, imported by GMP)** | 11 | `access/doctor_access.py`, `auth/{accounts,deps,models,tokens}.py`, `core/firebase.py`, `repositories/{clinical,doctor}_repository.py`, `schemas/{account,doctor}.py`, `services/doctor_service.py` |
| **C. DMS files GMP code needs** | **3** | `repositories/meal_analysis_repository.py` (imported by `gmp_data_repository.py`), `schemas/time_zone.py` and `services/patient_time_zone.py` (imported by `me.py`, `account_repository.py`) |
| **C2. DMS files needed only because the shared router registers DMS routes** | **27** | glucose-forecast API + services (incl. `errors`, `schemas`, `transport`), meal-analysis API + services, nutrition services (`bahrain`, `calculation`, `matching`, `models`, `usda`), schemas |
| **D. DMS, optional for GMP** | 29 | DMS tests, fixtures, contract JSON schemas, README, DMS rules tests |
| **E. Unresolved imports** | **0** | — |

**Correction to the earlier figure (20 router-only files):** the full transitive closure adds 7 modules that are imported only by other DMS modules:
- `glucose_forecast/errors.py`, `schemas.py`, `transport.py`;
- `nutrition/bahrain.py`, `calculation.py`, `matching.py`, `models.py`.

That makes 27. The 3 direct GMP→DMS dependencies are unchanged.

## 3. PL-02 options (unchanged in substance, numbers corrected)

| Option | What is integrated | Router | Risk |
|---|---|---|---|
| (a) | A (61) + B (10) + C (3) | GMP routes only; DMS routes not registered until the DMS work lands | Smallest; the DMS files stay uncommitted in the working tree |
| (b) | First the DMS work as separate labelled commits (C + C2 + D = 59), then GMP | Full router | Larger review; DMS and GMP history kept separate |
| (c) | Wait for PL-01; re-run this graph on the fetched upstream | — | Delay |

**Recommendation for the project lead: (b) after PL-01.** It keeps DMS and GMP separate in history, and the router needs C2 anyway as soon as DMS routes are enabled. This is a recommendation, not a decision.

## 4. Ordered integration plan (runs only after PL-01 + PL-02)

| Step | Source → destination | Depends on | Backup | Tests | Rollback |
|---|---|---|---|---|---|
| 1. Upstream sync | `origin/main` `b1d2ee2` → new integration branch in `DMS_System_Backend` (fast-forward) | PL-01 | `snap.py` of `DMS_System_Backend` (zip + manifest + bundle) | System Backend full suite | Delete the integration branch; `main` untouched |
| 2. DMS dependencies | C (3) [+ C2 + D under option b] from the shared candidate (identical files) | PL-02 | as step 1 | DMS suites (meal analysis, forecast) | `git restore` on the branch |
| 3. Shared infrastructure | B (10): 3-way merged versions from the candidate (reviewed: preserve active work) | step 2 | as step 1 | config + rules tests (`firebase/tests`) | as above |
| 4. GMP API | A backend files (25) | step 3 | as step 1 | `test_gmp_data.py`, `test_patient_info.py`, service-assertion tests | as above |
| 5. Router registration | `router.py` (GMP routes; DMS routes per PL-02) | step 4 | — | route table test: no duplicate paths | as above |
| 6. Configuration | `GMP_SERVICE_SECRET`, `GMP_BACKEND_URL` (no values in the repo) | PL-04 | — | preflight (GMP side) | unset |
| 7. Data model | Firestore indexes + rules (GMP collections server-only) | PL-07 | export of existing rules | rules tests in the emulator | redeploy previous rules |
| 8. Integration tests | GMP Backend ↔ System Backend harness (`run_dms_integration.py`, 15 checks) | steps 1–7 | — | harness | — |
| 9. Security tests | service-assertion replay / expiry, patient isolation, doctor link | step 8 | — | both suites + `test_gmp_security_contract.py` | — |
| 10. End-to-end | app + dashboard + both backends on staging | PL-04 / PL-10 | platform backup | staging E2E | redeploy the previous tag |

Migrations: none (Firestore is schemaless). Indexes are listed in `FIRESTORE.md`.

API compatibility risk: the patient-info response already carries `patient_uid` (no contract change for the dashboard).

## 5. Patient app (PL-05, PL-09)

| Item | Status |
|---|---|
| Canonical app | `DMS_shared_baseline_candidate\patient_interface` (comparison 2026-12-27: superset of the older app; the only unique older screen is a placeholder AI chat with a fixed reply). **Not adopted: PL-05.** Re-checked 2026-12-28: shared candidate HEAD `b1d2ee2` and its 130 status entries unchanged since the comparison; older app: GMP Backend repository status changed only in the backend files listed in the repository status. |
| Patch | `patches\GMP_PATCH_patient_app_rate_limit_v2.diff` (6 files): applies cleanly to the pristine base; reproduces the tested files exactly (line endings aside) |
| Tests (isolated copy) | 588 passed / 4 skipped / 0 failed; analyze clean (2026-12-27; the copy and the patch are unchanged since) |
| Covered behaviour | 429 on every GMP call becomes `GmpRateLimited`. Retry-After 1–3600 s, else ignored, with a default 10 s pause. Generate and Replace disabled, then re-enabled at the right time. 401 / 500 / 400 keep their meaning. Arabic text. Live region. No timer after leaving the screen. |
| Network interruption | Unchanged existing handling (`error_server` / generic); not a rate limit |
| Android | APK built and installed 2026-12-27. **Launching it was refused by this session's permission system, not by Android.** The emulator, adb and the install all worked. Running it needs the user's permission for the launch command (`adb shell monkey -p com.example.patient_interface …`); it was not bypassed. **Not executed.** |
| Apply procedure (after PL-09) | backup with `snap.py` → `git apply --check` → `git apply` → `flutter analyze` → `flutter test` |
| Rollback | `git apply -R` with the same diff, or restore from the snapshot |

## 6. Doctor dashboard (PL-09)

| Item | Status |
|---|---|
| Patch | `patches\GMP_PATCH_dashboard_hold_history_v2.diff` (12 files): applies cleanly; reproduces the tested files |
| Tests (isolated copy) | 405 / 0, including a contract test on REAL backend answers (hold none / active / cleared, history with a replacement, 403 not linked, 422 empty reference) |
| Hold clearing | Linked doctor only (403 otherwise, including the patient themself: `test_gmp_security_contract.py`). Written reference 3–200 characters (blank now 422). `confirm()` in the UI. Audit line `hold_cleared` with pseudonymous ids. |
| Configuration | `gmpBaseUrl: null` until PL-04; CORS origin via `DMS_CORS_ORIGINS`; `Retry-After` exposed |
| Apply / rollback | as for the app (`npm test` instead of `flutter test`) |
