"""Phase 5.5: stored glucose forecast records (pure builder + repository). SYNTHETIC DATA ONLY; in-memory FakeFirestore.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import threading
from datetime import datetime, timezone

import pytest
from google.cloud import firestore

from app.repositories.glucose_forecast_repository import GlucoseForecastRepository
from app.services.glucose_forecast.outcomes import (ForecastNeedsAction, ForecastNotAvailable, ForecastReady,
                                                    ForecastTemporarilyUnavailable, NotAvailableReason,
                                                    run_fasting_forecast)
from app.services.glucose_forecast.client import GlucoseForecastClient
from app.services.glucose_forecast.records import (NOT_AVAILABLE_FIELDS, READY_FIELDS, StoredForecastInvalid,
                                                   build_record, check_record, input_fingerprint, is_persistable,
                                                   record_id_for, result_from_record)
from app.services.glucose_forecast.selection import A1Ready, prepare_fasting_request
from tests.fake_firestore import FakeFirestore
from tests.ml_client_fakes import TEST_KEY, FakeTransport, answer, recorded, recorded_body, recorded_request

UID = "synthetic-test-patient-01"


def preparation(request=None, ids=None, older=0):
    request = request or recorded_request("ok")
    ids = ids or tuple(f"manual-{i}" for i in range(len(request["readings"])))
    return A1Ready(request=request, request_id=request["request_id"], time_zone=request["time_zone"],
                   reading_ids=ids, older_readings_not_sent=older)


def ready_result(prep=None):
    prep = prep or preparation()
    client = GlucoseForecastClient(FakeTransport(recorded("ok")), TEST_KEY,
                                   correlation_id_factory=lambda: "synthetic-cid-0001")
    result = run_fasting_forecast(prep, client)
    assert isinstance(result, ForecastReady)
    return result


def ml_not_available(prep):
    body = recorded_body("not_available")
    body["request_id"] = prep.request["request_id"]
    body["reasons"][0].update(required=20, provided=len(prep.request["readings"]))
    client = GlucoseForecastClient(FakeTransport(answer(200, body)), TEST_KEY,
                                   correlation_id_factory=lambda: "synthetic-cid-0002")
    result = run_fasting_forecast(prep, client)
    assert isinstance(result, ForecastNotAvailable) and result.decided_by == "ml_service"
    return result


# ============================================================================================ what is stored
def test_only_ready_and_ml_decided_not_available_are_persistable():
    prep = preparation()
    assert is_persistable(ready_result(prep)) and is_persistable(ml_not_available(prep))
    backend_na = ForecastNotAvailable(decided_by="backend", reasons=(NotAvailableReason("insufficient_history", 14, 9),))
    assert not is_persistable(backend_na)
    assert not is_persistable(ForecastNotAvailable(decided_by="ml_service", reasons=(), prediction_id=None))
    assert not is_persistable(ForecastNotAvailable(decided_by="ml_service", reasons=(), prediction_id="pred_x"))
    assert not is_persistable(ForecastNeedsAction(codes=("duplicate_fasting_day",)))
    assert not is_persistable(ForecastTemporarilyUnavailable(cause="rate_limited", retry_guidance="after_retry_after"))
    with pytest.raises(ValueError):
        build_record(backend_na, prep, UID)


# ============================================================================================ fingerprint
def test_fingerprint_ignores_request_id_and_time_of_request():
    request = recorded_request("ok")
    other = {**request, "request_id": "another-request-01", "requested_at": "2027-01-01T00:00:00Z"}
    ids = tuple(f"manual-{i}" for i in range(16))
    assert input_fingerprint(request, ids) == input_fingerprint(other, ids)


@pytest.mark.parametrize("change", [
    lambda r, ids: (r["readings"][3].update(value=111.0), ids),
    lambda r, ids: (r["readings"][3].update(at="2026-03-04T06:31:00Z"), ids),
    lambda r, ids: (None, ids[:3] + ("manual-x",) + ids[4:]),
    lambda r, ids: (r.update(time_zone="Asia/Hebron"), ids),
    lambda r, ids: (r["readings"].pop(0), ids[1:]),
    lambda r, ids: (r.update(contract_version="1.1"), ids),
])
def test_fingerprint_changes_with_any_input(change):
    request, ids = recorded_request("ok"), tuple(f"manual-{i}" for i in range(16))
    before = input_fingerprint(request, ids)
    changed = recorded_request("ok")
    _, new_ids = change(changed, ids)
    assert input_fingerprint(changed, new_ids) != before


def test_fingerprint_is_stable_whatever_order_the_readings_were_stored_in():
    request = recorded_request("ok")
    docs = [{"id": f"manual-{i}", "value": r["value"], "source": "manual", "timing": "fasting",
             "at": datetime.fromisoformat(r["at"].replace("Z", "+00:00"))} for i, r in enumerate(request["readings"])]

    class Registry:
        def is_verified_synthetic_account(self, uid):
            return True
    kw = dict(patient_uid=UID, profile={"timeZone": "UTC"}, verifier=Registry(),
              requested_at=datetime(2026, 3, 16, 8, 30, tzinfo=timezone.utc))
    a = prepare_fasting_request(readings=docs, request_id="r-0000001", **kw)
    b = prepare_fasting_request(readings=docs[::-1], request_id="r-0000002", **kw)
    assert input_fingerprint(a.request, a.reading_ids) == input_fingerprint(b.request, b.reading_ids)


def test_fingerprint_needs_one_id_per_reading():
    with pytest.raises(ValueError):
        input_fingerprint(recorded_request("ok"), ("only-one",))


def test_record_id_depends_on_method_and_contract_version():
    fp = "f" * 64
    base = record_id_for(fp, "a1_fasting_mean_last_7", "1.0.0", "1.0")
    assert base.startswith("a1-") and len(base) == 67 and base == record_id_for(fp, "a1_fasting_mean_last_7", "1.0.0", "1.0")
    assert len({base, record_id_for(fp, "a1_fasting_mean_last_7", "1.1.0", "1.0"),
                record_id_for(fp, "other_method", "1.0.0", "1.0"), record_id_for("e" * 64, "a1_fasting_mean_last_7",
                                                                                 "1.0.0", "1.0")}) == 4


# ============================================================================================ record schema
def test_ready_record_fields_and_values():
    prep = preparation(older=3)
    result = ready_result(prep)
    record_id, record = build_record(result, prep, UID)
    assert set(record) == READY_FIELDS
    assert record_id == record_id_for(record["inputFingerprint"], "a1_fasting_mean_last_7", "1.0.0", "1.0")
    assert (record["status"], record["predictionId"], record["valueMgDl"], record["unit"]) == (
        "ready", result.prediction_id, 102.0, "mg/dL")
    assert (record["patientUid"], record["dataUse"], record["syntheticBasis"], record["clinicalUse"]) == (
        UID, "synthetic_test", True, False)
    assert record["readingIds"] == list(prep.reading_ids) and record["olderReadingsNotSent"] == 3
    assert record["requestedAt"] == "2026-03-16T08:30:00Z" and record["generatedAt"] == result.generated_at
    assert set(record["evaluationReference"]) == {"basis", "testPatients", "testForecasts", "pooledMaeMgDl",
                                                  "pooledRmseMgDl", "perPatientMaeMedianMgDl", "note"}
    assert not {"invalidatedAt", "invalidationReason", "createdAt", "supersededBy", "latencyMs",
                "serviceVersion"} & set(record)


def test_records_hold_no_reading_values_paths_messages_or_keys():
    prep = preparation()
    _, record = build_record(ready_result(prep), prep, UID)
    text = json.dumps(record)
    assert "results_phase3" not in text and "source" not in record["evaluationReference"]
    assert TEST_KEY not in text and '"value"' not in text and '"readings"' not in text
    sent_values = {r["value"] for r in prep.request["readings"]} - {record["valueMgDl"]}
    assert not any(isinstance(v, float) and v in sent_values for v in record.values())


def test_ml_not_available_record_has_codes_only():
    prep = preparation()
    result = ml_not_available(prep)
    _, record = build_record(result, prep, UID)
    assert set(record) == NOT_AVAILABLE_FIELDS and record["status"] == "not_available"
    assert record["reasons"] == [{"code": "insufficient_history", "required": 20, "provided": 16}]
    assert "At least" not in json.dumps(record)                           # the ML message is not stored


@pytest.mark.parametrize("mutate, why", [
    (lambda r: r.update(patientUid="someone-else"), "owner"),
    (lambda r: r.update(extra=1), "fields"),
    (lambda r: r.pop("readingIds"), "fields"),
    (lambda r: r.update(invalidatedAt="x", invalidationReason="y"), "invalidation"),
    (lambda r: r.update(clinicalUse=True), "labels"),
    (lambda r: r.update(dataUse="clinical"), "kind"),
    (lambda r: r.update(predictionId="pred_123"), "ids"),
    (lambda r: r.update(generatedAt="2026-03-16 08:30:00"), "generatedAt"),
    (lambda r: r.update(historyReadings=15), "counts"),
    (lambda r: r.update(valueMgDl=float("nan")), "value"),
    (lambda r: r.update(status="needs_action"), "status"),
])
def test_invalid_stored_records_are_refused(mutate, why):
    prep = preparation()
    _, record = build_record(ready_result(prep), prep, UID)
    mutate(record)
    with pytest.raises(StoredForecastInvalid, match=why):
        check_record(record, patient_uid=UID)


def test_round_trip_gives_back_the_same_result():
    prep = preparation(older=2)
    result = ready_result(prep)
    _, record = build_record(result, prep, UID)
    stored = {**record, "createdAt": datetime.now(timezone.utc)}
    again, older = result_from_record(stored, patient_uid=UID, expected=record)
    # everything the API serves comes back unchanged; the evaluation reference loses only what is never stored:
    # "source" (an internal ML file path) and the A2-only horizon_min / window_hours (null for A1)
    dropped = {"source", "horizon_min", "window_hours"}
    assert dict(again.evaluation_reference) == {k: v for k, v in result.evaluation_reference.items()
                                                if k not in dropped}
    assert dataclasses.replace(again, evaluation_reference=result.evaluation_reference) == result and older == 2
    na = ml_not_available(prep)
    _, na_record = build_record(na, prep, UID)
    na_again, _ = result_from_record(na_record, patient_uid=UID, expected=na_record)
    assert na_again == na


def test_a_stored_record_for_another_input_is_never_returned():
    prep = preparation()
    _, record = build_record(ready_result(prep), prep, UID)
    other = {**record, "inputFingerprint": "0" * 64}
    with pytest.raises(StoredForecastInvalid, match="does not match"):
        result_from_record(other, patient_uid=UID, expected=record)


# ============================================================================================ repository
def test_repository_creates_once_and_never_overwrites():
    db = FakeFirestore()
    repo = GlucoseForecastRepository(db)
    prep = preparation()
    record_id, record = build_record(ready_result(prep), prep, UID)
    created, stored = repo.create_or_get(UID, record_id, record)
    path = ("patients", UID, "glucoseForecasts", record_id)
    assert created and stored == record and path in db._store
    assert isinstance(db._store[path]["createdAt"], datetime)            # the server timestamp
    first = copy.deepcopy(db._store[path])
    other = {**record, "predictionId": "pred_" + "b" * 32, "correlationId": "another-cid-0001"}
    created, stored = repo.create_or_get(UID, record_id, other)
    assert not created and stored == first and db._store[path] == first


def test_repository_writes_only_under_the_given_patient():
    db = FakeFirestore()
    prep = preparation()
    record_id, record = build_record(ready_result(prep), prep, UID)
    GlucoseForecastRepository(db).create_or_get(UID, record_id, record)
    assert list(db._store) == [("patients", UID, "glucoseForecasts", record_id)]


def test_repository_refuses_ids_that_are_not_record_ids():
    with pytest.raises(ValueError):
        GlucoseForecastRepository(FakeFirestore()).create_or_get(UID, "../users/x", {})


def test_concurrent_identical_requests_store_one_record_and_all_see_it():
    db = FakeFirestore()
    lock = threading.Lock()
    original_collection = db.collection

    class Locked:                                                         # the fake is single-threaded
        def __getattr__(self, name):
            return getattr(db, name)

        def collection(self, name):
            with lock:
                return original_collection(name)

    from tests import fake_firestore
    original_create = fake_firestore.FakeDocument.create

    def locked_create(self, data):
        with lock:
            return original_create(self, data)

    prep = preparation()
    record_id, record = build_record(ready_result(prep), prep, UID)
    results = []
    fake_firestore.FakeDocument.create = locked_create
    try:
        def worker(n):
            mine = {**record, "predictionId": f"pred_{n:032x}", "correlationId": f"concurrent-cid-{n:04d}"}
            results.append(GlucoseForecastRepository(Locked()).create_or_get(UID, record_id, mine))
        threads = [threading.Thread(target=worker, args=(n,)) for n in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        fake_firestore.FakeDocument.create = original_create
    assert sum(created for created, _ in results) == 1
    stored = db._store[("patients", UID, "glucoseForecasts", record_id)]
    assert all(r["predictionId"] == stored["predictionId"] for _, r in results)
    assert len([p for p in db._store if p[2] == "glucoseForecasts"]) == 1
    assert firestore.SERVER_TIMESTAMP is not stored["createdAt"]
