"""Phase 5.3: one typed result for an A1 forecast. SYNTHETIC DATA ONLY; fake transport; no Firestore, no network.

The ML answers are the real recorded ones (tests/fixtures/ml_glucose_a1_responses.json) and mutations of them.
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
from dataclasses import fields
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.services.glucose_forecast.client import GlucoseForecastClient
from app.services.glucose_forecast.errors import (ForecastRequestError, MlConnectionError, MlInvalidResponse,
                                                  MlRequestRejected, MlTimeout)
from app.services.glucose_forecast.outcomes import (ForecastNeedsAction, ForecastNotAvailable, ForecastReady,
                                                    ForecastTemporarilyUnavailable, normalize_error,
                                                    normalize_outcome, normalize_preparation, run_fasting_forecast)
from app.services.glucose_forecast.selection import (A1NeedsAction, A1NotAvailable, A1Ready, ActionReason,
                                                     prepare_fasting_request)
from tests import ml_client_fakes as fx
from tests.ml_client_fakes import TEST_KEY, FakeTransport, answer, recorded, recorded_body, recorded_request

UTC = timezone.utc
CID = "test-correlation-0053"
SYNTH_UID = "synthetic-test-patient-01"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a real network connection was attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


class Registry:
    def __init__(self, *uids):
        self.uids = set(uids)

    def is_verified_synthetic_account(self, uid):
        return uid in self.uids


def client_with(*items):
    fake = FakeTransport(*items)
    return GlucoseForecastClient(fake, TEST_KEY, correlation_id_factory=lambda: CID), fake


def ready_for(name="ok"):
    """A Phase 5.2 'ready' result for the synthetic request that produced the recorded answer ``name``."""
    request = recorded_request(name)
    ids = tuple(f"manual-{i}" for i in range(len(request["readings"])))
    return A1Ready(request=request, request_id=request["request_id"], time_zone=request["time_zone"],
                   reading_ids=ids)


def run(response, name="ok"):
    client, fake = client_with(response)
    result = run_fasting_forecast(ready_for(name), client)
    assert len(fake.requests) == 1                                         # exactly one call, never retried
    return result


def mutated(name, mutate):
    body = recorded_body(name)
    mutate(body)
    return answer(200, body)


# ============================================================================================ ready
def test_valid_a1_answer_is_ready_with_everything_preserved():
    result = run(fx.success())
    body = recorded_body("ok")
    assert isinstance(result, ForecastReady) and result.status == "ready"
    assert (result.contract_version, result.request_id, result.prediction_id, result.generated_at) == (
        "1.0", "synthetic-req-0001", body["prediction_id"], body["generated_at"])
    assert (result.method_id, result.method_version, result.method_kind) == (
        "a1_fasting_mean_last_7", "1.0.0", "statistical_rule")
    assert (result.value_mg_dl, result.unit, result.readings_used, result.history_readings) == (102.0, "mg/dL", 7, 16)
    assert (result.latest_reading_at, result.latest_reading_age_hours, result.span_of_readings_used_days) == (
        "2026-03-16T06:30:00Z", 2.0, 6.0)
    assert (result.requested_at, result.time_zone) == ("2026-03-16T08:30:00Z", "UTC")
    assert result.synthetic_basis is True and result.clinical_use is False
    assert result.label_note.startswith("SYNTHETIC DATA ONLY")
    assert dict(result.evaluation_reference) == body["evaluation_reference"]
    assert len(result.reading_ids) == 16 and result.correlation_id == CID


def test_the_a1_contract_has_no_target_time_and_none_is_invented():
    names = {f.name for f in fields(ForecastReady)}
    assert not {n for n in names if "target" in n}


def test_preparation_to_result_end_to_end_with_phase_5_2():
    """5.2 builds exactly the recorded synthetic request from Firestore-shaped readings; 5.1 sends it to the fake;
    5.3 normalises the answer."""
    request = recorded_request("ok")
    docs = [{"id": f"manual-{i}", "value": r["value"], "source": "manual", "timing": "fasting",
             "at": datetime.fromisoformat(r["at"].replace("Z", "+00:00"))} for i, r in enumerate(request["readings"])]
    prep = prepare_fasting_request(
        patient_uid=SYNTH_UID, profile={"timeZone": "UTC"}, readings=docs[::-1], verifier=Registry(SYNTH_UID),
        requested_at=datetime.fromisoformat(request["requested_at"].replace("Z", "+00:00")),
        request_id=request["request_id"])
    assert isinstance(prep, A1Ready) and prep.request == request
    client, fake = client_with(fx.success())
    result = run_fasting_forecast(prep, client, correlation_id=CID)
    assert isinstance(result, ForecastReady) and result.reading_ids == tuple(f"manual-{i}" for i in range(16))
    assert json.loads(fake.requests[0].body) == request


# ============================================================================================ not available
def test_valid_not_available_answer_keeps_its_reason_and_has_no_value():
    result = run(fx.not_available(), "not_available")
    assert isinstance(result, ForecastNotAvailable) and result.decided_by == "ml_service"
    assert [(r.code, r.required, r.provided) for r in result.reasons] == [("insufficient_history", 14, 5)]
    assert (result.contract_version, result.method_id, result.synthetic_basis, result.clinical_use) == (
        "1.0", "a1_fasting_mean_last_7", True, False)
    assert not hasattr(result, "value_mg_dl")                              # no fallback prediction


def test_prediction_out_of_supported_range_is_a_not_available_outcome():
    def out_of_range(b):
        b.update(status="not_available", result=None,
                 reasons=[{"code": "prediction_out_of_supported_range", "message": "outside"}])
    result = run(mutated("ok", out_of_range))
    assert isinstance(result, ForecastNotAvailable) and result.codes == ("prediction_out_of_supported_range",)


def test_backend_insufficient_history_is_not_available_without_any_call():
    client, fake = client_with()
    result = run_fasting_forecast(A1NotAvailable(provided=9), client)
    assert isinstance(result, ForecastNotAvailable) and result.decided_by == "backend"
    assert [(r.code, r.required, r.provided) for r in result.reasons] == [("insufficient_history", 14, 9)]
    assert result.prediction_id is None and fake.requests == []


# ============================================================================================ inconsistent answers
def ok_result(**changes):
    return lambda b: b["result"].update(changes)


@pytest.mark.parametrize("mutate, detail", [
    (ok_result(value_mg_dl=900.0), "result_out_of_supported_range"),
    (ok_result(value_mg_dl=39.9), "result_out_of_supported_range"),
    (ok_result(value_mg_dl=400.5), "result_out_of_supported_range"),
    (ok_result(value_mg_dl=-5), "result_out_of_supported_range"),
    (ok_result(history_readings=15), "history_readings_mismatch"),
    (ok_result(history_readings=400), "history_readings_mismatch"),
    (ok_result(readings_used=17, history_readings=16), "readings_used_exceeds_history"),
    (ok_result(latest_reading_at="2026-03-16T06:31:00Z"), "latest_reading_not_sent"),
    (ok_result(latest_reading_at="2026-03-10T06:30:00Z"), "latest_reading_age_mismatch"),
    (ok_result(latest_reading_age_hours=3.0), "latest_reading_age_mismatch"),
    (ok_result(span_of_readings_used_days=16.0), "span_exceeds_readings_sent"),
    (lambda b: b["evaluation_reference"].update(horizon_min=30), "evaluation_reference_not_a1"),
    (lambda b: b["evaluation_reference"].update(window_hours=6), "evaluation_reference_not_a1"),
])
def test_ok_answers_inconsistent_with_the_request_are_never_shown(mutate, detail):
    result = run(mutated("ok", mutate))
    assert isinstance(result, ForecastTemporarilyUnavailable)
    assert (result.cause, result.detail, result.retry_guidance) == ("invalid_response", detail, "never")


def test_supported_range_boundaries_are_accepted_as_is():
    for value in (40.0, 400.0):
        result = run(mutated("ok", ok_result(value_mg_dl=value)))
        assert isinstance(result, ForecastReady) and result.value_mg_dl == value


def na_reason(**reason):
    def mutate(b):
        b["reasons"] = [{**b["reasons"][0], **reason}]
    return mutate


@pytest.mark.parametrize("mutate, detail", [
    (na_reason(code="off_grid_timestamps"), "reason_code_not_a1"),
    (na_reason(code="incomplete_window"), "reason_code_not_a1"),
    (na_reason(missing_at=["2026-03-02T06:30:00Z"]), "missing_at_not_a1"),
    (na_reason(provided=6), "insufficient_history_inconsistent"),
    (na_reason(required=5), "insufficient_history_inconsistent"),
    (na_reason(required=None), "insufficient_history_inconsistent"),
    (lambda b: b["evaluation_reference"].update(horizon_min=60), "evaluation_reference_not_a1"),
])
def test_not_available_answers_inconsistent_with_a1_are_refused(mutate, detail):
    result = run(mutated("not_available", mutate), "not_available")
    assert isinstance(result, ForecastTemporarilyUnavailable) and result.detail == detail


# Phase 5.1 rejections arrive here as MlInvalidResponse: checked once there, mapped once here.
@pytest.mark.parametrize("response, detail", [
    (mutated("ok", lambda b: b["result"].pop("value_mg_dl")), "schema_mismatch"),             # missing field
    (mutated("ok", lambda b: b.pop("method")), "schema_mismatch"),
    (mutated("ok", lambda b: b["result"].update(value_mg_dl="102")), "schema_mismatch"),      # not a number
    (mutated("ok", lambda b: b["result"].update(readings_used=0)), "schema_mismatch"),
    (mutated("ok", lambda b: b.update(extra_field=1)), "schema_mismatch"),                    # unexpected field
    (mutated("ok", lambda b: b.update(status="partial")), "schema_mismatch"),                 # unexpected outcome
    (fx.invalid_contract_version(), "contract_version_mismatch"),
    (mutated("ok", lambda b: b.update(request_id="other-request-01")), "request_id_mismatch"),
    (mutated("ok", lambda b: b.update(result=None)), "inconsistent_outcome"),
    (mutated("ok", lambda b: b["labels"].update(synthetic_basis=False)), "schema_mismatch"),
    (mutated("ok", lambda b: b.pop("labels")), "missing_safety_labels"),
    (fx.malformed_json(), "not_json"),
    (fx.unexpected_structure(), "unexpected_structure"),
    (answer(200, b'{"status": "ok", "value": NaN}'), "not_json"),
])
def test_invalid_answers_become_temporarily_unavailable(response, detail):
    result = run(response)
    assert isinstance(result, ForecastTemporarilyUnavailable)
    assert (result.cause, result.detail) == ("invalid_response", detail)


# ============================================================================================ errors
@pytest.mark.parametrize("name, cause, guidance", [
    ("unauthorized", "configuration_error", "never"),
    ("model_unavailable", "service_unavailable", "later"),
    ("internal_error", "service_error", "never"),
    ("request_timeout", "timeout", "at_most_once"),
    ("not_found", "integration_defect", "never"),
    ("method_not_allowed", "integration_defect", "never"),
    ("payload_too_large", "integration_defect", "never"),
    ("unsupported_media_type", "integration_defect", "never"),
])
def test_service_errors_are_never_prediction_outcomes(name, cause, guidance):
    result = run(recorded(name))
    assert isinstance(result, ForecastTemporarilyUnavailable)
    assert (result.cause, result.retry_guidance, result.correlation_id) == (cause, guidance, CID)


def test_rate_limit_keeps_retry_after():
    result = run(fx.rate_limited())
    assert (result.cause, result.retry_after_seconds, result.retry_guidance) == ("rate_limited", 60, "after_retry_after")


def test_rate_limit_without_usable_retry_after_says_none():
    base = recorded("rate_limited")
    result = run(fx.TransportResponse(429, {**base.headers, "retry-after": "soon"}, base.body))
    assert result.cause == "rate_limited" and result.retry_after_seconds is None


@pytest.mark.parametrize("phase, uncertain", [("connect", False), ("read", True), ("write", True)])
def test_timeouts_report_uncertainty(phase, uncertain):
    result = run(fx.client_timeout(phase))
    assert (result.cause, result.outcome_uncertain, result.retry_guidance) == ("timeout", uncertain, "at_most_once")


@pytest.mark.parametrize("stage, uncertain", [("connect", False), ("exchange", True)])
def test_connection_failures(stage, uncertain):
    result = run(fx.connection_failure(stage))
    assert (result.cause, result.outcome_uncertain) == ("service_unreachable", uncertain)


def test_patient_correctable_ml_rejection_needs_action_with_codes_only():
    result = run(fx.invalid_request(), "invalid_ambiguous_day")
    assert isinstance(result, ForecastNeedsAction) and result.codes == ("ml_input_rejected",)
    assert (result.ml_issue_codes, result.ml_issue_fields) == (("ambiguous_fasting_day",), ("readings[5].at",))
    assert "must choose" not in repr(result)                              # the ML message text is not kept
    result = run(recorded("invalid_out_of_range"), "invalid_out_of_range")
    assert result.ml_issue_codes == ("value_out_of_range",)


@pytest.mark.parametrize("issues", [
    ["contract_violation"], ["data_use_not_allowed"], ["readings_not_in_time_order"], ["too_many_readings"],
    ["ambiguous_fasting_day", "contract_violation"],                      # one backend defect is enough
])
def test_ml_rejections_caused_by_the_backend_are_integration_defects(issues):
    body = {"contract_version": "1.0", "request_id": "synthetic-req-0001", "error": {
        "code": "invalid_input", "message": "x", "issues": [{"code": c, "message": "x"} for c in issues]}}
    result = run(answer(422, body))
    assert isinstance(result, ForecastTemporarilyUnavailable)
    assert (result.cause, result.detail) == ("integration_defect", "invalid_input")


def test_disabled_client_is_service_disabled():
    result = run_fasting_forecast(ready_for(), None)
    assert (result.status, result.cause) == ("temporarily_unavailable", "service_disabled")


def test_an_unknown_client_failure_fails_closed():
    class Exploding:
        def predict_fasting(self, request, correlation_id=None):
            raise RuntimeError(f"boom {TEST_KEY} C:/secret/path")
    result = run_fasting_forecast(ready_for(), Exploding())
    assert (result.status, result.cause) == ("temporarily_unavailable", "unexpected_failure")
    assert "boom" not in repr(result) and TEST_KEY not in repr(result) and "secret" not in repr(result)


def test_normalize_error_covers_local_and_unknown_failures():
    assert normalize_error(ForecastRequestError(("$.x: type",))).codes == ("request_not_buildable",)
    assert normalize_error(ValueError("x")).cause == "unexpected_failure"
    assert normalize_error(MlInvalidResponse(reason="too_large")).detail == "too_large"
    assert normalize_error(MlTimeout(phase="read")).outcome_uncertain is True
    assert normalize_error(MlConnectionError(stage="connect")).outcome_uncertain is False
    assert normalize_error(MlRequestRejected(error_code="invalid_input")).cause == "integration_defect"   # no issues


# ============================================================================================ needs action / D-01
def test_phase_5_2_needs_action_is_kept_with_its_details_and_nothing_is_sent():
    reasons = (ActionReason("duplicate_fasting_day", ("manual-1", "manual-2"), ("2026-03-04",)),)
    client, fake = client_with()
    result = run_fasting_forecast(A1NeedsAction(reasons), client)
    assert isinstance(result, ForecastNeedsAction) and result.codes == ("duplicate_fasting_day",)
    assert result.reasons == reasons and fake.requests == []


def test_production_default_still_verifies_nobody_end_to_end():
    request = recorded_request("ok")
    docs = [{"id": f"m{i}", "value": r["value"], "source": "manual", "timing": "fasting",
             "at": datetime.fromisoformat(r["at"].replace("Z", "+00:00"))} for i, r in enumerate(request["readings"])]
    prep = prepare_fasting_request(patient_uid=SYNTH_UID, profile={"timeZone": "UTC"}, readings=docs,
                                   requested_at=datetime(2026, 3, 16, 8, 30, tzinfo=UTC))   # default verifier
    client, fake = client_with(fx.success())
    result = run_fasting_forecast(prep, client)
    assert isinstance(result, ForecastNeedsAction) and result.codes == ("synthetic_provenance_unverified",)
    assert fake.requests == []


def test_normalize_preparation_rejects_a_ready_result():
    with pytest.raises(TypeError):
        normalize_preparation(ready_for())
    with pytest.raises(TypeError):
        run_fasting_forecast({"status": "ready"}, None)


# ============================================================================================ secrets, logs, isolation
def test_results_and_logs_hold_no_secrets_or_ml_messages(caplog):
    caplog.set_level("INFO")
    texts = []
    for item, name in ((fx.success(), "ok"), (recorded("unauthorized"), "ok"), (fx.rate_limited(), "ok"),
                       (fx.invalid_request(), "invalid_ambiguous_day"), (recorded("internal_error"), "ok")):
        texts.append(repr(run(item, name)))
    texts.append(caplog.text)
    for text in texts:
        for secret in (TEST_KEY, "Authentication required", "Too many requests", "could not be computed",
                       "must choose", "Traceback"):
            assert secret not in text
    assert caplog.text.count("glucose_a1_result") == 5
    assert "synthetic-req" not in caplog.text and "102" not in caplog.text


def test_outcomes_module_imports_no_firestore_and_sends_nothing_itself():
    code = ("import sys; import app.services.glucose_forecast.outcomes; "
            "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('firebase_admin', 'google') "
            "or m.startswith(('app.core.firebase', 'app.repositories', 'app.api'))); print(bad)")
    out = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parents[1], check=True)
    assert out.stdout.strip() == "[]"
    import app.services.glucose_forecast.outcomes as module
    text = Path(module.__file__).read_text(encoding="utf-8")
    assert "httpx" not in text and "Transport" not in text and "cgm" not in text.lower()
