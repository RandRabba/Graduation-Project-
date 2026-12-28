"""Phase 5.3: one typed, backend-level result for an A1 glucose forecast. SYNTHETIC TEST DATA ONLY.

    run_fasting_forecast(preparation, client) -> ForecastReady | ForecastNotAvailable | ForecastNeedsAction
                                                 | ForecastTemporarilyUnavailable
    normalize_preparation(A1NotAvailable | A1NeedsAction) -> the same four types
    normalize_outcome(FastingForecastOutcome, sent_request, reading_ids) -> ForecastReady | ForecastNotAvailable
                                                 | ForecastTemporarilyUnavailable (answer inconsistent with the request)
    normalize_error(exception) -> ForecastNeedsAction | ForecastTemporarilyUnavailable

What is NOT repeated here (Phase 5.1, client.py, already does it for every answer): HTTP status / JSON checks, the
contract 1.0 JSON schema (types, required and unexpected fields, enums such as ``status``, patterns, minimums),
``contract_version == "1.0"``, the echoed ``request_id``, the ok / not_available rule, the synthetic-only labels.

What this module adds: the checks JSON Schema cannot express, made against the request that was SENT, and the mapping
of every possible result into four states.

ok answer (otherwise ``temporarily_unavailable`` / ``invalid_response``; never clipped, never repaired):
* ``value_mg_dl`` within the supported output range 40-400 mg/dL (CONTRACT.md "Output check", D6 / D9: a value
  outside it must come back as ``not_available`` / ``prediction_out_of_supported_range``, so an ``ok`` outside it is
  inconsistent);
* ``history_readings`` == the number of readings sent; ``readings_used`` <= ``history_readings``;
* ``latest_reading_at`` is the instant of one of the readings sent, and ``latest_reading_age_hours`` ==
  ``requested_at`` - ``latest_reading_at`` (CONTRACT.md D2);
* ``span_of_readings_used_days`` not longer than the span of the readings sent;
* ``evaluation_reference`` has no A2 fields (``horizon_min`` / ``window_hours`` are null for A1).
not_available answer:
* only the A1 reason codes ``insufficient_history`` / ``prediction_out_of_supported_range`` (``off_grid_timestamps`` /
  ``incomplete_window`` are A2 only); no ``missing_at`` (A2 only); ``insufficient_history`` must report ``provided``
  == the number sent and ``required`` > ``provided``; same ``evaluation_reference`` rule.

The A1 contract has NO target date / time field (the answer is "the next fasting reading"); none is invented. What the
contract gives is preserved: ``latest_reading_at``, its age, ``requested_at`` and ``time_zone`` of the request.

Errors (only documented behaviour, SERVICE.md section 8 / 8.1; the client never retries and neither does this):

| failure (client.py / errors.py)                        | state                   | cause               |
|--------------------------------------------------------|-------------------------|---------------------|
| MlRequestRejected, every issue patient-correctable [1] | needs_action            | ml_input_rejected   |
| MlRequestRejected, anything else (incl. 400/413/415)   | temporarily_unavailable | integration_defect  |
| MlIntegrationError (404 / 405 / unexpected status)     | temporarily_unavailable | integration_defect  |
| MlUnauthorized (401)                                   | temporarily_unavailable | configuration_error |
| MlModelUnavailable (503)                               | temporarily_unavailable | service_unavailable |
| MlInternalError (500)                                  | temporarily_unavailable | service_error       |
| MlRateLimited (429)                                    | temporarily_unavailable | rate_limited (+ Retry-After seconds) |
| MlRequestTimeout (408) / MlTimeout                     | temporarily_unavailable | timeout (+ outcome_uncertain) |
| MlConnectionError                                      | temporarily_unavailable | service_unreachable (+ outcome_uncertain) |
| MlInvalidResponse / inconsistent answer (above)        | temporarily_unavailable | invalid_response    |
| ForecastRequestError (refused before sending)          | needs_action            | request_not_buildable |
| client disabled (ML_SERVICE_ENABLED false)             | temporarily_unavailable | service_disabled    |
| any other exception from the client                    | temporarily_unavailable | unexpected_failure  |

[1] ``ambiguous_fasting_day``, ``value_out_of_range``, ``invalid_time_zone``, ``reading_after_request``,
``duplicate_timestamp``: the patient's data or saved zone must change (Phase 5.2 normally catches them first; the
ML service may still find one, e.g. a zone its own time zone database does not know). Every other issue means the
backend built a wrong request: a defect, not something the patient can fix.

Nothing returned holds a message text from the ML service, an API key, a stack trace or a path. ``retry_guidance`` is
information for a later caller; nothing here retries or waits.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any, Literal, Mapping, Sequence

from .client import FastingForecastOutcome, GlucoseForecastClient
from .errors import (ForecastRequestError, GlucoseForecastError, MlConnectionError, MlIntegrationError,
                     MlInternalError, MlInvalidResponse, MlModelUnavailable, MlRateLimited, MlRequestRejected,
                     MlRequestTimeout, MlTimeout, MlUnauthorized)
from .selection import (VALUE_MAX_MG_DL, VALUE_MIN_MG_DL, A1NeedsAction, A1NotAvailable, A1Preparation, A1Ready,
                        ActionReason)

logger = logging.getLogger(__name__)

A1_REASON_CODES = frozenset({"insufficient_history", "prediction_out_of_supported_range"})
PATIENT_CORRECTABLE_ISSUES = frozenset({"ambiguous_fasting_day", "value_out_of_range", "invalid_time_zone",
                                        "reading_after_request", "duplicate_timestamp"})
AGE_TOLERANCE_HOURS = 1e-6           # float rounding only (3.6 ms)
SPAN_TOLERANCE_DAYS = 1e-9

Cause = Literal["service_disabled", "service_unavailable", "service_error", "service_unreachable", "rate_limited",
                "timeout", "configuration_error", "integration_defect", "invalid_response", "unexpected_failure"]


# ================================================================================================ result types
@dataclass(frozen=True)
class ForecastReady:
    """A validated A1 prediction: the ML service's SYNTHETIC-ONLY estimate of the next fasting reading."""
    contract_version: str
    request_id: str
    prediction_id: str
    generated_at: str
    method_id: str
    method_version: str
    method_kind: str
    value_mg_dl: float
    readings_used: int
    history_readings: int
    latest_reading_at: str
    latest_reading_age_hours: float
    span_of_readings_used_days: float
    requested_at: str                                   # from the request sent
    time_zone: str                                      # from the request sent (the patient's saved zone)
    reading_ids: tuple[str, ...]                        # the readings sent, oldest first (Phase 5.2)
    synthetic_basis: bool
    clinical_use: bool
    label_note: str
    evaluation_reference: Mapping[str, Any] = field(repr=False)   # aggregate synthetic test metrics (D5)
    correlation_id: str = ""
    unit: Literal["mg/dL"] = "mg/dL"
    status: Literal["ready"] = "ready"


@dataclass(frozen=True)
class NotAvailableReason:
    code: str
    required: int | None = None
    provided: int | None = None


@dataclass(frozen=True)
class ForecastNotAvailable:
    """No forecast, for a documented reason. ``decided_by``: ``ml_service`` (a validated ML answer) or ``backend``
    (Phase 5.2 found fewer than 14 readings, so nothing was sent; same code as the contract)."""
    decided_by: Literal["ml_service", "backend"]
    reasons: tuple[NotAvailableReason, ...]
    contract_version: str | None = None
    request_id: str | None = None
    prediction_id: str | None = None
    method_id: str | None = None
    method_version: str | None = None
    synthetic_basis: bool = True
    clinical_use: bool = False
    correlation_id: str | None = None
    status: Literal["not_available"] = "not_available"

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(r.code for r in self.reasons)


@dataclass(frozen=True)
class ForecastNeedsAction:
    """The patient's data, saved zone or the synthetic test setup must change before a forecast can be asked for.
    ``reasons``: Phase 5.2's detailed reasons (reading ids, local dates); ``ml_issue_codes`` / ``ml_issue_fields``:
    what the ML service refused (codes and field paths only, never its messages)."""
    codes: tuple[str, ...]
    reasons: tuple[ActionReason, ...] = ()
    ml_issue_codes: tuple[str, ...] = ()
    ml_issue_fields: tuple[str | None, ...] = ()
    correlation_id: str | None = None
    status: Literal["needs_action"] = "needs_action"


@dataclass(frozen=True)
class ForecastTemporarilyUnavailable:
    """No reliable result now because of the service or the connection, not because of the patient's data."""
    cause: Cause
    retry_guidance: Literal["never", "later", "after_retry_after", "at_most_once"]
    detail: str | None = None                    # a fixed code (e.g. invalid_response reason), never a message
    retry_after_seconds: int | None = None
    outcome_uncertain: bool = False
    correlation_id: str | None = None
    status: Literal["temporarily_unavailable"] = "temporarily_unavailable"


ForecastResult = ForecastReady | ForecastNotAvailable | ForecastNeedsAction | ForecastTemporarilyUnavailable


# ================================================================================================ preparation
def normalize_preparation(preparation: A1NotAvailable | A1NeedsAction) -> ForecastNotAvailable | ForecastNeedsAction:
    if isinstance(preparation, A1NeedsAction):
        return ForecastNeedsAction(codes=preparation.codes, reasons=preparation.reasons)
    if isinstance(preparation, A1NotAvailable):
        return ForecastNotAvailable(decided_by="backend", reasons=(NotAvailableReason(
            preparation.code, preparation.required, preparation.provided),))
    raise TypeError("normalize_preparation takes a Phase 5.2 not_available or needs_action result")


# ================================================================================================ answers
def _instant(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))


def _inconsistent(detail: str, cid: str | None) -> ForecastTemporarilyUnavailable:
    return ForecastTemporarilyUnavailable(cause="invalid_response", retry_guidance="never", detail=detail,
                                          correlation_id=cid)


def _evaluation_reference_ok(body: Mapping) -> bool:
    ref = body.get("evaluation_reference")
    return isinstance(ref, Mapping) and ref.get("horizon_min") is None and ref.get("window_hours") is None


def normalize_outcome(outcome: FastingForecastOutcome, sent_request: Mapping[str, Any],
                      reading_ids: Sequence[str] = ()) -> ForecastReady | ForecastNotAvailable \
        | ForecastTemporarilyUnavailable:
    """Check a Phase 5.1 outcome against the request that produced it (see the module docstring)."""
    body, cid = outcome.body, outcome.correlation_id
    sent = sent_request["readings"]
    if not sent:
        return _inconsistent("no_readings_sent", cid)
    sent_at = [_instant(r["at"]) for r in sent]
    requested_at = _instant(sent_request["requested_at"])
    if body["request_id"] != sent_request["request_id"]:
        return _inconsistent("request_id_mismatch", cid)              # 5.1 checked it too; kept for direct callers
    if not _evaluation_reference_ok(body):
        return _inconsistent("evaluation_reference_not_a1", cid)
    labels = body["labels"]

    if outcome.status == "not_available":
        reasons = []
        for r in body["reasons"]:
            if r["code"] not in A1_REASON_CODES:
                return _inconsistent("reason_code_not_a1", cid)
            if r.get("missing_at"):
                return _inconsistent("missing_at_not_a1", cid)
            if r["code"] == "insufficient_history" and not (
                    r.get("provided") == len(sent) and isinstance(r.get("required"), int)
                    and r["required"] > r["provided"]):
                return _inconsistent("insufficient_history_inconsistent", cid)
            reasons.append(NotAvailableReason(r["code"], r.get("required"), r.get("provided")))
        return ForecastNotAvailable(
            decided_by="ml_service", reasons=tuple(reasons), contract_version=body["contract_version"],
            request_id=body["request_id"], prediction_id=body["prediction_id"], method_id=body["method"]["id"],
            method_version=body["method"]["version"], synthetic_basis=labels["synthetic_basis"],
            clinical_use=labels["clinical_use"], correlation_id=cid)

    result = body["result"]
    value = result["value_mg_dl"]
    if not VALUE_MIN_MG_DL <= value <= VALUE_MAX_MG_DL:
        return _inconsistent("result_out_of_supported_range", cid)    # D6: never clipped, never shown
    if result["history_readings"] != len(sent):
        return _inconsistent("history_readings_mismatch", cid)
    if result["readings_used"] > result["history_readings"]:
        return _inconsistent("readings_used_exceeds_history", cid)
    latest = _instant(result["latest_reading_at"])
    if latest not in sent_at:
        return _inconsistent("latest_reading_not_sent", cid)
    expected_age = (requested_at - latest).total_seconds() / 3600.0
    if abs(result["latest_reading_age_hours"] - expected_age) > AGE_TOLERANCE_HOURS:
        return _inconsistent("latest_reading_age_mismatch", cid)
    full_span = (max(sent_at) - min(sent_at)).total_seconds() / 86400.0
    if result["span_of_readings_used_days"] > full_span + SPAN_TOLERANCE_DAYS:
        return _inconsistent("span_exceeds_readings_sent", cid)
    return ForecastReady(
        contract_version=body["contract_version"], request_id=body["request_id"],
        prediction_id=body["prediction_id"], generated_at=body["generated_at"], method_id=body["method"]["id"],
        method_version=body["method"]["version"], method_kind=body["method"]["kind"], value_mg_dl=float(value),
        readings_used=int(result["readings_used"]), history_readings=int(result["history_readings"]),
        latest_reading_at=result["latest_reading_at"],
        latest_reading_age_hours=float(result["latest_reading_age_hours"]),
        span_of_readings_used_days=float(result["span_of_readings_used_days"]),
        requested_at=sent_request["requested_at"], time_zone=sent_request["time_zone"],
        reading_ids=tuple(reading_ids), synthetic_basis=labels["synthetic_basis"],
        clinical_use=labels["clinical_use"], label_note=labels["note"],
        evaluation_reference=MappingProxyType(dict(body["evaluation_reference"])), correlation_id=cid)


# ================================================================================================ errors
def normalize_error(error: BaseException) -> ForecastNeedsAction | ForecastTemporarilyUnavailable:
    cid = getattr(error, "correlation_id", None)

    def unavailable(cause: Cause, **kw) -> ForecastTemporarilyUnavailable:
        guidance = getattr(error, "retry_guidance", "never")
        return ForecastTemporarilyUnavailable(cause=cause, retry_guidance=guidance, correlation_id=cid, **kw)

    if isinstance(error, ForecastRequestError):
        return ForecastNeedsAction(codes=("request_not_buildable",), correlation_id=cid)
    if isinstance(error, MlRequestRejected):
        if error.error_code == "invalid_input" and error.issue_codes \
                and set(error.issue_codes) <= PATIENT_CORRECTABLE_ISSUES:
            return ForecastNeedsAction(codes=("ml_input_rejected",), ml_issue_codes=error.issue_codes,
                                       ml_issue_fields=error.issue_fields, correlation_id=cid)
        return unavailable("integration_defect", detail=error.error_code)
    if isinstance(error, MlRateLimited):
        return unavailable("rate_limited", retry_after_seconds=error.retry_after_seconds)
    if isinstance(error, (MlTimeout, MlRequestTimeout)):
        return unavailable("timeout", outcome_uncertain=getattr(error, "outcome_uncertain", False))
    if isinstance(error, MlConnectionError):
        return unavailable("service_unreachable", outcome_uncertain=error.outcome_uncertain)
    if isinstance(error, MlModelUnavailable):
        return unavailable("service_unavailable")
    if isinstance(error, MlInternalError):
        return unavailable("service_error")
    if isinstance(error, MlUnauthorized):
        return unavailable("configuration_error")
    if isinstance(error, MlIntegrationError):
        return unavailable("integration_defect", detail=error.reason)
    if isinstance(error, MlInvalidResponse):
        return unavailable("invalid_response", detail=error.reason)
    return ForecastTemporarilyUnavailable(cause="unexpected_failure", retry_guidance="never", correlation_id=cid)


# ================================================================================================ together
def run_fasting_forecast(preparation: A1Preparation, client: GlucoseForecastClient | None, *,
                         correlation_id: str | None = None) -> ForecastResult:
    """Phase 5.2's preparation -> (only when ready) ONE call through the Phase 5.1 client -> one of four results."""
    if isinstance(preparation, (A1NotAvailable, A1NeedsAction)):
        result = normalize_preparation(preparation)
    elif not isinstance(preparation, A1Ready):
        raise TypeError("run_fasting_forecast takes a Phase 5.2 preparation result")
    elif client is None:
        result = ForecastTemporarilyUnavailable(cause="service_disabled", retry_guidance="never")
    else:
        try:
            outcome = client.predict_fasting(preparation.request, correlation_id=correlation_id)
        except GlucoseForecastError as exc:
            result = normalize_error(exc)
        except Exception:                                   # never let an unknown failure look like a result
            result = ForecastTemporarilyUnavailable(cause="unexpected_failure", retry_guidance="never",
                                                    correlation_id=correlation_id)
        else:
            result = normalize_outcome(outcome, preparation.request, preparation.reading_ids)
    detail = getattr(result, "cause", None) or ",".join(getattr(result, "codes", ()) or ())
    logger.info("glucose_a1_result status=%s detail=%s", result.status, detail)
    return result
