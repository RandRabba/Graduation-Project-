"""GMP meal plans (Generate My Plan): request handling, patient-data retrieval, snapshots, generation through the
in-process ML library (dms_ml.meal_plan), independent validation, storage, lifecycle and the glucose-triggered
regeneration / temporary hold.

    library.py       lazy import of dms_ml.meal_plan (the app still starts without it; the routes answer 503)
    identity.py      Firebase ID-token verification (one patient identity = the Firebase uid)
    service_auth.py  short-lived service assertions between the GMP Backend and the System Backend
    data_source.py   System Backend patient-data API client (+ doctor-link check) and its errors
    state.py         MealPlanPatientState: active plan, plan versions, critical episodes, generation holds
    lifecycle.py     pure state transitions (one regeneration per critical episode, hold, clearance, replacement)
    plan_store.py    append-only state revisions (atomic commit point), plan header + one document per day
    orchestrator.py  request -> data -> snapshot -> generate -> re-validate -> store -> commit (visible)

The task / phase plan lifecycle in app.gmp.contracts (Plan, PlanCycleState) is NOT used for meal plans and is left
unchanged.
"""
