# GMP Candidate Food Catalogue - Validation and Approval Report

**Status: CANDIDATE - prepared by the GMP engineering team for review. Nothing in this document is clinically reviewed, approved or validated, and no doctor approval is recorded or implied.**

Catalogue `gmp-candidate-catalogue` v1.0.0: 39 foods, sha256 `443e981f58a5541f...`; allergen evidence gmp-allergen-evidence@1.0.0 a13c1ce9c0e65b7d801887a100396443...

This is a REVIEW VIEW built from the single sources of truth (pinned USDA source + food reviews + allergen evidence). It is not an engine input: production generation and replacement read only a catalogue published from APPROVED food reviews and pinned in `PRODUCTION_CATALOGUES` (empty).

## 1. Validation result

All checks passed: no duplicate canonical ids, no duplicate source records or names, basis 100 g for every food, every nutrient unit as expected (kcal / g), every value and its source attribution equal to the raw USDA record, missing values kept as missing (never 0), allergen statuses equal to the evidence, no food marked approved without an approved review, no candidate food production-usable.

## 2. Completeness

- Engine nutrients reported: 177 of 195; missing: 18 (all fibre - fibre has no target under D6, so a missing value never excludes a food on its own).
- Values needing explicit acceptance (D1 / D3 / D7 flags): 18.
- Foods with a USDA household measure: 21 of 39.
- Approved foods: 0 of 39 (review status of all: ['imported']).

## 3. Foods

| Food | Id | Composition | Energy kcal | Carbs g | Protein g | Fat g | Fibre g | Basis (E/C/P/F/Fi) | Measures | Allergen P/?/A | Needs acceptance | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Bananas, ripe and slightly ripe, raw | `usda_fdc:1105314` | single_commodity_fresh | 97 | 23 | 0.74 | 0.29 | 1.7 | calc/calc/calc/meas/meas | 1 | 0/14/0 | 0 | imported / not_approved |
| Apples, gala, with skin, raw | `usda_fdc:1750341` | single_commodity_fresh | 54.8669 | 14.7681 | 0.132812 | 0.15 | 2.109 | calc/calc/calc/meas/meas | 0 | 0/14/0 | 1 | imported / not_approved |
| Spinach, baby | `usda_fdc:1999632` | single_commodity_fresh | 20.7285 | 2.40632 | 2.85188 | 0.6188 | 1.558 | calc/calc/calc/meas/meas | 0 | 0/14/0 | 1 | imported / not_approved |
| Carrots, baby, raw | `usda_fdc:2258587` | single_commodity_fresh | 38.251 | 9.0787 | 0.805 | 0.1375 | 2.694 | calc/calc/calc/meas/meas | 0 | 0/14/0 | 1 | imported / not_approved |
| Peanut butter, creamy | `usda_fdc:2262072` | processed_or_multi_ingredient | 589.383 | 22.7038 | 23.9912 | 49.43 | 6.323 | calc/calc/calc/meas/meas | 0 | 1/13/0 | 1 | imported / not_approved |
| Nuts, walnuts, English, halves, raw | `usda_fdc:2346394` | single_commodity_other | 678.664 | 10.9096 | 14.5644 | 69.74 | 5.21 | calc/calc/calc/meas/meas | 0 | 1/13/0 | 1 | imported / not_approved |
| Oats, whole grain, rolled, old fashioned | `usda_fdc:2346396` | single_commodity_other | 378.866 | 68.6576 | 13.4964 | 5.89 | not available | calc/calc/calc/meas/- | 0 | 1/13/0 | 1 | imported / not_approved |
| Potatoes, gold, without skin, raw | `usda_fdc:2346403` | single_commodity_fresh | 71.5752 | 15.9624 | 1.8125 | 0.2638 | not available | calc/calc/calc/meas/- | 0 | 0/14/0 | 1 | imported / not_approved |
| Sweet potatoes, orange flesh, without skin, raw | `usda_fdc:2346404` | single_commodity_fresh | 77.3573 | 17.3279 | 1.57812 | 0.375 | not available | calc/calc/calc/meas/- | 0 | 0/14/0 | 1 | imported / not_approved |
| Cucumber, with peel, raw | `usda_fdc:2346406` | single_commodity_fresh | 13.9349 | 2.9525 | 0.625 | 0.1775 | not available | calc/calc/calc/meas/- | 0 | 0/14/0 | 1 | imported / not_approved |
| Strawberries, raw | `usda_fdc:2346409` | single_commodity_fresh | 32.6656 | 7.96438 | 0.640625 | 0.22 | not available | calc/calc/calc/meas/- | 0 | 0/14/0 | 1 | imported / not_approved |
| Rice, brown, long grain, unenriched, raw | `usda_fdc:2512380` | single_commodity_other | 368.358 | 76.688 | 7.25305 | 3.306 | 3.021 | calc/calc/calc/meas/meas | 0 | 0/14/0 | 1 | imported / not_approved |
| Rice, white, long grain, unenriched, raw | `usda_fdc:2512381` | single_commodity_other | 369.637 | 80.3131 | 7.03885 | 1.033 | 0.1488 | calc/calc/calc/meas/meas | 0 | 0/14/0 | 1 | imported / not_approved |
| Lentils, dry | `usda_fdc:2644283` | single_commodity_other | 350.933 | 62.1713 | 23.5688 | 1.925 | not available | calc/calc/calc/meas/- | 0 | 0/14/0 | 1 | imported / not_approved |
| Chickpeas (garbanzo beans, bengal gram), canned, sodium added, drained and rinsed | `usda_fdc:2644288` | processed_or_multi_ingredient | 132.972 | 20.3203 | 7.01875 | 3.096 | not available | calc/calc/calc/meas/- | 0 | 0/14/0 | 1 | imported / not_approved |
| Fish, salmon, sockeye, wild caught, raw | `usda_fdc:2684440` | single_commodity_other | 136.222 | 0 | 22.3 | 4.936 | not available | calc/calc/calc/meas/- | 0 | 1/13/0 | 1 | imported / not_approved |
| Squash, summer, green, zucchini, includes skin, raw | `usda_fdc:2685568` | single_commodity_fresh | 16 | 3.27 | 0.984375 | 0.205 | 0.7525 | calc/calc/calc/meas/meas | 0 | 0/14/0 | 1 | imported / not_approved |
| Bread, 100% whole wheat, commercial | `usda_fdc:2758994` | processed_or_multi_ingredient | 261.088 | 44.4595 | 12.9375 | 3.5 | 5.9 | calc/calc/calc/meas/meas | 0 | 1/13/0 | 1 | imported / not_approved |
| Pasta, dry, whole grain, spaghetti | `usda_fdc:2759000` | processed_or_multi_ingredient | 376.264 | 72.6435 | 15.4375 | 2.66 | 8.8 | calc/calc/calc/meas/meas | 0 | 1/13/0 | 1 | imported / not_approved |
| Tomatoes, grape, raw | `usda_fdc:321360` | single_commodity_fresh | 27 | 5.51 | 0.83 | 0.63 | 2.1 | calc/calc/calc/meas/meas | 2 | 0/14/0 | 0 | imported / not_approved |
| Beans, snap, green, canned, regular pack, drained solids | `usda_fdc:321611` | processed_or_multi_ingredient | 21 | 4.11 | 1.04 | 0.39 | not available | calc/calc/calc/meas/- | 1 | 0/14/0 | 0 | imported / not_approved |
| Nuts, almonds, dry roasted, with salt added | `usda_fdc:323294` | processed_or_multi_ingredient | 620 | 16.2 | 20.4 | 57.8 | 11 | calc/calc/calc/meas/meas | 1 | 1/13/0 | 0 | imported / not_approved |
| Peaches, yellow, raw | `usda_fdc:325430` | single_commodity_fresh | 42 | 10.1 | 0.91 | 0.27 | 1.5 | calc/calc/calc/meas/meas | 6 | 0/14/0 | 0 | imported / not_approved |
| Cheese, cheddar | `usda_fdc:328637` | processed_or_multi_ingredient | 408 | 2.44 | 23.3 | 34 | not available | calc/calc/calc/meas/- | 2 | 1/13/0 | 0 | imported / not_approved |
| Cheese, cottage, lowfat, 2% milkfat | `usda_fdc:328841` | processed_or_multi_ingredient | 84 | 4.31 | 11 | 2.3 | not available | calc/calc/calc/meas/- | 1 | 1/13/0 | 0 | imported / not_approved |
| Cheese, mozzarella, low moisture, part-skim | `usda_fdc:329370` | processed_or_multi_ingredient | 298 | 4.44 | 23.7 | 20.4 | not available | calc/calc/calc/meas/- | 1 | 1/13/0 | 0 | imported / not_approved |
| Yogurt, Greek, plain, nonfat | `usda_fdc:330137` | processed_or_multi_ingredient | 61 | 3.64 | 10.3 | 0.37 | not available | calc/calc/calc/meas/- | 1 | 1/13/0 | 0 | imported / not_approved |
| Chicken, broiler or fryers, breast, skinless, boneless, meat only, cooked, braised | `usda_fdc:331960` | processed_or_multi_ingredient | 166 | 0 | 32.1 | 3.24 | not available | calc/calc/calc/meas/- | 1 | 0/14/0 | 0 | imported / not_approved |
| Sauce, pasta, spaghetti/marinara, ready-to-serve | `usda_fdc:332282` | processed_or_multi_ingredient | 45 | 8.05 | 1.41 | 1.48 | 1.8 | calc/calc/calc/meas/meas | 1 | 0/14/0 | 0 | imported / not_approved |
| Fish, haddock, raw | `usda_fdc:333374` | single_commodity_other | 74 | 0 | 16.3 | 0.45 | not available | calc/calc/calc/meas/- | 1 | 1/13/0 | 0 | imported / not_approved |
| Fish, tuna, light, canned in water, drained solids | `usda_fdc:334194` | processed_or_multi_ingredient | 90 | 0.08 | 19 | 0.94 | not available | calc/calc/calc/meas/- | 2 | 1/13/0 | 0 | imported / not_approved |
| Lettuce, cos or romaine, raw | `usda_fdc:746769` | single_commodity_fresh | 17 | 3.24 | 1.24 | 0.26 | 1.8 | calc/calc/calc/meas/meas | 1 | 0/14/0 | 0 | imported / not_approved |
| Melons, cantaloupe, raw | `usda_fdc:746770` | single_commodity_fresh | 34 | 8.16 | 0.82 | 0.18 | 0.8 | calc/calc/calc/meas/meas | 9 | 0/14/0 | 0 | imported / not_approved |
| Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D | `usda_fdc:746772` | processed_or_multi_ingredient | 43 | 5.18 | 3.38 | 0.95 | not available | calc/calc/calc/meas/- | 1 | 1/13/0 | 0 | imported / not_approved |
| Pears, raw, bartlett | `usda_fdc:746773` | single_commodity_fresh | 57 | 15.1 | 0.38 | 0.16 | 3.1 | calc/calc/calc/meas/meas | 4 | 0/14/0 | 0 | imported / not_approved |
| Turkey, ground, 93% lean, 7% fat, pan-broiled crumbles | `usda_fdc:746785` | processed_or_multi_ingredient | 220 | 0 | 27.1 | 11.6 | not available | calc/calc/calc/meas/- | 1 | 0/14/0 | 0 | imported / not_approved |
| Broccoli, raw | `usda_fdc:747447` | single_commodity_fresh | 31 | 6.27 | 2.57 | 0.34 | 2.4 | calc/calc/calc/meas/meas | 1 | 0/14/0 | 0 | imported / not_approved |
| Eggs, Grade A, Large, egg whole | `usda_fdc:748967` | single_commodity_other | 148 | 0.96 | 12.4 | 9.96 | 0 | calc/calc/calc/meas/meas | 1 | 1/13/0 | 0 | imported / not_approved |
| Onions, yellow, raw | `usda_fdc:790646` | single_commodity_fresh | 38 | 8.61 | 0.83 | 0.05 | 1.9 | calc/meas/meas/meas/meas | 1 | 0/14/0 | 0 | imported / not_approved |

## 4. Items requiring approval (per food, unchanged from the Doctor Approval Package unless noted)

- Per-food acceptance of flagged values (D1 / D3 / D7) - see 'Needs acceptance'.
- Allergen data: see the Allergen Data Approval Package (methods AL-1 ... AL-5).
- Dietary attributes (vegetarian / vegan / gluten-free / lactose-free): no evidence source - all unknown.
- Measurement basis: USDA records are unambiguous (100 g as analysed: raw / dry / cooked as described).
- Food approval itself (existing review lifecycle).
