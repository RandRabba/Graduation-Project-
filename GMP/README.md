# GMP: Generate My Plan

GMP generates a personalised meal plan for a person with diabetes for **7, 14, 30 or 90 days**:
breakfast, lunch, dinner and snacks for every day of the plan.

- Every plan is validated independently before the patient sees it. Nutrition targets are checked, allergens are excluded, and a missing value is never treated as zero.
- The patient can replace a meal; the whole new plan is checked and validated again.
- **There is no doctor approval of plans or replacements.** A doctor is involved in one case only: the medical safety stop described below.

GMP is part of the DMS (Diabetes Management System) graduation project. It is a **separate backend** that talks to the DMS System Backend only through authenticated APIs.

## Folder structure

| Folder | Contents |
|---|---|
| [`Backend/`](Backend/) | GMP Backend (FastAPI): plan requests, storage and history, meal replacement, the glucose safety hold, doctor hold endpoints, rate limiting, preflight checks. Tests included. |
| [`ML/`](ML/) | `dms_ml.meal_plan`: the generator, validator, nutrition targets, allergen and restriction rules, replacement engine, release builder; food data (USDA) and meal templates; tests. |
| [`Patient_App/`](Patient_App/) | The GMP screens and client of the Flutter patient app (`patient_interface/`), plus a patch with the app's integration hooks. |
| [`Doctor_Hold_Dashboard/`](Doctor_Hold_Dashboard/) | The doctor's **Critical Glucose Hold** page for the DMS doctor dashboard (`doctor_dashboard/`): view, history, evaluation and clearance only. |
| [`Documentation/`](Documentation/) | The current scope and decisions, the requirement completion matrix, the implementation report, the blockers and the test results. |
| [`Audits_And_Reports/`](Audits_And_Reports/) | Earlier audits, phase reports and review packages (project history). |

## Architecture

```
Patient app (Flutter) ──Firebase ID token──▶ GMP Backend ──in-process──▶ dms_ml.meal_plan
Doctor dashboard ───────Firebase ID token──▶ GMP Backend   (hold view / clear only)
GMP Backend ◀──service assertion──▶ DMS System Backend      (patient-data bundle, doctor link check,
                                                             glucose classification events)
```

- The two backends are separate.
- There is no shared database and no direct database access between them.

## Confirmed scope decisions

| Decision | What it means |
|---|---|
| **D2 = (a)** | A critical glucose event triggers **exactly one** plan regeneration. If readings stay critical, new plan generation is suspended (a Critical Glucose Hold) until the patient's linked doctor evaluates the patient and clears the hold with a written decision reference. This is a medical safety stop, not an approval workflow. |
| **D1 = (b)** | The doctor dashboard includes **only** the hold view / history / clearance. There are no target, allergy, restriction, plan or replacement approval screens. |
| **Replacements** | Meal replacements are blocked **only while a Critical Glucose Hold is active**. An open glucose episode alone does not block them. |

Open decisions (D3–D12) and every remaining blocker are listed in [`Documentation/GMP_REMAINING_BLOCKERS.md`](Documentation/GMP_REMAINING_BLOCKERS.md).

## Status

**Measured on a fixed 38-requirement rubric** ([`Documentation/GMP_REQUIREMENT_COMPLETION_MATRIX.xlsx`](Documentation/GMP_REQUIREMENT_COMPLETION_MATRIX.xlsx)):

| Measure | Value |
|---|---|
| Overall verified completion | 60.9% |
| Engineering implementation | 74.8% |
| Requirements with passing tests | 59.4% |
| Backend integration readiness | 68.8% |

**Not production-ready:** GMP is not deployed, and real patients cannot yet receive plans (see the blockers document).

## Data and licences

- **Food composition data:** USDA FoodData Central (public domain).
- **The Bahrain Food Composition Table is not included.** It is not distributed without written permission. The reader code exists, but the data is excluded.
- **All patients, readings and plans in the tests are synthetic.** No real patient data is included.

## Running the tests

| Component | Command |
|---|---|
| ML | `cd GMP/ML && pip install pydantic pytest && python -m pytest tests` |
| Backend | `cd GMP/Backend && pip install -r requirements.txt && PYTHONPATH=../ML python -m pytest tests` |

The patient-app and dashboard files are meant to be placed into `patient_interface/` and `doctor_dashboard/`; see their READMEs.
