"""M2.2 - doctor-patient confirmation routes (decision D6; C2-C9). The actor is always the signed-in account (token
-> stored user); no route reads a body or a query value. Error mapping (applied by _LinkRoute to this router only):

    401 / 403  login / role (app.security) - passed through unchanged; 403 also for a principal that is no longer a
               stored doctor account
    404        {"detail": "Not Found"} for every not-found / not-yours / nothing-to-answer case and bad path values
               (1-128 characters, no control characters) - one identical body, never 422
    409        {"code": "revision_conflict"} - a concurrent change won twice; {"code":
               "relationship_record_unverifiable"} - the patient's latest link record cannot be read (only for the
               doctor the patient currently selects; everyone else gets the 404 - E2). Nothing is written.
    503        store unavailable / a write that failed or whose outcome is unknown
    500        anything else (generic); the log holds exception TYPE names and the raise site only, never messages or
               patient data
"""
from __future__ import annotations

import logging
from typing import Callable, Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict

from ..config import now
from ..relationships import service
from ..security import require_role
from ..store import Store, StoreError, get_store
from .gmp import _PASS_THROUGH, _raise_site, _type_chain

log = logging.getLogger(__name__)

MAX_PATH_VALUE = 128
NOT_FOUND = {"detail": "Not Found"}


def _error_response(e: Exception) -> Response:
    if isinstance(e, service.LinkNotFound):
        return JSONResponse(NOT_FOUND, status_code=404)
    if isinstance(e, service.LinkConflict):
        return JSONResponse({"code": e.code}, status_code=409)
    if isinstance(e, service.NotPermitted):
        return JSONResponse({"detail": "Not permitted."}, status_code=403)
    if isinstance(e, StoreError):
        log.warning("doctor-link request: service unavailable: %s", type(e).__name__)
        return JSONResponse({"detail": "Service temporarily unavailable. Please try again later."}, status_code=503)
    file, line, function = _raise_site(e)
    log.error("doctor-link request failed unexpectedly: %s raised at %s:%d in %s", _type_chain(e), file, line, function)
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


class _LinkRoute(APIRoute):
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


router = APIRouter(tags=["doctor-links"], route_class=_LinkRoute)
patient_only = require_role("patient")
doctor_only = require_role("doctor")


def _valid_path_value(value) -> bool:
    return (type(value) is str and 1 <= len(value) <= MAX_PATH_VALUE
            and not any(ord(c) < 32 or ord(c) == 127 for c in value))


def _patient_path(patient_id: str) -> str:
    if not _valid_path_value(patient_id):
        raise service.LinkNotFound("invalid path value")
    return patient_id


# ------------------------------------------------------------------------------------------ response models
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DoctorCard(_Strict):
    id: str
    role: str
    full_name: str
    email: str
    specialty: str | None


class PatientDoctorLink(_Strict):
    doctor: DoctorCard | None
    status: Literal["none", "awaiting_confirmation", "pending", "active", "declined", "ended", "selection_incomplete",
                    "relationship_unverifiable"]
    origin: Literal["patient_selection", "legacy_selection"] | None
    requested_at: str | None
    responded_at: str | None


class PendingDoctorRequest(_Strict):                       # B1: exactly these five fields (no email)
    request_ref: str
    patient_id: str
    full_name: str | None
    origin: Literal["patient_selection", "legacy_selection"]
    requested_at: str | None


class ConfirmResult(_Strict):                              # B2 / C6 / C8
    patient_id: str
    status: Literal["active"]
    revision: int
    origin: Literal["patient_selection", "legacy_selection"]
    open_escalations: int | None
    undelivered_to_doctor: int | None
    changed: bool


class LinkDecision(_Strict):
    patient_id: str
    status: Literal["declined", "ended"]
    revision: int


class ConfirmedPatient(_Strict):                           # C9
    patient_id: str
    full_name: str | None
    confirmed_at: str


# ------------------------------------------------------------------------------------------ patient
@router.get("/patients/me/doctor-link", response_model=PatientDoctorLink)
def my_doctor_link(user: dict = Depends(patient_only), store: Store = Depends(get_store)):
    """The signed-in patient's doctor request / relationship status (C2)."""
    return service.patient_link_view(store, user["id"])


@router.delete("/patients/me/doctor", status_code=204)
def remove_my_doctor(user: dict = Depends(patient_only), store: Store = Depends(get_store)):
    """Withdraw the request / end the relationship with the selected doctor. users.doctor_id is not changed (A3)."""
    service.withdraw_patient_selection(store, user["id"], now())
    return Response(status_code=204)


# ------------------------------------------------------------------------------------------ doctor
@router.get("/doctor/patient-requests", response_model=list[PendingDoctorRequest])
def patient_requests(user: dict = Depends(doctor_only), store: Store = Depends(get_store)):
    """Pending requests to this doctor. Grants no access to any patient data (B1)."""
    return service.pending_requests(store, user)


@router.post("/doctor/patients/{patient_id}/confirm", response_model=ConfirmResult)
def confirm_patient(patient_id: str, user: dict = Depends(doctor_only), store: Store = Depends(get_store)):
    return service.confirm(store, user, _patient_path(patient_id), now())


@router.post("/doctor/patients/{patient_id}/decline", response_model=LinkDecision)
def decline_patient(patient_id: str, user: dict = Depends(doctor_only), store: Store = Depends(get_store)):
    return service.decline(store, user, _patient_path(patient_id), now())


@router.post("/doctor/patients/{patient_id}/end", response_model=LinkDecision)
def end_patient(patient_id: str, user: dict = Depends(doctor_only), store: Store = Depends(get_store)):
    return service.end_by_doctor(store, user, _patient_path(patient_id), now())


@router.get("/doctor/patients", response_model=list[ConfirmedPatient])
def my_patients(user: dict = Depends(doctor_only), store: Store = Depends(get_store)):
    """Confirmed patients only - no clinical data (C9)."""
    return service.confirmed_patients(store, user)
