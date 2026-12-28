"""Targets CALCULATED from the patient's data by a target protocol, through the real API (SYNTHETIC protocol values -
test numbers only, not the project's protocol). Covers: generation without entered targets, meal replacement on such a
plan (the targets are re-derived identically), refusal when patient data are missing, entered targets win."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")

import gmp_meal_plan_fixtures as fx  # noqa: E402
from dms_ml.meal_plan.contracts import MeasurementField, SexField  # noqa: E402
from dms_ml.meal_plan.target_protocol import TargetProtocol  # noqa: E402
from test_gmp_meal_replacement import A, H, _engine, confirm, env, suitable  # noqa: E402,F401

PROTOCOL = TargetProtocol(
    protocol_id="test-protocol", version="1.0.0", released_by="test-release",
    released_at=datetime(2026, 12, 28, tzinfo=timezone.utc), source="SYNTHETIC TEST VALUES (arithmetic test only)",
    bmr_equation="mifflin_st_jeor_1990", activity_factor=1.2, bmi_bands=(), carbohydrate_percent_of_energy=45.0,
    slot_distribution={"breakfast": 0.3, "lunch": 0.4, "dinner": 0.3}, tolerance_percent=25.0,
    min_age_years=18, max_age_years=100)


def _person(uid):
    b = fx.bundle(uid, with_targets=False)
    return b.model_copy(update={
        "sex": SexField(status="provided", value="female", source="test"),
        "height": MeasurementField(status="provided", value=160.0, unit="cm", measured_on=date(2026, 12, 1)),
        "weight": MeasurementField(status="provided", value=55.0, unit="kg", measured_on=date(2026, 12, 1))})


def _with_protocol(env):
    import dataclasses
    from dms_ml.meal_plan.policy import VarietyRules
    base = _engine()                     # few SYNTHETIC meals: a looser SYNTHETIC variety rule
    pol = base.policy.model_copy(update={"variety": VarietyRules(window_days=7, max_uses_in_window=7)})
    e = dataclasses.replace(base, policy=pol, target_protocol=PROTOCOL)
    env["engine"]["engine"] = e


def _plan(env, rid="req-calc-0001"):
    return env["client"].post("/gmp/meal-plans", json={"request_id": rid, "duration_days": 7,
                                                       "start_date": fx.START.isoformat(), "time_zone": "Asia/Bahrain"},
                              headers=H(A))


def test_a_plan_is_generated_from_calculated_targets_and_records_them(env):
    _with_protocol(env)
    env["source"].bundles[A] = _person(A)
    res = _plan(env)
    assert res.status_code == 201, res.text
    plan = res.json()["plan"]
    used = plan["targets_used"]
    assert used["target_set_id"] == "calc-test-protocol-1-0-0"
    assert "mifflin_st_jeor_1990" in used["provenance"]["source"]
    lo, hi = used["daily"]["energy_kcal"]["minimum"], used["daily"]["energy_kcal"]["maximum"]
    for d in plan["days"]:
        e = d["totals"]["energy_kcal"]
        assert lo <= e["lower"] and e["upper"] <= hi


def test_a_meal_replacement_on_such_a_plan_re_derives_the_same_targets(env):
    _with_protocol(env)
    env["source"].bundles[A] = _person(A)
    plan = _plan(env).json()["plan"]
    _, data = suitable(env, plan)
    res = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    assert res.status_code == 201, res.text
    new = res.json()["plan"]
    assert new["targets_used"] == plan["targets_used"]                 # identical targets, not a new generation


def test_missing_patient_data_means_no_targets_and_a_clear_refusal(env):
    _with_protocol(env)
    env["source"].bundles[A] = fx.bundle(A, with_targets=False)          # no sex / height / weight
    res = _plan(env)
    assert res.status_code == 200 and res.json()["status"] == "refused"
    codes = {x["code"] for x in res.json()["refusal"]["reasons"]}
    assert "targets_missing" in codes


def test_entered_targets_win_over_the_protocol(env):
    _with_protocol(env)
    env["source"].bundles[A] = _person(A).model_copy(update={"nutrition_targets": fx.bundle(A).nutrition_targets})
    res = _plan(env)
    assert res.status_code == 201 and res.json()["plan"]["targets_used"]["target_set_id"] == "test-targets"
