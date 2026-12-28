# GMP — Final Meal-Plan Product Quality Improvements

Date: 2026-12-24 · Isolated demo environment, synthetic patients only · No commit, push or deploy · ML engine unchanged.

> Engineering demo only. Synthetic patients and test targets; test-only templates; real USDA SR Legacy records not
> reviewed for allergens or diet. No clinical validation. No glucose-based personalisation.

## Summary

| Task | Root cause | Outcome |
|---|---|---|
| 1. Meal names | Every template already has a required `name_en`, but the plan contract stores only `template_id` + `version`, and no API response included the name | **Implemented.** The backend adds the names to each response from its pinned template registry; Flutter shows them above the ingredients |
| 2. Arabic food names | None of the 25 USDA foods has an Arabic name. The 41 template Arabic names are unreviewed drafts | **Not invented.** English fallback; unreviewed drafts withheld; full review list in the appendix |
| 3. Snack variety | **A ranking issue, not a data shortage.** Within one day, a meal already placed in `snack_1` is ranked the same as before for `snack_2`; "used today" only counts toward the 3-per-7-days cap | **Fix proven in a scratch experiment** (same snack twice in a day: 83 → 0 days over 90). **Not applied:** it changes ML ranking, which needs your separate approval |
| 4. Mobile layout | The earlier "cannot scroll to the bottom at 360 px" was a **browser-automation artefact**: the old driver re-applied the viewport override at every command. No app defect | Verified at 360, 390, 500 and 1280 px in English and Arabic. One genuine small defect fixed: right-to-left alignment of English server text |
| 5. Repetition policy | Documented below. Familiarity ranks above recent use | Recommendation with measured trade-offs; **no ranking change** |

---

## 1. Meal naming

**What existed**
- `MealTemplate.name_en` is required (1–120 characters) and `name_ar` is optional ([templates.py:50-51](diabetes_ml_dataset/dms_ml/meal_plan/templates.py)).
- All 41 demo templates have a `name_en`, written during the USDA demo phase.
- These names list exactly the template's own ingredients (for example "Plain whole-milk yogurt with banana"). They are not dish names derived from ingredient combinations at run time.

**What was missing**
- The stored plan (`meal.template = {template_id, version}`) carries no name.
- The API responses carried no name either.

**Smallest compatible change (implemented)**
- **GMP Backend:** an optional `meal_names` list on `POST /gmp/meal-plans` (generated), `GET /gmp/meal-plans/active` and `GET /gmp/meal-plans/{plan_id}`.
  - Each entry has `template_id`, `version`, `name_en` and `name_ar`, read from the engine's **pinned registry**.
  - A name is matched only when **both template id and version** match the stored plan.
  - It is added to the response only: the stored plan, its content hash and every nutrient value are unchanged.
  - **Arabic rule:** `name_ar` is sent only when the template's review record is `reviewed`. Demo templates are `synthetic_test`, so `name_ar = null`.
  - **Production:** there is no approved registry, so the list is empty.
- **Flutter:**
  - Parses `meal_names`, which is optional, so older responses still work.
  - Shows the name in bold above the ingredient lines; ingredients and quantities stay visible.
  - The patient's own meals (no template) show no name.
  - In Arabic, it shows `nameAr` only when sent; otherwise `nameEn`.

## 2. Arabic food names

- **Foods:** 25 of 25 have `name_ar = null`. No Arabic name exists in the USDA source.
- **Templates:** 41 of 41 have Arabic drafts, written by the engineering assistant, not by a translator. They are **not verified**, so they are withheld. (Correction: the earlier backend-demo report said template names "do have Arabic" without saying the drafts were unreviewed.)
- **Interface:** the Arabic UI shows English food and meal names, left-to-right but aligned to the right edge.
- **Review list:** both full lists are in the appendix, for later review. A reviewer marking a template `reviewed` (in a production registry) would make its Arabic name appear automatically.

## 3. Snack variety

**Inspection**
- **Snack templates:** 11 snack templates are eligible for the two-snack profile (d), so there is no data shortage.
- **Candidate filtering:** templates are removed only for allergy, restriction or slot-target reasons.
- **Portions:** permitted variants only.
- **Validation:** V01–V21. No validator rule forbids a repeated snack, and none should be weakened.

**Root cause** ([builder.py:186-216](diabetes_ml_dataset/dms_ml/meal_plan/builder.py))
- `ranked` is computed once per day from the previous days only (`recent`, `last_used`).
- Inside the day, `used` is checked only against the cap (`recent + used >= 3`).
- So `snack_2` sees `snack_1`'s meal still at the top of its ranking and picks it again, until the 3-per-7-days cap blocks it.

**Candidate fix (tested in memory only; repository unchanged)**
- **Change:** inside the day search, a stable sort that moves a meal already placed **today** behind the others, while origin and familiarity stay first.
- **Safety:** the meal stays allowed, so no feasible plan can become infeasible. Deterministic, and no validation change.

| Profile d (two snacks) | 7 days | 14 | 30 | 90 |
|---|---|---|---|---|
| Days with the same snack twice: now | 2 | 9 | 18 | 83 |
| With the fix | 0 | 0 | 0 | 0 |

- All other profiles: identical metrics.
- All 20 plans: 0 hard violations, re-validated, deterministic.
- All 12 refusals unchanged.
- Script: `scratchpad\quality\snack_experiment.py`.

**Recommendation:** approve this one-line ranking change separately. It would touch `dms_ml/meal_plan/builder.py` plus one test, and it would change the generated plans of multi-snack profiles only.

## 4. Mobile layout (real headless Chrome, single-session driver)

Driver: `scratchpad\quality\drive.mjs`. One DevTools session per run, clicks found by text through Flutter's accessibility tree, and both wheel and touch-drag scrolling.

| Width | English | Arabic RTL |
|---|---|---|
| 360×640 | Top, middle and bottom (to "Plan history") reached by wheel; touch drag back to the top works (q05–q08) | Top, middle and bottom reached (q18–q20) |
| 390×844 | Plan generated through the UI; bottom reached (q02–q04) | covered by a widget test |
| 500×900 | q14 | q21 |
| 1280×900 (desktop) | All 7 day chips visible; full-width cards (q15–q17) | q22 |

- **Earlier scroll limitation:** with one session, scrolling works at every size, so the earlier failure was the old driver re-applying the viewport override before each command. **Not an app defect.**
- **Genuine defect fixed:** in the Arabic layout, English text from the server (meal name, disclaimer) was left-aligned, while the ingredient lines beside it were right-aligned. The new helper `_serverText` keeps the text's own direction, so punctuation stays correct, and aligns it with the layout's reading edge.
- **Not changed (by design, not defects):**
  - on desktop, cards stretch to the full width (no maximum width);
  - long USDA descriptions wrap to 2 lines at 360 px.

## 5. Repetition policy (current behaviour; no change made)

| Topic | Current behaviour |
|---|---|
| Same-day duplicate main meals | **No explicit rule.** There are none in practice because breakfast, lunch and dinner templates are separate in the data (each template has one meal type) |
| Same-day duplicate snacks | Allowed. Happens often with 2 snacks (section 3) |
| Consecutive-day repeats | **No rule.** "Recent use" is a ranking *preference*: fewer uses in the window, then used least recently |
| Familiar meals | Ranked **above** recent use (rank 3 vs 4): templates with foods the patient already ate are preferred |
| Patient's own meals | Highest priority (preservation order keep → portion → substitution → new). They repeat by design up to the cap |
| Maximum use | Hard limit: each meal at most **3 times in any 7 days** (synthetic policy) |
| Higher energy (c) | Few dinner templates reach the higher-energy dinner range within the 1.5× portion limit, so 1 repeat at 30 days and 10 at 90 days |

**Measured trade-off (in-memory experiment, `repetition_experiment.py`)**
- **Variant tested:** snack fix + "avoid the exact new meal used yesterday", ranked above familiarity. The patient's own meals keep absolute priority.

| Repeats of new main meals on consecutive days | e 7 days | e 30 | e 90 | c 90 |
|---|---|---|---|---|
| Current | 4 | 17 | 52 | 10 |
| With "avoid yesterday" | 0 | 0 | 0 | 5 |

- **Profile e:** the share of new main meals containing a familiar food stays 100 %, and its remaining repeats are the patient's own preserved meals (by design).
- **All variants:** valid, deterministic, and the same refusals.

**Recommendation for the team**
- Familiarity helps patients follow a plan; variety helps nutrition and acceptance. Today, familiarity wins outright, so a patient with meal history can get the same familiar new meal 3 days running.
- **Suggested policy:**
  1. **Never repeat the same snack in one day** when another eligible snack exists (the section 3 fix).
  2. **Avoid repeating yesterday's new meal** when an alternative exists, ranked above familiarity, as a preference rather than a hard rule, so feasibility is unchanged.
  3. **Keep the patient's own meals first** and keep the 3-per-7-days cap.
- Both changes are small and measured above, but they change engine ranking and the plans produced for the affected profiles, so they need explicit approval. Higher-energy repetition needs **more approved dinner templates** (data), not a ranking change.

## Changes implemented and files modified

| Repository | File | Change |
|---|---|---|
| GMP Backend (`Documents\patient_interface`) | `backend/app/routers/gmp_meal_plans.py` | `_meal_names()`; `meal_names` on generated, active and single-plan responses |
| GMP Backend | `backend/tests/test_gmp_demo.py` | +2 tests (names from the registry with exact version; unreviewed Arabic withheld; reviewed Arabic exposed; production empty) |
| System Backend (`Documents\DMS_System_Backend`) | `patient_interface/lib/gmp_meal_plan.dart` | `GmpMeal.nameEn/nameAr`; `GmpPlan.parse(mealNames:)`; generated and active responses pass `meal_names` |
| System Backend | `patient_interface/lib/gmp_meal_plan_screen.dart` | Meal name shown above the ingredients; `_serverText` (own direction, layout-edge alignment) for names and disclaimers |
| System Backend | `patient_interface/test/gmp_meal_plan_test.dart` | +7 tests (names shown, version match, ingredients kept, Arabic fallback, old-backend compatibility, 4 phone-size cases) and alignment assertions |
| Reports | `Documents\GMP_audits\GMP_MEAL_PLAN_PRODUCT_QUALITY_REPORT.md` | This report |

- **ML repository:** no changes.
- **Registrant files:** the 7 Flutter desktop registrant files were restored from backup after builds and tests.

## Tests and results

| Suite | Result |
|---|---|
| GMP Backend with ML | **1,699 passed**, 87 skipped, 0 failed (1,697 before + 2) |
| GMP Backend without ML | **1,624 passed**, 30 skipped, 0 failed |
| Flutter `flutter test` | **213 passed**, 2 skipped, 0 failed (206 before + 7) |
| Flutter `flutter analyze` | No issues |
| Flutter end-to-end test against the real demo backend (test runner) | 1 passed |
| ML suite | Not rerun: no ML file was changed (last run 2,676 passed, 0 failed) |
| Release web builds | Not rebuilt: no demo code changed. Isolation was verified in the previous phase |

## Before / after (screenshots, real headless Chrome)

| | Path |
|---|---|
| **Before**: slot and ingredients only (English) | `…\scratchpad\final\s06_a_scroll1.png` |
| **Before**: Arabic, English disclaimer mis-punctuated, no names | `…\scratchpad\final\s19_ar_a_scroll.png` |
| **After**: 390 px, names above ingredients | `…\scratchpad\quality\q02_a_plan_390_top.png`, `q04_a_plan_390_bottom.png` |
| **After**: 360 px bottom reached; touch drag | `…\scratchpad\quality\q07_360_bottom.png`, `q08_360_dragged_back_top.png` |
| Arabic 360 px, before the alignment fix | `…\scratchpad\quality\q10_360_ar_mid.png`, `q11_360_ar_bottom.png` |
| Arabic 360 px, **after** the alignment fix | `…\scratchpad\quality\q19_360_ar_mid_after.png`, `q20_360_ar_bottom_after.png` |
| Desktop (English / Arabic) | `…\scratchpad\quality\q15_desktop_top.png`, `q22_desktop_ar_top.png` |

`…` = `<local temporary folder>`. This scratch folder is temporary: copy any screenshots you want to keep.

**Example (patient A, Day 1 breakfast)**
- Before: "Breakfast" followed by the ingredient lines.
- After: "Breakfast", then **"Hard-boiled egg with whole-wheat pita, tomato and olive oil"**, then the unchanged lines: egg 50 g, whole-wheat pita 64 g, tomato 62 g, olive oil 4.5 g, 296.1 kcal · 38.7 g.

## Remaining data dependencies

1. **Arabic names:** 25 USDA foods and 41 templates need a qualified translator or reviewer (appendix).
2. **Reviewed templates:** template names come from test-only demo templates. Production needs reviewed templates, which carry reviewed names.
3. **Higher-energy dinners:** more approved dinner templates are needed to reduce repetition for higher-energy targets.
4. **Approvals needed for ranking changes:** the snack-variety fix and the "avoid yesterday" preference.

## Readiness for the engineering demonstration

**Ready.** Meals now show their template names, ingredients and quantities remain visible, Arabic layout and alignment are correct, and the layout works from 360 px to desktop. All tests pass and production stays isolated. Known, explained limitations to mention during the demo:
- English food and meal names in the Arabic UI;
- the same snack twice in a day for two-snack profiles (fix ready, awaiting approval);
- familiar-meal repeats for patients with meal history.

## Git status

| Repository | Before | After |
|---|---|---|
| ML | `ml-improvements` / `59020ae`, 94 changed paths | identical (94, same list) |
| GMP Backend | `gmp-stage1-contracts` / `c5a1ca9`, 60 | identical (both edited files were already uncommitted) |
| System Backend | `main` / `efd1e25`, 75 | identical (all edited files were already uncommitted) |

No reset, stash, discard, commit, push, deploy or branch change. Production configuration and data untouched. All processes I started (demo backend, static server, Chrome) are stopped.

---

## Appendix — Missing / unreviewed Arabic translations

### A. USDA foods - no Arabic name exists (25 of 25)

| # | USDA FDC id | English name (USDA description, kept as is) | Arabic name |
|---|---|---|---|
| 1 | 171688 | Apples, raw, with skin (Includes foods for USDA's Food Distribution Program) | missing |
| 2 | 173944 | Bananas, raw | missing |
| 3 | 174915 | Bread, pita, white, enriched | missing |
| 4 | 174916 | Bread, pita, whole-wheat | missing |
| 5 | 171077 | Chicken, broiler or fryers, breast, skinless, boneless, meat only, raw | missing |
| 6 | 171477 | Chicken, broilers or fryers, breast, meat only, cooked, roasted | missing |
| 7 | 173757 | Chickpeas (garbanzo beans, bengal gram), mature seeds, cooked, boiled, without salt | missing |
| 8 | 173756 | Chickpeas (garbanzo beans, bengal gram), mature seeds, raw | missing |
| 9 | 168409 | Cucumber, with peel, raw | missing |
| 10 | 173424 | Egg, whole, cooked, hard-boiled | missing |
| 11 | 171287 | Egg, whole, raw, fresh | missing |
| 12 | 172421 | Lentils, mature seeds, cooked, boiled, without salt | missing |
| 13 | 172420 | Lentils, raw | missing |
| 14 | 169247 | Lettuce, cos or romaine, raw | missing |
| 15 | 171265 | Milk, whole, 3.25% milkfat, with added vitamin D | missing |
| 16 | 171413 | Oil, olive, salad or cooking | missing |
| 17 | 170000 | Onions, raw | missing |
| 18 | 169097 | Oranges, raw, all commercial varieties | missing |
| 19 | 170440 | Potatoes, boiled, cooked without skin, flesh, without salt | missing |
| 20 | 170026 | Potatoes, flesh and skin, raw | missing |
| 21 | 169756 | Rice, white, long-grain, regular, raw, unenriched | missing |
| 22 | 169757 | Rice, white, long-grain, regular, unenriched, cooked without salt | missing |
| 23 | 170457 | Tomatoes, red, ripe, raw, year round average | missing |
| 24 | 170886 | Yogurt, plain, low fat | missing |
| 25 | 171284 | Yogurt, plain, whole milk | missing |

### B. Demo meal templates - Arabic DRAFTS, unreviewed, NOT shown (41 of 41)

These drafts were written during the USDA demo phase by the engineering assistant, not by a translator. The backend withholds them (review status `synthetic_test`). A reviewer can approve, correct or replace each one.

| # | Template | Meal type | English name (shown) | Arabic draft (withheld) |
|---|---|---|---|---|
| 1 | MT-T-USDA-BRK-CHICKPEAPITA | breakfast | Boiled chickpeas with whole-wheat pita, tomato and olive oil | حمص مسلوق مع خبز بيتا أسمر وطماطم وزيت زيتون |
| 2 | MT-T-USDA-BRK-EGGLETTUCEPITA | breakfast | Hard-boiled eggs with white pita, lettuce and cucumber | بيض مسلوق مع خبز بيتا أبيض وخس وخيار |
| 3 | MT-T-USDA-BRK-EGGPITA | breakfast | Hard-boiled eggs with white pita, tomato and cucumber | بيض مسلوق مع خبز بيتا أبيض وطماطم وخيار |
| 4 | MT-T-USDA-BRK-EGGWWPITA | breakfast | Hard-boiled egg with whole-wheat pita, tomato and olive oil | بيضة مسلوقة مع خبز بيتا أسمر وطماطم وزيت زيتون |
| 5 | MT-T-USDA-BRK-LFYOGAPPLE | breakfast | Low-fat plain yogurt with apple | لبن زبادي قليل الدسم مع تفاح |
| 6 | MT-T-USDA-BRK-MILKBANANAPITA | breakfast | Whole milk with banana and whole-wheat pita | حليب كامل مع موز وخبز بيتا أسمر |
| 7 | MT-T-USDA-BRK-MILKPITA | breakfast | Whole milk with whole-wheat pita and cucumber | حليب كامل مع خبز بيتا أسمر وخيار |
| 8 | MT-T-USDA-BRK-YOGBANANA | breakfast | Plain whole-milk yogurt with banana | لبن زبادي كامل الدسم مع موز |
| 9 | MT-T-USDA-BRK-YOGORANGE | breakfast | Plain whole-milk yogurt with orange | لبن زبادي كامل الدسم مع برتقال |
| 10 | MT-T-USDA-DIN-CHICKPEACHK | dinner | Boiled chickpeas with roasted chicken breast and tomato | حمص مسلوق مع صدر دجاج مشوي وطماطم |
| 11 | MT-T-USDA-DIN-CHICKPEARICE | dinner | Boiled chickpeas with rice and onion | حمص مسلوق مع أرز وبصل |
| 12 | MT-T-USDA-DIN-CHKLENTIL | dinner | Roasted chicken breast with boiled lentils and tomato | صدر دجاج مشوي مع عدس مسلوق وطماطم |
| 13 | MT-T-USDA-DIN-CHKPOTATOSALAD | dinner | Roasted chicken breast with boiled potato, lettuce and tomato | صدر دجاج مشوي مع بطاطا مسلوقة وخس وطماطم |
| 14 | MT-T-USDA-DIN-CHKRICECUCUMBER | dinner | Roasted chicken breast with rice, cucumber and olive oil | صدر دجاج مشوي مع أرز وخيار وزيت زيتون |
| 15 | MT-T-USDA-DIN-EGGPITASALAD | dinner | Hard-boiled eggs with white pita, tomato, cucumber and lettuce | بيض مسلوق مع خبز بيتا أبيض وطماطم وخيار وخس |
| 16 | MT-T-USDA-DIN-EGGPOTATO | dinner | Hard-boiled eggs with boiled potato, lettuce and tomato | بيض مسلوق مع بطاطا مسلوقة وخس وطماطم |
| 17 | MT-T-USDA-DIN-EGGPOTATOOIL | dinner | Hard-boiled eggs with boiled potato, lettuce and olive oil | بيض مسلوق مع بطاطا مسلوقة وخس وزيت زيتون |
| 18 | MT-T-USDA-DIN-LENTILPITAOIL | dinner | Boiled lentils with whole-wheat pita and olive oil | عدس مسلوق مع خبز بيتا أسمر وزيت زيتون |
| 19 | MT-T-USDA-DIN-YOGPITASALAD | dinner | Whole-milk yogurt with whole-wheat pita, cucumber, tomato and lettuce | لبن زبادي كامل مع خبز بيتا أسمر وخيار وطماطم وخس |
| 20 | MT-T-USDA-MAIN-CHICKPEAPOTATO | dinner | Boiled chickpeas with boiled potato, cucumber and lettuce | حمص مسلوق مع بطاطا مسلوقة وخيار وخس |
| 21 | MT-T-USDA-MAIN-LENTILPITA | dinner | Boiled lentils with whole-wheat pita, tomato and lettuce | عدس مسلوق مع خبز بيتا أسمر وطماطم وخس |
| 22 | MT-T-USDA-LUN-CHKCHICKPEA | lunch | Roasted chicken breast with chickpeas, lettuce and tomato | صدر دجاج مشوي مع حمص وخس وطماطم |
| 23 | MT-T-USDA-LUN-CHKLENTILPITA | lunch | Roasted chicken breast with boiled lentils and whole-wheat pita | صدر دجاج مشوي مع عدس مسلوق وخبز بيتا أسمر |
| 24 | MT-T-USDA-LUN-CHKPITASALAD | lunch | Roasted chicken breast with whole-wheat pita, lettuce, tomato and cucumber | صدر دجاج مشوي مع خبز بيتا أسمر وخس وطماطم وخيار |
| 25 | MT-T-USDA-LUN-CHKPOTATO | lunch | Roasted chicken breast with boiled potato and cucumber | صدر دجاج مشوي مع بطاطا مسلوقة وخيار |
| 26 | MT-T-USDA-LUN-EGGRICE | lunch | Hard-boiled eggs with rice and cucumber | بيض مسلوق مع أرز وخيار |
| 27 | MT-T-USDA-LUN-LENTILRICE | lunch | Boiled lentils with rice and onion | عدس مسلوق مع أرز وبصل |
| 28 | MT-T-USDA-MAIN-CHICKPEASALAD | lunch | Chickpea salad with tomato, cucumber, onion, olive oil and pita | سلطة حمص مع طماطم وخيار وبصل وزيت زيتون وخبز بيتا |
| 29 | MT-T-USDA-MAIN-CHKRICE | lunch | Roasted chicken breast with rice, lettuce and tomato | صدر دجاج مشوي مع أرز وخس وطماطم |
| 30 | MT-T-USDA-MAIN-LENTILONION | lunch | Boiled lentils with onion and olive oil | عدس مسلوق مع بصل وزيت زيتون |
| 31 | MT-T-USDA-SNK-APPLE | snack | Apple | تفاحة |
| 32 | MT-T-USDA-SNK-APPLEMILK | snack | Apple with whole milk | تفاحة مع حليب كامل الدسم |
| 33 | MT-T-USDA-SNK-BANANA | snack | Banana | موزة |
| 34 | MT-T-USDA-SNK-LFYOGBANANA | snack | Plain low-fat yogurt with banana | لبن زبادي قليل الدسم مع موز |
| 35 | MT-T-USDA-SNK-LFYOGURT | snack | Plain low-fat yogurt | لبن زبادي قليل الدسم |
| 36 | MT-T-USDA-SNK-MILK | snack | Whole milk | حليب كامل الدسم |
| 37 | MT-T-USDA-SNK-ORANGE | snack | Orange | برتقالة |
| 38 | MT-T-USDA-SNK-PITAYOGURT | snack | Whole-wheat pita with plain whole-milk yogurt | خبز بيتا أسمر مع لبن زبادي كامل الدسم |
| 39 | MT-T-USDA-SNK-YOGCUCUMBER | snack | Plain whole-milk yogurt with cucumber | لبن زبادي كامل الدسم مع خيار |
| 40 | MT-T-USDA-SNK-YOGORANGE | snack | Plain whole-milk yogurt with orange | لبن زبادي كامل الدسم مع برتقال |
| 41 | MT-T-USDA-SNK-YOGURT | snack | Plain whole-milk yogurt | لبن زبادي كامل الدسم |
