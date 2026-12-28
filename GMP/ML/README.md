# GMP: ML meal-plan library (`dms_ml.meal_plan`)

The engine the GMP Backend imports in-process. Runtime dependency: **pydantic only**.

## Packages

| Package | Contents |
|---|---|
| `dms_ml/meal_plan/` | Contracts, catalogue and templates, eligibility (allergens, restrictions), portions, preservation of the patient's meals, builder / generator, the independent validator, nutrition targets (`target_protocol.py`), replacement engine, glucose interface, release builder (`release.py`). |

**Not included:** the Bahrain Food Composition Table tooling (`dms_ml/food_data/`, `meal_plan/catalogue_build.py` and its tests and scripts). It is offline only, it is not part of the runtime path, and its data cannot be distributed without written permission. It also depends on the separate DMS recommendation module.

## Other folders

| Folder | Contents |
|---|---|
| `data/` | GMP data only: USDA FoodData Central subsets and source extract, candidate catalogue / templates / policy, category rules, allergen evidence, demo inputs, the release settings file. |
| `scripts/` | Data and release tooling (`build_release.py`, USDA subset builders, allergen evidence, evaluation, demo export). |
| `tests/` | The meal-plan test suites. All fixtures are synthetic. |

## Production settings

**No production release values are set.** In `data/release/gmp_release_settings_v1.json`, every clinical value and choice is `null`, so production requests are refused until the project owner supplies them.

## Run the tests

```
pip install pydantic pytest
python -m pytest tests
```

Result on the published folder: 379 passed, 0 failed, 7 skipped. One cross-check with the separate DMS recommendation module is skipped when that module is not installed.

**Note:** the DMS glucose-prediction models and datasets live in the separate DMS ML repository and are not part of GMP.
