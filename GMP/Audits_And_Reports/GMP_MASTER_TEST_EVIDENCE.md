# GMP — Test Evidence (actual results)

Date: 2026-12-28. Counts are per repository and never added together.

## 1. Full suites run in this campaign (authoritative repositories)

| Suite | Repository / branch / HEAD | Command (abridged) | Environment | Passed | Failed | Skipped | Duration | Previous |
|---|---|---|---|---|---|---|---|---|
| ML | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` · `integration/gmp-phase3-replacement-readiness` · `59020ae` (+ working tree) | `.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests` | ML `.venv`, synthetic data, no services | **2,893** | 0 | 20 | 26 min 1 s (ran in parallel with the backend suites) | 2,889 / 0 / 20 (+4 new catalogue checks) |
| GMP Backend, SQLite | `Documents\patient_interface` · `integration/gmp-phase3-replacement` · `c5a1ca9` (+ working tree) | `python -B -m pytest -q -p no:cacheprovider tests`, `PYTHONPATH=<ML repo>`, no `FIRESTORE_EMULATOR_HOST` | Python 3.14.3; SQLite temp files; fakes for Firebase / System Backend | **1,828** | 0 | 128 | 9 min 46 s | 1,806 / 0 / 125 |
| GMP Backend, Firestore emulator | same | same + `FIRESTORE_EMULATOR_HOST=127.0.0.1:8085` | local Cloud Firestore emulator v1.22.0 (no real project) | **1,941** | 0 | 15 | 13 min 31 s | 1,916 / 0 / 15 |

**Count changes explained:**
- **ML +4:** the four new tamper cases of the catalogue validator.
- **Backend +22 on SQLite:**
  - security contract: 16;
  - nutrient honesty: 2;
  - backup failure tests: 3;
  - preflight: 1.
- **Backend +3 skips on SQLite:** the new backup tests' emulator copies.
- **Backend +25 on the emulator:** the 22 above plus those 3 emulator copies.

## 2. Focused runs during development

| Test file | Result |
|---|---|
| `backend/tests/test_gmp_security_contract.py` | First run: **1 failed** (a blank `"   "` hold reference raised a ValidationError, i.e. HTTP 500). After the fix in `HoldClearanceIn` (`str_strip_whitespace=True`): 16 / 16 |
| `backend/tests/test_gmp_backup.py` | 16 / 16 |
| `backend/tests/test_gmp_preflight.py` | 23 / 23 |
| `backend/tests/test_gmp_nutrient_honesty.py` | 2 / 2 |
| ML `tests/test_readiness_workstreams.py` | 38 / 38 (the real 39-food catalogue validates with 0 problems under the new checks) |

## 3. Executed end-to-end / system checks (synthetic, local)

| Check | Result |
|---|---|
| Personalised generation matrix: 4 demo patients × 7 / 14 / 30 / 90 days, real app in-process (scratch `campaign/gen_matrix.py`) | 3 patients × 4 lengths: 201, validated, **every day within the patient's own targets**. Daily kcal medians about 1,160 / 1,060 / 1,510 by profile. Up to 41 distinct templates. Milk-allergic patient: refused at all 4 lengths (allergen data unreviewed, fail safe). Durations 5 and 365: 422. History: 4 versions, 1 active. |
| Preflight, production mode, current machine | exit 1; 4 errors (Firebase project, credentials, System Backend URL, service secret); 3 warnings; no secret values printed |
| Verification tool self-test (`tools\gmp_verify.py`, doctored baseline) | Detected the changed candidate; exit 1 |
| Verification tool, final check | ok: 6 repositories as in the baseline; 8 recent backups, 0 mismatches |

## 4. Historical results still valid (not re-run today; inputs unchanged)

| Item | Result | Why still valid |
|---|---|---|
| Patched app copy (Flutter 3.44.1) | 588 / 0 / 4; analyze clean (2026-12-27) | All 6 patched files equal the v2 manifest today |
| Patched dashboard copy | 405 / 0 (2026-12-27) | All 12 patched files equal the v2 manifest today |
| Meal-replacement E2E against the authoritative backend over HTTP | all checks as expected (2026-12-27) | Since then only the hold-clear request model (stricter) and tests changed; the replacement code is unchanged and its 1,941-test suite passes |
| Load / failure S1–S7 | see `GMP_80_PERCENT_COMPLETION_REPORT.md` §3 | Local, not production capacity |

## 5. Not executed

- **Android on-device 429 check:** the launch was refused by the session's permission system; it was not bypassed.
- **Container build:** Docker is not installed.
- **Staging tests:** no staging exists.
