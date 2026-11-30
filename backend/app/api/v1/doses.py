"""The doses a patient should have taken and the ones they took (for the adherence on the dashboard).

The doctor's prescriptions are in ``conversations/.../prescriptions`` and the patient marks doses as taken in the
Patient App (``patients/{uid}/doses``). The schedule is worked out here (``app/services/dose_service.py``).
Per-patient routes need the patient to be linked to the calling doctor (otherwise 404).
"""

from datetime import datetime, timedelta, timezone, tzinfo
from functools import lru_cache

from fastapi import APIRouter, Depends, Query

from app.access.doctor_access import get_repository, linked_patient_uid
from app.api.v1.clinical import get_clinical_repository
from app.auth.deps import require_doctor
from app.auth.models import CurrentUser
from app.core.config import settings
from app.repositories.clinical_repository import ClinicalRepository
from app.repositories.doctor_repository import DoctorRepository
from app.schemas.doctor import DoseOut
from app.services import dose_service

router = APIRouter(tags=["doctor"])


def get_now() -> datetime:
    return datetime.now(timezone.utc)


@lru_cache
def _clinic_zone(name: str) -> tzinfo:
    return dose_service.load_zone(name)


def get_clinic_zone() -> tzinfo:
    return _clinic_zone(settings.CLINIC_TIMEZONE)


@router.get("/patients/{patient_id}/doses", response_model=list[DoseOut])
def read_doses(
    doctor: CurrentUser = Depends(require_doctor),
    patient_uid: str = Depends(linked_patient_uid),
    repo: DoctorRepository = Depends(get_repository),
    clinical: ClinicalRepository = Depends(get_clinical_repository),
    now: datetime = Depends(get_now),
    zone: tzinfo = Depends(get_clinic_zone),
    days: int = Query(30, ge=1, le=90, description="How many days back"),
):
    """The doses due in the last ``days`` days, oldest first: ``[{rx, ver, at, slot, taken}, ...]``.

    ``at`` is when the dose was due (Unix seconds) and ``taken`` is whether the patient marked it as taken. A dose
    still to come is not listed, and one not marked as taken counts as missed three hours after its time.
    """
    prescriptions = clinical.prescriptions(doctor.uid, patient_uid)
    if not prescriptions:
        return []
    consultation_at = {c["id"]: c.get("at") for c in clinical.consultations(doctor.uid, patient_uid, limit=1000)}
    since = (now.astimezone(zone) - timedelta(days=days + 1)).date().isoformat()
    taken = dose_service.taken_keys(repo.dose_logs(patient_uid, since_day=since))
    return dose_service.build_doses(prescriptions, consultation_at, taken, now=now, zone=zone, days=days)
