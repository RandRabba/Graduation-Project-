import logging

from fastapi import APIRouter, Depends, HTTPException, status

from app.access.doctor_access import get_repository
from app.auth.accounts import EmailTaken, FirebaseAccounts, get_accounts
from app.auth.deps import get_current_user, require_doctor, require_patient
from app.auth.models import CurrentUser
from app.core.firebase import get_db
from app.repositories.account_repository import AccountRepository
from app.repositories.doctor_repository import DoctorRepository
from app.schemas.account import EmailChangeIn, EmailChangeOut
from app.schemas.doctor import DoctorOut, DoctorProfileIn, MeOut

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


PROFILE_FIELDS = ("specialty", "hospital", "phone", "location")


def _doctor_out(doctor: CurrentUser, profile: dict | None, name: str | None = None) -> DoctorOut:
    details = (profile or {}).get("doctorProfile") or {}
    return DoctorOut(
        id=doctor.uid,
        name=name or doctor.name or doctor.email,
        email=doctor.email,
        **{k: str(details.get(k) or "") for k in PROFILE_FIELDS},
    )


@router.get("/doctor", response_model=DoctorOut)
def doctor_profile(
    doctor: CurrentUser = Depends(require_doctor),
    repo: DoctorRepository = Depends(get_repository),
):
    """The signed-in doctor: name (``users/{uid}.fullName``), the sign-in email (from the
    verified token) and the profile details. After a verified email change the profile copy
    of the email (``users/{uid}.email``) is brought in line here."""
    try:
        repo.sync_profile_email(doctor.uid, doctor.email)
    except Exception:  # only the copy; the sign-in email itself is already right
        logger.exception("Could not update the doctor's profile email")
    return _doctor_out(doctor, repo.user_profile(doctor.uid))


@router.put("/doctor", response_model=DoctorOut)
def update_doctor_profile(
    body: DoctorProfileIn,
    doctor: CurrentUser = Depends(require_doctor),
    repo: DoctorRepository = Depends(get_repository),
):
    """Saves the doctor's own name and profile details (only this doctor's ``users`` document;
    the email and role are never changed here). The name is also updated on the doctor's
    existing conversations, where the Patient App reads it."""
    details = {k: getattr(body, k) for k in PROFILE_FIELDS}
    repo.save_doctor_profile(doctor.uid, body.name, details)
    try:
        repo.rename_in_conversations(doctor.uid, body.name)
    except Exception:  # the saved profile stands; a conversation copy is refreshed when it is opened
        logger.exception("Could not update the doctor's name on the conversations")
    return _doctor_out(doctor, {"doctorProfile": details}, name=body.name)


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
