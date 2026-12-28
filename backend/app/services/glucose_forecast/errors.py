"""Typed failures of a glucose forecast call. A prediction outcome (``ok`` / ``not_available``) is NEVER an error.

Every failure has a fixed, safe ``str()`` (no API key, no readings, no text taken from the ML answer) and a
``kind``. ``retry_guidance`` documents what a FUTURE caller may do; the client itself never retries or waits.

| class                    | kind              | when                                                     | retry_guidance    |
|--------------------------|-------------------|----------------------------------------------------------|-------------------|
| ForecastRequestError     | request_not_valid | the request fails the contract BEFORE anything is sent   | never             |
| MlRequestRejected        | invalid_request   | ML answered 400 / 413 / 415 / 422 (contract errors)      | never             |
| MlUnauthorized           | unauthorized      | ML answered 401 (backend key wrong: configuration defect)| never             |
| MlModelUnavailable       | model_unavailable | ML answered 503 (JSON or uvicorn's plain-text 503)       | later             |
| MlInternalError          | internal_error    | ML answered 500                                          | never             |
| MlRateLimited            | rate_limited      | ML answered 429 (``retry_after_seconds`` from Retry-After)| after_retry_after |
| MlRequestTimeout         | request_timeout   | ML answered 408 (it did not receive the body in time)    | at_most_once      |
| MlIntegrationError       | integration_error | 404 / 405 / any other unexpected HTTP status (e.g. 3xx)  | never             |
| MlTimeout                | timeout           | no answer in time (``phase``; ``outcome_uncertain``)     | at_most_once      |
| MlConnectionError        | connection_failed | the service could not be reached / the connection broke  | at_most_once      |
| MlInvalidResponse        | invalid_response  | unreadable, too large, wrong contract version, wrong     | never             |
|                          |                   | structure, request_id mismatch, status/code mismatch     |                   |

The four HTTP-level codes ``not_found``, ``method_not_allowed``, ``request_timeout``, ``rate_limited`` are the ML
SERVICE's codes (decision R-01), not prediction-contract codes; they are reported here as service failures and are
never turned into ``not_available`` or a forecast.
"""
from __future__ import annotations

from typing import ClassVar, Literal


class GlucoseForecastError(Exception):
    kind: ClassVar[str] = "error"
    retry_guidance: ClassVar[Literal["never", "later", "after_retry_after", "at_most_once"]] = "never"
    safe_message: ClassVar[str] = "The glucose forecast service call failed."

    def __init__(self, *, http_status: int | None = None, correlation_id: str | None = None):
        super().__init__(self.safe_message)
        self.http_status = http_status
        self.correlation_id = correlation_id

    def __repr__(self) -> str:
        return f"{type(self).__name__}(kind={self.kind!r}, http_status={self.http_status!r})"


class ForecastRequestError(GlucoseForecastError, ValueError):
    """The request does not satisfy the contract; nothing was sent. ``problems``: JSON paths + keywords, no values."""
    kind = "request_not_valid"
    safe_message = "The glucose forecast request does not satisfy the ML contract; nothing was sent."

    def __init__(self, problems: tuple[str, ...]):
        super().__init__()
        self.problems = tuple(problems)


class MlRequestRejected(GlucoseForecastError):
    """``error_code``: the contract code (invalid_input / payload_too_large); ``issue_codes`` / ``issue_fields``:
    the contract's issue codes and field paths, in the order given (messages are not kept)."""
    kind = "invalid_request"
    safe_message = "The ML service refused the forecast request as invalid."

    def __init__(self, *, error_code: str, issue_codes: tuple[str, ...] = (), issue_fields: tuple[str | None, ...] = (),
                 http_status: int | None = None, correlation_id: str | None = None):
        super().__init__(http_status=http_status, correlation_id=correlation_id)
        self.error_code = error_code
        self.issue_codes = tuple(issue_codes)
        self.issue_fields = tuple(issue_fields)


class MlUnauthorized(GlucoseForecastError):
    kind = "unauthorized"
    safe_message = "The ML service did not accept the backend's credentials."


class MlModelUnavailable(GlucoseForecastError):
    kind = "model_unavailable"
    retry_guidance = "later"
    safe_message = "The glucose forecasting model is not available right now."


class MlInternalError(GlucoseForecastError):
    kind = "internal_error"
    safe_message = "The ML service failed while processing the forecast."


class MlRateLimited(GlucoseForecastError):
    kind = "rate_limited"
    retry_guidance = "after_retry_after"
    safe_message = "The ML service is receiving too many requests."

    def __init__(self, *, retry_after_seconds: int | None, http_status: int | None = None,
                 correlation_id: str | None = None):
        super().__init__(http_status=http_status, correlation_id=correlation_id)
        self.retry_after_seconds = retry_after_seconds


class MlRequestTimeout(GlucoseForecastError):
    kind = "request_timeout"
    retry_guidance = "at_most_once"
    safe_message = "The ML service did not receive the request in time."


class MlIntegrationError(GlucoseForecastError):
    """Wrong URL / method or an HTTP status the ML service never sends: a defect to fix, not to retry."""
    kind = "integration_error"
    safe_message = "The ML service answered in a way that indicates an integration defect."

    def __init__(self, *, reason: str, http_status: int | None = None, correlation_id: str | None = None):
        super().__init__(http_status=http_status, correlation_id=correlation_id)
        self.reason = reason                       # not_found / method_not_allowed / unexpected_status


class MlTimeout(GlucoseForecastError):
    """``outcome_uncertain`` is True when the request may have reached the service (write / read phase)."""
    kind = "timeout"
    retry_guidance = "at_most_once"
    safe_message = "The ML service did not answer in time."

    def __init__(self, *, phase: str, correlation_id: str | None = None):
        super().__init__(correlation_id=correlation_id)
        self.phase = phase
        self.outcome_uncertain = phase in ("write", "read")


class MlConnectionError(GlucoseForecastError):
    kind = "connection_failed"
    retry_guidance = "at_most_once"
    safe_message = "The ML service could not be reached."

    def __init__(self, *, stage: str, correlation_id: str | None = None):
        super().__init__(correlation_id=correlation_id)
        self.stage = stage
        self.outcome_uncertain = stage == "exchange"


class MlInvalidResponse(GlucoseForecastError):
    """``reason``: not_json, too_large, contract_version_mismatch, schema_mismatch, request_id_mismatch,
    inconsistent_outcome, missing_safety_labels, status_code_mismatch, unexpected_structure."""
    kind = "invalid_response"
    safe_message = "The ML service answer could not be used."

    def __init__(self, *, reason: str, http_status: int | None = None, correlation_id: str | None = None):
        super().__init__(http_status=http_status, correlation_id=correlation_id)
        self.reason = reason
