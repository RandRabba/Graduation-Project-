"""Target calculation from patient data by a target protocol (dms_ml/meal_plan/target_protocol.py).

The protocol values below are SYNTHETIC TEST VALUES chosen only to exercise the arithmetic; they are not a
recommendation and not the project's protocol (that document has not been supplied yet)."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

import meal_plan_fixtures as fx
from dms_ml.meal_plan import policy as polmod
from dms_ml.meal_plan import targets as tgt
from dms_ml.meal_plan.contracts import DateOfBirthField, MealPlan, MeasurementField, SexField, make_snapshot
from dms_ml.meal_plan.generator import generate_meal_plan

from dms_ml.meal_plan.target_protocol import (TargetCalculationRefused, TargetProtocol, age_on, bmi,
                                              calculate_targets, resting_energy, with_calculated_targets)

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc)


def protocol(**over):
    base = dict(protocol_id="test-protocol", version="1.0.0", released_by="test-release", released_at=NOW,
                source="SYNTHETIC TEST VALUES (arithmetic test only)", bmr_equation="mifflin_st_jeor_1990",
                activity_factor=1.2, bmi_bands=(), carbohydrate_percent_of_energy=45.0,
                slot_distribution={"breakfast": 0.25, "lunch": 0.35, "dinner": 0.3, "snack_1": 0.1},
                tolerance_percent=10.0, min_age_years=18, max_age_years=100)
    base.update(over)
    return TargetProtocol(**base)


def person(sex="male", height=175.0, weight=80.0, born=date(1980, 1, 10), target_set=None, **more):
    return fx.bundle(target_set=target_set,
                     sex=SexField(status="provided", value=sex, source="test"),
                     height=MeasurementField(status="provided", value=height, unit="cm", measured_on=date(2026, 12, 1),
                                             source="test"),
                     weight=MeasurementField(status="provided", value=weight, unit="kg", measured_on=date(2026, 12, 1),
                                             source="test"),
                     date_of_birth=DateOfBirthField(status="provided", value=born, source="test"), **more)


def test_published_equations_and_bmi_are_computed_exactly():
    # Mifflin-St Jeor: 10*80 + 6.25*175 - 5*46 + 5 = 1668.75 ; women: ... - 161
    assert resting_energy("mifflin_st_jeor_1990", "male", 80, 175, 46) == pytest.approx(1668.75)
    assert resting_energy("mifflin_st_jeor_1990", "female", 80, 175, 46) == pytest.approx(1502.75)
    # Harris-Benedict (Roza & Shizgal): 88.362 + 13.397*80 + 4.799*175 - 5.677*46
    assert resting_energy("harris_benedict_roza_shizgal_1984", "male", 80, 175, 46) == pytest.approx(
        88.362 + 1071.76 + 839.825 - 261.142)
    assert bmi(80, 175) == pytest.approx(26.122, abs=1e-3)
    assert age_on(date(1980, 1, 10), date(2027, 1, 9)) == 46 and age_on(date(1980, 1, 10), date(2027, 1, 10)) == 47


def test_a_target_set_is_calculated_with_per_meal_ranges_and_named_provenance():
    req = fx.request(7)
    ts = calculate_targets(person(), req, protocol(), NOW)
    assert not isinstance(ts, TargetCalculationRefused)
    age = age_on(date(1980, 1, 10), req.start_date)
    energy = resting_energy("mifflin_st_jeor_1990", "male", 80, 175, age) * 1.2
    assert ts.daily["energy_kcal"].minimum == pytest.approx(round(energy * 0.9, 1))
    assert ts.daily["energy_kcal"].maximum == pytest.approx(round(energy * 1.1, 1))
    carb = energy * 0.45 / 4
    assert ts.daily["carbohydrate_g"].maximum == pytest.approx(round(carb * 1.1, 1))
    assert ts.per_slot["lunch"]["energy_kcal"].maximum == pytest.approx(round(energy * 0.35 * 1.1, 1))
    assert set(ts.per_slot) == {s.slot_id for s in req.slot_configuration.slots}
    assert ts.effective_from == req.start_date and ts.effective_until == req.end_date
    assert "mifflin_st_jeor_1990" in ts.provenance.source and "BMI 26.1" in ts.provenance.source


def test_bmi_bands_and_carbohydrate_in_grams():
    band = {"bmi_from": 25, "bmi_to": 30, "energy_factor": 0.9, "note": "SYNTHETIC test band"}
    a = calculate_targets(person(), fx.request(7), protocol(), NOW)
    b = calculate_targets(person(), fx.request(7), protocol(bmi_bands=(band,)), NOW)
    assert b.daily["energy_kcal"].maximum == pytest.approx(round(a.daily["energy_kcal"].maximum / 1.1 * 0.9 * 1.1, 1),
                                                           abs=0.2)
    c = calculate_targets(person(), fx.request(7), protocol(carbohydrate_percent_of_energy=None,
                                                            carbohydrate_grams_per_day=150), NOW)
    assert c.daily["carbohydrate_g"].minimum == 135.0 and c.daily["carbohydrate_g"].maximum == 165.0


@pytest.mark.parametrize("bundle_kw, code", [
    ({"sex": SexField(status="not_collected")}, "patient_data_missing"),
    ({"height": MeasurementField(status="unknown", unit="cm")}, "patient_data_missing"),
    ({"born": date(2015, 1, 1)}, "age_outside_protocol"),
])
def test_missing_patient_data_or_age_outside_the_protocol_is_refused(bundle_kw, code):
    kw = dict(bundle_kw)
    born = kw.pop("born", date(1980, 1, 10))
    b = person(born=born)
    if kw:
        b = b.model_copy(update=kw)
    r = calculate_targets(b, fx.request(7), protocol(), NOW)
    assert isinstance(r, TargetCalculationRefused) and r.code == code


def test_slot_fractions_must_cover_the_requested_slots_and_sum_to_one():
    r = calculate_targets(person(), fx.request(7), protocol(slot_distribution={"breakfast": 0.5, "lunch": 0.5}), NOW)
    assert isinstance(r, TargetCalculationRefused) and r.code == "slot_distribution_missing"
    r = calculate_targets(person(), fx.request(7), protocol(slot_distribution={"breakfast": 0.3, "lunch": 0.3,
                                                                               "dinner": 0.3, "snack_1": 0.3}), NOW)
    assert isinstance(r, TargetCalculationRefused) and r.code == "slot_distribution_invalid"


def test_a_protocol_has_no_defaults_and_rejects_impossible_values():
    with pytest.raises(ValidationError):
        TargetProtocol(protocol_id="p", version="1.0.0")                           # nothing is filled in
    with pytest.raises(ValidationError):
        protocol(bmr_equation="my_own_equation")                                    # only the published ones
    with pytest.raises(ValidationError):
        protocol(carbohydrate_grams_per_day=150)                                    # both carbohydrate modes
    with pytest.raises(ValidationError):
        protocol(bmi_bands=({"bmi_from": 25, "bmi_to": 30, "energy_factor": 0.9, "note": "a"},
                            {"bmi_from": 28, "bmi_to": 35, "energy_factor": 0.8, "note": "b"}))   # overlap


def test_entered_targets_win_and_a_calculation_refusal_changes_nothing():
    req = fx.request(7)
    entered = fx.bundle()                                                          # has synthetic entered targets
    b, why = with_calculated_targets(entered, req, protocol(), NOW)
    assert b is entered and why is None
    no_targets = person()
    b, why = with_calculated_targets(no_targets.model_copy(update={"sex": SexField(status="not_collected")}), req,
                                     protocol(), NOW)
    assert why.code == "patient_data_missing" and b.nutrition_targets.status != "provided"


def test_production_accepts_calculated_targets_only_from_a_released_protocol(monkeypatch):
    req = fx.request(7, data_use="production")
    ts = calculate_targets(person(), req, protocol(protocol_id="gmp-targets", released_by="gmp-release"), NOW)
    assert ts.provenance.approval_status == "released" and ts.provenance.method_id == "gmp-targets"
    b = person(target_set=ts)
    _, reasons = tgt.check_targets(b.model_copy(update={"patient_id": b.patient_id}), req)
    assert any(r.code == "targets_not_approved" for r in reasons)                  # protocol not released
    monkeypatch.setitem(tgt.RELEASED_TARGET_PROTOCOLS, ("gmp-targets", "1.0.0"), "0" * 64)
    _, reasons = tgt.check_targets(b, req)
    assert not any(r.code == "targets_not_approved" for r in reasons)


def test_a_plan_generated_from_calculated_targets_stays_within_them():
    req = fx.request(7)
    # a profile whose calculated needs lie where the SYNTHETIC test meals can reach (about 1,450 kcal / day)
    b, why = with_calculated_targets(person(sex="female", weight=60.0, height=160.0), req,
                                     protocol(tolerance_percent=25.0), NOW)
    assert why is None
    ts = b.nutrition_targets.target_set
    snap = make_snapshot(b, request_id=req.request_id, created_at=fx.NOW)
    plan = generate_meal_plan(request=req, snapshot=snap, catalogue=fx.catalogue(), registry=fx.registry(),
                              policy=fx.policy(variety=polmod.VarietyRules(window_days=7, max_uses_in_window=7)),
                              now=fx.NOW)           # few SYNTHETIC snacks: a looser SYNTHETIC variety rule
    assert isinstance(plan, MealPlan), getattr(plan, "reasons", None)
    assert plan.validation.passed
    for d in plan.days:
        e = d.totals["energy_kcal"]
        assert ts.daily["energy_kcal"].minimum <= e.lower and e.upper <= ts.daily["energy_kcal"].maximum


def test_the_calculation_is_deterministic_so_a_replacement_re_derives_the_same_targets():
    from dms_ml.meal_plan.target_protocol import calculate_for_plan
    a = calculate_for_plan(person(), protocol(), start_date=date(2027, 1, 4), end_date=date(2027, 1, 10),
                           data_use="synthetic_test")
    b = calculate_for_plan(person(), protocol(), start_date=date(2027, 1, 4), end_date=date(2027, 1, 10),
                           data_use="synthetic_test")
    assert a == b and a.target_set_id == "calc-test-protocol-1-0-0"
    assert set(a.per_slot) == {"breakfast", "lunch", "dinner", "snack_1"}          # the protocol's slots
    c = calculate_for_plan(person(weight=81.0), protocol(), start_date=date(2027, 1, 4), end_date=date(2027, 1, 10),
                           data_use="synthetic_test")
    assert c != a                                                                   # new data -> new targets
