"""GMP patient assessment through the backend: the ML assessment (dms_ml.meal_plan.assessment) exposed to the patient,
used as the first generation step, and previewed read-only for the linked doctor. SYNTHETIC data and TEST DOUBLES."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")

import gmp_meal_plan_fixtures as fx  # noqa: E402
from dms_ml.meal_plan.contracts import (AllergyField, DateOfBirthField, NutrientRange, TargetProvenance,  # noqa: E402
                                        TargetsField)
from test_gmp_meal_plans import A, B, H, body, env, make_plan  # noqa: E402,F401

from app.gmp.meal_plans import orchestrator  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import gmp_meal_plans as r  # noqa: E402

URL = "/gmp/meal-plans/assessment"
Q = {"duration_days": 7, "start_date": fx.START.isoformat(), "time_zone": "Asia/Bahrain"}


def assessment(env, uid=A, **q):
    res = env["client"].get(URL, params={**Q, **q}, headers=H(uid))
    return res


def with_targets(uid, ts):
    return fx.bundle(uid).model_copy(update={"nutrition_targets": TargetsField(status="provided", target_set=ts)})


# ---------------------------------------------------------------------------------------- patient assessment
def test_complete_patient_assessment_structure(env):
    res = assessment(env)
    assert res.status_code == 200 and res.json()["status"] == "assessed"
    a = res.json()["assessment"]
    assert a["proceed"] is True and a["blocking_issues"] == [] and a["patient_id"] == A
    item = next(i for i in a["items"] if i["field"] == "allergies")
    assert set(item) == {"field", "requirement", "status", "detail"} and item["status"] == "available"
    req = next(x for x in a["requirements"] if x["scope"] == "daily" and x["nutrient"] == "energy_kcal")
    assert req["unit"] == "kcal" and req["source_kind"] == "synthetic_test" and req["target_set"] == "test-targets@1.0.0"
    assert {w["field"] for w in a["warnings"]} >= {"sex", "height", "weight"}        # optional, missing, not used


def test_missing_mandatory_information_blocks(env):
    env["source"].bundles[A] = fx.bundle(A, allergies="unknown", with_targets=False)
    a = assessment(env).json()["assessment"]
    assert a["proceed"] is False
    assert {b["code"] for b in a["blocking_issues"]} == {"allergy_information_missing", "targets_missing"}
    assert a["requirements"] == []                                                   # nothing invented


def test_invalid_optional_information_is_reported_but_does_not_block(env):
    future = fx.NOW.date() + timedelta(days=10)
    env["source"].bundles[A] = fx.bundle(A).model_copy(update={
        "date_of_birth": DateOfBirthField(status="provided", value=future)})
    a = assessment(env).json()["assessment"]
    assert a["proceed"] is True
    assert any(w["field"] == "date_of_birth" and w["status"] == "invalid" for w in a["warnings"])


def test_contradictory_targets_are_reported(env):
    ts = fx.targets(A).model_copy(update={"daily": {"energy_kcal": NutrientRange(minimum=9000),
                                                    "carbohydrate_g": NutrientRange(minimum=60, maximum=200)}})
    env["source"].bundles[A] = with_targets(A, ts)
    a = assessment(env).json()["assessment"]
    assert a["proceed"] is False and a["blocking_issues"][0]["code"] == "targets_invalid"
    assert next(i for i in a["items"] if i["field"] == "nutrition_targets")["status"] == "contradictory"


def test_submitted_targets_need_no_approval_but_production_still_needs_a_released_policy(env):
    prov = TargetProvenance(kind="clinician_entered", supplied_by="dr-1", supplier_role="clinician",
                            source="SYNTHETIC clinic entry", recorded_at=fx.NOW, approval_status="pending_approval")
    ts = fx.targets(A).model_copy(update={"data_use": "production", "provenance": prov})
    env["source"].bundles[A] = with_targets(A, ts)
    app.dependency_overrides[r.get_engine_config] = lambda: orchestrator.EngineConfig(
        data_use="production", catalogue=None, registry=None, policy=None)
    a = assessment(env).json()["assessment"]
    assert a["proceed"] is False
    assert [b["code"] for b in a["blocking_issues"]][:1] == ["policy_not_approved"]
    # 2026-12-28 requirement: no approval step - submitted targets are used as they are
    assert "targets_not_approved" not in {b["code"] for b in a["blocking_issues"]}
    assert next(i for i in a["items"] if i["field"] == "nutrition_targets")["status"] == "available"
    assert {i["requirement"] for i in a["items"] if i["field"] in ("sex", "height")} == {"undetermined"}
    assert all(x["approval_status"] == "pending_approval" for x in a["requirements"])   # never shown as approved


def test_the_backend_invokes_the_ml_assessment_and_does_not_reimplement_it(env, monkeypatch):
    calls = []
    real = orchestrator.ml().assessment.assess_plan_request

    def spy(*a, **k):
        calls.append(k["duration_days"])
        return real(*a, **k)
    monkeypatch.setattr(orchestrator.ml().assessment, "assess_plan_request", spy)
    assert assessment(env).status_code == 200 and calls == [7]
    make_plan(env)
    assert calls == [7, 7]                                                           # generation assesses first
    app_dir = Path(orchestrator.__file__).resolve().parents[2]
    for p in app_dir.rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        for rule in ("allergy_information_missing", "targets_missing", "diabetes_type_missing", "target_contradictions"):
            assert rule not in text, f"{p.name} re-implements the assessment rule {rule}"


def test_generation_is_refused_with_the_assessment_when_it_fails(env):
    env["source"].bundles[A] = fx.bundle(A, allergies="unknown")
    res = env["client"].post("/gmp/meal-plans", json=body(), headers=H(A))
    j = res.json()
    assert res.status_code == 200 and j["status"] == "refused"
    assert j["assessment"]["proceed"] is False
    assert [x["code"] for x in j["refusal"]["reasons"]] == [x["code"] for x in j["assessment"]["blocking_issues"]]
    assert env["client"].get("/gmp/meal-plans/active", headers=H(A)).status_code == 404


def test_generation_proceeds_when_the_assessment_passes(env):
    assert assessment(env).json()["assessment"]["proceed"] is True
    plan = make_plan(env)
    assert plan["validation"]["passed"] is True


def test_patients_only_ever_get_their_own_assessment(env):
    a = assessment(env, uid=B).json()["assessment"]
    assert a["patient_id"] == B


def test_assessment_error_handling(env):
    env["source"].unavailable = True
    res = assessment(env)
    assert res.status_code == 503 and res.json()["status"] == "retry_later"
    env["source"].unavailable = False
    assert assessment(env, time_zone="Not/AZone").status_code == 422
    assert env["client"].get(URL, params={"duration_days": 10, "start_date": fx.START.isoformat(),
                                          "time_zone": "Asia/Bahrain"}, headers=H(A)).status_code == 422
    assert env["client"].get(URL, params=Q).status_code == 401
    assert env["source"].bundles.pop(A) and assessment(env).status_code == 404       # unknown patient at the source


# ------------------------------------------------------------------------------- clinician read-only preview
PREVIEW = "/gmp/clinician/patients/{uid}/assessment-preview"


def test_linked_doctor_sees_a_read_only_preview_of_the_latest_snapshot(env):
    make_plan(env)                                                       # stores the patient's data snapshot
    res = env["client"].get(PREVIEW.format(uid=A), params=Q, headers=H("doctor1"))
    j = res.json()
    assert res.status_code == 200 and j["read_only"] is True and j["approval_available"] is False
    assert j["source"]["kind"] == "latest_patient_data_snapshot" and j["source"]["snapshot_id"]
    assert j["assessment"]["patient_id"] == A and j["assessment"]["proceed"] is True
    assert {x["approval_status"] for x in j["assessment"]["requirements"]} == {"synthetic_test"}


def test_preview_is_only_for_the_linked_doctor_and_needs_a_snapshot(env):
    make_plan(env)
    assert env["client"].get(PREVIEW.format(uid=A), params=Q, headers=H("doctor2")).status_code == 403
    assert env["client"].get(PREVIEW.format(uid=B), params=Q, headers=H("doctor1")).status_code == 403
    fx_auth = fx.FakeAuthority({"doctor1": [A, B]})
    app.dependency_overrides[r.get_doctor_authority] = lambda: fx_auth
    res = env["client"].get(PREVIEW.format(uid=B), params=Q, headers=H("doctor1"))
    assert res.status_code == 404 and res.json()["status"] == "not_found"            # B never requested a plan
