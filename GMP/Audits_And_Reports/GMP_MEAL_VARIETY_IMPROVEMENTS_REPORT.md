# GMP — Final Meal Variety Improvements (engine 1.3.0)

Date: 2026-12-24 · ML repository only · Synthetic profiles only · No commit, push or deploy · No clinical validation.

## 1. Implementation

Both changes are **ranking preferences**, applied as stable re-sorts in the existing day search
([builder.py](diabetes_ml_dataset/dms_ml/meal_plan/builder.py), `build_days` → `day_solutions`). No option is removed, and candidate filtering, portion rules, the variety cap (3 per 7 days), daily-target pruning, backtracking and the independent validator are untouched. The ranking engine was not rewritten.

**Change 1: within-day variety (same-day snack variety)**
- **Where:** in `dfs`, just before a slot's candidates are tried.
- **Code:** `order = sorted(ranked[sid], key=lambda o: (o.origin_rank, used[o.variety_key] > 0)) if used else ranked[sid]`.
- **Effect:** an option already placed in an earlier slot of the same day moves behind the other options of the same origin. Python's sort is stable, so every other ranking key keeps its order.
- **Still allowed:** the option is not excluded, so when it is the only eligible snack it still fills both slots (tested).
- **Main meals:** breakfast, lunch and dinner draw from separate meal types, so in practice this only affects slots that share options (snack_1 and snack_2).
- **Nothing is reported to the user:** no message claims that a different snack was chosen.

**Change 2: avoid yesterday (main meals only)**
- **Where:** after the existing `_rank`, for main slots only (`meal_type != "snack"`).
- **Code:** `sorted(ranked[sid], key=lambda o: (o.origin_rank, o.origin == "new" and o.variety_key in yesterday))`, where `yesterday` = the meals of the previous plan day.
- **Effect:** a **new** meal used yesterday ranks after the other new meals.
- **The patient's own meals keep priority:** preserved and modified meals have a lower `origin_rank` and are never demoted.
- **Familiarity is kept:** familiarity, recent use, portion distance and rotation keep their order among the remaining candidates.
- **A preference, not a prohibition:** a repeat is still chosen when no alternative fits (tested).

**Engine version and documentation**
- `ENGINE_VERSION` 1.2.0 → **1.3.0** ([generator.py](diabetes_ml_dataset/dms_ml/meal_plan/generator.py)), because generated plans differ for the affected profiles. The version is recorded in plan metadata; it is a free-form semantic-version field with no schema constraint.
- The `builder.py` docstring documents rank 2a and the within-day rule.

**One deliberate difference from the in-memory experiment**
- The experiment applied "avoid yesterday" to **all** slots; you asked for main meals only, so it is restricted to main meals.
- For every demo profile this made **no difference**: the plans are byte-identical to the experiment's (section 3).

## 2. Files changed (ML repository only)

| File | Change |
|---|---|
| `dms_ml/meal_plan/builder.py` | `main_slots`; avoid-yesterday re-sort; within-day re-sort; docstring (19 lines of difference) |
| `dms_ml/meal_plan/generator.py` | `ENGINE_VERSION = "1.3.0"` plus a 2-line history comment |
| `tests/test_meal_plan_variety_preferences.py` | **New**, 49 tests |

- **Line endings:** my scripted edit first rewrote `builder.py` and `generator.py` with LF line endings, although both are CRLF files. I restored CRLF, so only the 19 content lines differ. The new test file also uses CRLF, like the other tests.
- **Not touched in this task:** the GMP Backend, System Backend, Flutter app, production configuration and data.
- **Related finding from the previous phase:** my edit to the GMP Backend's `backend/app/routers/gmp_meal_plans.py` converted it from CRLF to LF. Content is unaffected and the tests pass, but I did not touch it now because this task forbids GMP Backend changes. It can be converted back on request.

## 3. Before / after: same profiles, inputs, durations, seeds and fixtures as the experiment

Compared: **before** = the saved original `builder.py`; **experiment** = the exact earlier in-memory variant; **after** = the real file. Script: `scratchpad\variety\compare.py`.

| Profile | Days | Same-snack days (before / experiment / after) | Repeats of new main meals on consecutive days | All consecutive repeats | After = before? |
|---|---|---|---|---|---|
| a-standard | 7/14/30/90 | 0/0/0 | 0/0/0 | 0/0/0 | **identical** |
| b-lower-carb | 7/14/30/90 | 0/0/0 | 0/0/0 | 0/0/0 | **identical** |
| c-higher-energy | 7, 14 | 0/0/0 | 0/0/0 | 0/0/0 | identical |
| c-higher-energy | 30 | 0/0/0 | 1/1/1 | 1/1/1 | identical |
| c-higher-energy | 90 | 0/0/0 | **10/5/5** | 10/5/5 | changed |
| d-two-snacks | 7 / 14 / 30 / 90 | **2/0/0 · 9/0/0 · 18/0/0 · 83/0/0** | 0 | 0 | changed |
| e-meal-history | 7 / 14 / 30 / 90 | 0 | **4/0/0 · 8/0/0 · 17/0/0 · 52/0/0** | 8→4 · 16→8 · 35→18 · 104→52 | changed |
| f, g, h | all | refused, same codes | | | identical |

- **Reproduced:** in all 20 cases, `after` produces plans whose days are **byte-identical** to `experiment`, so the earlier results are reproduced by the real implementation.
- **Profile e:** the remaining consecutive repeats are the patient's own preserved breakfast and modified lunch, which repeat by design. Preserved and modified counts are identical to before (3/14/39 each at 7/30/90 days), and 100 % of new main meals still contain a food the patient already ate.

**Existing evaluation harness** (`scripts/evaluate_meal_plans.py`, profiles p01–p10, 7/14/30/90 days, both libraries; before = a scratch copy of engine 1.2.0 via `--engine-root`)
- Outcomes and expectations are **identical for all 80 cases**. 32 plans have 0 hard violations, and all cases are deterministic.
- **Changed plans, all explained by the two preferences:**
  - dinner next-day repeats 1 → 0: p03 (30 days), p04-vegetarian (90 days), fixture p01 (90 days);
  - p06-history: new-meal next-day repeats halved (for example breakfast 52 → 26 at 90 days), with identical origin counts;
  - p07-two-snacks: only same-day snack choices changed.
- **Pre-existing, unchanged:** the harness exits 1 before **and** after, because it expects p05 (milk and egg allergy) to produce a plan, but p05 is refused by the variety pre-check (`no_valid_day`), as documented in `gmp_meal_plan_evaluation.md`. The small fixture library also refuses some profiles. Nothing new.

**Independent checker** (re-run of the verification-phase `verify_generation.py` on 1.3.0)
- 32 of 32 cases as expected.
- All 20 plans: recomputed item, meal and day totals correct; every slot and daily target met; 0 same-day duplicate main meals; 0 same-day duplicate snacks; re-validated; deterministic.

## 4. Test counts

| Suite | Passed | Failed | Skipped |
|---|---|---|---|
| New `test_meal_plan_variety_preferences.py` | 49 | 0 | 0 |
| ML full suite (with the Bahrain-file and System Backend data paths set) | **2,738** | 0 | 7 |
| GMP Backend with ML | **1,699** | 0 | 87 |
| GMP Backend without ML | **1,624** | 0 | 30 |
| Related ML files after the line-ending restoration (variety, generation, evaluation, USDA demo) | 114 | 0 | 0 |

- **ML counts:** 2,738 = the previous 2,676 + 13 data-path-gated tests (now enabled) + 49 new.
- **The 7 ML skips:** the usual opt-in long evaluations, `hmmlearn`, and the service virtual environment.

**The new tests cover the 9 requested cases**
1. Different snacks in the two snack slots (7/14/30/90 days).
2. One eligible snack still fills both slots (reduced synthetic registry, generous test cap).
3. Every plan valid and deterministic, and refusals unchanged.
4. No next-day repeat of a new main meal when alternatives exist.
5. A repeat is still allowed when only one dinner template exists.
6. Meal-history preservation identical to 1.2.0, with familiar foods kept.
7. Higher energy at 90 days: plans and ≤ 5 repeats.
8. Determinism.
9. 11 golden hashes from engine 1.2.0: a, b (all durations) and c (7/14/30) are byte-identical.

**Check that the tests detect the change:** run against the old engine, exactly the 10 behaviour tests fail (version, snack variety, avoid yesterday, higher energy) and the 39 safety, preservation and unchanged-plan tests pass.

**Production unchanged:**
- all production registries and approvals are empty;
- the demo catalogue is not accepted as production;
- the production engine configuration still has no registry or policy, so it refuses;
- the demo app still requires its flag.

## 5. Behaviour changes outside the intended scope

- **Plans:** none beyond the two preferences. Changed plans occur only where a same-day snack repeat or a next-day repeat of a new main meal existed; all other plans are byte-identical.
- **Engine version:** plan metadata now records `engine_version: "1.3.0"`.
- **Existing documents:** `gmp_usda_demo_results.md` and `gmp_meal_plan_evaluation.md` describe engine 1.2.0 results. They were not regenerated, because you asked for no other changes.

## 6. Git status

| Repository | Before | After |
|---|---|---|
| ML | `ml-improvements` / `59020ae`, 94 changed paths | same branch and HEAD, 95 = the same 94 + `?? tests/test_meal_plan_variety_preferences.py` (`builder.py` and `generator.py` were already uncommitted) |
| GMP Backend | `gmp-stage1-contracts` / `c5a1ca9`, 60 | identical |
| System Backend | `main` / `efd1e25`, 75 | identical |

## 7. Confirmation

No commit, push, deploy, reset, stash, discard, clean or branch change. All existing uncommitted work and backups were preserved. No other improvements were made. Scratch files (comparison script, engine-1.2.0 copy, logs) are in `<local temporary folder>`.
