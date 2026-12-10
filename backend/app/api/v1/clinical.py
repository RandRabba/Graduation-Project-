"""The doctor's consultations and the prescriptions the Patient App shows.

Consultations are the doctor's private record (``doctors/.../consultations``): the dashboard saves one with
``POST`` and reads them back with ``GET``. The dashboard works the prescriptions out of the consultations
(``deriveRegimen``) and sends them to ``prescriptions/sync``, which copies them where the patient can read them
(``conversations/.../prescriptions``). Per-patient routes need the patient to be linked to the calling doctor
(otherwise 404).
"""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from app.access.doctor_access import linked_patient_uid
from app.api.v1.chat import get_chat_repository
from app.auth.deps import require_doctor
from app.auth.models import CurrentUser
from app.core.firebase import get_db
from app.repositories.chat_repository import ChatRepository
from app.repositories.clinical_repository import ClinicalRepository
from app.schemas.clinical import MAX_PRESCRIPTIONS, ConsultationIn, PrescriptionIn
from app.services import doctor_service

router = APIRouter(tags=["doctor"])


def get_clinical_repository(db=Depends(get_db)) -> ClinicalRepository:
    return ClinicalRepository(db)


@router.get("/patients/{patient_id}/consultations", response_model=list[dict[str, Any]])
def read_consultations(
    patient_uid: str = Depends(linked_patient_uid),
    doctor: CurrentUser = Depends(require_doctor),
    clinical: ClinicalRepository = Depends(get_clinical_repository),
    limit: int = Query(500, ge=1, le=1000, description="Newest consultations to return"),
):
    """This doctor's consultations with the patient, oldest first, each with its ``id``."""
    records = (doctor_service.consultation_out(c) for c in clinical.consultations(doctor.uid, patient_uid, limit=limit))
    return [r for r in records if r is not None]


@router.post("/patients/{patient_id}/consultations", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
def add_consultation(
    body: ConsultationIn,
    patient_uid: str = Depends(linked_patient_uid),
    doctor: CurrentUser = Depends(require_doctor),
    clinical: ClinicalRepository = Depends(get_clinical_repository),
):
    """Save a consultation. Answers with the stored record, including the ``id`` the server gave it.

    The author (``by``) is always the signed-in doctor (their profile name, or their email when the profile has no
    name), whatever the form sent: a client can't write a consultation in someone else's name. Consultations stored
    before this rule are left as they are."""
    record = {**body.stored(), "by": doctor.name or doctor.email}
    return clinical.add_consultation(doctor.uid, patient_uid, record)


@router.post("/patients/{patient_id}/prescriptions/sync")
def sync_prescriptions(
    body: PrescriptionIn | list[PrescriptionIn] = Body(...),
    patient_uid: str = Depends(linked_patient_uid),
    doctor: CurrentUser = Depends(require_doctor),
    clinical: ClinicalRepository = Depends(get_clinical_repository),
    chat: ChatRepository = Depends(get_chat_repository),
):
    """Make the Patient App's prescriptions the ones sent: one version or a list of them (at most 200).

    A version sent again replaces the stored one (by ``version_id``), so the dashboard can send the whole regimen
    after every consultation. The patient finds the prescriptions through the conversation, so it is made if needed.
    """
    items = body if isinstance(body, list) else [body]
    if len(items) > MAX_PRESCRIPTIONS:
        raise HTTPException(422, f"at most {MAX_PRESCRIPTIONS} prescriptions at once")
    chat.ensure_conversation(doctor.uid, patient_uid, doctor.name or doctor.email)
    taken_at = {c["id"]: c.get("at") for c in clinical.consultations(doctor.uid, patient_uid, limit=1000)}

    def started_at(item: PrescriptionIn) -> datetime | None:
        at = taken_at.get(item.consultation_id)
        return datetime.fromtimestamp(at, timezone.utc) if isinstance(at, int) and not isinstance(at, bool) else None

    synced = clinical.sync_prescriptions(
        doctor.uid, patient_uid, [doctor_service.prescription_doc(i, started_at(i)) for i in items]
    )
    return {"synced": synced}
