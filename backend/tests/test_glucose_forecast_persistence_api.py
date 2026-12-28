"""Phase 5.5 through the route: what is stored, duplicates, failures. SYNTHETIC DATA ONLY; in-memory FakeFirestore,
fake verifier, fake ML transport (the fixtures of test_glucose_forecast_api.py)."""
from __future__ import annotations

import copy
import json
from datetime import timedelta

from google.api_core.exceptions import ServiceUnavailable

from app.api.v1 import glucose_forecast as route
from app.main import app
from app.repositories.glucose_forecast_repository import GlucoseForecastRepository
from tests import ml_client_fakes as fx
from tests.ml_client_fakes import answer, recorded_body
from tests.test_glucose_forecast_api import (DAY0, SYNTH, a1_answer_for, echo_ok, env, no_network,  # noqa: F401
                                             post, put_readings, with_request_id)

COLLECTION = "glucoseForecasts"


def answers(env, n):
    """The fake ML service answers the next ``n`` requests (each answer consistent with its request)."""
    env.transport.__init__(*([echo_ok] * n))


def forecasts(db, uid=SYNTH):
    return {path[3]: doc for path, doc in db._store.items() if path[:3] == ("patients", uid, COLLECTION)}


# ============================================================================================ what is stored
def test_ready_is_stored_and_the_response_is_the_stored_record(env):
    body = post(env).json()
    (record_id, record), = forecasts(env.db).items()
    f = body["forecast"]
    assert body["status"] == "ready" and record["status"] == "ready"
    assert (f["predictionId"], f["generatedAt"], f["valueMgDl"], f["readingsUsed"], f["historyReadings"]) == (
        record["predictionId"], record["generatedAt"], record["valueMgDl"], record["readingsUsed"],
        record["historyReadings"])
    assert (body["requestId"], body["correlationId"], f["requestedAt"], f["olderReadingsNotSent"]) == (
        record["requestId"], record["correlationId"], record["requestedAt"], record["olderReadingsNotSent"])
    assert record["patientUid"] == SYNTH and record["readingIds"] == sorted(record["readingIds"])
    assert set(body) == {"status", "contractVersion", "requestId", "correlationId", "forecast", "labels", "reasons"}


def test_ml_decided_not_available_is_stored(env):
    def na(request):
        b = recorded_body("not_available")
        b["request_id"] = json.loads(request.body)["request_id"]
        b["reasons"][0].update(required=20, provided=16)
        return answer(200, b)
    env.transport.__init__(na)
    body = post(env).json()
    (record,) = forecasts(env.db).values()
    assert body["status"] == "not_available" and body["decidedBy"] == "ml_service"
    assert record["status"] == "not_available"
    assert record["reasons"] == [{"code": "insufficient_history", "required": 20, "provided": 16}]
    assert body["requestId"] == record["requestId"] and body["correlationId"] == record["correlationId"]


def test_backend_not_available_needs_action_and_failures_are_never_stored(env):
    env.db.put("patients", SYNTH, "readings", "manual-dup", {"value": 120.0, "at": DAY0 + timedelta(days=2, hours=2),
                                                             "source": "manual", "timing": "fasting"})
    assert post(env).json()["status"] == "needs_action"
    del env.db._store[("patients", SYNTH, "readings", "manual-dup")]
    for item in (fx.rate_limited(), with_request_id("model_unavailable"), fx.client_timeout("read")):
        env.transport.__init__(item)
        assert post(env).json()["status"] == "temporarily_unavailable"
    for path in [p for p in env.db._store if p[:3] == ("patients", SYNTH, "readings")][3:]:
        del env.db._store[path]                                           # 3 readings left: backend not_available
    assert post(env).json()["decidedBy"] == "backend"
    assert forecasts(env.db) == {}


def test_unverified_accounts_store_nothing(env):
    env.registry.uids.clear()
    post(env)
    assert forecasts(env.db) == {}


# ============================================================================================ duplicates
def test_identical_request_returns_the_stored_forecast_not_a_new_one(env):
    answers(env, 2)
    first = post(env).json()
    stored = copy.deepcopy(forecasts(env.db))
    second = post(env).json()
    assert len(env.transport.requests) == 2                               # the ML was asked again (live check) ...
    assert forecasts(env.db) == stored                                    # ... but nothing new was written
    assert second == first                                                # the canonical stored forecast
    sent_ids = [json.loads(r.body)["request_id"] for r in env.transport.requests]
    assert sent_ids[0] != sent_ids[1] and second["requestId"] == sent_ids[0]


def test_a_concurrent_winner_is_returned_as_stored(env):
    """Simulates a concurrent identical request that stored its record first, with ITS ML prediction id."""
    answers(env, 2)
    post(env)
    (record_id, record), = forecasts(env.db).items()
    winner = {**record, "predictionId": "pred_" + "c" * 32, "generatedAt": "2026-12-17T10:00:00.123456Z",
              "correlationId": "concurrent-winner-0001", "requestId": "a1-concurrent-winner"}
    env.db._store[("patients", SYNTH, COLLECTION, record_id)] = winner
    body = post(env).json()
    assert (body["forecast"]["predictionId"], body["forecast"]["generatedAt"], body["correlationId"],
            body["requestId"]) == ("pred_" + "c" * 32, "2026-12-17T10:00:00.123456Z", "concurrent-winner-0001",
                                   "a1-concurrent-winner")
    assert env.db._store[("patients", SYNTH, COLLECTION, record_id)] == winner     # unchanged


def test_changed_readings_make_a_new_record_and_keep_the_old_one(env):
    answers(env, 2)
    post(env)
    old = copy.deepcopy(forecasts(env.db))
    put_readings(env.db, SYNTH, 1, start=16)                              # a new fasting day
    body = post(env).json()
    now = forecasts(env.db)
    assert len(now) == 2 and all(now[k] == v for k, v in old.items())
    assert body["forecast"]["historyReadings"] == 17


def test_a_corrected_reading_value_makes_a_new_record(env):
    answers(env, 2)
    post(env)
    path = sorted(p for p in env.db._store if p[:3] == ("patients", SYNTH, "readings"))[5]
    env.db._store[path] = {**env.db._store[path], "value": 133.0}
    post(env)
    assert len(forecasts(env.db)) == 2


def test_a_new_method_version_never_overwrites_history(env):
    post(env)
    old = copy.deepcopy(forecasts(env.db))

    def v110(request):
        b = json.loads(a1_answer_for(request.body).body)
        b["method"]["version"] = "1.1.0"
        return answer(200, b)
    env.transport.__init__(v110)
    body = post(env).json()
    now = forecasts(env.db)
    assert len(now) == 2 and all(now[k] == v for k, v in old.items())
    assert body["forecast"]["method"]["version"] == "1.1.0"
    assert {r["methodVersion"] for r in now.values()} == {"1.0.0", "1.1.0"}


# ============================================================================================ failures
def test_storage_failure_is_503_and_leaves_no_record(env):
    class Down(GlucoseForecastRepository):
        def create_or_get(self, *a, **k):
            raise ServiceUnavailable("projects/x/databases internal detail")
    app.dependency_overrides[route.get_forecast_repository] = lambda: Down(env.db)
    r = post(env)
    assert r.status_code == 503 and r.json() == {"detail": "The glucose forecast could not be saved. Try again."}
    assert "pred_" not in r.text and forecasts(env.db) == {}


def test_a_tampered_or_foreign_stored_record_is_never_served(env):
    answers(env, 6)
    post(env)
    (record_id, record), = forecasts(env.db).items()
    for bad in ({**record, "patientUid": "someone-else"}, {**record, "valueMgDl": "102"},
                {**record, "inputFingerprint": "0" * 64}, {**record, "clinicalUse": True},
                {**record, "invalidatedAt": "2026-12-17T00:00:00Z", "invalidationReason": "x"}):
        env.db._store[("patients", SYNTH, COLLECTION, record_id)] = bad
        r = post(env)
        assert r.status_code == 503 and "pred_" not in r.text
        assert env.db._store[("patients", SYNTH, COLLECTION, record_id)] == bad     # never repaired


def test_a_record_that_vanishes_after_create_reports_existing_is_503(env):
    class Vanished(GlucoseForecastRepository):
        def create_or_get(self, *a, **k):
            from app.repositories.glucose_forecast_repository import StoredForecastMissing
            raise StoredForecastMissing("gone")
    app.dependency_overrides[route.get_forecast_repository] = lambda: Vanished(env.db)
    assert post(env).status_code == 503


# ============================================================================================ ownership
def test_records_are_written_only_under_the_caller(env):
    put_readings(env.db, "p1", 20)
    post(env)
    assert len(forecasts(env.db)) == 1 and forecasts(env.db, "p1") == {}
    assert {p[:3] for p in env.db._store if len(p) == 4 and p[2] == COLLECTION} == {("patients", SYNTH, COLLECTION)}
