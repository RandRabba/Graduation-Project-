# GMP — Feature Audit and Feature-Based Assessment

Date: 2026-12-28. Audit only: no code was changed for this document.

**Scope** (the project owner's definition):
- GMP generates meals for one patient for 7, 14, 30 or 90 days, from the patient's personal data (age, sex, height, weight, BMI, …).
- Targets follow from those data and the protocol.
- Foods the patient is allergic to are never suggested.
- The patient can replace a meal.
- **No doctor or project-lead approval is a prerequisite for generation.**

The previous approval-based score (47.4%) is no longer used.

## 1. Completed functionality (implemented and tested)

| Area | What works | Evidence |
|---|---|---|
| Plan generation engine | Plans of 7 / 14 / 30 / 90 days; meals from templates; portions scaled per patient within portion limits; variety window; every day checked against the targets; an independent validator (23 checks) on every plan | ML suite 2,901 passed; generation matrix 2026-12-28: 3 synthetic patients × 4 lengths, all validated, every day within the patient's targets |
| Invalid durations | Anything except 7 / 14 / 30 / 90 refused (422) | tests; matrix (5, 365 → 422) |
| Patient data intake | The GMP Backend receives date of birth, sex, diabetes type, height, weight, allergies, conditions, medications, dietary restrictions, glucose readings and confirmed meals from the System Backend patient-data API (no invented defaults) | Phase 10B; backend suite 1,830 passed |
| Known allergens | A food that is known to contain one of the patient's allergens is always excluded (`contains_patient_allergen`), also on replacement | restrictions.py; tests; E2E |
| Meal replacement | The patient picks a meal; the server recomputes nutrition from the catalogue; checks allergies, restrictions, targets and the whole plan; exactly one meal changes; a new version is created and the old one kept; concurrent confirms give one winner; expired / old assessments refused | E2E 2026-12-27; load S3; backend tests |
| Plan versions and history | Never two active plans; history kept; other patients see nothing | security contract tests |
| Missing nutrient values | Never zero; shown as unknown ranges | nutrient-honesty tests |
| Patient app screens | Plan request, plan view, history, replacement (canonical app) | Flutter 588 passed; Android emulator run 2026-12-26 |
| Reliability and security | Firebase sign-in; patient isolation; rate limits; backups; preflight; logs without patient ids | backend 1,830 / 1,941 (emulator) passed |

## 2. Incomplete functionality

| # | Area | Current state | Gap |
|---|---|---|---|
| I-1 | **Targets from personal data** | `targets.py`: Path A = targets entered per patient and **approved** in the System Backend; Path B = interface for a calculation method, **registry empty**. GMP computes **no** BMI, energy need or carbohydrate target. | The whole calculation (section 4) |
| I-2 | **Real (production) generation** | Refused unless the catalogue, template registry and policy are "approved" and registered (`generator.py` lines 69–75: `policy_not_approved`, `catalogue_not_approved`, `templates_not_approved`), and the targets are "approved" (`targets.py`) | These are approval gates the project owner does not want (section 3) |
| I-3 | **Allergic patients get no plan** | `restrictions.py`: if the patient has **any** allergy, **every** food with `allergen_data = "unreviewed"` is excluded. All real foods are "unreviewed", so no plan. | Per-allergen handling (section 5) |
| I-4 | **Patients with a dietary restriction get no plan** | Same pattern: a food must be marked `compatible` for the restriction, and no real food carries that mark | Restriction data per food |
| I-5 | **Generation-rule values are empty** | The policy has 22 settings (portion limits, variety window, which patients may get a plan, …); 20 are empty in the real policy file. The demo uses synthetic values. | The values must be set (they are product parameters, not approvals) |
| I-6 | Patient app: wait message after "too many requests" | Patch ready and tested (588 passed), not applied | Apply |
| I-7 | Glucose: critical reading → one regeneration → pause | Implemented and tested in GMP. But the System Backend sends every reading as "unclassified", so in practice the rule never triggers. | A classifier (only if glucose stays in scope) |

## 3. Approval gates that block generation (to be replaced, as requested)

| Gate (code) | Replace with (proposal) |
|---|---|
| `policy_not_approved`: `policy.approval.status == approved` + `PRODUCTION_POLICIES` registry | A **released** policy version: the values are set by the project, the file is pinned by path + SHA-256 (already supported), with no approver field |
| `catalogue_not_approved`: `PRODUCTION_CATALOGUES` registry + per-food review status | A released catalogue version built from the source data with the validator (0 problems today) |
| `templates_not_approved`: `PRODUCTION_TEMPLATE_REGISTRIES` | A released template registry version |
| Targets must be `approved` (GMP) and approved by a registered approver (System Backend) | Targets **calculated by GMP** from the patient's data (section 4), versioned with the method id; or entered targets without an approval step |

Kept, because they are safety and integrity checks, not approvals:
- version pinning by SHA-256;
- the validator;
- patient isolation;
- the "never invent a value" rules.

The governance documents and the reviewer registry stay in the repository, but are no longer prerequisites.

## 4. Targets: what exists, what is missing, what must be specified

**What exists:**
- the interface for a target method (`compute_targets`);
- the target format: daily and per-meal ranges for energy, carbohydrate, protein, fat and fibre;
- the patient fields: date of birth (age), sex, height (cm), weight (kg).

**What your requirements say:** estimate daily calorie needs with a validated method, considering sex, age, height, weight, BMI and medical context, and distribute them across breakfast, lunch, dinner and snacks. They also say, more than once: do not invent the equation, the distribution or thresholds.

**No equation, activity factor, carbohydrate share or meal distribution was ever specified, in any message or document I can find.**

What the calculation needs (each item is a choice someone must make; none is chosen here):

| Step | Needed | Available today |
|---|---|---|
| 1. BMI = weight / height² | formula is standard | height, weight: **yes**. Computing BMI is pure arithmetic and needs no decision. |
| 2. Resting energy (BMR) | **which equation** (e.g. a published equation using sex, age, height, weight) | sex, age, height, weight: yes |
| 3. Daily energy need | **activity factor** | **activity level is not collected anywhere** (a new patient field, or one fixed factor) |
| 4. Weight goal adjustment | **whether / how BMI changes the energy target** (e.g. a deficit above a BMI limit) | — |
| 5. Carbohydrate target | **carbohydrate share of energy, or grams per day / per meal** | — |
| 6. Per-meal split | **percentages for breakfast / lunch / dinner / snacks** | — |
| 7. Range width | **± tolerance** around each target (the engine works with ranges) | — |
| 8. Medical context | **whether any condition or medication changes the targets** | conditions, medications: yes |

To finish I-1, I need your **protocol for steps 2–8**: a document, a table, or your choice among standard published references. Steps 1 and 9 (versioning the result with the method id) are engineering.

## 5. Allergies: proposed safe solution (no approval workflow)

**Your rules:**
- a food known to contain the allergen is excluded;
- missing information is never treated as allergen-free.

**The problem:** today the check is per food, not per allergen. One unknown group makes a food unusable for every allergic patient.

**Proposal:**

1. **Per-allergen status for every food:** present / may contain / absent / unknown, for each of the 14 allergen groups. This already exists in the candidate catalogue data; the engine only needs to read it instead of the single reviewed / unreviewed flag.
2. **Rule for a patient with allergy X:**
   - X present or may contain → **excluded**;
   - X unknown → **excluded** (missing is not allergen-free);
   - X absent → **allowed**.
3. **Where "absent" comes from** (your choice, below):
   - (a) **Single-food identity:** a single unprocessed food (e.g. "Bananas, raw") cannot contain peanut as an ingredient. This covers 24 of the 39 foods. Not covered: cross-contact during handling, which USDA does not document.
   - (b) **Real product labels** for processed foods (15 foods). Until then they stay "unknown", so they are excluded for allergic patients only.
   - (c) Nothing else.
4. **Effect:** a peanut-allergic patient gets plans built from foods that are absent for peanut, and only those.

**Your decision:** may (a) be used as the rule, ingredient-level, with cross-contact not covered?
- ☐ Yes
- ☐ Yes, only for fresh produce (16 foods)
- ☐ No: only labels

Dietary restrictions (I-4) would follow the same pattern: compatible / incompatible / unknown per food, with unknown excluded only for patients who have that restriction. It also needs the per-food data (no source publishes it).

## 6. Bugs

None open.

Fixed earlier in these campaigns:
- blank hold reference gave a 500;
- forged allergen-method approval;
- unregistered decision recorder;
- the CORS `Retry-After` header.

The items in sections 2–5 are requirement mismatches, not code defects.

## 7. Feature-based assessment (new method)

Each feature of the intended functionality has equal weight. Scoring: done and verified = 100%; works but not in its final usable form = partial (explained); not built = 0.

| # | Feature | % | Why |
|---|---|---|---|
| 1 | Generate plans for 7 / 14 / 30 / 90 days | 80 | Engine complete and verified; real use blocked by the approval gates (I-2) and empty rule values (I-5) |
| 2 | Use the patient's personal data | 80 | Received and checked; integration into the System Backend main line pending (PL-02); BMI not yet computed |
| 3 | Targets from personal data / protocol | 0 | Not built; method not specified (section 4) |
| 4 | Allergies: never suggest an allergen | 50 | Known allergens always excluded; but any allergy currently blocks all real foods (I-3) |
| 5 | Dietary restrictions | 50 | Same pattern (I-4) |
| 6 | Patient replaces a meal | 95 | Complete and verified; app wait-message patch not applied |
| 7 | Food and meal data | 70 | 39 foods and 19 meals, validated; 29 draft meal amounts; release gating (I-2) |
| 8 | Plan versions, history, app screens | 95 | Complete; patch pending |
| 9 | Reliability, security, operations | 95 | Complete locally; no hosting chosen |
| 10 | Glucose rule (if still in scope) | 50 | Implemented; never triggered because readings arrive unclassified (I-7) |
| | **Overall (average)** | **66.5%** | Without feature 10: 68.3% |

## 8. What finishing means

| Step | Owner | Raises |
|---|---|---|
| Remove the approval gates (section 3); release versions instead | Engineering (on your instruction) | features 1, 7 |
| Set the 20 rule values (portion limits, variety, …) | You (product parameters) | feature 1 |
| Target calculation from your protocol (section 4) | You: protocol. Engineering: build and test. | feature 3 |
| Per-allergen exclusion (section 5) | You: answer 5.3. Engineering: build and test. | feature 4 |
| Restriction data per food | You / data | feature 5 |
| Apply the app patch | Engineering (on your instruction) | features 6, 8 |
