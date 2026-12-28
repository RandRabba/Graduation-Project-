"""Unit tests of the REAL System Backend client (app/gmp/meal_plans/data_source.py SystemBackendClient) - its HTTP
contract with the DMS System Backend, through httpx.MockTransport (no network, no real System Backend).

What GMP sends:   GET <base>/api/v1/gmp/patient-data-bundle with the patient's own token and a fresh, single-purpose
                  service assertion; GET <base>/api/v1/gmp/doctor-authorization for hold clearance.
How answers map:  401/403/404 -> SourceRejected, network / timeout / 429 / 5xx -> SourceUnavailable, anything that is
                  not a valid bundle for THIS patient -> SourceInvalid (never used).
SYNTHETIC data only (tests/gmp_meal_plan_fixtures.py).
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")

import httpx  # noqa: E402
import jwt  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import gmp_meal_plan_fixtures as fx  # noqa: E402
from app.gmp.meal_plans import service_auth  # noqa: E402
from app.gmp.meal_plans.data_source import (BUNDLE_PATH, DOCTOR_PATH, SourceInvalid, SourceRejected,  # noqa: E402
                                            SourceUnavailable, SystemBackendClient)
from app.gmp.meal_plans.identity import VerifiedIdentity  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import gmp_meal_plans as r  # noqa: E402

SECRET = "unit-test-secret-unit-test-secret-0123456789"
BASE = "http://dms.test"
A, B = "patient-a", "patient-b"
ME = VerifiedIdentity(uid=A, token="patient-a-firebase-token")


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("DMS_GMP_SERVICE_SECRET", SECRET)


def bundle_json(uid=A) -> dict:
    return json.loads(fx.bundle(uid).model_dump_json())


def client_for(handler) -> tuple[SystemBackendClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request):
        seen.append(request)
        return handler(request)

    return SystemBackendClient(BASE, http=httpx.Client(transport=httpx.MockTransport(record))), seen


def decode(request: httpx.Request) -> dict:
    return jwt.decode(request.headers["X-DMS-Service-Assertion"], SECRET, algorithms=["HS256"],
                      audience=service_auth.SYSTEM, issuer=service_auth.GMP)


# --------------------------------------------------------------------------------------------- what GMP sends
def test_bundle_request_forwards_the_patients_token_and_a_bound_single_purpose_assertion():
    c, seen = client_for(lambda req: httpx.Response(200, json=bundle_json()))
    bundle = c.fetch_bundle(ME)
    assert bundle.patient_id == A
    req = seen[0]
    assert req.method == "GET" and str(req.url) == f"{BASE}{BUNDLE_PATH}"
    assert req.headers["Authorization"] == "Bearer patient-a-firebase-token"
    claims = decode(req)
    assert claims["sub"] == A and claims["purpose"] == "gmp.patient_bundle"
    assert claims["iss"] == "dms-gmp-backend" and claims["aud"] == "dms-system-backend"
    assert 0 < claims["exp"] - claims["iat"] <= service_auth.MAX_LIFETIME_SECONDS
    assert claims["jti"]


def test_every_request_gets_a_new_assertion_id():
    c, seen = client_for(lambda req: httpx.Response(200, json=bundle_json()))
    c.fetch_bundle(ME)
    c.fetch_bundle(ME)
    assert decode(seen[0])["jti"] != decode(seen[1])["jti"]          # the System Backend refuses replays


def test_doctor_authorization_request_and_answer():
    doctor = VerifiedIdentity(uid="doctor1", token="doctor-token")
    c, seen = client_for(lambda req: httpx.Response(200, json={"linked": True, "doctor_uid": "doctor1"}))
    assert c.linked_doctor(doctor, A) == "doctor1"
    req = seen[0]
    assert req.url.path == DOCTOR_PATH and req.url.params["patient_uid"] == A
    assert req.headers["Authorization"] == "Bearer doctor-token"
    claims = decode(req)
    assert claims["sub"] == A and claims["purpose"] == "gmp.doctor_link_check"


@pytest.mark.parametrize("answer", [{"linked": False, "doctor_uid": "doctor1"}, {"linked": True, "doctor_uid": "x"},
                                    {}])
def test_doctor_authorization_is_refused_unless_it_confirms_this_doctor(answer):
    c, _ = client_for(lambda req: httpx.Response(200, json=answer))
    with pytest.raises(SourceRejected):
        c.linked_doctor(VerifiedIdentity(uid="doctor1", token="t"), A)


# ---------------------------------------------------------------------------------------------- error mapping
@pytest.mark.parametrize("status", [401, 403, 404])
def test_refusals_are_not_retryable(status):
    c, _ = client_for(lambda req: httpx.Response(status, json={"detail": "refused"}))
    with pytest.raises(SourceRejected) as e:
        c.fetch_bundle(ME)
    assert e.value.status == status


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_overload_and_server_errors_are_retryable(status):
    c, _ = client_for(lambda req: httpx.Response(status, json={"detail": "busy"}))
    with pytest.raises(SourceUnavailable):
        c.fetch_bundle(ME)


@pytest.mark.parametrize("error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow"),
                                   httpx.ConnectTimeout("slow")])
def test_network_errors_and_timeouts_are_retryable(error):
    def fail(req):
        raise error
    c, _ = client_for(fail)
    with pytest.raises(SourceUnavailable):
        c.fetch_bundle(ME)


def test_no_configured_base_url_is_retryable_and_sends_nothing(monkeypatch):
    monkeypatch.delenv("DMS_SYSTEM_BACKEND_URL", raising=False)
    with pytest.raises(SourceUnavailable):
        SystemBackendClient().fetch_bundle(ME)


def test_the_configured_timeout_is_five_seconds():
    assert SystemBackendClient(BASE)._timeout == 5.0
    assert SystemBackendClient(BASE)._client().timeout.read == 5.0


# --------------------------------------------------------------------------------------- response validation
@pytest.mark.parametrize("response", [
    httpx.Response(200, content=b"<html>not json</html>"),
    httpx.Response(200, json={"schema_version": "1.0.0"}),                       # not a bundle
    httpx.Response(200, json={**bundle_json(), "unexpected": 1}),                # strict contract: extra field
    httpx.Response(204),
    httpx.Response(302, headers={"Location": "http://elsewhere.test"}),
])
def test_anything_but_a_valid_bundle_is_invalid_and_never_used(response):
    c, _ = client_for(lambda req: response)
    with pytest.raises(SourceInvalid):
        c.fetch_bundle(ME)


def test_a_bundle_for_another_patient_is_refused():
    c, _ = client_for(lambda req: httpx.Response(200, json=bundle_json(B)))
    with pytest.raises(SourceInvalid):
        c.fetch_bundle(ME)


def test_no_body_token_or_patient_value_is_logged(caplog):
    caplog.set_level("DEBUG")
    c, _ = client_for(lambda req: httpx.Response(200, json=bundle_json()))
    c.fetch_bundle(ME)
    c2, _ = client_for(lambda req: httpx.Response(500, text="internal detail patient-a"))
    with pytest.raises(SourceUnavailable):
        c2.fetch_bundle(ME)
    text = caplog.text
    assert "patient-a-firebase-token" not in text and SECRET not in text and A not in text


# ------------------------------------------------------------------------------- missing service configuration
def test_without_the_service_secret_nothing_is_sent_and_the_request_is_retryable(monkeypatch):
    monkeypatch.delenv("DMS_GMP_SERVICE_SECRET", raising=False)
    c, seen = client_for(lambda req: httpx.Response(200, json=bundle_json()))
    with pytest.raises(SourceUnavailable):
        c.fetch_bundle(ME)
    assert seen == []                                                             # no unsigned request leaves GMP


def test_a_meal_plan_request_without_the_service_secret_answers_503_not_500(store, monkeypatch):
    monkeypatch.delenv("DMS_GMP_SERVICE_SECRET", raising=False)
    c, seen = client_for(lambda req: httpx.Response(200, json=bundle_json()))
    app.dependency_overrides.update({r.get_token_verifier: lambda: fx.FakeVerifier(), r.get_data_source: lambda: c,
                                     r.get_engine_config: fx.engine})
    try:
        res = TestClient(app, raise_server_exceptions=False).post(
            "/gmp/meal-plans", headers={"Authorization": f"Bearer tok-{A}"},
            json={"request_id": "req-nosecret-01", "duration_days": 7, "start_date": fx.START.isoformat(),
                  "time_zone": "Asia/Bahrain"})
    finally:
        app.dependency_overrides.pop(r.get_token_verifier, None)
        app.dependency_overrides.pop(r.get_data_source, None)
        app.dependency_overrides.pop(r.get_engine_config, None)
    assert res.status_code == 503, res.text
    assert seen == []
