"""Business rules of the plan cycle (synthetic scenarios)."""
from datetime import datetime, timedelta, timezone

import pytest

from app.gmp.contracts.common import DataStatus, PlanDuration, Recipient
from app.gmp.contracts.cycle import (AdaptationHint, CareTeam, CycleError, CycleStatus, DeliveryStatus, EscalationReason,
                               NextStep, RequestOutcome, acknowledge_medical_follow_up, check_plan_request,
                               ReadingClass, classify_reading, new_cycle_state, pending_deliveries,
                               record_alert_delivery, record_critical_event, _apply_plan_evaluation, register_plan_start)
from app.gmp.contracts.plan import (AdherenceEvaluation, AdherenceLevel, OutcomeCheck, OutcomeEvaluation, OutcomeResult,
                              PlanKind)
from app.gmp.contracts.safety_config import load_config
from gmp_trust_helpers import plan_for, trusted_team

T0 = datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc)
CARE = CareTeam(doctor_id="doc1", caregiver_id="cg1", caregiver_link_active=True)
CONFIG = load_config()
RULES = {r.rule_id: r for r in CONFIG.safety_rules}


def assess(value, rid="r1", at=T0, now=None, previous=None):
    return classify_reading(reading_id=rid, value_mg_dl=value, taken_at=at, config=CONFIG, now=now or at,
                            previous=previous)


def escalate(state, a, care=CARE, now=None):
    return record_critical_event(state, assessment=a, rule=RULES[a.rule_id], care_team=trusted_team(state.patient_id, care),
                                 now=now or a.taken_at)


def outcome(result: OutcomeResult) -> OutcomeEvaluation:
    checks = {
        OutcomeResult.MET: [OutcomeCheck(outcome_id="o1", observed_value=30, expected_met=True, data_status=DataStatus.SUFFICIENT)],
        OutcomeResult.NOT_MET: [OutcomeCheck(outcome_id="o1", observed_value=55, expected_met=False, data_status=DataStatus.SUFFICIENT)],
        OutcomeResult.INSUFFICIENT_DATA: [OutcomeCheck(outcome_id="o1", observed_value=None, expected_met=None, data_status=DataStatus.INSUFFICIENT)],
        OutcomeResult.NOT_EVALUATED: [],
    }[result]
    return OutcomeEvaluation(evaluated_at=T0, result=result, checks=checks)


def adherence(level: AdherenceLevel, due=10) -> AdherenceEvaluation:
    split = {AdherenceLevel.CONFIRMED: (9, 1, 0, 0), AdherenceLevel.PARTIAL: (4, 2, 4, 0),
             AdherenceLevel.NO_EVIDENCE: (0, 0, 10, 0), AdherenceLevel.UNKNOWN: (1, 0, 0, 9)}[level]
    return AdherenceEvaluation(evaluated_at=T0, level=level, tasks_due=due, confirmed=split[0], partial=split[1],
                               no_evidence=split[2], unknown=split[3])


def start(state, plan_id, duration=PlanDuration.SEVEN_DAYS, req=None):
    d = check_plan_request(state, req or f"req_{plan_id}")
    assert d.allowed, d.message
    return register_plan_start(state, plan_id=plan_id, request_id=req or f"req_{plan_id}", kind=d.plan_kind,
                               duration=duration, now=T0)


def finish(state, plan_id, result, adh=AdherenceLevel.CONFIRMED, care=CARE):
    return _apply_plan_evaluation(state, plan_id=plan_id, outcome=outcome(result), adherence=adherence(adh),
                                  care_team=trusted_team(state.patient_id, care), now=T0 + timedelta(days=7),
                                  plan=plan_for(state, plan_id, "o1"))


@pytest.fixture
def state():
    return new_cycle_state("pat1", T0)


# ------------------------------------------------------------------------------------------ required scenarios
def test_first_unsuccessful_plan_makes_adapted_second_plan_eligible(state):
    s = start(state, "p1")
    s, dec = finish(s, "p1", OutcomeResult.NOT_MET)
    assert dec.counted_as_unsuccessful and dec.consecutive_unsuccessful_plans == 1
    assert dec.next_step == NextStep.ADAPTED_SECOND_PLAN_AVAILABLE
    assert s.status == CycleStatus.ADAPTED_PLAN_ELIGIBLE and s.adapted_second_plan_available
    req = check_plan_request(s, "req_p2")
    assert req.allowed and req.plan_kind == PlanKind.ADAPTED_SECOND and req.sequence_in_cycle == 2
    assert not s.open_escalations
    s = start(s, "p2")
    assert s.active_plan_kind == PlanKind.ADAPTED_SECOND and not s.adapted_second_plan_available   # chance used


def test_second_unsuccessful_plan_requires_doctor_and_caregiver_escalation(state):
    s = start(state, "p1"); s, _ = finish(s, "p1", OutcomeResult.NOT_MET)
    s = start(s, "p2"); s, dec = finish(s, "p2", OutcomeResult.NOT_MET)
    assert dec.next_step == NextStep.MEDICAL_ESCALATION and dec.consecutive_unsuccessful_plans == 2
    assert s.status == CycleStatus.ESCALATION_REQUIRED and s.escalation_triggered
    esc = s.open_escalations[0]
    assert esc.reason == EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS
    assert esc.evidence.plan_ids == ["p1", "p2"]
    to_send = {d.recipient for _, d in pending_deliveries(s)}
    assert to_send == {Recipient.DOCTOR, Recipient.CAREGIVER, Recipient.PATIENT}
    # no automatic third plan
    req = check_plan_request(s, "req_p3")
    assert not req.allowed and req.outcome == RequestOutcome.MEDICAL_FOLLOW_UP_REQUIRED
    # both plans and outcomes are preserved
    assert [r.plan_id for r in s.plan_history] == ["p1", "p2"]
    assert all(r.counted_as_unsuccessful for r in s.plan_history)


@pytest.mark.parametrize("duration", list(PlanDuration))
def test_critical_event_escalates_immediately_for_every_duration(state, duration):
    s = start(state, "p1", duration)
    reading_time = T0 + timedelta(days=2)          # day 3: long before any plan ends
    a = assess(48, "r9", at=reading_time, now=reading_time + timedelta(minutes=2))
    assert a.classification == ReadingClass.CRITICAL and a.rule_id == "critical_low_reading"
    s, dec = escalate(s, a, now=reading_time + timedelta(minutes=2))
    assert not dec.duplicate and dec.interrupted_plan_id == "p1"
    assert set(dec.deliveries_to_send) == {Recipient.PATIENT, Recipient.CAREGIVER, Recipient.DOCTOR}
    assert s.status == CycleStatus.ESCALATION_REQUIRED and s.active_plan_id is None
    assert s.consecutive_unsuccessful_plans == 0                 # an interrupted plan is not "unsuccessful"
    assert s.plan_history[-1].outcome_result == OutcomeResult.NOT_EVALUATED
    assert check_plan_request(s, "req_new").outcome == RequestOutcome.MEDICAL_FOLLOW_UP_REQUIRED


def test_critical_event_does_not_wait_for_second_unsuccessful_plan(state):
    s = start(state, "p1"); s, _ = finish(s, "p1", OutcomeResult.NOT_MET)
    s = start(s, "p2")
    s, dec = escalate(s, assess(320, "r1"))
    assert s.open_escalations[0].reason == EscalationReason.CRITICAL_GLUCOSE_EVENT
    assert dec.interrupted_plan_id == "p2" and s.consecutive_unsuccessful_plans == 1


def test_insufficient_data_does_not_count_as_unsuccessful(state):
    s = start(state, "p1")
    s, dec = finish(s, "p1", OutcomeResult.INSUFFICIENT_DATA)
    assert not dec.counted_as_unsuccessful and dec.consecutive_unsuccessful_plans == 0
    assert s.status == CycleStatus.DATA_COLLECTION_REQUIRED and dec.next_step == NextStep.DATA_COLLECTION_PLAN_AVAILABLE
    # 2.0.0 (M1): P1 used its slot, so the next plan is the adapted P2 - and only with enough information to adapt it
    req = check_plan_request(s, "req_p2")
    assert not req.allowed and req.outcome == RequestOutcome.MISSING_INFORMATION_REQUIRED and req.data_collection_focus
    req = check_plan_request(s, "req_p2", adaptation_information_sufficient=True)
    assert req.allowed and req.plan_kind == PlanKind.ADAPTED_SECOND and req.data_collection_focus


def test_insufficient_data_in_the_adapted_plan_escalates_and_never_allows_a_third_plan(state):
    """2.0.0 (M1) replaced 'insufficient data in the adapted plan keeps the adapted attempt' (which allowed req_p3):
    P2 with insufficient data stops automatic generation - a plan-limit escalation - but is not a clinical failure."""
    s = start(state, "p1"); s, _ = finish(s, "p1", OutcomeResult.NOT_MET)
    s = start(s, "p2"); s, dec = finish(s, "p2", OutcomeResult.INSUFFICIENT_DATA)
    assert dec.consecutive_unsuccessful_plans == 1 and not dec.counted_as_unsuccessful
    assert [e.reason for e in s.open_escalations] == [EscalationReason.CYCLE_PLAN_LIMIT]
    assert dec.next_step == NextStep.MEDICAL_ESCALATION and s.plans_in_cycle == 2
    assert s.plan_history[-1].counted_as_unsuccessful is False                     # never recorded as a failure
    req = check_plan_request(s, "req_p3")
    assert not req.allowed and req.outcome == RequestOutcome.MEDICAL_FOLLOW_UP_REQUIRED


def test_poor_adherence_and_unchanged_glucose_are_separate_evaluations(state):
    s = start(state, "p1")
    s, dec = finish(s, "p1", OutcomeResult.NOT_MET, adh=AdherenceLevel.NO_EVIDENCE)
    rec = s.plan_history[-1]
    assert rec.outcome_result == OutcomeResult.NOT_MET and rec.counted_as_unsuccessful     # outcome judged on glucose
    assert rec.adherence_level == AdherenceLevel.NO_EVIDENCE                               # adherence stored separately
    assert dec.adaptation_hint == AdaptationHint.SIMPLIFY_TASKS                            # used only to adapt tasks
    assert "adherence" not in OutcomeEvaluation.model_fields                               # outcome has no adherence input


def test_good_adherence_with_unchanged_glucose_is_not_marked_non_adherent(state):
    s = start(state, "p1")
    s, dec = finish(s, "p1", OutcomeResult.NOT_MET, adh=AdherenceLevel.CONFIRMED)
    assert s.plan_history[-1].adherence_level == AdherenceLevel.CONFIRMED
    assert dec.adaptation_hint == AdaptationHint.KEEP_OR_PROGRESS
    assert dec.counted_as_unsuccessful


@pytest.mark.parametrize("result", [OutcomeResult.MET, OutcomeResult.INSUFFICIENT_DATA, OutcomeResult.NOT_EVALUATED])
def test_missing_adherence_evidence_alone_never_makes_a_plan_unsuccessful(state, result):
    s = start(state, "p1")
    s, dec = finish(s, "p1", result, adh=AdherenceLevel.NO_EVIDENCE)
    assert not dec.counted_as_unsuccessful and dec.consecutive_unsuccessful_plans == 0
    assert not s.plan_history[-1].counted_as_unsuccessful
    assert s.plan_history[-1].adherence_level == AdherenceLevel.NO_EVIDENCE


def test_adherence_never_changes_the_unsuccessful_count(state):
    counts = []
    for level in AdherenceLevel:
        s = start(new_cycle_state("pat1", T0), "p1")
        s, dec = finish(s, "p1", OutcomeResult.NOT_MET, adh=level)
        counts.append(dec.consecutive_unsuccessful_plans)
    assert counts == [1, 1, 1, 1]


def test_duplicate_plan_generation_is_prevented(state):
    s = start(state, "p1", req="req_A")
    replay = check_plan_request(s, "req_A")
    assert replay.outcome == RequestOutcome.DUPLICATE_REQUEST and replay.existing_plan_id == "p1"
    assert register_plan_start(s, plan_id="p1", request_id="req_A", kind=PlanKind.INITIAL,
                               duration=PlanDuration.SEVEN_DAYS, now=T0) is s            # idempotent, no change
    other = check_plan_request(s, "req_B")
    assert other.outcome == RequestOutcome.ACTIVE_PLAN_EXISTS and not other.allowed
    with pytest.raises(CycleError):
        register_plan_start(s, plan_id="p_dup", request_id="req_B", kind=PlanKind.INITIAL,
                            duration=PlanDuration.SEVEN_DAYS, now=T0)


def test_duplicate_escalation_alerts_are_prevented(state):
    s = start(state, "p1"); s, _ = finish(s, "p1", OutcomeResult.NOT_MET)
    s = start(s, "p2"); s, dec = finish(s, "p2", OutcomeResult.NOT_MET)
    esc_id = dec.escalation_id
    # re-applying the same evaluation does not escalate twice
    s2, again = finish(s, "p2", OutcomeResult.NOT_MET)
    assert again.duplicate and s2 is s and len(s.open_escalations) == 1
    # each recipient is alerted exactly once
    for r in (Recipient.DOCTOR, Recipient.CAREGIVER, Recipient.PATIENT):
        s, sent = record_alert_delivery(s, escalation_id=esc_id, recipient=r, success=True, now=T0)
        assert sent
    s3, sent_again = record_alert_delivery(s, escalation_id=esc_id, recipient=Recipient.DOCTOR, success=True, now=T0)
    assert not sent_again and s3 is s
    assert s.status == CycleStatus.AWAITING_MEDICAL_FOLLOW_UP and not pending_deliveries(s)


def test_repeated_critical_readings_in_one_episode_realert_unless_the_episode_is_verified(state):
    """M1 (Phase 1.1 audit): an episode continuation taken from a caller-supplied `previous` assessment is NOT proof,
    so it never suppresses alerts. The verified path (stored readings, no re-alert) is covered in
    test_gmp_safety_hardening_p11.py::test_m1_open_episode_duplicates_and_replays_are_still_suppressed."""
    s = start(state, "p1")
    a1 = assess(45, "r1")
    s, d1 = escalate(s, a1)
    a2 = assess(50, "r2", at=T0 + timedelta(minutes=15), previous=a1)     # still in the critical band
    assert not a2.starts_new_episode and a2.episode_id == a1.episode_id
    s, d2 = escalate(s, a2)
    assert not d2.duplicate and d2.escalation_id != d1.escalation_id
    assert {Recipient.DOCTOR, Recipient.CAREGIVER} <= set(d2.deliveries_to_send)
    keys = [d.dedupe_key for e in s.open_escalations for d in e.deliveries]
    assert len(keys) == len(set(keys))                                     # its own dedupe keys
    s2, d3 = escalate(s, a2)                                               # exact replay of r2: no-op
    assert d3.duplicate and d3.escalation_id == d2.escalation_id and s2 is s


@pytest.mark.parametrize("duration", list(PlanDuration))
def test_full_two_plan_cycle_for_each_duration(state, duration):
    s = start(state, "p1", duration); s, _ = finish(s, "p1", OutcomeResult.NOT_MET)
    s = start(s, "p2", duration); s, dec = finish(s, "p2", OutcomeResult.NOT_MET)
    assert dec.next_step == NextStep.MEDICAL_ESCALATION
    assert [r.duration for r in s.plan_history] == [duration, duration]


# ------------------------------------------------------------------------------------------ supporting rules
def test_success_resets_the_count_and_starts_a_new_cycle(state):
    s = start(state, "p1"); s, _ = finish(s, "p1", OutcomeResult.NOT_MET)
    cycle = s.cycle_id
    s = start(s, "p2"); s, dec = finish(s, "p2", OutcomeResult.MET)
    assert dec.consecutive_unsuccessful_plans == 0 and s.cycle_id != cycle
    assert check_plan_request(s, "req_p3").plan_kind == PlanKind.INITIAL


def test_only_a_doctor_can_close_an_escalation_and_restart_plans(state):
    s = start(state, "p1"); s, _ = finish(s, "p1", OutcomeResult.NOT_MET)
    s = start(s, "p2"); s, dec = finish(s, "p2", OutcomeResult.NOT_MET)
    with pytest.raises(CycleError):
        acknowledge_medical_follow_up(s, escalation_id=dec.escalation_id, actor_role="caregiver", actor_id="cg1",
                                      care_team=trusted_team(s.patient_id, CARE), now=T0)
    s = acknowledge_medical_follow_up(s, escalation_id=dec.escalation_id, actor_role="doctor", actor_id="doc1",
                                      care_team=trusted_team(s.patient_id, CARE), now=T0)
    assert s.status == CycleStatus.READY_FOR_INITIAL_PLAN and s.consecutive_unsuccessful_plans == 0
    assert s.escalation_history[-1].acknowledged_by == "doc1"
    assert check_plan_request(s, "req_new").plan_kind == PlanKind.INITIAL


def test_missing_caregiver_is_recorded_not_silently_skipped(state):
    no_cg = CareTeam(doctor_id="doc1")
    s = start(state, "p1"); s, _ = finish(s, "p1", OutcomeResult.NOT_MET, care=no_cg)
    s = start(s, "p2"); s, _ = finish(s, "p2", OutcomeResult.NOT_MET, care=no_cg)
    cg = next(d for d in s.open_escalations[0].deliveries if d.recipient == Recipient.CAREGIVER)
    assert cg.status == DeliveryStatus.NOT_APPLICABLE and "no active caregiver" in cg.detail


def test_failed_delivery_can_be_retried_but_not_duplicated(state):
    s = start(state, "p1"); s, _ = finish(s, "p1", OutcomeResult.NOT_MET)
    s = start(s, "p2"); s, dec = finish(s, "p2", OutcomeResult.NOT_MET)
    s, ok = record_alert_delivery(s, escalation_id=dec.escalation_id, recipient=Recipient.DOCTOR, success=False, now=T0)
    assert not ok and any(d.recipient == Recipient.DOCTOR for _, d in pending_deliveries(s))
    s, ok = record_alert_delivery(s, escalation_id=dec.escalation_id, recipient=Recipient.DOCTOR, success=True, now=T0)
    assert ok
    _, again = record_alert_delivery(s, escalation_id=dec.escalation_id, recipient=Recipient.DOCTOR, success=True, now=T0)
    assert not again


def test_normal_and_old_readings_do_not_trigger_critical_escalation(state):
    assert assess(140).classification == ReadingClass.NORMAL
    old = assess(45, now=T0 + timedelta(hours=5))                  # older than the configured 60 min
    assert old.classification == ReadingClass.CRITICAL and old.too_old_to_notify and old.flag.status == "recorded_late"
    with pytest.raises(CycleError, match="older than"):
        escalate(state, old, now=T0 + timedelta(hours=5))


def test_state_revision_increases_for_storage_compare_and_set(state):
    s1 = start(state, "p1")
    assert s1.revision == state.revision + 1
