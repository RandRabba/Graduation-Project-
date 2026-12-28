# GMP Doctor Approval Package

**Generate My Plan (GMP) - clinical review of Phase 3 content**  
**Status: DRAFT FOR CLINICAL REVIEW. Nothing in this package is clinically reviewed, approved or validated.**  
Prepared: 27 December 2026 · Prepared for: the GMP doctor (single clinical reviewer) · Companion spreadsheet: `GMP_DOCTOR_APPROVAL_TRACKER.xlsx`

## How to use this package

- Items marked **[DOCTOR DECISION]** can only be decided by the doctor. Items marked **[TECHNICAL]** are follow-up work by the engineering team after a decision.
- Every decision field is empty. Nothing has been pre-selected. Write the decision and, where useful, the clinical justification. The same fields are in the spreadsheet (yellow cells), which is easier for tracking.
- Values come from **USDA FoodData Central Foundation Foods, release 2026-10-29** (public domain, CC0 1.0; source: FoodData Central). They are shown **per 100 g, as published by USDA**; values in this document are rounded for reading (full precision is in the spreadsheet). A missing value is shown as **missing**; it is never zero.
- **Value basis:** *measured* = analysed in a laboratory · *calculated* = computed by USDA's standard method from analysed values (e.g. Atwater energy, protein from nitrogen, carbohydrate by difference) · *estimated* = imputed or borrowed by USDA · *not stated* = USDA gives no method.
- **Allergen and dietary information:** USDA publishes **no** allergen or dietary data. All 39 foods are therefore **unreviewed**: nothing is assumed (an unreviewed food is excluded for patients with allergies or restrictions).
- **Portions:** every amount in the templates is a **PROPOSED DRAFT portion**, not a clinically approved portion.

## Contents

A. Nutrition decisions (D1-D7) · B. Food catalogue review (39 foods) · C. Meal template review (19 templates) · D. Generation policy decisions (P01-P22) · E. Governance decisions (G1-G6) · Completion checklist and approval

---

## Section A - Nutrition decisions [DOCTOR DECISION]

### D1 - USDA energy value selection

**Decision type:** Doctor (then technical change only for B or C)

**What the system currently does:** For each food the system uses USDA's standard energy value (nutrient 208, kcal). If USDA does not publish it, the system uses USDA's Atwater value with specific factors (958), then with general factors (957). The value used is recorded for every food, and any alternative must be accepted per food. In the current USDA release: standard value for 95 foods, 958 for 200, 957 for 80, none for 49 (unusable). All these energy values are 'calculated' by USDA's standard methods.

**What the doctor needs to decide:** Which USDA energy value the catalogue may use.

| Option | What it means | Technical consequence |
|---|---|---|
| A | Keep: 208, else 958, else 957, each alternative accepted per food (current behaviour) | About 375 foods can have an energy value; each alternative is reviewed food by food. |
| B | Standard value (208) only | Only 95 foods remain usable for energy; most draft templates would become unusable. |
| C | A different order (e.g. 958 before 208) | Changes the energy values of foods that have a standard value; needs a small code change and tests. |

**Doctor's decision (D1) - choose one:** ☐ A: 208 then 958 then 957 (current) ☐ B: standard value 208 only ☐ C: a different order (specify in comments)

**Comments / clinical justification:** ______________________________________________

### D2 - Patient energy targets

**Decision type:** Doctor

**What the system currently does:** The system never calculates an energy target. Each patient's energy ranges (daily and per meal, minimum and/or maximum) are entered and approved in the nutrition-target workflow. Plans are checked exactly against these bounds, with no added tolerance. No calculation formula (e.g. from weight or age) exists or is approved.

**What the doctor needs to decide:** Confirm that energy targets are entered per patient by the doctor (no formula).

| Option | What it means | Technical consequence |
|---|---|---|
| A | Doctor-entered ranges per patient (current behaviour) | Every plan follows the doctor's own ranges. |
| B | An approved calculation method for targets (NOT AVAILABLE - not implemented) | Not implemented: would be new software work plus a separate clinical approval of the method. |

**Doctor's decision (D2) - choose one:** ☐ A: confirm doctor-entered ranges (current) ☐ Not confirmed: needs discussion

**Comments / clinical justification:** ______________________________________________

### D3 - Carbohydrate calculation basis

**Decision type:** Doctor

**What the system currently does:** Carbohydrate = USDA 'carbohydrate by difference' (nutrient 205, which INCLUDES fibre; USDA 'calculated'). If absent: 'carbohydrate by summation' (205.2), flagged for acceptance. No net-carbohydrate value is calculated. USDA published NEGATIVE carbohydrate values for 10 raw meats/fish: these are never used and never set to zero (carbohydrate is treated as unavailable for those foods).

**What the doctor needs to decide:** Which carbohydrate value is the basis for targets, and how negative values are handled.

| Option | What it means | Technical consequence |
|---|---|---|
| A | Total carbohydrate by difference (205), else by summation (205.2) accepted per food (current) | Consistent with USDA's standard; by-summation values reviewed individually. |
| B | Total carbohydrate by difference only (refuse 205.2) | Foods with only a by-summation value become unusable for carbohydrate; small technical change. |
| C | Net carbohydrate (total minus fibre) (NOT AVAILABLE - not implemented) | Not implemented; would also fail for every food without a published fibre value. |
| - | Foods with a negative published value: keep unusable (current) or the doctor rejects the food | Setting the value to zero is NOT offered (it would invent a value). |

**Doctor's decision (D3) - choose one:** ☐ A: 205 then 205.2 accepted per food (current) ☐ B: 205 only (refuse 205.2)

**Sub-decision (D3) - Foods with a negative published carbohydrate value:** ☐ Keep unusable (current) ☐ Reject the affected foods

**Comments / clinical justification:** ______________________________________________

### D4 - Patient carbohydrate targets

**Decision type:** Doctor (clinical) - project position proposed: Option A

**What the system currently does:** Carbohydrate ranges come only from each patient's nutrition target set, entered separately for each patient and approved through the doctor's nutrition-target workflow. GMP generates meals that satisfy the patient's approved carbohydrate ranges (plans are checked exactly against them). Energy and carbohydrate values are both REQUIRED for a food to be eligible for meal generation; foods missing either value are never used.

**Project position (proposed for the doctor's review - NOT yet confirmed by the doctor):** Option A - doctor-entered carbohydrate ranges per patient; energy and carbohydrate required (current behaviour)

**What the doctor needs to decide:** Confirm the project position (Option A).

| Option | What it means | Technical consequence |
|---|---|---|
| A | Doctor-entered carbohydrate ranges per patient; energy and carbohydrate always required (current behaviour) | Plans are generated automatically within the approved ranges; foods missing energy or carbohydrate are never used. |

**Important distinction:** approval of a patient's nutrition targets is NOT approval of every generated meal plan. GMP generates meal plans automatically within the patient's approved nutrition targets and the applicable safety rules; the doctor does not approve each generated meal or plan individually.

**Related but separate - glucose safety workflow (not part of D4):** abnormal but controlled readings - GMP continues generating meals and adjusts future meals based on available readings; critical readings - GMP allows only one regeneration attempt, and if the situation remains critical after that attempt, generation is suspended and the patient is referred to the doctor for evaluation; generation may resume after the required doctor evaluation and authorization.  
*Implementation status (for transparency):* the critical-reading lifecycle (one regeneration, suspension, resumption after the doctor's clearance) is implemented in the GMP Backend. Adjusting future meals based on readings is NOT yet active: no glucose-based meal adjustment rule has been approved, and readings are not yet classified or delivered to GMP automatically (see GMP_REAL_PATIENT_DATA_INTEGRATION_AUDIT.md).

**Doctor's decision (D4) - choose one:** ☐ A: confirm the project position ☐ Not confirmed: needs discussion

**Comments / clinical justification:** ______________________________________________

### D5 - Food weight basis (raw, dry or cooked)

**Decision type:** Technical implementation rule (database-dependent) - NOT a clinical choice

**What the system currently does:** GMP follows the selected nutrition database; there is no separate GMP-wide raw / dry / cooked rule. The food record and its official documentation determine whether a food is recorded raw, dry or cooked, the weight basis, the nutritional values and any documented preparation or conversion information. GMP retrieves the correct matching record and uses its published values unchanged. USDA FoodData Central is the currently permitted source; the Bahrain Food Composition Tables remain excluded until written Ministry permission is obtained. In the current USDA Foundation release, rice, pasta, lentils and oats are published dry, and fish, potatoes and many meats raw, so the draft templates state the weight basis of each record (e.g. 'dry weight').

**Project position (proposed for the doctor's review - NOT yet confirmed by the doctor):** Follow the selected nutrition database (database-dependent technical rule; no doctor choice)

**What the doctor needs to decide:** No doctor decision is requested: this is a database-dependent technical implementation rule. Comments are welcome.

| Rule | What it means | Technical consequence |
|---|---|---|
| Rule 1 | Use the weight basis (raw, dry or cooked) of the matching database record, as published | Amounts and nutrients stay consistent with the source record. |
| Rule 2 | Do not force all foods to raw weights or to cooked weights | No GMP-wide conversion is applied. |
| Rule 3 | Do not invent cooking-yield or weight-conversion factors; use only conversion information the database itself documents | No unverified numbers enter the plans. |
| Rule 4 | If a matching record or required information is unavailable, keep that limitation (the food or value stays unavailable) | Nothing is filled in or estimated by GMP. |
| Rule 5 | Bahrain data stays excluded until written permission | Only USDA records are used today. |

**Doctor's decision (D5):** not requested - technical implementation rule.

**Comments / clinical justification:** ______________________________________________

### D6 - Whether fibre has a separate target

**Decision type:** Doctor (clinical) - project position proposed: Option A

**What the system currently does:** GMP does not impose a separate fibre target by default (a nutrient without a range is not targeted). Fibre values are displayed and used as available information when the database publishes them; a missing fibre value is preserved as missing and never assumed to be zero. A food is NOT excluded solely because its fibre value is missing, provided it meets all other eligibility and safety requirements. (In template totals, a fibre total is shown as 'incomplete' when an ingredient has no published fibre value - information only.) USDA publishes fibre for 234 of 424 Foundation foods.

**Project position (proposed for the doctor's review - NOT yet confirmed by the doctor):** Option A - no separate fibre target (current default)

**What the doctor needs to decide:** Confirm the project position (Option A).

| Option | What it means | Technical consequence |
|---|---|---|
| A | No separate fibre target; fibre shown when published (current default) | Foods without a published fibre value remain eligible if all other requirements are met. |
| Later | A separate fibre target - only if specifically required and clinically approved in future | Not part of the current position and not selectable now; would make a published fibre value necessary for foods in the targeted meals. |
| - | Treating a missing fibre value as zero | Not offered (it would be an invented value). |

**Doctor's decision (D6) - choose one:** ☐ A: confirm no separate fibre target ☐ Not confirmed: needs discussion

**Comments / clinical justification:** ______________________________________________

### D7 - Treatment of calculated and estimated nutritional values

**Decision type:** Doctor (clinical) - project position proposed: measured > calculated > estimated

**What the system currently does:** Each value keeps its original database classification from USDA's own method codes: measured (analytical or derived from analytical data), calculated (USDA standard method from analysed values, e.g. Atwater energy, protein from nitrogen, carbohydrate by difference), estimated (imputed, borrowed, recipe, label or manufacturer data, assumed zero) or not stated (no method published). Calculated values are shown for information. Estimated or not-stated values of the five planning nutrients, alternative energy / carbohydrate values and negative published values must be accepted per food by the doctor before the food can be approved. In the current USDA Foundation release no food publishes two values for the same planning nutrient, so every planning value today is the single value USDA publishes (energy chosen by D1, carbohydrate by D3).

**Project position (proposed for the doctor's review - NOT yet confirmed by the doctor):** Priority measured > calculated > estimated (estimated only when neither exists and after doctor acceptance); D1 energy order and D3 carbohydrate order unchanged; 'not stated' kept separate with per-food acceptance; source metadata preserved

**What the doctor needs to decide:** Confirm the project position (priority measured, then calculated, then estimated, with the rules above).

| Option | What it means | Technical consequence |
|---|---|---|
| Priority | For the same food, preparation, weight basis and nutritional attribute: prefer a MEASURED value; otherwise a CALCULATED value; use an ESTIMATED value only when neither exists, and only after the doctor's acceptance | Changes no current selection (one value per planning nutrient in USDA Foundation). Applying it automatically to a future source with several values for the same attribute would need a small technical change (not made). |
| D1 / D3 independent | Energy selection continues to follow D1 (208, else 958, else 957) and carbohydrate follows D3; D7 does not change their order. Carbohydrate by difference (205) and by summation (205.2) are different attributes, so D7 does not override D3 | No change to energy or carbohydrate selection. |
| Not stated | 'Not stated' stays a separate class - never counted as estimated; its original classification is preserved; the per-food doctor acceptance stays required unless the doctor decides otherwise | As today. |
| Source metadata | Values, sources, method codes and classifications are kept exactly as published; nothing is recalculated, relabelled or invented. A value counts as measured only when its documented derivation is analytical: the Atwater energy values that USDA labels 'A' are documented calculations and are not counted as measured for this priority (see the energy metadata warning) | No data changed. |

**Doctor's decision (D7) - choose one:** ☐ Confirm the project position ☐ Needs discussion

**Comments / clinical justification:** ______________________________________________

---

## Section B - Food catalogue review (39 foods) [DOCTOR DECISION]

All foods: source USDA FoodData Central Foundation Foods 2026-10-29, basis 100 g, review status **imported (nothing decided)**, allergen review **not done**, dietary review **not done**, serving definition **none**.

**Energy metadata warning (21 of 39 foods):** for these foods USDA publishes the Atwater general-factor energy (nutrient 957) with method code 'A' (Analytical). Atwater energy is calculated from analysed protein, fat and carbohydrate with conversion factors - it is not directly measured energy. The values and labels are preserved exactly as published and are NOT reclassified; each affected food card carries a warning. For all 21 foods the planning energy uses USDA's standard energy value (208, labelled calculated), so planning is not affected; the warning concerns the alternative value shown. (Outside this review list, one USDA record - 'Salt, table, iodized' - would use such an 'A'-labelled Atwater value as its planning energy. Flagging this automatically in the software would be a separate, authorized code change; it has not been made.)

### B.1 Overview

| No. | Food | System ID | Energy kcal (basis) | Carbohydrate g (basis) | Items needing acceptance | Energy metadata | Allergy / diet |
|---|---|---|---|---|---|---|---|
| F01 | Apples, gala, with skin, raw | `usda_fdc:1750341` | 54.87 (calculated) | 14.77 (calculated) | 1 | - | unreviewed |
| F02 | Bananas, ripe and slightly ripe, raw | `usda_fdc:1105314` | 97 (calculated) | 23 (calculated) | 0 | WARNING (see card) | unreviewed |
| F03 | Beans, snap, green, canned, regular pack, drained solids | `usda_fdc:321611` | 21 (calculated) | 4.11 (calculated) | 0 | WARNING (see card) | unreviewed |
| F04 | Bread, 100% whole wheat, commercial | `usda_fdc:2758994` | 261.09 (calculated) | 44.46 (calculated) | 1 | - | unreviewed |
| F05 | Broccoli, raw | `usda_fdc:747447` | 31 (calculated) | 6.27 (calculated) | 0 | WARNING (see card) | unreviewed |
| F06 | Carrots, baby, raw | `usda_fdc:2258587` | 38.25 (calculated) | 9.08 (calculated) | 1 | - | unreviewed |
| F07 | Cheese, cheddar | `usda_fdc:328637` | 408 (calculated) | 2.44 (calculated) | 0 | WARNING (see card) | unreviewed |
| F08 | Cheese, cottage, lowfat, 2% milkfat | `usda_fdc:328841` | 84 (calculated) | 4.31 (calculated) | 0 | WARNING (see card) | unreviewed |
| F09 | Cheese, mozzarella, low moisture, part-skim | `usda_fdc:329370` | 298 (calculated) | 4.44 (calculated) | 0 | WARNING (see card) | unreviewed |
| F10 | Chicken, broiler or fryers, breast, skinless, boneless, meat only, cooked, braised | `usda_fdc:331960` | 166 (calculated) | 0 (calculated) | 0 | WARNING (see card) | unreviewed |
| F11 | Chickpeas (garbanzo beans, bengal gram), canned, sodium added, drained and rinsed | `usda_fdc:2644288` | 132.97 (calculated) | 20.32 (calculated) | 1 | - | unreviewed |
| F12 | Cucumber, with peel, raw | `usda_fdc:2346406` | 13.93 (calculated) | 2.95 (calculated) | 1 | - | unreviewed |
| F13 | Eggs, Grade A, Large, egg whole | `usda_fdc:748967` | 148 (calculated) | 0.96 (calculated) | 0 | WARNING (see card) | unreviewed |
| F14 | Fish, haddock, raw | `usda_fdc:333374` | 74 (calculated) | 0 (calculated) | 0 | WARNING (see card) | unreviewed |
| F15 | Fish, salmon, sockeye, wild caught, raw | `usda_fdc:2684440` | 136.22 (calculated) | 0 (calculated) | 1 | - | unreviewed |
| F16 | Fish, tuna, light, canned in water, drained solids | `usda_fdc:334194` | 90 (calculated) | 0.08 (calculated) | 0 | WARNING (see card) | unreviewed |
| F17 | Lentils, dry | `usda_fdc:2644283` | 350.93 (calculated) | 62.17 (calculated) | 1 | - | unreviewed |
| F18 | Lettuce, cos or romaine, raw | `usda_fdc:746769` | 17 (calculated) | 3.24 (calculated) | 0 | WARNING (see card) | unreviewed |
| F19 | Melons, cantaloupe, raw | `usda_fdc:746770` | 34 (calculated) | 8.16 (calculated) | 0 | WARNING (see card) | unreviewed |
| F20 | Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D | `usda_fdc:746772` | 43 (calculated) | 5.18 (calculated) | 0 | WARNING (see card) | unreviewed |
| F21 | Nuts, almonds, dry roasted, with salt added | `usda_fdc:323294` | 620 (calculated) | 16.2 (calculated) | 0 | WARNING (see card) | unreviewed |
| F22 | Nuts, walnuts, English, halves, raw | `usda_fdc:2346394` | 678.66 (calculated) | 10.91 (calculated) | 1 | - | unreviewed |
| F23 | Oats, whole grain, rolled, old fashioned | `usda_fdc:2346396` | 378.87 (calculated) | 68.66 (calculated) | 1 | - | unreviewed |
| F24 | Onions, yellow, raw | `usda_fdc:790646` | 38 (calculated) | 8.61 (measured) | 0 | WARNING (see card) | unreviewed |
| F25 | Pasta, dry, whole grain, spaghetti | `usda_fdc:2759000` | 376.26 (calculated) | 72.64 (calculated) | 1 | - | unreviewed |
| F26 | Peaches, yellow, raw | `usda_fdc:325430` | 42 (calculated) | 10.1 (calculated) | 0 | WARNING (see card) | unreviewed |
| F27 | Peanut butter, creamy | `usda_fdc:2262072` | 589.38 (calculated) | 22.7 (calculated) | 1 | - | unreviewed |
| F28 | Pears, raw, bartlett | `usda_fdc:746773` | 57 (calculated) | 15.1 (calculated) | 0 | WARNING (see card) | unreviewed |
| F29 | Potatoes, gold, without skin, raw | `usda_fdc:2346403` | 71.58 (calculated) | 15.96 (calculated) | 1 | - | unreviewed |
| F30 | Rice, brown, long grain, unenriched, raw | `usda_fdc:2512380` | 368.36 (calculated) | 76.69 (calculated) | 1 | - | unreviewed |
| F31 | Rice, white, long grain, unenriched, raw | `usda_fdc:2512381` | 369.64 (calculated) | 80.31 (calculated) | 1 | - | unreviewed |
| F32 | Sauce, pasta, spaghetti/marinara, ready-to-serve | `usda_fdc:332282` | 45 (calculated) | 8.05 (calculated) | 0 | WARNING (see card) | unreviewed |
| F33 | Spinach, baby | `usda_fdc:1999632` | 20.73 (calculated) | 2.41 (calculated) | 1 | - | unreviewed |
| F34 | Squash, summer, green, zucchini, includes skin, raw | `usda_fdc:2685568` | 16 (calculated) | 3.27 (calculated) | 1 | - | unreviewed |
| F35 | Strawberries, raw | `usda_fdc:2346409` | 32.67 (calculated) | 7.96 (calculated) | 1 | - | unreviewed |
| F36 | Sweet potatoes, orange flesh, without skin, raw | `usda_fdc:2346404` | 77.36 (calculated) | 17.33 (calculated) | 1 | - | unreviewed |
| F37 | Tomatoes, grape, raw | `usda_fdc:321360` | 27 (calculated) | 5.51 (calculated) | 0 | WARNING (see card) | unreviewed |
| F38 | Turkey, ground, 93% lean, 7% fat, pan-broiled crumbles | `usda_fdc:746785` | 220 (calculated) | 0 (calculated) | 0 | WARNING (see card) | unreviewed |
| F39 | Yogurt, Greek, plain, nonfat | `usda_fdc:330137` | 61 (calculated) | 3.64 (calculated) | 0 | WARNING (see card) | unreviewed |

### B.2 Food details

#### F01 - Apples, gala, with skin, raw

- System ID: `usda_fdc:1750341` · USDA FDC ID: 1750341 · USDA NDB number: 9503 · USDA category: Fruits and Fruit Juices · USDA publication date: 2020-10-30
- Published nutrient values for this food: 31 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 54.87 | 958 | calculated | NC |
| Carbohydrate (g) | 14.77 | 205 | calculated | NC |
| Protein (g) | 0.13 | 203 | calculated | NC |
| Fat (g) | 0.15 | 204 | measured | A |
| Fibre (g) | 2.11 | 291 | measured | A |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 54.87 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 60.95 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 14.77 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): 13.94 G (USDA code AS -> measured) · Total sugars (269): 11.83 G (USDA code A -> measured) · Sodium (307, mg): 0.28 MG (USDA code A -> measured) · Water (255): 84.65 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F01):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F02 - Bananas, ripe and slightly ripe, raw

- System ID: `usda_fdc:1105314` · USDA FDC ID: 1105314 · USDA NDB number: 9040 · USDA category: Fruits and Fruit Juices · USDA publication date: 2020-04-01
- Published nutrient values for this food: 54 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 97 | 208 | calculated | NC |
| Carbohydrate (g) | 23 | 205 | calculated | NC |
| Protein (g) | 0.74 | 203 | calculated | NC |
| Fat (g) | 0.29 | 204 | measured | A |
| Fibre (g) | 1.7 | 291 | measured | A |

Other available values: Energy, standard (208): 97 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 88 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 98 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 23 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): 21.2 G (USDA code AS -> measured) · Total sugars (269): missing · Sodium (307, mg): 0 MG (USDA code A -> measured) · Water (255): 75.3 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 Banana Peeled = 115 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F02):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F03 - Beans, snap, green, canned, regular pack, drained solids

- System ID: `usda_fdc:321611` · USDA FDC ID: 321611 · USDA NDB number: 11056 · USDA category: Vegetables and Vegetable Products · USDA publication date: 2019-04-01
- Published nutrient values for this food: 26 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 21 | 208 | calculated | NC |
| Carbohydrate (g) | 4.11 | 205 | calculated | NC |
| Protein (g) | 1.04 | 203 | calculated | NC |
| Fat (g) | 0.39 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): 21 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 20 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 24 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 4.11 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 282 MG (USDA code A -> measured) · Water (255): 93.6 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 cup drained = 129 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F03):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F04 - Bread, 100% whole wheat, commercial

- System ID: `usda_fdc:2758994` · USDA FDC ID: 2758994 · USDA NDB number: 18075 · USDA category: Baked Products · USDA publication date: 2026-04-30
- Published nutrient values for this food: 115 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 261.09 | 957 | calculated | NC |
| Carbohydrate (g) | 44.46 | 205 | calculated | NC |
| Protein (g) | 12.94 | 203 | calculated | NC |
| Fat (g) | 3.5 | 204 | measured | A |
| Fibre (g) | 5.9 | 291 | measured | A |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): missing · Energy, Atwater general (957): 261.09 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 44.46 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 408.2 MG (USDA code A -> measured) · Water (255): 37.02 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater general factors (957) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F04):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F05 - Broccoli, raw

- System ID: `usda_fdc:747447` · USDA FDC ID: 747447 · USDA NDB number: 11090 · USDA category: Vegetables and Vegetable Products · USDA publication date: 2019-12-16
- Published nutrient values for this food: 109 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 31 | 208 | calculated | NC |
| Carbohydrate (g) | 6.27 | 205 | calculated | NC |
| Protein (g) | 2.57 | 203 | calculated | NC |
| Fat (g) | 0.34 | 204 | measured | A |
| Fibre (g) | 2.4 | 291 | measured | A |

Other available values: Energy, standard (208): 31 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 32 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 39 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 6.27 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): 3.8 G (USDA code AS -> measured) · Total sugars (269): missing · Sodium (307, mg): 36 MG (USDA code A -> measured) · Water (255): 90 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 cup chopped = 76 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F05):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F06 - Carrots, baby, raw

- System ID: `usda_fdc:2258587` · USDA FDC ID: 2258587 · USDA NDB number: 11960 · USDA category: Vegetables and Vegetable Products · USDA publication date: 2022-04-28
- Published nutrient values for this food: 25 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 38.25 | 958 | calculated | NC |
| Carbohydrate (g) | 9.08 | 205 | calculated | NC |
| Protein (g) | 0.81 | 203 | calculated | NC |
| Fat (g) | 0.14 | 204 | measured | A |
| Fibre (g) | 2.69 | 291 | measured | A |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 38.25 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 40.77 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 9.08 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 62.66 MG (USDA code A -> measured) · Water (255): 89.3 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F06):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F07 - Cheese, cheddar

- System ID: `usda_fdc:328637` · USDA FDC ID: 328637 · USDA NDB number: 1009 · USDA category: Dairy and Egg Products · USDA publication date: 2019-04-01
- Published nutrient values for this food: 107 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 408 | 208 | calculated | NC |
| Carbohydrate (g) | 2.44 | 205 | calculated | NC |
| Protein (g) | 23.3 | 203 | calculated | NC |
| Fat (g) | 34 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): 408 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 408 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 409 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 2.44 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 654 MG (USDA code A -> measured) · Water (255): 36.6 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 slice = 17 g; 1 cup shredded = 105 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F07):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F08 - Cheese, cottage, lowfat, 2% milkfat

- System ID: `usda_fdc:328841` · USDA FDC ID: 328841 · USDA NDB number: 1015 · USDA category: Dairy and Egg Products · USDA publication date: 2019-04-01
- Published nutrient values for this food: 104 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 84 | 208 | calculated | NC |
| Carbohydrate (g) | 4.31 | 205 | calculated | NC |
| Protein (g) | 11 | 203 | calculated | NC |
| Fat (g) | 2.3 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): 84 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 84 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 82 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 4.31 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 321 MG (USDA code A -> measured) · Water (255): 81.1 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 cup = 220 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F08):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F09 - Cheese, mozzarella, low moisture, part-skim

- System ID: `usda_fdc:329370` · USDA FDC ID: 329370 · USDA NDB number: 1029 · USDA category: Dairy and Egg Products · USDA publication date: 2019-04-01
- Published nutrient values for this food: 114 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 298 | 208 | calculated | NC |
| Carbohydrate (g) | 4.44 | 205 | calculated | NC |
| Protein (g) | 23.7 | 203 | calculated | NC |
| Fat (g) | 20.4 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): 298 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 298 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 296 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 4.44 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 699 MG (USDA code A -> measured) · Water (255): 47.7 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 cup = 86.2 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F09):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F10 - Chicken, broiler or fryers, breast, skinless, boneless, meat only, cooked, braised

- System ID: `usda_fdc:331960` · USDA FDC ID: 331960 · USDA NDB number: 5746 · USDA category: Poultry Products · USDA publication date: 2019-04-01
- Published nutrient values for this food: 94 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 166 | 208 | calculated | NC |
| Carbohydrate (g) | 0 | 205 | calculated | NC |
| Protein (g) | 32.1 | 203 | calculated | NC |
| Fat (g) | 3.24 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): 166 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 166 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 158 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 0 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 47 MG (USDA code A -> measured) · Water (255): 65.3 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 piece = 174 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F10):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F11 - Chickpeas (garbanzo beans, bengal gram), canned, sodium added, drained and rinsed

- System ID: `usda_fdc:2644288` · USDA FDC ID: 2644288 · USDA NDB number: 100317 · USDA category: Legumes and Legume Products · USDA publication date: 2023-10-26
- Published nutrient values for this food: 20 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 132.97 | 958 | calculated | NC |
| Carbohydrate (g) | 20.32 | 205 | calculated | NC |
| Protein (g) | 7.02 | 203 | calculated | NC |
| Fat (g) | 3.1 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 132.97 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 137.22 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 20.32 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 201.7 MG (USDA code A -> measured) · Water (255): 68.59 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F11):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F12 - Cucumber, with peel, raw

- System ID: `usda_fdc:2346406` · USDA FDC ID: 2346406 · USDA NDB number: 11205 · USDA category: Vegetables and Vegetable Products · USDA publication date: 2022-10-28
- Published nutrient values for this food: 22 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 13.93 | 958 | calculated | NC |
| Carbohydrate (g) | 2.95 | 205 | calculated | NC |
| Protein (g) | 0.62 | 203 | calculated | NC |
| Fat (g) | 0.18 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 13.93 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 15.91 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 2.95 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 1.51 MG (USDA code A -> measured) · Water (255): 95.87 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F12):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F13 - Eggs, Grade A, Large, egg whole

- System ID: `usda_fdc:748967` · USDA FDC ID: 748967 · USDA NDB number: 1123 · USDA category: Dairy and Egg Products · USDA publication date: 2019-12-16
- Published nutrient values for this food: 97 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 148 | 208 | calculated | NC |
| Carbohydrate (g) | 0.96 | 205 | calculated | NC |
| Protein (g) | 12.4 | 203 | calculated | NC |
| Fat (g) | 9.96 | 204 | measured | A |
| Fibre (g) | 0 | 291 | measured | A |

Other available values: Energy, standard (208): 148 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 147 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 143 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 0.96 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): 0.2 G (USDA code AS -> measured) · Total sugars (269): missing · Sodium (307, mg): 129 MG (USDA code A -> measured) · Water (255): 75.8 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 egg whole without shell = 50.3 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F13):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F14 - Fish, haddock, raw

- System ID: `usda_fdc:333374` · USDA FDC ID: 333374 · USDA NDB number: 15033 · USDA category: Finfish and Shellfish Products · USDA publication date: 2019-04-01
- Published nutrient values for this food: 95 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 74 | 208 | calculated | NC |
| Carbohydrate (g) | 0 | 205 | calculated | NC |
| Protein (g) | 16.3 | 203 | calculated | NC |
| Fat (g) | 0.45 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): 74 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 74 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 69 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 0 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 213 MG (USDA code A -> measured) · Water (255): 83.4 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 fillet = 176 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F14):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F15 - Fish, salmon, sockeye, wild caught, raw

- System ID: `usda_fdc:2684440` · USDA FDC ID: 2684440 · USDA NDB number: 100324 · USDA category: Finfish and Shellfish Products · USDA publication date: 2024-04-18
- Published nutrient values for this food: 39 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 136.22 | 958 | calculated | NC |
| Carbohydrate (g) | 0 | 205 | calculated | NC |
| Protein (g) | 22.3 | 203 | calculated | NC |
| Fat (g) | 4.94 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 136.22 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 129.98 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 0 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 53.3 MG (USDA code A -> measured) · Water (255): 72.51 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F15):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F16 - Fish, tuna, light, canned in water, drained solids

- System ID: `usda_fdc:334194` · USDA FDC ID: 334194 · USDA NDB number: 15121 · USDA category: Finfish and Shellfish Products · USDA publication date: 2019-04-01
- Published nutrient values for this food: 110 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 90 | 208 | calculated | NC |
| Carbohydrate (g) | 0.08 | 205 | calculated | NC |
| Protein (g) | 19 | 203 | calculated | NC |
| Fat (g) | 0.94 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): 90 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 90 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 85 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 0.08 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 219 MG (USDA code A -> measured) · Water (255): 79 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 can drained solids = 107 g; 1 can total can contents = 142 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F16):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F17 - Lentils, dry

- System ID: `usda_fdc:2644283` · USDA FDC ID: 2644283 · USDA NDB number: 100312 · USDA category: Legumes and Legume Products · USDA publication date: 2023-10-26
- Published nutrient values for this food: 19 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 350.93 | 958 | calculated | NC |
| Carbohydrate (g) | 62.17 | 205 | calculated | NC |
| Protein (g) | 23.57 | 203 | calculated | NC |
| Fat (g) | 1.93 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 350.93 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 360.29 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 62.17 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 0 MG (USDA code A -> measured) · Water (255): 9.45 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F17):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F18 - Lettuce, cos or romaine, raw

- System ID: `usda_fdc:746769` · USDA FDC ID: 746769 · USDA NDB number: 11251 · USDA category: Vegetables and Vegetable Products · USDA publication date: 2019-12-16
- Published nutrient values for this food: 77 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 17 | 208 | calculated | NC |
| Carbohydrate (g) | 3.24 | 205 | calculated | NC |
| Protein (g) | 1.24 | 203 | calculated | NC |
| Fat (g) | 0.26 | 204 | measured | A |
| Fibre (g) | 1.8 | 291 | measured | A |

Other available values: Energy, standard (208): 17 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 17 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 20 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 3.24 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): 3 G (USDA code AS -> measured) · Total sugars (269): missing · Sodium (307, mg): missing · Water (255): 94.7 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 bunch = 581 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F18):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F19 - Melons, cantaloupe, raw

- System ID: `usda_fdc:746770` · USDA FDC ID: 746770 · USDA NDB number: 9181 · USDA category: Fruits and Fruit Juices · USDA publication date: 2019-12-16
- Published nutrient values for this food: 65 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 34 | 208 | calculated | NC |
| Carbohydrate (g) | 8.16 | 205 | calculated | NC |
| Protein (g) | 0.82 | 203 | calculated | NC |
| Fat (g) | 0.18 | 204 | measured | A |
| Fibre (g) | 0.8 | 291 | measured | AS |

Other available values: Energy, standard (208): 34 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 34 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 38 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 8.16 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): 8.69 G (USDA code AS -> measured) · Total sugars (269): missing · Sodium (307, mg): 30 MG (USDA code A -> measured) · Water (255): 90.2 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 cup cubes = 160 g; 1 cup diced = 156 g; 1 each large (about 6-1/2" dia) = 814 g; 1 wedge large (1/8 of large melon) = 102 g; 1 each medium (about 5" dia) = 552 g; 1 wedge medium (1/8 of medium melon) = 69 g; 1 each small (about 4-1/4" dia) = 441 g; 1 wedge small (1/8 of small melon) = 55 g; 10 pieces balls = 138 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F19):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F20 - Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D

- System ID: `usda_fdc:746772` · USDA FDC ID: 746772 · USDA NDB number: 1082 · USDA category: Dairy and Egg Products · USDA publication date: 2019-12-16
- Published nutrient values for this food: 159 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 43 | 208 | calculated | NC |
| Carbohydrate (g) | 5.18 | 205 | calculated | NC |
| Protein (g) | 3.38 | 203 | calculated | NC |
| Fat (g) | 0.95 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): 43 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 43 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 43 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 5.18 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 39 MG (USDA code A -> measured) · Water (255): 89.7 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 cup = 246 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F20):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F21 - Nuts, almonds, dry roasted, with salt added

- System ID: `usda_fdc:323294` · USDA FDC ID: 323294 · USDA NDB number: 12563 · USDA category: Nut and Seed Products · USDA publication date: 2019-04-01
- Published nutrient values for this food: 119 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 620 | 208 | calculated | NC |
| Carbohydrate (g) | 16.2 | 205 | calculated | NC |
| Protein (g) | 20.4 | 203 | calculated | NC |
| Fat (g) | 57.8 | 204 | measured | A |
| Fibre (g) | 11 | 291 | measured | A |

Other available values: Energy, standard (208): 620 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 621 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 667 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 16.2 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 256 MG (USDA code A -> measured) · Water (255): 2.2 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 cup whole = 135 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F21):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F22 - Nuts, walnuts, English, halves, raw

- System ID: `usda_fdc:2346394` · USDA FDC ID: 2346394 · USDA NDB number: 12155 · USDA category: Nut and Seed Products · USDA publication date: 2022-10-28
- Published nutrient values for this food: 48 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 678.66 | 958 | calculated | NC |
| Carbohydrate (g) | 10.91 | 205 | calculated | NC |
| Protein (g) | 14.56 | 203 | calculated | NC |
| Fat (g) | 69.74 | 204 | measured | A |
| Fibre (g) | 5.21 | 291 | measured | A |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 678.66 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 729.56 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 10.91 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 0 MG (USDA code A -> measured) · Water (255): 3.15 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F22):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F23 - Oats, whole grain, rolled, old fashioned

- System ID: `usda_fdc:2346396` · USDA FDC ID: 2346396 · USDA NDB number: 20038 · USDA category: Cereal Grains and Pasta · USDA publication date: 2022-10-28
- Published nutrient values for this food: 29 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 378.87 | 958 | calculated | NC |
| Carbohydrate (g) | 68.66 | 205 | calculated | NC |
| Protein (g) | 13.5 | 203 | calculated | NC |
| Fat (g) | 5.89 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 378.87 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 381.63 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 68.66 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 0.67 MG (USDA code A -> measured) · Water (255): 10.25 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F23):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F24 - Onions, yellow, raw

- System ID: `usda_fdc:790646` · USDA FDC ID: 790646 · USDA NDB number: 100253 · USDA category: Vegetables and Vegetable Products · USDA publication date: 2020-04-01
- Published nutrient values for this food: 30 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 38 | 208 | calculated | NC |
| Carbohydrate (g) | 8.61 | 205 | measured | AS |
| Protein (g) | 0.83 | 203 | measured | A |
| Fat (g) | 0.05 | 204 | measured | A |
| Fibre (g) | 1.9 | 291 | measured | A |

Other available values: Energy, standard (208): 38 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 36 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 38 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 8.61 G (USDA code AS -> measured) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 1 MG (USDA code A -> measured) · Water (255): 90.1 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 Onion Edible = 143 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F24):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F25 - Pasta, dry, whole grain, spaghetti

- System ID: `usda_fdc:2759000` · USDA FDC ID: 2759000 · USDA NDB number: 100420 · USDA category: Cereal Grains and Pasta · USDA publication date: 2026-04-30
- Published nutrient values for this food: 115 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 376.26 | 957 | calculated | NC |
| Carbohydrate (g) | 72.64 | 205 | calculated | NC |
| Protein (g) | 15.44 | 203 | calculated | NC |
| Fat (g) | 2.66 | 204 | measured | A |
| Fibre (g) | 8.8 | 291 | measured | A |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): missing · Energy, Atwater general (957): 376.26 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 72.64 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 4.58 MG (USDA code A -> measured) · Water (255): 7.56 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater general factors (957) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F25):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F26 - Peaches, yellow, raw

- System ID: `usda_fdc:325430` · USDA FDC ID: 325430 · USDA NDB number: 9236 · USDA category: Fruits and Fruit Juices · USDA publication date: 2019-04-01
- Published nutrient values for this food: 65 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 42 | 208 | calculated | NC |
| Carbohydrate (g) | 10.1 | 205 | calculated | NC |
| Protein (g) | 0.91 | 203 | calculated | NC |
| Fat (g) | 0.27 | 204 | measured | A |
| Fibre (g) | 1.5 | 291 | measured | AS |

Other available values: Energy, standard (208): 42 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 42 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 46 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 10.1 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): 9.87 G (USDA code AS -> measured) · Total sugars (269): missing · Sodium (307, mg): 13 MG (USDA code A -> measured) · Water (255): 88.3 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 cup slices with skin = 154 g; 1 fruit small (2-1/2" dia) = 147 g; 1 fruit medium (2-2/3" dia) = 161 g; 1 fruit large (2-3/4" dia) = 173 g; 1 fruit extra large (3" dia) = 225 g; 1 serving NLEA = 147 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F26):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F27 - Peanut butter, creamy

- System ID: `usda_fdc:2262072` · USDA FDC ID: 2262072 · USDA NDB number: 16098 · USDA category: Legumes and Legume Products · USDA publication date: 2022-04-28
- Published nutrient values for this food: 62 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 589.38 | 958 | calculated | NC |
| Carbohydrate (g) | 22.7 | 205 | calculated | NC |
| Protein (g) | 23.99 | 203 | calculated | NC |
| Fat (g) | 49.43 | 204 | measured | A |
| Fibre (g) | 6.32 | 291 | measured | A |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 589.38 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 631.65 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 22.7 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 220.7 MG (USDA code A -> measured) · Water (255): 1.1 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F27):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F28 - Pears, raw, bartlett

- System ID: `usda_fdc:746773` · USDA FDC ID: 746773 · USDA NDB number: 9412 · USDA category: Fruits and Fruit Juices · USDA publication date: 2019-12-16
- Published nutrient values for this food: 63 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 57 | 208 | calculated | NC |
| Carbohydrate (g) | 15.1 | 205 | calculated | NC |
| Protein (g) | 0.38 | 203 | calculated | NC |
| Fat (g) | 0.16 | 204 | measured | A |
| Fibre (g) | 3.1 | 291 | measured | A |

Other available values: Energy, standard (208): 57 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 57 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 63 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 15.1 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 7 MG (USDA code A -> measured) · Water (255): 84.1 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 cup slices = 140 g; 1 each small = 148 g; 1 each medium = 178 g; 1 each large = 230 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F28):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F29 - Potatoes, gold, without skin, raw

- System ID: `usda_fdc:2346403` · USDA FDC ID: 2346403 · USDA NDB number: 100285 · USDA category: Vegetables and Vegetable Products · USDA publication date: 2022-10-28
- Published nutrient values for this food: 35 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 71.58 | 958 | calculated | NC |
| Carbohydrate (g) | 15.96 | 205 | calculated | NC |
| Protein (g) | 1.81 | 203 | calculated | NC |
| Fat (g) | 0.26 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 71.58 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 73.47 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 15.96 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 2.24 MG (USDA code A -> measured) · Water (255): 81.07 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F29):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F30 - Rice, brown, long grain, unenriched, raw

- System ID: `usda_fdc:2512380` · USDA FDC ID: 2512380 · USDA NDB number: 20036 · USDA category: Cereal Grains and Pasta · USDA publication date: 2023-04-20
- Published nutrient values for this food: 29 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 368.36 | 958 | calculated | NC |
| Carbohydrate (g) | 76.69 | 205 | calculated | NC |
| Protein (g) | 7.25 | 203 | calculated | NC |
| Fat (g) | 3.31 | 204 | measured | A |
| Fibre (g) | 3.02 | 291 | measured | A |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 368.36 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 365.52 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 76.69 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 0 MG (USDA code A -> measured) · Water (255): 11.47 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F30):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F31 - Rice, white, long grain, unenriched, raw

- System ID: `usda_fdc:2512381` · USDA FDC ID: 2512381 · USDA NDB number: 20444 · USDA category: Cereal Grains and Pasta · USDA publication date: 2023-04-20
- Published nutrient values for this food: 29 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 369.64 | 958 | calculated | NC |
| Carbohydrate (g) | 80.31 | 205 | calculated | NC |
| Protein (g) | 7.04 | 203 | calculated | NC |
| Fat (g) | 1.03 | 204 | measured | A |
| Fibre (g) | 0.15 | 291 | measured | A |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 369.64 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 358.7 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 80.31 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 0.46 MG (USDA code A -> measured) · Water (255): 11.19 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F31):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F32 - Sauce, pasta, spaghetti/marinara, ready-to-serve

- System ID: `usda_fdc:332282` · USDA FDC ID: 332282 · USDA NDB number: 6931 · USDA category: Soups, Sauces, and Gravies · USDA publication date: 2019-04-01
- Published nutrient values for this food: 92 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 45 | 208 | calculated | NC |
| Carbohydrate (g) | 8.05 | 205 | calculated | NC |
| Protein (g) | 1.41 | 203 | calculated | NC |
| Fat (g) | 1.48 | 204 | measured | A |
| Fibre (g) | 1.8 | 291 | measured | A |

Other available values: Energy, standard (208): 45 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 45 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 51 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 8.05 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): 7.31 G (USDA code AS -> measured) · Total sugars (269): missing · Sodium (307, mg): 419 MG (USDA code A -> measured) · Water (255): 87.4 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 serving 1/2 cup = 135 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F32):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F33 - Spinach, baby

- System ID: `usda_fdc:1999632` · USDA FDC ID: 1999632 · USDA NDB number: 100260 · USDA category: Vegetables and Vegetable Products · USDA publication date: 2021-10-28
- Published nutrient values for this food: 39 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 20.73 | 958 | calculated | NC |
| Carbohydrate (g) | 2.41 | 205 | calculated | NC |
| Protein (g) | 2.85 | 203 | calculated | NC |
| Fat (g) | 0.62 | 204 | measured | A |
| Fibre (g) | 1.56 | 291 | measured | A |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 20.73 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 26.6 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 2.41 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): 1.56 G (USDA code AS -> measured) · Total sugars (269): missing · Sodium (307, mg): 111.4 MG (USDA code A -> measured) · Water (255): 92.52 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F33):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F34 - Squash, summer, green, zucchini, includes skin, raw

- System ID: `usda_fdc:2685568` · USDA FDC ID: 2685568 · USDA NDB number: 100331 · USDA category: Vegetables and Vegetable Products · USDA publication date: 2024-04-18
- Published nutrient values for this food: 21 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 16 | 958 | calculated | NC |
| Carbohydrate (g) | 3.27 | 205 | calculated | NC |
| Protein (g) | 0.98 | 203 | calculated | NC |
| Fat (g) | 0.2 | 204 | measured | A |
| Fibre (g) | 0.75 | 291 | measured | A |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 16 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 19 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 3.27 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 0 MG (USDA code A -> measured) · Water (255): 95.01 G (USDA code not stated -> not_stated)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F34):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F35 - Strawberries, raw

- System ID: `usda_fdc:2346409` · USDA FDC ID: 2346409 · USDA NDB number: 9316 · USDA category: Fruits and Fruit Juices · USDA publication date: 2022-10-28
- Published nutrient values for this food: 31 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 32.67 | 958 | calculated | NC |
| Carbohydrate (g) | 7.96 | 205 | calculated | NC |
| Protein (g) | 0.64 | 203 | calculated | NC |
| Fat (g) | 0.22 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 32.67 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 36.4 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 7.96 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 0 MG (USDA code A -> measured) · Water (255): 90.83 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F35):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F36 - Sweet potatoes, orange flesh, without skin, raw

- System ID: `usda_fdc:2346404` · USDA FDC ID: 2346404 · USDA NDB number: 100286 · USDA category: Vegetables and Vegetable Products · USDA publication date: 2022-10-28
- Published nutrient values for this food: 35 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 77.36 | 958 | calculated | NC |
| Carbohydrate (g) | 17.33 | 205 | calculated | NC |
| Protein (g) | 1.58 | 203 | calculated | NC |
| Fat (g) | 0.38 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): missing · Energy, Atwater specific (958): 77.36 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 79 KCAL (USDA code NC -> calculated) · Carbohydrate by difference (205): 17.33 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 0 MG (USDA code A -> measured) · Water (255): 79.54 G (USDA code A -> measured)

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

Items the doctor must accept or reject before approval:

- ☐ Accept ☐ Do not accept - Energy: USDA publishes no standard value for this food, so the value is USDA's Atwater specific factors (958) - needs acceptance

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F36):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F37 - Tomatoes, grape, raw

- System ID: `usda_fdc:321360` · USDA FDC ID: 321360 · USDA NDB number: 100147 · USDA category: Vegetables and Vegetable Products · USDA publication date: 2019-04-01
- Published nutrient values for this food: 54 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 27 | 208 | calculated | NC |
| Carbohydrate (g) | 5.51 | 205 | calculated | NC |
| Protein (g) | 0.83 | 203 | calculated | NC |
| Fat (g) | 0.63 | 204 | measured | A |
| Fibre (g) | 2.1 | 291 | measured | A |

Other available values: Energy, standard (208): 27 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 27 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 31 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 5.51 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 6 MG (USDA code A -> measured) · Water (255): 92.5 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 5 tomatoes = 49.7 g; 1 cup = 152 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F37):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F38 - Turkey, ground, 93% lean, 7% fat, pan-broiled crumbles

- System ID: `usda_fdc:746785` · USDA FDC ID: 746785 · USDA NDB number: 5666 · USDA category: Poultry Products · USDA publication date: 2019-12-16
- Published nutrient values for this food: 102 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 220 | 208 | calculated | NC |
| Carbohydrate (g) | 0 | 205 | calculated | NC |
| Protein (g) | 27.1 | 203 | calculated | NC |
| Fat (g) | 11.6 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): 220 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 220 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 213 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 0 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 90 MG (USDA code A -> measured) · Water (255): 61.1 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 paired cooked w crumbles = 155 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F38):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### F39 - Yogurt, Greek, plain, nonfat

- System ID: `usda_fdc:330137` · USDA FDC ID: 330137 · USDA NDB number: 1256 · USDA category: Dairy and Egg Products · USDA publication date: 2019-04-01
- Published nutrient values for this food: 136 (all listed in the spreadsheet sheet 'Food Values (all)')

| Planning nutrient (per 100 g) | Value used | USDA nutrient | Basis | USDA method code |
|---|---|---|---|---|
| Energy (kcal) | 61 | 208 | calculated | NC |
| Carbohydrate (g) | 3.64 | 205 | calculated | NC |
| Protein (g) | 10.3 | 203 | calculated | NC |
| Fat (g) | 0.37 | 204 | measured | A |
| Fibre (g) | **missing** | - | - | - |

Other available values: Energy, standard (208): 61 KCAL (USDA code NC -> calculated) · Energy, Atwater specific (958): 61 KCAL (USDA code NC -> calculated) · Energy, Atwater general (957): 59 KCAL (USDA code A -> measured - see warning) · Carbohydrate by difference (205): 3.64 G (USDA code NC -> calculated) · Carbohydrate by summation (205.2): missing · Total sugars (269): missing · Sodium (307, mg): 36 MG (USDA code A -> measured) · Water (255): 85 G (USDA code A -> measured)

> **Energy metadata warning:** USDA labels this record's Atwater energy value (nutrient 957) with method code 'A' (Analytical). Atwater energy is CALCULATED from analysed protein, fat and carbohydrate with conversion factors; it is not a directly measured energy. The value and label are kept exactly as USDA published them; read the label as 'calculated from analytical data'. Planning energy for this food uses nutrient 208 instead (not affected).

Data-quality notes: Energy: calculated by USDA's standard method (code NC) - information; Carbohydrate: calculated by USDA's standard method (code NC) - information; Protein: calculated by USDA's standard method (code NC) - information.

USDA household measures (measures, not recommended servings): 1 container = 156 g

Allergens (14 groups): **not reviewed** - USDA publishes no allergen data. Doctor to record each group (contains / contains exempt derivative / may contain / does not contain) in the spreadsheet.  
Dietary attributes (vegetarian, vegan, gluten-free, lactose-free): **not reviewed** - doctor to record (compatible / incompatible / unknown).  
Serving definition (g): ________  
**Decision (F39):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

---

## Section C - Meal template review (19 templates) [DOCTOR DECISION]

All templates are **status: needs review (draft)**. Every ingredient amount is a **PROPOSED DRAFT portion** - not a clinically approved portion; the listed amounts together form one proposed serving. Nutritional totals are recalculated from the USDA values for the proposed serving; if any ingredient lacks a value the total is shown as **incomplete** (never zero). **Allergy and dietary validation: not possible yet**, because the ingredient foods are unreviewed (Section B).

### C.1 Overview

| Template | Name | Proposed categories | Energy kcal | Carbohydrate g |
|---|---|---|---|---|
| MT-RCP-0101 | Boiled eggs with whole-wheat bread and grape tomatoes | Breakfast | 321.9 | 31.3 |
| MT-RCP-0102 | Rolled oats cooked in 1% milk with banana | Breakfast | 368.9 | 66.7 |
| MT-RCP-0103 | Plain nonfat Greek yogurt with yellow peach and roasted almonds | Breakfast | 240.6 | 22.7 |
| MT-RCP-0104 | Low-fat cottage cheese with whole-wheat bread and cucumber | Breakfast, Lunch | 252.5 | 32.6 |
| MT-RCP-0201 | Cooked chicken breast with brown rice and broccoli | Lunch, Dinner | 373.7 | 43.1 |
| MT-RCP-0202 | Tuna (canned in water) sandwich on whole-wheat bread with romaine and grape tomatoes | Lunch | 261.0 | 28.7 |
| MT-RCP-0203 | Lentils with white rice and onion | Lunch, Dinner | 350.5 | 69.4 |
| MT-RCP-0204 | Ground turkey with whole-grain spaghetti and marinara sauce | Lunch, Dinner | 473.5 | 54.5 |
| MT-RCP-0301 | Haddock with gold potatoes and green beans | Dinner, Lunch | 223.3 | 29.2 |
| MT-RCP-0302 | Egg and baby spinach omelette with part-skim mozzarella | Dinner, Breakfast | 221.5 | 2.9 |
| MT-RCP-0303 | Chickpea salad with grape tomatoes, cucumber and whole-wheat bread | Dinner, Lunch | 286.7 | 47.3 |
| MT-RCP-0304 | Sockeye salmon with sweet potato and zucchini | Dinner | 268.3 | 29.3 |
| MT-SNK-0101 | Gala apple with roasted almonds | Morning snack, Afternoon snack | 144.3 | 23.8 |
| MT-SNK-0102 | Plain nonfat Greek yogurt with strawberries | Morning snack, Afternoon snack | 99.3 | 10.7 |
| MT-SNK-0103 | Baby carrots with cheddar cheese | Afternoon snack | 107.6 | 9.5 |
| MT-SNK-0104 | Bartlett pear with walnuts | Afternoon snack, Evening snack | 152.2 | 23.4 |
| MT-SNK-0105 | Glass of 1% low-fat milk | Evening snack | 105.8 | 12.7 |
| MT-SNK-0106 | Low-fat cottage cheese with cantaloupe | Evening snack, Morning snack | 127.1 | 13.1 |
| MT-SNK-0107 | Whole-wheat bread with creamy peanut butter | Evening snack, Afternoon snack | 167.4 | 16.1 |

### C.2 Template details

#### MT-RCP-0101 - Boiled eggs with whole-wheat bread and grape tomatoes

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Eggs boiled in water; no added fat or salt.
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Breakfast | Egg + bread + vegetable is a common first-meal composition; protein, starch and vegetable in one plate. Proposed for breakfast only (a lighter main meal than lunch / dinner). | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F13 Eggs, Grade A, Large, egg whole | `usda_fdc:748967` | 100.6 g | usda: 2 x 'egg, whole without shell' (50.3 g each) = 100.6 g |
| F04 Bread, 100% whole wheat, commercial | `usda_fdc:2758994` | 56 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |
| F37 Tomatoes, grape, raw | `usda_fdc:321360` | 99.4 g | usda: 10 grape tomatoes (2 x '5 tomatoes' = 49.7 g) |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 321.9 kcal · Carbohydrate 31.3 g · Protein 20.5 g · Fat 12.6 g · Fibre 5.4 g

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0101):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-RCP-0102 - Rolled oats cooked in 1% milk with banana

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Oats weighed DRY and cooked in the milk; banana sliced on top. No added sugar.
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Breakfast | Cooked oats with milk and fruit is a typical breakfast cereal dish; not usually a lunch / dinner. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F23 Oats, whole grain, rolled, old fashioned | `usda_fdc:2346396` | 40 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review (DRY weight) |
| F20 Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D | `usda_fdc:746772` | 246 g | usda: 1 cup = 246 g |
| F02 Bananas, ripe and slightly ripe, raw | `usda_fdc:1105314` | 115 g | usda: 1 banana, peeled = 115 g |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 368.9 kcal · Carbohydrate 66.7 g · Protein 14.6 g · Fat 5.0 g · Fibre incomplete (missing for Oats, whole grain, rolled, old fashioned, Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0102):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-RCP-0103 - Plain nonfat Greek yogurt with yellow peach and roasted almonds

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Served cold; no added sugar.
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Breakfast | Yogurt with fruit and nuts is a common light breakfast; the proposed amount is a meal, not a snack. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F39 Yogurt, Greek, plain, nonfat | `usda_fdc:330137` | 156 g | usda: 1 container = 156 g |
| F26 Peaches, yellow, raw | `usda_fdc:325430` | 147 g | usda: 1 small fruit = 147 g |
| F21 Nuts, almonds, dry roasted, with salt added | `usda_fdc:323294` | 13.5 g | usda: 1/10 cup whole (1 cup = 135 g) |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 240.6 kcal · Carbohydrate 22.7 g · Protein 20.2 g · Fat 8.8 g · Fibre incomplete (missing for Yogurt, Greek, plain, nonfat)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0103):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-RCP-0104 - Low-fat cottage cheese with whole-wheat bread and cucumber

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Served cold.
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Breakfast | Cheese + bread + vegetable is a common breakfast composition. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Lunch | The same cold plate is a common light lunch; proposed for both, for the doctor to confirm or remove. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F08 Cheese, cottage, lowfat, 2% milkfat | `usda_fdc:328841` | 110 g | usda: 1/2 cup (1 cup = 220 g) |
| F04 Bread, 100% whole wheat, commercial | `usda_fdc:2758994` | 56 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |
| F12 Cucumber, with peel, raw | `usda_fdc:2346406` | 100 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 252.5 kcal · Carbohydrate 32.6 g · Protein 20.0 g · Fat 4.7 g · Fibre incomplete (missing for Cheese, cottage, lowfat, 2% milkfat, Cucumber, with peel, raw)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0104):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-RCP-0201 - Cooked chicken breast with brown rice and broccoli

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Chicken weighed COOKED (USDA record is cooked meat); rice weighed DRY and boiled in water; broccoli steamed. No added fat or salt.
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Lunch | Lean protein + whole grain + vegetable is a complete main meal. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Dinner | The same complete main meal composition is equally suitable for the evening main meal. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F10 Chicken, broiler or fryers, breast, skinless, boneless, meat only, cooked, braised | `usda_fdc:331960` | 100 g | PROPOSED DRAFT amount (not a USDA household measure; USDA lists: 1 piece = 174 g) - requires review (cooked weight) |
| F30 Rice, brown, long grain, unenriched, raw | `usda_fdc:2512380` | 50 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review (DRY weight) |
| F05 Broccoli, raw | `usda_fdc:747447` | 76 g | usda: 1 cup chopped = 76 g |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 373.7 kcal · Carbohydrate 43.1 g · Protein 37.7 g · Fat 5.2 g · Fibre incomplete (missing for Chicken, broiler or fryers, breast, skinless, boneless, meat only, cooked, braised)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0201):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-RCP-0202 - Tuna (canned in water) sandwich on whole-wheat bread with romaine and grape tomatoes

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Tuna drained; no mayonnaise or added fat.
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Lunch | A sandwich with fish and vegetables is a common portable lunch. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F16 Fish, tuna, light, canned in water, drained solids | `usda_fdc:334194` | 107 g | usda: 1 can, drained solids = 107 g |
| F04 Bread, 100% whole wheat, commercial | `usda_fdc:2758994` | 56 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |
| F18 Lettuce, cos or romaine, raw | `usda_fdc:746769` | 30 g | PROPOSED DRAFT amount (not a USDA household measure; USDA lists: 1 bunch = 581 g) - requires review |
| F37 Tomatoes, grape, raw | `usda_fdc:321360` | 49.7 g | usda: 5 grape tomatoes = 49.7 g |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 261.0 kcal · Carbohydrate 28.7 g · Protein 28.4 g · Fat 3.4 g · Fibre incomplete (missing for Fish, tuna, light, canned in water, drained solids)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0202):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-RCP-0203 - Lentils with white rice and onion

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Lentils and rice weighed DRY and boiled in water; onion cooked with them. No added fat or salt. (Generic ingredients - this is not presented as any regional dish.)
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Lunch | Pulses + grain + vegetable is a complete main meal. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Dinner | The same main-meal composition is suitable for the evening main meal. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F17 Lentils, dry | `usda_fdc:2644283` | 50 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review (DRY weight) |
| F31 Rice, white, long grain, unenriched, raw | `usda_fdc:2512381` | 40 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review (DRY weight) |
| F24 Onions, yellow, raw | `usda_fdc:790646` | 71.5 g | usda: 1/2 onion (143 g) |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 350.5 kcal · Carbohydrate 69.4 g · Protein 15.2 g · Fat 1.4 g · Fibre incomplete (missing for Lentils, dry)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0203):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-RCP-0204 - Ground turkey with whole-grain spaghetti and marinara sauce

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Turkey weighed as pan-broiled crumbles (USDA record); spaghetti weighed DRY and boiled in water.
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Lunch | Protein + whole-grain pasta + tomato sauce is a complete main meal. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Dinner | Equally suitable as the evening main meal. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F38 Turkey, ground, 93% lean, 7% fat, pan-broiled crumbles | `usda_fdc:746785` | 85 g | PROPOSED DRAFT amount (not a USDA household measure; USDA lists: 1 paired cooked w crumbles = 155 g) - requires review (cooked crumbles) |
| F25 Pasta, dry, whole grain, spaghetti | `usda_fdc:2759000` | 60 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review (DRY weight) |
| F32 Sauce, pasta, spaghetti/marinara, ready-to-serve | `usda_fdc:332282` | 135 g | usda: 1 serving (1/2 cup) = 135 g |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 473.5 kcal · Carbohydrate 54.5 g · Protein 34.2 g · Fat 13.5 g · Fibre incomplete (missing for Turkey, ground, 93% lean, 7% fat, pan-broiled crumbles)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0204):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-RCP-0301 - Haddock with gold potatoes and green beans

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Haddock and potatoes weighed RAW (USDA records are raw) and baked / boiled without added fat or salt; green beans drained.
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Dinner | Fish + potato + vegetable is a common evening main meal. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Lunch | The same complete main meal is suitable at midday. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F14 Fish, haddock, raw | `usda_fdc:333374` | 120 g | PROPOSED DRAFT amount (not a USDA household measure; USDA lists: 1 fillet = 176 g) - requires review (RAW weight) |
| F29 Potatoes, gold, without skin, raw | `usda_fdc:2346403` | 150 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review (RAW weight) |
| F03 Beans, snap, green, canned, regular pack, drained solids | `usda_fdc:321611` | 129 g | usda: 1 cup drained = 129 g |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 223.3 kcal · Carbohydrate 29.2 g · Protein 23.6 g · Fat 1.4 g · Fibre incomplete (missing for Fish, haddock, raw, Potatoes, gold, without skin, raw, Beans, snap, green, canned, regular pack, drained solids)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0301):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-RCP-0302 - Egg and baby spinach omelette with part-skim mozzarella

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Cooked in a non-stick pan without added fat.
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Dinner | An omelette with vegetables and cheese is a common light evening meal. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Breakfast | Egg dishes are also typical at breakfast; proposed for both for the doctor to confirm. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F13 Eggs, Grade A, Large, egg whole | `usda_fdc:748967` | 100.6 g | usda: 2 x 'egg, whole without shell' (50.3 g each) |
| F33 Spinach, baby | `usda_fdc:1999632` | 40 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |
| F09 Cheese, mozzarella, low moisture, part-skim | `usda_fdc:329370` | 21.6 g | usda: 1/4 cup (1 cup = 86.2 g) |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 221.5 kcal · Carbohydrate 2.9 g · Protein 18.7 g · Fat 14.7 g · Fibre incomplete (missing for Cheese, mozzarella, low moisture, part-skim)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0302):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-RCP-0303 - Chickpea salad with grape tomatoes, cucumber and whole-wheat bread

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Chickpeas drained and rinsed (USDA record); vegetables raw; no dressing.
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Dinner | Pulses + vegetables + bread form a complete light main meal. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Lunch | Equally suitable as a midday main meal. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F11 Chickpeas (garbanzo beans, bengal gram), canned, sodium added, drained and rinsed | `usda_fdc:2644288` | 130 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review (drained) |
| F37 Tomatoes, grape, raw | `usda_fdc:321360` | 99.4 g | usda: 10 grape tomatoes |
| F12 Cucumber, with peel, raw | `usda_fdc:2346406` | 100 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |
| F04 Bread, 100% whole wheat, commercial | `usda_fdc:2758994` | 28 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 286.7 kcal · Carbohydrate 47.3 g · Protein 14.2 g · Fat 5.8 g · Fibre incomplete (missing for Chickpeas (garbanzo beans, bengal gram), canned, sodium added, drained and rinsed, Cucumber, with peel, raw)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0303):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-RCP-0304 - Sockeye salmon with sweet potato and zucchini

- Type: meal · Status: needs review (draft) · Version 0.1.0
- Preparation assumption: Salmon, sweet potato and zucchini weighed RAW (USDA records are raw) and baked without added fat or salt.
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Dinner | Fish + starchy vegetable + vegetable is a common evening main meal. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F15 Fish, salmon, sockeye, wild caught, raw | `usda_fdc:2684440` | 100 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review (RAW weight) |
| F36 Sweet potatoes, orange flesh, without skin, raw | `usda_fdc:2346404` | 150 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review (RAW weight) |
| F34 Squash, summer, green, zucchini, includes skin, raw | `usda_fdc:2685568` | 100 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review (RAW weight) |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 268.3 kcal · Carbohydrate 29.3 g · Protein 25.7 g · Fat 5.7 g · Fibre incomplete (missing for Fish, salmon, sockeye, wild caught, raw, Sweet potatoes, orange flesh, without skin, raw)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-RCP-0304):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-SNK-0101 - Gala apple with roasted almonds

- Type: snack · Status: needs review (draft) · Version 0.1.0
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Morning snack | Fruit with a small portion of nuts is a common between-meal snack. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Afternoon snack | The same small snack suits the afternoon gap between lunch and dinner. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F01 Apples, gala, with skin, raw | `usda_fdc:1750341` | 150 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |
| F21 Nuts, almonds, dry roasted, with salt added | `usda_fdc:323294` | 10 g | PROPOSED DRAFT amount (not a USDA household measure; USDA lists: 1 cup whole = 135 g) - requires review |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 144.3 kcal · Carbohydrate 23.8 g · Protein 2.2 g · Fat 6.0 g · Fibre 4.3 g

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-SNK-0101):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-SNK-0102 - Plain nonfat Greek yogurt with strawberries

- Type: snack · Status: needs review (draft) · Version 0.1.0
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Morning snack | A small yogurt with fruit is a common mid-morning snack. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Afternoon snack | Also a common afternoon snack. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F39 Yogurt, Greek, plain, nonfat | `usda_fdc:330137` | 120 g | PROPOSED DRAFT amount (not a USDA household measure; USDA lists: 1 container = 156 g) - requires review |
| F35 Strawberries, raw | `usda_fdc:2346409` | 80 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 99.3 kcal · Carbohydrate 10.7 g · Protein 12.9 g · Fat 0.6 g · Fibre incomplete (missing for Yogurt, Greek, plain, nonfat, Strawberries, raw)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-SNK-0102):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-SNK-0103 - Baby carrots with cheddar cheese

- Type: snack · Status: needs review (draft) · Version 0.1.0
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Afternoon snack | Vegetable sticks with a slice of cheese are a common savoury afternoon snack. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F06 Carrots, baby, raw | `usda_fdc:2258587` | 100 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |
| F07 Cheese, cheddar | `usda_fdc:328637` | 17 g | usda: 1 slice = 17 g |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 107.6 kcal · Carbohydrate 9.5 g · Protein 4.8 g · Fat 5.9 g · Fibre incomplete (missing for Cheese, cheddar)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-SNK-0103):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-SNK-0104 - Bartlett pear with walnuts

- Type: snack · Status: needs review (draft) · Version 0.1.0
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Afternoon snack | Fruit with a small portion of nuts suits the afternoon. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Evening snack | A small fruit-and-nut snack is also common in the evening; proposed for the doctor to confirm. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F28 Pears, raw, bartlett | `usda_fdc:746773` | 148 g | usda: 1 small pear = 148 g |
| F22 Nuts, walnuts, English, halves, raw | `usda_fdc:2346394` | 10 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 152.2 kcal · Carbohydrate 23.4 g · Protein 2.0 g · Fat 7.2 g · Fibre 5.1 g

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-SNK-0104):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-SNK-0105 - Glass of 1% low-fat milk

- Type: snack · Status: needs review (draft) · Version 0.1.0
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Evening snack | A glass of milk is a common evening snack. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F20 Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D | `usda_fdc:746772` | 246 g | usda: 1 cup = 246 g |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 105.8 kcal · Carbohydrate 12.7 g · Protein 8.3 g · Fat 2.3 g · Fibre incomplete (missing for Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-SNK-0105):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-SNK-0106 - Low-fat cottage cheese with cantaloupe

- Type: snack · Status: needs review (draft) · Version 0.1.0
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Evening snack | A small protein + fruit snack is common in the evening. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Morning snack | Also suitable mid-morning. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F08 Cheese, cottage, lowfat, 2% milkfat | `usda_fdc:328841` | 110 g | usda: 1/2 cup (1 cup = 220 g) |
| F19 Melons, cantaloupe, raw | `usda_fdc:746770` | 102 g | usda: 1 large wedge = 102 g |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 127.1 kcal · Carbohydrate 13.1 g · Protein 12.9 g · Fat 2.7 g · Fibre incomplete (missing for Cheese, cottage, lowfat, 2% milkfat)

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-SNK-0106):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

#### MT-SNK-0107 - Whole-wheat bread with creamy peanut butter

- Type: snack · Status: needs review (draft) · Version 0.1.0
- Source attribution: USDA FoodData Central Foundation Foods 2026-10-29 (CC0 1.0): ingredient records as cited per component; Composition, amounts and categories: PROPOSED DRAFT by the GMP engineering team for the doctor's review - not clinically approved

| Proposed category | Reason for the proposal | Status | Doctor: keep / remove |
|---|---|---|---|
| Evening snack | A small bread-and-spread snack is common in the evening. | proposed (not reviewed) | ☐ Keep ☐ Remove |
| Afternoon snack | Also common in the afternoon. | proposed (not reviewed) | ☐ Keep ☐ Remove |

| Ingredient | Food (System ID) | Proposed amount | Basis of the amount |
|---|---|---|---|
| F04 Bread, 100% whole wheat, commercial | `usda_fdc:2758994` | 28 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |
| F27 Peanut butter, creamy | `usda_fdc:2262072` | 16 g | PROPOSED DRAFT amount (USDA publishes no household measure for this record) - requires review |

Recalculated totals for the PROPOSED serving (draft, not validated): Energy 167.4 kcal · Carbohydrate 16.1 g · Protein 7.5 g · Fat 8.9 g · Fibre 2.7 g

Allergy and dietary validation: **not available** (ingredient foods unreviewed).  
Approved serving (doctor): ________  
**Decision (MT-SNK-0107):** ☐ Approve ☐ Reject ☐ Request changes  
**Comments:** ______________________________________________

---

## Section D - Generation policy decisions [DOCTOR DECISION unless marked technical]

The generation policy holds the rules the planner applies besides each patient's targets. No production policy exists; only synthetic test values are used in testing, and they are **not** clinical values. **No value is proposed here.**

| ID | Group | Setting | Purpose (plain language) | Options supported | Consequence of the choice | Decision | Comments |
|---|---|---|---|---|---|---|---|
| P01 | Portion | `portion.min_scale` | Smallest allowed portion of a new meal, as a fraction of the template amount | number greater than 0 and at most 1 | Lower = smaller portions possible; plans fit targets more easily but meals can become very small. | ______ | ______ |
| P02 | Portion | `portion.max_scale` | Largest allowed portion of a new meal, as a multiple of the template amount | number from 1 to 5 | Higher = larger portions possible. | ______ | ______ |
| P03 | Portion | `portion.scale_step` | Step between allowed portion sizes | number greater than 0, at most 1 | Smaller steps = finer portion choice. | ______ | ______ |
| P04 | Portion | `portion.amount_step` | Rounding of every amount (in grams / ml) | number greater than 0, at most 100 | Larger step = rounder, easier amounts but less precise fit. | ______ | ______ |
| P05 | Portion | `portion.min_adjustment` | Smallest change allowed to one ingredient of a patient's own (preserved) meal, as a fraction | number greater than 0, at most 1 | Limits how much a familiar meal may be reduced. | ______ | ______ |
| P06 | Portion | `portion.max_adjustment` | Largest change allowed to one ingredient of a preserved meal, as a multiple | number from 1 to 5 | Limits how much a familiar meal may be increased. | ______ | ______ |
| P07 | Variety | `variety.window_days` | Length of the window in which repeats are counted | whole number 1-90 | Longer window = more variety over time. | ______ | ______ |
| P08 | Variety | `variety.max_uses_in_window` | How often one meal may appear within the window | whole number 1-90 | Lower = more variety, but plans may become impossible with few approved templates. | ______ | ______ |
| P09 | Preservation | `preservation.enabled` | Keep the patient's own confirmed meals when they fit the targets | yes / no | Yes = familiar meals are kept first; No = only templates are used. | ______ | ______ |
| P10 | Preservation | `preservation.accept_estimated_portions` | May confirmed meals whose portions were estimated from a photo or typed be preserved? | yes / no | Yes = more familiar meals kept, with less precise amounts. | ______ | ______ |
| P11 | Preservation | `preservation.max_history_meals_per_type` | How many recent meals per meal type are considered for preservation | whole number 0-20 | Higher = more familiar meals considered. | ______ | ______ |
| P12 | Eligibility | `eligible_diabetes_types` | Which diabetes types may receive a plan | one or more of: type 1, type 2, gestational, prediabetes, other | Patients of other types are refused. | ______ | ______ |
| P13 | Eligibility | `required_patient_fields` | Patient data that must be present before a plan | any of: date of birth, sex, height, weight (or none) | Missing required data = plan refused. | ______ | ______ |
| P14 | Conditions | `require_known_conditions` | Must the patient's medical conditions be known? | yes / no | Yes = patients with unknown conditions are refused. | ______ | ______ |
| P15 | Conditions | `condition_rules` | For each recorded condition: plan normally, or block the plan | per condition: 'no dietary rule needed' or 'block' (dashboard conditions: hypertension, dyslipidemia, obesity, CKD, retinopathy, neuropathy, CVD, fatty liver disease, hypothyroidism) | A condition without a rule blocks the plan (safe default). | ______ | ______ |
| P16 | Medications | `require_known_medications` | Must the patient's medications be known? | yes / no | Yes = patients with unknown medications are refused. | ______ | ______ |
| P17 | Medications | `medication_rule` | What to do when the patient has active medications | 'block when active' or 'approved, no rule needed' | Block = patients with active medications get no plan. (GMP never gives medication or dose advice in either case.) | ______ | ______ |
| P18 | Restrictions | `require_known_restrictions` | Must dietary restrictions be known? | yes / no | Yes = patients with unknown restrictions are refused. | ______ | ______ |
| P19 | Data | `allow_ambiguous_basis` | May foods whose measurement basis is ambiguous be used? | yes / no | Applies to Bahrain-type records; USDA records have an unambiguous basis. | ______ | ______ |
| P20 | Search (technical) | `max_candidates_per_slot` | How many portion variants per template are tried | whole number 1-50 | Technical: higher = more options, slower generation. | ______ | ______ |
| P21 | Search (technical) | `max_search_steps` | Upper limit of the plan search | whole number 100-2,000,000 | Technical: too low = some feasible plans are refused. | ______ | ______ |
| P22 | Text | `disclaimers` | Text shown with every plan | one or more sentences (screened: no medication language or health claims) | Shown to the patient on every plan. | ______ | ______ |

---

## Section E - Governance decisions (outside the clinical review)

| ID | Topic | Explanation | Responsible | Decision / status |
|---|---|---|---|---|
| G1 | Doctor's reviewer identifier | The food/template approval workflow records the reviewer by an identifier. The recommended identifier is the doctor's Firebase account ID. It is not stored in any project file and must be obtained PRIVATELY by an authorised administrator of the Firebase project. Do not write it in this package. | Project owner / administrator | ______ |
| G2 | Reviewer-list code change | The identifier must be added to the reviewer list (CATALOGUE_REVIEWERS) in the ML candidate. This one-line code change requires separate authorization. Until then, no food or template can be approved. | Project lead | ______ |
| G3 | Nutrition-target approval is separate | Approving each patient's nutrition targets uses different System Backend settings (GMP_NUTRITION_TARGET_APPROVER_UIDS, GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL). Approving foods and templates does not change them. | Project lead / doctor | ______ |
| G4 | One-doctor self-approval | With one doctor, the same person enters and approves nutrition targets. The current safe defaults (no approver, no self-approval) block approval. An explicit governance decision is needed: allow the single doctor to approve their own target sets (giving up a second reviewer), or keep approval blocked. | Project lead with the doctor | ______ |
| G5 | Optional breakfast / lunch / dinner | The meal engine already supports plans without breakfast, lunch or dinner, but the System Backend still requires all three in a target set. Changing it needs separate authorization (assessed at about 5-9 hours). | Project lead | ______ |
| G6 | Bahrain Food Composition Tables | Excluded from GMP until written permission from the Ministry of Health is obtained. Regional / Arabic dishes are therefore not available, and USDA records are not used as substitutes for them. | Project lead / Ministry | ______ |

No credential, token or private account identifier is included in this package.

---

## Completion checklist

- ☐ Section A:
  - D1, D2 and D3: Awaiting doctor's decision.
  - D4, D6 and D7: Project positions awaiting doctor's confirmation or discussion.
  - D5: Database-dependent technical rule; no doctor decision required.
- ☐ Section B: all 39 foods decided (allergens 14/14, dietary 4/4, items needing acceptance, serving)
- ☐ Section C: all 19 templates decided (categories kept or removed, approved serving)
- ☐ Section D: all policy settings P01-P22 decided
- ☐ Section E: governance items G1-G6 resolved by the responsible people
- ☐ Reviewer identifier provided privately and the reviewer-list change authorized (G1, G2)
- ☐ Decisions entered into the system by the engineering team through the review workflow
- ☐ Published catalogue and templates re-checked by the independent checker and the full test suites

## Approval

| Role | Name | Signature | Date |
|---|---|---|---|
| GMP doctor (clinical reviewer) | | | |
| Project lead (governance) | | | |

*Data provenance: USDA FoodData Central Foundation Foods 2026-10-29 (content pin 159a58ee9456…); draft definitions and food reviews from the GMP ML candidate (`data/phase3_drafts`). Generated automatically; no value was typed by hand.*

---

## Revision history

**Version 4 - 27 December 2026 (project position recorded for D7; NOT a doctor approval)**

1. **D7:** project position recorded for the doctor's review - priority measured, then calculated, then estimated for the same food, preparation, weight basis and nutritional attribute (estimated only when neither exists and only after the doctor's acceptance); D1 energy selection and D3 carbohydrate order unchanged; 'not stated' kept as its own class with per-food acceptance; source values, codes and classifications preserved. The D7 choices are now 'Confirm the project position' / 'Needs discussion'; the doctor's decision field remains empty.
2. D1-D6, the foods, templates, policy and governance sections are unchanged.

**Version 3 - 27 December 2026 (project positions recorded for D4, D5 and D6; NOT doctor approvals)**

1. **D4:** project position Option A (doctor-entered carbohydrate ranges per patient; energy and carbohydrate required) recorded for the doctor's review; the distinction between target approval and plan generation and the separate glucose safety workflow (with its implementation status) were added. The doctor's decision field remains empty (confirm / needs discussion).
2. **D5:** changed from a clinical choice to a database-dependent technical implementation rule (follow the selected nutrition database's weight basis; no GMP-wide raw / cooked rule; no invented conversion factors). The doctor is no longer asked to choose a weight basis; the D5 dropdown was removed.
3. **D6:** project position Option A (no separate fibre target; missing fibre stays missing and does not exclude a food by itself) recorded for the doctor's review; the fibre-target choice was removed from the dropdown (it may only be introduced later with clinical approval). The doctor's decision field remains empty.
4. D1, D2, D3, D7, the foods, templates, policy and governance sections are unchanged.

**Version 2 - 27 December 2026 (corrections; no decision taken, no value changed)**

1. **D1-D7 choices:** each decision offers only the choices that decision really supports; options that are not implemented are explained but cannot be chosen; the 'Other' choice was removed; D3 has a separate sub-decision for foods with a negative published carbohydrate value.
2. **USDA energy metadata:** 21 of the 39 foods (95 of the 424 USDA Foundation records) publish the Atwater general-factor energy (nutrient 957) with method code 'A' (Analytical), although Atwater energy is calculated from analysed composition. Values and labels are preserved exactly and flagged; no record was reclassified. Planning energy for all 21 foods uses USDA's standard value (208).
3. **Spreadsheet verification in Microsoft Excel 2021:** full recalculation, formulas without errors, totals equal to this document, per-decision dropdowns, progress counts tested on a discarded copy; the tracker was saved by Excel with its computed values.
