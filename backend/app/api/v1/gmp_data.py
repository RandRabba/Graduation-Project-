"""Patient-data API for the separate GMP Backend (Generate My Plan). This server stays the owner of patient data.

    GET /api/v1/gmp/patient-data-bundle
        Authorization: Bearer <the PATIENT's Firebase ID token>        (role patient, verified here)
        X-DMS-Service-Assertion: <from the GMP Backend; purpose gmp.patient_bundle; sub = that patient's uid>
        -> PatientDataBundle 1.0.0 for that patient only (minimum data; explicit status per field)
    GET /api/v1/gmp/doctor-authorization?patient_uid=<uid>
        Authorization: Bearer <the DOCTOR's Firebase ID token>          (role doctor, verified here)
        X-DMS-Service-Assertion: <purpose gmp.doctor_link_check; sub = the patient uid>
        -> {"linked": true, "doctor_uid": ...} when this doctor follows this patient, otherwise 403

Both proofs are required: the service assertion shows the caller is the GMP Backend, the Firebase token shows
which person is asking (a patient only gets their own bundle; the uid must equal the assertion subject).
GMP_SERVICE_SECRET empty -> 503 (feature off).
Revocation: on these endpoints the caller's Firebase token is checked AGAIN with check_revoked=True (the GMP Backend
cannot check revocation itself), so patient data and doctor authorization are never given to a revoked session.
Replay: assertions are single use, recorded durably in Firestore (app/auth/service_assertions.py).
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials

from app.auth import deps
from app.auth.deps import bearer_scheme, require_doctor, require_patient
from app.auth.models import CurrentUser
from app.auth.service_assertions import InvalidServiceAssertion, ServiceAuthNotConfigured, verify_gmp_assertion
from app.auth.tokens import InvalidTokenError, TokenServiceError
from app.core.config import settings
from app.core.firebase import get_db
from app.repositories.gmp_data_repository import GmpDataRepository
from app.schemas.gmp_patient_data import DoctorAuthorizationOut, PatientDataBundle
from app.services import gmp_patient_data

router = APIRouter(prefix="/gmp", tags=["gmp"])


def get_gmp_repository(db=Depends(get_db)) -> GmpDataRepository:
    return GmpDataRepository(db)


def get_now() -> datetime:
    return datetime.now(timezone.utc)


def _check(assertion: str | None, purpose: str, subject: str, db) -> None:
    try:
        verify_gmp_assertion(assertion, purpose=purpose, subject=subject, db=db)
    except ServiceAuthNotConfigured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "GMP access is not configured") from None
    except InvalidServiceAssertion:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not an authorized GMP service request") from None


def _not_revoked(credentials: HTTPAuthorizationCredentials | None, uid: str) -> None:
    """Re-check the caller's token with revocation (one extra Firebase call; only on these sensitive routes)."""
    try:
        claims = deps.verify_token(credentials.credentials if credentials else "", check_revoked=True)
    except InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid, expired or revoked token") from None
    except TokenServiceError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not check the token right now") from None
    if claims.get("uid") != uid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token mismatch")


@router.get("/patient-data-bundle", response_model=PatientDataBundle, response_model_exclude_none=False)
def patient_data_bundle(patient: CurrentUser = Depends(require_patient),
                        assertion: str | None = Header(None, alias="X-DMS-Service-Assertion"),
                        credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
                        repo=Depends(get_gmp_repository), db=Depends(get_db), now: datetime = Depends(get_now)):
    _check(assertion, "gmp.patient_bundle", patient.uid, db)
    _not_revoked(credentials, patient.uid)
    return gmp_patient_data.collect(repo, patient.uid, now=now, window_days=settings.GMP_READINGS_WINDOW_DAYS)


@router.get("/doctor-authorization", response_model=DoctorAuthorizationOut)
def doctor_authorization(patient_uid: str = Query(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"),
                         doctor: CurrentUser = Depends(require_doctor),
                         assertion: str | None = Header(None, alias="X-DMS-Service-Assertion"),
                         credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
                         repo=Depends(get_gmp_repository), db=Depends(get_db)):
    _check(assertion, "gmp.doctor_link_check", patient_uid, db)
    _not_revoked(credentials, doctor.uid)
    if not repo.doctor_linked(doctor.uid, patient_uid):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This doctor does not follow this patient")
    return DoctorAuthorizationOut(linked=True, doctor_uid=doctor.uid)
