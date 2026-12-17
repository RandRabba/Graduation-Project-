"""Automatic enrollment: every patient's reporting anchor day.

Rule (``earliest_stored_health_record``): the anchor is the local day (clinic time zone) of the patient's earliest
stored health record: a glucose reading, a weight, or a dose marked as taken. There is no activation step: the
first time the reporting job sees a patient with stored data, it records the anchor in
``reportEnrollment/{patientUid}``.

The anchor is written once (``create``: a second writer gets AlreadyExists and reads the stored one) and is never
recomputed. Linking or unlinking a doctor, granting or revoking sharing, restarting the backend, or adding records
dated earlier never moves it. The collection is written and read by the backend only (no Firestore rule opens it).
"""

from datetime import date, datetime, timezone, tzinfo
from typing import Any

from google.api_core.exceptions import AlreadyExists
from google.cloud import firestore

ENROLLMENT = "reportEnrollment"
RULE = "earliest_stored_health_record"


def _first(query) -> dict[str, Any] | None:
    for snap in query.limit(1).stream():
        return snap.to_dict() or {}
    return None


def earliest_record_day(db, patient_uid: str, zone: tzinfo, *, today: date | None = None) -> date | None:
    """The local day of the patient's earliest stored health record, or None when there is none.

    A record dated in the future (a wrong phone clock) never makes the anchor later than ``today``.
    """
    patient = db.collection("patients").document(patient_uid)
    days = []
    for name in ("readings", "weights"):
        row = _first(patient.collection(name).order_by("at"))
        at = (row or {}).get("at")
        if isinstance(at, datetime):
            days.append((at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(zone).date())
    dose = _first(patient.collection("doses").order_by("day"))
    try:
        if dose and isinstance(dose.get("day"), str):
            days.append(date.fromisoformat(dose["day"]))
    except ValueError:
        pass
    if not days:
        return None
    first = min(days)
    return min(first, today) if today else first


def anchor_for(db, patient_uid: str, zone: tzinfo, *, now: datetime) -> date | None:
    """The patient's anchor day: the stored one, or (first time) the earliest record's day, stored now.

    None while the patient has no stored health data: such a patient is not enrolled yet.
    """
    ref = db.collection(ENROLLMENT).document(patient_uid)
    stored = ref.get()
    if stored.exists:
        return date.fromisoformat((stored.to_dict() or {})["anchorDay"])
    day = earliest_record_day(db, patient_uid, zone, today=now.astimezone(zone).date())
    if day is None:
        return None
    try:
        ref.create(
            {
                "anchorDay": day.isoformat(),
                "rule": RULE,
                "timezone": getattr(zone, "key", str(zone)),
                "enrolledAt": firestore.SERVER_TIMESTAMP,
            }
        )
    except AlreadyExists:  # another run enrolled the patient meanwhile: theirs stands
        return date.fromisoformat((ref.get().to_dict() or {})["anchorDay"])
    return day
