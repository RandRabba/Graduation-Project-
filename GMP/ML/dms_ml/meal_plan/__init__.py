"""GMP (Generate My Plan) - personalised multi-day MEAL-PLAN generation library.

GMP generates meal plans (breakfast, lunch, dinner and configured snacks for every day of a 7 / 14 / 30 / 90-day
plan). It is not a task, habit or exercise planner. This package is imported in-process by the GMP Backend.

Modules (dependency order)
    contracts.py      the single authoritative MealPlan contract family (MealPlan, GenerationRequest,
                      GenerationRefusal, PatientDataBundle / Snapshot, TargetSet, FoodSnapshot, ...)
    arithmetic.py     generator-side nutrient arithmetic (Decimal, round half-even to 0.01)
    text_screen.py    medication / dosage / claim screen for plan text
    catalogue.py      pinned, read-only food catalogue (JSON) + frozen USDA subset loader; no pandas
    catalogue_build.py  OFFLINE: builds a catalogue from the frozen Bahrain database (uses dms_ml.food_data)
    policy.py         GenerationPolicy (portion / variety / preservation / eligibility rules) + registry
    templates.py      meal templates + approved substitutions + registry
    targets.py        TargetSet checks for a request (path A) + approved-method registry (path B, EMPTY)
    eligibility.py    patient-level refusals (allergy status, targets, conditions, medications, ...)
    restrictions.py   food-level hard filters (usability, completeness, allergens, dietary restrictions)
    portions.py       portion scaling and adjustment within policy limits
    preservation.py   keep / minimally modify the patient's confirmed meals
    builder.py        slot options, ranking, single-day backtracking search, multi-day generation
    glucose.py        glucose context interface; adjustment-rule registry (EMPTY)
    validator.py      INDEPENDENT validator (own arithmetic; never trusts generator totals)
    generator.py      generate_meal_plan(...) -> MealPlan | GenerationRefusal
    category_rules.py approved cross-category rules for patient replacements (production registry EMPTY)
    replacement.py    patient meal replacement: assess a chosen meal / suggest checked alternatives / build and
                      validate the new plan (one meal changed, everything else copied unchanged)
    allergen_evidence.py, allergen_label_import.py   source-attributed allergen evidence (fail closed) + label import
    catalogue_candidate.py, template_candidate.py    candidate review views / validation (never engine inputs)
    policy_proposal.py, review_decisions.py          P01-P22 proposal + recording of decisions with audit history

Production status: every production registry (policies, templates, target methods, glucose adjustment rules) is
EMPTY, no production food catalogue is pinned and no USDA subset exists. Production requests are therefore refused
with explicit reasons. Tests use clearly labelled synthetic_test data only; a working test plan is NOT a clinical
recommendation. This package never imports pandas (tests/test_meal_plan_architecture.py).
"""
