"""GMP M1 (contract 2.0.0): the two-plan lifecycle.

Approved policy: P1 is the initial plan; P2 the single adapted plan; NEVER a third automatic plan in a cycle. Every P2
result other than 'met' stops automatic generation and requires the doctor (escalation). Insufficient data is never a
clinical failure. Low adherence counts toward the limit but is recorded separately (confirmed -> adherent, partial ->
low_adherence, no_evidence / unknown -> unknown). A critical event escalates at any time; an interrupted plan keeps its
slot; the doctor's follow-up of an interrupted P1 leaves P2 usable (R2), of an interrupted P2 starts a new cycle (R1).
P2 after P1 with insufficient data also needs enough information to adapt it.

Strict acceptance condition checked here: no valid or invalid outcome sequence permits more than two plans per cycle.
"""
import hashlib
import json
import random
import sys as _sys
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.gmp import storage as gs
from app.gmp import trusted as gt
from app.gmp.contracts.common import DataStatus, PlanDuration, SCHEMA_VERSION
from app.gmp.contracts.cycle import (CYCLE_RESTARTING_REASONS, MAX_PLANS_PER_CYCLE, AdherenceClass, CycleError,
                                     CycleStatus, EscalationReason, EvaluationNotPermitted, InvalidPlanStart, NextStep,
                                     PlanCycleState, RequestOutcome, _apply_plan_evaluation, check_plan_request,
                                     classify_adherence, classify_reading, new_cycle_state, plan_status,
                                     record_alert_delivery, record_critical_event, register_plan_start,
                                     validate_critical_interruption, validate_no_evaluation_effects,
                                     validate_plan_start)
from app.gmp.contracts.examples import example_meals, example_plan
from app.gmp.contracts.plan import (AdherenceEvaluation, AdherenceLevel, OutcomeCheck, OutcomeEvaluation,
                                    OutcomeResult, Plan, PlanKind, PlanStatus)
from app.gmp.contracts.common import Recipient
from app.gmp.contracts.safety_config import trusted_config
from gmp_trust_helpers import AuthorizedTransitions, plan_for, seed_relationships, trusted_team

P = "patM1"
T0 = datetime(2026, 12, 5, 8, 0, tzinfo=timezone.utc)
SEVEN = PlanDuration.SEVEN_DAYS
CRITICAL_LOW = trusted_config().threshold("glucose_critical_low_mg_dl") - 1     # the trusted config's own value
TEAM = trusted_team(P)                                                        # doctor doc1, active caregiver cg1
RESULTS = [OutcomeResult.MET, OutcomeResult.NOT_MET, OutcomeResult.INSUFFICIENT_DATA, OutcomeResult.NOT_EVALUATED]
LEVELS = [AdherenceLevel.CONFIRMED, AdherenceLevel.PARTIAL, AdherenceLevel.NO_EVIDENCE, AdherenceLevel.UNKNOWN]
EXPECTED_CLASS = {AdherenceLevel.CONFIRMED: AdherenceClass.ADHERENT, AdherenceLevel.PARTIAL: AdherenceClass.LOW_ADHERENCE,
                  AdherenceLevel.NO_EVIDENCE: AdherenceClass.UNKNOWN, AdherenceLevel.UNKNOWN: AdherenceClass.UNKNOWN}


@pytest.fixture(autouse=True)
def _authorized_t9(monkeypatch):
    """Step 5a: stored T8 / T9 need an authorization; genuine ones built here carry one (test principals)."""
    return AuthorizedTransitions().install(monkeypatch, _sys.modules[__name__])


# ------------------------------------------------------------------ pure building blocks (the real transition functions)
def _outcome(result):
    checks = {OutcomeResult.MET: [OutcomeCheck(outcome_id="o1", observed_value=1, expected_met=True,
                                               data_status=DataStatus.SUFFICIENT)],
              OutcomeResult.NOT_MET: [OutcomeCheck(outcome_id="o1", observed_value=1, expected_met=False,
                                                   data_status=DataStatus.SUFFICIENT)],
              OutcomeResult.INSUFFICIENT_DATA: [OutcomeCheck(outcome_id="o1", observed_value=None, expected_met=None,
                                                             data_status=DataStatus.INSUFFICIENT)],
              OutcomeResult.NOT_EVALUATED: []}[result]
    return OutcomeEvaluation(evaluated_at=T0, result=result, checks=checks)


def _adherence(level):
    split = {AdherenceLevel.CONFIRMED: (9, 1, 0, 0), AdherenceLevel.PARTIAL: (4, 2, 4, 0),
             AdherenceLevel.NO_EVIDENCE: (0, 0, 10, 0), AdherenceLevel.UNKNOWN: (1, 0, 0, 9)}[level]
    return AdherenceEvaluation(evaluated_at=T0, level=level, tasks_due=10, confirmed=split[0], partial=split[1],
                               no_evidence=split[2], unknown=split[3])


def start(state, req, info=False):
    d = check_plan_request(state, req, adaptation_information_sufficient=info)
    assert d.allowed, d.outcome
    return register_plan_start(state, plan_id=f"plan_{req}", request_id=req, kind=d.plan_kind, duration=SEVEN, now=T0,
                               adaptation_information_sufficient=info)


def evaluate(state, result, level=AdherenceLevel.CONFIRMED):
    pid = state.active_plan_id
    return _apply_plan_evaluation(state, plan_id=pid, outcome=_outcome(result), adherence=_adherence(level),
                                  care_team=TEAM, now=T0 + timedelta(days=7), plan=plan_for(state, pid, "o1"))


_reading_ids = iter(range(10 ** 9))


def critical(state):
    rid = f"r{next(_reading_ids)}"
    a = classify_reading(reading_id=rid, value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    return record_critical_event(state, assessment=a, care_team=TEAM, now=T0)


def follow_up(state, escalation_id=None):
    eid = escalation_id or state.open_escalations[0].escalation_id
    return acknowledge_medical_follow_up(state, escalation_id=eid, actor_role="doctor", actor_id=TEAM.doctor_id,
                                         care_team=TEAM, now=T0)


from app.gmp.contracts.cycle import acknowledge_medical_follow_up  # noqa: E402  (patched by the autouse fixture)


def assert_no_third_plan(state):
    """Every way of asking for another plan is refused once both plans of the cycle are used."""
    for info in (False, True):
        d = check_plan_request(state, "req_p3_attempt", adaptation_information_sufficient=info)
        assert not d.allowed and d.outcome in (RequestOutcome.MEDICAL_FOLLOW_UP_REQUIRED, RequestOutcome.PLAN_LIMIT_REACHED,
                                               RequestOutcome.ACTIVE_PLAN_EXISTS), d.outcome   # P2 itself still active
        for kind in PlanKind:
            with pytest.raises(CycleError):
                register_plan_start(state, plan_id="plan_p3", request_id="req_p3_attempt", kind=kind, duration=SEVEN,
                                    now=T0, adaptation_information_sufficient=info)


# ================================================================== the named scenarios
def test_p1_success_ends_the_cycle_without_a_doctor():
    s0 = new_cycle_state(P, T0)
    s1 = start(s0, "a")
    assert (s1.plans_in_cycle, s1.active_plan_kind) == (1, PlanKind.INITIAL)
    s2, dec = evaluate(s1, OutcomeResult.MET)
    assert (s2.plans_in_cycle, s2.cycle_number, dec.plans_in_cycle) == (0, 2, 0) and s2.cycle_id != s1.cycle_id
    assert s2.status == CycleStatus.READY_FOR_INITIAL_PLAN and not s2.open_escalations
    assert check_plan_request(s2, "b").plan_kind == PlanKind.INITIAL


@pytest.mark.parametrize("level", LEVELS)
def test_p1_unsuccessful_makes_p2_eligible_and_records_adherence_separately(level):
    s, dec = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_MET, level)
    assert dec.counted_as_unsuccessful and s.consecutive_unsuccessful_plans == 1 and s.plans_in_cycle == 1
    assert s.status == CycleStatus.ADAPTED_PLAN_ELIGIBLE and dec.next_step == NextStep.ADAPTED_SECOND_PLAN_AVAILABLE
    assert s.plan_history[-1].adherence_class == dec.adherence_class == EXPECTED_CLASS[level]
    d = check_plan_request(s, "b")
    assert d.allowed and (d.plan_kind, d.sequence_in_cycle) == (PlanKind.ADAPTED_SECOND, 2)


def test_p2_success_ends_the_cycle():
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_MET)
    s = start(s, "b")
    assert (s.plans_in_cycle, s.active_plan_kind) == (2, PlanKind.ADAPTED_SECOND)
    s2, dec = evaluate(s, OutcomeResult.MET)
    assert (s2.plans_in_cycle, s2.consecutive_unsuccessful_plans, s2.cycle_number) == (0, 0, 2) and not s2.open_escalations


def test_p2_unsuccessful_after_an_unsuccessful_p1_is_the_consecutive_escalation():
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_MET)
    s, dec = evaluate(start(s, "b"), OutcomeResult.NOT_MET)
    assert [e.reason for e in s.open_escalations] == [EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS]
    assert dec.next_step == NextStep.MEDICAL_ESCALATION and dec.counted_as_unsuccessful and s.plans_in_cycle == 2
    assert s.open_escalations[0].evidence.plan_ids == ["plan_a", "plan_b"]
    assert {d.recipient for d in s.open_escalations[0].deliveries} == set(Recipient)
    assert_no_third_plan(s)


def test_p2_unsuccessful_after_a_p1_without_a_verdict_is_a_plan_limit_escalation():
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_EVALUATED)
    s, dec = evaluate(start(s, "b"), OutcomeResult.NOT_MET)
    assert [e.reason for e in s.open_escalations] == [EscalationReason.CYCLE_PLAN_LIMIT]
    assert dec.counted_as_unsuccessful and s.consecutive_unsuccessful_plans == 1
    assert_no_third_plan(s)


@pytest.mark.parametrize("p1", [OutcomeResult.NOT_MET, OutcomeResult.NOT_EVALUATED])
@pytest.mark.parametrize("p2", [OutcomeResult.INSUFFICIENT_DATA, OutcomeResult.NOT_EVALUATED])
def test_p2_without_a_verdict_escalates_and_is_never_a_clinical_failure(p1, p2):
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), p1)
    s, dec = evaluate(start(s, "b"), p2)
    assert [e.reason for e in s.open_escalations] == [EscalationReason.CYCLE_PLAN_LIMIT]
    assert dec.next_step == NextStep.MEDICAL_ESCALATION and s.status == CycleStatus.ESCALATION_REQUIRED
    assert not dec.counted_as_unsuccessful and s.plan_history[-1].counted_as_unsuccessful is False
    assert s.plan_history[-1].outcome_result == p2                                   # recorded as it is
    assert f"'{p2.value}'" in s.open_escalations[0].evidence.summary                  # the doctor sees why
    assert_no_third_plan(s)


def test_p1_with_insufficient_data_needs_enough_information_before_p2():
    s, dec = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.INSUFFICIENT_DATA)
    assert not dec.counted_as_unsuccessful and s.plans_in_cycle == 1 and s.data_collection_focus
    assert s.status == CycleStatus.DATA_COLLECTION_REQUIRED
    d = check_plan_request(s, "b")
    assert not d.allowed and d.outcome == RequestOutcome.MISSING_INFORMATION_REQUIRED
    with pytest.raises(CycleError, match="missing_information_required"):
        register_plan_start(s, plan_id="plan_b", request_id="b", kind=PlanKind.ADAPTED_SECOND, duration=SEVEN, now=T0)
    s2 = start(s, "b", info=True)
    assert (s2.plans_in_cycle, s2.active_plan_kind, s2.data_collection_focus) == (2, PlanKind.ADAPTED_SECOND, False)


@pytest.mark.parametrize("level", LEVELS)
def test_low_adherence_counts_toward_the_limit_but_is_recorded_separately(level):
    s, d1 = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_MET, level)
    s, d2 = evaluate(start(s, "b"), OutcomeResult.NOT_MET, level)
    assert d1.counted_as_unsuccessful and d2.counted_as_unsuccessful                   # adherence never changes it
    assert [r.adherence_class for r in s.plan_history] == [EXPECTED_CLASS[level]] * 2
    assert [r.adherence_level for r in s.plan_history] == [level] * 2
    assert s.open_escalations and s.plans_in_cycle == 2
    assert_no_third_plan(s)


def test_classify_adherence_is_the_approved_mapping_and_never_infers_non_adherence():
    for level, expected in EXPECTED_CLASS.items():
        assert classify_adherence(_adherence(level)) is expected
    assert classify_adherence(None) is AdherenceClass.UNKNOWN                         # no evaluation at all
    assert classify_adherence(_adherence(AdherenceLevel.NO_EVIDENCE)) is not AdherenceClass.LOW_ADHERENCE


# ------------------------------------------------------------------ critical events at any point
def test_critical_event_during_p1_uses_its_slot_and_follow_up_leaves_p2_usable():
    s1 = start(new_cycle_state(P, T0), "a")
    s2, dec = critical(s1)
    assert dec.interrupted_plan_id == "plan_a" and s2.plans_in_cycle == 1 and s2.status == CycleStatus.ESCALATION_REQUIRED
    assert plan_status(s2, "plan_a") == PlanStatus.INTERRUPTED_CRITICAL
    assert not check_plan_request(s2, "b").allowed                                       # escalated
    s3 = follow_up(s2)                                                                   # R2
    assert (s3.plans_in_cycle, s3.cycle_id, s3.status) == (1, s1.cycle_id, CycleStatus.ADAPTED_PLAN_ELIGIBLE)
    d = check_plan_request(s3, "b")
    assert d.allowed and d.plan_kind == PlanKind.ADAPTED_SECOND


def test_critical_event_during_p2_creates_only_the_critical_escalation_and_follow_up_starts_a_new_cycle():
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_MET)
    s = start(s, "b")
    s2, dec = critical(s)
    assert dec.interrupted_plan_id == "plan_b" and s2.plans_in_cycle == 2
    assert [e.reason for e in s2.open_escalations] == [EscalationReason.CRITICAL_GLUCOSE_EVENT]   # only the critical one
    assert_no_third_plan(s2)
    s3 = follow_up(s2)                                                                   # R1
    assert (s3.plans_in_cycle, s3.consecutive_unsuccessful_plans, s3.cycle_number) == (0, 0, 2)
    assert s3.cycle_id != s2.cycle_id and s3.status == CycleStatus.READY_FOR_INITIAL_PLAN
    assert check_plan_request(s3, "c").plan_kind == PlanKind.INITIAL                     # a NEW cycle's P1


def test_critical_event_between_plans_keeps_the_count_and_the_follow_up_does_not_restart():
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_MET)          # P2 eligible, no plan active
    s2, dec = critical(s)
    assert dec.interrupted_plan_id is None and s2.plans_in_cycle == 1 and s2.consecutive_unsuccessful_plans == 1
    s3 = follow_up(s2)
    assert (s3.plans_in_cycle, s3.cycle_id, s3.adapted_second_plan_available) == (1, s.cycle_id, True)
    assert check_plan_request(s3, "b").plan_kind == PlanKind.ADAPTED_SECOND


def test_critical_event_while_the_plan_limit_escalation_is_open_restarts_only_after_the_limit_follow_up():
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_EVALUATED)
    s, _ = evaluate(start(s, "b"), OutcomeResult.INSUFFICIENT_DATA)                      # plan-limit escalation open
    limit = s.open_escalations[0].escalation_id
    s2, dec = critical(s)
    crit = dec.escalation_id
    s3 = follow_up(s2, crit)                                                             # critical first: no restart
    assert s3.plans_in_cycle == 2 and s3.cycle_id == s.cycle_id
    assert_no_third_plan(s3)
    s4 = follow_up(s3, limit)                                                            # the limit's follow-up
    assert (s4.plans_in_cycle, s4.cycle_number) == (0, s.cycle_number + 1) and not s4.open_escalations


def test_with_two_critical_escalations_after_p2_the_new_cycle_starts_at_the_last_follow_up():
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_MET)
    s, d1 = critical(start(s, "b"))
    s, d2 = critical(s)
    s1 = follow_up(s, d1.escalation_id)
    assert s1.plans_in_cycle == 2 and s1.cycle_id == s.cycle_id                          # one escalation remains
    assert_no_third_plan(s1)
    s2 = follow_up(s1, d2.escalation_id)
    assert s2.plans_in_cycle == 0 and s2.cycle_id != s.cycle_id


@pytest.mark.parametrize("reason", sorted(r.value for r in CYCLE_RESTARTING_REASONS))
def test_follow_up_of_a_cycle_ending_escalation_starts_a_new_cycle(reason):
    p1 = OutcomeResult.NOT_MET if reason == EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS.value else OutcomeResult.NOT_EVALUATED
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), p1)
    s, _ = evaluate(start(s, "b"), OutcomeResult.NOT_MET)
    assert s.open_escalations[0].reason.value == reason
    s2 = follow_up(s)
    assert (s2.plans_in_cycle, s2.consecutive_unsuccessful_plans, s2.cycle_number) == (0, 0, 2)
    assert check_plan_request(s2, "c").plan_kind == PlanKind.INITIAL


@pytest.mark.parametrize("p1", RESULTS[1:])
@pytest.mark.parametrize("p2", RESULTS[1:] + ["critical"])
@pytest.mark.parametrize("level", [AdherenceLevel.CONFIRMED, AdherenceLevel.PARTIAL, AdherenceLevel.NO_EVIDENCE])
def test_a_third_plan_is_impossible_after_every_possible_p2_outcome(p1, p2, level):
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), p1, level)
    s = start(s, "b", info=True)
    s = critical(s)[0] if p2 == "critical" else evaluate(s, p2, level)[0]
    assert s.plans_in_cycle == 2 and s.open_escalations
    assert_no_third_plan(s)
    for e in list(s.open_escalations)[:-1]:                                              # all but the last follow-up
        s = follow_up(s, e.escalation_id)
        assert_no_third_plan(s)


# ================================================================== exhaustive / model-based sequences
def _signature(state, started):
    return (state.status.value, state.plans_in_cycle, started, state.consecutive_unsuccessful_plans,
            state.data_collection_focus, state.adapted_second_plan_available,
            state.active_plan_kind.value if state.active_plan_kind else None,
            tuple(sorted(e.reason.value for e in state.open_escalations)))


def _actions(state):
    """Every action the pure rules offer, as lazy (kind, run) pairs: plan requests (with and without the information
    confirmation), evaluations (every result x adherence level), a critical event (at most 2 open escalations), every
    follow-up. run() returns (kind, new_state, info)."""
    out = []
    if state.active_plan_id is None:
        for info in (False, True):
            d = check_plan_request(state, "probe", adaptation_information_sufficient=info)
            if d.allowed:
                def run(d=d, info=info):
                    req = f"q{next(_reading_ids)}"
                    return ("start", register_plan_start(state, plan_id=f"plan_{req}", request_id=req, kind=d.plan_kind,
                                                         duration=SEVEN, now=T0,
                                                         adaptation_information_sufficient=info), None)
                out.append(run)
    else:
        for result in RESULTS:
            for level in LEVELS:
                def run(result=result, level=level):
                    new, dec = evaluate(state, result, level)
                    return ("evaluate", new, (result, level, dec))
                out.append(run)
    if len(state.open_escalations) < 2:
        out.append(lambda: ("critical", critical(state)[0], None))
    for e in state.open_escalations:
        out.append(lambda e=e: ("follow_up", follow_up(state, e.escalation_id), e))
    return out


def _successors(state):
    return [run() for run in _actions(state)]


def _check_step(kind, old, new, info):
    if kind == "evaluate":
        result, level, dec = info
        assert new.plan_history[-1].adherence_class is EXPECTED_CLASS[level]
        assert dec.counted_as_unsuccessful is (result == OutcomeResult.NOT_MET)          # only NOT_MET is a failure
        if result == OutcomeResult.MET:
            assert new.plans_in_cycle == 0 and new.cycle_id != old.cycle_id
        elif old.plans_in_cycle == MAX_PLANS_PER_CYCLE:                                    # P2 without 'met'
            fresh = [e for e in new.open_escalations if e not in old.open_escalations]
            assert len(fresh) == 1 and fresh[0].reason in CYCLE_RESTARTING_REASONS
            assert dec.next_step == NextStep.MEDICAL_ESCALATION
    if kind == "critical":
        assert new.plans_in_cycle == old.plans_in_cycle and new.cycle_id == old.cycle_id
    if kind == "start":
        assert new.plans_in_cycle == old.plans_in_cycle + 1 <= MAX_PLANS_PER_CYCLE


def _check_state(state, started):
    assert started <= MAX_PLANS_PER_CYCLE, "more than two plans started in one cycle"
    assert state.plans_in_cycle == started
    PlanCycleState.model_validate(state.model_dump())                                    # every invariant holds
    if state.plans_in_cycle >= MAX_PLANS_PER_CYCLE:
        assert_no_third_plan(state)


def test_exhaustive_sequences_never_allow_more_than_two_plans_per_cycle():
    """Breadth-first over every action sequence up to depth 10 (states deduplicated by their lifecycle signature).
    `started` counts plan starts in the CURRENT cycle independently of the state's own counter."""
    root = new_cycle_state(P, T0)
    queue, seen, steps = deque([(root, 0, 0)]), {_signature(root, 0)}, 0
    while queue:
        state, started, depth = queue.popleft()
        _check_state(state, started)
        if depth == 10:
            continue
        for kind, new, info in _successors(state):
            steps += 1
            _check_step(kind, state, new, info)
            n = 0 if new.cycle_id != state.cycle_id else started
            n += 1 if kind == "start" else 0
            _check_state(new, n)
            sig = _signature(new, n)
            if sig not in seen:
                seen.add(sig)
                queue.append((new, n, depth + 1))
    # the search really reached the states that matter (plans used, escalation reasons open, focus)
    reached = {(sig[1], sig[7]) for sig in seen} | {("focus", sig[1]) for sig in seen if sig[4]}
    for must in [(0, ()), (1, ()), (2, ()), ("focus", 1),
                 (1, ("critical_glucose_event",)), (2, ("critical_glucose_event",)),
                 (2, ("consecutive_unsuccessful_plans",)), (2, ("cycle_plan_limit",)),
                 (2, ("critical_glucose_event", "cycle_plan_limit")),
                 (2, ("consecutive_unsuccessful_plans", "critical_glucose_event")),
                 (2, ("critical_glucose_event", "critical_glucose_event"))]:
        assert must in reached, (must, sorted(map(str, reached)))
    assert all(sig[1] <= MAX_PLANS_PER_CYCLE and sig[2] <= MAX_PLANS_PER_CYCLE for sig in seen)
    assert steps > len(seen)


def test_random_long_walks_across_many_cycles_never_allow_a_third_plan():
    rng = random.Random(20261205)
    cycles = 0
    for _ in range(60):
        state, started = new_cycle_state(P, T0), 0
        for _ in range(40):
            kind, new, info = rng.choice(_actions(state))()                              # only the chosen action runs
            _check_step(kind, state, new, info)
            if new.cycle_id != state.cycle_id:
                started, cycles = 0, cycles + 1
            started += 1 if kind == "start" else 0
            _check_state(new, started)
            state = new
    assert cycles > 50, cycles                                                           # many cycles were completed


# ================================================================== forged counters and invalid sequences
@pytest.mark.parametrize("fields,message", [
    ({"plans_in_cycle": 3}, "less than or equal to 2"),
    ({"plans_in_cycle": -1}, "greater than or equal to 0"),
    ({"status": CycleStatus.PLAN_ACTIVE, "active_plan_id": "x", "active_plan_kind": PlanKind.ADAPTED_SECOND,
      "active_plan_duration": SEVEN, "plans_in_cycle": 1}, "plan 2 of its cycle"),
    ({"status": CycleStatus.PLAN_ACTIVE, "active_plan_id": "x", "active_plan_kind": PlanKind.INITIAL,
      "active_plan_duration": SEVEN, "plans_in_cycle": 2}, "plan 1 of its cycle"),
    ({"status": CycleStatus.PLAN_ACTIVE, "active_plan_id": "x", "active_plan_kind": PlanKind.INITIAL,
      "active_plan_duration": SEVEN, "plans_in_cycle": 0}, "plan 1 of its cycle"),
    ({"plans_in_cycle": 2}, "the doctor must be involved"),
    ({"adapted_second_plan_available": True, "consecutive_unsuccessful_plans": 1, "plans_in_cycle": 2},
     "doctor must be involved|exactly one plan"),
    ({"consecutive_unsuccessful_plans": 1, "plans_in_cycle": 0}, "more unsuccessful plans than plans"),
    ({"data_collection_focus": True, "status": CycleStatus.DATA_COLLECTION_REQUIRED}, "second plan"),
], ids=["3 plans", "negative", "adapted as plan 1", "initial as plan 2", "initial as plan 0", "2 plans, no doctor",
        "adapted offered with 2 plans", "counter above plans", "focus without a plan"])
def test_forged_plan_counters_are_invalid_states(fields, message):
    with pytest.raises(ValidationError, match=message):
        PlanCycleState(patient_id=P, cycle_id="cyc_0123456789ab", updated_at=T0, **fields)


def test_the_plan_request_refuses_a_third_plan_even_for_an_unvalidated_state():
    """Defence in depth: a valid state with both plans used always has an open escalation, so the follow-up refusal
    answers first. A state built WITHOUT validation (model_construct: two plans used, no escalation) must still be
    refused by the plan counter itself - and a third start can never be produced from it."""
    forged = PlanCycleState.model_construct(**{**new_cycle_state(P, T0).model_dump(), "plans_in_cycle": 2})
    for info in (False, True):
        d = check_plan_request(forged, "req_p3", adaptation_information_sufficient=info)
        assert not d.allowed and d.outcome == RequestOutcome.PLAN_LIMIT_REACHED
    with pytest.raises(CycleError, match="plan_limit_reached"):
        register_plan_start(forged, plan_id="plan_p3", request_id="req_p3", kind=PlanKind.ADAPTED_SECOND,
                            duration=SEVEN, now=T0, adaptation_information_sufficient=True)


def test_a_plan_start_that_does_not_count_its_slot_is_rejected():
    s0 = new_cycle_state(P, T0)
    new = register_plan_start(s0, plan_id=gs.plan_id_for(P, "a"), request_id="a", kind=PlanKind.INITIAL,
                              duration=SEVEN, now=T0)
    validate_plan_start(s0, new)
    with pytest.raises(InvalidPlanStart) as e:
        validate_plan_start(s0, new.model_copy(update={"plans_in_cycle": 0}))
    assert any(p.startswith("plans_in_cycle:") for p in e.value.problems)


def test_a_forged_third_plan_start_is_rejected_by_the_storage_validator():
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_MET)
    s, _ = evaluate(start(s, "b"), OutcomeResult.NOT_MET)                               # escalated, plans 2
    forged = s.model_copy(update={"revision": s.revision + 1, "status": CycleStatus.PLAN_ACTIVE,
                                  "active_plan_id": "plan_c", "active_plan_kind": PlanKind.ADAPTED_SECOND,
                                  "active_plan_duration": SEVEN,
                                  "processed_request_ids": {**s.processed_request_ids, "c": "plan_c"}})
    with pytest.raises(InvalidPlanStart, match="medical follow-up is required"):
        validate_plan_start(s, forged)
    reset = s.model_copy(update={"revision": s.revision + 1, "plans_in_cycle": 0, "open_escalations": [],
                                 "consecutive_unsuccessful_plans": 0, "status": CycleStatus.READY_FOR_INITIAL_PLAN})
    with pytest.raises(EvaluationNotPermitted) as e:                                     # silently freeing the slots
        validate_no_evaluation_effects(s, reset)
    assert any(p.startswith("plans_in_cycle:") for p in e.value.problems)


def test_a_critical_interruption_cannot_change_the_plan_counter():
    s1 = start(new_cycle_state(P, T0), "a")
    s2, _ = critical(s1)
    validate_critical_interruption(s1, s2)
    with pytest.raises(EvaluationNotPermitted) as e:
        validate_critical_interruption(s1, s2.model_copy(update={"plans_in_cycle": 0}))
    assert any(p.startswith("plans_in_cycle:") for p in e.value.problems)


def test_a_delivery_update_cannot_change_the_plan_counter():
    s1, dec = critical(start(new_cycle_state(P, T0), "a"))
    t8, _ = record_alert_delivery(s1, escalation_id=dec.escalation_id, recipient=Recipient.DOCTOR, success=True, now=T0)
    validate_no_evaluation_effects(s1, t8)
    with pytest.raises(EvaluationNotPermitted, match="plans_in_cycle"):
        validate_no_evaluation_effects(s1, t8.model_copy(update={"plans_in_cycle": 0}))


def _p2_interrupted():
    s, _ = evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_MET)
    return critical(start(s, "b"))[0]


def test_the_r1_restart_is_accepted_only_in_its_exact_shape():
    s = _p2_interrupted()
    genuine = follow_up(s)
    validate_no_evaluation_effects(s, genuine)                                            # the permitted restart
    for change, field in [({"plans_in_cycle": 2}, "plans_in_cycle"), ({"plans_in_cycle": 1}, "plans_in_cycle"),
                          ({"cycle_id": s.cycle_id}, "cycle_id"), ({"cycle_number": s.cycle_number + 2}, "cycle_number"),
                          ({"consecutive_unsuccessful_plans": 1}, "consecutive_unsuccessful_plans")]:
        with pytest.raises(EvaluationNotPermitted) as e:
            validate_no_evaluation_effects(s, genuine.model_copy(update=change))
        assert any(p.startswith(f"{field}:") for p in e.value.problems), (change, e.value.problems)


def test_a_new_cycle_cannot_be_forged_from_a_follow_up_with_a_slot_left_or_an_escalation_remaining():
    s2, _ = critical(start(new_cycle_state(P, T0), "a"))                                # P1 interrupted: plans 1
    genuine = follow_up(s2)
    forged = genuine.model_copy(update={"plans_in_cycle": 0, "cycle_id": "cyc_0123456789ab",
                                        "cycle_number": genuine.cycle_number + 1})
    with pytest.raises(EvaluationNotPermitted):
        validate_no_evaluation_effects(s2, forged)
    s, d1 = critical(start(evaluate(start(new_cycle_state(P, T0), "a"), OutcomeResult.NOT_MET)[0], "b"))
    s, _ = critical(s)                                                                    # two critical escalations
    first = follow_up(s, d1.escalation_id)                                                # one remains: no restart
    forged = first.model_copy(update={"plans_in_cycle": 0, "cycle_id": "cyc_0123456789ab",
                                      "cycle_number": first.cycle_number + 1})
    with pytest.raises(EvaluationNotPermitted):
        validate_no_evaluation_effects(s, forged)


# ================================================================== through real storage (T1 / T6 / T9 are storable)
@pytest.fixture
def stored(store):
    seed_relationships(store, P, doctor_id="doc1", caregiver_id="cg1")
    return store, gt.resolve_care_team(store, P)


def _build(decision, state, plan_id, request_id):
    previous = state.plan_history[-1].plan_id if decision.sequence_in_cycle == 2 else None
    data = example_plan(SEVEN, kind=decision.plan_kind, previous_plan_id=previous).model_dump()
    data.update(plan_id=plan_id, patient_id=state.patient_id, cycle_id=state.cycle_id, kind=decision.plan_kind,
                sequence_in_cycle=decision.sequence_in_cycle)
    data["generation"]["request_id"] = request_id
    return Plan.model_validate(data)


def _stored_critical(store, team, state):
    a = classify_reading(reading_id=f"r{next(_reading_ids)}", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    new, dec = record_critical_event(state, assessment=a, care_team=team, now=T0)
    return gs.save_cycle_state(store, state, new), dec


def _stored_follow_up(store, team, state, escalation_id):
    new = acknowledge_medical_follow_up(state, escalation_id=escalation_id, actor_role="doctor",
                                        actor_id=team.doctor_id, care_team=team, now=T0)
    return gs.save_cycle_state(store, state, new)


def test_stored_lifecycle_p1_interrupted_p2_interrupted_then_a_new_cycle(stored):
    store, team = stored
    assert gs.start_plan(store, P, "a", _build, T0).outcome == gs.StartOutcome.STARTED          # P1
    s, d = _stored_critical(store, team, gs.load_cycle_state(store, P))
    s = _stored_follow_up(store, team, s, d.escalation_id)                                       # R2: P2 usable
    res = gs.start_plan(store, P, "b", _build, T0)
    assert res.outcome == gs.StartOutcome.STARTED and res.plan.kind == PlanKind.ADAPTED_SECOND   # P2
    s, d = _stored_critical(store, team, gs.load_cycle_state(store, P))
    assert s.plans_in_cycle == 2
    assert gs.start_plan(store, P, "c", _build, T0).outcome == gs.StartOutcome.MEDICAL_FOLLOW_UP_REQUIRED
    s = _stored_follow_up(store, team, s, d.escalation_id)                                       # R1: new cycle
    assert (s.plans_in_cycle, s.cycle_number) == (0, 2)
    res = gs.start_plan(store, P, "c", _build, T0)
    assert res.outcome == gs.StartOutcome.STARTED and res.plan.kind == PlanKind.INITIAL          # the NEW cycle's P1
    history = gs.cycle_state_history(store, P)
    per_cycle = {}
    for prev, cur in zip(history, history[1:]):                                                  # plans started per cycle
        if cur.active_plan_id and cur.active_plan_id != prev.active_plan_id:
            per_cycle.setdefault(cur.cycle_id, []).append(cur.active_plan_id)
    assert sorted(len(v) for v in per_cycle.values()) == [1, 2] and max(len(v) for v in per_cycle.values()) <= 2
    assert all(h.schema_version == SCHEMA_VERSION == "2.0.0" for h in history)


def test_a_forged_third_plan_is_never_written(stored):
    store, team = stored
    gs.start_plan(store, P, "a", _build, T0)
    s, d = _stored_critical(store, team, gs.load_cycle_state(store, P))
    s = _stored_follow_up(store, team, s, d.escalation_id)
    gs.start_plan(store, P, "b", _build, T0)
    s, _ = _stored_critical(store, team, gs.load_cycle_state(store, P))                         # plans 2, escalated
    before = store.query(gs.CYCLE_STATES, [])
    forged = s.model_copy(update={"revision": s.revision + 1, "status": CycleStatus.PLAN_ACTIVE, "open_escalations": [],
                                  "active_plan_id": gs.plan_id_for(P, "c"), "active_plan_kind": PlanKind.ADAPTED_SECOND,
                                  "active_plan_duration": SEVEN,
                                  "processed_request_ids": {**s.processed_request_ids, "c": gs.plan_id_for(P, "c")}})
    with pytest.raises((CycleError, ValueError)) as e:                                  # a domain refusal, not a crash
        gs.save_cycle_state(store, s, forged)
    assert "medical follow-up is required" in str(e.value)
    assert store.query(gs.CYCLE_STATES, []) == before and gs.load_cycle_state(store, P) == s


# ================================================================== contract 2.0.0 and the preserved 1.0.0 release
SCHEMAS = Path(__file__).resolve().parent / "gmp_schemas"
RELEASED_1_0_0 = {   # the historical 1.0.0 fingerprints (Plan's equals the snapshot committed at c5a1ca9)
    "AdherenceEvidence.schema.json": "5925bc8181685d31640b6c8f91a4ee3224a3d11caf8ead83404aadd2532ba1c8",
    "ClinicalSafetyConfig.schema.json": "4268db66417e9aced3305aa8db6bdf2e16ec91363372d7b04c66eb857c7ad2b5",
    "MealAnalyzeResponse.schema.json": "523ae16debaa04fdd9afb97be6054a5ce3cf0d8ec19398eadb816ea4e13bfbea",
    "MealCreate.schema.json": "08b9f993fdc223a0aa6f96400cedebbdc317e71a69b01dc91df8246b641d1846",
    "MealPage.schema.json": "3f8bec1340b78ac02b251a4969e63039458833db93da107503129a4782b0f27e",
    "MealRecord.schema.json": "809a71509e9a49e2db9541615ae9614fbc70e72e7a3f9b137df933099a92d73e",
    "PatientSnapshot.schema.json": "86f768f1ba83b2bb501120f01089497f2ab2b3f83591505a8d50808a0edc4dd9",
    "Plan.schema.json": "75a117a14c1b0a68bdb0209c748412c79c691e24a3c9576d478e6625134fdf00",
    "PlanCycleState.schema.json": "e97b068fc2525107a260ba13b0896e15af4aa76d1a76923ba28c0a8634c0b8bb",
}


def _lf_sha(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def test_the_1_0_0_release_is_preserved_byte_for_byte():
    released = json.loads((SCHEMAS / "RELEASED.json").read_bytes())
    assert released["1.0.0"] == RELEASED_1_0_0
    assert {p.name: _lf_sha(p) for p in (SCHEMAS / "1.0.0").glob("*.schema.json")} == RELEASED_1_0_0


def test_the_2_0_0_release_has_the_m1_structure():
    assert SCHEMA_VERSION == "2.0.0" and list(json.loads((SCHEMAS / "RELEASED.json").read_bytes())) == ["1.0.0", "2.0.0"]
    plan = json.loads((SCHEMAS / "2.0.0" / "Plan.schema.json").read_bytes())["properties"]
    assert not {"status", "status_history", "completion_records", "progress", "adherence_evaluation",
                "outcome_evaluation"} & set(plan)
    assert "migrated_from" in plan
    state = json.loads((SCHEMAS / "2.0.0" / "PlanCycleState.schema.json").read_bytes())
    assert state["properties"]["plans_in_cycle"]["maximum"] == 2 and state["properties"]["plans_in_cycle"]["minimum"] == 0
    defs = state["$defs"]
    assert "cycle_plan_limit" in defs["EscalationReason"]["enum"]
    assert set(defs["AdherenceClass"]["enum"]) == {"adherent", "low_adherence", "unknown"}
    assert "adherence_class" in defs["PlanOutcomeRecord"]["properties"]


# ------------------------------------------------------------------ 1.0.0 records stay readable (read-only upgrades)
def _plan_1_0_0(state, request_id):
    data = gs._dump(gs.PLAN, _build(check_plan_request(state, request_id), state, gs.plan_id_for(P, request_id),
                                    request_id))
    data.pop("migrated_from")
    data.update(schema_version="1.0.0", status="active",
                status_history=[{"status": "active", "at": "2026-12-05T08:00:00.000000Z", "reason": "generated"}],
                completion_records=[], progress=[], adherence_evaluation=None, outcome_evaluation=None)
    return data


def test_a_1_0_0_plan_is_readable_as_a_legacy_record_and_never_rewritten(stored):
    store, _ = stored
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    pid = gs.plan_id_for(P, "a")
    with_status = _plan_1_0_0(s0, "a")
    store.create(gs.PLANS, pid, with_status)
    raw = store.get(gs.PLANS, pid)
    plan = gs._load(gs.PLAN, raw)
    assert plan.migrated_from == "1.0.0" and plan.schema_version == "2.0.0" and plan.plan_id == pid
    assert store.get(gs.PLANS, pid) == raw and raw["schema_version"] == "1.0.0" and raw["status"] == "active"


def test_a_1_0_0_plan_never_starts_a_new_plan(stored):
    store, _ = stored
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    pid = gs.plan_id_for(P, "a")
    store.create(gs.PLANS, pid, _plan_1_0_0(s0, "a"))                                     # an orphan of the old version
    raw, rows = store.get(gs.PLANS, pid), store.query(gs.CYCLE_STATES, [])
    with pytest.raises(InvalidPlanStart, match="plan.migrated_from"):
        gs.start_plan(store, P, "a", _build, T0)
    assert store.get(gs.PLANS, pid) == raw and store.query(gs.CYCLE_STATES, []) == rows       # nothing written


# ================================================================== M1 correction: legacy (1.0.0) cycle usage
# 1.0.0 storage accepted plan start (T1), critical event (T6) and follow-up (T9) - and allowed a NEW initial plan after
# every follow-up, so a 1.0.0 cycle can hold any number of starts. These histories are built from GENUINE T6 records
# and escalations (the real transition functions), reshaped into the 1.0.0 document form (no plans_in_cycle,
# migrated_from, record cycle_id / adherence_class).
_V2_ONLY_STATE, _V2_ONLY_RECORD = ("plans_in_cycle", "migrated_from"), ("cycle_id", "adherence_class")


def _interruption(i):
    """(record, escalation) of a genuine critical-event interruption of plan_<i>, as plain 1.0.0 data."""
    s = register_plan_start(new_cycle_state(P, T0), plan_id=f"plan_{i}", request_id=f"req{i}", kind=PlanKind.INITIAL,
                            duration=SEVEN, now=T0)
    s, _ = critical(s)
    record = {k: v for k, v in s.plan_history[-1].model_dump(mode="json").items() if k not in _V2_ONLY_RECORD}
    return record, s.open_escalations[-1].model_dump(mode="json")


def _acked(esc):
    return {**esc, "acknowledged_by": TEAM.doctor_id, "acknowledged_at": esc["triggered_at"]}


def legacy(starts_closed, *, active=False, last_open=False, acknowledged=True, missing_request=False, extra=None):
    """A 1.0.0 cycle-state document: `starts_closed` interrupted plans (each followed up by the doctor unless
    `acknowledged=False`; the last one's escalation still OPEN with `last_open`), optionally an active initial plan."""
    base = new_cycle_state(P, T0).model_dump(mode="json")
    records, history, open_escs, requests = [], [], [], {}
    for i in range(starts_closed):
        record, esc = _interruption(i)
        records.append(record)
        requests[f"req{i}"] = f"plan_{i}"
        if last_open and i == starts_closed - 1:
            open_escs.append(esc)
        else:
            history.append(_acked(esc) if acknowledged else esc)
    doc = {**base, "plan_history": records, "evaluated_plan_ids": [r["plan_id"] for r in records],
           "escalation_history": history, "open_escalations": open_escs, "processed_request_ids": requests,
           "status": "escalation_required" if open_escs else "ready_for_initial_plan", "revision": 3 * starts_closed}
    if active:
        doc.update(active_plan_id=f"plan_{starts_closed}", active_plan_kind="initial", active_plan_duration="7_days",
                   status="escalation_required" if open_escs else "plan_active")
        doc["processed_request_ids"] = {**requests, f"req{starts_closed}": f"plan_{starts_closed}"}
    if missing_request and doc["processed_request_ids"]:
        doc["processed_request_ids"] = dict(list(doc["processed_request_ids"].items())[1:])
    doc.update(extra or {})
    for k in _V2_ONLY_STATE:
        doc.pop(k, None)
    doc["schema_version"] = "1.0.0"
    return doc


def upgraded(doc):
    raw = json.loads(json.dumps(doc))
    state = gs._load(gs.CYCLE, {**doc, "id": "x"})
    assert doc == raw                                                           # the stored data is never changed
    assert state.schema_version == "2.0.0" and state.migrated_from == "1.0.0"
    assert [r.plan_id for r in state.plan_history] == [r["plan_id"] for r in doc["plan_history"]]   # all kept
    assert state.processed_request_ids == doc["processed_request_ids"]
    assert [e.escalation_id for e in state.escalation_history] == [e["escalation_id"] for e in doc["escalation_history"]]
    return state


def attributed(state, cycle_id=None):
    cid = cycle_id or state.cycle_id
    return sum(r.cycle_id == cid for r in state.plan_history) + (1 if state.active_plan_id else 0)


def test_legacy_one_interrupted_start_keeps_its_slot_and_p2_is_next():
    doc = legacy(1)
    s = upgraded(doc)
    assert (s.plans_in_cycle, s.cycle_id, attributed(s)) == (1, doc["cycle_id"], 1)       # NOT reset to 0
    assert s.status == CycleStatus.ADAPTED_PLAN_ELIGIBLE
    d = check_plan_request(s, "new")
    assert d.allowed and d.plan_kind == PlanKind.ADAPTED_SECOND                          # only P2 in this identity


@pytest.mark.parametrize("starts", [2, 3, 5])
def test_legacy_completed_cycle_continues_in_a_new_identity_and_keeps_all_history(starts):
    doc = legacy(starts)
    s = upgraded(doc)
    assert s.cycle_id != doc["cycle_id"] and s.cycle_number == doc["cycle_number"] + 1
    assert s.cycle_id == upgraded(doc).cycle_id                                          # deterministic identity
    assert (s.plans_in_cycle, attributed(s)) == (0, 0)
    assert attributed(s, doc["cycle_id"]) == starts                                      # the legacy usage, kept
    assert all(r.cycle_id == doc["cycle_id"] for r in s.plan_history)
    assert check_plan_request(s, "new").plan_kind == PlanKind.INITIAL                    # P1 of the NEW identity


@pytest.mark.parametrize("starts", [2, 3])
def test_legacy_exhausted_cycle_with_an_open_escalation_needs_the_doctor(starts):
    doc = legacy(starts, last_open=True)
    s = upgraded(doc)
    assert (s.plans_in_cycle, s.cycle_id) == (2, doc["cycle_id"]) and s.status in (CycleStatus.ESCALATION_REQUIRED,)
    assert_no_third_plan(s)
    after = follow_up(s)                                                                 # the doctor's follow-up (R1)
    assert after.plans_in_cycle == 0 and after.cycle_id != doc["cycle_id"]


@pytest.mark.parametrize("closed", [1, 2, 4])
def test_legacy_active_initial_plan_in_a_later_slot(closed):
    doc = legacy(closed, active=True)
    s = upgraded(doc)
    assert (s.plans_in_cycle, s.active_plan_kind, s.cycle_id) == (2, PlanKind.INITIAL, doc["cycle_id"])     # D-b
    assert_no_third_plan(s)
    ended, dec = evaluate(s, OutcomeResult.NOT_MET)                                      # normal P2 rules afterwards
    assert dec.next_step == NextStep.MEDICAL_ESCALATION and ended.open_escalations
    assert_no_third_plan(ended)
    stopped, _ = critical(s)                                                             # or it is interrupted:
    restarted = follow_up(stopped)                                                       # its follow-up ends the cycle
    assert restarted.plans_in_cycle == 0 and restarted.cycle_id != doc["cycle_id"]


def test_legacy_active_plan_with_no_earlier_start_is_plan_1():
    s = upgraded(legacy(0, active=True))
    assert (s.plans_in_cycle, s.active_plan_kind) == (1, PlanKind.INITIAL)


@pytest.mark.parametrize("case", ["follow-up not acknowledged", "start missing from the request ids",
                                  "duplicate plan record", "consecutive escalation names an unknown plan"])
def test_ambiguous_legacy_history_fails_closed_and_resets_nothing(case):
    if case == "follow-up not acknowledged":
        doc = legacy(2, acknowledged=False)                  # no proof of the doctor's follow-up: NOT a boundary
    elif case == "start missing from the request ids":
        doc = legacy(1, missing_request=True)
    elif case == "duplicate plan record":
        doc = legacy(2)
        doc["plan_history"] = [doc["plan_history"][0]] * 2
    else:
        doc = legacy(1)
        esc = {**_acked(_interruption(9)[1]), "reason": "consecutive_unsuccessful_plans",
               "evidence": {**_interruption(9)[1]["evidence"], "plan_ids": ["plan_unknown", "plan_0"]}}
        doc["escalation_history"] = [*doc["escalation_history"], esc]
    s = upgraded(doc)
    assert (s.plans_in_cycle, s.cycle_id) == (2, doc["cycle_id"])                        # fail closed, same identity
    assert not s.adapted_second_plan_available and not s.data_collection_focus
    assert_no_third_plan(s)
    stopped, _ = critical(s)                                       # the only way on: an escalation and its follow-up
    assert follow_up(stopped).cycle_id != doc["cycle_id"]


def test_legacy_boundaries_from_a_met_record_and_an_acknowledged_consecutive_escalation():
    base = legacy(1)                                              # plan_0 interrupted in the current cycle
    met = {**base["plan_history"][0], "plan_id": "plan_old", "outcome_result": "met", "note": None,
           "counted_as_unsuccessful": False}
    doc = {**base, "plan_history": [met, *base["plan_history"]],
           "evaluated_plan_ids": ["plan_old", *base["evaluated_plan_ids"]],
           "processed_request_ids": {"req_old": "plan_old", **base["processed_request_ids"]}}
    s = upgraded(doc)
    assert [r.cycle_id for r in s.plan_history] == [None, doc["cycle_id"]]               # earlier cycle: unattributed
    assert s.plans_in_cycle == 1
    a, b = _interruption(7)[0], _interruption(8)[0]
    consecutive = {**_acked(_interruption(9)[1]), "reason": "consecutive_unsuccessful_plans",
                   "evidence": {"summary": "two plans", "plan_ids": [a["plan_id"], b["plan_id"]],
                                "safety_flag_ids": [], "reading_ids": [], "snapshot_id": None}}
    doc2 = legacy(0, active=True, extra={"plan_history": [a, b], "escalation_history": [consecutive],
                                         "evaluated_plan_ids": [a["plan_id"], b["plan_id"]]})
    doc2["processed_request_ids"] = {"ra": a["plan_id"], "rb": b["plan_id"], **doc2["processed_request_ids"]}
    s2 = upgraded(doc2)
    assert [r.cycle_id for r in s2.plan_history] == [None, None] and s2.plans_in_cycle == 1   # only the active plan


def test_no_legacy_upgrade_ever_allows_a_third_plan_in_the_same_cycle_identity():
    """Every legacy shape (all combinations of 0-3 closed starts, active plan, open last escalation, acknowledged or
    not, a missing start record), then many random action sequences (every action the rules offer, including plan
    requests with the information confirmation): the plans started in the LEGACY cycle identity after the upgrade
    never exceed what the two-plan limit leaves (2 - legacy starts, never below 0)."""
    rng = random.Random(1205)
    shapes = [legacy(n, active=a, last_open=o, acknowledged=k, missing_request=m)
              for n in range(0, 4) for a in (False, True) for o in (False, True) for k in (True, False)
              for m in (False, True)
              if not (o and n == 0) and not (o and a)]          # an active plan with an open escalation: not 1.0.0
    walks, used_legacy_slots = 0, 0
    for doc in shapes:
        root = upgraded(doc)
        legacy_id, legacy_starts = doc["cycle_id"], attributed(root, doc["cycle_id"])
        allowed = max(0, MAX_PLANS_PER_CYCLE - legacy_starts)
        for _ in range(6):
            state, new_starts = root, 0
            for _ in range(8):
                options = _actions(state)
                starts = [run for run in options if "register_plan_start" in run.__code__.co_names]
                kind, new, _ = rng.choice(starts or options)()                  # prefer trying to start plans
                new_starts += 1 if kind == "start" and new.cycle_id == legacy_id else 0
                assert new_starts <= allowed, (doc["processed_request_ids"], legacy_starts, new_starts)
                state = new
            walks += 1
            used_legacy_slots += new_starts
    assert len(shapes) >= 40 and walks >= 240
    assert used_legacy_slots > 0                 # the walks really did start plans where the limit still allowed it


# ------------------------------------------------------------------ D-c: explicit cycle attribution
def test_records_carry_their_cycle_and_the_count_follows_the_attribution():
    s = _p2_interrupted()
    assert [r.cycle_id for r in s.plan_history] == [s.cycle_id, s.cycle_id] and s.plans_in_cycle == 2
    s2 = follow_up(s)                                                                    # R1: a new cycle
    assert all(r.cycle_id == s.cycle_id for r in s2.plan_history) and s2.cycle_id != s.cycle_id
    s3, _ = critical(start(s2, "c"))
    assert [r.cycle_id for r in s3.plan_history] == [s.cycle_id, s.cycle_id, s2.cycle_id]
    assert s3.plans_in_cycle == attributed(s3) == 1                                      # cross-cycle: only its own


@pytest.mark.parametrize("change,message", [
    (lambda s: {"plan_history": [r.model_copy(update={"cycle_id": None}) for r in s.plan_history]}, "needs its cycle_id"),
    (lambda s: {"plan_history": [r.model_copy(update={"cycle_id": "cyc_0123456789ab"}) for r in s.plan_history]},
     "plans started in this cycle"),
    (lambda s: {"plans_in_cycle": 1}, "plans started in this cycle"),
])
def test_a_non_migrated_state_requires_exact_attribution(change, message):
    s = _p2_interrupted()
    with pytest.raises(ValidationError, match=message):
        PlanCycleState.model_validate({**s.model_dump(), **change(s)})


def test_a_closure_record_with_a_mismatched_cycle_is_rejected():
    s1 = start(new_cycle_state(P, T0), "a")
    s2, _ = critical(s1)
    bad = s2.plan_history[-1].model_copy(update={"cycle_id": "cyc_0123456789ab"})
    with pytest.raises(EvaluationNotPermitted, match="cycle_id"):
        validate_critical_interruption(s1, s2.model_copy(update={"plan_history": [bad]}))


def test_storage_checks_the_record_against_its_plan_document(stored):
    store, team = stored
    gs.start_plan(store, P, "a", _build, T0)
    s = gs.load_cycle_state(store, P)
    pid = s.active_plan_id
    store.set(gs.PLANS, pid, {**store.get(gs.PLANS, pid), "cycle_id": "cyc_0123456789ab"})   # tampered document
    before = store.query(gs.CYCLE_STATES, [])
    a = classify_reading(reading_id=f"r{next(_reading_ids)}", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    new, _ = record_critical_event(s, assessment=a, care_team=team, now=T0)
    with pytest.raises(gs.InvalidCycleState, match="plan document's cycle"):
        gs.save_cycle_state(store, s, new)
    assert store.query(gs.CYCLE_STATES, []) == before


def test_the_legacy_marker_never_changes_and_never_weakens_normal_states():
    s = upgraded(legacy(1, active=True))
    with pytest.raises(EvaluationNotPermitted, match="migrated_from"):
        validate_no_evaluation_effects(s, s.model_copy(update={"revision": s.revision + 1, "migrated_from": None}))
    normal = start(new_cycle_state(P, T0), "a")
    with pytest.raises(EvaluationNotPermitted, match="migrated_from"):
        validate_no_evaluation_effects(normal, normal.model_copy(update={"revision": 2, "migrated_from": "1.0.0"}))
    with pytest.raises(ValidationError, match="plan 1 of its cycle"):                     # D-b needs the marker
        PlanCycleState.model_validate({**s.model_dump(), "migrated_from": None})


def test_a_stored_legacy_state_continues_and_its_document_is_untouched(stored):
    store, team = stored
    doc = legacy(1, active=True)
    store.create(gs.CYCLE_STATES, gs._state_id(P, doc["revision"]), {k: v for k, v in doc.items()})
    plan_doc = _plan_1_0_0(new_cycle_state(P, T0).model_copy(update={"cycle_id": doc["cycle_id"]}), "req1")
    plan_doc.update(plan_id="plan_1", cycle_id=doc["cycle_id"], patient_id=P)
    store.create(gs.PLANS, "plan_1", plan_doc)                                           # the legacy active plan
    raw = store.get(gs.CYCLE_STATES, gs._state_id(P, doc["revision"]))
    s = gs.load_cycle_state(store, P)
    a = classify_reading(reading_id=f"r{next(_reading_ids)}", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    new, dec = record_critical_event(s, assessment=a, care_team=team, now=T0)
    saved = gs.save_cycle_state(store, s, new)                                           # a 2.0.0 revision
    assert saved.plan_history[-1].cycle_id == doc["cycle_id"] and saved.migrated_from == "1.0.0"
    assert store.get(gs.CYCLE_STATES, gs._state_id(P, saved.revision))["schema_version"] == "2.0.0"
    assert store.get(gs.CYCLE_STATES, gs._state_id(P, doc["revision"])) == raw          # legacy revision untouched
    done = _stored_follow_up(store, team, saved, dec.escalation_id)                      # R1 through storage
    assert done.plans_in_cycle == 0 and done.cycle_id != doc["cycle_id"]


def test_a_1_0_0_cycle_state_continues_as_2_0_0_revisions(stored):
    store, _ = stored
    data = gs._dump(gs.CYCLE, new_cycle_state(P, T0))
    data.pop("plans_in_cycle")
    data["schema_version"] = "1.0.0"
    store.create(gs.CYCLE_STATES, gs._state_id(P, 0), data)
    raw0 = store.get(gs.CYCLE_STATES, gs._state_id(P, 0))
    res = gs.start_plan(store, P, "a", _build, T0)
    assert res.outcome == gs.StartOutcome.STARTED and res.state.plans_in_cycle == 1
    assert store.get(gs.CYCLE_STATES, gs._state_id(P, 1))["schema_version"] == "2.0.0"
    assert store.get(gs.CYCLE_STATES, gs._state_id(P, 0)) == raw0                           # the old revision is untouched


def test_1_0_0_meals_and_check_ins_stay_readable(store):
    meal = example_meals()[0]
    raw = {**gs._dump(gs.MEAL, meal), "contract_version": "1.0.0"}
    store.create(gs.MEALS, meal.meal_id, raw)
    assert gs.get_meal(store, meal.patient_id, meal.meal_id) == meal
    assert store.get(gs.MEALS, meal.meal_id)["contract_version"] == "1.0.0"


def test_plan_status_comes_from_the_cycle_state():
    s1 = start(new_cycle_state(P, T0), "a")
    assert plan_status(s1, "plan_a") == PlanStatus.ACTIVE and plan_status(s1, "nope") is None
    s2, _ = evaluate(s1, OutcomeResult.NOT_MET)
    assert plan_status(s2, "plan_a") == PlanStatus.COMPLETED
    s3, _ = critical(start(s2, "b"))
    assert plan_status(s3, "plan_b") == PlanStatus.INTERRUPTED_CRITICAL
