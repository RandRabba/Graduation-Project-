"""Turns stored documents into the shapes the doctor dashboard expects.

Kept free of FastAPI and Firestore so it can be tested on plain dictionaries.
"""

import math
from datetime import date, datetime
from typing import Any

from app.schemas.clinical import PrescriptionIn
from app.schemas.doctor import ChatEntry, DeletedAlertOut, InstructionEntry, PatientOut, ReadingOut, SosOut, WeightOut


def unix_seconds(value: Any) -> int | None:
    """A Firestore timestamp (a datetime) as Unix seconds; None if it is not one."""
    if isinstance(value, datetime):
        return int(value.timestamp())
    return None


def age_from_birth_date(text: Any, today: date | None = None) -> int | None:
    """Age in years from the patient app's ``YYYY-MM-DD`` text; None if unknown."""
    if not isinstance(text, str) or not text:
        return None
    try:
        born = date.fromisoformat(text)
    except ValueError:
        return None
    today = today or date.today()
    years = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    return years if 0 <= years < 130 else None


# The patient app stores these codes (patient_interface/lib/auth_screen.dart);
# the dashboard knows "Type 1" and "Type 2" (its ``ptype.*`` texts).
_REPORTED_TYPES = {
    "type1": "Type 1",
    "type2": "Type 2",
    "gestational": "Gestational",
    "prediabetes": "Prediabetes",
    "other": "Other",
}


def reported_type(value: Any) -> str | None:
    """The diabetes type the patient chose at sign-up, as the dashboard names it."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    return _REPORTED_TYPES.get(text.lower(), text)


def patient_out(profile: dict[str, Any] | None, link: dict[str, Any]) -> PatientOut:
    profile = profile or {}
    return PatientOut(
        name=str(profile.get("fullName") or profile.get("email") or "Patient"),
        age=age_from_birth_date(profile.get("dateOfBirth")),
        sex=None,  # the patient app does not collect it yet
        reportedType=reported_type(profile.get("diabetesType")),
        linkedAt=unix_seconds(link.get("linkedAt")),
    )


def reading_type(timing: Any) -> str:
    """The patient app's ``timing`` -> the dashboard's reading type.

    Same rule as the caregiver app: without a timing it is a random reading.
    """
    if timing == "fasting":
        return "FBS"
    if timing == "after_meal":
        return "PPBS"
    return "RBS"


def reading_source(source: Any) -> str:
    """Manual entries stay manual and the sensor simulator keeps its own source (it is test data: it is never
    counted as CGM); every other sensor source counts as CGM."""
    if source in (None, "", "manual"):
        return "manual"
    return "simulator" if source == "simulator" else "cgm"


def reading_out(doc: dict[str, Any]) -> ReadingOut | None:
    """One stored reading, or None when it is missing its value or time."""
    value = doc.get("value")
    at = unix_seconds(doc.get("at"))
    if isinstance(value, bool) or not isinstance(value, (int, float)) or at is None:
        return None
    return ReadingOut(
        id=str(doc["id"]),
        v=float(value),
        at=at,
        src=reading_source(doc.get("source")),
        type=reading_type(doc.get("timing")),
    )


# The limits the Patient App and firestore.rules apply to a weight
WEIGHT_KG = (2.0, 300.0)
HEIGHT_CM = (50.0, 250.0)


def _number_in(value: Any, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if low <= value <= high else None


def bmi(kg: float | None, height_cm: float | None) -> float | None:
    """kg/m², one decimal (as the Patient App and the dashboard's record.js); None without both values."""
    if kg is None or height_cm is None:
        return None
    return math.floor(kg / (height_cm / 100) ** 2 * 10 + 0.5) / 10  # half up, like Math.round


def weight_out(doc: dict[str, Any]) -> WeightOut | None:
    """One stored weight, or None when its weight or time is missing or out of range. A bad height is left out."""
    kg = _number_in(doc.get("kg"), *WEIGHT_KG)
    at = unix_seconds(doc.get("at"))
    if kg is None or at is None:
        return None
    height = _number_in(doc.get("heightCm"), *HEIGHT_CM)
    return WeightOut(
        id=str(doc["id"]),
        kg=kg,
        heightCm=height,
        bmi=bmi(kg, height),
        at=at,
        src="mi_scale_2" if doc.get("source") == "mi_scale_2" else "manual",
    )


def sos_out(doc: dict[str, Any], notification: dict[str, Any] | None = None) -> SosOut | None:
    """One stored SOS (an ``emergency`` alert of the patient), or None when it has no time.

    ``notification`` is the caregiver's notification for it (None when there is none or it could not be
    read): the caregiver has seen the SOS when it is marked read.
    """
    at = unix_seconds(doc.get("at"))
    if at is None:
        return None
    note = doc.get("message")
    notified = doc.get("caregiverNotified") is True
    return SosOut(
        id=str(doc["id"]),
        at=at,
        note=note.strip() if isinstance(note, str) else "",
        notified=notified,
        seen=notified and (notification or {}).get("read") is True,
    )


def deleted_alert_out(doc: dict[str, Any]) -> DeletedAlertOut | None:
    """One stored critical glucose alert, or None when its glucose value or the time of its reading is missing.

    ``at`` is the reading's time (the alert itself is stored one minute later), as in the dashboard's own alerts.
    """
    value = doc.get("glucose")
    at = unix_seconds(doc.get("readingAt"))
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or at is None:
        return None
    return DeletedAlertOut(id=str(doc["id"]), v=float(value), at=at, type=doc["type"])


def chat_entry(doc: dict[str, Any]) -> ChatEntry | None:
    """One stored chat message as the dashboard's ``[who, text, at]``, or None when it is broken."""
    who, text, at = doc.get("senderRole"), doc.get("text"), unix_seconds(doc.get("createdAt"))
    if who not in ("doctor", "patient") or not isinstance(text, str) or not text.strip() or at is None:
        return None
    return who, text, at


def instruction_entry(doc: dict[str, Any]) -> InstructionEntry | None:
    """One stored instruction as the dashboard's ``[text, at]``, or None when it is broken."""
    text, at = doc.get("text"), unix_seconds(doc.get("createdAt"))
    if not isinstance(text, str) or not text.strip() or at is None:
        return None
    return text, at


def consultation_out(doc: dict[str, Any]) -> dict[str, Any] | None:
    """One stored consultation as the dashboard reads it (its own fields and ``id``), or None when it has no time."""
    at = doc.get("at")
    if isinstance(at, bool) or not isinstance(at, int):
        return None
    return {k: v for k, v in doc.items() if k not in ("createdAt", "doctorUid")}


def prescription_doc(item: PrescriptionIn, started_at: datetime | None = None) -> dict[str, Any]:
    """A prescription version as stored for the Patient App (dates as ``YYYY-MM-DD`` texts).

    ``started_at`` is the moment of the consultation that started this version, when it is known: the day of a
    version is not enough to tell that the 07:30 dose of the day of the consultation was before it.
    """
    doc = {
        "prescriptionId": item.prescription_id,
        "versionId": item.version_id,
        "consultationId": item.consultation_id,
        "drugName": item.drug_name,
        "dose": item.dose,
        "unit": item.unit,
        "route": item.route,
        "frequency": item.frequency,
        "times": list(item.times),
        "startDate": item.start_date.isoformat(),
        "endDate": item.end_date.isoformat() if item.end_date else None,
        "status": item.status,
    }
    if started_at is not None:
        doc["startAt"] = started_at
    return doc
