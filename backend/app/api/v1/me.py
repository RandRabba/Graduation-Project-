import logging

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.accounts import EmailTaken, FirebaseAccounts, get_accounts
from app.auth.deps import get_current_user, require_doctor, require_patient
from app.auth.models import CurrentUser
from app.core.firebase import get_db
from app.repositories.account_repository import AccountRepository
from app.schemas.account import EmailChangeIn, EmailChangeOut
from app.schemas.doctor import DoctorOut, MeOut
from app.schemas.time_zone import TimeZoneIn, TimeZoneOut
from app.services.patient_time_zone import PROFILE_FIELD, ResolvedTimeZone, resolve_time_zone

logger = logging.getLogger(__name__)

router = APIRouter(tags=["account"])

# The Patient App tells the two refusals apart by these codes (lib/email_change.dart).
EMAIL_IN_USE = "email_in_use"
EMAIL_CAREGIVER = "email_caregiver"


def get_account_repository(db=Depends(get_db)) -> AccountRepository:
    return AccountRepository(db)


@router.get("/me", response_model=MeOut)
def me(user: CurrentUser = Depends(get_current_user)):
    """Who the token belongs to. Works for any role; handy to test a token."""
    return MeOut(uid=user.uid, email=user.email, role=user.role, name=user.name)


@router.get("/doctor", response_model=DoctorOut)
def doctor_profile(doctor: CurrentUser = Depends(require_doctor)):
    return DoctorOut(id=doctor.uid, name=doctor.name or doctor.email, email=doctor.email)


def _time_zone_out(resolved: ResolvedTimeZone) -> TimeZoneOut:
    return TimeZoneOut(
        timeZone=resolved.name, source=resolved.source, fallbackReason=resolved.fallback_reason
    )


@router.get("/me/time-zone", response_model=TimeZoneOut)
def get_time_zone(
    patient: CurrentUser = Depends(require_patient),
    repo: AccountRepository = Depends(get_account_repository),
):
    """The time zone the backend uses for the signed-in patient's local dates: the saved one, or the
    ``Asia/Hebron`` fallback with ``source: "fallback"`` and the reason (``not_set`` / ``invalid_saved``)."""
    return _time_zone_out(resolve_time_zone(repo.profile(patient.uid)))


@router.put("/me/time-zone", response_model=TimeZoneOut)
def set_time_zone(
    body: TimeZoneIn,
    patient: CurrentUser = Depends(require_patient),
    repo: AccountRepository = Depends(get_account_repository),
):
    """Saves the signed-in patient's own IANA time zone (``users/{uid}.timeZone``), as the Patient App
    detected it on the phone. Only the caller's own profile: there is no patient id in the path. A name
    that is not in the IANA time zone database is 422 and nothing is stored."""
    try:
        repo.set_time_zone(patient.uid, body.timeZone)
    except Exception:
        logger.exception("Could not save the patient's time zone")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not save the time zone",
        )
    return _time_zone_out(resolve_time_zone({PROFILE_FIELD: body.timeZone}))


def _conflict(code: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=code)


@router.put("/me/email", response_model=EmailChangeOut)
def change_email(
    body: EmailChangeIn,
    patient: CurrentUser = Depends(require_patient),
    accounts: FirebaseAccounts = Depends(get_accounts),
    repo: AccountRepository = Depends(get_account_repository),
):
    """Changes the signed-in patient's own email at once: the sign-in email (Firebase
    Authentication, not verified), ``users/{uid}.email`` and the doctors' link documents.

    No password or confirmation link: the patient's valid token is the proof. Answers with a
    custom token, so the app signs in with it and its session goes on. Refused (409) when
    another account signs in with that email (``email_in_use``) or when it is a caregiver's
    email (``email_caregiver``); an invalid email is 422.
    """
    new, old = body.email, patient.email
    if new != old:
        if repo.caregiver_email(new):
            raise _conflict(EMAIL_CAREGIVER)
        owner = accounts.uid_for_email(new)
        if owner is not None and owner != patient.uid:
            raise _conflict(EMAIL_IN_USE)

    # Made first, so a failure here changes nothing.
    token = accounts.custom_token(patient.uid)
    if new == old:
        return EmailChangeOut(email=new, token=token)

    try:
        accounts.set_email(patient.uid, new)
    except EmailTaken:  # taken in the meantime
        raise _conflict(EMAIL_IN_USE)
    try:
        repo.set_profile_email(patient.uid, new)
    except Exception:
        # Keep Authentication and the profile alike: put the sign-in email back.
        logger.exception("Could not save the new email in the profile")
        try:
            accounts.set_email(patient.uid, old)
        except Exception:
            logger.exception("Could not put the old sign-in email back")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not save the new email",
        )
    try:
        repo.set_doctor_link_emails(patient.uid, new)
    except Exception:
        # The email has changed; a doctor's copy can be fixed later and is only informative.
        logger.exception("Could not update the patient's email in the doctor links")
    return EmailChangeOut(email=new, token=token)
