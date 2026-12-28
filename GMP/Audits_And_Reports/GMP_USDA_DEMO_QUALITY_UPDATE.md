# GMP USDA Demo: Meal Quality and Variety Update

- **Date:** 2026-12-23
- **Repository changed:** ML only, and only demo data in `tests/` plus the generated results document.
- **Not changed:** the engine and the policy. All data is SYNTHETIC / TEST-ONLY.

## Changes

1. **Lunch and dinner templates made disjoint.** The 5 former lunch/dinner templates are now lunch-only or
   dinner-only, at version 1.1.0. A main meal therefore cannot appear twice on one day.
2. **23 templates added**, giving 41 in total (9 breakfast, 9 lunch, 12 dinner, 11 snack). They use only the existing
   25 USDA records, with each quantity being one USDA household measure (or two of the same measure), traceable as
   (FDC ID, portion ID, multiplier). Five of them are "fuller" dinner and lunch combinations, so higher test targets
   need less engine scaling.
3. **One regression test** in `tests/test_gmp_usda_demo.py`: lunch and dinner are disjoint; the three main profiles
   have no same-day duplicate, no next-day repeat, and stay within the weekly cap.

## Before / after (7-day plans)

| Profile | Distinct meals | Same-day duplicate days | Next-day repeats | Max uses of one meal / 7 days | Items scaled above 1.2× | Max scale |
|---|---|---|---|---|---|---|
| a-standard | 18 → **28** | 2 → **0** | 0 → 0 | 3 → **1** | 4.7% → **0%** | 1.32 → 1.11 |
| b-lower-carb | 17 → **28** | 3 → **0** | 0 → 0 | 3 → **1** | 4.5% → **0%** | 1.40 → 1.11 |
| c-higher-energy | 14 → **26** | 2 → **0** | 6 → **0** | 3 → **2** | 49.5% → **22%** | 1.54 → 1.51 |

**30-day plans:**

| Profile | Same-day duplicate days | Next-day repeats | Distinct meals |
|---|---|---|---|
| a-standard | 12 → 0 | 4 → 0 | 18 → 41 |
| b-lower-carb | 9 → 0 | 0 → 0 | 18 → 41 |
| c-higher-energy | 8 → 0 | 24 → 1 | 16 → 33 |

**Compatible meals per slot** (standard profile): breakfast 5 → 9, snack 6 → 11, lunch 6 → 9, dinner 6 → 12.

**Every plan:**
- 0 hard violations;
- independent re-validation 22/22;
- deterministic;
- no missing meals.

## Portion review

- **Why the large portions occur:** the synthetic higher-energy targets (daily minimum 1,500 kcal, dinner minimum
  380 kcal) are above most combinations at their USDA-measure amounts. The engine therefore picks permitted portion
  variants up to the *synthetic test policy* maximum of 1.5×. Examples: chicken breast 195 g, lentils 240–295 g,
  boiled potato 235 g.
- **Why the ratio can exceed 1.5:** the policy rounds amounts to 5 g. For small reference amounts this gives ratios
  slightly above 1.5 (for example cucumber 52 g × 1.5 = 78 → 80 g, ratio 1.54), and the validator (V16) accepts
  exactly these rounded amounts.
- **Effect of the fuller templates:** scaled items fell from 49.5% to 22% for this profile. The standard and
  lower-carb profiles now use measure amounts or close to them (at most 1.11×).
- **No new portion limit was introduced.** A tighter demo-only scale limit would be a labelled *test policy* choice;
  it was not needed.

## Differentiation (30-day plans)

- **Identical slot-days between profile pairs:** 0–8%.
- **Totals follow each profile's own synthetic targets:**

  | Profile | Daily energy (kcal) | Daily carbohydrate (g) |
  |---|---|---|
  | lower-carb | 1,050–1,205 | 119–145 |
  | standard | 1,118–1,280 | 122–173 |
  | higher-energy | 1,501–1,532 | 164–236 |

- **No glucose-based personalisation** is used or claimed.

## Tests

| Suite | Result |
|---|---|
| Demo, evaluation, generation, architecture and provenance tests | **216 passed** |
| GMP Backend with the ML library | **1,691 passed, 87 skipped** (unchanged) |

- The full ML suite was not rerun: no shared library code changed (the last full run gave 2,684 passed, 0 failed, 7
  skipped).
- **Two tooling notes:**
  - One run stalled because of a shell pipe (`| head`) on Windows; it was rerun without pipes.
  - The 216-test run shows a 2 h 15 min wall time because the computer was asleep. The same files took about 50
    seconds earlier.

## Changed files (ML repo)

- `tests/gmp_usda_demo.py`: 23 new templates; 5 templates re-typed (version 1.1.0); `Spec.version`.
- `tests/test_gmp_usda_demo.py`: +1 test.
- `docs/meal_recommendation/evaluation/gmp_usda_demo_results.md`: regenerated.

Git status is unchanged in count (ML 92, GMP Backend 58, System Backend 70). Nothing was committed or pushed.

## Remaining limitations

- **Two-snack profile:** on 2 of 7 days the same snack fills both snack slots. Both slots have meal type "snack", so
  data alone cannot separate them. Preventing it needs either a small ranking preference in the engine or a
  same-day variety rule (a product decision).
- **Same main food twice in a day:** for example lentils at lunch and dinner in two different templates (higher-energy,
  day 1). Variety is counted per meal, not per ingredient; an ingredient rule would be a product decision.
- **Larger portions for the higher-energy profile,** as explained above.
- **Not reviewed for patients:** ingredients have no allergen or dietary review (fail-closed refusals remain).
  Template quantities are measures, not recommended servings.
