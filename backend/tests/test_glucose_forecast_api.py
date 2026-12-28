"""Phase 5.4: POST /api/v1/me/glucose-forecast/fasting. SYNTHETIC DATA ONLY: in-memory FakeFirestore, fake verifier,
fake ML transport. No real Firestore, no network.

"synth1" is a synthetic test patient ONLY because the test verifier below says so; nothing in its profile or readings
is proof (and some tests put misleading flags there on purpose).
"""
from __future__ import annotations

import copy
import json
import logging
import socket
import sys
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from google.api_core.exceptions import ServiceUnavailable

from app.api.v1 import glucose_forecast as route
from app.core.config import Settings, settings
from app.main import app
from app.repositories.doctor_repository import DoctorRepository
from app.services.glucose_forecast.client import GlucoseForecastClient
from app.services.glucose_forecast.provenance import NoVerifiedSyntheticAccounts
from tests import conftest
from tests import ml_client_fakes as fx
from tests.conftest import auth
from tests.ml_client_fakes import TEST_KEY, FakeTransport, answer, recorded, recorded_body

UTC = timezone.utc
PATH = "/api/v1/me/glucose-forecast/fasting"
SYNTH = "synth1"
DAY0 = datetime(2026, 3, 1, 6, 30, tzinfo=UTC)
NOW = datetime(2027, 6, 1, 9, 0, tzinfo=UTC)          # after every synthetic reading below


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fails any real connection. The only connect allowed is Python's own socketpair() (on Windows the asyncio
    event loop that TestClient uses builds its internal wake-up pipe from a loopback socket pair)."""
    original = socket.socket.connect

    def guarded(self, address):
        if "socketpair" in sys._getframe(1).f_code.co_name:
            return original(self, address)
        raise AssertionError("a real network connection was attempted")

    def refuse(*a, **k):
        raise AssertionError("a real network connection was attempted")
    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)


class Registry:
    def __init__(self, *uids):
        self.uids, self.asked = set(uids), []

    def is_verified_synthetic_account(self, uid):
        self.asked.append(uid)
        return uid in self.uids


class SpyReadings(DoctorRepository):
    def __init__(self, db):
        super().__init__(db)
        self.calls = []

    def readings(self, patient_uid, **kw):
        self.calls.append((patient_uid, kw))
        return super().readings(patient_uid, **kw)


def a1_answer_for(request_body: bytes) -> fx.TransportResponse:
    """A contract-consistent synthetic A1 answer to whatever request was sent (test stand-in for the ML service)."""
    req = json.loads(request_body)
    readings = req["readings"]
    used = readings[-7:]
    at = lambda r: datetime.fromisoformat(r["at"].replace("Z", "+00:00"))
    body = recorded_body("ok")
    body["request_id"] = req["request_id"]
    body["result"] = {
        "value_mg_dl": sum(r["value"] for r in used) / len(used), "readings_used": len(used),
        "history_readings": len(readings), "latest_reading_at": used[-1]["at"],
        "latest_reading_age_hours": (at({"at": req["requested_at"]}) - at(used[-1])).total_seconds() / 3600,
        "span_of_readings_used_days": (at(used[-1]) - at(used[0])).total_seconds() / 86400}
    return answer(200, body)


def echo_ok(request):
    return a1_answer_for(request.body)


def with_request_id(name):
    def respond(request):
        body = recorded_body(name)
        if body.get("request_id") is not None:
            body["request_id"] = json.loads(request.body)["request_id"]
        base = recorded(name)
        return fx.TransportResponse(base.status, base.headers, json.dumps(body).encode())
    return respond


def put_readings(db, uid, n, start=0, **extra):
    for i in range(start, start + n):
        at = DAY0 + timedelta(days=i)
        db.put("patients", uid, "readings", f"manual-{int(at.timestamp())}",
               {"value": 100.0 + (i % 5), "at": at, "source": "manual", "timing": "fasting", **extra})


@pytest.fixture
def env(db, client, monkeypatch):
    """Route ON, synth1 verified by the test registry, a fake ML client, a fixed clock. Tests change pieces."""
    monkeypatch.setitem(conftest.TOKENS, "synth-token", {"uid": SYNTH, "email": "synth1@example.test"})
    db.put("users", SYNTH, {"role": "patient", "email": "synth1@example.test", "timeZone": "UTC"})
    put_readings(db, SYNTH, 16)
    state = type("Env", (), {})()
    state.db, state.client = db, client
    state.registry = Registry(SYNTH)
    state.transport = FakeTransport(echo_ok)
    state.ml = GlucoseForecastClient(state.transport, TEST_KEY)
    state.readings = SpyReadings(db)
    state.provider_calls = 0

    def provider():
        state.provider_calls += 1
        return state.ml

    app.dependency_overrides.update({
        route.get_route_enabled: lambda: True,
        route.get_synthetic_verifier: lambda: state.registry,
        route.get_client_provider: lambda: provider,
        route.get_reading_repository: lambda: state.readings,
        route.get_now: lambda: NOW,
    })
    return state


def post(env, token="synth-token", **kw):
    return env.client.post(PATH, headers=auth(token), **kw)


# ============================================================================================ authentication
def test_unauthenticated_requests_are_rejected(env):
    assert env.client.post(PATH).status_code == 401
    assert env.client.post(PATH, headers=auth("not-a-token")).status_code == 401
    assert env.readings.calls == [] and env.transport.requests == []


@pytest.mark.parametrize("token", ["doctor-token", "caregiver-token", "ghost-token"])
def test_only_patients_may_call(env, token):
    r = post(env, token)
    assert r.status_code == 403
    assert env.readings.calls == [] and env.registry.asked == [] and env.transport.requests == []


def test_a_patient_cannot_choose_another_uid_or_data_use(env):
    r = post(env, params={"uid": "p1", "patient_id": "p1", "data_use": "clinical"},
             json={"uid": "p1", "patientUid": "p1", "data_use": "clinical", "role": "doctor", "synthetic": True})
    assert r.status_code == 200 and r.json()["status"] == "ready"
    assert [c[0] for c in env.readings.calls] == [SYNTH] and env.registry.asked[0] == SYNTH
    sent = json.loads(env.transport.requests[0].body)
    assert sent["data_use"] == "synthetic_test" and len(sent["readings"]) == 16


def test_the_authenticated_uid_is_the_only_one_read(env):
    put_readings(env.db, "p1", 20)                          # another patient with plenty of readings
    r = post(env)
    assert env.readings.calls == [(SYNTH, {"limit": route.READING_READ_LIMIT + 1})]
    assert r.json()["forecast"]["historyReadings"] == 16


def test_another_patient_who_is_not_registered_gets_nothing(env):
    put_readings(env.db, "p1", 20)
    r = post(env, "patient-token")                          # p1: a real-looking patient, not in the registry
    assert r.status_code == 200 and r.json()["status"] == "needs_action"
    assert env.readings.calls == [] and env.transport.requests == []


# ============================================================================================ feature flag
def test_route_is_disabled_by_default():
    assert Settings(_env_file=None).GLUCOSE_FORECAST_ROUTE_ENABLED is False
    assert route.get_route_enabled() is settings.GLUCOSE_FORECAST_ROUTE_ENABLED


def test_disabled_route_reads_nothing_and_calls_nothing(env):
    del app.dependency_overrides[route.get_route_enabled]   # the real setting (off)
    r = post(env)
    assert r.status_code == 503 and r.json() == {"detail": "Glucose forecasting is not available"}
    assert env.readings.calls == [] and env.registry.asked == [] and env.transport.requests == []
    assert env.provider_calls == 0


def test_the_route_flag_is_separate_from_the_ml_client_flag():
    defaults = Settings(_env_file=None)
    assert defaults.ML_SERVICE_ENABLED is False and defaults.GLUCOSE_FORECAST_ROUTE_ENABLED is False


def test_route_on_but_ml_client_off_is_service_disabled(env):
    app.dependency_overrides[route.get_client_provider] = lambda: (lambda: None)
    r = post(env)
    assert r.json() == {"status": "temporarily_unavailable", "cause": "service_disabled",
                        "reasons": [], "retry": {"guidance": "never", "outcomeUncertain": False}}


# ============================================================================================ provenance
def test_production_verifier_rejects_and_reads_nothing(env):
    del app.dependency_overrides[route.get_synthetic_verifier]
    assert isinstance(route.get_synthetic_verifier(), NoVerifiedSyntheticAccounts)
    snapshot = copy.deepcopy(env.db._store)
    r = post(env)
    assert r.json()["status"] == "needs_action" and r.json()["reasons"] == [{"code": "synthetic_provenance_unverified"}]
    assert env.readings.calls == [] and env.transport.requests == [] and env.provider_calls == 0
    assert env.db._store == snapshot


@pytest.mark.parametrize("verifier, code", [
    (None, "synthetic_verifier_unavailable"),
    (type("Broken", (), {"is_verified_synthetic_account": lambda self, uid: 1 / 0})(),
     "synthetic_verifier_unavailable"),
    (type("Truthy", (), {"is_verified_synthetic_account": lambda self, uid: "yes"})(),
     "synthetic_provenance_unverified"),
])
def test_verifier_problems_fail_closed(env, verifier, code):
    app.dependency_overrides[route.get_synthetic_verifier] = lambda: verifier
    r = post(env)
    assert r.status_code == 200 and r.json()["reasons"] == [{"code": code}]
    assert env.readings.calls == [] and env.transport.requests == []


def test_profile_and_reading_flags_never_bypass_verification(env):
    env.registry.uids.clear()
    env.db.put("users", SYNTH, {"role": "patient", "email": "synthetic@example.test", "timeZone": "UTC",
                                "synthetic": True, "syntheticTestAccount": True, "data_use": "synthetic_test"})
    put_readings(env.db, SYNTH, 16, synthetic=True, data_use="synthetic_test")
    r = post(env, json={"synthetic": True})
    assert r.json()["reasons"] == [{"code": "synthetic_provenance_unverified"}]
    assert env.readings.calls == [] and env.transport.requests == []


def test_the_test_verifier_authorises_the_synthetic_fixture(env):
    r = post(env)
    assert r.status_code == 200 and r.json()["status"] == "ready" and env.registry.asked[0] == SYNTH


# ============================================================================================ selection
def test_ready_response_end_to_end(env):
    r = post(env)
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ready"
    assert len(env.transport.requests) == 1 and env.provider_calls == 1
    sent = json.loads(env.transport.requests[0].body)
    assert sent["time_zone"] == "UTC" and sent["readings"][0]["at"] == "2026-03-01T06:30:00Z"
    f = body["forecast"]
    assert (f["valueMgDl"], f["unit"], f["readingsUsed"], f["historyReadings"], f["olderReadingsNotSent"]) == (
        pytest.approx(sum(100.0 + (i % 5) for i in range(9, 16)) / 7), "mg/dL", 7, 16, 0)
    assert f["method"] == {"id": "a1_fasting_mean_last_7", "version": "1.0.0", "kind": "statistical_rule"}
    assert f["latestReadingAt"] == "2026-03-16T06:30:00Z" and f["timeZone"] == "UTC"
    assert set(f["evaluationReference"]) == {"basis", "testPatients", "testForecasts", "pooledMaeMgDl",
                                             "pooledRmseMgDl", "perPatientMaeMedianMgDl", "note"}
    assert body["labels"]["syntheticBasis"] is True and body["labels"]["clinicalUse"] is False
    assert body["contractVersion"] == "1.0" and body["requestId"] == sent["request_id"]
    assert body["correlationId"] and "results_phase3" not in r.text          # no internal file path


def test_duplicate_local_day_needs_action(env):
    env.db.put("patients", SYNTH, "readings", "manual-extra",
               {"value": 120.0, "at": DAY0 + timedelta(days=4, hours=3), "source": "manual", "timing": "fasting"})
    body = post(env).json()
    assert body["status"] == "needs_action" and body["reasons"][0]["code"] == "duplicate_fasting_day"
    assert body["reasons"][0]["localDates"] == ["2026-03-05"] and len(body["reasons"][0]["readingIds"]) == 2
    assert env.transport.requests == [] and env.provider_calls == 0


@pytest.mark.parametrize("tz, code", [(None, "time_zone_missing"), ("Mars/Olympus", "time_zone_invalid"),
                                      ("asia/hebron", "time_zone_invalid")])
def test_time_zone_problems_need_action(env, tz, code):
    env.db.put("users", SYNTH, {"role": "patient", "email": "synth1@example.test", "timeZone": tz})
    body = post(env).json()
    assert body["status"] == "needs_action" and body["reasons"] == [{"code": code}]
    assert env.transport.requests == []


@pytest.mark.parametrize("value", [25.0, 450.0])
def test_out_of_range_values_need_action(env, value):
    env.db.put("patients", SYNTH, "readings", "manual-low",
               {"value": value, "at": DAY0 + timedelta(days=30), "source": "manual", "timing": "fasting"})
    body = post(env).json()
    assert body["status"] == "needs_action"
    assert body["reasons"] == [{"code": "value_out_of_range", "readingIds": ["manual-low"]}]
    assert env.transport.requests == []


def test_insufficient_history_is_not_available_without_a_call(env):
    env.db._store.clear()
    env.db.put("users", SYNTH, {"role": "patient", "email": "synth1@example.test", "timeZone": "UTC"})
    put_readings(env.db, SYNTH, 9)
    body = post(env).json()
    assert body == {"status": "not_available", "decidedBy": "backend", "labels": {"syntheticBasis": True,
                                                                                 "clinicalUse": False},
                    "reasons": [{"code": "insufficient_history", "required": 14, "provided": 9}]}
    assert env.transport.requests == [] and env.provider_calls == 0


def test_more_than_400_readings_sends_the_newest_400(env):
    put_readings(env.db, SYNTH, 405 - 16, start=16)
    body = post(env).json()
    sent = json.loads(env.transport.requests[0].body)["readings"]
    assert len(sent) == 400 and sent[0]["at"] == (DAY0 + timedelta(days=5)).isoformat().replace("+00:00", "Z")
    assert body["status"] == "ready" and body["forecast"]["olderReadingsNotSent"] == 5
    assert body["forecast"]["historyReadings"] == 400


def test_more_readings_than_the_read_limit_need_action(env, monkeypatch):
    monkeypatch.setattr(route, "READING_READ_LIMIT", 10)
    body = post(env).json()
    assert body["reasons"] == [{"code": "reading_history_too_large"}] and env.transport.requests == []
    assert env.readings.calls == [(SYNTH, {"limit": 11})]


# ============================================================================================ ML outcomes / errors
def test_valid_not_available_from_the_ml_service(env):
    def na(request):
        body = recorded_body("not_available")
        body["request_id"] = json.loads(request.body)["request_id"]
        body["reasons"][0].update(required=20, provided=16)
        return answer(200, body)
    env.transport.__init__(na)
    body = post(env).json()
    assert body["status"] == "not_available" and body["decidedBy"] == "ml_service"
    assert body["reasons"] == [{"code": "insufficient_history", "required": 20, "provided": 16}]
    assert "forecast" not in body and len(env.transport.requests) == 1


@pytest.mark.parametrize("name, cause, guidance", [
    ("model_unavailable", "service_unavailable", "later"), ("internal_error", "service_error", "never"),
    ("unauthorized", "configuration_error", "never"), ("not_found", "integration_defect", "never"),
    ("request_timeout", "timeout", "at_most_once"),
])
def test_ml_failures_are_normalised_and_never_retried(env, name, cause, guidance):
    env.transport.__init__(with_request_id(name))
    body = post(env).json()
    assert body["status"] == "temporarily_unavailable" and body["cause"] == cause
    assert body["retry"]["guidance"] == guidance and len(env.transport.requests) == 1
    assert "forecast" not in body


def test_rate_limit_keeps_retry_after(env):
    env.transport.__init__(fx.rate_limited())
    body = post(env).json()
    assert body["cause"] == "rate_limited" and body["retry"] == {"guidance": "after_retry_after", "afterSeconds": 60,
                                                                  "outcomeUncertain": False}


def test_timeout_and_connection_failures(env):
    env.transport.__init__(fx.client_timeout("read"))
    assert post(env).json()["retry"]["outcomeUncertain"] is True
    env.transport.__init__(fx.connection_failure("connect"))
    body = post(env).json()
    assert body["cause"] == "service_unreachable" and len(env.transport.requests) == 1


def test_inconsistent_ml_answer_is_temporarily_unavailable(env):
    env.transport.__init__(lambda request: answer(200, {**json.loads(a1_answer_for(request.body).body),
                                                        "result": {**recorded_body("ok")["result"],
                                                                   "value_mg_dl": 900.0}}))
    body = post(env).json()
    assert (body["status"], body["cause"], body["detail"]) == ("temporarily_unavailable", "invalid_response",
                                                               "result_out_of_supported_range")
    assert "900" not in json.dumps(body)


def test_ml_rejection_of_patient_data_needs_action_with_fields(env):
    env.transport.__init__(with_request_id("invalid_ambiguous_day"))
    body = post(env).json()
    assert body["status"] == "needs_action" and body["detail"] == "ml_input_rejected"
    assert body["reasons"] == [{"code": "ambiguous_fasting_day", "fields": ["readings[5].at"]}]
    assert "must choose" not in json.dumps(body)


def test_a_misconfigured_ml_client_is_configuration_error_without_details(env, caplog):
    def broken():
        raise ValueError(f"ML_SERVICE_API_KEY {TEST_KEY} C:/secret/path")
    app.dependency_overrides[route.get_client_provider] = lambda: broken
    caplog.set_level(logging.INFO)
    r = post(env)
    assert r.json()["cause"] == "configuration_error"
    for text in (r.text, caplog.text):
        assert TEST_KEY not in text and "secret" not in text


def test_firestore_failure_is_503_without_details(env):
    class Down(SpyReadings):
        def readings(self, patient_uid, **kw):
            raise ServiceUnavailable("projects/x/databases/(default) internal detail")
    app.dependency_overrides[route.get_reading_repository] = lambda: Down(env.db)
    r = post(env)
    assert r.status_code == 503 and r.json() == {"detail": "Glucose readings cannot be reached right now"}
    assert env.transport.requests == []


# ============================================================================================ data safety
def test_every_outcome_serialises_with_its_own_parts_only(env):
    ready = post(env).json()
    env.db.put("users", SYNTH, {"role": "patient", "email": "synth1@example.test"})
    needs = post(env).json()
    env.transport.__init__(fx.rate_limited())
    env.db.put("users", SYNTH, {"role": "patient", "email": "synth1@example.test", "timeZone": "UTC"})
    down = post(env).json()
    assert set(ready) == {"status", "contractVersion", "requestId", "correlationId", "forecast", "labels",
                          "reasons"}
    assert set(needs) == {"status", "detail", "reasons"}
    assert set(down) == {"status", "correlationId", "cause", "retry", "reasons"}


def test_only_the_intended_forecast_record_is_written(env):
    """Phase 5.5 (updated from Phase 5.4's "no Firestore writes"): a ready forecast writes exactly ONE document,
    patients/{uid}/glucoseForecasts/{recordId}; an identical repeat and a failed ML call write nothing more, and no
    other document is touched."""
    snapshot = copy.deepcopy(env.db._store)
    env.transport.__init__(echo_ok, echo_ok, fx.rate_limited())          # ready, identical repeat, ML failure
    statuses = [post(env).json()["status"] for _ in range(3)]
    assert statuses == ["ready", "ready", "temporarily_unavailable"] and len(env.transport.requests) == 3
    new = {path: doc for path, doc in env.db._store.items() if path not in snapshot}
    assert {path[:3] for path in new} == {("patients", SYNTH, "glucoseForecasts")} and len(new) == 1
    assert all(env.db._store[path] == doc for path, doc in snapshot.items())    # nothing else changed


def test_no_key_readings_or_uid_in_responses_or_logs(env, caplog):
    caplog.set_level(logging.DEBUG)
    r = post(env)
    assert TEST_KEY not in r.text
    for secret in (TEST_KEY, SYNTH, "synth1@example.test", "manual-", "100.0", "Asia/Hebron"):
        assert secret not in caplog.text
    assert "glucose_a1_result status=ready" in caplog.text


def test_unexpected_exceptions_do_not_leak(env):
    class Exploding:
        def predict_fasting(self, request, correlation_id=None):
            raise RuntimeError(f"Traceback C:/internal/path {TEST_KEY}")
    app.dependency_overrides[route.get_client_provider] = lambda: (lambda: Exploding())
    r = post(env)
    assert r.json()["cause"] == "unexpected_failure"
    assert "internal" not in r.text and TEST_KEY not in r.text and "Traceback" not in r.text


def test_the_network_guard_blocks_a_real_ml_call():
    from app.services.glucose_forecast.transport import HttpxTransport, TransportRequest
    transport = HttpxTransport("http://127.0.0.1:9", connect_timeout_seconds=0.2, read_timeout_seconds=0.5)
    with pytest.raises(AssertionError, match="real network connection"):
        transport.send(TransportRequest("POST", "/x", {}, b"{}"))
    transport.close()
    with pytest.raises(AssertionError, match="real network connection"):
        socket.create_connection(("127.0.0.1", 9))


def test_phase_5_2_checks_provenance_again_with_the_same_verifier(env):
    """Defence in depth: a verifier that says yes only once (e.g. an account removed from a registry in between)
    still ends in needs_action, because Phase 5.2 asks the SAME verifier again before selecting readings."""
    class Once:
        def __init__(self):
            self.calls = 0

        def is_verified_synthetic_account(self, uid):
            self.calls += 1
            return self.calls == 1
    once = Once()
    app.dependency_overrides[route.get_synthetic_verifier] = lambda: once
    body = post(env).json()
    assert once.calls == 2 and body["reasons"] == [{"code": "synthetic_provenance_unverified"}]
    assert env.transport.requests == []
