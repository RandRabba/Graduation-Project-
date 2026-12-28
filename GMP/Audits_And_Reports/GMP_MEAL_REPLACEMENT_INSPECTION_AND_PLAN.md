# GMP — Allergy Safety, Patient Meal Replacement and Meal Management: Inspection and Proposed Plan

**Date:** 27 December 2026 · **Type:** inspection + proposed implementation plan · **Status:** waiting for Rand's review
· **Revision 2:** added section 3.6 (patient-selected meal: assessment before confirmation), tests S1–S10, decisions
D-R6 and D-R7

Nothing was changed: no code, no Doctor Approval Package, no tracker, no implementation plan, no repository, no
production system or Firebase. Nothing committed, pushed or deployed. No clinical decision made.

Inspected (read only):
- `GMP_ML_candidate` — engine `dms_ml.meal_plan` 1.3.0 (builder, portions, restrictions, preservation, generator,
  validator 1.0.0, contracts).
- `GMP_Backend_candidate/backend` — GMP Backend (router `gmp_meal_plans.py`, orchestrator, lifecycle, plan store).
- `DMS_shared_baseline_candidate/patient_interface/lib` — the patient app's real GMP screens
  (`gmp_meal_plan.dart`, `gmp_meal_plan_screen.dart`).
- `GMP_Backend_candidate/lib/next_plan.dart` — an older plan screen (see 1.6).
- Earlier reports: `GMP_PHASE_3_AUTOMATIC_SAFETY_AND_PORTIONS_REPORT.md`, `GMP_DOCTOR_APPROVAL_PACKAGE.md` (v4).

---

## 0. Short answer

| Requirement | Status |
|---|---|
| 1. Strict allergy protection | **Implemented (fail-closed), but no usable allergen data yet** — today GMP refuses every patient with an allergy |
| 2. Patient-controlled meal replacement | **Missing** — the only option is generating a whole new plan |
| 3. Suitability check of a replacement (energy, carbohydrate, targets, portions, allergies, rules) | **Partial** — every check exists inside plan generation; none can be applied to one requested meal, and no explanation is produced |
| 4. Recalculate and validate every replacement | **Partial** — recalculation and the independent validator exist for whole plans; there is no replacement flow |
| 5. Preserve the rest of the plan, record the replacement | **Missing** — plans are versioned (good foundation) but there is no "same plan except one meal" and no replacement record |
| 6. Patient cannot override safety; no doctor approval per replacement | **Holds today** (no override path exists); must stay true in the new API |

**Can the existing replacement mechanism support patient-requested replacements safely? No, not as it is.** The
existing "substitution" swaps one *ingredient* inside the patient's own past meal, only when that meal misses its
targets, only through individually approved food pairs (none exist in production). It is not a meal replacement,
it cannot be triggered by the patient, and it explains nothing. However, most of the building blocks can be
**reused** (section 4).

---

## 1. Findings in detail

### 1.1 Strict allergy protection — what exists
- Patient allergies are hard filters, applied before any ranking; a preference can never re-admit a food
  (`restrictions.py`).
- Unknown patient allergy information → plan refused (`eligibility.py`). An allergy outside the 14 supported groups
  arrives as "unknown" → refused (System Backend `AllergiesIn.other_allergies`).
- **Every ingredient** of every candidate meal is checked: a template with one blocked ingredient — main or
  secondary — is never used (`builder.slot_options`); a patient's own meal with one blocked item is never kept
  (`preservation.py`). Meal names are never used to decide allergens.
- Fail-closed values: "may contain" and "exempt derivative" block exactly like "contains"; unknown (unreviewed)
  food allergen data → the food is excluded for every patient with an allergy.
- The independent validator re-checks every item of the final plan (V13). A failure → no plan.
- Result: GMP never knowingly includes an allergen, and the patient is never left to find a known allergen.

### 1.2 Strict allergy protection — what is missing
- **No food in the catalogue has allergen data.** USDA publishes none, so all 39 foods are "unknown". Safe, but GMP
  currently **cannot generate any plan for a patient with an allergy** (every food is excluded).
- **Ingredients inside one catalogue food** (e.g. what is inside a commercial bread or a ready-made sauce) are not
  in USDA Foundation Foods. These are "unknown" and must stay blocking.
- Correction to my previous report: it proposed a separate "data-preparation role". Following your instruction
  ("do not introduce an additional review team"), that proposal is **withdrawn**; see section 3.1 for the revised
  approach.

### 1.3 Patient-controlled replacement — what exists
- `POST /gmp/meal-plans`: the patient can request a **whole new plan**. It replaces the active one atomically (the old
  one becomes "superseded" and stays in history). The app shows "your previous plan was replaced".
- Plan history and versions (`PlanVersion`: active / superseded / withdrawn, `superseded_by`), idempotent request
  ids, generation holds after a critical glucose episode, and "never two active plans" are all implemented.

### 1.4 Patient-controlled replacement — what is missing
- Engine: no function to change one meal of an existing plan or to evaluate a meal the patient asks for.
- Contracts: no record type for a meal replacement; `PlanVersion.trigger` and `GenerationRequest.trigger` allow only
  `patient_request`, `critical_glucose_regeneration`, `controlled_glucose_update`; `MealChange.kind` allows only
  `portion_adjustment` and `ingredient_substitution`.
- GMP Backend API: no endpoint for alternatives or replacement of one meal.
- Patient app: no "replace this meal" action; no explanation screen.

### 1.5 Suitability, recalculation, validation — what exists and how far it reaches
| Check | Exists in generation? | Usable for one requested meal? |
|---|---|---|
| Energy / carbohydrate vs approved **per-meal** target | yes (`portions.fit_template_variants`, `arithmetic.check_against`) | building block only |
| vs approved **daily** target | yes (`builder.build_days`) | no — needs "other meals of the day fixed" |
| Portion limits (P01–P04) | yes | building block only |
| Allergies / restrictions | yes (`FoodFilter`) | yes (reusable as is) |
| Conditions, medications, eligibility | yes (`assess_patient`) | yes (reusable) |
| Meal category fits the slot (e.g. morning snack) | yes (`fits_slot`) | yes |
| Variety rule over days (P07–P08) | yes | must be re-checked for the changed day window |
| Recalculation from the catalogue | yes (`arithmetic`) | yes |
| Independent validation | yes (`validate_plan`, V01–V22, whole plan) | **yes** — a full plan with one changed meal can be validated as a new plan |
| **Explanation** why a meal is unsuitable | **no** — only aggregate exclusion counts | missing |

There is **no universal calorie limit anywhere** in the engine; all limits are the patient's approved targets and the
policy settings. That must stay so.

### 1.6 A note on the two app copies
- The real GMP patient screens (connected to the GMP API) are in `DMS_shared_baseline_candidate/patient_interface`.
- `GMP_Backend_candidate/lib/next_plan.dart` has a "Generate again" button, but that screen is a **static demo**
  (hard-coded values, a timer animation) and is **not connected to GMP**. It is not a replacement feature.
- The GMP Backend code exists only in `GMP_Backend_candidate/backend`.

---

## 2. Design principles (proposed)

1. **GMP decides suitability; the patient decides preference.** The patient can ask "something else" or pick a
   meal; GMP accepts it only if every check passes. No request field can relax a check (no override flag exists or
   will exist).
2. **One meal changes, the rest stays identical.** Other meals keep their foods and amounts exactly. If the changed
   day can only meet its daily targets by also changing other meals, that is reported, not done silently (see
   decision D-R3).
3. **Fresh patient data.** A replacement uses the patient's **current** data (allergies, targets, conditions), not the
   data from when the plan was made. The whole resulting plan is re-validated against it. If an unchanged meal no
   longer passes (e.g. a new allergy was recorded), the replacement is refused with "your plan needs to be generated
   again", never patched around.
4. **Every accepted replacement = a new plan version**, validated as a whole, committed atomically, previous version
   superseded and kept in history, with a replacement record (what, where, why, when, requested by the patient).
5. **Explanations use closed reason codes** turned into English / Arabic text by the app; texts never claim the meal
   is "safe" or "healthy" (existing text screen).
6. **No doctor approval per replacement.** The doctor's rules (targets, policy) are what the checks apply.

---

## 3. Proposed changes

### 3.1 Allergen data (needed before allergy protection is useful)
- **Whole single-ingredient foods** (about 31 of the 39): allergen groups follow from the food's documented identity
  (e.g. "Peanut butter, creamy" → peanuts; "Cheese, cheddar" → milk; "Fish, haddock" → fish; "Oats" → cereals
  containing gluten, because the EU list names oats). The engineering team writes this classification **as part of
  the catalogue build** (the same team that prepared the drafts — no new team), every entry citing the food's USDA
  description and category. The independent catalogue checker verifies it, and the **doctor approves the
  classification method once** as a clinical rule (with the cross-contact rule, see D-A1). No per-food doctor entry.
- **Processed / multi-ingredient foods** (about 8: bread, pasta, marinara sauce, peanut butter's added ingredients,
  roasted salted almonds, canned beans, canned chickpeas, canned tuna): secondary ingredients and "may contain" are
  unknown without the product label → for every group that is not known, the value stays **"may contain" (blocking)**.
  Example: a peanut-allergic patient will not receive commercial bread until label information exists. This limits
  plans but never risks a known allergen.
- **Recording authority:** each food's allergen record references the approved classification version (instead of a
  per-food reviewer). This replaces the per-food 14-group entry in the package (after your approval; not changed now).
- Nothing is invented: a group is "does not contain" only when the classification rule documents why.

### 3.2 ML engine (`GMP_ML_candidate`)
1. New module `replacement.py`:
   - `meal_alternatives(plan, day, slot, *, snapshot, catalogue, registry, policy, exclude=(), limit)` — candidate
     meals for that slot with the **other meals of the day fixed**: hard filters (allergies, restrictions), slot
     category, permitted portion scales fitted to the slot targets **and** to the remaining daily range, variety window
     across neighbouring days, excluding the current meal and anything in `exclude` (already offered / refused).
     Deterministic ranking (reuse `_rank`).
   - `assess_requested_meal(plan, day, slot, template_id, ...)` — for a meal the patient picks: returns **accepted**
     (with its patient-specific portion and nutrition) or **unsuitable** with every failed reason (section 3.5).
   - `apply_replacement(plan, day, slot, option, ...)` — builds the new `MealPlanDraft` (other meals copied exactly,
     day totals and target checks recomputed, new metadata, replacement record) and runs `validate_plan`. Returns a
     `MealPlan` or a refusal; never a partly checked plan.
2. Contracts (schema minor version bump, backward compatible):
   - `MealReplacement` record: day, slot, from (template / source meal / items), to (template + scale + items),
     `requested_kind` (`another` / `chosen_meal`), reason codes for any refused requests in the same exchange,
     requested_at, previous plan id.
   - `trigger` literal `patient_meal_replacement` in `GenerationRequest` and `PlanVersion`.
3. Validator: new **V23 replacement integrity** — the plan names its previous plan; every meal except the replaced
   one is identical to the previous plan; the replaced meal passes V07–V16 and V22 like any meal (already covered by the
   whole-plan validation). V20 seed rule extended for the replacement request id.
4. Plans built from preserved (patient's own) meals: V21 re-checks them against the **new** snapshot; if the meal
   record changed, the replacement is refused with "plan needs to be generated again".

### 3.3 GMP Backend (`GMP_Backend_candidate/backend`)
1. `POST /gmp/meal-plans/{plan_id}/alternatives` — body `{day, slot, exclude[]}`; uses a **fresh patient-data snapshot**
   from the System Backend; returns up to N validated alternatives (preview; nothing stored) or reasons when none exist.
2. `POST /gmp/meal-plans/{plan_id}/replacements` — body `{request_id, day, slot, choice: {kind: "another" | "template",
   template_id?, alternative_key?}, exclude[]}`:
   - `201` new active plan version + replacement record + updated day totals;
   - `200` not accepted: reason codes, numbers (e.g. "energy of the smallest permitted portion 1,050 kcal; this meal's
     approved maximum 700 kcal"), and a suggested validated alternative when available;
   - `409` plan no longer active / generation hold / state conflict; `503` source or storage unavailable (nothing
     changed).
   - Idempotent by `request_id`; only the **active** plan; only **today (remaining slots, decision D-R2) and future
     days** in the plan's time zone; refused during a generation hold.
3. Lifecycle: `commit_plan` with trigger `patient_meal_replacement` (existing atomic supersede); storage writes the new
   header + day documents (unchanged days are copied — up to 90 small writes for a 90-day plan; acceptable, or later
   optimised).
4. No request field can change targets, limits, allergies or rules; the patient id always comes from the token.

### 3.4 Patient app (`DMS_shared_baseline_candidate/patient_interface`)
1. On each meal of the active plan (today / future): **"Replace this meal"** → a sheet with "Suggest another meal"
   and "Choose a meal" (the list shows only meals GMP returned as alternatives; choosing any other meal goes through
   `assess_requested_meal`).
2. Result screen: accepted → the new meal, its portion and the updated day totals; not accepted → the reasons in
   plain language, the suggested alternative, and **"Try another"** (passes the refused/offered keys as `exclude`);
   none available → "No valid replacement is currently available for this meal."
3. History: a replaced meal is marked "replaced at your request" in the plan history.
4. English and Arabic texts; no wording claiming the meal is safe or healthy.
5. Doctor dashboard (optional, read only): replacement records visible in the patient's plan history; **no approval**.

### 3.5 Reason codes for an unsuitable request (closed list, proposal)
`contains_patient_allergen:<group>` · `allergen_information_unknown:<food>` · `restriction_not_confirmed:<restriction>` ·
`not_for_this_meal_slot` · `exceeds_meal_target:<nutrient>` (with values) · `below_meal_target:<nutrient>` ·
`day_target_would_be_exceeded:<nutrient>` (with values) · `portion_outside_permitted_limits` · `variety_limit_reached`
· `meal_not_in_catalogue` · `nutrient_value_missing:<nutrient>` · `plan_needs_new_generation` · `generation_on_hold`.
Example (high-calorie request): "This meal has 1,050 kcal even at the smallest permitted portion. The approved
maximum for this meal is 700 kcal." Numbers come only from the patient's approved targets and the catalogue.

### 3.6 Patient-selected meal: assessment before confirmation (added 27 Dec 2026, revision 2)

A meal the patient picks is **never accepted or rejected by its name or category alone**. It goes through two steps.

**Step 1 — Assess (nothing is saved):** `POST /gmp/meal-plans/{plan_id}/replacements/assess`, body
`{day, slot, template_id}`. The server:
1. loads the meal's **ingredients and their nutritional data from the pinned, approved catalogue** (never from the
   client; a meal that is not in the catalogue cannot be assessed → `meal_not_in_catalogue`, not added);
2. calculates the **patient-specific portion**: the template's reference amounts × a permitted scale (P01–P04),
   closest to the reference, fitted to the slot's approved targets and to what the **other meals of that day leave of
   the daily range**. No other portion source is used (no estimated portion; a patient's own past meal with
   estimated portions follows the existing approved rule P10);
3. calculates the **complete nutrition** of that portion: energy, carbohydrate, protein, fat and fibre per ingredient,
   per meal and for the resulting day, with the existing rules: a reported value is shown as calculated; a "below
   detection limit" value as "less than X"; a missing value as **"not available"** (never 0);
4. compares the values with the approved **per-meal** and **daily** targets and the portion limits;
5. checks **every ingredient** against allergies and restrictions, plus eligibility, conditions / medications rules,
   slot rules and variety;
6. returns the full result to the app: the portion (every ingredient with its amount), the nutrition table, the
   per-meal and daily comparison (value, approved range, within / above / below) and the **suitability result**:
   - **suitable** → an `assessment_id`, valid only for this plan version, day, slot, meal, portion and the exact data
     used (snapshot, catalogue, templates, policy and target hashes);
   - **unsuitable** → **every** failed reason with the calculated values and the applicable limit, e.g. "Energy of
     the smallest permitted portion: 1,050 kcal. Approved maximum for this meal: 700 kcal."; plus up to N
     **alternatives that have already passed all checks** (each with its own nutrition table), and "Try another".
   If no portion can be calculated (e.g. a targeted nutrient is missing for an ingredient), the result says so
   (`nutrient_value_missing:<nutrient>`, following the existing rule: a targeted nutrient must be reported) and no
   numbers are invented. A missing **non-targeted** value (e.g. fibre, which has no target under D6) is shown as "not
   available" and does not by itself make the meal unsuitable — the existing approved rule.

**Step 2 — Confirm:** `POST /gmp/meal-plans/{plan_id}/replacements` with `{request_id, assessment_id}`. The server
**does not trust the earlier result**: it reloads the current patient data and inputs, recomputes the portion and
nutrition, re-runs every check, builds the new plan (unaffected meals copied exactly) and runs the **independent
validator** on the whole plan. Only if everything passes is the new version committed (atomic, previous plan
superseded). If anything changed since step 1 (new allergy, new targets, plan replaced, hold) the confirmation is
refused with the reason and, where possible, a fresh assessment.

**No bypass:** the client never sends ingredients, amounts, nutrition values or a suitability flag — the API accepts
only ids, and any other field is rejected. There is no "add anyway" path. An `assessment_id` from another patient,
plan or slot is rejected.

**App:** a "Choose a meal" list (catalogue meals for that slot type), a **result screen** with the portion, the
nutrition table and a clear result ("Fits your plan" / "Does not fit your plan" — no "safe" or "healthy" wording, as
required by the text screen), the reasons with numbers, the checked alternatives, "Try another", and **Confirm** only
when the result is suitable.

**New decision D-R6:** should a patient be able to pick a meal from **another meal category** (e.g. a lunch meal for
breakfast)? Today the slot category is an approved rule (`fits_slot`). Recommended: the meal is still fully assessed
and its nutrition shown, and "not approved for this meal slot" is reported as one reason; whether it blocks stays an
approved rule (the doctor's category decisions), never the patient's choice.

---

## 4. Reuse vs new

| Reused unchanged | Extended | New |
|---|---|---|
| `FoodFilter`, `assess_patient`, `fits_slot`, `arithmetic`, `fit_template_variants`, `_rank`, `validate_plan` V01–V22, plan store, atomic supersede, idempotency, holds | contracts (trigger, record), validator (V23, V20), orchestrator (replacement path), app plan screen | `replacement.py`, 2 API endpoints, app replacement sheet + result screen, reason-code texts |

Rough effort (estimate): engine + contracts + validator 2–3 days; backend 1.5–2 days; app 1.5–2 days; tests included.
Allergen classification (3.1) is separate: about 1 day plus the doctor's one-time approval.

---

## 5. Tests required

**Allergy protection**
- A1 a peanut-allergic patient never receives "Peanut butter, creamy" or any template containing it — in generation,
  in alternatives, and in replacement; also when the patient explicitly chooses that meal (refused with
  `contains_patient_allergen:peanuts`).
- A2 the allergen is a **secondary** ingredient of a template → the template is refused.
- A3 a food with unknown allergen data is refused for an allergic patient; "may contain" refuses.
- A4 an allergy added after the plan was generated → a replacement request uses the new data; unchanged meals that now
  conflict cause `plan_needs_new_generation` (no patched plan).
- A5 the meal name is not used: a neutral name with an allergen ingredient is refused.
- A6 validator V13 rejects a tampered replacement containing an allergen.

**High-calorie / unsuitable requests**
- H1 a chosen meal whose smallest permitted portion exceeds the meal's approved energy maximum → refused with the
  numbers; a validated alternative is offered when one exists.
- H2 a meal that fits its own slot but would exceed the **daily** maximum with the other meals fixed → refused
  (`day_target_would_be_exceeded`).
- H3 carbohydrate above / below the approved range → refused.
- H4 no universal limit: the same meal is accepted for a patient whose approved target allows it and refused for one
  whose target does not.
- H5 "Try another" never repeats an excluded meal; when every option is exhausted → "no valid replacement".
- H6 no request field can override a target, a limit, an allergy or a rule (fields are rejected by the API schema).

**Portion scaling**
- P1 the replacement's portion is the permitted scale closest to the reference that meets the slot target and the
  remaining daily range; amounts on the rounding step and within P01–P02.
- P2 two patients with different approved targets get different portions of the same replacement meal.
- P3 no permitted portion fits → refused, never stretched.

**Nutritional recalculation**
- N1 the replaced meal's item nutrients, meal total and day total are recomputed from the catalogue and match the
  validator's independent arithmetic.
- N2 missing values stay unknown (never zero); a targeted nutrient missing → the meal is refused.
- N3 the replacement record's nutrient effect equals new minus old.

**Preserving the rest of the plan**
- R1 after a replacement, every other meal (all days, all slots) is byte-identical to the previous plan (V23).
- R2 the previous plan becomes superseded with `superseded_by`; history keeps both; exactly one active plan.
- R3 idempotency: repeating the same request id returns the same result; no second version.
- R4 a replacement on a past day / outside the plan / on a superseded plan is refused (409/400).
- R5 replacement during a generation hold is refused; a concurrent replacement and glucose regeneration cannot both
  commit (compare-and-set).
- R6 variety: the new meal does not break the repeat limit in any window touching the changed day.
- R7 storage failure leaves the previous active plan unchanged (503).

**Patient-selected meal assessment (revision 2)**
- S1 the assessment reads ingredients and values from the pinned catalogue; a client-supplied amount, nutrient or
  suitability field is rejected by the API schema.
- S2 the result contains every ingredient with its calculated amount and energy, carbohydrate, protein, fat and fibre
  per ingredient, meal and day; a missing value is "not available" (never 0); "below limit" is shown as "less than".
- S3 unsuitable result lists every failed check with its calculated value and the approved limit; the meal is not added.
- S4 every alternative offered with an unsuitable result passes the full checks (re-validated in the test).
- S5 confirm re-computes everything: a target, allergy or catalogue change between assess and confirm → refused; a
  reused, foreign or expired `assessment_id` → refused.
- S6 confirm runs the independent validator; a forced validator failure → nothing saved, previous plan active.
- S7 a meal not in the catalogue → `meal_not_in_catalogue`, nothing invented.
- S8 a targeted nutrient missing for an ingredient → unsuitable with `nutrient_value_missing`; missing fibre (not
  targeted) → shown as not available, not by itself unsuitable.
- S9 portion is only reference × permitted scale; no other portion source is accepted.
- S10 a meal from another category → fully assessed; the category reason is reported (blocking per D-R6).

**App**
- U1 widget tests for the replace sheet, accepted / not accepted / none-available states (English and Arabic).
- U2 end-to-end against the local demo backend with a synthetic allergic patient.

---

## 6. Decisions needed from Rand (none taken here)

- **D-A1** Allergen classification approach (3.1) and the cross-contact rule for generic foods (clinical: the doctor
  approves the rule once).
- **D-R1** Should the patient be able to **choose a specific meal**, or only ask for "another meal"? (Recommended:
  both, with the chosen meal assessed and explained.)
- **D-R2** Which meals can be replaced: future days only, or also today's remaining meals? (Recommended: today's
  remaining slots + future days.)
- **D-R3** If no replacement fits with the other meals of the day fixed: refuse (recommended), or allow GMP to
  re-fit portions of the **same day's** other meals (each change recorded)?
- **D-R4** Any limit on the number of replacements (product decision, not clinical)?
- **D-R5** Whether replacement records are shown to the doctor (read only).
- **D-R6** Whether a patient-chosen meal from another meal category may fill a slot (section 3.6; recommended: the
  approved category rule decides, the meal is still fully assessed and explained).
- **D-R7** How long an `assessment_id` stays valid before a new assessment is needed (technical; recommended: short,
  e.g. until the plan or patient data change, and at most a few minutes — confirm always re-checks anyway).
- **Authorization** to implement sections 3.1–3.4 in `GMP_ML_candidate`, `GMP_Backend_candidate` and
  `DMS_shared_baseline_candidate/patient_interface`, with backups first.

---

## 7. Integrity (this step)

- Only this report was created. No code, package, tracker, plan, repository, backup, production or Firebase change.
- Candidates read only (status entries unchanged: 274 / 94 / 127). Nothing committed, pushed or deployed.
