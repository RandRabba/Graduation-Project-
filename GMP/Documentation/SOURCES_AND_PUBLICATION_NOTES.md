# GMP folder: sources, exclusions and notes

Prepared on 2026-12-28 from the newest verified version of each component.

## Sources

| Folder | Source | Verification |
|---|---|---|
| `Backend/` | GMP Backend candidate v2: the current GMP Backend plus the corrected replacement rule (only an active Critical Glucose Hold blocks replacements) | 126 / 126 files identical to the source. Tests from this folder: **1,839 passed, 0 failed, 128 skipped** (Firestore emulator tests skipped). |
| `ML/` | The meal-plan part of the DMS ML library (`dms_ml.meal_plan`), the newest verified version (the Backend tests run against it) | All copied files are identical to the source, except one test noted below. Tests from this folder: **379 passed, 0 failed, 7 skipped**. |
| `Patient_App/` | The GMP files of the canonical patient app (DMS `main` `b1d2ee2` + the GMP work) | 14 / 14 files identical. The integration-hooks patch applies cleanly to `main`. |
| `Doctor_Hold_Dashboard/` | The doctor Critical Glucose Hold page (scope decision D1 = (b)) | 8 / 8 files identical. Full dashboard with the page: 407 passed, 0 failed, 1 skipped. |
| `Documentation/`, `Audits_And_Reports/` | The GMP audit and implementation reports | Published copies: local file-system paths removed. |

## Not included, on purpose

- **Secrets:**
  - environment files and keys;
  - service-account files;
  - the dashboard's `js/config.js`, which holds the project's Firebase settings; the one GMP setting it needs is documented in `Doctor_Hold_Dashboard/README.md`.
- **Restricted data:** the Bahrain Food Composition Table tooling and data (licence: no distribution without written permission).
- **Personal data:** patient datasets of the DMS ML repository (`patients.csv`, readings, HbA1c). All GMP tests use synthetic data.
- **Generated files and history:**
  - virtual environments, caches, build outputs, databases, local backups;
  - the git history of the separate candidate repositories.
- **Non-GMP DMS code:** the full patient app, the dashboard, the System Backend, and the glucose-prediction and meal-recommendation research modules. These stay in their existing folders.
- **Superseded material:**
  - the older GMP Backend candidate;
  - the older ML candidate;
  - the first dashboard hold patches, which were tied to an approval page now out of scope.

## Differences from the sources (published copies only)

1. `ML/tests/test_gmp_usda_demo.py`: the default path of an optional USDA download is now relative (it was a local absolute path). The test still skips when the file is absent.
2. `ML/tests/test_food_catalogue.py`: one cross-check with the separate DMS recommendation module is skipped when that module is not installed.
3. `ML/pyproject.toml`: a GMP-only packaging file (dependency: pydantic).
4. Reports and workbooks: local paths and the save location were removed. In three historical reports, a tool name was replaced by a neutral word.
