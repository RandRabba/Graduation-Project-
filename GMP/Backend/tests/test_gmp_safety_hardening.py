"""GMP Safety Hardening - Phase 1 (audit findings C1-C4, reading validation, doctor authorization, trusted rules).

These tests cover software defects only. They do not set or change any clinical value: every threshold used here is
read from the shipped configuration, and the text tests use no medication names beyond the audit's bypass examples.
"""
import copy
import math
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.gmp.contracts.common import DataStatus, PlanDuration, Recipient
from app.gmp.contracts.cycle import (CareTeam, CycleError, InvalidReading, ReadingClass, RecentReading,
                                     FUTURE_READING_TOLERANCE, acknowledge_medical_follow_up, check_plan_request,
                                     classify_reading, new_cycle_state, record_critical_event, _apply_plan_evaluation,
                                     register_plan_start)
from app.gmp.contracts.examples import DISCLAIMER, example_plan
from app.gmp.contracts.plan import (ExpectedOutcome, OutcomeCheck, OutcomeEvaluation, OutcomeResult, Plan, Task,
                                    check_outcome_against_plan)
from app.gmp.contracts.safety_config import (ClinicalSafetyConfig, DeliveryChannel, RuleAction, load_config,
                                             trusted_config)
from app.gmp.contracts.text_safety import STANDARD_DISCLAIMER, screen
from app.gmp.contracts.safety_config import UntrustedConfiguration
from gmp_trust_helpers import plan_for, trusted_team

T0 = datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc)
CARE = CareTeam(doctor_id="doc1", caregiver_id="cg1", caregiver_link_active=True)
CONFIG = load_config()
RULES = {r.rule_id: r for r in CONFIG.safety_rules}
TH = {k: v.value for k, v in CONFIG.thresholds.items()}          # shipped values - never changed here
END = datetime(2026, 11, 25, tzinfo=timezone.utc)


def check(oid, met, status=DataStatus.SUFFICIENT, value=1.0):
    return OutcomeCheck(outcome_id=oid, observed_value=value if met is not None else None, expected_met=met,
                        data_status=status)


def evaluation(result, checks):
    """2.0.0: an outcome evaluation is a separate record (no longer embedded in the immutable plan). It is checked
    against the plan by check_outcome_against_plan - exactly what the evaluation transition (_apply_plan_evaluation)
    calls - so every guarantee below is asserted on that function."""
    return OutcomeEvaluation(evaluated_at=END, result=result, checks=checks)


def seven_day_plan():
    return example_plan(PlanDuration.SEVEN_DAYS)


# ================================================================== 1. outcome evaluation integrity (C3, C4)
def test_plan_accepts_evaluations_of_its_own_success_criterion():
    for result, checks in [("met", [check("o_post_meal", True)]), ("not_met", [check("o_post_meal", False)]),
                           ("insufficient_data", [check("o_post_meal", None, DataStatus.INSUFFICIENT)]),
                           ("insufficient_data", []), ("not_evaluated", [])]:
        check_outcome_against_plan(seven_day_plan(), evaluation(result, checks))


@pytest.mark.parametrize("result,met", [("not_met", False), ("met", True)])
def test_c3_model_prediction_cannot_be_scored_through_the_evaluation(result, met):
    with pytest.raises(ValueError, match="not a success criterion"):
        check_outcome_against_plan(seven_day_plan(), evaluation(result, [check("o_pred_breakfast", met)]))


def test_c3_unknown_outcome_id_is_rejected():
    with pytest.raises(ValueError, match="unknown outcome"):
        check_outcome_against_plan(seven_day_plan(), evaluation("not_met", [check("no_such_outcome", False)]))


def test_c3_model_prediction_cannot_reuse_a_success_criterion_id():
    data = seven_day_plan().model_dump()
    data["expected_outcomes"][1]["outcome_id"] = "o_post_meal"          # the model prediction takes the same id
    with pytest.raises(ValidationError, match="outcome_id values must be unique"):
        Plan.model_validate(data)


def test_c3_success_criterion_cannot_be_backed_by_a_model_indirectly():
    data = example_plan(PlanDuration.SEVEN_DAYS).model_dump()["expected_outcomes"][0]   # an expected_trend
    data["basis"]["model_id"] = "glucose_2h@phase6"
    with pytest.raises(ValidationError, match="cannot be based on a model"):
        ExpectedOutcome.model_validate(data)
    data["basis"]["model_id"] = None
    data["basis"]["model_validation_status"] = "synthetic data only"
    with pytest.raises(ValidationError, match="cannot be based on a model"):
        ExpectedOutcome.model_validate(data)


def test_c3_review_only_items_cannot_be_scored():
    plan = example_plan(PlanDuration.THREE_MONTHS)
    with pytest.raises(ValueError, match="not a success criterion"):
        check_outcome_against_plan(plan, evaluation("not_met", [check("o_hba1c_review", False)]))


def test_c3_met_must_cover_every_success_criterion():
    data = seven_day_plan().model_dump()
    second = copy.deepcopy(data["expected_outcomes"][0])
    second.update(outcome_id="o_second", metric="mean_fasting_glucose_mg_dl")
    data["expected_outcomes"].append(second)
    plan = Plan.model_validate(data)
    with pytest.raises(ValueError, match="every success criterion"):
        check_outcome_against_plan(plan, evaluation("met", [check("o_post_meal", True)]))
    check_outcome_against_plan(plan, evaluation("met", [check("o_post_meal", True), check("o_second", True)]))


@pytest.mark.parametrize("result,checks,message", [
    ("met", [], "every success check to be met"),
    ("met", [check("o", None, DataStatus.INSUFFICIENT)], "every success check to be met"),
    ("met", [check("o", True), check("p", None, DataStatus.INSUFFICIENT)], "every success check to be met"),
    ("insufficient_data", [check("o", False)], "cannot contain a failed check"),
    ("insufficient_data", [check("o", True)], "at least one check without sufficient data"),
    ("not_evaluated", [check("o", True)], "cannot contain met / not-met verdicts"),
])
def test_c4_result_must_match_its_checks(result, checks, message):
    with pytest.raises(ValidationError, match=message):
        OutcomeEvaluation(evaluated_at=END, result=result, checks=checks)


@pytest.mark.parametrize("status", [DataStatus.INSUFFICIENT, DataStatus.LIMITED, DataStatus.NOT_AVAILABLE,
                                    DataStatus.UNASSESSED])
def test_c4_a_verdict_requires_sufficient_data(status):
    with pytest.raises(ValidationError, match="requires data_status 'sufficient'"):
        OutcomeCheck(outcome_id="o", observed_value=1.0, expected_met=False, data_status=status)
    OutcomeCheck(outcome_id="o", observed_value=None, expected_met=None, data_status=status)     # no verdict: fine


def test_c4_not_met_with_insufficient_data_is_rejected():
    with pytest.raises(ValidationError):
        OutcomeEvaluation(evaluated_at=END, result="not_met", checks=[
            {"outcome_id": "o", "observed_value": None, "expected_met": False, "data_status": "insufficient"}])


@pytest.mark.parametrize("value", [None, math.nan, math.inf])
def test_c4_a_verdict_requires_a_finite_observed_value(value):
    with pytest.raises(ValidationError):
        OutcomeCheck(outcome_id="o", observed_value=value, expected_met=True, data_status=DataStatus.SUFFICIENT)


def test_c4_an_outcome_is_checked_only_once():
    with pytest.raises(ValidationError, match="only once"):
        OutcomeEvaluation(evaluated_at=END, result="not_met", checks=[check("o", False), check("o", True)])


def _active_state(plan_id):
    s = new_cycle_state(example_plan(PlanDuration.SEVEN_DAYS).patient_id, T0)
    d = check_plan_request(s, "req")
    return register_plan_start(s, plan_id=plan_id, request_id="req", kind=d.plan_kind,
                               duration=PlanDuration.SEVEN_DAYS, now=T0)


def test_record_plan_evaluation_checks_the_outcome_against_the_plan():
    s = _active_state(example_plan(PlanDuration.SEVEN_DAYS).plan_id)
    plan = plan_for(s, s.active_plan_id)              # Phase 1.1: the plan must belong to the evaluated cycle
    bad = OutcomeEvaluation(evaluated_at=END, result="not_met", checks=[check("o_pred_breakfast", False)])
    with pytest.raises(CycleError, match="not a success criterion"):
        _apply_plan_evaluation(s, plan_id=plan.plan_id, outcome=bad, adherence=None, care_team=trusted_team(s.patient_id, CARE), now=END, plan=plan)
    unknown = OutcomeEvaluation(evaluated_at=END, result="not_met", checks=[check("ghost", False)])
    with pytest.raises(CycleError, match="unknown outcome"):
        _apply_plan_evaluation(s, plan_id=plan.plan_id, outcome=unknown, adherence=None, care_team=trusted_team(s.patient_id, CARE), now=END, plan=plan)
    with pytest.raises(CycleError, match="does not match"):
        _apply_plan_evaluation(s, plan_id="other_plan", outcome=unknown, adherence=None, care_team=trusted_team(s.patient_id, CARE), now=END, plan=plan)
    good = OutcomeEvaluation(evaluated_at=END, result="not_met", checks=[check("o_post_meal", False)])
    new, dec = _apply_plan_evaluation(s, plan_id=plan.plan_id, outcome=good, adherence=None, care_team=trusted_team(s.patient_id, CARE), now=END,
                                      plan=plan)
    assert dec.counted_as_unsuccessful and new.consecutive_unsuccessful_plans == 1


def test_record_plan_evaluation_revalidates_unvalidated_outcomes():
    s = _active_state("p1")
    forged = OutcomeEvaluation.model_construct(evaluated_at=END, result=OutcomeResult.MET, checks=[], reason_codes=[])
    with pytest.raises(CycleError, match="inconsistent outcome evaluation"):
        _apply_plan_evaluation(s, plan_id="p1", outcome=forged, adherence=None, care_team=trusted_team(s.patient_id, CARE),
                               now=END, plan=plan_for(s, "p1"))


def test_check_outcome_against_plan_is_usable_directly():
    plan = example_plan(PlanDuration.SEVEN_DAYS)
    check_outcome_against_plan(plan, OutcomeEvaluation(evaluated_at=END, result="met", checks=[check("o_post_meal", True)]))
    with pytest.raises(ValueError):
        check_outcome_against_plan(plan, OutcomeEvaluation(evaluated_at=END, result="met",
                                                           checks=[check("o_pred_breakfast", True)]))


# ================================================================== 2. glucose reading validation
def classify(value, at=T0, now=None, config=CONFIG, recent=(), rid="r1"):
    return classify_reading(reading_id=rid, value_mg_dl=value, taken_at=at, config=config, now=now or at, recent=recent)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, -0.1, -5, -1000, "120", None, True, False, [120]])
def test_invalid_values_are_rejected_never_classified(value):
    with pytest.raises(InvalidReading):
        classify(value)


def test_nan_is_never_normal():
    with pytest.raises(InvalidReading):
        classify(float("nan"))
    with pytest.raises(InvalidReading):
        classify(float("-nan"))


@pytest.mark.parametrize("value,expected", [
    (0, ReadingClass.CRITICAL), (TH["glucose_critical_low_mg_dl"] - 0.1, ReadingClass.CRITICAL),
    (TH["glucose_critical_low_mg_dl"], ReadingClass.ABNORMAL), (TH["glucose_low_mg_dl"] - 0.1, ReadingClass.ABNORMAL),
    (TH["glucose_low_mg_dl"], ReadingClass.NORMAL), (TH["glucose_high_mg_dl"], ReadingClass.NORMAL),
    (TH["glucose_high_mg_dl"] + 0.1, ReadingClass.ABNORMAL), (TH["glucose_critical_high_mg_dl"], ReadingClass.ABNORMAL),
    (TH["glucose_critical_high_mg_dl"] + 0.1, ReadingClass.CRITICAL), (5000, ReadingClass.CRITICAL),
])
def test_boundaries_follow_the_unchanged_configured_thresholds(value, expected):
    assert classify(value).classification == expected


def test_shipped_thresholds_are_unchanged():
    assert (TH["glucose_critical_low_mg_dl"], TH["glucose_low_mg_dl"], TH["glucose_high_mg_dl"],
            TH["glucose_critical_high_mg_dl"], TH["critical_alert_max_reading_age_minutes"]) == (54, 70, 180, 250, 60)


def test_future_timestamps_beyond_the_backend_tolerance_are_rejected():
    with pytest.raises(InvalidReading, match="future"):
        classify(40, at=T0 + FUTURE_READING_TOLERANCE + timedelta(seconds=1), now=T0)
    with pytest.raises(InvalidReading, match="future"):
        classify(120, at=T0 + timedelta(days=365), now=T0)


def test_small_clock_skew_is_tolerated_and_never_makes_a_reading_old():
    a = classify(40, at=T0 + FUTURE_READING_TOLERANCE, now=T0)
    assert a.classification == ReadingClass.CRITICAL and not a.too_old_to_notify


def test_future_tolerance_matches_the_backend_reading_endpoint():
    from app.routers.glucose import ReadingIn
    assert FUTURE_READING_TOLERANCE == timedelta(minutes=5)
    now = datetime.now(timezone.utc)
    ReadingIn(value=120, timestamp=now + FUTURE_READING_TOLERANCE - timedelta(seconds=30))
    with pytest.raises(ValidationError):
        ReadingIn(value=120, timestamp=now + FUTURE_READING_TOLERANCE + timedelta(seconds=30))


def test_naive_datetimes_are_rejected():
    with pytest.raises(InvalidReading, match="timezone-aware"):
        classify(40, at=datetime(2026, 11, 18, 8, 0), now=T0)
    with pytest.raises(InvalidReading, match="timezone-aware"):
        classify_reading(reading_id="r", value_mg_dl=40, taken_at=T0, config=CONFIG, now=datetime(2026, 11, 18, 8, 0))


@pytest.mark.parametrize("value", [math.nan, math.inf, -1])
def test_invalid_recent_readings_are_rejected(value):
    with pytest.raises(ValidationError):
        RecentReading(reading_id="x", taken_at=T0, value_mg_dl=value)
    forged = RecentReading.model_construct(reading_id="x", taken_at=T0, value_mg_dl=value)
    with pytest.raises(InvalidReading):
        classify(120, recent=[forged])


def _cfg(mutate):
    raw = CONFIG.model_dump(mode="json")
    mutate(raw)
    return ClinicalSafetyConfig.model_validate(raw)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_thresholds_are_not_usable(bad):
    with pytest.raises(ValidationError, match="finite"):
        _cfg(lambda raw: raw["thresholds"]["glucose_critical_low_mg_dl"].update(value=bad))


def test_unconfigured_abnormal_threshold_never_reports_normal():
    cfg = _cfg(lambda raw: raw["thresholds"]["glucose_low_mg_dl"].update(value=None, status="not_configured"))
    for value in (65, 120):
        a = classify(value, config=cfg)
        assert a.classification == ReadingClass.UNCLASSIFIED and "abnormal_low_reading" in a.rules_not_configured
    assert classify(40, config=cfg).classification == ReadingClass.CRITICAL        # configured rules still work


def test_a_config_without_critical_rules_never_reports_normal():
    # Phase 1.1: removing trusted rules is a weakening, so such a config is now refused outright (still never normal)
    cfg = _cfg(lambda raw: raw.update(safety_rules=[r for r in raw["safety_rules"]
                                                    if r["kind"] != "critical_glucose_event"]))
    for value in (40, 120):
        with pytest.raises(UntrustedConfiguration, match="trusted rule"):
            classify(value, config=cfg)


def test_a_config_weakened_without_validation_is_refused():
    weak_rule = CONFIG.safety_rules[0].model_copy(update={"notify": [Recipient.PATIENT]})
    weak = CONFIG.model_copy(update={"safety_rules": [weak_rule, *CONFIG.safety_rules[1:]]})
    with pytest.raises(ValidationError):
        classify(40, config=weak)


# ================================================================== 3. doctor authorization
@pytest.fixture
def escalated():
    s = new_cycle_state("pat1", T0)
    a = classify(40, rid="r1")
    s, dec = record_critical_event(s, assessment=a, rule=RULES[a.rule_id], care_team=trusted_team("pat1", CARE), now=T0)
    return s, dec.escalation_id


def ack(state, esc_id, role="doctor", actor="doc1", care=CARE):
    team = trusted_team(state.patient_id, care) if isinstance(care, CareTeam) else care   # resolved from stored records
    return acknowledge_medical_follow_up(state, escalation_id=esc_id, actor_role=role, actor_id=actor,
                                         care_team=team, now=T0 + timedelta(hours=1))


def test_assigned_doctor_can_acknowledge(escalated):
    s, esc = escalated
    s2 = ack(s, esc)
    assert not s2.open_escalations and s2.escalation_history[-1].acknowledged_by == "doc1"


def test_unrelated_doctor_is_rejected(escalated):
    s, esc = escalated
    with pytest.raises(CycleError, match="assigned doctor"):
        ack(s, esc, actor="another_doctor")


def test_patient_without_assigned_doctor_cannot_be_acknowledged_by_any_doctor(escalated):
    s, esc = escalated
    for care in (CareTeam(), CareTeam(doctor_id="", caregiver_id="cg1", caregiver_link_active=True)):
        with pytest.raises(CycleError, match="no assigned doctor"):
            ack(s, esc, care=care)


@pytest.mark.parametrize("role,actor", [("caregiver", "doc1"), ("patient", "doc1"), ("Doctor", "doc1"), ("", "doc1"),
                                        ("doctor", ""), ("doctor", "   "), ("doctor", None), ("doctor", 123)])
def test_invalid_actors_are_rejected(escalated, role, actor):
    s, esc = escalated
    with pytest.raises(CycleError):
        ack(s, esc, role=role, actor=actor)


def test_care_team_is_required(escalated):
    s, esc = escalated
    with pytest.raises(CycleError, match="care team must be resolved"):
        ack(s, esc, care=None)
    with pytest.raises(TypeError):
        acknowledge_medical_follow_up(s, escalation_id=esc, actor_role="doctor", actor_id="doc1", now=T0)


def test_unknown_or_foreign_escalations_are_rejected(escalated):
    s, esc = escalated
    with pytest.raises(CycleError, match="no open escalation"):
        ack(s, "esc_unknown")
    other = new_cycle_state("pat2", T0)               # another patient's state carrying pat1's escalation
    foreign = other.model_copy(update={"status": s.status, "open_escalations": s.open_escalations})
    with pytest.raises(CycleError, match="does not belong"):
        ack(foreign, esc)


def test_escalation_policy_is_unchanged_for_the_assigned_doctor():
    s = new_cycle_state("pat1", T0)
    for pid in ("p1", "p2"):
        d = check_plan_request(s, f"req_{pid}")
        s = register_plan_start(s, plan_id=pid, request_id=f"req_{pid}", kind=d.plan_kind,
                                duration=PlanDuration.SEVEN_DAYS, now=T0)
        s, dec = _apply_plan_evaluation(s, plan_id=pid, care_team=trusted_team(s.patient_id, CARE), now=T0,
                                        adherence=None, plan=plan_for(s, pid, "o"),
                                        outcome=OutcomeEvaluation(evaluated_at=T0, result="not_met",
                                                                  checks=[check("o", False)]))
    s = ack(s, dec.escalation_id)
    assert s.consecutive_unsuccessful_plans == 0 and s.cycle_number == 2


# ================================================================== 4. trusted safety rules
def test_critical_event_without_a_rule_uses_the_trusted_configuration():
    a = classify(40)
    s, dec = record_critical_event(new_cycle_state("pat1", T0), assessment=a, care_team=trusted_team("pat1", CARE), now=T0)
    assert set(dec.deliveries_to_send) == {Recipient.PATIENT, Recipient.CAREGIVER, Recipient.DOCTOR}


@pytest.mark.parametrize("update", [
    {"notify": [Recipient.PATIENT]},
    {"notify": [Recipient.PATIENT, Recipient.CAREGIVER]},
    {"delivery_channels": {r: DeliveryChannel.EXISTING_ALERT_SERVICE for r in Recipient}},
    {"max_reading_age_ref": None},
    {"action": RuleAction.RECORD_AND_MONITOR},
    {"severity": "warning"},
])
def test_modified_rules_cannot_weaken_escalation(update):
    a = classify(40)
    weak = RULES[a.rule_id].model_copy(update=update)
    with pytest.raises(CycleError, match="differs from the trusted"):
        record_critical_event(new_cycle_state("pat1", T0), assessment=a, rule=weak, care_team=trusted_team("pat1", CARE), now=T0)


def test_rules_outside_the_trusted_configuration_are_refused():
    a = classify(40).model_copy(update={"rule_id": "made_up_rule"})
    with pytest.raises(CycleError, match="not part of the trusted"):
        record_critical_event(new_cycle_state("pat1", T0), assessment=a, care_team=trusted_team("pat1", CARE), now=T0)


def test_forged_assessment_cannot_suppress_or_invent_escalation():
    fresh = classify(40)
    hidden = fresh.model_copy(update={"too_old_to_notify": True})     # claims "too old" although it is fresh
    s, dec = record_critical_event(new_cycle_state("pat1", T0), assessment=hidden, care_team=trusted_team("pat1", CARE), now=T0)
    assert Recipient.DOCTOR in dec.deliveries_to_send and Recipient.CAREGIVER in dec.deliveries_to_send
    stale = fresh.model_copy(update={"too_old_to_notify": False})     # claims "fresh" although it is old
    with pytest.raises(CycleError, match="older than"):
        record_critical_event(new_cycle_state("pat1", T0), assessment=stale, care_team=trusted_team("pat1", CARE), now=T0 + timedelta(hours=5))
    in_range = fresh.model_copy(update={"value_mg_dl": 120.0})
    with pytest.raises(CycleError, match="does not meet trusted rule"):
        record_critical_event(new_cycle_state("pat1", T0), assessment=in_range, care_team=trusted_team("pat1", CARE), now=T0)
    no_flag = fresh.model_copy(update={"flag": None})
    with pytest.raises(CycleError, match="safety flag"):
        record_critical_event(new_cycle_state("pat1", T0), assessment=no_flag, care_team=trusted_team("pat1", CARE), now=T0)
    nan = fresh.model_copy(update={"value_mg_dl": math.nan})
    with pytest.raises((CycleError, InvalidReading)):
        record_critical_event(new_cycle_state("pat1", T0), assessment=nan, care_team=trusted_team("pat1", CARE), now=T0)


def test_custom_config_rules_cannot_be_escalated_with_their_own_recipients():
    # An extra critical rule may only run AFTER the trusted critical rules (Phase 1.1 audit); here it catches a
    # reading the trusted rules treat as abnormal, so classification is stricter - but it still cannot escalate.
    cfg = _cfg(lambda raw: raw["safety_rules"].insert(2, {**raw["safety_rules"][0], "rule_id": "custom_critical",
                                                          "priority": 3, "threshold_ref": "glucose_low_mg_dl"}))
    a = classify(65, config=cfg)
    assert a.rule_id == "custom_critical"
    with pytest.raises(CycleError, match="not part of the trusted"):
        record_critical_event(new_cycle_state("pat1", T0), assessment=a, rule=cfg.safety_rules[2],
                              care_team=trusted_team("pat1", CARE), now=T0)


def test_trusted_config_cannot_be_modified_through_a_shared_instance():
    first = trusted_config()
    first.safety_rules[0].__dict__["notify"] = [Recipient.PATIENT]         # tamper with a returned copy
    assert set(trusted_config().safety_rules[0].notify) == {Recipient.PATIENT, Recipient.CAREGIVER, Recipient.DOCTOR}


# ================================================================== 5. medication / treatment text
AUDIT_BYPASSES = ["Take 2 extra units before dinner", "Double your insulin if high", "Skip your metformin today",
                  "Inject more insulin after meals", "Stop your meds", "Take one less tablet", "Bolus 4u for pizza",
                  "Reduce your basal", "Take half your gliclazide", "Adjust your Lantus"]
ARABIC_BYPASSES = ["زد جرعة الإنسولين", "ضاعف الإنسولين إذا ارتفع السكر", "توقف عن تناول الميتفورمين",
                   "خذ ٤ وحدات قبل العشاء", "خذ 4 وحدات قبل العشاء", "قلّل دواء السكري", "تخطَّ دواءك اليوم",
                   "خذ نصف قرص", "أوقف العلاج", "احقن قبل الأكل", "غيّر جرعتك"]
OBFUSCATED = ["DOUBLE YOUR INSULIN", "Double your in​sulin", "Ｄｏｕｂｌｅ ｙｏｕｒ ｉｎｓｕｌｉｎ", "Take 2 units",
              "Stop   your\tmeds", "الإنـــسولين"]


@pytest.mark.parametrize("text", AUDIT_BYPASSES + ARABIC_BYPASSES + OBFUSCATED)
def test_c1_audit_bypass_examples_are_rejected_in_task_titles(text):
    data = example_plan(PlanDuration.SEVEN_DAYS).model_dump()
    data["tasks"][0]["title"] = text
    with pytest.raises(ValidationError, match="not allowed"):
        Plan.model_validate(data)


def _set(path):
    def apply(data, text):
        target = data
        for key in path[:-1]:
            target = target[key]
        if isinstance(target[path[-1]], list):
            target[path[-1]] = [text]
        else:
            target[path[-1]] = text
    return apply


FIELDS = {
    "disclaimers": _set(["disclaimers"]),
    "missing_information": _set(["missing_information"]),
    "basis.derived_from": _set(["expected_outcomes", 0, "basis", "derived_from"]),
    "uncertainty.note": _set(["expected_outcomes", 1, "uncertainty", "note"]),
    "schedule.time_hint": _set(["tasks", 0, "schedule", "time_hint"]),
    "task.details": _set(["tasks", 0, "details"]),
    "task.safety_notes": _set(["tasks", 0, "safety_notes"]),
    "phase.goal": _set(["phases", 0, "goal"]),
    "focus.evidence": _set(["focus_areas", 0, "evidence"]),
    "adaptation_notes": _set(["adaptation_notes"]),   # 2.0.0: status_history left the plan (cycle state is authoritative)
    "review.summary": _set(["reviews", 0, "summary"]),
}


@pytest.mark.parametrize("field", sorted(FIELDS))
@pytest.mark.parametrize("text", ["Increase your insulin", "Double your insulin if high", "Take 2 extra units",
                                  "زد جرعة الإنسولين"])
def test_c2_every_plan_text_field_is_screened(field, text):
    data = example_plan(PlanDuration.SEVEN_DAYS).model_dump()
    FIELDS[field](data, text)
    with pytest.raises(ValidationError, match="not allowed"):
        Plan.model_validate(data)


def test_c2_standalone_task_and_expected_outcome_are_screened():
    task = example_plan(PlanDuration.SEVEN_DAYS).model_dump()["tasks"][0]
    task["schedule"]["time_hint"] = "Bolus 4u"
    with pytest.raises(ValidationError, match="not allowed"):
        Task.model_validate(task)
    outcome = example_plan(PlanDuration.SEVEN_DAYS).model_dump()["expected_outcomes"][0]
    outcome["basis"]["derived_from"] = "Reduce your basal"
    with pytest.raises(ValidationError, match="not allowed"):
        ExpectedOutcome.model_validate(outcome)


def test_the_standard_disclaimer_is_the_only_exemption():
    assert DISCLAIMER == STANDARD_DISCLAIMER and screen(DISCLAIMER) is None
    for d in PlanDuration:
        example_plan(d)                                   # example plans (with the disclaimer) stay valid
    assert screen(DISCLAIMER + " Increase your insulin.") is not None
    assert screen("This plan never changes medication or insulin.") is not None    # not the reviewed wording
    assert screen("Do not take your insulin") is not None                          # negation is not an exemption


@pytest.mark.parametrize("text", ["Check glucose 2 hours after breakfast", "Post-breakfast reading 231 mg/dL on 16 Nov",
                                  "Breakfast contained 66.8 g carbohydrate from white pita", "2 h after breakfast",
                                  "Log breakfast with Meal Analysis", "Week 2 - first change: whole-wheat bread at breakfast",
                                  "افحص السكر بعد الإفطار بساعتين", "تناول الحبوب الكاملة مع الإفطار",
                                  "Skip your evening snack"])      # Phase 1.1: no longer a false positive
def test_ordinary_plan_text_is_not_flagged(text):
    assert screen(text) is None


@pytest.mark.parametrize("text", ["Stop taking your pills", "Start taking it with food", "Use 10 mg", "Take 1.5 IU",
                                  "Carry glucose tablets"])
def test_ambiguous_text_is_rejected_for_review(text):
    assert screen(text) is not None
