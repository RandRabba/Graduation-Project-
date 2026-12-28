# GMP Doctor Decision Package — Groups B, C, E and D

**For:** the GMP supervising doctor.

**Prepared:** 28 December 2026.

**Status of every item in this package: UNREVIEWED.** Nothing here is a decision. The "technical default" lines are engineering suggestions only. Your written answer is the only thing that counts.

## What GMP is, in two sentences

GMP builds a personal meal plan (7, 14, 30 or 90 days) for one patient, from foods and meals that you have approved, within the energy and carbohydrate targets that you have approved for that patient. It never invents a value, a target or a rule: when something is missing or unapproved, it refuses and tells the patient why.

## Before you start: four different things

| Term | Meaning | Who |
|---|---|---|
| Technical validation | The data are internally consistent: units, sources, no duplicates, no impossible values | Software (done: 0 problems) |
| Clinical review | You look at the item | You |
| Clinical approval | You state in writing: approved / rejected / change needed | You (once registered as the approver: see the governance framework) |
| Production activation | The engineering team switches the approved version on for real patients | Engineering, only after your approval |

You approve **targets and general rules**. You do **not** approve every generated meal or every replacement a patient chooses: those are checked automatically against your rules.

## How to answer

- For each item, tick a box or write a value.
- Return the form `GMP_DOCTOR_QUICK_DECISION_FORM.md` (or a signed copy) with the date and your name or identifier.
- Every answer becomes a new numbered version with a record of who decided, when, and the old and new value. Nothing is ever overwritten, and you can change any decision later by a new decision.
- **If you do not decide an item, GMP stays in its safe default for it.** For most items that means no plan for real patients.

---

## GROUP B — Nutrition basis (which published values GMP may use)

**Purpose:** decide which official food-composition figures count as a food's energy and carbohydrate.

**Current behaviour:**
- **Source and quality of the 39 foods:** all come from the USDA FoodData Central database. Each value is marked **measured** (laboratory) or **calculated** (derived by USDA from other measured values); no value is an estimate. Of the 195 values (39 foods × 5 nutrients), **177 are reported (62 measured, 115 calculated) and 18 are missing (all of them fibre).**
- **Missing values:** these are never treated as zero; they are shown as "not available".
- **Energy:** for 18 foods USDA publishes energy only as an alternative figure (see B-1); these 18 values wait for your acceptance.
- **Targets:** each patient's energy and carbohydrate targets are entered by you (doctor-entered). GMP never computes a target by itself.
- **When anything is incomplete,** the plan is refused with the reason ("targets not approved", "no suitable meal for breakfast", and so on).

**Value priority that GMP keeps (for you to confirm in B-7):** measured first, then calculated, then estimated. An estimated value is never used until you accept it.

| Item | Question | Options (from the existing workbook; no new options) | Effect | Technical default (recommendation only) | Your answer |
|---|---|---|---|---|---|
| **B-1 (D1)** | Which USDA energy figure may be used? USDA publishes up to three: "Energy" (code 208), "Energy, Atwater specific factors" (958) and "Energy, Atwater general factors" (957). Today 95 foods in the wider source have 208, 200 have 958, 80 have 957. | **A** use 208; if absent 958; if absent 957 · **B** use 208 only · **C** another order (write it) | B excludes most foods (fewer meals). A uses USDA's own calculated Atwater values. | A | ☐ A ☐ B ☐ C: ________ |
| **B-2 (D2)** | Do you confirm that every patient's targets are entered by you, per patient, and that GMP never derives them? | **Yes** · **Needs discussion** | GMP never invents targets | Yes | ☐ Yes ☐ Discuss |
| **B-3 (D3)** | Carbohydrate basis: USDA "carbohydrate by difference" (205), and only if absent "by summation" (205.2)? And 10 records in the source publish negative carbohydrate (a known artefact): keep them unusable, or reject those foods? | **A** 205, then 205.2 · **B** 205 only. Negative: **keep unusable** · **reject** | Net carbohydrate is not offered | A; keep unusable | ☐ A ☐ B · ☐ keep unusable ☐ reject |
| **B-4 (D4)** | Do you confirm the project position on patient carbohydrate targets: a carbohydrate range entered by you for each patient, with both energy and carbohydrate targets required (Doctor Approval Package §A D4, option A)? | **Confirm** · **Discuss** | — | Confirm | ☐ Confirm ☐ Discuss |
| B-5 (D5) | Food weight basis | Technical rule; no doctor decision | — | — | (none) |
| **B-6 (D6)** | Do you confirm that there is no separate fibre target, and that a missing fibre value never excludes an otherwise suitable meal? | **Confirm** · **Discuss** | — | Confirm | ☐ Confirm ☐ Discuss |
| **B-7 (D7)** | Do you confirm the value priority measured > calculated > estimated, with estimated values only after your explicit acceptance? | **Confirm** · **Discuss** | — | Confirm | ☐ Confirm ☐ Discuss |

**Safety:** none of these options lets GMP invent a value. The choices only decide which published figures may be used.

**If not decided:** the food catalogue cannot be approved, so there is no plan for any real patient.

**Version:** nutrition basis 1.0.0 (candidate). **Evidence:** Doctor Approval Package §A.

---

## GROUP C — The 39 candidate foods

**Purpose:** only foods you approve can appear in a real patient's plan.

**Current behaviour:**
- **Status:** all 39 foods are **not approved**, and GMP will not use them for real patients.
- **Technical validation:** passed with 0 problems (sources, units, duplicates, aliases, completeness, impossible values).
- **Important:** that is a consistency check, not a clinical judgement.

**Reading the table:**
- Values are per 100 g.
- **M** = measured, **C** = calculated.
- **\*** = an alternative USDA energy figure that needs your acceptance (B-1).
- "not reported" = missing; never used as zero.
- "Allergen groups unknown" counts the 14 EU allergen groups that are not yet resolved (see Group D). An unknown group is always treated as **not safe**.

**For every food, tick:**
- **Approve**;
- **Reject**;
- or **Correct**, with a note.

A rejection is also a decision. Dietary attributes (vegetarian, vegan, gluten-free, lactose-free) are published by no source. Write them if you want them used; otherwise they stay unknown, and the food is not offered to patients with that restriction.

| # | Food | ID | USDA group | Kind | kcal | Carb g | Prot g | Fat g | Fibre g | Missing values | Allergens present | Allergen groups unknown | Status | Your decision |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| F01 | Bananas, ripe and slightly ripe, raw | `usda_fdc:1105314` | Fruits and Fruit Juices | fresh single food | 97 C | 23 C | 0.74 C | 0.29 M | 1.7 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F02 | Apples, gala, with skin, raw | `usda_fdc:1750341` | Fruits and Fruit Juices | fresh single food | 54.8669 C* | 14.7681 C | 0.132812 C | 0.15 M | 2.109 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F03 | Spinach, baby | `usda_fdc:1999632` | Vegetables and Vegetable Products | fresh single food | 20.7285 C* | 2.40632 C | 2.85188 C | 0.6188 M | 1.558 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F04 | Carrots, baby, raw | `usda_fdc:2258587` | Vegetables and Vegetable Products | fresh single food | 38.251 C* | 9.0787 C | 0.805 C | 0.1375 M | 2.694 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F05 | Peanut butter, creamy | `usda_fdc:2262072` | Legumes and Legume Products | processed / multi-ingredient | 589.383 C* | 22.7038 C | 23.9912 C | 49.43 M | 6.323 M | none | peanuts | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F06 | Nuts, walnuts, English, halves, raw | `usda_fdc:2346394` | Nut and Seed Products | raw/dry single food | 678.664 C* | 10.9096 C | 14.5644 C | 69.74 M | 5.21 M | none | tree nuts | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F07 | Oats, whole grain, rolled, old fashioned | `usda_fdc:2346396` | Cereal Grains and Pasta | raw/dry single food | 378.866 C* | 68.6576 C | 13.4964 C | 5.89 M | not reported | fiber_g | gluten | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F08 | Potatoes, gold, without skin, raw | `usda_fdc:2346403` | Vegetables and Vegetable Products | fresh single food | 71.5752 C* | 15.9624 C | 1.8125 C | 0.2638 M | not reported | fiber_g | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F09 | Sweet potatoes, orange flesh, without skin, raw | `usda_fdc:2346404` | Vegetables and Vegetable Products | fresh single food | 77.3573 C* | 17.3279 C | 1.57812 C | 0.375 M | not reported | fiber_g | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F10 | Cucumber, with peel, raw | `usda_fdc:2346406` | Vegetables and Vegetable Products | fresh single food | 13.9349 C* | 2.9525 C | 0.625 C | 0.1775 M | not reported | fiber_g | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F11 | Strawberries, raw | `usda_fdc:2346409` | Fruits and Fruit Juices | fresh single food | 32.6656 C* | 7.96438 C | 0.640625 C | 0.22 M | not reported | fiber_g | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F12 | Rice, brown, long grain, unenriched, raw | `usda_fdc:2512380` | Cereal Grains and Pasta | raw/dry single food | 368.358 C* | 76.688 C | 7.25305 C | 3.306 M | 3.021 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F13 | Rice, white, long grain, unenriched, raw | `usda_fdc:2512381` | Cereal Grains and Pasta | raw/dry single food | 369.637 C* | 80.3131 C | 7.03885 C | 1.033 M | 0.1488 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F14 | Lentils, dry | `usda_fdc:2644283` | Legumes and Legume Products | raw/dry single food | 350.933 C* | 62.1713 C | 23.5688 C | 1.925 M | not reported | fiber_g | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F15 | Chickpeas (garbanzo beans, bengal gram), canned, sodium added, drained and rinsed | `usda_fdc:2644288` | Legumes and Legume Products | processed / multi-ingredient | 132.972 C* | 20.3203 C | 7.01875 C | 3.096 M | not reported | fiber_g | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F16 | Fish, salmon, sockeye, wild caught, raw | `usda_fdc:2684440` | Finfish and Shellfish Products | raw/dry single food | 136.222 C* | 0 C | 22.3 C | 4.936 M | not reported | fiber_g | fish | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F17 | Squash, summer, green, zucchini, includes skin, raw | `usda_fdc:2685568` | Vegetables and Vegetable Products | fresh single food | 16 C* | 3.27 C | 0.984375 C | 0.205 M | 0.7525 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F18 | Bread, 100% whole wheat, commercial | `usda_fdc:2758994` | Baked Products | processed / multi-ingredient | 261.088 C* | 44.4595 C | 12.9375 C | 3.5 M | 5.9 M | none | gluten | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F19 | Pasta, dry, whole grain, spaghetti | `usda_fdc:2759000` | Cereal Grains and Pasta | processed / multi-ingredient | 376.264 C* | 72.6435 C | 15.4375 C | 2.66 M | 8.8 M | none | gluten | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F20 | Tomatoes, grape, raw | `usda_fdc:321360` | Vegetables and Vegetable Products | fresh single food | 27 C | 5.51 C | 0.83 C | 0.63 M | 2.1 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F21 | Beans, snap, green, canned, regular pack, drained solids | `usda_fdc:321611` | Vegetables and Vegetable Products | processed / multi-ingredient | 21 C | 4.11 C | 1.04 C | 0.39 M | not reported | fiber_g | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F22 | Nuts, almonds, dry roasted, with salt added | `usda_fdc:323294` | Nut and Seed Products | processed / multi-ingredient | 620 C | 16.2 C | 20.4 C | 57.8 M | 11 M | none | tree nuts | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F23 | Peaches, yellow, raw | `usda_fdc:325430` | Fruits and Fruit Juices | fresh single food | 42 C | 10.1 C | 0.91 C | 0.27 M | 1.5 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F24 | Cheese, cheddar | `usda_fdc:328637` | Dairy and Egg Products | processed / multi-ingredient | 408 C | 2.44 C | 23.3 C | 34 M | not reported | fiber_g | milk | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F25 | Cheese, cottage, lowfat, 2% milkfat | `usda_fdc:328841` | Dairy and Egg Products | processed / multi-ingredient | 84 C | 4.31 C | 11 C | 2.3 M | not reported | fiber_g | milk | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F26 | Cheese, mozzarella, low moisture, part-skim | `usda_fdc:329370` | Dairy and Egg Products | processed / multi-ingredient | 298 C | 4.44 C | 23.7 C | 20.4 M | not reported | fiber_g | milk | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F27 | Yogurt, Greek, plain, nonfat | `usda_fdc:330137` | Dairy and Egg Products | processed / multi-ingredient | 61 C | 3.64 C | 10.3 C | 0.37 M | not reported | fiber_g | milk | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F28 | Chicken, broiler or fryers, breast, skinless, boneless, meat only, cooked, braised | `usda_fdc:331960` | Poultry Products | processed / multi-ingredient | 166 C | 0 C | 32.1 C | 3.24 M | not reported | fiber_g | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F29 | Sauce, pasta, spaghetti/marinara, ready-to-serve | `usda_fdc:332282` | Soups, Sauces, and Gravies | processed / multi-ingredient | 45 C | 8.05 C | 1.41 C | 1.48 M | 1.8 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F30 | Fish, haddock, raw | `usda_fdc:333374` | Finfish and Shellfish Products | raw/dry single food | 74 C | 0 C | 16.3 C | 0.45 M | not reported | fiber_g | fish | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F31 | Fish, tuna, light, canned in water, drained solids | `usda_fdc:334194` | Finfish and Shellfish Products | processed / multi-ingredient | 90 C | 0.08 C | 19 C | 0.94 M | not reported | fiber_g | fish | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F32 | Lettuce, cos or romaine, raw | `usda_fdc:746769` | Vegetables and Vegetable Products | fresh single food | 17 C | 3.24 C | 1.24 C | 0.26 M | 1.8 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F33 | Melons, cantaloupe, raw | `usda_fdc:746770` | Fruits and Fruit Juices | fresh single food | 34 C | 8.16 C | 0.82 C | 0.18 M | 0.8 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F34 | Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D | `usda_fdc:746772` | Dairy and Egg Products | processed / multi-ingredient | 43 C | 5.18 C | 3.38 C | 0.95 M | not reported | fiber_g | milk | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F35 | Pears, raw, bartlett | `usda_fdc:746773` | Fruits and Fruit Juices | fresh single food | 57 C | 15.1 C | 0.38 C | 0.16 M | 3.1 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F36 | Turkey, ground, 93% lean, 7% fat, pan-broiled crumbles | `usda_fdc:746785` | Poultry Products | processed / multi-ingredient | 220 C | 0 C | 27.1 C | 11.6 M | not reported | fiber_g | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F37 | Broccoli, raw | `usda_fdc:747447` | Vegetables and Vegetable Products | fresh single food | 31 C | 6.27 C | 2.57 C | 0.34 M | 2.4 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F38 | Eggs, Grade A, Large, egg whole | `usda_fdc:748967` | Dairy and Egg Products | raw/dry single food | 148 C | 0.96 C | 12.4 C | 9.96 M | 0 M | none | eggs | 13 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |
| F39 | Onions, yellow, raw | `usda_fdc:790646` | Vegetables and Vegetable Products | fresh single food | 38 C | 8.61 M | 0.83 M | 0.05 M | 1.9 M | none | none confirmed | 14 of 14 | not approved | ☐ Approve ☐ Reject ☐ Correct |

**Questions:**
- **C-1:** decision per food (table above).
- **C-2:** dietary attributes per food (optional; write in the comments).
- **C-3:** accept the 18 alternative energy values marked \* (only if B-1 = A or C). ☐ Accept all ☐ Accept per food ☐ Do not accept

**Safety:**
- an approved food can still be excluded for a patient by allergies, restrictions or targets;
- a rejected food never appears.

**If not decided:** no food is available, so every real plan is refused.

**Version:** catalogue 1.0.0 (candidate). Approval creates the next version and an audit record per food.

---

## GROUP E — Meals (templates) and generation rules (policy)

**Purpose:** a template is a meal recipe with reference amounts, e.g. "boiled eggs with whole-wheat bread and grape tomatoes". The policy holds the general rules: portion limits, variety, which patients may receive a plan.

**Current behaviour:**
- **Templates:** 19, all **not approved**. They cover 5 breakfast, 7 lunch, 7 dinner and 7 snack options (some templates serve more than one meal type). Technical validation: 0 problems.
- **29 reference amounts** are engineering **drafts** (USDA publishes no household measure for those foods). They are marked "(draft amount)" below and need your confirmation or a correction.
- **Personal portions:** reference amounts are **scaled per patient** to the patient's approved targets, only within the portion limits you set in E-2 (P01–P04). No fixed patient quantity is invented.
- **Meal categories** (breakfast, lunch, and so on) are proposed and need your confirmation.
- **Replacement by the patient:**
  - within the same category it is checked automatically against your rules;
  - across categories it is refused until you decide the optional category matrix (a separate group).
- **Policy:** all 22 settings are **empty** except two technical search limits, which engineering proposes (P20 = 8, P21 = 200,000) and you only confirm.

**E-1 — Templates.** For each meal, tick **Approve**, **Reject** or **Change** (write the amount or food to change).

| ID | Meal | Meal type | Category | Foods and reference amounts | Reference totals (before personal scaling) | Allergens present | Your decision |
|---|---|---|---|---|---|---|---|
| `MT-RCP-0101` | Boiled eggs with whole-wheat bread and grape tomatoes | breakfast | breakfast (proposed) | Eggs, Grade A, Large, egg whole 100.6 g; Bread, 100% whole wheat, commercial 56 g (draft amount); Tomatoes, grape, raw 99.4 g | 321.94 kcal / 31.34 g carb | gluten, eggs | ☐ Approve ☐ Reject ☐ Change |
| `MT-RCP-0102` | Rolled oats cooked in 1% milk with banana | breakfast | breakfast (proposed) | Oats, whole grain, rolled, old fashioned 40 g (draft amount); Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D 246 g; Bananas, ripe and slightly ripe, raw 115 g | 368.88 kcal / 66.66 g carb | gluten, milk | ☐ Approve ☐ Reject ☐ Change |
| `MT-RCP-0103` | Plain nonfat Greek yogurt with yellow peach and roasted almonds | breakfast | breakfast (proposed) | Yogurt, Greek, plain, nonfat 156 g; Peaches, yellow, raw 147 g; Nuts, almonds, dry roasted, with salt added 13.5 g | 240.6 kcal / 22.71 g carb | milk, tree nuts | ☐ Approve ☐ Reject ☐ Change |
| `MT-RCP-0104` | Low-fat cottage cheese with whole-wheat bread and cucumber | breakfast, lunch | breakfast, lunch (proposed) | Cheese, cottage, lowfat, 2% milkfat 110 g; Bread, 100% whole wheat, commercial 56 g (draft amount); Cucumber, with peel, raw 100 g (draft amount) | 252.54 kcal / 32.59 g carb | gluten, milk | ☐ Approve ☐ Reject ☐ Change |
| `MT-RCP-0201` | Cooked chicken breast with brown rice and broccoli | lunch, dinner | lunch, dinner (proposed) | Chicken, broiler or fryers, breast, skinless, boneless, meat only, cooked, braised 100 g (draft amount); Rice, brown, long grain, unenriched, raw 50 g (draft amount); Broccoli, raw 76 g | 373.74 kcal / 43.11 g carb | none confirmed | ☐ Approve ☐ Reject ☐ Change |
| `MT-RCP-0202` | Tuna (canned in water) sandwich on whole-wheat bread with romaine and grape tomatoes | lunch | lunch (proposed) | Fish, tuna, light, canned in water, drained solids 107 g; Bread, 100% whole wheat, commercial 56 g (draft amount); Lettuce, cos or romaine, raw 30 g (draft amount); Tomatoes, grape, raw 49.7 g | 261.03 kcal / 28.69 g carb | gluten, fish | ☐ Approve ☐ Reject ☐ Change |
| `MT-RCP-0203` | Lentils with white rice and onion | lunch, dinner | lunch, dinner (proposed) | Lentils, dry 50 g (draft amount); Rice, white, long grain, unenriched, raw 40 g (draft amount); Onions, yellow, raw 71.5 g | 350.49 kcal / 69.37 g carb | none confirmed | ☐ Approve ☐ Reject ☐ Change |
| `MT-RCP-0204` | Ground turkey with whole-grain spaghetti and marinara sauce | lunch, dinner | lunch, dinner (proposed) | Turkey, ground, 93% lean, 7% fat, pan-broiled crumbles 85 g (draft amount); Pasta, dry, whole grain, spaghetti 60 g (draft amount); Sauce, pasta, spaghetti/marinara, ready-to-serve 135 g | 473.51 kcal / 54.45 g carb | gluten | ☐ Approve ☐ Reject ☐ Change |
| `MT-RCP-0301` | Haddock with gold potatoes and green beans | dinner, lunch | dinner, lunch (proposed) | Fish, haddock, raw 120 g (draft amount); Potatoes, gold, without skin, raw 150 g (draft amount); Beans, snap, green, canned, regular pack, drained solids 129 g | 223.25 kcal / 29.25 g carb | fish | ☐ Approve ☐ Reject ☐ Change |
| `MT-RCP-0302` | Egg and baby spinach omelette with part-skim mozzarella | dinner, breakfast | dinner, breakfast (proposed) | Eggs, Grade A, Large, egg whole 100.6 g; Spinach, baby 40 g (draft amount); Cheese, mozzarella, low moisture, part-skim 21.6 g | 221.55 kcal / 2.89 g carb | eggs, milk | ☐ Approve ☐ Reject ☐ Change |
| `MT-RCP-0303` | Chickpea salad with grape tomatoes, cucumber and whole-wheat bread | dinner, lunch | dinner, lunch (proposed) | Chickpeas (garbanzo beans, bengal gram), canned, sodium added, drained and rinsed 130 g (draft amount); Tomatoes, grape, raw 99.4 g; Cucumber, with peel, raw 100 g (draft amount); Bread, 100% whole wheat, commercial 28 g (draft amount) | 286.74 kcal / 47.29 g carb | gluten | ☐ Approve ☐ Reject ☐ Change |
| `MT-RCP-0304` | Sockeye salmon with sweet potato and zucchini | dinner | dinner (proposed) | Fish, salmon, sockeye, wild caught, raw 100 g (draft amount); Sweet potatoes, orange flesh, without skin, raw 150 g (draft amount); Squash, summer, green, zucchini, includes skin, raw 100 g (draft amount) | 268.26 kcal / 29.26 g carb | fish | ☐ Approve ☐ Reject ☐ Change |
| `MT-SNK-0101` | Gala apple with roasted almonds | snack | morning_snack, afternoon_snack (proposed) | Apples, gala, with skin, raw 150 g (draft amount); Nuts, almonds, dry roasted, with salt added 10 g (draft amount) | 144.3 kcal / 23.77 g carb | tree nuts | ☐ Approve ☐ Reject ☐ Change |
| `MT-SNK-0102` | Plain nonfat Greek yogurt with strawberries | snack | morning_snack, afternoon_snack (proposed) | Yogurt, Greek, plain, nonfat 120 g (draft amount); Strawberries, raw 80 g (draft amount) | 99.33 kcal / 10.74 g carb | milk | ☐ Approve ☐ Reject ☐ Change |
| `MT-SNK-0103` | Baby carrots with cheddar cheese | snack | afternoon_snack (proposed) | Carrots, baby, raw 100 g (draft amount); Cheese, cheddar 17 g | 107.61 kcal / 9.49 g carb | milk | ☐ Approve ☐ Reject ☐ Change |
| `MT-SNK-0104` | Bartlett pear with walnuts | snack | afternoon_snack, evening_snack (proposed) | Pears, raw, bartlett 148 g; Nuts, walnuts, English, halves, raw 10 g (draft amount) | 152.23 kcal / 23.44 g carb | tree nuts | ☐ Approve ☐ Reject ☐ Change |
| `MT-SNK-0105` | Glass of 1% low-fat milk | snack | evening_snack (proposed) | Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D 246 g | 105.78 kcal / 12.74 g carb | milk | ☐ Approve ☐ Reject ☐ Change |
| `MT-SNK-0106` | Low-fat cottage cheese with cantaloupe | snack | evening_snack, morning_snack (proposed) | Cheese, cottage, lowfat, 2% milkfat 110 g; Melons, cantaloupe, raw 102 g | 127.08 kcal / 13.06 g carb | milk | ☐ Approve ☐ Reject ☐ Change |
| `MT-SNK-0107` | Whole-wheat bread with creamy peanut butter | snack | evening_snack, afternoon_snack (proposed) | Bread, 100% whole wheat, commercial 28 g (draft amount); Peanut butter, creamy 16 g (draft amount) | 167.41 kcal / 16.08 g carb | gluten, peanuts | ☐ Approve ☐ Reject ☐ Change |

**E-2 — Generation rules (policy).** Write a value or an instruction for each. Leaving one empty keeps it undecided, and the policy cannot be approved until every item is decided.

| Item | What it controls | Setting | Kind | Current value | Your value / instruction |
|---|---|---|---|---|---|
| P01 | smallest portion of a new meal (fraction of the reference amounts) | `portion.min_scale` | clinical | empty | __________ |
| P02 | largest portion of a new meal (multiple of the reference amounts) | `portion.max_scale` | clinical | empty | __________ |
| P03 | step between permitted portion sizes | `portion.scale_step` | clinical | empty | __________ |
| P04 | rounding of every amount (g / ml) | `portion.amount_step` | clinical | empty | __________ |
| P05 | smallest change to one item of a patient's own meal | `portion.min_adjustment` | clinical | empty | __________ |
| P06 | largest change to one item of a patient's own meal | `portion.max_adjustment` | clinical | empty | __________ |
| P07 | window in which repeats are counted | `variety.window_days` | product | empty | __________ |
| P08 | how often one meal may appear in the window | `variety.max_uses_in_window` | product | empty | __________ |
| P09 | keep the patient's own confirmed meals when they fit | `preservation.enabled` | product | empty | __________ |
| P10 | may photo-estimated / typed portions be kept | `preservation.accept_estimated_portions` | clinical | empty | __________ |
| P11 | recent meals considered per meal type | `preservation.max_history_meals_per_type` | product | empty | __________ |
| P12 | which diabetes types may receive a plan | `eligible_diabetes_types` | clinical | empty | __________ |
| P13 | patient data required before a plan | `required_patient_fields` | clinical | empty | __________ |
| P14 | must medical conditions be known | `require_known_conditions` | clinical | empty | __________ |
| P15 | per condition: plan normally or block | `condition_rules` | clinical | empty | __________ |
| P16 | must medications be known | `require_known_medications` | clinical | empty | __________ |
| P17 | what to do with active medications | `medication_rule` | clinical | empty | __________ |
| P18 | must dietary restrictions be known | `require_known_restrictions` | clinical | empty | __________ |
| P19 | may foods with an ambiguous measurement basis be used | `allow_ambiguous_basis` | clinical | empty | __________ |
| P20 | portion variants tried per template (search breadth) - engineering proposal, to confirm | `max_candidates_per_slot` | technical | proposed 8 (engineering, to confirm) | __________ |
| P21 | upper limit of the plan search - engineering proposal, to confirm | `max_search_steps` | technical | proposed 200000 (engineering, to confirm) | __________ |
| P22 | text shown with every plan (screened) | `disclaimers` | text | empty | __________ |

**Safety:**
- the portion limits (P01–P06) and the patient-eligibility rules (P12–P19) are clinical;
- GMP proposes no clinical value, and none is filled in here;
- P22 is the sentence shown with every plan (for example that the plan does not replace advice from the care team).

**If not decided:** "templates not approved" / "policy not approved", so every real plan is refused.

**Version:** templates (registry) 1.0.0 and policy 1.0.0 (candidate). Each batch of answers creates version 1.1.0, 1.2.0, … with an audit file. A separate final "approve" step follows once every item is decided.

---

## GROUP D — Allergens

**Purpose:** decide what evidence may establish that a food does **not** contain an allergen.

**Current behaviour (the safety rule, unchanged):**
- **An unknown allergen is never treated as safe.** Today **no food has a confirmed absence for any allergen group.** So a patient with any recorded allergy receives **no plan**. This was verified on 28 December 2026 for a synthetic milk-allergic patient at 7, 14, 30 and 90 days.
- **Presence:** 15 statements are already effective. They can only *exclude* foods, which is safe even before your confirmation.
- **Absence:** the evidence for absence is waiting for you in three methods:

| Method | Foods | What it states | What you approve |
|---|---|---|---|
| AL-1 "fresh single food" | 16 | A fresh, raw, unprocessed fruit or vegetable contains no allergen group other than the food itself, **including cross-contact** | Both points: the ingredient absence **and** the exclusion of cross-contact |
| AL-2 "raw / dry single food" | 8 | Absence **as an ingredient only**. Cross-contact stays unknown unless AL-3 is decided. | Ingredient absence only |
| AL-4 product labels | 15 processed foods | Only real product labels may be used (no label data exist yet) | Project lead: the label source |

**Allergen status per food** (14 EU allergen groups):

| # | Food | Presence (AL-5 to confirm) | Absence statements proposed by | Proposed absence statements | Effective today |
|---|---|---|---|---|---|
| F01 | Bananas, ripe and slightly ripe, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F02 | Apples, gala, with skin, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F03 | Spinach, baby | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F04 | Carrots, baby, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F05 | Peanut butter, creamy | peanuts | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F06 | Nuts, walnuts, English, halves, raw | tree nuts | AL-2 (raw/dry, ingredient only) | 13 | every group treated as NOT safe |
| F07 | Oats, whole grain, rolled, old fashioned | gluten | AL-2 (raw/dry, ingredient only) | 13 | every group treated as NOT safe |
| F08 | Potatoes, gold, without skin, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F09 | Sweet potatoes, orange flesh, without skin, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F10 | Cucumber, with peel, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F11 | Strawberries, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F12 | Rice, brown, long grain, unenriched, raw | — | AL-2 (raw/dry, ingredient only) | 14 | every group treated as NOT safe |
| F13 | Rice, white, long grain, unenriched, raw | — | AL-2 (raw/dry, ingredient only) | 14 | every group treated as NOT safe |
| F14 | Lentils, dry | — | AL-2 (raw/dry, ingredient only) | 14 | every group treated as NOT safe |
| F15 | Chickpeas (garbanzo beans, bengal gram), canned, sodium added, drained and rinsed | — | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F16 | Fish, salmon, sockeye, wild caught, raw | fish | AL-2 (raw/dry, ingredient only) | 13 | every group treated as NOT safe |
| F17 | Squash, summer, green, zucchini, includes skin, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F18 | Bread, 100% whole wheat, commercial | gluten | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F19 | Pasta, dry, whole grain, spaghetti | gluten | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F20 | Tomatoes, grape, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F21 | Beans, snap, green, canned, regular pack, drained solids | — | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F22 | Nuts, almonds, dry roasted, with salt added | tree nuts | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F23 | Peaches, yellow, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F24 | Cheese, cheddar | milk | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F25 | Cheese, cottage, lowfat, 2% milkfat | milk | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F26 | Cheese, mozzarella, low moisture, part-skim | milk | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F27 | Yogurt, Greek, plain, nonfat | milk | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F28 | Chicken, broiler or fryers, breast, skinless, boneless, meat only, cooked, braised | — | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F29 | Sauce, pasta, spaghetti/marinara, ready-to-serve | — | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F30 | Fish, haddock, raw | fish | AL-2 (raw/dry, ingredient only) | 13 | every group treated as NOT safe |
| F31 | Fish, tuna, light, canned in water, drained solids | fish | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F32 | Lettuce, cos or romaine, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F33 | Melons, cantaloupe, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F34 | Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D | milk | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F35 | Pears, raw, bartlett | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F36 | Turkey, ground, 93% lean, 7% fat, pan-broiled crumbles | — | none (processed: needs real label, AL-4) | 0 | every group treated as NOT safe |
| F37 | Broccoli, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |
| F38 | Eggs, Grade A, Large, egg whole | eggs | AL-2 (raw/dry, ingredient only) | 13 | every group treated as NOT safe |
| F39 | Onions, yellow, raw | — | AL-1 (fresh, incl. cross-contact) | 14 | every group treated as NOT safe |

| Item | Question | Options | Effect | Technical default (recommendation only) | Your answer |
|---|---|---|---|---|---|
| **D-0 (AL-0)** | May the documented identity of a USDA single-food record ("Tomatoes, grape, raw") be used as the basis for "does not contain" statements? | **Yes** · **No** | Basis of every absence statement. With "No", allergic patients stay without plans until labels exist. | — (clinical) | ☐ Yes ☐ No |
| **D-1 (AL-1)** | Approve the fresh-single-food method (16 foods), **including** that cross-contact is excluded for fresh produce? | **Approve** · **Reject** | 16 foods become fully resolved | — | ☐ Approve ☐ Reject |
| **D-2 (AL-2)** | Approve the raw / dry single-food method (8 foods), ingredient absence only? | **Approve** · **Reject** | Ingredient absence; cross-contact stays unknown, so those groups stay "not safe" | — | ☐ Approve ☐ Reject |
| **D-3 (AL-3)** | Do you want a cross-contact rule for eggs, fish, nuts, dry grains and pulses (for example pulses and gluten)? | No method is proposed. Write the rule, or "none". | Decisive for the 8 AL-2 foods | — | ☐ None ☐ Rule: __________ |
| **D-5 (AL-5)** | Confirm the 15 presence statements (column "Presence" above)? | **Confirm** · **Correct** (write which) | Presence only excludes | Confirm | ☐ Confirm ☐ Correct: ____ |

(AL-4, the label source, is a project-lead decision and is listed in the governance framework.)

**Important for D-0, D-1 and D-2:**
- **What the USDA record shows:** only *what the food is* (for example "Tomatoes, grape, raw").
- **What it does not show:** how the food was grown, handled, transported or packed. It therefore **does not prove** the absence of cross-contact.
- **So:** approving D-1 ("cross-contact excluded for fresh produce") is **your clinical judgement** that this residual risk is acceptable for fresh, raw, unprocessed produce. It is not a fact established by the data. If you are not comfortable with that judgement, choose "Reject" for D-1: the 16 fresh foods then stay "unknown" for allergic patients. D-2 concerns 8 *other* (raw / dry) foods and is decided separately.

Either way, a patient's allergy is never matched against an unknown group: unknown always means "not safe".

**Safety:**
- nothing in this group can make an unknown allergen "safe" without your explicit approval of a method;
- a patient's own allergy list always wins over any patient choice.

**If not decided:** patients with any recorded allergy keep receiving no plan (fail-safe).

**Version:** allergen evidence set 1.0.0 (candidate), 346 statements.

---

## Overview of what these four groups unlock

| Your decisions | Unlocks |
|---|---|
| B + C | An approved food catalogue (the first production gate) |
| E | Approved meals and rules (two production gates) |
| D | Plans for patients with allergies (one production gate) |
| plus the governance decisions (GOV-1, GOV-2) | The possibility to record any of the above |

The engineering team will apply each written decision, show you the resulting version, and only then switch it on.
