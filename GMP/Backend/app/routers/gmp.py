"""GMP Stage 5b - the ONE Generate My Plan HTTP route: the assigned doctor records medical follow-up (T9).

There is no T8 (alert delivery) route: delivery updates are recorded in-process by the delivery service
(app.gmp.service.record_alert_delivery with app.gmp.trusted.delivery_service_principal).

The actor is the signed-in doctor (token -> stored account, app.security), never a value from the request; the route
reads no body and no query parameters. Error mapping, applied by _GmpRoute to this router only:
  401 / 403  login / role (app.security, unchanged) - FastAPI / Starlette exceptions pass through untouched
  404        {"detail": "Not Found"} for every not-found / not-your-patient case and bad path values (never 422)
  403        a genuine authorization refusal
  409        a revision conflict or a structural refusal of the transition
  503        store unavailable / write not applied / write outcome unknown / server signing-key configuration
  500        anything else, including a refusal of unidentifiable origin (generic)

Logging never contains exception messages, traceback text, patient data, configuration values or full paths: a 503
logs the exception type; a 500 logs the exception type chain and the raise site (file basename, line, function).
"""
from __future__ import annotations

import logging
import os
from typing import Callable

from fastapi import APIRouter, Depends, Request, Response
from fastapi.exceptions import RequestValidationError, ResponseValidationError, WebSocketRequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..gmp import service
from ..gmp.authorization import TransitionNotAuthorized
from ..gmp.contracts.cycle import (CycleError, EvaluationNotPermitted, InvalidCycleState, InvalidEscalationChange,
                                   InvalidNewEscalation)
from ..gmp.contracts.trust import TrustError
from ..gmp.storage import RevisionConflict, WriteNotApplied, WriteOutcomeUnknown
from ..security import require_role
from ..store import Store, StoreError, get_store

log = logging.getLogger(__name__)

MAX_PATH_VALUE = 128
NOT_FOUND = {"detail": "Not Found"}                       # identical to FastAPI's body for an unmatched route
_PASS_THROUGH = (StarletteHTTPException, RequestValidationError, ResponseValidationError,
                 WebSocketRequestValidationError)
_STRUCTURAL = (RevisionConflict, EvaluationNotPermitted, InvalidEscalationChange, InvalidNewEscalation,
               InvalidCycleState)
_UNAVAILABLE = (StoreError, WriteNotApplied, WriteOutcomeUnknown,   # StoreError includes StoreUnavailable
                service.SigningUnavailable)                        # server signing-key configuration
_MAX_CHAIN = 5


def _type_chain(e: BaseException) -> str:
    """Exception TYPE names along the __cause__ / __context__ chain (never a message). Bounded to _MAX_CHAIN
    entries and cycle-safe (an exception already seen ends the chain)."""
    names, seen, current = [], set(), e
    while current is not None:
        if id(current) in seen:
            names.append("(cycle)")
            break
        if len(names) == _MAX_CHAIN:
            names.append("...")
            break
        seen.add(id(current))
        names.append(type(current).__name__)
        cause = current.__cause__
        current = cause if cause is not None else (None if current.__suppress_context__ else current.__context__)
    return " <- ".join(names)


def _raise_site(e: BaseException) -> tuple[str, int, str]:
    """Where `e` was raised: source file BASENAME, line number, function name (innermost traceback frame)."""
    tb = e.__traceback__
    if tb is None:
        return "unknown", 0, "unknown"
    while tb.tb_next is not None:
        tb = tb.tb_next
    code = tb.tb_frame.f_code
    return os.path.basename(code.co_filename), tb.tb_lineno or 0, code.co_name


def _error_response(e: Exception) -> Response:
    if isinstance(e, service.NotFound):
        return JSONResponse(NOT_FOUND, status_code=404)
    if isinstance(e, _STRUCTURAL):                         # before CycleError: these are CycleErrors too
        return JSONResponse({"detail": "Conflict"}, status_code=409)
    if isinstance(e, (service.NotPermitted, TransitionNotAuthorized, TrustError, CycleError)):
        return JSONResponse({"detail": "Not permitted."}, status_code=403)
    if isinstance(e, _UNAVAILABLE):
        log.warning("GMP request: service unavailable: %s", type(e).__name__)
        return JSONResponse({"detail": "Service temporarily unavailable. Please try again later."},
                            status_code=503)
    file, line, function = _raise_site(e)
    log.error("GMP request failed unexpectedly: %s raised at %s:%d in %s", _type_chain(e), file, line, function)
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


class _GmpRoute(APIRoute):
    """Wraps the whole request handling of this router's routes, including dependency resolution (so a quarantined
    store met while checking the login is also a 503). FastAPI / Starlette exceptions are re-raised unchanged, so
    their normal handlers produce the existing 401 / 403 / 404 / 422 responses."""

    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                return await handler(request)
            except _PASS_THROUGH:
                raise
            except Exception as e:                         # noqa: BLE001 - mapped; never leaks details
                return _error_response(e)

        return guarded


router = APIRouter(prefix="/gmp", tags=["gmp"], route_class=_GmpRoute)


def _valid_path_value(value) -> bool:
    return (type(value) is str and 1 <= len(value) <= MAX_PATH_VALUE
            and not any(ord(c) < 32 or ord(c) == 127 for c in value))


@router.post("/patients/{patient_id}/escalations/{escalation_id}/follow-up")
def record_follow_up(patient_id: str, escalation_id: str, user: dict = Depends(require_role("doctor")),
                     store: Store = Depends(get_store)):
    """The signed-in doctor records that medical follow-up happened for this open escalation of their patient."""
    if not (_valid_path_value(patient_id) and _valid_path_value(escalation_id)):
        raise service.NotFound("invalid path value")
    saved = service.record_medical_follow_up(store, user, patient_id, escalation_id)
    return {"patient_id": saved.patient_id, "escalation_id": escalation_id, "revision": saved.revision,
            "status": saved.status.value}
