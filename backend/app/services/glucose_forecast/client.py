"""Client of the independent glucose ML service: A1 (next fasting glucose) only. Phase 5.1.

    build_fasting_request(request_id=..., time_zone=..., requested_at=..., readings=[...], data_use="synthetic_test")
        -> dict                                    a contract 1.0 FastingForecastRequest, checked against its schema
    client = glucose_forecast_client_from_settings(settings)   -> GlucoseForecastClient | None (None = disabled)
    client.predict_fasting(request, correlation_id=None) -> FastingForecastOutcome      or raises GlucoseForecastError

What this module does NOT do (later stages, each needing its own authorisation): choose readings, read Firestore,
resolve the patient's time zone, store predictions, expose a route, or talk to an app. It never computes, invents or
adjusts a prediction, never invents a ``not_available``, and never retries or waits (see errors.py).

* SYNTHETIC TEST DATA ONLY (decision D-01). The ML service serves ``data_use: "synthetic_test"`` only, and this client
  refuses any other value. The caller must only pass readings of synthetic test accounts: the client cannot tell
  real readings from synthetic ones, so it must never be given real patient data.
* The API key (settings.ML_SERVICE_API_KEY) is sent only in the ``X-API-Key`` header; it never appears in logs,
  errors, ``repr`` or anything returned.
* Every answer is validated before it is returned: contract version 1.0, the vendored JSON schema (schemas.py), the
  echoed ``request_id``, the ok / not_available consistency rule of the contract, and the synthetic-only labels.
* One log line per call: outcome kind, HTTP status, duration and correlation id. Never the key, the body, the
  readings or any identifier of a patient.
"""
from __future__ import annotations

import json
import logging
import math
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Literal, Mapping, Sequence

from pydantic import SecretStr

from . import schemas
from .errors import (ForecastRequestError, GlucoseForecastError, MlConnectionError, MlIntegrationError,
                     MlInternalError, MlInvalidResponse, MlModelUnavailable, MlRateLimited, MlRequestRejected,
                     MlRequestTimeout, MlTimeout, MlUnauthorized)
from .transport import (HttpxTransport, Transport, TransportConnectionError, TransportRequest, TransportResponse,
                        TransportResponseTooLarge, TransportTimeout)

logger = logging.getLogger(__name__)

A1_PATH = "/api/v1/glucose/fasting/predict"          # ml_service/routes.py
API_KEY_HEADER = "X-API-Key"                          # ml_service/auth.py
CORRELATION_HEADER = "X-Correlation-ID"               # ml_service/app.py (CORRELATION_ID_RE)
CORRELATION_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{7,63}", re.ASCII)
DATA_USE = "synthetic_test"                           # D-01 / D8: the only value the ML service serves
_KEY_RE = re.compile(r"[\x21-\x7e]{16,512}", re.ASCII)  # printable ASCII, no spaces: safe in a header

# Contract application error codes (ErrorResponse schema) and the HTTP statuses the ML service gives them.
CONTRACT_ERROR_STATUSES = {"invalid_input": {400, 415, 422}, "unauthorized": {401}, "payload_too_large": {413},
                           "model_unavailable": {503}, "internal_error": {500}}
# Service-level codes (decision R-01; SERVICE.md section 8.1): not part of the prediction contract.
SERVICE_ERROR_STATUSES = {"not_found": {404}, "method_not_allowed": {405}, "request_timeout": {408},
                          "rate_limited": {429}}

# Settings bounds (outside them the configuration is refused, never silently corrected).
CONNECT_TIMEOUT_RANGE = (0.1, 10.0)
READ_TIMEOUT_RANGE = (0.5, 60.0)


# ================================================================================================ request
@dataclass(frozen=True)
class FastingReading:
    """One fasting reading: a timezone-aware moment and a value in mg/dL."""
    at: datetime
    value: float


def _utc_text(moment: datetime, what: str) -> str:
    if not isinstance(moment, datetime) or moment.tzinfo is None or moment.utcoffset() is None:
        raise ForecastRequestError((f"{what}: timezone-aware datetime required",))   # never guess an offset
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def build_fasting_request(*, request_id: str, time_zone: str, requested_at: datetime,
                          readings: Sequence[FastingReading], data_use: Literal["synthetic_test"]) -> dict:
    """A contract 1.0 ``FastingForecastRequest``. Readings are sent as given (order and values unchanged): choosing,
    ordering and checking them against D-03 / D-04 is the caller's job (Phase 5.2), and the ML service checks them
    again. ``data_use`` has no default on purpose: the caller states that the readings are synthetic test data."""
    if data_use != DATA_USE:
        raise ForecastRequestError(("$.data_use: only 'synthetic_test' may be sent (decision D-01)",))
    items = []
    for i, reading in enumerate(readings):
        value = reading.value
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ForecastRequestError((f"$.readings[{i}].value: finite number required",))
        items.append({"at": _utc_text(reading.at, f"$.readings[{i}].at"), "value": float(value)})
    body = {"contract_version": schemas.CONTRACT_VERSION, "request_id": request_id, "data_use": data_use,
            "unit": "mg/dL", "time_zone": time_zone, "requested_at": _utc_text(requested_at, "$.requested_at"),
            "readings": items}
    _check_request(body)
    return body


def _check_request(body: Any) -> None:
    problems = schemas.validate("FastingForecastRequest", body)
    if problems:
        raise ForecastRequestError(tuple(problems))
    if body["data_use"] != DATA_USE:
        raise ForecastRequestError(("$.data_use: only 'synthetic_test' may be sent (decision D-01)",))


# ================================================================================================ outcome
@dataclass(frozen=True)
class NotAvailableReason:
    code: str
    required: int | None
    provided: int | None


@dataclass(frozen=True)
class FastingForecastOutcome:
    """A validated ML prediction outcome. ``status`` ``ok``: ``value_mg_dl`` is the ML's synthetic-only estimate;
    ``not_available``: no forecast, see ``reasons``. ``body`` is the validated answer as received (for later storage).
    """
    status: Literal["ok", "not_available"]
    request_id: str
    prediction_id: str
    generated_at: str
    method_id: str
    method_version: str
    value_mg_dl: float | None
    readings_used: int | None
    latest_reading_at: str | None
    reasons: tuple[NotAvailableReason, ...]
    correlation_id: str
    body: Mapping[str, Any] = field(repr=False, compare=False)
    synthetic_basis: bool = True
    clinical_use: bool = False


def _outcome(body: dict, correlation_id: str) -> FastingForecastOutcome:
    result = body.get("result")
    return FastingForecastOutcome(
        status=body["status"], request_id=body["request_id"], prediction_id=body["prediction_id"],
        generated_at=body["generated_at"], method_id=body["method"]["id"], method_version=body["method"]["version"],
        value_mg_dl=float(result["value_mg_dl"]) if result else None,
        readings_used=int(result["readings_used"]) if result else None,
        latest_reading_at=result["latest_reading_at"] if result else None,
        reasons=tuple(NotAvailableReason(r["code"], r.get("required"), r.get("provided"))
                      for r in body.get("reasons", [])),
        correlation_id=correlation_id, body=body)


# ================================================================================================ client
class GlucoseForecastClient:
    def __init__(self, transport: Transport, api_key: str | SecretStr, *,
                 correlation_id_factory: Callable[[], str] = lambda: uuid.uuid4().hex,
                 clock: Callable[[], float] = time.monotonic):
        key = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
            raise ValueError("ML_SERVICE_API_KEY must be 16-512 printable ASCII characters without spaces")
        schemas.approved_schemas()                     # refuse to start with changed contract files
        self.__key = key
        self._transport = transport
        self._new_correlation_id = correlation_id_factory
        self._clock = clock

    def __repr__(self) -> str:                         # never show the key
        return f"GlucoseForecastClient(transport={self._transport!r})"

    def predict_fasting(self, request: Mapping[str, Any], *, correlation_id: str | None = None
                        ) -> FastingForecastOutcome:
        """Send one A1 request (exactly once) and return the validated outcome, or raise GlucoseForecastError."""
        cid = correlation_id if correlation_id is not None else self._new_correlation_id()
        if not isinstance(cid, str) or not CORRELATION_ID_RE.fullmatch(cid):
            raise ValueError("correlation_id must match the ML service's X-Correlation-ID format")
        body = dict(request)
        _check_request(body)
        payload = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        outgoing = TransportRequest("POST", A1_PATH, {API_KEY_HEADER: self.__key, "Content-Type": "application/json",
                                                      "Accept": "application/json", CORRELATION_HEADER: cid}, payload)
        started = self._clock()
        status = None
        try:
            try:
                answer = self._transport.send(outgoing)
            except TransportTimeout as exc:
                raise MlTimeout(phase=exc.phase, correlation_id=cid) from None
            except TransportConnectionError as exc:
                raise MlConnectionError(stage=exc.stage, correlation_id=cid) from None
            except TransportResponseTooLarge:
                raise MlInvalidResponse(reason="too_large", correlation_id=cid) from None
            status = answer.status
            outcome = _interpret(answer, body["request_id"], cid)
        except GlucoseForecastError as exc:
            _log(exc.kind, status, started, self._clock(), cid, logging.WARNING)
            raise
        _log(outcome.status, status, started, self._clock(), cid, logging.INFO)
        return outcome


def _log(outcome: str, status: int | None, started: float, ended: float, cid: str, level: int) -> None:
    logger.log(level, "glucose_forecast_call method=a1 outcome=%s http_status=%s duration_ms=%.1f correlation_id=%s",
               outcome, status, (ended - started) * 1000, cid)


# ================================================================================================ answers
def _json_body(answer: TransportResponse) -> Any:
    """The answer's JSON, or None when it is not a JSON answer."""
    content_type = answer.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        return None
    try:
        return schemas.parse_json_strictly(answer.body)
    except ValueError:
        return None


def _retry_after(answer: TransportResponse) -> int | None:
    text = answer.headers.get("retry-after", "").strip()
    if not re.fullmatch(r"\d{1,6}", text, re.ASCII):       # delta-seconds only; anything else is not trusted
        return None
    return int(text)


def _interpret(answer: TransportResponse, request_id: str, cid: str) -> FastingForecastOutcome:
    status = answer.status

    def invalid(reason: str) -> MlInvalidResponse:
        return MlInvalidResponse(reason=reason, http_status=status, correlation_id=cid)

    body = _json_body(answer)
    if status == 200:
        if body is None:
            raise invalid("not_json")
        if not isinstance(body, dict) or "status" not in body:
            raise invalid("unexpected_structure")
        if body.get("contract_version") != schemas.CONTRACT_VERSION:       # required here, not just defaulted
            raise invalid("contract_version_mismatch")
        if schemas.validate("FastingForecastResponse", body):
            raise invalid("schema_mismatch")
        if body["request_id"] != request_id:
            raise invalid("request_id_mismatch")
        has_result, reasons = body.get("result") is not None, body.get("reasons", [])
        # The contract's own rule (contracts.py _check_status); JSON Schema cannot express it.
        if (body["status"] == "ok" and (not has_result or reasons)) or \
                (body["status"] == "not_available" and (has_result or not reasons)):
            raise invalid("inconsistent_outcome")
        labels = body.get("labels")
        if not isinstance(labels, dict) or labels.get("synthetic_basis") is not True \
                or labels.get("clinical_use") is not False:
            raise invalid("missing_safety_labels")
        return _outcome(body, cid)

    if status in (404, 405, 408, 429, 400, 401, 413, 415, 422, 500, 503):
        if body is None:
            if status == 503:                                  # uvicorn's plain-text 503 (connection cap)
                raise MlModelUnavailable(http_status=status, correlation_id=cid)
            raise invalid("not_json")
        _raise_error_body(body, answer, request_id, cid, invalid)
    raise MlIntegrationError(reason="unexpected_status", http_status=status, correlation_id=cid)


def _raise_error_body(body: Any, answer: TransportResponse, request_id: str, cid: str, invalid) -> None:
    status = answer.status
    if not isinstance(body, dict):
        raise invalid("unexpected_structure")
    error = body.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    if code is None:
        raise invalid("unexpected_structure")
    if body.get("contract_version") != schemas.CONTRACT_VERSION:
        raise invalid("contract_version_mismatch")
    if code in CONTRACT_ERROR_STATUSES:
        if schemas.validate("ErrorResponse", body):
            raise invalid("schema_mismatch")
        if status not in CONTRACT_ERROR_STATUSES[code]:
            raise invalid("status_code_mismatch")
        if body.get("request_id") not in (None, request_id):
            raise invalid("request_id_mismatch")
        issues = error.get("issues", [])
        if code in ("invalid_input", "payload_too_large"):
            raise MlRequestRejected(error_code=code, issue_codes=tuple(i["code"] for i in issues),
                                    issue_fields=tuple(i.get("field") for i in issues), http_status=status,
                                    correlation_id=cid)
        raise {"unauthorized": MlUnauthorized, "model_unavailable": MlModelUnavailable,
               "internal_error": MlInternalError}[code](http_status=status, correlation_id=cid)
    if code in SERVICE_ERROR_STATUSES:
        # SERVICE.md 8.1: same envelope, request_id always null, issues empty; never a prediction outcome.
        if set(body) != {"contract_version", "request_id", "error"} or body["request_id"] is not None \
                or set(error) - {"code", "message", "issues"} or not isinstance(error.get("message"), str) \
                or len(error["message"]) > 300 or error.get("issues", []) != []:
            raise invalid("schema_mismatch")
        if status not in SERVICE_ERROR_STATUSES[code]:
            raise invalid("status_code_mismatch")
        if code == "rate_limited":
            raise MlRateLimited(retry_after_seconds=_retry_after(answer), http_status=status,
                                correlation_id=cid)
        if code == "request_timeout":
            raise MlRequestTimeout(http_status=status, correlation_id=cid)
        raise MlIntegrationError(reason=code, http_status=status, correlation_id=cid)
    raise invalid("unexpected_structure")


# ================================================================================================ settings
def glucose_forecast_client_from_settings(settings, *, transport: Transport | None = None
                                          ) -> GlucoseForecastClient | None:
    """None when ML_SERVICE_ENABLED is false. When enabled, a missing or unacceptable setting raises ValueError
    (the message never contains the key). ``transport`` replaces the HTTP transport (tests)."""
    if not settings.ML_SERVICE_ENABLED:
        return None
    key = settings.ML_SERVICE_API_KEY.get_secret_value()
    if not key:
        raise ValueError("ML_SERVICE_API_KEY is not set")
    connect, read = settings.ML_SERVICE_CONNECT_TIMEOUT_SECONDS, settings.ML_SERVICE_READ_TIMEOUT_SECONDS
    if not CONNECT_TIMEOUT_RANGE[0] <= connect <= CONNECT_TIMEOUT_RANGE[1]:
        raise ValueError(f"ML_SERVICE_CONNECT_TIMEOUT_SECONDS must be within {CONNECT_TIMEOUT_RANGE}")
    if not READ_TIMEOUT_RANGE[0] <= read <= READ_TIMEOUT_RANGE[1]:
        raise ValueError(f"ML_SERVICE_READ_TIMEOUT_SECONDS must be within {READ_TIMEOUT_RANGE}")
    if transport is None:
        transport = HttpxTransport(settings.ML_SERVICE_BASE_URL, connect_timeout_seconds=connect,
                                   read_timeout_seconds=read)
    return GlucoseForecastClient(transport, key)
