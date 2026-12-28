"""GMP production engineering: rate limiting, retention clean-up of replacement assessments, doctor read-only views
(hold, plan / replacement history), health status and logs without patient data. SYNTHETIC fixtures and TEST DOUBLES
only (gmp_meal_plan_fixtures.py, test_gmp_meal_replacement.py)."""
from __future__ import annotations

import logging
from datetime import timedelta

import pytest

pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")

import gmp_meal_plan_fixtures as fx  # noqa: E402
from app.gmp.meal_plans import plan_store, service_auth  # noqa: E402
from app.gmp.meal_plans.rate_limit import RateLimited, SlidingWindowLimiter, parse  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import gmp_meal_plans as r  # noqa: E402
from test_gmp_meal_replacement import (A, B, H, SECRET, _critical, confirm, env, make_plan,  # noqa: E402,F401
                                       suitable, tick)


# ------------------------------------------------------------------------------------------------ rate limiting
def test_rate_limit_configuration_is_strict():
    assert parse(None) == {"generate": (10, 60.0), "assess": (30, 60.0), "confirm": (10, 60.0)}
    assert parse("off") is None
    assert parse("assess=5/10")["assess"] == (5, 10.0)
    for bad in ("assess=0/10", "unknown=1/10", "assess=x/10", "assess=1/0", "assess=1/99999"):
        with pytest.raises(ValueError):
            parse(bad)


def test_the_sliding_window_blocks_and_recovers():
    t = {"now": 0.0}
    lim = SlidingWindowLimiter({"generate": (2, 10.0), "assess": (1, 10.0), "confirm": (1, 10.0)},
                               clock=lambda: t["now"])
    lim.check("u1", "generate")
    lim.check("u1", "generate")
    with pytest.raises(RateLimited) as e:
        lim.check("u1", "generate")
    assert 0 < e.value.retry_after <= 10
    lim.check("u2", "generate")                         # other users are independent
    lim.check("u1", "assess")                           # other buckets are independent
    t["now"] = 10.5
    lim.check("u1", "generate")                         # window passed


def test_endpoints_answer_429_with_retry_after(env):
    lim = SlidingWindowLimiter({"generate": (1, 60.0), "assess": (1, 60.0), "confirm": (1, 60.0)})
    app.dependency_overrides[r.get_rate_limiter] = lambda: lim
    plan = make_plan(env)
    again = env["client"].post("/gmp/meal-plans", json={"request_id": "req-000099", "duration_days": 7,
                                                        "start_date": fx.START.isoformat(),
                                                        "time_zone": "Asia/Bahrain"}, headers=H())
    assert again.status_code == 429 and int(again.headers["Retry-After"]) >= 1
    url = f"/gmp/meal-plans/{plan['plan_id']}/replacements/assess"
    body = {"day_index": 2, "slot_id": "breakfast", "template_id": "MT-T-B2"}
    assert env["client"].post(url, json=body, headers=H()).status_code == 200
    assert env["client"].post(url, json=body, headers=H()).status_code == 429
    # another patient is not affected
    assert env["client"].post("/gmp/meal-plans", json={"request_id": "req-000098", "duration_days": 7,
                                                       "start_date": fx.START.isoformat(),
                                                       "time_zone": "Asia/Bahrain"}, headers=H(B)).status_code == 201


# ------------------------------------------------------------------------------------------------ retention
def _assertion(purpose="gmp.assessment_purge", subject="gmp-maintenance"):
    return service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=subject,
                                         purpose=purpose, secret=SECRET)


def test_expired_assessments_are_purged_and_fresh_ones_kept(env):
    plan = make_plan(env)
    _, old = suitable(env, plan, day=2, slot="breakfast")
    tick(env, minutes=6)
    _, fresh = suitable(env, plan, day=3, slot="lunch")
    n = plan_store.purge_expired_assessments(env["store"], env["clock"]["now"])
    assert n >= 1
    assert plan_store.get_assessment(env["store"], old["chosen"]["assessment_id"]) is None
    assert plan_store.get_assessment(env["store"], fresh["chosen"]["assessment_id"]) is not None
    # a purged assessment can never be confirmed (it was expired anyway)
    res = confirm(env, plan["plan_id"], old["chosen"]["assessment_id"])
    assert res.json()["refusal"]["reasons"][0]["code"] == "assessment_invalid"


def test_the_purge_endpoint_needs_a_single_use_service_assertion(env):
    c = env["client"]
    assert c.post("/gmp/internal/assessments/purge", json={}).status_code == 401
    wrong = c.post("/gmp/internal/assessments/purge", json={},
                   headers={"X-DMS-Service-Assertion": _assertion(purpose="gmp.glucose_event")})
    assert wrong.status_code == 401
    tok = _assertion()
    ok = c.post("/gmp/internal/assessments/purge", json={"limit": 10}, headers={"X-DMS-Service-Assertion": tok})
    assert ok.status_code == 200 and ok.json()["status"] == "purged"
    replay = c.post("/gmp/internal/assessments/purge", json={}, headers={"X-DMS-Service-Assertion": tok})
    assert replay.status_code == 401
    assert c.post("/gmp/internal/assessments/purge", json={"limit": 0},
                  headers={"X-DMS-Service-Assertion": _assertion()}).status_code == 422


# ------------------------------------------------------------------------------------------------ doctor views
def test_the_linked_doctor_sees_the_hold_and_others_cannot(env):
    make_plan(env)
    c = env["client"]
    first = c.get(f"/gmp/clinician/patients/{A}/hold", headers=H("doctor1"))
    assert first.status_code == 200 and first.json()["active_hold"] is None
    assert _critical(env, "e1", fx.bundle(A, allergies="unknown")).status_code == 202   # attempt refused
    assert _critical(env, "e2", fx.bundle(A)).status_code == 202                        # still critical -> hold
    view = c.get(f"/gmp/clinician/patients/{A}/hold", headers=H("doctor1")).json()
    assert view["active_hold"] is not None and view["doctor_evaluation_required"] is True
    assert view["open_episode"]["status"] == "on_hold" and len(view["holds"]) == 1
    assert c.get(f"/gmp/clinician/patients/{A}/hold", headers=H("doctor2")).status_code == 403   # not linked
    assert c.get(f"/gmp/clinician/patients/{A}/hold", headers=H(A)).status_code == 403           # the patient
    assert c.get(f"/gmp/clinician/patients/{A}/hold").status_code == 401                         # no token
    # viewing changes nothing; clearing stays the existing documented action
    cleared = c.post("/gmp/meal-plans/holds/clear", json={"patient_uid": A, "decision_reference": "TEST-REF-1"},
                     headers=H("doctor1"))
    assert cleared.status_code == 200
    assert c.get(f"/gmp/clinician/patients/{A}/hold", headers=H("doctor1")).json()["active_hold"] is None


def test_the_linked_doctor_sees_plan_and_replacement_history(env):
    plan = make_plan(env)
    _, data = suitable(env, plan)
    assert confirm(env, plan["plan_id"], data["chosen"]["assessment_id"]).status_code == 201
    c = env["client"]
    h = c.get(f"/gmp/clinician/patients/{A}/plans/history", headers=H("doctor1"))
    assert h.status_code == 200
    vs = h.json()["versions"]
    assert [v["version"]["trigger"] for v in vs] == ["patient_meal_replacement", "patient_request"]
    rep = vs[0]["replacement"]
    assert rep["day_index"] == 2 and rep["slot_id"] == "breakfast"
    assert rep["previous_meal"]["template"]["template_id"] == next(
        s["meal"]["template"]["template_id"] for s in plan["days"][1]["slots"] if s["slot_id"] == "breakfast")
    assert vs[1]["replacement"] is None
    assert c.get(f"/gmp/clinician/patients/{A}/plans/history", headers=H("doctor2")).status_code == 403
    assert c.get(f"/gmp/clinician/patients/{B}/plans/history", headers=H("doctor1")).status_code == 403
    assert c.get(f"/gmp/clinician/patients/{A}/plans/history?limit=0", headers=H("doctor1")).status_code == 422


# ------------------------------------------------------------------------------------------------ health / logs
def test_health_reports_configuration_without_secrets(env):
    res = env["client"].get("/gmp/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok" and body["production_inputs_ready"] is True          # synthetic test engine
    assert set(body["inputs"]) == {"catalogue", "registry", "policy", "category_rules", "target_protocol"}
    assert SECRET not in res.text


def test_logs_contain_route_templates_and_pseudonymous_ids_only(env, caplog):
    caplog.set_level(logging.INFO)
    plan = make_plan(env)
    _, data = suitable(env, plan)
    confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    text = "\n".join(rec.getMessage() for rec in caplog.records if rec.name in ("gmp.requests", "gmp.audit"))
    assert "route=/gmp/meal-plans/{plan_id}/replacements" in text
    assert "meal_replaced patient=" in text
    for rec in caplog.records:
        if rec.name in ("gmp.requests", "gmp.audit"):
            assert A not in rec.getMessage()                                     # never the uid
            assert "tok-" not in rec.getMessage()                                # never a token
