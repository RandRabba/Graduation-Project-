"""Approved behaviour: abnormal-but-not-critical readings vs critical readings."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.gmp.contracts.common import PlanDuration, Recipient
from app.gmp.contracts.cycle import (CareTeam, CycleError, CycleStatus, DeliveryStatus, ReadingClass, RecentReading,
                               check_plan_request, classify_reading, new_cycle_state, record_alert_delivery,
                               record_critical_event, _apply_plan_evaluation, register_plan_start)
from app.gmp.contracts.common import DataStatus
from app.gmp.contracts.plan import (AdherenceEvaluation, AdherenceLevel, OutcomeCheck, OutcomeEvaluation, OutcomeResult)
from app.gmp.contracts.safety_config import ClinicalSafetyConfig, DeliveryChannel, load_config
from gmp_trust_helpers import plan_for, trusted_team

T0 = datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc)
CARE = CareTeam(doctor_id="doc1", caregiver_id="cg1", caregiver_link_active=True)
CONFIG = load_config()
RAW = json.loads(CONFIG.model_dump_json())
TEAM = {Recipient.DOCTOR, Recipient.CAREGIVER}


def assess(value, rid="r1", at=T0, previous=None, config=CONFIG, recent=()):
    return classify_reading(reading_id=rid, value_mg_dl=value, taken_at=at, config=config, now=at,
                            previous=previous, recent=list(recent))


def escalate(state, a):
    rule = next(r for r in CONFIG.safety_rules if r.rule_id == a.rule_id)
    return record_critical_event(state, assessment=a, rule=rule, care_team=trusted_team(state.patient_id, CARE),
                                 now=a.taken_at)


def active_plan(state, plan_id="p1"):
    d = check_plan_request(state, f"req_{plan_id}")
    return register_plan_start(state, plan_id=plan_id, request_id=f"req_{plan_id}", kind=d.plan_kind,
                               duration=PlanDuration.ONE_MONTH, now=T0)


def fail(state, plan_id):
    out = OutcomeEvaluation(evaluated_at=T0, result=OutcomeResult.NOT_MET, checks=[
        OutcomeCheck(outcome_id="o", observed_value=50, expected_met=False, data_status=DataStatus.SUFFICIENT)])
    adh = AdherenceEvaluation(evaluated_at=T0, level=AdherenceLevel.CONFIRMED, tasks_due=1, confirmed=1, partial=0,
                              no_evidence=0, unknown=0)
    return _apply_plan_evaluation(state, plan_id=plan_id, outcome=out, adherence=adh,
                                  care_team=trusted_team(state.patient_id, CARE), now=T0,
                                  plan=plan_for(state, plan_id, "o"))[0]


# ------------------------------------------------------------------------------------------ 1. abnormal readings
@pytest.mark.parametrize("value", [65, 200])
def test_abnormal_reading_is_recorded_and_monitored_without_intervention_alert(value):
    s = active_plan(new_cycle_state("pat1", T0))
    a = assess(value)
    assert a.classification == ReadingClass.ABNORMAL
    assert a.flag.severity == "warning" and a.flag.status == "monitoring"       # recorded for monitoring
    with pytest.raises(CycleError, match="abnormal readings are recorded and monitored"):
        escalate(s, a)
    assert s.status == CycleStatus.PLAN_ACTIVE and not s.open_escalations       # plan continues, nobody paged


def test_abnormal_rules_notify_only_the_patient_through_the_existing_alert_service():
    for r in CONFIG.safety_rules:
        if r.kind.value == "abnormal_glucose_event":
            assert set(r.notify) == {Recipient.PATIENT}
            assert r.delivery_channels[Recipient.PATIENT] == DeliveryChannel.EXISTING_ALERT_SERVICE


@pytest.mark.parametrize("value,expected", [
    (53, ReadingClass.CRITICAL), (54, ReadingClass.ABNORMAL), (69, ReadingClass.ABNORMAL), (70, ReadingClass.NORMAL),
    (180, ReadingClass.NORMAL), (181, ReadingClass.ABNORMAL), (250, ReadingClass.ABNORMAL), (251, ReadingClass.CRITICAL)])
def test_band_boundaries_match_the_existing_app(value, expected):
    # same bands as backend/app/alerts_service.level_of: <54 veryLow, <70 low, <=180 inRange, <=250 high, >250 veryHigh
    assert assess(value).classification == expected


# ------------------------------------------------------------------------------------------ 2. critical readings
def _stage_states():
    first = active_plan(new_cycle_state("pat1", T0), "p1")
    adapted = active_plan(fail(active_plan(new_cycle_state("pat1", T0), "p1"), "p1"), "p2")
    no_plan = new_cycle_state("pat1", T0)
    s = fail(active_plan(fail(active_plan(new_cycle_state("pat1", T0), "p1"), "p1"), "p2"), "p2")
    esc = s.open_escalations[0]
    for d in esc.deliveries:
        s, _ = record_alert_delivery(s, escalation_id=esc.escalation_id, recipient=d.recipient, success=True, now=T0,
                                     external_alert_id="al_x")
    assert s.status == CycleStatus.AWAITING_MEDICAL_FOLLOW_UP
    return {"first_plan": first, "adapted_second_plan": adapted, "no_plan": no_plan, "awaiting_follow_up": s}


@pytest.mark.parametrize("stage", ["first_plan", "adapted_second_plan", "no_plan", "awaiting_follow_up"])
@pytest.mark.parametrize("value", [40, 320])
def test_critical_reading_alerts_doctor_and_caregiver_immediately_at_every_stage(stage, value):
    s = _stage_states()[stage]
    n_before = len(s.open_escalations)
    s2, dec = escalate(s, assess(value, "r_crit"))
    assert not dec.duplicate and TEAM <= set(dec.deliveries_to_send)
    assert len(s2.open_escalations) == n_before + 1
    assert s2.status == CycleStatus.ESCALATION_REQUIRED and s2.active_plan_id is None


def test_new_critical_episode_alerts_again_even_if_previous_one_is_unacknowledged():
    s = new_cycle_state("pat1", T0)
    a1 = assess(45, "r1"); s, d1 = escalate(s, a1)
    a2 = assess(120, "r2", at=T0 + timedelta(hours=1), previous=a1)            # glucose recovered
    assert a2.classification == ReadingClass.NORMAL
    a3 = assess(47, "r3", at=T0 + timedelta(days=3), previous=a2)             # new low days later
    assert a3.starts_new_episode and a3.episode_id != a1.episode_id
    s, d3 = escalate(s, a3)
    assert not d3.duplicate and d3.escalation_id != d1.escalation_id and len(s.open_escalations) == 2


def test_replaying_the_same_critical_reading_does_not_duplicate_alerts():
    s = new_cycle_state("pat1", T0)
    a = assess(40, "r1")
    s, d1 = escalate(s, a)
    s2, d2 = escalate(s, a)
    assert d2.duplicate and d2.deliveries_to_send == [] and s2 is s


def test_patient_and_caregiver_reuse_the_existing_alert_service():
    s, dec = escalate(new_cycle_state("pat1", T0), assess(40, "r1"))
    ch = {d.recipient: d.channel for d in s.open_escalations[0].deliveries}
    assert ch == {Recipient.PATIENT: DeliveryChannel.EXISTING_ALERT_SERVICE,
                  Recipient.CAREGIVER: DeliveryChannel.EXISTING_ALERT_SERVICE,
                  Recipient.DOCTOR: DeliveryChannel.PLAN_ESCALATION}
    with pytest.raises(CycleError, match="link the alert id"):              # must link, never send a second alert
        record_alert_delivery(s, escalation_id=dec.escalation_id, recipient=Recipient.CAREGIVER, success=True, now=T0)
    s, ok = record_alert_delivery(s, escalation_id=dec.escalation_id, recipient=Recipient.CAREGIVER, success=True,
                                  now=T0, external_alert_id="alert_123")
    assert ok
    cg = next(d for d in s.open_escalations[0].deliveries if d.recipient == Recipient.CAREGIVER)
    assert cg.status == DeliveryStatus.SENT and cg.external_alert_id == "alert_123"
    _, again = record_alert_delivery(s, escalation_id=dec.escalation_id, recipient=Recipient.CAREGIVER, success=True,
                                     now=T0, external_alert_id="alert_456")
    assert not again


# ------------------------------------------------------------------------------------------ 3. configurable, not invented
def _cfg(mutate):
    raw = json.loads(json.dumps(RAW))
    mutate(raw)
    return ClinicalSafetyConfig.model_validate(raw)


def test_config_rejects_abnormal_rules_that_page_the_care_team():
    def m(raw):
        r = raw["safety_rules"][2]
        r["notify"].append("doctor"); r["notify_status"]["doctor"] = "business_rule"
        r["delivery_channels"]["doctor"] = "plan_escalation"
    with pytest.raises(ValidationError, match="must not alert the doctor"):
        _cfg(m)


def test_config_rejects_critical_rules_without_doctor_and_caregiver():
    def m(raw):
        r = raw["safety_rules"][0]
        r["notify"].remove("caregiver"); del r["notify_status"]["caregiver"]; del r["delivery_channels"]["caregiver"]
    with pytest.raises(ValidationError, match="BOTH the doctor and the caregiver"):
        _cfg(m)


def test_config_rejects_critical_rules_that_only_monitor():
    with pytest.raises(ValidationError, match="escalate immediately"):
        _cfg(lambda raw: raw["safety_rules"][0].update(action="record_and_monitor"))


def test_unconfigured_critical_threshold_never_downgrades_a_reading():
    def m(raw):
        raw["thresholds"]["glucose_critical_low_mg_dl"].update(value=None, status="not_configured")
    cfg = _cfg(m)
    a = assess(40, config=cfg)
    assert a.classification == ReadingClass.UNCLASSIFIED and "critical_low_reading" in a.rules_not_configured
    assert assess(320, config=cfg).classification == ReadingClass.CRITICAL     # configured rules still work


def test_multi_reading_conditions_are_configurable():
    def m(raw):
        for key, val in [("persistent_high_min_occurrences", 3), ("persistent_high_window_minutes", 60)]:
            raw["thresholds"][key].update(value=val, status="clinically_approved", approved_by="TEST ONLY",
                                          approved_on="2026-11-17", source="test fixture - not a real clinical value")
        raw["safety_rules"].insert(2, {**raw["safety_rules"][1], "rule_id": "test_persistent_high", "priority": 3,
                                       "threshold_ref": "glucose_high_mg_dl",
                                       "min_occurrences_ref": "persistent_high_min_occurrences",
                                       "within_minutes_ref": "persistent_high_window_minutes"})
    cfg = _cfg(m)
    recent = [RecentReading(reading_id="a", taken_at=T0 - timedelta(minutes=40), value_mg_dl=200),
              RecentReading(reading_id="b", taken_at=T0 - timedelta(minutes=20), value_mg_dl=205)]
    assert assess(210, config=cfg, recent=recent).rule_id == "test_persistent_high"            # 3 within 60 min
    assert assess(210, config=cfg, recent=recent[1:]).classification == ReadingClass.ABNORMAL  # only 2
    # the shipped config leaves these conditions unconfigured, so no such rule runs
    assert CONFIG.thresholds["persistent_high_min_occurrences"].value is None
