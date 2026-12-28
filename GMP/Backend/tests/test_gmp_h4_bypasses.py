"""GMP H4 (plan evaluation integrity) - plan binding, and the "keep the plan active" decision (option (a)).

Regression tests for the three bypasses reproduced in the H4 investigation (strict-xfail there), on the real storage
path:
    1. a substitute plan with different success criteria decided the evaluation;
    2. a forged 'met' with no stored evidence counted as a success (and reset the unsuccessful-plan counter);
    3. a forged 'not met' with no stored evidence counted as a failure (two would escalate).

record_plan_evaluation accepts only a VerifiedPlanEvaluation; the server-side flow app.gmp.evaluation loads the
ORIGINAL stored plan and - because no clinician-approved outcome calculation exists - refuses with
OutcomeCalculationUnavailable BEFORE any change: nothing is written, the plan stays active.

Where a test needs a genuine VerifiedPlanEvaluation it calls the issuer directly, standing in for the FUTURE approved
evaluator (no app module other than evaluation.py may do that - checked below). Its outcome carries no verdict and no
clinical value. No clinical value is used anywhere in this file.
"""
import ast
import dataclasses
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.gmp import evaluation as ge
from app.gmp import storage as gs
from app.gmp import trusted as gt
from app.gmp.contracts.common import DataStatus, PlanDuration
from app.gmp.contracts.cycle import CycleError, CycleStatus, EvaluationNotPermitted, plan_status, record_plan_evaluation
from app.gmp.contracts.examples import example_plan
from app.gmp.contracts.plan import OutcomeCheck, OutcomeEvaluation, OutcomeResult, Plan, PlanStatus
from app.gmp.contracts.trust import TrustError, VerifiedPlanEvaluation, _issue_plan_evaluation
from app.store import SqliteStore
from gmp_trust_helpers import close, seed_relationships

T0 = datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc)
APP = Path(ge.__file__).resolve().parents[1]                      # backend/app


class WriteCounter:
    """Store proxy that records every write (create / set / update / delete) and forwards everything else."""

    def __init__(self, inner):
        self.inner, self.writes = inner, []

    def __getattr__(self, name):
        attr = getattr(self.inner, name)
        if name in ("create", "set", "update", "delete"):
            def write(*args, **kwargs):
                self.writes.append((name, args[:2]))
                return attr(*args, **kwargs)
            return write
        return attr


def build(decision, state, plan_id, request_id) -> Plan:
    previous = state.plan_history[-1].plan_id if decision.sequence_in_cycle == 2 else None
    data = example_plan(PlanDuration.SEVEN_DAYS, kind=decision.plan_kind, previous_plan_id=previous).model_dump()
    data.update(plan_id=plan_id, patient_id=state.patient_id, cycle_id=state.cycle_id,
                kind=decision.plan_kind, sequence_in_cycle=decision.sequence_in_cycle)
    data["generation"]["request_id"] = request_id
    return Plan.model_validate(data)


@pytest.fixture
def store():
    s = SqliteStore(":memory:")
    seed_relationships(s, "patA", doctor_id="docA", caregiver_id="cgA")
    seed_relationships(s, "patB", doctor_id="docB", caregiver_id="cgB")
    yield s
    close(s)


def _start(store, patient="patA", request="req1"):
    result = gs.start_plan(store, patient, request, build, T0)
    assert result.outcome == gs.StartOutcome.STARTED
    return result.state, gs.get_plan(store, patient, result.plan.plan_id)


def _after(plan):
    return ge.evaluable_from(plan) + timedelta(minutes=1)


def _no_readings(store, patient="patA"):
    return store.query("glucose_readings", [("patient_id", "==", patient)]) == []


def _forged(result, outcome_id, met, value=1.0):
    return OutcomeEvaluation(evaluated_at=T0, result=result, checks=[
        OutcomeCheck(outcome_id=outcome_id, observed_value=value, expected_met=met, data_status=DataStatus.SUFFICIENT)])


def _no_verdict(plan, now):
    """What a future evaluator might issue when it cannot judge: no observed value, no verdict, no clinical value."""
    return OutcomeEvaluation(evaluated_at=now, result=OutcomeResult.INSUFFICIENT_DATA, checks=[
        OutcomeCheck(outcome_id=o.outcome_id, observed_value=None, expected_met=None, data_status=DataStatus.UNASSESSED)
        for o in plan.success_criteria])


def _caller_cannot_supply(state, plan, outcome, store):
    """The public API has no way to pass a plan or outcome; any non-verified evaluation object is refused."""
    team = gt.resolve_care_team(store, state.patient_id)
    with pytest.raises(TypeError):
        record_plan_evaluation(state, plan_id=plan.plan_id, outcome=outcome, adherence=None, care_team=team,
                               now=_after(plan), plan=plan)
    for fake in (plan, outcome, (plan, outcome), None):
        with pytest.raises(CycleError, match="server-side evaluation flow"):
            record_plan_evaluation(state, evaluation=fake, care_team=team, now=_after(plan))


def _refused_without_any_change(store, patient, plan):
    """evaluate_plan raises OutcomeCalculationUnavailable and nothing at all changes."""
    before_state, before_doc = gs.load_cycle_state(store, patient), store.get(gs.PLANS, plan.plan_id)
    before_revisions = len(gs.cycle_state_history(store, patient))
    counting = WriteCounter(store)
    with pytest.raises(ge.OutcomeCalculationUnavailable, match="Nothing was recorded"):
        ge.evaluate_plan(counting, patient, plan.plan_id, _after(plan))
    after = gs.load_cycle_state(store, patient)
    assert counting.writes == []                                             # no storage write at all
    assert after == before_state and len(gs.cycle_state_history(store, patient)) == before_revisions
    assert store.get(gs.PLANS, plan.plan_id) == before_doc
    assert after.active_plan_id == plan.plan_id and after.status == CycleStatus.PLAN_ACTIVE      # still active
    assert gs.get_plan(store, patient, plan.plan_id) == plan                  # retrievable
    assert plan_status(after, plan.plan_id) == PlanStatus.ACTIVE             # 2.0.0: the cycle state says so (R4)
    assert plan.plan_id not in after.evaluated_plan_ids                      # not closed
    assert after.plan_history == before_state.plan_history                   # no history record
    assert (after.cycle_id, after.cycle_number) == (before_state.cycle_id, before_state.cycle_number)
    assert after.consecutive_unsuccessful_plans == before_state.consecutive_unsuccessful_plans
    assert after.data_collection_focus == before_state.data_collection_focus
    assert after.adapted_second_plan_available == before_state.adapted_second_plan_available
    assert after.open_escalations == before_state.open_escalations
    assert after.escalation_history == before_state.escalation_history
    return after


# ================================================================== the three reproduced bypasses
def test_h4_substitute_plan_with_other_success_criteria_cannot_be_evaluated(store):
    state, stored = _start(store)
    data = stored.model_dump()
    for o in data["expected_outcomes"]:
        if o["used_for_success_evaluation"]:
            o["outcome_id"] = "o_substitute"
    substitute = Plan.model_validate(data)
    _caller_cannot_supply(state, substitute, _forged(OutcomeResult.MET, "o_substitute", True), store)
    assert ge.evaluable_plan(store, state, stored.plan_id, _after(stored)) == stored   # binding: the ORIGINAL plan
    _refused_without_any_change(store, "patA", stored)


def test_h4_forged_met_without_stored_evidence_is_not_a_success(store):
    state, plan = _start(store)
    assert _no_readings(store)
    _caller_cannot_supply(state, plan, _forged(OutcomeResult.MET, plan.success_criteria[0].outcome_id, True, 12.0), store)
    after = _refused_without_any_change(store, "patA", plan)
    assert after.consecutive_unsuccessful_plans == 0                         # nothing counted, nothing reset


def test_h4_forged_not_met_without_stored_evidence_is_not_a_failure_and_never_escalates(store):
    state, plan = _start(store)
    assert _no_readings(store)
    _caller_cannot_supply(state, plan, _forged(OutcomeResult.NOT_MET, plan.success_criteria[0].outcome_id, False,
                                               99.0), store)
    after = _refused_without_any_change(store, "patA", plan)
    assert after.consecutive_unsuccessful_plans == 0 and after.open_escalations == []


# ================================================================== option (a): refuse, keep the plan active
def test_h4_refusal_happens_on_every_call_and_never_accumulates_changes(store):
    _, plan = _start(store)
    for minutes in (1, 60 * 24, 60 * 24 * 30):                               # later calls change nothing either
        with pytest.raises(ge.OutcomeCalculationUnavailable):
            ge.evaluate_plan(store, "patA", plan.plan_id, ge.evaluable_from(plan) + timedelta(minutes=minutes))
    _refused_without_any_change(store, "patA", plan)


def test_h4_the_in_process_route_is_closed_too(store):
    """verified_evaluation is the only place an evaluation could be issued; it refuses as well (no state needed)."""
    state, plan = _start(store)
    with pytest.raises(ge.OutcomeCalculationUnavailable):
        ge.verified_evaluation(store, state, plan.plan_id, _after(plan))
    assert gs.load_cycle_state(store, "patA") == state


def test_h4_the_kept_plan_still_blocks_a_second_plan(store):
    """Consequence of option (a), unchanged existing rules: one active plan at a time."""
    state, plan = _start(store)
    with pytest.raises(ge.OutcomeCalculationUnavailable):
        ge.evaluate_plan(store, "patA", plan.plan_id, _after(plan))
    again = gs.start_plan(store, "patA", "req2", build, _after(plan))
    assert again.outcome == gs.StartOutcome.ACTIVE_PLAN_EXISTS and again.plan == plan


def test_h4_a_later_approved_evaluation_is_still_possible(store):
    """After any number of refusals a future approved evaluation is still STRUCTURALLY possible: the pure transition
    produces it (the issuer is called directly here, as that future evaluator would, inside app/gmp/evaluation.py).

    Current safety policy (U1 Step 4.3, decision E4 (b)): storage REJECTS evaluation results by default - nothing is
    recorded and the plan stays active. There is no switch to allow it; storing a future approved evaluation needs its
    own, separately reviewed authorization design."""
    state, plan = _start(store)
    with pytest.raises(ge.OutcomeCalculationUnavailable):
        ge.evaluate_plan(store, "patA", plan.plan_id, _after(plan))
    current = gs.load_cycle_state(store, "patA")
    evaluable = ge.evaluable_plan(store, current, plan.plan_id, _after(plan))
    future = _issue_plan_evaluation(plan=evaluable, outcome=_no_verdict(evaluable, _after(plan)), adherence=None)
    team = gt.resolve_care_team(store, "patA")
    new, decision = record_plan_evaluation(current, evaluation=future, care_team=team, now=_after(plan))
    assert plan.plan_id in new.evaluated_plan_ids and new.active_plan_id is None        # structurally possible ...
    assert decision.counted_as_unsuccessful is False and decision.escalation_id is None
    again, repeat = record_plan_evaluation(new, evaluation=future, care_team=team, now=_after(plan))
    assert repeat.duplicate and again == new                                           # ... and only once
    rows = store.query(gs.CYCLE_STATES, [])
    with pytest.raises(EvaluationNotPermitted):                                        # ... but not storable (H4)
        gs.save_cycle_state(store, current, new)
    assert store.query(gs.CYCLE_STATES, []) == rows                                    # nothing recorded
    stored = gs.load_cycle_state(store, "patA")
    assert stored == current and stored.active_plan_id == plan.plan_id                 # the plan stays active
    assert plan.plan_id not in stored.evaluated_plan_ids and stored.plan_history == current.plan_history
    with pytest.raises(ge.OutcomeCalculationUnavailable):                              # still refused - never
        ge.evaluate_plan(store, "patA", plan.plan_id, _after(plan))                    # treated as already closed


# ================================================================== plan binding checks
def test_h4_stored_plan_whose_content_is_another_plan_is_refused(store):
    state, plan = _start(store)
    data = store.get(gs.PLANS, plan.plan_id)
    store.set(gs.PLANS, plan.plan_id, {**{k: v for k, v in data.items() if k != "id"}, "plan_id": "plan_other"})
    with pytest.raises(gs.StoredRecordMismatch):
        gs.get_plan(store, "patA", plan.plan_id)
    with pytest.raises(gs.StoredRecordMismatch):
        ge.evaluate_plan(store, "patA", plan.plan_id, _after(plan))
    assert gs.load_cycle_state(store, "patA") == state                       # nothing recorded


@pytest.mark.parametrize("case,message", [("not_finished", "can be evaluated from"), ("unknown_plan", "not the active"),
                                          ("other_patients_plan", "not the active"), ("no_cycle", "no plan cycle"),
                                          ("naive_now", "timezone-aware")])
def test_h4_evaluation_is_refused_when_the_plan_cannot_be_evaluated(store, case, message):
    state, plan = _start(store)
    _, other = _start(store, patient="patB")
    patient, plan_id, now = "patA", plan.plan_id, _after(plan)
    if case == "not_finished":
        now = ge.evaluable_from(plan) - timedelta(seconds=1)
    elif case == "unknown_plan":
        plan_id = "plan_unknown"
    elif case == "other_patients_plan":
        plan_id = other.plan_id
    elif case == "no_cycle":
        patient = "patNobody"
    else:
        now = now.replace(tzinfo=None)
    with pytest.raises(ge.EvaluationError, match=message) as e:
        ge.evaluate_plan(store, patient, plan_id, now)
    assert not isinstance(e.value, ge.OutcomeCalculationUnavailable)
    assert gs.load_cycle_state(store, "patA") == state


def test_h4_verified_evaluation_cannot_be_forged_copied_or_reused(store):
    state, plan = _start(store)
    stateB, _ = _start(store, patient="patB")
    verified = _issue_plan_evaluation(plan=plan, outcome=_no_verdict(plan, _after(plan)), adherence=None)
    with pytest.raises(TrustError):
        VerifiedPlanEvaluation(patient_id="patA", plan_id=plan.plan_id, plan_json=plan.model_dump_json(),
                               outcome_json=_forged(OutcomeResult.MET, "o_post_meal", True).model_dump_json(),
                               adherence_json=None)
    with pytest.raises((TrustError, ValueError)):
        dataclasses.replace(verified, outcome_json=_forged(OutcomeResult.MET, "o_post_meal", True).model_dump_json())
    with pytest.raises(dataclasses.FrozenInstanceError):
        verified.outcome_json = "{}"
    verified.outcome.checks.clear()                                          # editing a parsed copy changes nothing
    assert verified.outcome.checks
    with pytest.raises(CycleError, match="belongs to patient patA"):         # patient A's evaluation for patient B
        record_plan_evaluation(stateB, evaluation=verified, care_team=gt.resolve_care_team(store, "patB"),
                               now=_after(plan))


def test_h4_only_the_server_evaluation_flow_may_issue_and_nothing_applies_evaluations_directly():
    issuer = {(APP / "gmp" / "contracts" / "trust.py").resolve(), (APP / "gmp" / "evaluation.py").resolve()}
    issuers = [str(p) for p in APP.rglob("*.py") if p.resolve() not in issuer
               and "_issue_plan_evaluation" in p.read_text(encoding="utf-8")]
    assert issuers == []
    cycle = (APP / "gmp" / "contracts" / "cycle.py").resolve()
    appliers = [str(p) for p in APP.rglob("*.py") if p.resolve() != cycle
                and "_apply_plan_evaluation" in p.read_text(encoding="utf-8")]
    assert appliers == []
    source = (APP / "gmp" / "evaluation.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    calls = {getattr(n.func, "attr", getattr(n.func, "id", None)) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not calls & {"create", "set", "update", "delete", "save_cycle_state", "record_plan_evaluation",
                        "_issue_plan_evaluation", "start_plan"}             # while calculation is unavailable
