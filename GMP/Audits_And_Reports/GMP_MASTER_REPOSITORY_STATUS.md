# GMP — Repository Status (verified 2026-12-28 at the end of the campaign)

Checked with `Documents\GMP_audits\tools\gmp_verify.py check` (ok, no problems) plus `git` status, `rev-parse`, `stash list`, `diff --cached` and `reflog`.

There were no commits, merges, rebases, fetches, pulls, pushes, remote changes, branch switches, stashes, resets, deletions or deployments.

| Component | Path | Role | Branch | HEAD start → end | Status entries start → end | Staged | Stashes | Remote |
|---|---|---|---|---|---|---|---|---|
| GMP ML | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | **authoritative** | `integration/gmp-phase3-replacement-readiness` | `59020ae` → `59020ae` | 294 → 294 | 0 | 0 | none |
| GMP Backend (also hosts the older patient app in `lib/`) | `Documents\patient_interface` | **authoritative** | `integration/gmp-phase3-replacement` | `c5a1ca9` → `c5a1ca9` | 107 → 109 | 0 | 0 | none |
| System Backend monorepo | `Documents\DMS_System_Backend` | protected (PL-01 / PL-02) | `main` | `efd1e25` → `efd1e25` | 110 → 110 | 0 | 0 | origin (not contacted) |
| ML candidate | `Documents\GMP_ML_candidate` | candidate (never modified) | `ml-improvements` | `59020ae` | 289 → 289 | 0 | 0 | none |
| GMP Backend candidate | `Documents\GMP_Backend_candidate` | candidate | `gmp-stage1-contracts` | `c5a1ca9` | 96 → 96 | 0 | 0 | none |
| Shared candidate (canonical patient app + dashboard + upstream object `b1d2ee2`) | `Documents\DMS_shared_baseline_candidate` | candidate | `candidate/gmp-shared-baseline` | `b1d2ee2` | 130 → 130 | 0 | 0 | origin (not contacted) |

## Files changed in this campaign (against this campaign's backups, by content hash)

**GMP Backend** (backup `DMS_backups\2026-12-28_master_gmp_backend`: 601 files, 0 mismatches, bundle OK):
- new:
  - `backend/tests/test_gmp_security_contract.py`;
  - `backend/tests/test_gmp_nutrient_honesty.py`.
- changed:
  - `backend/app/routers/gmp_meal_plans.py` (`HoldClearanceIn`: `str_strip_whitespace=True`);
  - `backend/app/gmp/meal_plans/preflight.py` (ML-library and storage checks);
  - `backend/tests/test_gmp_backup.py` (+3 failure tests);
  - `backend/tests/test_gmp_preflight.py` (+1).
- deleted: none.

**ML** (backup `DMS_backups\2026-12-28_master_ml`: 529 files, 0 mismatches, bundle OK):
- changed:
  - `dms_ml/meal_plan/catalogue_candidate.py` (alias collisions, completeness consistency, negative values, impossible macronutrient mass);
  - `tests/test_readiness_workstreams.py` (+4 tamper cases).
- new / deleted: none.

**Outside the repositories:**
- `Documents\GMP_audits\tools\gmp_verify.py` and its baseline JSON;
- the 8 `GMP_MASTER_*` documents.

## Backups (re-verified at the end, last 3 days)

| Backup | Files | Mismatches |
|---|---|---|
| 2026-12-27_1947_pre_gmp_backend_integration_b1_b3 | 586 | 0 |
| 2026-12-27_2000_ml_before_campaign_additions | 524 | 0 |
| 2026-12-27_2057_pre_75pct_campaign_gmp_backend | 596 | 0 |
| 2026-12-27_2057_pre_75pct_campaign_ml | 528 | 0 |
| 2026-12-27_80pct_cycle1_gmp_backend | 599 | 0 |
| 2026-12-27_80pct_cycle1_ml | 529 | 0 |
| 2026-12-28_master_gmp_backend | 601 | 0 |
| 2026-12-28_master_ml | 529 | 0 |

No backup was overwritten or deleted.

## Processes

The local Firestore emulator and the helper loops started by this campaign were stopped. None remains. No shutdown was scheduled (none in the task scheduler).
