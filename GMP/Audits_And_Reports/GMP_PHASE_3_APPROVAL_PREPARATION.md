# GMP Phase 3 — Approval Preparation

**Date:** 27 December 2026 · **Type:** inspection and preparation only (no repository changed, no approval made, no setting changed)
**Inspected:** `GMP_ML_candidate`, `GMP_Backend_candidate`, `DMS_shared_baseline_candidate` (code and configuration files). Production Firebase was **not** accessed.

---

## Part 1 — The doctor reviewer

### Findings

| Question | Finding (verified in the code) |
|---|---|
| How the doctor is identified | By their **Firebase Authentication uid**. The System Backend verifies the Firebase ID token and reads the role from Firestore `users/{uid}.role` (`backend/app/auth/deps.py`, `require_doctor`: role must be `"doctor"`). The dashboard signs in with the same Firebase account. |
| Is the real doctor's uid recorded in the candidates? | **No.** The candidates hold no `.env` files (only `.env.example`, which has no reviewer or approver keys). No doctor uid appears in the code, dashboard configuration, Firebase configuration or documentation. The only doctor ids in the repositories are **synthetic test ids** (`doc1`, `doctor-token`, `test-…`), which must not be used. |
| Can it be established without production access? | **No.** The uid exists only in the production Firebase project (Authentication users and `users/{uid}`), which this work may not access. |
| Reviewer ID the food / template workflow requires | Any identifier matching `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$` that does **not** start with `test-` (those are reserved for synthetic data), and that is **listed in `CATALOGUE_REVIEWERS`**. It is checked for every food-review decision (`Decision.decided_by`: allergens, dietary, nutrition, servings, reviewed, approved), every recipe / template decision (reviewed, approved, serving), and every category review (`CategoryAssignment.reviewed_by`, checked when publishing). |
| Recommended identifier | **The doctor's Firebase uid.** It is the same identity the System Backend already uses for doctor actions, it is stable, and it is not a personal name or email. A team-chosen label (e.g. `gmp-doctor`) would also pass validation, but it would not be traceable to the signed-in account. |
| Where it must be configured | **`GMP_ML_candidate/dms_ml/meal_plan/catalogue_review.py`**, `CATALOGUE_REVIEWERS: dict[str, str] = {}`, as one entry `{"<doctor uid>": "<role / organisation, as recorded by the supervisor>"}`. This is a **code constant**; there is no environment or file-based setting. Changing it is a reviewed code change in the ML candidate. |
| Does the doctor already have the required permission? | **No.** `CATALOGUE_REVIEWERS` is empty, so every production food or template decision is refused ("reviewer … is not registered"). The doctor's dashboard role does **not** grant this; the food and template workflow has its own registry. |
| Additional configuration | (1) Policy approval (`GenerationPolicy.approval.approved_by`) uses the same identifier but has **no registry**: a policy is accepted only when its version and hash are registered in `PRODUCTION_POLICIES` (a separate production step). (2) **Nutrition-target approval is separate governance** in the System Backend: `GMP_NUTRITION_TARGET_APPROVER_UIDS` (default `[]`) and `GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL` (default `false`). They are not touched here; see the Phase 2 report. (3) There is **no review screen** for foods and templates: decisions are recorded through the library lifecycle (`catalogue_review.transition` and the definition fields). |

### What is missing

1. **The doctor's Firebase uid**, provided by someone with legitimate access to the production Firebase project (e.g. the project owner, from Authentication → Users, or from the doctor's `users/{uid}` document). Send it through a private channel; don't put it in reports or chat.
2. **A one-line description** of the reviewer (role, as recorded by the supervisor) for the registry entry.
3. **Authorization** to make the one-entry code change in the ML candidate, and to keep the identifier out of public documents. (It is an account identifier, not a credential, but it is still private account information.)

Nothing was configured or enabled.

---

## Part 2 — Nutrition decision sheet (for the doctor)

Nothing below selects a clinical value. "Doctor" = a clinical decision; "Technical" = a configuration or code change that follows a decision.

### D1 — Energy: which USDA value is used

| | |
|---|---|
| Current code | `catalogue_source_usda.ENGINE_SOURCES`: energy = USDA nutrient **208** (Energy, kcal); if USDA publishes no 208, **958** (Atwater specific factors), then **957** (Atwater general factors). The nutrient used is recorded per food (`engine_sources`), and an alternative is a *medium* flag that must be accepted per food. Foundation Foods: 208 for 95 foods, 958 for 200, 957 for 80, none for 49. All of them are USDA "Calculated" (NC). |
| Decision required | Accept this order? |
| Options supported | (a) keep 208 → 958 → 957 with per-food acceptance (current); (b) **208 only**: foods without 208 become unusable for energy; (c) a different order (e.g. 958 before 208). |
| Consequences | (a) about 375 foods usable, each alternative reviewed; (b) only 95 foods usable, so most templates fail; (c) changes the values of 95 foods relative to the standard 208. |
| Type | **Doctor**; then technical (changing `ENGINE_SOURCES` is a small code change plus tests) |

### D2 — Energy targets

| | |
|---|---|
| Current code | The engine **never calculates** an energy target. Energy ranges come only from the doctor's nutrition target set (daily and per slot, min and/or max; `TargetSet`). The check is exact against those bounds, with no tolerance added (`arithmetic.check_against`). No formula (e.g. from weight or age) is approved or used. |
| Decision required | Per patient: the energy ranges (already part of the existing target workflow). Globally: is a calculation method wanted at all (none exists)? |
| Options supported | (a) doctor-entered ranges (current); (b) an approved calculation method: **not implemented** (would be new work plus a clinical approval). |
| Type | **Doctor** (per patient, via the Phase 2 target screens) |

### D3 — Carbohydrate: which USDA value is used

| | |
|---|---|
| Current code | Carbohydrate = **205** (by difference; includes fibre, USDA "Calculated"); if absent, **205.2** (by summation, flagged). No net-carbohydrate calculation. **Negative published values** (10 raw meats and fish) are never used: the engine sees "not reported", plus a *medium* flag. |
| Decision required | (1) Is **total carbohydrate by difference** the basis for carbohydrate targets? (2) May by-summation values be accepted? (3) How should foods with a negative published carbohydrate be handled? |
| Options supported | (1) total carbohydrate (current); net carbohydrate (total − fibre) is **not implemented** and would also fail for foods with missing fibre. (2) accept per food (current) or refuse 205.2 (technical change). (3) keep unusable (current); or the reviewer rejects the food. Setting the value to 0 is **not** supported (it would invent a value). |
| Consequences | Negative-carbohydrate foods can't be used while carbohydrate is targeted, because every targeted nutrient must be reported. |
| Type | **Doctor** (1–3); technical only if (2) changes |

### D4 — Carbohydrate targets

| | |
|---|---|
| Current code | As for energy: ranges only from the doctor's target set, exact check. Required for every plan (energy and carbohydrate are `REQUIRED_NUTRIENTS`: a food must report both). |
| Decision required | Per patient ranges (existing workflow). Confirm that energy **and** carbohydrate are always required for a food to be usable. |
| Type | **Doctor** |

### D5 — Dry versus raw weights

| | |
|---|---|
| Current code | No cooking-yield or retention factor exists (`catalogue_recipes`: "none is approved"). An amount is always in the food record's own basis. Foundation Foods publishes rice, pasta, lentils and oats **only dry**, and fish, potatoes and many meats **raw**, so the drafts give **dry** or **raw** weights, with the preparation stated (e.g. "boiled in water, no added fat"). |
| Decision required | Accept dry / raw weights in templates and in the patient's plan? |
| Options supported | (a) dry / raw weights (current; exact for the published records); (b) cooked weights via **approved yield factors**: not implemented (new data, a source decision and code); (c) use a cooked record where USDA has one (e.g. cooked chicken breast), choosing per template. |
| Consequences | (a) the patient sees "60 g dry spaghetti", so the display must say "dry" (currently stated in the template); (b) adds an unverified conversion; (c) limited availability. |
| Type | **Doctor**; (b) would also need technical work and a data-source decision |

### D6 — Fibre target

| | |
|---|---|
| Current code | A nutrient without a range is "not targeted". If a fibre range is set (daily or per slot), every food in that slot must **report** fibre (`restrictions.py` rule 3); a missing value is never assumed to be 0. Foundation Foods publishes fibre for **234 / 424** foods; most meats, fish, eggs and many dairy foods have none. |
| Decision required | Should fibre have a target (daily and/or per slot)? |
| Options supported | (a) no fibre target (fibre still shown when published); (b) fibre target: foods without a published fibre value are excluded from the targeted slots; (c) a reviewer-accepted "fibre = 0" per food is **not supported** (it would be an invented value) and would need a separate clinical and data decision. |
| Consequences | (b) removes many protein foods from targeted slots, and generation may refuse ("no candidate"). |
| Type | **Doctor**; set in each patient's target set (existing workflow) |

### D7 — Estimated, calculated and unstated values

| | |
|---|---|
| Current code | Per value: **measured / calculated / estimated / not stated** (from USDA's own 64 derivation codes). Calculated values (standard USDA methods: Atwater energy, nitrogen × factor for protein, carbohydrate by difference) are shown as *info* flags. Estimated or unstated values of engine nutrients, alternative energy / carbohydrate nutrients, and negative published values are *medium* flags that **must be accepted per food** in the nutrition review before the food can be approved (`food_review_problems`). |
| Decision required | (1) Are **calculated** values acceptable for clinical targets? Nearly all USDA energy, protein and carbohydrate values are calculated. (2) Should estimated values be accepted case by case (current) or refused entirely? |
| Options supported | (1) accept (current; otherwise almost no food is usable); require per-food acceptance of calculated values too (technical: raise their flag to *medium*). (2) case by case (current); refuse all estimated values (technical: make them unusable). |
| Type | **Doctor**; then a technical flag-severity change if wanted |

### D8 — Other nutrition rules that need the doctor's approval

| # | Rule | Current state | Type |
|---|---|---|---|
| D8.1 | **Generation policy** (`GenerationPolicy`): portion scale range and step, amount rounding step, adjustment range, variety window and repeat limit, use of photo-estimated portions in preserved meals, eligible diabetes types, required patient fields (age / sex / height / weight), condition rules, medication rule ("block when active" or "approved, no rule needed"), restriction requirement, ambiguous-basis rule, disclaimers | Only synthetic test policies exist; `PRODUCTION_POLICIES` empty, so production is refused | **Doctor** (values); technical (pinning and registration) |
| D8.2 | **Serving definitions** per food (grams) and per template (portion) | None reviewed; the drafts carry *proposed* amounts | **Doctor** |
| D8.3 | **Allergen review scale** (R1): only "does not contain" clears; "may contain" blocks | Implemented | **Doctor** confirms the scale; then 14 values per food |
| D8.4 | **Dietary attributes** (vegetarian, vegan, gluten-free, lactose-free) per food | Unreviewed; unknown excludes | **Doctor** |
| D8.5 | **Targeted nutrients**: only energy, carbohydrate, protein, fat and fibre can be targeted; sodium and sugars are kept but cannot be targeted | Implemented | **Doctor** (are others needed?); technical if yes (code) |
| D8.6 | **Meal categories** per template (keep / remove, with reasons) | 19 drafts with proposed categories | **Doctor** |
| D8.7 | **Snack mapping** (1 morning, 2 afternoon, 3/4 evening) | Decided in the Phase 3 authorization; implemented as configuration | Decided |
| D8.8 | **Ingredient substitutions** (replacing a food in a preserved meal) | None defined | **Doctor** (if wanted) |
| D8.9 | **Regional / Arabic foods** | Not available (Bahrain excluded; no USDA substitution) | Ministry permission, then doctor |

---

## Part 3 — Optional breakfast / lunch / dinner end to end (assessment only; not implemented)

### What already works

The ML engine and GMP Backend candidates accept any approved structure: breakfast, lunch and dinner are each optional (at most once), with 0–4 snacks and at least 1 slot. They plan exactly the slots in the target set and keep each slot's category. The **System Backend** is the remaining blocker.

### Exact files and components that would change (DMS candidate)

| Component | File | Change |
|---|---|---|
| Target input schema | `backend/app/schemas/patient_info.py`, `NutritionTargetsIn._v` (uses `MAIN_SLOTS`) | Replace "per_slot needs breakfast, lunch and dinner" with "at least one slot". Keep: each listed slot non-empty, units, min ≤ max, and the daily ↔ slot arithmetic consistency checks (they work for any slot set). Update the docstring. |
| Target lifecycle and bundle mapping | `backend/app/services/patient_info.py` (`target_set_contract`, `targets_field`) | No logic change expected (they copy the slots); verify by test |
| GMP bundle schema | `backend/app/schemas/gmp_patient_data.py` | No change (no slot restriction there) |
| Doctor dashboard target form | `doctor_dashboard/js/ui/clinical-review-ui.js` (`targetFormHtml`), `js/i18n/en.js` and `ar.js` (`cr.form_hint`, slot labels) | Remove the "(required)" marks on breakfast, lunch and dinner and update the hint. **Optional:** label snack rows with their categories ("Morning snack", …) per the approved mapping. |
| Patient app | `patient_interface/lib/gmp_meal_plan_screen.dart` | No change needed (labels come from the meal type, so any slot set renders). **Optional:** show the category name from the new `category` field (new l10n keys, EN and AR). |
| GMP↔DMS harness | `GMP_Backend_candidate/backend/tests/test_gmp_dms_integration.py`, `integration/dms_test_server.py` | Add a scenario: a target set with, for example, only lunch and two snacks; the bundle crosses; GMP builds the matching slots |

### API and data-contract implications

- **The request shape doesn't change.** `POST /patients/{id}/nutrition-targets` accepts a strictly **larger** set of inputs; responses are unchanged.
- **The bundle contract doesn't change** (`nutrition_targets.target_set.per_slot` may now have fewer keys).
- **Plan contract:** a plan may have fewer than 3 slots, and plan slots carry an optional `category` (already in the GMP candidate).

### Backward compatibility

- Stored target sets all contain breakfast, lunch and dinner, so they remain valid; no migration is needed.
- **Deployment order matters:** the GMP Backend and ML engine with Phase 3 must go live **before** the System Backend accepts structures without main meals. Older GMP code requires breakfast, lunch and dinner exactly once and would refuse such a bundle with a technical error (no unsafe outcome, but a failed request).
- Older dashboard copies would still show "(required)" (cosmetic).
- The patient app tolerates the extra `category` field (unknown fields are ignored) and fewer slots (verified by reading the parsing code; to be confirmed by a test).

### Tests required

1. System Backend `tests/test_patient_info.py`:
   - targets with only lunch, or only snacks, are accepted;
   - an empty `per_slot` is refused;
   - an empty slot is refused;
   - the arithmetic consistency checks hold with fewer slots;
   - the bundle carries the reduced slot set.
2. Golden bundle fixture unchanged.
3. Dashboard unit tests: no "required" mark on main meals; Arabic strings present; the integration test creates a lunch-only target set against the real backend app.
4. GMP↔DMS harness scenario (above).
5. Optional Flutter widget test: a plan without breakfast renders; category labels if added.
6. Full regressions: System Backend, dashboard, Flutter, GMP Backend, ML.

### Estimated implementation time

| Part | Estimate |
|---|---|
| System Backend schema, docstring and tests | 1–2 h |
| Dashboard form, hint and labels (EN / AR) plus tests | 1.5–2.5 h |
| GMP↔DMS harness scenario | 1 h |
| Optional Flutter category labels plus tests | 1.5–2 h |
| Regression runs (the ML suite alone takes about 20–80 min) and report | 1.5–2 h |
| **Total** | **about 5–7 h without the optional Flutter labels, 7–9 h with them** |

---

## Part 4 — Remaining approval dependencies (summary)

| # | Dependency | Who | Blocks |
|---|---|---|---|
| A1 | The doctor's Firebase uid, delivered privately, plus authorization of the one-entry `CATALOGUE_REVIEWERS` change | Project owner / team | Every production food and template decision |
| A2 | Decisions D1, D3, D5, D6 and D7 (energy and carbohydrate source rules, carbohydrate basis, dry / raw weights, fibre target, calculated / estimated values) | Doctor | Approving foods and templates consistently |
| A3 | The doctor's review of the **39 foods** (allergens, diet, servings, nutrition and flags) and **19 draft templates** (amounts, serving, categories) | Doctor | A production catalogue and registry |
| A4 | Generation policy values (D8.1) | Doctor | Production policy |
| A5 | Production registration and pinning (catalogue, registry, policy), then the GMP Backend environment pins | Team, after A1–A4 | Real-patient generation (separate production step) |
| A6 | Authorization for the System Backend optional-slot change (Part 3) | You | End-to-end structures without breakfast, lunch or dinner |
| A7 | Optional: a doctor-facing review screen for foods and templates | You | Easier review (currently through the library) |
| A8 | Nutrition-target approver settings (`GMP_NUTRITION_TARGET_APPROVER_UIDS`, self-approval) | You / team (governance) | Approving each patient's targets |
| A9 | Bahrain written permission | Ministry | Regional foods |

**Nothing was changed, approved or configured.** Waiting for your review.
