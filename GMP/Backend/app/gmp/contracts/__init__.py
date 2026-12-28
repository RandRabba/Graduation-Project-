"""Generate My Plan - data contracts (Phase 1), backend copy.

Copied from the ML workspace package `dms_ml/plan` at commit c032642 (Phase 2 Stage 1).
The ML copy is the frozen reference for the SCHEMAS: tests/test_gmp_schema_drift.py fails if these models no
longer produce the reference schemas in tests/gmp_schemas/.

DIVERGENCE (GMP Safety Hardening Phase 1): this backend copy has stricter VALIDATION than the ML copy - outcome
evaluation integrity, glucose reading validation, doctor authorization, trusted safety rules and the medication
text screen (text_safety.py). The JSON schemas are unchanged. The ML copy was not modified in that phase; porting
the same checks to it needs its own decision.

    common.py         shared enums, durations (7 / 28 / 84 days), review dates
    meal_contract.py  (E) Meal Analysis records and API bodies
    snapshot.py       (A) PatientSnapshot - the plan engine's only input
    plan.py           (B) Plan - targets, tasks, progress, reviews, adherence vs outcome evaluation
    cycle.py          (C) PlanCycleState + business rules (max two consecutive unsuccessful plans, escalation)
    safety_config.py  (D) clinical safety configuration structure; values in config/clinical_safety_config.json
    examples.py       synthetic examples (also used by the tests)

No recommendation engine, plan generation, Groq narration or notification delivery lives here yet.
Nothing in the app imports this package yet (no routers, no storage).
"""
from .common import SCHEMA_VERSION, PlanDuration  # noqa: F401
