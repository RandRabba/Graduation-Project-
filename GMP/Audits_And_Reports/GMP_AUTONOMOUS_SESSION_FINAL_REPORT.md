# GMP — Autonomous Session Final Report

Date: 2026-12-27. Details of Phase 1 are in `GMP_80_PERCENT_COMPLETION_REPORT.md`; this report summarises the whole session.

## 1. Final completion (verified)

| Engineering | Clinical / governance | Production | **Overall (0.5 / 0.3 / 0.2)** |
|---|---|---|---|
| 85.7 | 2.1 | 16.7 | **46.8%** (start of the 80% campaign: 46.5%) |

**The 80% target was not reached.** The remaining gap needs doctor and project-lead decisions plus real infrastructure (see sections 6–7). Without them the maximum is 60.6%.

## 2. Phase 1 — 80% campaign (implemented and tested)

**Backup / restore (authoritative GMP Backend):**
- the export is consistent while the service runs;
- restore is all-or-nothing on conflicts;
- an interrupted restore is completed by re-running it;
- a backup with a dangling plan reference is refused;
- a new `check` dry-run command.

**Start-up configuration preflight:** `python -m app.gmp.meal_plans.preflight`, with 22 tests. It never prints secret values.

**CORS bug fixed:** `Retry-After` is now readable by browser clients (dashboard and web app).

**Docs:** DEPLOYMENT and RUNBOOK updated.

**Extended load and failure test (S1–S7):**
- 0 server errors from invalid input;
- a 15-request burst gives exactly 10 accepted and 5 × 429;
- of 8 concurrent confirms of one assessment, 1 wins;
- a store outage gives 503 `retry_later`, and the same request recovers afterwards;
- replacement latency does not grow over 20 versions;
- SQLite contention at 16 threads gives 5 × 503, the safe answer.

These are local, single-process figures, not production capacity.

**ML:** decision CLI tested on the policy path. The unexplained +5 ML tests is resolved: 4 parametrized guard tests picked up the new script, plus 1 new test.

## 3. Phase 2 — next work package

| Task | Result |
|---|---|
| A. Patient-app comparison | Done: `GMP_PL05_PATIENT_APP_COMPARISON.md`. The canonical app is a superset (58 vs 26 files, 43 vs 3 test files, the only app with GMP and Firebase). The older app's only unique screen, the AI chat, is a placeholder returning a fixed demo reply. Recommendation A (adopt the canonical app, keep the old one as reference). **Not selected: PL-05 decides.** |
| B. Patient-app patch | v2 patch: applies cleanly; 588 / 0 / 4; analyze clean. Tests cover 429 on every call, Retry-After parsing (malformed values ignored), Generate and Replace disabled and re-enabled, normal errors unchanged, the Arabic text, a live region for screen readers, and no timer after leaving. **Android: APK built and installed, but the app launch was blocked by the session's permission system, so the on-device check was NOT executed.** |
| C. Full E2E re-run | Executed against the authoritative backend (demo mode, HTTP, synthetic patients). All checks as expected: exactly one meal changes, the new version is active, the old one superseded and readable, concurrent confirm gives 1 winner, invalid and old assessments refused, patient isolation holds, no milk food for the milk-allergic patient. The 5-minute expiry is verified by backend tests only. |
| D. Dashboard patch | v2 patch: applies cleanly; 405 / 0. New contract test against real backend responses (hold, clear with reference, history, 403 for a non-linked doctor, 422 for an empty reference). **Not applied: PL-09.** |
| E. Production review | Preflight, CORS fix, backup hardening and the operational docs done locally. The checklist stays 5 / 15 and hard gates 0 / 6: the rest needs a staging/production environment, credentials or clinical approvals. |

## 4. Test results (all executed in this session)

| Suite | Passed | Failed | Skipped |
|---|---|---|---|
| ML (full) | 2,889 | 0 | 20 |
| GMP Backend, SQLite | 1,806 | 0 | 125 |
| GMP Backend, Firestore emulator (local) | 1,916 | 0 | 15 |
| Patient app, patched scratch copy | 588 | 0 | 4 |
| Doctor dashboard, patched scratch copy | 405 | 0 | 0 |

## 5. Repository status and safety

| Repository | Branch / HEAD | Status entries | Staged |
|---|---|---|---|
| ML (authoritative) | `integration/gmp-phase3-replacement-readiness` / `59020ae` | 294 (unchanged count; 1 test file changed) | 0 |
| GMP Backend (authoritative) | `integration/gmp-phase3-replacement` / `c5a1ca9` | 105 → 107 | 0 |
| System Backend | `main` / `efd1e25` | 110 (untouched) | 0 |
| ML candidate | `59020ae` | 289 (untouched) | 0 |
| GMP Backend candidate | `c5a1ca9` | 96 (untouched) | 0 |
| Shared candidate | `b1d2ee2` | 130 (untouched) | 0 |

- No commits, pushes, merges, fetches, remote changes, stashes, resets, branch switches or deployments; the reflogs show no new entries.
- No production Firebase was contacted.
- No approvals were recorded.

**Files modified in the authoritative repositories (since this session's backups):**
- **GMP Backend:**
  - new: `backend/app/gmp/meal_plans/preflight.py`, `backend/tests/test_gmp_preflight.py`;
  - changed: `backend/app/gmp/meal_plans/backup.py`, `backend/app/main.py`, `backend/tests/test_gmp_backup.py`, `backend/DEPLOYMENT.md`, `backend/RUNBOOK.md`.
- **ML:** changed `tests/test_allergen_labels_and_decisions.py`.

**New documents** in `Documents\GMP_audits\`:
- `GMP_80_PERCENT_COMPLETION_REPORT.md`;
- `GMP_PL05_PATIENT_APP_COMPARISON.md`;
- this report;
- `patches\GMP_PATCH_patient_app_rate_limit_v2.diff` and `.manifest.json`;
- `patches\GMP_PATCH_dashboard_hold_history_v2.diff` and `.manifest.json`.

The v1 patches are kept unchanged.

**Backups (re-verified at the end):**

| Backup | Files | Hash mismatches | Zip | Git bundle |
|---|---|---|---|---|
| `2026-12-27_80pct_cycle1_gmp_backend` | 599 | 0 | OK | OK |
| `2026-12-27_80pct_cycle1_ml` | 529 | 0 | OK | OK |
| `2026-12-27_2057_pre_75pct_campaign_gmp_backend` | 596 | 0 | OK | OK |
| `2026-12-27_2057_pre_75pct_campaign_ml` | 528 | 0 | OK | — |

**Processes started by this session:** all stopped (Firestore emulator, Android emulator, two demo backends, Gradle and Kotlin daemons, adb server). None was running at the final check.

## 6. Remaining blockers

1. Clinical decisions: 8 groups (`GMP_DECISION_WORKBOOK.md`).
2. Governance: GOV-1 / GOV-2.
3. Project-lead decisions:
   - PL-01: fetch;
   - PL-02: DMS files;
   - PL-04 / PL-10: hosting and staging;
   - PL-05: canonical app;
   - PL-09: apply the patches.
4. External resources: a staging Firebase project, a hosting platform, a physical Android device.
5. The on-device 429 check: needs permission to launch the app on the emulator.

## 7. Exact next steps

1. **Doctor and project lead:** decide GOV-1/2. Then work through the workbook groups: **5 of 8** groups, together with patches, integration and staging, reach 80%.
2. **PL-09:** apply the v2 patches with `git apply`, re-run the app and dashboard suites, and run the Android 429 check (APK built with `--dart-define=GMP_DEMO=true --dart-define=GMP_DEMO_URL=http://10.0.2.2:8202`, demo backend with `DMS_GMP_RATE_LIMITS=generate=1/60`).
3. **PL-01 / PL-02:** fetch upstream, recompute the 3 + 20 DMS dependency closure, integrate, run all suites.
4. **PL-04 / PL-10:** in staging, run the preflight, deploy the Firestore indexes, schedule the regeneration and purge jobs, enable platform backups, run a staging E2E, and repeat the load test on real infrastructure.
