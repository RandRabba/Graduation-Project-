"""Reminders the doctor sets for a linked patient; they reach the Patient App.

The doctor's reminder is stored in ``patients/{patientUid}/reminders`` (``reminder_repository.py``), the
collection the Patient App reads and schedules on the phone. Per-patient routes need the patient to be
linked to the calling doctor (otherwise 404), like every other patient route.

    POST   /patients/{patient_id}/reminders                 create one (the time must be in the future)
    GET    /reminders                                       this doctor's reminders, all linked patients
    DELETE /patients/{patient_id}/reminders/{reminder_id}   delete one of this doctor's own reminders
"""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from google.cloud import firestore

from app.access.doctor_access import get_repository, linked_patient_uid
from app.auth.deps import require_doctor
from app.auth.models import CurrentUser
from app.core.firebase import get_db
from app.repositories.doctor_repository import DoctorRepository
from app.repositories.reminder_repository import ReminderRepository
from app.schemas.clinical import SAFE_ID
from app.schemas.reminders import CATEGORY_OF_TYPE, REP_OF_REPEAT, REPEAT_OF_REP, TYPE_OF_CATEGORY, ReminderIn

router = APIRouter(tags=["doctor"])

# Most reminders read per patient when listing (a doctor sets a handful per patient)
PER_PATIENT_LIMIT = 100


def get_reminder_repository(db=Depends(get_db)) -> ReminderRepository:
    return ReminderRepository(db)


def _seconds(value: Any) -> int | None:
    if isinstance(value, datetime):
        return int(value.timestamp())
    return None


def reminder_out(doc: dict[str, Any], pid: int, now: float) -> dict[str, Any] | None:
    """The dashboard's shape ``{id, pid, type, title, at, rep, src, st, notes?}``; None if unusable."""
    at = _seconds(doc.get("dueAt"))
    title = doc.get("title")
    if at is None or not isinstance(title, str) or not title.strip():
        return None
    st = "done" if doc.get("completed") is True else "missed" if at < now else "up"
    out = {
        "id": doc["id"], "pid": pid, "type": TYPE_OF_CATEGORY.get(doc.get("category"), "custom"), "title": title, "at": at,
        "rep": REP_OF_REPEAT.get(doc.get("repeat"), "once"), "src": "doctor", "st": st,
    }
    notes = doc.get("description")
    if isinstance(notes, str) and notes.strip():
        out["notes"] = notes
    return out


@router.post("/patients/{patient_id}/reminders", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
def add_reminder(
    body: ReminderIn,
    patient_id: int = Path(ge=1, le=2**31 - 1),
    patient_uid: str = Depends(linked_patient_uid),
    doctor: CurrentUser = Depends(require_doctor),
    reminders: ReminderRepository = Depends(get_reminder_repository),
):
    """Store a reminder for the patient, exactly in the shape the Patient App reads, and answer with it."""
    stored = reminders.add(patient_uid, {
        "title": body.title,
        "description": body.notes,
        "category": CATEGORY_OF_TYPE[body.type],
        "dueAt": datetime.fromtimestamp(body.at, tz=timezone.utc),
        "repeat": REPEAT_OF_REP[body.rep],
        "enabled": True,
        "completed": False,
        "source": "doctor",
        "assignedBy": doctor.name or doctor.email,
        "assignedByUid": doctor.uid,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    })
    out = reminder_out(stored, patient_id, datetime.now(timezone.utc).timestamp())
    if out is None:  # cannot happen with a validated body; never answer with a half record
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="The reminder could not be stored")
    return out


@router.get("/reminders", response_model=list[dict[str, Any]])
def list_reminders(
    doctor: CurrentUser = Depends(require_doctor),
    links: DoctorRepository = Depends(get_repository),
    reminders: ReminderRepository = Depends(get_reminder_repository),
):
    """The reminders this doctor set, for the patients linked to them now, soonest first."""
    now = datetime.now(timezone.utc).timestamp()
    result = []
    for link in links.linked_patients(doctor.uid):
        pid = link.get("seq")
        if not isinstance(pid, int):
            continue
        for doc in reminders.by_doctor(link["id"], doctor.uid, limit=PER_PATIENT_LIMIT):
            if doc.get("source") != "doctor":
                continue
            out = reminder_out(doc, pid, now)
            if out is not None:
                result.append(out)
    return sorted(result, key=lambda r: r["at"])


@router.delete("/patients/{patient_id}/reminders/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder(
    reminder_id: str = Path(pattern=SAFE_ID),
    patient_uid: str = Depends(linked_patient_uid),
    doctor: CurrentUser = Depends(require_doctor),
    reminders: ReminderRepository = Depends(get_reminder_repository),
):
    """Delete one of this doctor's reminders. Anything else (the patient's own, another doctor's) is 404."""
    doc = reminders.get(patient_uid, reminder_id)
    if doc is None or doc.get("source") != "doctor" or doc.get("assignedByUid") != doctor.uid:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found")
    reminders.delete(patient_uid, reminder_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
