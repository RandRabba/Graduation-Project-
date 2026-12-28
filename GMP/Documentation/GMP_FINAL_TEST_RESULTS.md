# GMP: Final Test Results (2026-12-28)

All runs are local, on synthetic data. Tests ran with `-p no:cacheprovider` and `PYTHONDONTWRITEBYTECODE=1`, so no cache files were written into any repository.

## 1. GMP Backend: correct candidate baseline (`Documents\GMP_Backend_candidate_v2\backend`)

ML library: the active ML repository on `PYTHONPATH`, read only.

| Run | Passed | Failed | Skipped | Note |
|---|---|---|---|---|
| Baseline before the change: `test_gmp_meal_replacement.py` + `test_gmp_meal_plans.py` | 81 | 0 | 0 | — |
| `test_gmp_meal_replacement.py` after the change | **31** | **0** | 0 | Includes 3 regression tests + the D2 sequence test. |
| Same file with the **old rule injected** (scratchpad pytest plugin; no file changed) | 28 | **3** | 0 | Intended failures: the 2 open-episode tests and the D2 sequence test ("…while a critical glucose episode is open"). |
| **Full suite after the change** | **1,839** | **0** | **128** | = 1,836 (active baseline) + 3 new. The skips are Firestore emulator tests (no emulator running). |

**New or changed tests:**

| Test | Proves |
|---|---|
| `test_an_open_episode_alone_does_not_block_but_an_active_hold_does` | replaces the old test 8, which asserted the old rule |
| `test_an_owed_regeneration_does_not_block_and_still_runs_exactly_once_afterwards` | a pending attempt does not block, and it still runs exactly once |
| `test_after_the_doctor_clears_the_hold_replacements_are_possible_again` | replacements work again after the linked doctor clears the hold |
| `test_d2_sequence_replacement_before_the_one_regeneration_then_hold_then_doctor_clearance` | steps 1–9 (see `GMP_80_PERCENT_IMPLEMENTATION_REPORT.md` §4) |

## 2. Dashboard hold candidate (`Documents\GMP_Dashboard_hold_candidate\doctor_dashboard`, Node 24)

| Run | Tests | Passed | Failed | Skipped |
|---|---|---|---|---|
| Baseline before changes | 392 | 391 | 0 | 1 |
| `gmp-hold.test.js` + `gmp-hold-contract.test.js` | 16 | **16** | **0** | 0 |
| **Full suite after changes** | **408** | **407** | **0** | **1** |

**What the hold tests cover:**
- **No approval scope:** no import from clinical-review modules, and no approval call names.
- **GMP calls:** only 2 GETs and 1 POST to GMP.
- **System Backend:** only a GET.
- **Patient identity:** the uid comes from patient-info, with invalid ids refused.
- **Not configured:** sends no request.
- **Requests:** the doctor token is sent; ids containing path characters are refused.
- **Errors:** every error kind has English and Arabic text.
- **Clearing:** the reference is validated (3–200 characters, trimmed), and invalid references never reach the server.
- **Clear form:** appears only for an active hold, and requires the evaluation confirmation.
- **History:** after the D2 sequence (regenerated plan active, the replacement kept as version 2).
- **Safety:** HTML is escaped; patient links point to the hold page only; the sidebar has the new entry.
- **Contract:** real GMP Backend response fixtures.

## 3. Read-only runs on active / protected repositories (D2 audit, same day)

| Suite | Passed | Failed | Skipped |
|---|---|---|---|
| Active GMP Backend: 9 hold / lifecycle / replacement suites | 1,418 | 0 | 0 |
| Active GMP Backend: security, production and Firestore suites | 25 | 0 | 70 |
| System Backend: doctor-authorization endpoint | 1 | 0 | 0 |
| System Backend: GMP event sender (fake transport) | 1 | 0 | 0 |

## 4. Superseded

| Run | Passed | Failed | Skipped |
|---|---|---|---|
| Old `GMP_Backend_candidate`: full suite with the fix (behind the active code; reference only) | 1,764 | 0 | 102 |

## 5. Not run, and why

| Item | Reason |
|---|---|
| Firestore emulator suites | No emulator running this session. Earlier campaign: 1,941 / 0 / 15. |
| Flutter | No app code changed. |
| A browser run of the hold page against a running GMP Backend | No real Firebase sign-in available locally. |
| GMP ↔ System Backend harness | Script not located this session. Earlier today: 15 / 0. |
| Staging, real Firebase, a physical device | None exist. |
| ML library suite | No ML code changed. Earlier today: 2,943 / 0 / 20. |
