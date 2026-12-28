"""Phase 5.1: the glucose ML service client (A1 only). SYNTHETIC DATA ONLY; no HTTP server, no network, no Firestore.

The ML answers come from tests/fixtures/ml_glucose_a1_responses.json (real answers of the ML service to synthetic
requests; see tests/ml_client_fakes.py).
"""
from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.services.glucose_forecast import client as client_module
from app.services.glucose_forecast import schemas
from app.services.glucose_forecast.client import (A1_PATH, API_KEY_HEADER, FastingReading, GlucoseForecastClient,
                                                  build_fasting_request, glucose_forecast_client_from_settings)
from app.services.glucose_forecast.errors import (ForecastRequestError, GlucoseForecastError, MlConnectionError,
                                                  MlIntegrationError, MlInternalError, MlInvalidResponse,
                                                  MlModelUnavailable, MlRateLimited, MlRequestRejected,
                                                  MlRequestTimeout, MlTimeout, MlUnauthorized)
from app.services.glucose_forecast.transport import (HttpxTransport, TransportConnectionError, TransportRequest,
                                                     TransportResponse, TransportResponseTooLarge, TransportTimeout,
                                                     normalise_base_url)
from tests import ml_client_fakes as fx
from tests.ml_client_fakes import TEST_KEY, FakeTransport, answer, recorded, recorded_body, recorded_request

UTC = timezone.utc
CID = "test-correlation-0001"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any real socket connection in this module fails the test."""
    def refuse(*args, **kwargs):
        raise AssertionError("a real network connection was attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def make_client(*items):
    fake = FakeTransport(*items)
    return GlucoseForecastClient(fake, TEST_KEY, correlation_id_factory=lambda: CID), fake


def synthetic_readings(n=16, start=datetime(2026, 3, 1, 6, 30, tzinfo=UTC)):
    return [FastingReading(start + timedelta(days=i), 100.0 + (i % 5)) for i in range(n)]


def build(**over):
    args = {"request_id": "synthetic-req-0001", "time_zone": "UTC", "readings": synthetic_readings(),
            "requested_at": datetime(2026, 3, 16, 8, 30, tzinfo=UTC), "data_use": "synthetic_test", **over}
    return build_fasting_request(**args)


# ============================================================================================ contract schemas
def test_vendored_schemas_match_the_approved_hashes():
    loaded = schemas.load_schemas()
    assert set(loaded) == {"FastingForecastRequest", "FastingForecastResponse", "ErrorResponse"}
    for name, digest in schemas.APPROVED_SCHEMA_SHA256.items():
        data = (schemas.SCHEMA_DIR / f"{name}.schema.json").read_bytes()
        assert schemas.schema_digest(data) == digest
    assert sorted(p.name for p in schemas.SCHEMA_DIR.iterdir()) == sorted(
        f"{n}.schema.json" for n in schemas.APPROVED_SCHEMA_SHA256)          # nothing else (no A2 schemas)


@pytest.mark.skipif(not os.environ.get("DMS_ML_CONTRACT_SOURCE_DIR"),
                    reason="set DMS_ML_CONTRACT_SOURCE_DIR=<ML repo>/docs/glucose_forecast/schemas to compare")
def test_vendored_schemas_are_byte_identical_to_the_ml_source():
    source = Path(os.environ["DMS_ML_CONTRACT_SOURCE_DIR"])
    for name in schemas.APPROVED_SCHEMA_SHA256:
        ours = (schemas.SCHEMA_DIR / f"{name}.schema.json").read_bytes().replace(b"\r\n", b"\n")
        assert ours == (source / f"{name}.schema.json").read_bytes(), name


def test_crlf_checkouts_give_the_same_digest():
    data = (schemas.SCHEMA_DIR / "ErrorResponse.schema.json").read_bytes()
    assert schemas.schema_digest(data.replace(b"\n", b"\r\n")) == schemas.schema_digest(data)


def copy_schemas(tmp_path):
    for name in schemas.APPROVED_SCHEMA_SHA256:
        (tmp_path / f"{name}.schema.json").write_bytes((schemas.SCHEMA_DIR / f"{name}.schema.json").read_bytes())
    return tmp_path


def test_a_changed_schema_file_is_refused(tmp_path):
    folder = copy_schemas(tmp_path)
    path = folder / "FastingForecastResponse.schema.json"
    path.write_bytes(path.read_bytes().replace(b'"maxItems": 49', b'"maxItems": 50'))
    with pytest.raises(schemas.SchemaIntegrityError, match="SHA-256"):
        schemas.load_schemas(folder)


def test_a_missing_schema_file_is_refused(tmp_path):
    folder = copy_schemas(tmp_path)
    (folder / "ErrorResponse.schema.json").unlink()
    with pytest.raises(schemas.SchemaIntegrityError, match="missing"):
        schemas.load_schemas(folder)


def test_a_schema_with_an_unsupported_keyword_is_refused_even_with_a_matching_pin(tmp_path):
    data = json.dumps({"type": "object", "oneOf": [{"type": "object"}]}).encode()
    (tmp_path / "X.schema.json").write_bytes(data)
    with pytest.raises(schemas.SchemaIntegrityError, match="unsupported keyword"):
        schemas.load_schemas(tmp_path, {"X": schemas.schema_digest(data)})


def test_contract_version_is_still_1_0_in_every_schema():
    loaded = schemas.approved_schemas()
    for name in loaded:
        assert loaded[name]["properties"]["contract_version"]["const"] == "1.0"


def test_service_level_codes_are_not_in_the_contract_schema():
    codes = schemas.approved_schemas()["ErrorResponse"]["$defs"]["ErrorBody"]["properties"]["code"]["enum"]
    assert set(codes) == set(client_module.CONTRACT_ERROR_STATUSES)
    assert not set(codes) & set(client_module.SERVICE_ERROR_STATUSES)                   # decision R-01


# ============================================================================================ validator
@pytest.mark.parametrize("mutate, problem", [
    (lambda b: b["readings"][0].__setitem__("value", True), "$.readings[0].value: type"),
    (lambda b: b["readings"][0].__setitem__("value", "100"), "$.readings[0].value: type"),
    (lambda b: b["readings"][0].__setitem__("at", "2026-03-01T06:30:00"), "$.readings[0].at: format"),
    (lambda b: b["readings"][0].__setitem__("at", "2026-02-30T06:30:00Z"), "$.readings[0].at: format"),
    (lambda b: b.__setitem__("request_id", "synthetic-req-0001\n"), "$.request_id: pattern"),
    (lambda b: b.__setitem__("request_id", "١٢"), "$.request_id: pattern"),     # Arabic-Indic digits
    (lambda b: b.__setitem__("unit", "mmol/L"), "$.unit: const"),
    (lambda b: b.__setitem__("contract_version", "1.1"), "$.contract_version: const"),
    (lambda b: b.__setitem__("time_zone", "x" * 65), "$.time_zone: maxLength"),
    (lambda b: b.__setitem__("patient_id", "p1"), "$: additionalProperties"),
    (lambda b: b.pop("time_zone"), "$.time_zone: required"),
    (lambda b: b.__setitem__("readings", b["readings"] * 30), "$.readings: maxItems"),
])
def test_the_validator_reports_paths_and_keywords_only(mutate, problem):
    body = build()
    mutate(body)
    problems = schemas.validate("FastingForecastRequest", body)
    assert problem in problems
    assert not any("100" in p or "p1" in p or "mmol" in p for p in problems)            # never the values


def test_json_equality_keeps_true_and_1_apart():
    assert schemas._json_equal(1, 1.0) and not schemas._json_equal(True, 1) and not schemas._json_equal(0, False)


@pytest.mark.parametrize("text", [b'{"a": NaN}', b'{"a": Infinity}', b'{"a": 1, "a": 2}', b"\xff", b"[" * 100000])
def test_strict_json_parsing(text):
    with pytest.raises(ValueError):
        schemas.parse_json_strictly(text)


def test_every_recorded_answer_satisfies_its_schema():
    for name in ("ok", "not_available"):
        assert schemas.validate("FastingForecastResponse", recorded_body(name)) == []
    for name in ("invalid_ambiguous_day", "invalid_out_of_range", "unauthorized", "unsupported_media_type",
                 "payload_too_large", "model_unavailable", "internal_error"):
        assert schemas.validate("ErrorResponse", recorded_body(name)) == [], name


# ============================================================================================ request
def test_request_is_serialised_exactly_like_the_contract():
    assert build() == recorded_request("ok")                       # the request the real service answered


def test_aware_times_are_sent_in_utc():
    body = build(requested_at=datetime(2026, 3, 16, 11, 30, tzinfo=timezone(timedelta(hours=3))),
                 readings=[FastingReading(datetime(2026, 3, 1, 8, 30, tzinfo=timezone(timedelta(hours=2))), 101)])
    assert body["requested_at"] == "2026-03-16T08:30:00Z"
    assert body["readings"] == [{"at": "2026-03-01T06:30:00Z", "value": 101.0}]


@pytest.mark.parametrize("over", [
    {"data_use": "clinical"}, {"data_use": "real"}, {"data_use": None},
    {"requested_at": datetime(2026, 3, 16, 8, 30)},                                       # naive: never guessed
    {"readings": [FastingReading(datetime(2026, 3, 1, 6, 30), 100.0)]},
    {"readings": [FastingReading(datetime(2026, 3, 1, 6, 30, tzinfo=UTC), float("nan"))]},
    {"readings": [FastingReading(datetime(2026, 3, 1, 6, 30, tzinfo=UTC), True)]},
    {"readings": synthetic_readings(401)},
    {"request_id": "has spaces"}, {"time_zone": "+03:00"},
])
def test_invalid_requests_are_refused_before_anything_is_sent(over):
    with pytest.raises(ForecastRequestError) as caught:
        build(**over)
    assert caught.value.kind == "request_not_valid"


def test_data_use_has_no_default():
    with pytest.raises(TypeError):
        build_fasting_request(request_id="r1", time_zone="UTC", requested_at=datetime.now(UTC), readings=[])


def test_client_rechecks_a_hand_made_request_and_sends_nothing():
    client, fake = make_client(fx.success())
    for bad in ({**build(), "data_use": "clinical"}, {**build(), "extra": 1}, {"readings": []}):
        with pytest.raises(ForecastRequestError):
            client.predict_fasting(bad)
    assert fake.requests == []


def test_readings_are_sent_unchanged_and_in_the_given_order():
    readings = [FastingReading(datetime(2026, 3, 2, 6, 0, tzinfo=UTC), 25.0),             # out of range, unsorted:
                FastingReading(datetime(2026, 3, 1, 6, 0, tzinfo=UTC), 450.0)]            # the ML service decides
    body = build(readings=readings)
    assert [r["value"] for r in body["readings"]] == [25.0, 450.0]


# ============================================================================================ outcomes
def test_success_endpoint_headers_and_parsing():
    client, fake = make_client(fx.success())
    outcome = client.predict_fasting(recorded_request("ok"))
    (sent,) = fake.requests
    assert (sent.method, sent.path) == ("POST", A1_PATH) == ("POST", "/api/v1/glucose/fasting/predict")
    assert sent.headers[API_KEY_HEADER] == TEST_KEY and API_KEY_HEADER == "X-API-Key"
    assert sent.headers["Content-Type"] == "application/json"
    assert sent.headers["X-Correlation-ID"] == CID
    assert json.loads(sent.body) == recorded_request("ok")
    expected = recorded_body("ok")
    assert outcome.status == "ok"
    assert outcome.value_mg_dl == expected["result"]["value_mg_dl"] == 102.0
    assert outcome.readings_used == 7 and outcome.reasons == ()
    assert outcome.prediction_id == expected["prediction_id"] and outcome.request_id == "synthetic-req-0001"
    assert (outcome.method_id, outcome.method_version) == ("a1_fasting_mean_last_7", "1.0.0")
    assert outcome.synthetic_basis is True and outcome.clinical_use is False
    assert outcome.body == expected and outcome.correlation_id == CID


def test_not_available_is_an_outcome_not_an_error():
    client, _ = make_client(fx.not_available())
    outcome = client.predict_fasting(recorded_request("not_available"))
    assert outcome.status == "not_available" and outcome.value_mg_dl is None
    assert [(r.code, r.required, r.provided) for r in outcome.reasons] == [("insufficient_history", 14, 5)]


# ============================================================================================ invalid answers
def mutated_ok(mutate):
    body = recorded_body("ok")
    mutate(body)
    return answer(200, body)


@pytest.mark.parametrize("response, reason", [
    (fx.invalid_contract_version(), "contract_version_mismatch"),
    (mutated_ok(lambda b: b.pop("contract_version")), "contract_version_mismatch"),
    (fx.malformed_json(), "not_json"),
    (answer(200, b""), "not_json"),
    (answer(200, b'{"status": NaN}'), "not_json"),
    (TransportResponse(200, {"content-type": "text/html"}, b"<html>ok</html>"), "not_json"),
    (fx.unexpected_structure(), "unexpected_structure"),
    (answer(200, [1, 2]), "unexpected_structure"),
    (mutated_ok(lambda b: b.__setitem__("extra", 1)), "schema_mismatch"),
    (mutated_ok(lambda b: b["result"].__setitem__("value_mg_dl", "102")), "schema_mismatch"),
    (mutated_ok(lambda b: b.__setitem__("status", "maybe")), "schema_mismatch"),
    (mutated_ok(lambda b: b["labels"].__setitem__("clinical_use", True)), "schema_mismatch"),
    (mutated_ok(lambda b: b["method"].__setitem__("version", "١.0.0")), "schema_mismatch"),   # \d is ASCII
    (mutated_ok(lambda b: b.__setitem__("request_id", "someone-else-0001")), "request_id_mismatch"),
    (mutated_ok(lambda b: b.__setitem__("result", None)), "inconsistent_outcome"),
    (mutated_ok(lambda b: b.__setitem__("reasons", recorded_body("not_available")["reasons"])),
     "inconsistent_outcome"),
    (mutated_ok(lambda b: b.pop("labels")), "missing_safety_labels"),
])
def test_unusable_success_answers_are_refused(response, reason):
    client, _ = make_client(response)
    with pytest.raises(MlInvalidResponse) as caught:
        client.predict_fasting(recorded_request("ok"))
    assert caught.value.reason == reason


def test_not_available_without_reasons_is_refused():
    body = recorded_body("not_available")
    body["reasons"] = []
    client, _ = make_client(answer(200, body))
    with pytest.raises(MlInvalidResponse, match="could not be used") as caught:
        client.predict_fasting(recorded_request("not_available"))
    assert caught.value.reason == "inconsistent_outcome"


# ============================================================================================ errors
def call(response, request_name="ok"):
    client, fake = make_client(response)
    with pytest.raises(GlucoseForecastError) as caught:
        client.predict_fasting(recorded_request(request_name))
    assert len(fake.requests) == 1                                         # never retried
    return caught.value


def test_invalid_request_keeps_the_contract_codes_only():
    error = call(fx.invalid_request(), "invalid_ambiguous_day")
    assert isinstance(error, MlRequestRejected) and error.http_status == 422
    assert (error.error_code, error.issue_codes, error.issue_fields) == (
        "invalid_input", ("ambiguous_fasting_day",), ("readings[5].at",))
    assert "must choose" not in str(error)                                 # ML message text is not passed on
    error = call(recorded("invalid_out_of_range"), "invalid_out_of_range")
    assert error.issue_codes == ("value_out_of_range",)


@pytest.mark.parametrize("name, cls, status", [
    ("unauthorized", MlUnauthorized, 401),
    ("model_unavailable", MlModelUnavailable, 503),
    ("internal_error", MlInternalError, 500),
    ("payload_too_large", MlRequestRejected, 413),
    ("unsupported_media_type", MlRequestRejected, 415),
    ("request_timeout", MlRequestTimeout, 408),
])
def test_recorded_errors_map_to_their_types(name, cls, status):
    error = call(recorded(name))
    assert type(error) is cls and error.http_status == status and error.correlation_id == CID


def test_rate_limited_reports_retry_after_and_does_not_wait():
    error = call(fx.rate_limited())
    assert isinstance(error, MlRateLimited) and error.retry_after_seconds == 60
    assert error.retry_guidance == "after_retry_after"


@pytest.mark.parametrize("value", ["", "soon", "-1", "1.5", "Wed, 21 Oct 2026 07:28:00 GMT", "60, 60"])
def test_unusable_retry_after_is_none(value):
    base = recorded("rate_limited")
    headers = {**base.headers, "retry-after": value}
    error = call(TransportResponse(429, headers, base.body))
    assert isinstance(error, MlRateLimited) and error.retry_after_seconds is None


@pytest.mark.parametrize("name, reason", [("not_found", "not_found"), ("method_not_allowed", "method_not_allowed")])
def test_404_and_405_are_integration_defects(name, reason):
    error = call(recorded(name))
    assert isinstance(error, MlIntegrationError) and error.reason == reason and error.retry_guidance == "never"


@pytest.mark.parametrize("status", [201, 204, 302, 307, 403, 409, 502, 504])
def test_statuses_the_service_never_sends_are_integration_defects(status):
    error = call(answer(status, recorded_body("unauthorized")))
    assert isinstance(error, MlIntegrationError) and error.reason == "unexpected_status"


def test_plain_text_503_is_model_unavailable():
    error = call(TransportResponse(503, {"content-type": "text/plain; charset=utf-8"}, b"Service Unavailable"))
    assert isinstance(error, MlModelUnavailable)


@pytest.mark.parametrize("response, reason", [
    (answer(503, recorded_body("rate_limited")), "status_code_mismatch"),           # service code, wrong status
    (answer(429, recorded_body("model_unavailable")), "status_code_mismatch"),
    (answer(401, {**recorded_body("unauthorized"), "contract_version": "2.0"}), "contract_version_mismatch"),
    (answer(401, {"error": {"code": "unauthorized", "message": "x"}}), "contract_version_mismatch"),
    (answer(422, {**recorded_body("invalid_ambiguous_day"), "request_id": "other-req-01"}), "request_id_mismatch"),
    (answer(422, {"contract_version": "1.0", "error": {"code": "invalid_input", "message": "x",
                                                       "issues": [{"code": "made_up", "message": "x"}]}}),
     "schema_mismatch"),
    (answer(429, {"contract_version": "1.0", "request_id": "r1", "error": {"code": "rate_limited",
                                                                           "message": "x", "issues": []}}),
     "schema_mismatch"),
    (answer(429, {"contract_version": "1.0", "request_id": None, "error": {
        "code": "rate_limited", "message": "x", "issues": [{"code": "contract_violation", "message": "x"}]}}),
     "schema_mismatch"),
    (answer(500, {"contract_version": "1.0", "error": {"code": "teapot", "message": "x"}}), "unexpected_structure"),
    (answer(500, {"detail": "Internal Server Error"}), "unexpected_structure"),
    (answer(400, b"not json"), "not_json"),
])
def test_inconsistent_error_answers_are_invalid_responses(response, reason):
    error = call(response)
    assert isinstance(error, MlInvalidResponse) and error.reason == reason


def test_a_service_error_is_never_a_prediction_outcome():
    for name in ("not_found", "method_not_allowed", "request_timeout", "rate_limited", "model_unavailable",
                 "internal_error"):
        client, _ = make_client(recorded(name))
        with pytest.raises(GlucoseForecastError):
            client.predict_fasting(recorded_request("ok"))


@pytest.mark.parametrize("phase, uncertain", [("connect", False), ("pool", False), ("write", True), ("read", True)])
def test_client_timeouts(phase, uncertain):
    error = call(fx.client_timeout(phase))
    assert isinstance(error, MlTimeout) and error.phase == phase and error.outcome_uncertain is uncertain


@pytest.mark.parametrize("stage, uncertain", [("connect", False), ("exchange", True)])
def test_connection_failures(stage, uncertain):
    error = call(fx.connection_failure(stage))
    assert isinstance(error, MlConnectionError) and error.outcome_uncertain is uncertain


def test_too_large_answer_is_invalid():
    error = call(TransportResponseTooLarge(1024))
    assert isinstance(error, MlInvalidResponse) and error.reason == "too_large"


# ============================================================================================ secrets and logs
def test_the_key_never_appears_in_repr_errors_or_logs(caplog):
    caplog.set_level(logging.DEBUG)
    client, fake = make_client(fx.success(), recorded("unauthorized"), fx.client_timeout(), fx.malformed_json())
    client.predict_fasting(recorded_request("ok"))
    texts = [repr(client), repr(fake.requests[0]), repr(Settings(ML_SERVICE_API_KEY=TEST_KEY))]
    for _ in range(3):
        with pytest.raises(GlucoseForecastError) as caught:
            client.predict_fasting(recorded_request("ok"))
        texts += [str(caught.value), repr(caught.value), repr(caught.value.__cause__), repr(caught.value.__context__)]
    texts.append(caplog.text)
    for text in texts:
        assert TEST_KEY not in text
    assert "102" not in caplog.text and "synthetic-req" not in caplog.text            # no values, no request ids
    assert caplog.text.count("glucose_forecast_call") == 4 and CID in caplog.text


def test_invalid_key_configuration_does_not_echo_the_key():
    for bad in ("short", "has space " * 4, "x" * 600, "é" * 20):
        with pytest.raises(ValueError) as caught:
            GlucoseForecastClient(FakeTransport(), bad)
        assert bad not in str(caught.value)
    GlucoseForecastClient(FakeTransport(), SecretStr(TEST_KEY))                       # SecretStr accepted


def test_correlation_id_must_match_the_service_format():
    client, fake = make_client()
    for bad in ("short", "has space-0001", "x" * 65):
        with pytest.raises(ValueError):
            client.predict_fasting(recorded_request("ok"), correlation_id=bad)
    assert fake.requests == []


def test_default_correlation_ids_are_unique_and_valid():
    client = GlucoseForecastClient(FakeTransport(fx.success(), fx.success()), TEST_KEY)
    first = client.predict_fasting(recorded_request("ok")).correlation_id
    second = client.predict_fasting(recorded_request("ok")).correlation_id
    assert first != second and client_module.CORRELATION_ID_RE.fullmatch(first)


# ============================================================================================ settings
def settings(**over):
    values = {"ML_SERVICE_ENABLED": True, "ML_SERVICE_BASE_URL": "http://127.0.0.1:8090",
              "ML_SERVICE_API_KEY": TEST_KEY, **over}
    return Settings(_env_file=None, **values)


def test_disabled_by_default_and_off_means_no_client():
    defaults = Settings(_env_file=None)
    assert defaults.ML_SERVICE_ENABLED is False and defaults.ML_SERVICE_BASE_URL == ""
    assert defaults.ML_SERVICE_API_KEY.get_secret_value() == ""
    assert (defaults.ML_SERVICE_CONNECT_TIMEOUT_SECONDS, defaults.ML_SERVICE_READ_TIMEOUT_SECONDS) == (1.0, 5.0)
    assert glucose_forecast_client_from_settings(defaults) is None


@pytest.mark.parametrize("over, fragment", [
    ({"ML_SERVICE_API_KEY": ""}, "ML_SERVICE_API_KEY"),
    ({"ML_SERVICE_BASE_URL": ""}, "not set"),
    ({"ML_SERVICE_CONNECT_TIMEOUT_SECONDS": 0}, "CONNECT"),
    ({"ML_SERVICE_READ_TIMEOUT_SECONDS": 600}, "READ"),
    ({"ML_SERVICE_BASE_URL": "http://ml.example.com:8090"}, "loopback"),
])
def test_bad_settings_are_refused(over, fragment):
    with pytest.raises(ValueError, match=fragment) as caught:
        glucose_forecast_client_from_settings(settings(**over))
    assert TEST_KEY not in str(caught.value)


def test_settings_build_a_working_client_with_an_injected_transport():
    fake = FakeTransport(fx.success())
    client = glucose_forecast_client_from_settings(settings(), transport=fake)
    assert client.predict_fasting(recorded_request("ok")).status == "ok"
    assert fake.requests[0].headers["X-API-Key"] == TEST_KEY


def test_settings_build_an_httpx_transport_with_explicit_timeouts():
    client = glucose_forecast_client_from_settings(settings(ML_SERVICE_CONNECT_TIMEOUT_SECONDS=0.5,
                                                            ML_SERVICE_READ_TIMEOUT_SECONDS=4))
    transport = client._transport
    assert isinstance(transport, HttpxTransport) and transport.base_url == "http://127.0.0.1:8090"
    assert (transport.timeout.connect, transport.timeout.read, transport.timeout.write, transport.timeout.pool) == (
        0.5, 4, 4, 0.5)
    assert transport._client.follow_redirects is False and transport._client._trust_env is False
    transport.close()


# ============================================================================================ HTTP transport
@pytest.mark.parametrize("url, normalised", [
    ("http://127.0.0.1:8090", "http://127.0.0.1:8090"), ("http://localhost:8090/", "http://localhost:8090"),
    ("http://[::1]:8090", "http://[::1]:8090"), ("https://ml.example.com", "https://ml.example.com"),
])
def test_accepted_base_urls(url, normalised):
    assert normalise_base_url(url) == normalised


@pytest.mark.parametrize("url", ["", "127.0.0.1:8090", "ftp://127.0.0.1", "http://10.0.0.5:8090",
                                 "http://user:pw@127.0.0.1:8090", "http://127.0.0.1:8090/api",
                                 "http://127.0.0.1:8090?x=1", "http://127.0.0.1:99999"])
def test_refused_base_urls(url):
    with pytest.raises(ValueError):
        normalise_base_url(url)


def httpx_transport(handler, **kw):
    mock = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    return HttpxTransport("http://127.0.0.1:8090", connect_timeout_seconds=1, read_timeout_seconds=5,
                          http_client=mock, **kw)


def test_httpx_transport_sends_the_request_as_given():
    seen = {}

    def handler(request: httpx.Request):
        seen.update(url=str(request.url), method=request.method, key=request.headers["x-api-key"],
                    body=request.content)
        return httpx.Response(200, headers={"Content-Type": "application/json", "Retry-After": "5"}, content=b"{}")

    response = httpx_transport(handler).send(TransportRequest("POST", A1_PATH, {"X-API-Key": TEST_KEY}, b"{}"))
    assert seen == {"url": "http://127.0.0.1:8090" + A1_PATH, "method": "POST", "key": TEST_KEY, "body": b"{}"}
    assert response.status == 200 and response.headers["retry-after"] == "5" and response.body == b"{}"


@pytest.mark.parametrize("exc, expected", [
    (httpx.ConnectTimeout("t"), ("timeout", "connect")), (httpx.ReadTimeout("t"), ("timeout", "read")),
    (httpx.WriteTimeout("t"), ("timeout", "write")), (httpx.PoolTimeout("t"), ("timeout", "pool")),
    (httpx.ConnectError("refused"), ("conn", "connect")), (httpx.RemoteProtocolError("x"), ("conn", "exchange")),
    (httpx.ReadError("x"), ("conn", "exchange")),
])
def test_httpx_failures_become_transport_errors(exc, expected):
    def handler(request):
        raise exc

    with pytest.raises((TransportTimeout, TransportConnectionError)) as caught:
        httpx_transport(handler).send(TransportRequest("POST", A1_PATH, {}, b"{}"))
    kind = "timeout" if isinstance(caught.value, TransportTimeout) else "conn"
    assert (kind, getattr(caught.value, "phase", getattr(caught.value, "stage", None))) == expected
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_httpx_transport_does_not_follow_redirects():
    calls = []

    def handler(request):
        calls.append(request.url)
        return httpx.Response(307, headers={"Location": "http://evil.example/steal"})

    response = httpx_transport(handler).send(TransportRequest("POST", A1_PATH, {"X-API-Key": TEST_KEY}, b"{}"))
    assert response.status == 307 and len(calls) == 1


def test_httpx_transport_refuses_oversized_answers():
    transport = httpx_transport(lambda r: httpx.Response(200, content=b"x" * 2048), max_response_bytes=1024)
    with pytest.raises(TransportResponseTooLarge):
        transport.send(TransportRequest("POST", A1_PATH, {}, b"{}"))


def test_a_real_transport_without_a_mock_is_blocked_by_the_network_guard():
    transport = HttpxTransport("http://127.0.0.1:9", connect_timeout_seconds=0.2, read_timeout_seconds=0.5)
    with pytest.raises(Exception):
        transport.send(TransportRequest("POST", A1_PATH, {}, b"{}"))
    transport.close()


# ============================================================================================ isolation
def test_the_client_package_imports_no_firestore_or_firebase():
    code = ("import sys; import app.services.glucose_forecast; "
            "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('firebase_admin', 'google') "
            "or m.startswith('app.core.firebase') or m.startswith('app.repositories')); print(bad)")
    out = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parents[1], check=True)
    assert out.stdout.strip() == "[]"


def test_the_client_package_has_no_a2_or_cgm_code():
    package = Path(client_module.__file__).parent
    for path in package.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "cgm/predict" not in text and "CgmForecast" not in text, path.name


def test_fixtures_are_synthetic():
    assert "SYNTHETIC DATA ONLY" in fx.FIXTURES["_note"]
    for name, item in fx.FIXTURES.items():
        if name != "_note" and item.get("request"):
            assert item["request"]["data_use"] == "synthetic_test"
