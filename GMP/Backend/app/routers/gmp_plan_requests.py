"""GMP M2.1 - patient plan-request routes. A separate router from app/routers/gmp.py, whose single doctor T9 route
(Stage 5b) is unchanged; it reuses that router's error mapping (_GmpRoute: 401 / 403 pass through, store unavailable
-> 503, anything unexpected -> a generic 500 whose log never contains patient data or messages).

GET /gmp/me/plan-eligibility   patient only; the patient is the signed-in account (token -> stored user), never a
                               request value. Read-only: nothing is written, not even a first cycle state.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..config import now
from ..gmp.plan_requests import PlanEligibility, patient_plan_eligibility
from ..security import require_role
from ..store import Store, get_store
from .gmp import _GmpRoute

router = APIRouter(prefix="/gmp", tags=["gmp"], route_class=_GmpRoute)


@router.get("/me/plan-eligibility", response_model=PlanEligibility)
def plan_eligibility(user: dict = Depends(require_role("patient")), store: Store = Depends(get_store)):
    """Can the signed-in patient start a plan now? `outcome` is the GMP request outcome; `next_step` says what to do."""
    return patient_plan_eligibility(store, user["id"], now())
