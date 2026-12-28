"""Validation rules of the data contracts."""
import json
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.gmp.contracts.common import DURATION_DAYS, DataStatus, GlucoseMetric, PlanDuration
from app.gmp.contracts.examples import example_meals, example_plan, example_snapshot
from app.gmp.contracts.meal_contract import MealAnalysisInfo, MealCreate, MealRecord, MealSource
from app.gmp.contracts.plan import (Direction, ExpectedOutcome, OutcomeCheck, OutcomeEvaluation, OutcomeResult, Plan,
                              PlanKind, TargetBasis, TargetKind, Uncertainty)
from app.gmp.contracts.safety_config import ClinicalSafetyConfig, ConfiguredValue, ValidationStatus, load_config
from app.gmp.contracts.snapshot import DataDomain, DomainSufficiency, PatientSnapshot


# ------------------------------------------------------------------------------------------ all three durations
@pytest.mark.parametrize("duration", list(PlanDuration))
def test_each_duration_builds_a_valid_plan(duration):
    p = example_plan(duration)
    assert (p.end_date - p.start_date).days + 1 == DURATION_DAYS[duration]
    assert Plan.model_validate_json(p.model_dump_json()) == p          # JSON round trip


def test_duration_structures_differ():
    p7, p1m, p3m = (example_plan(d) for d in PlanDuration)
    assert [len(p.phases) for p in (p7, p1m, p3m)] == [1, 4, 3]
    assert [len([r for r in p.reviews if r.scheduled_for]) for p in (p7, p1m, p3m)] == [1, 4, 3]
    assert any(r.kind.value == "hba1c_review" for r in p3m.reviews)
    assert not any(o.metric == GlucoseMetric.HBA1C for o in p7.expected_outcomes + p1m.expected_outcomes)


def test_wrong_end_date_is_rejected():
    data = example_plan(PlanDuration.ONE_MONTH).model_dump()
    data["end_date"] = data["end_date"] + timedelta(days=2)
    with pytest.raises(ValidationError, match="lasts 28 days"):
        Plan.model_validate(data)


def test_hba1c_cannot_be_reviewed_in_a_7_day_plan():
    p3 = example_plan(PlanDuration.THREE_MONTHS)
    hba = next(o for o in p3.expected_outcomes if o.metric == GlucoseMetric.HBA1C)
    data = example_plan(PlanDuration.SEVEN_DAYS).model_dump()
    data["expected_outcomes"].append(hba.model_dump())
    with pytest.raises(ValidationError, match="3-month"):
        Plan.model_validate(data)


def test_hba1c_can_never_be_a_success_criterion():
    with pytest.raises(ValidationError, match="review item"):
        ExpectedOutcome(outcome_id="x", metric=GlucoseMetric.HBA1C, kind=TargetKind.EXPECTED_TREND, direction=Direction.DECREASE,
                        baseline_value=8.0, target_value=5.0, unit="%", measurement_window_days=7, evaluate_on=None,
                        used_for_success_evaluation=True, basis=TargetBasis(rule_id="r", derived_from="x"))


def test_hba1c_review_implies_no_target_value():
    with pytest.raises(ValidationError, match="no direction or value"):
        ExpectedOutcome(outcome_id="x", metric=GlucoseMetric.HBA1C, kind=TargetKind.EXPECTED_TREND, direction=Direction.DECREASE,
                        baseline_value=8.0, target_value=7.0, unit="%", measurement_window_days=84, evaluate_on=None,
                        used_for_success_evaluation=False, review_only=True, basis=TargetBasis(rule_id="r", derived_from="x"))


def test_model_predictions_cannot_be_success_criteria():
    with pytest.raises(ValidationError, match="informational"):
        ExpectedOutcome(outcome_id="x", metric=GlucoseMetric.MEAN_POST_MEAL_RISE, kind=TargetKind.MODEL_PREDICTION,
                        direction=Direction.DECREASE, baseline_value=None, unit="mg/dL", measurement_window_days=1,
                        used_for_success_evaluation=True, uncertainty=Uncertainty(low=-20, high=0, level_pct=80),
                        basis=TargetBasis(model_id="m", model_validation_status="synthetic only", derived_from="x"))


def test_clinical_targets_need_a_documented_source():
    with pytest.raises(ValidationError, match="clinical_source"):
        ExpectedOutcome(outcome_id="x", metric=GlucoseMetric.TIME_IN_RANGE, kind=TargetKind.CLINICAL_TARGET,
                        direction=Direction.INCREASE, baseline_value=50, target_value=70, unit="%",
                        measurement_window_days=7, used_for_success_evaluation=True,
                        basis=TargetBasis(derived_from="I think 70 is good"))


def test_medication_instructions_are_rejected_in_tasks():
    data = example_plan(PlanDuration.SEVEN_DAYS).model_dump()
    data["tasks"][0]["details"] = "Increase your insulin dose before breakfast"
    with pytest.raises(ValidationError, match="not allowed"):
        Plan.model_validate(data)


def test_adapted_plan_must_reference_previous_plan_and_explain_changes():
    ok = example_plan(PlanDuration.SEVEN_DAYS, kind=PlanKind.ADAPTED_SECOND, previous_plan_id="plan_demo_7_days")
    assert ok.sequence_in_cycle == 2
    data = ok.model_dump()
    data["previous_plan_id"] = None
    with pytest.raises(ValidationError):
        Plan.model_validate(data)


def test_not_met_requires_a_failed_check_with_sufficient_data():
    with pytest.raises(ValidationError):
        OutcomeEvaluation(evaluated_at=example_plan(PlanDuration.SEVEN_DAYS).created_at, result=OutcomeResult.NOT_MET,
                          checks=[OutcomeCheck(outcome_id="o", observed_value=None, expected_met=None,
                                               data_status=DataStatus.INSUFFICIENT)])


# ------------------------------------------------------------------------------------------ snapshot & meals
def test_example_snapshot_round_trips():
    s = example_snapshot()
    assert PatientSnapshot.model_validate_json(s.model_dump_json()) == s


def test_demo_meals_are_excluded_from_snapshots():
    data = example_snapshot().model_dump()
    data["meals"][0]["analysis"]["is_demo"] = True
    with pytest.raises(ValidationError, match="demo"):
        PatientSnapshot.model_validate(data)


def test_unknown_fields_such_as_ground_truth_are_rejected():
    data = example_snapshot().model_dump()
    data["profile"]["meal_response_gain_k"] = 2.1
    with pytest.raises(ValidationError, match="Extra inputs"):
        PatientSnapshot.model_validate(data)


def test_unconfigured_sufficiency_rule_cannot_declare_insufficient():
    with pytest.raises(ValidationError, match="unassessed"):
        DomainSufficiency(domain=DataDomain.GLUCOSE, status=DataStatus.INSUFFICIENT, observed={"days": 2},
                          required={"min_days_with_glucose_readings": None})


def test_meal_totals_must_equal_sum_of_items():
    data = example_meals()[0].model_dump()
    data["totals"]["carbohydrates_g"] += 10
    with pytest.raises(ValidationError, match="sum of items"):
        MealRecord.model_validate(data)


def test_photo_meals_need_analysis_and_fibre_within_carbs():
    data = example_meals()[0].model_dump()
    data["analysis"] = None
    with pytest.raises(ValidationError, match="analysis block"):
        MealRecord.model_validate(data)
    data = example_meals()[0].model_dump()
    data["items"][0]["nutrients"]["fiber_g"] = 99
    with pytest.raises(ValidationError, match="fiber_g cannot exceed"):
        MealRecord.model_validate(data)


def test_meal_create_requires_analysis_link_for_photo_meals():
    m = example_meals()[0]
    with pytest.raises(ValidationError, match="analysis_id"):
        MealCreate(eaten_at=m.eaten_at, meal_type=m.meal_type, source=MealSource.PHOTO_ANALYSIS, items=m.items)
    MealCreate(eaten_at=m.eaten_at, meal_type=m.meal_type, source=MealSource.MANUAL_ENTRY, items=m.items)


# ------------------------------------------------------------------------------------------ safety configuration
def test_config_loads_and_lists_items_requiring_validation():
    c = load_config()
    todo = c.items_requiring_validation()
    assert "thresholds.glucose_critical_low_mg_dl: existing_app_value_requires_clinical_validation" in todo
    assert any(t.startswith("data_sufficiency.") and t.endswith("not_configured") for t in todo)
    assert c.max_consecutive_unsuccessful_plans == 2


def test_config_reuses_only_existing_app_values():
    c = load_config()
    configured = {k: v.value for k, v in c.thresholds.items() if v.value is not None}
    assert configured == {"glucose_critical_low_mg_dl": 54, "glucose_low_mg_dl": 70, "glucose_high_mg_dl": 180,
                          "glucose_critical_high_mg_dl": 250, "critical_alert_max_reading_age_minutes": 60}
    for section in (c.data_sufficiency, c.expected_outcome_rules, c.hba1c):
        assert all(v.value is None and v.status == ValidationStatus.NOT_CONFIGURED for v in section.values())


def test_config_rejects_values_without_status_or_approval():
    with pytest.raises(ValidationError):
        ConfiguredValue(value=None, unit="mg/dL", status=ValidationStatus.EXISTING_APP_VALUE, source="x")
    with pytest.raises(ValidationError):
        ConfiguredValue(value=70, unit="mg/dL", status=ValidationStatus.CLINICALLY_APPROVED, source="x")


def test_rules_with_unconfigured_thresholds_are_unusable():
    raw = json.loads(load_config().model_dump_json())
    raw["safety_rules"][0]["min_occurrences_ref"] = "persistent_high_min_occurrences"
    raw["safety_rules"][0]["within_minutes_ref"] = "persistent_high_window_minutes"
    c = ClinicalSafetyConfig.model_validate(raw)
    assert not c.rule_usable(c.safety_rules[0]) and c.rule_usable(c.safety_rules[1])


def test_max_consecutive_unsuccessful_plans_cannot_be_changed():
    raw = json.loads(load_config().model_dump_json())
    raw["plan_cycle"]["max_consecutive_unsuccessful_plans"]["value"] = 3
    with pytest.raises(ValidationError, match="must be 2"):
        ClinicalSafetyConfig.model_validate(raw)
