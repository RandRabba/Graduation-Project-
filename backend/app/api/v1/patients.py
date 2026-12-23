"""Doctor endpoints about patients (read only).

Everything here needs a doctor's token. Per-patient routes also need the
patient to be linked to that doctor, otherwise the answer is 404.
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query

from app.access.doctor_access import get_repository, linked_patient_uid
from app.auth.deps import require_doctor
from app.auth.models import CurrentUser
from app.repositories.doctor_repository import DoctorRepository
from app.schemas.doctor import DeletedAlertOut, PatientOut, ReadingOut, SosOut, WeightOut
from app.services import doctor_service

router = APIRouter(tags=["doctor"])

# The dashboard derives its glucose alerts from the readings of the last ALERT_DAYS days
# (doctor_dashboard/js/core/clinical.js): the deleted ones cover the same period. Keep both numbers equal.
ALERT_DAYS = 10


@router.get("/patients", response_model=dict[str, PatientOut])
def list_patients(
    doctor: CurrentUser = Depends(require_doctor),
    repo: DoctorRepository = Depends(get_repository),
):
    """The patients linked to this doctor, keyed by the patient's number
    (1, 2, 3... for this doctor; the other routes take the same number)."""
    result: dict[str, PatientOut] = {}
    for link in sorted(repo.linked_patients(doctor.uid), key=lambda link: link["seq"]):
        result[str(link["seq"])] = doctor_service.patient_out(repo.user_profile(link["id"]), link)
    return result


@router.get("/patients/{patient_id}/readings", response_model=list[ReadingOut])
def patient_readings(
    patient_uid: str = Depends(linked_patient_uid),  # the number in the URL, as a uid
    repo: DoctorRepository = Depends(get_repository),
    limit: int = Query(500, ge=1, le=2000, description="Newest readings to return"),
    since: int | None = Query(None, ge=0, description="Only readings at or after this Unix time (seconds)"),
):
    """Glucose readings, newest first."""
    since_time = datetime.fromtimestamp(since, tz=timezone.utc) if since is not None else None
    docs = repo.readings(patient_uid, limit=limit, since=since_time)
    readings = (doctor_service.reading_out(d) for d in docs)
    return [r for r in readings if r is not None]


@router.get("/patients/{patient_id}/weights", response_model=list[WeightOut])
def patient_weights(
    patient_uid: str = Depends(linked_patient_uid),  # this doctor's linked patients only
    repo: DoctorRepository = Depends(get_repository),
    limit: int = Query(200, ge=1, le=1000, description="Newest weights to return"),
    since: int | None = Query(None, ge=0, description="Only weights measured at or after this Unix time (seconds)"),
):
    """Body weights, newest first: ``[{id, kg, heightCm, bmi, at, src}, ...]``.

    Written by the Patient App (``patients/{uid}/weights``); caregivers never see them.
    """
    since_time = datetime.fromtimestamp(since, tz=timezone.utc) if since is not None else None
    weights = (doctor_service.weight_out(d) for d in repo.weights(patient_uid, limit=limit, since=since_time))
    return [w for w in weights if w is not None]


@router.get("/patients/{patient_id}/sos", response_model=list[SosOut])
def patient_sos(
    patient_uid: str = Depends(linked_patient_uid),
    repo: DoctorRepository = Depends(get_repository),
    limit: int = Query(50, ge=1, le=200, description="Newest SOS calls to return"),
):
    """The SOS calls the patient sent, newest first: ``[{id, at, note, notified, seen}, ...]``.

    ``seen`` is whether the caregiver has opened the call; it is read from the caregiver's notification, so it
    is only looked up for calls a caregiver was told about.
    """
    result = []
    for doc in repo.sos_calls(patient_uid, limit=limit):
        notification = repo.caregiver_notification(patient_uid, doc["id"]) if doc.get("caregiverNotified") is True else None
        sos = doctor_service.sos_out(doc, notification)
        if sos is not None:
            result.append(sos)
    return result


@router.get("/patients/{patient_id}/deleted-alerts", response_model=list[DeletedAlertOut])
def patient_deleted_alerts(
    patient_uid: str = Depends(linked_patient_uid),  # this doctor's linked patients only
    repo: DoctorRepository = Depends(get_repository),
    limit: int = Query(50, ge=1, le=200, description="Newest alerts to return"),
):
    """Critical glucose alerts of the last ``ALERT_DAYS`` days whose reading the patient deleted, newest first:
    ``[{id, v, at, type}, ...]``.

    The Patient App keeps an alert when its reading is deleted. "Deleted" means the reading's document is gone. Only
    readings the patient typed in: simulator readings are test data, and sensor readings cannot be deleted in the app.
    """
    since = datetime.now(timezone.utc) - timedelta(days=ALERT_DAYS)
    result = []
    for doc in repo.manual_critical_alerts(patient_uid, since=since):
        alert = doctor_service.deleted_alert_out(doc)
        if alert is None or alert.at < since.timestamp() or repo.reading_exists(patient_uid, alert.id):
            continue
        result.append(alert)
        if len(result) == limit:
            break
    return result


# ---------------------------------------------------------------------------
# Not stored anywhere yet.
#
# The dashboard asks for all of these for every patient when it loads
# (doctor_dashboard/js/data/http.js, loadFromApi), and one failing request
# stops the whole page. They answer with an empty list until the data exists.
# ---------------------------------------------------------------------------

_NOT_STORED_YET = ("meals", "requests")


def _empty_list_route(name: str) -> None:
    @router.get(f"/patients/{{patient_id}}/{name}", response_model=list, name=f"patient_{name}")
    def empty(_: str = Depends(linked_patient_uid)):
        return []


for _name in _NOT_STORED_YET:
    _empty_list_route(_name)
