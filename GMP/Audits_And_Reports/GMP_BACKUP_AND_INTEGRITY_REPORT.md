# GMP: Backup and Integrity Report (2026-12-28)

## 1. Backups created (all verified)

All paths are under `Documents\DMS_backups\`.

| Backup | Of | Verification |
|---|---|---|
| `2026-12-28_scope_audit_before_D2` | the scope report before the D2 edit | hash match |
| `2026-12-28_scope_audit_before_D1` | the scope report before the D1 edit | hash match |
| `2026-12-28_pre_replacement_hold_fix_backend_candidate` | the old `GMP_Backend_candidate` before the fix | 1,658 files, 0 mismatches, git bundle OK |
| `2026-12-28_reports_before_replacement_hold_fix` | 3 reports before the update | hash match (each) |
| `2026-12-28_active_gmp_backend_baseline_for_candidate_v2` | the **active** GMP Backend (`patient_interface`), the source of candidate v2 | 607 files, 0 mismatches, git bundle OK, HEAD `c5a1ca9`, 113 status entries |
| `2026-12-28_dashboard_source_for_hold_candidate` | `DMS_shared_baseline_candidate\doctor_dashboard`, the source of the dashboard candidate | 119 files, 0 mismatches |

Each backup holds a zip, a SHA-256 manifest and, for git repositories, a git bundle. No backup was overwritten or deleted.

## 2. Candidates created

| Candidate | Made from | Check after creation | Changes made |
|---|---|---|---|
| `Documents\GMP_Backend_candidate_v2` | the active baseline backup above | 607 / 607 hashes match; HEAD `c5a1ca9`; `git status` and `git diff` byte-identical to the active repository | **exactly 2 files:** `backend/app/gmp/meal_plans/replacements.py`, `backend/tests/test_gmp_meal_replacement.py` (+ git's own index refresh). CRLF preserved. |
| `Documents\GMP_Dashboard_hold_candidate\doctor_dashboard` | the dashboard source backup above | 119 / 119 hashes match | **5 changed:** `package.json`, `js/config.js`, `js/i18n/ar.js`, `js/i18n/en.js`, `js/ui/layout.js`. **8 new:** `gmp-hold.html`, `js/data/gmp-clinician.js`, `js/data/gmp-hold-patient.js`, `js/pages/gmp-hold.js`, `js/ui/gmp-hold-ui.js`, `tests/gmp-hold.test.js`, `tests/gmp-hold-contract.test.js`, `tests/fixtures/gmp_clinician_contract.json`. CRLF preserved. |
| `Documents\GMP_Backend_candidate` (existing, older) | — | — | 2 files (the first version of the fix). **Superseded by v2**; kept, not deleted. |

## 3. Active and protected repositories: untouched

| Repository | HEAD | Status entries (`-uall`) | Staged | Byte check |
|---|---|---|---|---|
| GMP Backend (active) `Documents\patient_interface` | `c5a1ca9` | 113 | 0 | **identical** to its baseline manifest, every file including `.git/index` |
| ML (active) `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `59020ae` | 301 | 0 | unchanged counts (read only: imported by tests) |
| System Backend `Documents\DMS_System_Backend` | `efd1e25` | 110 | 0 | unchanged counts (read only) |
| Shared candidate `Documents\DMS_shared_baseline_candidate` | `b1d2ee2` | 130 | 0 | dashboard folder **identical** to its manifest |
| ML candidate `Documents\GMP_ML_candidate` | `59020ae` | 289 | 0 | unchanged counts |

## 4. Rules kept

- Nothing was committed, pushed, merged, deployed or synchronised.
- No network or GitHub operation was performed.
- No Firebase project was contacted, and production `dmsa-d5604` was never used.
- No older candidate was copied over newer work. v2 was built from the active code, and only the 2-file correction was ported.
- D1 = (b), D2 = (a) and the replacement rule were not changed. D3–D12 remain open; no value was invented.
- No clinical threshold, waiting period or approval workflow was added.

## 5. Report files written or updated this session

All in `Documents\GMP_audits`.

**New:**
- `GMP_80_PERCENT_IMPLEMENTATION_REPORT.md`
- `GMP_REQUIREMENT_COMPLETION_MATRIX.xlsx`: 238 formulas, 0 errors, recalculated in Excel 12.0, values cross-checked in Python.
- `GMP_REMAINING_BLOCKERS.md`
- `GMP_FINAL_TEST_RESULTS.md`
- this report
- `GMP_D2_IMPLEMENTATION_AUDIT.md`

**Updated:**
- `GMP_SCOPE_RECONCILIATION_AUDIT.md` (D1, D2)
- `GMP_MEAL_REPLACEMENT_IMPLEMENTATION_REPORT.md`
- `GMP_GLUCOSE_CLASSIFICATION_REVIEW_PACKAGE.md`
