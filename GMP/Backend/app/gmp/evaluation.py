"""Server-side plan evaluation - H4 PLAN BINDING ONLY (GMP Safety Hardening, Phase 1.1 follow-up).

The place where VerifiedPlanEvaluation (contracts/trust.py) - the one input record_plan_evaluation accepts - will be
issued. Everything is read from the backend's own records; a caller supplies only identities (patient_id, plan_id)
and the clock:

    cycle state      storage.load_cycle_state      (the latest revision: which plan is active)
    plan             storage.get_plan              (the ORIGINAL committed plan; its inner plan_id must match the
                                                    record id) - never a caller-supplied or substitute plan

OUTCOME CALCULATION IS UNAVAILABLE (decision: option (a) of the H4 product review). There are no clinician-approved
outcome rules and no trusted server-side outcome calculation, so after every identity / timing check the flow
raises OutcomeCalculationUnavailable and records NOTHING: the plan stays active, and the cycle state (history,
evaluated plan ids, counter, focus, escalations, cycle id / number) and the stored plan are left exactly as they
were. In particular no 'insufficient_data' or 'not_evaluated' result is recorded as a stand-in: 'insufficient_data'
is reserved for genuine evaluations based on approved rules and actual evidence. Once such an evaluator exists it
issues the VerifiedPlanEvaluation here (_issue_plan_evaluation) instead of raising, and applies it with
record_plan_evaluation + storage.save_cycle_state.

Timing guard (not clinical): patients have no stored timezone, so a plan is evaluable only once its last calendar
day has ended in EVERY timezone (end_date + 1 day, 12:00 UTC = midnight at UTC-12). This can only delay an
evaluation, never bring it forward; with a stored patient timezone it can be tightened.

Nothing here writes to any store (tests/test_gmp_h4_bypasses.py checks it).
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from ..store import Store
from . import storage
from .contracts.cycle import EvaluationDecision, PlanCycleState
from .contracts.plan import Plan


class EvaluationError(ValueError):
    """The plan cannot be evaluated (no cycle state, not this patient's active plan, already closed, or not finished)."""


class OutcomeCalculationUnavailable(EvaluationError):
    """The plan could be evaluated, but no clinician-approved outcome rules / trusted outcome calculation exist yet.
    Nothing was recorded; the plan stays active and can be evaluated once an approved evaluator is available."""


def evaluable_from(plan: Plan) -> datetime:
    """Earliest instant at which the plan's last day has ended in every timezone (see the module docstring)."""
    return datetime.combine(plan.end_date + timedelta(days=1), time(12, 0), tzinfo=timezone.utc)


def evaluable_plan(store: Store, state: PlanCycleState, plan_id: str, now: datetime) -> Plan:
    """The ORIGINAL stored plan, if `plan_id` is the active plan of the patient of `state` and has ended."""
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise EvaluationError("now must be a timezone-aware datetime")
    if plan_id in state.evaluated_plan_ids:
        raise EvaluationError(f"plan {plan_id} is already closed; it cannot be evaluated again")
    if plan_id != state.active_plan_id:
        raise EvaluationError(f"plan {plan_id} is not the active plan of patient {state.patient_id}")
    plan = storage.get_plan(store, state.patient_id, plan_id)          # the original stored plan, id-checked
    if now < evaluable_from(plan):
        raise EvaluationError(f"plan {plan_id} ends on {plan.end_date}; it can be evaluated from "
                              f"{evaluable_from(plan).isoformat()}")
    return plan


def verified_evaluation(store: Store, state: PlanCycleState, plan_id: str, now: datetime):
    """Would return the VerifiedPlanEvaluation of the stored plan. Raises OutcomeCalculationUnavailable after the
    identity / timing checks, because no approved outcome calculation exists (nothing is issued)."""
    plan = evaluable_plan(store, state, plan_id, now)
    raise OutcomeCalculationUnavailable(
        f"plan {plan.plan_id} cannot be evaluated yet: no clinician-approved outcome rules or trusted server-side "
        f"outcome calculation are available. Nothing was recorded; the plan stays active.")


def evaluate_plan(store: Store, patient_id: str, plan_id: str,
                  now: datetime) -> tuple[PlanCycleState, EvaluationDecision]:
    """Evaluate the patient's plan from stored records. Currently ALWAYS refuses (OutcomeCalculationUnavailable, or
    EvaluationError when the plan is not evaluable at all) before any state change or storage write."""
    state = storage.load_cycle_state(store, patient_id)
    if state is None:
        raise EvaluationError(f"patient {patient_id} has no plan cycle")
    verified_evaluation(store, state, plan_id, now)                      # raises: nothing below may be recorded
    raise AssertionError("unreachable: outcome calculation is unavailable")
