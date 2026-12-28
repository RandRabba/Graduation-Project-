"""GMP security contract: the trust boundaries in one place (SYNTHETIC patients; complements the feature tests).

* a patient can never clear a clinical hold - not even their own; a reference is mandatory for the doctor;
* another patient can read / change nothing: not the active plan, not a superseded version, not a replacement;
* authentication errors never echo the presented token."""
from __future__ import annotations

import pytest

pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")

import gmp_meal_plan_fixtures as fx  # noqa: E402
from test_gmp_meal_replacement import A, B, H, _critical, confirm, env, make_plan, suitable  # noqa: E402,F401


def _hold(env):
    make_plan(env)
    assert _critical(env, "e1", fx.bundle(A, allergies="unknown")).status_code == 202
    assert _critical(env, "e2", fx.bundle(A)).status_code == 202
    view = env["client"].get(f"/gmp/clinician/patients/{A}/hold", headers=H("doctor1")).json()
    assert view["active_hold"] is not None
    return view


def _still_on_hold(env):
    return env["client"].get(f"/gmp/clinician/patients/{A}/hold", headers=H("doctor1")).json()["active_hold"] is not None


def test_a_patient_can_never_clear_a_clinical_hold(env):
    _hold(env)
    c = env["client"]
    for who in (A, B):                                       # the patient themself, and another patient
        r = c.post("/gmp/meal-plans/holds/clear", json={"patient_uid": A, "decision_reference": "self-cleared"},
                   headers=H(who))
        assert r.status_code == 403, (who, r.status_code)
    assert c.post("/gmp/meal-plans/holds/clear",
                  json={"patient_uid": A, "decision_reference": "no-token"}).status_code == 401
    assert _still_on_hold(env)


@pytest.mark.parametrize("reference", ["", "   ", None, "x" * 201])
def test_the_linked_doctor_needs_a_real_written_reference(env, reference):
    _hold(env)
    body = {"patient_uid": A} if reference is None else {"patient_uid": A, "decision_reference": reference}
    r = env["client"].post("/gmp/meal-plans/holds/clear", json=body, headers=H("doctor1"))
    assert r.status_code == 422
    assert _still_on_hold(env)


def test_another_patient_cannot_read_or_change_any_version_of_a_plan(env):
    c = env["client"]
    first = make_plan(env)
    _, data = suitable(env, first)
    assert confirm(env, first["plan_id"], data["chosen"]["assessment_id"]).status_code == 201
    active = c.get("/gmp/meal-plans/active", headers=H(A)).json()["plan"]
    assert active["plan_id"] != first["plan_id"]
    for pid in (first["plan_id"], active["plan_id"]):        # superseded AND active versions
        assert c.get(f"/gmp/meal-plans/{pid}", headers=H(B)).status_code == 404
        r = c.post(f"/gmp/meal-plans/{pid}/replacements/options", json={"day_index": 2, "slot_id": "lunch"},
                   headers=H(B))
        assert r.status_code in (404, 409), r.status_code
    assert c.get(f"/gmp/meal-plans/{first['plan_id']}", headers=H(A)).status_code == 200   # owner keeps history
    hist_b = c.get("/gmp/meal-plans/history", headers=H(B)).json()
    assert all(v.get("plan_id") not in (first["plan_id"], active["plan_id"]) for v in hist_b.get("versions", []))
    # B tries to confirm on A's active plan with a fresh assessment of A: refused, A unchanged
    _, again = suitable(env, active, day=3, slot="breakfast")
    stolen = confirm(env, active["plan_id"], again["chosen"]["assessment_id"], rid="rep-000099", uid=B)
    assert stolen.status_code in (200, 404, 409) and stolen.json().get("status") != "replaced"
    assert c.get("/gmp/meal-plans/active", headers=H(A)).json()["plan"]["plan_id"] == active["plan_id"]


def test_authentication_errors_never_echo_the_presented_token(env):
    token = "SECRET-token-should-never-be-echoed-7f3a"
    c = env["client"]
    for method, path in (("GET", "/gmp/meal-plans/active"), ("POST", "/gmp/meal-plans"),
                         ("GET", f"/gmp/clinician/patients/{A}/hold"), ("POST", "/gmp/meal-plans/holds/clear")):
        r = c.request(method, path, json={} if method == "POST" else None,
                      headers={"Authorization": f"Bearer {token}"})
        assert r.status_code in (401, 403, 422), (path, r.status_code)
        assert token not in r.text and token not in str(r.headers)


@pytest.mark.parametrize("tz", ["   ", " Asia/Bahrain ", "Asia/../etc", "\u0000", "x" * 64])
def test_odd_time_zones_are_refused_cleanly_never_a_server_error(env, tz):
    r = env["client"].post("/gmp/meal-plans", json={"request_id": "req-tz-00001", "duration_days": 7,
                                                    "start_date": fx.START.isoformat(), "time_zone": tz},
                           headers=H(A))
    assert r.status_code < 500, (tz, r.status_code)


@pytest.mark.parametrize("exclude", [["   "], ["MT-X"] * 60, ["../../etc"], [""]])
def test_odd_exclusion_lists_never_cause_a_server_error(env, exclude):
    plan = make_plan(env)
    r = env["client"].post(f"/gmp/meal-plans/{plan['plan_id']}/replacements/options",
                           json={"day_index": 2, "slot_id": "lunch", "exclude": exclude}, headers=H(A))
    assert r.status_code < 500, (exclude, r.status_code)
