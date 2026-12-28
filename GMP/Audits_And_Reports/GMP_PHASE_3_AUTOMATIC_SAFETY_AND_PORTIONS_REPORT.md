# GMP Phase 3 — Automatic Allergy Handling, Replacement and Serving Sizes: Inspection Report

**Date:** 27 December 2026 · **Type:** inspection and proposal only · **Status:** waiting for Rand's review

Nothing was changed for this report: no implementation code, no Doctor Approval Package, no Excel tracker, no
implementation plan, no repository, no production system. Nothing was committed, pushed or deployed. No clinical
decision was made or approved. Every "proposal" below is a proposal for review, not something that exists.

Inspected (read only): `GMP_ML_candidate` (engine `dms_ml.meal_plan` 1.3.0, validator 1.0.0, R1 allergen layer
`dms_ml.recommend`), `GMP_Backend_candidate`, `DMS_shared_baseline_candidate` (patient-information schema),
`GMP_DOCTOR_APPROVAL_PACKAGE.md` (version 4), `GMP_DOCTOR_APPROVAL_TRACKER.xlsx`, `GMP_PHASE_3_IMPLEMENTATION_PLAN.md`.

---

## 0. Summary (plain language)

| Requirement | Today | Gap |
|---|---|---|
| GMP calculates portions automatically | **Yes** — every meal is scaled automatically to the patient's approved targets, within the policy's portion limits | The package still asks the doctor for a serving per food (39) and per template (19); the code still requires them before publishing |
| Uses age, sex, height, weight, BMI | **Only through the approved targets.** The engine never reads them for calculations | Using them directly needs an approved calculation method (a clinical rule); none exists and none may be invented |
| Checks all ingredients for allergens | **Yes** — every ingredient of every meal, plus an independent re-check of the final plan | — |
| Unknown allergy information is never safe | **Yes** — unknown patient allergies → no plan; unknown food allergen data → food excluded for allergic patients | — |
| Automatic safe replacement of an unsafe ingredient | **No** — the whole meal is dropped and another meal is tried | Missing: replacement search, replacement rules, validator support |
| Recalculate nutrition after a change | **Yes** for existing changes (portion change, substitution in a patient's own meal) | Must be extended to the new replacement |
| If nothing safe exists: no forced food | **Yes** — another meal is tried; if none fits, the whole plan is refused with the reason | — |
| Doctor does not enter allergen data for every food | **No** — the package asks the doctor to fill 14 allergen groups × 39 foods | A reliable allergen source and a data-preparation role are needed |
| Doctor does not approve every food / template | **No** — 39 food decisions + 19 template decisions, each required by the code | A rule-based acceptance with an exception queue is proposed (section 4) |

The most important practical point: **USDA publishes no allergen data.** Until allergen data come from a reliable
source (section 3), every food stays "unknown" and GMP — correctly — cannot plan for any patient with an allergy.

---

## 1. What already exists (verified in the candidate code)

### 1.1 Serving sizes (portions)
- `portions.py` `fit_template_variants`: each template has reference amounts. GMP tries **one scale for all scalable
  ingredients** on a grid from `min_scale` to `max_scale` in steps of `scale_step` (policy P01–P03), closest to the
  reference first. Each amount is rounded to `amount_step` (P04). A portion is kept only if the meal meets the
  **slot's approved targets**.
- `builder.py`: the day search then chooses meals so the **daily approved targets** are met; several portion
  variants per meal (P20) let it balance the day. A meal that cannot meet its targets within the limits is dropped,
  never stretched.
- Patient's own meals (`preservation.py`): one ingredient may be adjusted between `min_adjustment` and
  `max_adjustment` (P05–P06), smallest change first.
- **No per-portion approval exists in the engine**: portions are computed per patient, per plan, automatically.
- Nutrition per item = source value × amount / basis amount (`arithmetic.py`); missing values stay unknown, never 0;
  targeted nutrients must be reported for a food to be used.

### 1.2 Patient data used
- Targets: `targets.py` Path A — the doctor-entered target set (energy, carbohydrate …, per slot and per day) must
  be present, **approved**, effective for the whole plan, for this patient. Never defaulted.
- Path B (a calculation method from age/sex/height/weight) is an **empty registry**: no equation, activity factor
  or ratio is approved, so none is used.
- Date of birth, sex, height, weight: checked only as required fields (policy P13) and for validity (e.g. future
  date of birth). **Not used in any calculation. GMP does not compute BMI.** (The System Backend stores weight with
  height and BMI and shows "BMI (calculated)" in reports, so the doctor can see it when entering targets.)

### 1.3 Allergies
- Patient side (`eligibility.py`, System Backend `AllergiesIn`): allergy information must be "provided" — either a
  confirmed "no known allergies" or a non-empty list of the 14 EU Annex II groups. Anything else → **refusal**. An
  allergy outside the 14 groups (`other_allergies`) reaches GMP as "unknown" → **refusal** (never ignored).
- Food side (`restrictions.py` `FoodFilter`): for a patient with allergies, a food is excluded if its allergen data
  are **unreviewed** (unknown is not "none") or if it contains a patient allergen. The allergen list is fail-closed:
  every group not explicitly "does not contain" counts as contained (`may_contain`, exempt derivatives included).
- Every ingredient is checked: templates (`builder.py`) — **any** blocked ingredient blocks the template; patient
  meals (`preservation.py`) — any blocked item blocks preservation. Meal names are never used to decide allergens
  (names are screened only for medication language).
- Final check: validator **V13** independently re-checks every item of the final plan against the patient's
  allergies and restrictions. A failed check → no plan.

### 1.4 When no safe option exists
- Blocked or unfitting meals are recorded in the exclusion summary (for example `template_food_contains_patient_allergen`).
- If a slot has no allowed meal → refusal `no_candidate_for_slot`; if no combination meets the daily targets →
  `no_valid_day`. **No partial plan and no forced food.**

### 1.5 Changes and recalculation
- Patient's own meal: (1) kept, (2) one portion adjustment, (3) one **approved substitution rule**
  (`SubstitutionRule`: from-food, to-food, amount ratio, named reviewer). After each change the nutrition is
  recalculated and the effect is recorded (`nutrient_effect`).
- The validator recalculates every number with its own arithmetic (V07–V11) and checks the minimal-change order (V21).

---

## 2. What needs modification

### 2.1 Engine (not done — proposal)
1. **No allergy-triggered replacement exists.** The substitution step is only reached when a patient's meal *fails its
   targets*; a meal containing an allergen is dropped *before* that step. Templates are never modified: one unsafe
   ingredient drops the whole template.
2. **Replacement candidates exist only as individually approved pairs** (`SubstitutionRule`, each with a named reviewer
   and a fixed amount ratio). That is a per-replacement approval, which conflicts with the new decision. The
   production substitution list is empty.
3. **The validator would reject a replacement today**: V21 requires a modified meal's original to have failed its
   targets (an allergy replacement of a meal that fit would fail), and V14 requires a template meal's items to equal the
   template's ingredients. Both need a new, explicitly validated change type.
4. **Catalogue publication requires per-food serving definitions** (`catalogue_review.food_review_problems`:
   `no_serving_definition`; checker C2) and **per-template servings approved by a reviewer** (`catalogue_publish`,
   checker C7/C8), although the engine never reads a per-food serving at plan time (`FoodSnapshot` has no serving).
5. **Catalogue publication requires a per-food allergen review by a registered reviewer** (14 groups) and per-food
   acceptance of every "medium" quality flag (D1/D3/D7 per-food acceptance). `CATALOGUE_REVIEWERS` is empty.

### 2.2 Doctor Approval Package — conflicts with the clarified requirements (NOT edited)

| # | Where | Current text / field | Conflict |
|---|---|---|---|
| C1 | How to use, line 13 | "Allergen and dietary information … All 39 foods are therefore unreviewed" | Implies the doctor will review them |
| C2 | How to use, line 14 | "Portions: every amount … PROPOSED DRAFT portion, not a clinically approved portion" | Implies portions need clinical approval |
| C3 | Section B intro (line 170) | "allergen review not done … serving definition none" | Presents both as doctor tasks |
| C4 | Section B, every food card (39×) | "Allergens (14 groups): … **Doctor to record each group**" | Doctor enters allergen data per food |
| C5 | Section B, every food card (39×) | "Dietary attributes … **doctor to record**" | Same pattern as allergens (per-food data entry) |
| C6 | Section B, every food card (39×) | "Serving definition (g): ____" | Per-food serving approval |
| C7 | Section B, every food card (39×) | "Decision (Fxx): Approve / Reject / Request changes" | Doctor approves every food |
| C8 | Section B, 18 food cards | "Items the doctor must accept or reject" (all 18 are energy fallbacks 958/957 under D1) | Per-food acceptance that D1 already decides as a rule |
| C9 | Section C intro | "PROPOSED DRAFT portion … one proposed serving" | Portions presented as needing approval |
| C10 | Section C, every template (19×) | "Approved serving (doctor): ____" | Per-template serving approval |
| C11 | Section C, every template (19×) | "Decision (MT-…): Approve / Reject / Request changes" | Doctor approves every meal template |
| C12 | Section C, every template (19×) | "Allergy and dietary validation: not available" | Correct today, but should become an automatic check result |
| C13 | D1 option A, D3 option A | "each alternative accepted per food" / "205.2 accepted per food" | Per-food acceptance — keep as decided for now, but needs a different mechanism (section 5) |
| C14 | D7 project position | "estimated only … after doctor acceptance"; "not stated … per-food acceptance" | Same as C13 (kept as decided) |
| C15 | Completion checklist | "Section B: all 39 foods decided (allergens 14/14, dietary 4/4, …, serving)"; "Section C: all 19 templates decided (…, approved serving)" | Per-item completion targets |
| C16 | Section E | No item for who prepares allergen data or for the replacement rule | Missing governance items |
| C17 | Section D | No setting for automatic replacement | Missing policy item (only if Rand decides to add one; see section 7) |

Not in conflict (keep): D2/D4 (doctor-entered and approved **patient targets**), D5 (technical rule), D6, P01–P22
(portion limits, variety, preservation, eligibility, conditions, medications are clinical rules approved **once**),
G1–G6.

### 2.3 Excel tracker — sections that would need changing (NOT edited)

| Sheet | Columns / cells | Change needed |
|---|---|---|
| Foods | AC "Allergen review", AE–AR (14 allergen groups) | Not a doctor entry: show the result from the allergen data source (section 3), read-only |
| Foods | AD "Dietary review", AS–AV (4 dietary attributes) | Same as allergens |
| Foods | AX "Serving definition (g)" | Remove (portions are calculated) |
| Foods | AW "Accept the items needing acceptance?" | Replace by the exception queue (section 5); only foods with an exception appear |
| Foods | AY "Decision", AZ–BB | Replace by rule-based acceptance status (section 4) |
| Templates | P "Allergy / dietary validation" | Becomes an automatic check result |
| Templates | S "Approved serving" | Remove (reference amounts are only the scaler's starting point) |
| Templates | T "Decision", Q–R category decisions, U–W | Replace by one library-level review (section 4); category rules approved once |
| Template Ingredients | F "PROPOSED amount (g)" heading | Rename to "Reference amount (starting point for automatic scaling)" |
| Progress | rows 3–4 (Foods 39, Templates 19) and their formulas | Recount against the new structure |
| Read Me | wording on per-food/per-template review | Update |
| Policy Decisions | (optional) new rows for the replacement rules | Only if decided (section 7) |
| Governance | new rows (allergen data provider, data-preparation reviewer role) | Section 7 |

---

## 3. Who or what should provide reliable allergen information

USDA FoodData Central Foundation Foods publishes **no allergen or "may contain" data and no ingredient
statements**. The R1 allergen data layer in the ML project (`ingredient_allergens.json`, 125 ingredients) is also
**entirely unreviewed** with no registered reviewers, so it cannot be used as a source either. Therefore something
must be added. Proposal (for decision — nothing here is approved):

**3.1 Single-ingredient whole foods (about 31 of the 39)** — e.g. apples, broccoli, eggs, haddock, milk, walnuts,
lentils, rice. Their Annex II group follows from what the food *is* (milk and cheeses → milk; eggs → eggs; haddock,
salmon → fish; walnuts → tree nuts; oats → cereals containing gluten, because Annex II names oats).
- **What provides it:** a documented **allergen classification table** (food identity / USDA category → Annex II
  groups), prepared once by the engineering / data team from the Annex II definitions, applied automatically by GMP,
  and checked by an independent automatic checker plus a second person.
- **Doctor's role:** approve the *classification method and its cross-contact rule once* — not each food.
- **Open clinical question (not decided here):** how cross-contact ("may contain") is treated for generic foods
  without a label (e.g. oats and wheat; nuts processed together). Until decided: **unknown → blocked**.

**3.2 Processed / commercial or multi-ingredient foods (about 8 of the 39)** — whole-wheat bread (commercial),
whole-grain pasta, marinara sauce (ready-to-serve), peanut butter, almonds dry roasted with salt, canned green beans,
canned chickpeas, canned tuna. Their recipes vary by manufacturer and can contain unlisted allergens (e.g. some
canned tuna contains soy-based broth; bread may contain soy, milk or sesame).
- **What provides it:** the **actual product's ingredient list and precautionary allergen labelling** (the product
  label, the manufacturer, or a licensed branded-food database with allergen declarations). Generic USDA records
  cannot provide this.
- **Until then:** these foods stay **allergen-unknown → excluded for every patient with an allergy** (still usable for
  patients with a confirmed "no known allergies"). This is the current behaviour and must not change.

**3.3 Who performs the data entry:** a named data-preparation role (engineering/data team member or a dietitian),
registered in the reviewer list for **data preparation**, with a second-person check. This needs a governance
decision and a separate reviewer-configuration authorization (like G1/G2) — **not made here**.

**3.4 Dietary attributes** (vegetarian, vegan, gluten-free, lactose-free) can follow the same route (3.1/3.2); the
gluten-free and lactose-free attributes for processed foods need label data in the same way.

---

## 4. Proposed alternative to manual doctor approval of every food and template

**Principle:** the doctor approves **rules once**; GMP applies them to every food, template, plan and patient
automatically; the doctor sees only **exceptions** and a **library-level summary**.

### 4.1 Foods — rule-based acceptance
A food becomes usable automatically when ALL of these hold (each check exists today or is listed in section 2):
1. Source record pinned and unchanged (exists: canonical content pin).
2. Value selection follows the approved D1 / D3 / D5 / D7 rules (exists for D1/D3/D5; D7 has no alternatives today).
3. No **exception** flag outstanding (section 5).
4. Allergen and dietary data present from an approved source (section 3), or explicitly "unknown" (then the food is
   excluded only for the patients it might affect — current behaviour).
5. The independent catalogue checker passes (exists: `catalogue_check.py` C1–C8, to be adapted).

Result: no per-food Approve/Reject from the doctor; the published catalogue is pinned by checksum as today.

### 4.2 Templates — automatic checks plus one library review
- Automatic: every ingredient is a usable catalogue food; nutrition recalculated from the catalogue (exists);
  allergens and dietary attributes derived from **all** ingredients (new — automatic, no per-template entry);
  category consistent with the slot mapping (exists); reference amounts in the food's unit (exists).
- Clinical oversight: the doctor approves the **template design rules once** (for example which categories a meal may
  fill, and whether a composition rule is wanted — **no rule is proposed or invented here**) and reviews the
  **template library as a whole** (one sign-off for the version, with a summary table), not 19 separate forms.
- Optional extra oversight (if Rand wants it): the doctor reviews a **sample of generated plans** for synthetic
  patients before release. This is oversight, not a per-plan approval (plans still need no doctor approval).

### 4.3 What this changes in the code (later, after review)
- `catalogue_review` / `catalogue_publish` / `catalogue_check`: replace "approved by a reviewer per food" with
  "accepted by the pinned rule set + exceptions resolved"; drop the per-food serving requirement; derive template
  allergens from ingredients; replace per-template serving approval by the library sign-off.
- All of this is a **change to governance-related code** and needs Rand's authorization first.

---

## 5. How exceptional estimated (and other flagged) nutritional values should be reviewed

**Current mechanism:** every "medium" quality flag must be accepted inside each food's individual review
(`accepted_flags`): alternative nutrients (D1 958/957, D3 205.2), estimated values (D7), "derivation not stated"
(D7), negative published values (D3, never used).

**What the 39 foods actually contain (checked in the tracker):** 18 per-food acceptance items, **all energy
fallbacks** (16 × 958, 2 × 957) — exactly what D1 option A describes. **No planning value is estimated or
"not stated"**, no food uses 205.2, and fibre is missing for 18 foods (fibre is not targeted, D6).

**Proposal — "exception queue" instead of per-food review forms** (D3 and D7 stay as decided):
1. **Rule-covered flags are accepted by the rule.** Once the doctor confirms D1 option A, a 958/957 energy fallback
   is an application of that rule, so it would not need a separate per-food tick. *This is a change to how D1/D3 are
   worded and needs Rand's and the doctor's agreement — not changed here.*
2. **Genuine exceptions stay with the doctor, as D7 requires:** estimated values and "derivation not stated" values of
   a **planning nutrient** go into an exception queue. The doctor reviews only those entries (food, nutrient, value,
   USDA code, why it is flagged, which templates use it) and accepts or rejects each. Today the queue would be
   **empty** for the 39 foods.
3. **Until accepted, the value is not used** (the food is unusable for that targeted nutrient) — never zero, never
   relabelled.
4. **Negative published values** are never used and never queued for acceptance (D3 sub-decision).
5. Each acceptance is recorded with who, when and the exact source value; a changed source value reopens it.

---

## 6. How automatic serving-size calculation should work

**Inputs (all from approved or published sources):**
- The patient's **approved targets** per slot and per day (D2/D4; doctor-entered and approved per patient — this is
  where age, sex, height, weight, BMI and clinical information are taken into account, by the doctor).
- The **database values** of each ingredient on its published basis (per 100 g, raw / dry / cooked as published, D5),
  selected by D1/D3/D7.
- The **template reference amounts** — the starting point and the ingredient proportions, not an approved serving.
- The **portion rules** P01–P06 (approved once as policy).

**Calculation (already implemented — the change is only that no per-food/per-template serving is approved):**
1. For each slot and template: try scales from the reference (1.0) outwards within P01–P02, step P03; amount =
   reference × scale, rounded to P04, in the ingredient's own published unit and preparation basis (no conversion).
2. Recalculate the meal's nutrition from the database values; keep only portions meeting the slot targets.
3. Choose the day's combination meeting the daily targets; if none exists within the limits → refuse (never stretch).
4. Validator recomputes every amount and nutrient independently (V07–V11, V16).

**Using age / sex / height / weight / BMI directly:** not possible without an **approved calculation method**
(Path B is empty). Options for later, each needing clinical approval: (a) keep doctor-entered targets (current, D2);
(b) an approved method *proposes* targets from the patient data and the doctor approves them (D4 already separates
target approval from plan approval). **No equation is proposed or invented in this report.**

**Display (optional, later):** USDA household measures (e.g. "1 egg whole = 50.3 g") can be shown next to the
calculated grams as a description only — never as a recommended serving (as the catalogue already states).

---

## 7. Proposed automatic replacement (design for review — NOT implemented)

1. Detect: an ingredient of a template (or of the patient's own meal) is blocked for this patient (allergen,
   unknown allergen data, dietary restriction).
2. Candidates: foods in the **same approved replacement group** as the blocked ingredient. The groups (e.g. which
   foods may replace each other in a meal) are a **nutrition rule approved once** as a table — replacing today's
   per-pair approvals. **No groups are proposed or invented here.**
3. Filter each candidate with the same hard filters (allergens fail-closed, dietary restrictions, reported targeted
   nutrients, same unit and preparation basis, usable and published).
4. Amount: start from an approved amount rule (open decision: same weight, equal carbohydrate, or equal energy), then
   re-fit the whole meal with the existing portion grid to the slot targets.
5. Recalculate nutrition from the database; record the change (from / to food, amounts, reason "allergen", nutrient
   effect) in the plan.
6. If no candidate fits → drop that meal and try other meals (existing); if none → refuse (existing). Never force a
   food.
7. Validator: new independent check that the replaced food was blocked, the replacement is allowed and in the
   approved group, the amounts follow the rules, and all numbers recompute.
8. **Patient's own meals:** the R1 analysis showed a caller's description of a meal may be incomplete (unverified
   composition). Replacing an ingredient in a patient's own meal is only safe if its composition is verified;
   otherwise keep today's behaviour (the meal is not preserved).

---

## 8. Clinical oversight vs automatic handling

**Requires clinical oversight (the doctor; rules approved once, or per patient where stated):**
- Patient nutrition targets — per patient (D2/D4); with one doctor, G4 self-approval governance is still open.
- Value-selection rules D1, D3, D6, D7 (project positions / decisions as already recorded).
- Exception queue entries: estimated / "not stated" planning values (D7) — only when they occur.
- Portion limits and the other generation policy settings P01–P22 — once per policy version.
- Allergen classification method and its cross-contact rule (section 3) — once.
- Replacement groups and the replacement amount rule (section 7) — once.
- Template design rules / category mapping and the library-level sign-off (section 4.2) — once per library version.
- Patient-level clinical questions the engine refuses on (unknown conditions, medications) — as today.

**GMP handles automatically (no doctor action per item):**
- Patient eligibility and missing-data refusals.
- Checking every ingredient of every meal against the patient's allergies and restrictions (fail-closed).
- Selecting meals, calculating every portion, balancing days, variety.
- Searching for and validating replacements (after section 7 is implemented and its rules are approved).
- Recalculating nutrition after every change.
- Independent final validation of every plan; refusing with a reason when no safe plan exists.

**Neither the doctor nor GMP (data preparation, a named non-doctor role):**
- Entering allergen / dietary data from the approved source (section 3), with a second-person check.

---

## 9. Tests needed

Existing tests already cover: refusal when allergy information is missing (`test_meal_plan.py`,
`test_meal_plan_generation.py`); exclusion of unreviewed allergen data and of foods containing an allergen
(`test_meal_plan.py`, `test_meal_plan_bahrain.py`); validator V13 (`test_meal_plan_validator.py`);
`no_candidate_for_slot` (several); substitution and portion adjustment with nutrient effect (`test_meal_plan.py`,
`test_meal_plan_generation.py`); portion variants (`test_food_catalogue.py`, `test_meal_plan_evaluation.py`).
No test today covers a template blocked by an allergen in one ingredient only (`template_*` exclusion code), and
none can cover replacement (not implemented).

### 9.1 Allergy exclusion (add)
- A1 template with ONE allergen ingredient among several is never selected; exclusion code recorded.
- A2 allergen detected from the ingredient, not the meal name (a neutral name with an allergen ingredient is blocked;
  an alarming name without one is not affected).
- A3 `may_contain` and `contains_exempt_derivative` block like `contains`.
- A4 unknown (unreviewed) food allergen data → excluded for allergic patients; allowed for confirmed "no known allergies".
- A5 patient allergy outside the 14 groups → refusal (end-to-end through the GMP Backend).
- A6 validator V13 fails a tampered plan that contains an allergen (already exists — keep).
- A7 multi-allergen patient: union of all allergens blocked.

### 9.2 Automatic replacement (add with the implementation)
- R1 blocked ingredient replaced by an allowed food of its approved group; the plan records the change and reason.
- R2 replacement candidate containing another patient allergen is skipped.
- R3 replacement with unknown allergen data is never used.
- R4 replacement failing a dietary restriction is skipped.
- R5 no allowed candidate → meal dropped, another meal used; no candidate for the slot → refusal (no forced food).
- R6 replacement outside any approved group is never used (no free swapping).
- R7 deterministic: same inputs → same replacement.
- R8 validator rejects a plan whose replacement was not needed, not in a group, or wrongly sized.
- R9 patient's own meal with unverified composition is not modified for allergens (stays unpreserved).

### 9.3 Nutritional recalculation (add)
- N1 after replacement, item nutrients = database value × amount / basis (exact Decimal) and match the validator's
  Fraction recomputation.
- N2 meal and day totals recomputed; slot and daily targets re-checked; a replacement that breaks the daily range is
  not accepted.
- N3 a replacement food with a missing value for a targeted nutrient is excluded (never zero).
- N4 a replacement food with a missing value for a non-targeted nutrient: total shown as unknown (never zero).
- N5 recorded nutrient effect equals after − before.

### 9.4 Serving-size generation (add)
- S1 different approved targets for two synthetic patients → different calculated portions from the same template.
- S2 every amount lies within P01–P02 of the reference and on the P04 rounding step.
- S3 no permitted portion meets the targets → template dropped, never stretched; no meal → refusal.
- S4 amounts are in the food's published unit and preparation basis (dry oats stay dry weight; no conversion).
- S5 publication no longer requires a per-food serving definition (after the code change) — and still requires
  everything else.
- S6 patient data present but no approved target method → age/sex/height/weight never change a portion (guard
  against silent use).

### 9.5 Catalogue / review mechanism (add with section 4–5 changes)
- E1 a food with only rule-covered flags is accepted automatically after the rule is approved.
- E2 a food with an estimated / not-stated planning value is unusable until its exception is accepted.
- E3 a changed source value reopens an accepted exception.
- E4 template allergens derived from all ingredients equal the union of the ingredient allergens (fail-closed).

---

## 10. Remaining decisions (for Rand; none taken here)

1. **Allergen data source** for whole foods (classification table) and processed foods (label / branded database) —
   and whether processed foods stay excluded for allergic patients until label data exist (recommended: yes).
2. **Data-preparation role**: who enters allergen/dietary data, the second-person check, and the reviewer-list
   authorization (governance, like G1/G2).
3. **Cross-contact rule** for generic foods (clinical; doctor).
4. **Rule-based acceptance** of foods and the **library-level** template sign-off instead of 58 per-item decisions.
5. **D1/D3 wording**: whether rule-covered alternatives (958/957, 205.2) still need a per-food tick once D1/D3 are
   decided, or move to rule acceptance; D7's exception queue for estimated / not-stated values (D3 and D7 kept as
   decided until then).
6. **Replacement groups and amount rule** (clinical; approved once) and whether to add a policy setting for them.
7. Whether to offer an **approved target-calculation method** (Path B) later, or keep doctor-entered targets only.
8. After these decisions: authorization to update the package, tracker and implementation plan, and to implement the
   engine, validator and catalogue changes in the candidate copies.

---

## 11. Integrity (this step)

| Item | Result |
|---|---|
| `GMP_DOCTOR_APPROVAL_PACKAGE.md` | not modified (sha256 597e980b87d1af26…, last saved 16:19:00) |
| `GMP_DOCTOR_APPROVAL_TRACKER.xlsx` | not modified (sha256 3766a7d14da7b57a…, last saved 16:12:57) |
| `GMP_PHASE_3_IMPLEMENTATION_PLAN.md` | not modified (sha256 815e712ed524a1d3…, last saved 11:41:46) |
| Candidates `GMP_ML_candidate` / `GMP_Backend_candidate` / `DMS_shared_baseline_candidate` | read only; status entries 274 / 94 / 127 (unchanged) |
| Active repositories | not touched (ML `ml-improvements` @ 59020ae, GMP Backend `gmp-stage1-contracts` @ c5a1ca9, DMS System Backend unchanged) |
| Backups | not touched |
| Production / Firebase | not contacted |
| Commits, pushes, deploys | none |
| Clinical decisions | none made; no doctor approval recorded or implied |

The only new file is this report.
