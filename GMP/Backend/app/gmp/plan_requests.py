"""GMP M2.1 - plan-request outcomes for the API (limitation #2; findings F1 / F2 of the M2.0 audit).

plan_eligibility(state)                       pure: can this patient start a plan now, and what is the next step?
patient_plan_eligibility(store, patient, now) read-only wrapper: the patient's latest stored cycle state, or - when the
                                              patient has none yet - a fresh state built IN MEMORY (never stored)
start_outcome_response(result)                the fixed HTTP mapping of storage.StartResult, for the start route that
                                              arrives together with a plan builder (not in M2)

Status and next step (F2). The status of a request is the contract's own RequestOutcome (2.0.0, unchanged). The next
step is EligibilityNextStep, an API value defined HERE and deliberately not the contract's NextStep: NextStep only
describes what becomes AVAILABLE after an evaluation (e.g. DATA_COLLECTION_PLAN_AVAILABLE), so it cannot express a
refusal without contradicting it. Each outcome has exactly one next step (_NEXT_STEP, total and tested), and the next
step never comes from CycleState.status - so a fail-closed legacy cycle (plans_in_cycle 2, nothing active, no open
escalation, status still 'ready_for_initial_plan') answers plan_limit_reached + doctor_review_required, never
'a new plan is available'.

Limitation #3: the information-sufficiency confirmation is never given here (always False), so P2 after insufficient
data stays MISSING_INFORMATION_REQUIRED. Nothing in this module writes to any store.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, model_validator

from ..store import Store
from .contracts.cycle import MAX_PLANS_PER_CYCLE, PlanCycleState, RequestOutcome, check_plan_request, new_cycle_state
from .contracts.plan import PlanKind
from .storage import StartOutcome, StartResult, load_cycle_state


class EligibilityNextStep(str, Enum):
    """API value (not a GMP contract value): what the patient can do next."""
    START_INITIAL_PLAN = "start_initial_plan"              # allowed: P1 of the cycle
    START_ADAPTED_PLAN = "start_adapted_plan"              # allowed: the one adapted P2
    CONTINUE_ACTIVE_PLAN = "continue_active_plan"          # a plan is already active
    AWAIT_MEDICAL_FOLLOW_UP = "await_medical_follow_up"    # an open escalation: the doctor records follow-up (T9)
    DOCTOR_REVIEW_REQUIRED = "doctor_review_required"      # both plans used and no escalation to follow up
    PROVIDE_MORE_INFORMATION = "provide_more_information"  # P2 after insufficient data: more information needed


# Refusals: one next step per outcome. DUPLICATE_REQUEST cannot occur (eligibility always asks with an unused id).
_NEXT_STEP = {
    RequestOutcome.ACTIVE_PLAN_EXISTS: EligibilityNextStep.CONTINUE_ACTIVE_PLAN,
    RequestOutcome.MEDICAL_FOLLOW_UP_REQUIRED: EligibilityNextStep.AWAIT_MEDICAL_FOLLOW_UP,
    RequestOutcome.PLAN_LIMIT_REACHED: EligibilityNextStep.DOCTOR_REVIEW_REQUIRED,
    RequestOutcome.MISSING_INFORMATION_REQUIRED: EligibilityNextStep.PROVIDE_MORE_INFORMATION,
}
_ALLOWED_NEXT_STEP = {PlanKind.INITIAL: EligibilityNextStep.START_INITIAL_PLAN,
                      PlanKind.ADAPTED_SECOND: EligibilityNextStep.START_ADAPTED_PLAN}


def next_step_for(outcome: RequestOutcome, plan_kind: PlanKind | None) -> EligibilityNextStep:
    """The one next step of an outcome. Raises ValueError for anything without a defined step (fail closed)."""
    if outcome == RequestOutcome.ALLOWED:
        if plan_kind not in _ALLOWED_NEXT_STEP:
            raise ValueError(f"an allowed request needs a plan kind, got {plan_kind!r}")
        return _ALLOWED_NEXT_STEP[plan_kind]
    if outcome not in _NEXT_STEP:
        raise ValueError(f"no next step is defined for outcome {outcome!r}")
    return _NEXT_STEP[outcome]


class PlanEligibility(BaseModel):
    """GET /gmp/me/plan-eligibility response."""
    model_config = ConfigDict(extra="forbid")
    outcome: RequestOutcome
    allowed: bool
    next_step: EligibilityNextStep
    plan_kind: PlanKind | None
    sequence_in_cycle: int | None
    plans_in_cycle: int
    max_plans_per_cycle: int
    message: str

    @model_validator(mode="after")
    def _consistent(self):
        if self.allowed != (self.outcome == RequestOutcome.ALLOWED):
            raise ValueError("allowed must be true exactly for the 'allowed' outcome")
        if self.next_step != next_step_for(self.outcome, self.plan_kind):
            raise ValueError("next_step does not match the outcome")
        if not self.allowed and (self.plan_kind is not None or self.sequence_in_cycle is not None):
            raise ValueError("a refused request has no plan kind or sequence")
        return self


def _unused_request_id(state: PlanCycleState) -> str:
    while True:
        candidate = f"eligibility-{uuid.uuid4().hex}"
        if candidate not in state.processed_request_ids:
            return candidate


def plan_eligibility(state: PlanCycleState) -> PlanEligibility:
    """Pure. The decision is check_plan_request's own (the same rule start_plan applies), asked with an unused request
    id and WITHOUT the information-sufficiency confirmation (limitation #3)."""
    decision = check_plan_request(state, _unused_request_id(state), adaptation_information_sufficient=False)
    if decision.outcome == RequestOutcome.DUPLICATE_REQUEST:          # impossible with an unused id
        raise ValueError("eligibility must never see a duplicate request")
    return PlanEligibility(outcome=decision.outcome, allowed=decision.allowed,
                           next_step=next_step_for(decision.outcome, decision.plan_kind),
                           plan_kind=decision.plan_kind, sequence_in_cycle=decision.sequence_in_cycle,
                           plans_in_cycle=state.plans_in_cycle, max_plans_per_cycle=MAX_PLANS_PER_CYCLE,
                           message=decision.message)


def patient_plan_eligibility(store: Store, patient_id: str, now: datetime) -> PlanEligibility:
    """Read-only. A patient without a stored cycle state is answered from a fresh state built in memory: no genesis
    revision is written (get_or_create_cycle_state is deliberately NOT used)."""
    state = load_cycle_state(store, patient_id)
    if state is None:
        state = new_cycle_state(patient_id, now)
    return plan_eligibility(state)


# ------------------------------------------------------------------------------------------ the future start route
_REFUSAL_MESSAGES = {
    StartOutcome.ACTIVE_PLAN_EXISTS: "You already have an active plan.",
    StartOutcome.MEDICAL_FOLLOW_UP_REQUIRED: "Medical follow-up is needed before a new plan can be generated.",
    StartOutcome.PLAN_LIMIT_REACHED: ("Both plans of this cycle have been used. Your doctor needs to review before a "
                                      "new plan can start."),
    StartOutcome.MISSING_INFORMATION_REQUIRED: "More information is needed before your adapted plan can be prepared.",
    StartOutcome.REQUEST_ID_ALREADY_USED: "This request id was already used. Send the request with a new request id.",
}
_PLAN_RESPONSES = {StartOutcome.STARTED: 201, StartOutcome.DUPLICATE_REQUEST: 200}


def start_outcome_response(result: StartResult) -> tuple[int, dict]:
    """(HTTP status, JSON body) for a start_plan result. Started -> 201 and duplicate -> 200 (idempotent), both with
    the plan; every refusal -> 409 {"code", "message"} (the code is the outcome value). Anything else -> ValueError."""
    outcome = result.outcome
    if outcome in _PLAN_RESPONSES:
        if result.plan is None:
            raise ValueError(f"a {outcome.value} result must carry its plan")
        return _PLAN_RESPONSES[outcome], {"outcome": outcome.value, "plan": result.plan.model_dump(mode="json")}
    if outcome in _REFUSAL_MESSAGES:
        return 409, {"code": outcome.value, "message": _REFUSAL_MESSAGES[outcome]}
    raise ValueError(f"no response is defined for start outcome {outcome!r}")
