"""Who receives and who may open a health report. The doctor-patient link is the only authorization.

A link is ``doctors/{doctorUid}/patients/{patientUid}`` = {patientUid, patientEmail, linkedAt, seq}, written only by
the backend when the patient redeems the doctor's link code (or by ``scripts/link_patient``). Every link gets a new
``seq`` (the patient's number for that doctor, never reused), also when the same doctor is linked again after an
unlink. Ending the link deletes the document.

* Delivery: when a report is generated, it is delivered to every doctor linked to the patient at that moment. The
  delivery keeps the link's ``seq`` (``linkSeq``). Linking needs no further approval: redeeming the link code is the
  patient's decision (the Patient App says so at that step).
* A doctor may open a report only while ALL of these hold, checked on every request against the data as it is now:
  1. the doctor is linked to the patient now,
  2. the report was delivered to this doctor,
  3. under the link that exists now (``delivery.linkSeq == link.seq``).
  So unlinking hides every report at once, linking again later never brings back earlier reports, a doctor linked
  after a report was made never receives it, and each doctor's access is independent of the others'.
* The patient: always their own ``ready`` reports, whatever happens to links. Nothing is ever deleted.
* Anyone else (caregivers, other patients, other doctors): nothing.
"""

from datetime import datetime
from typing import Any

from google.cloud.firestore_v1.base_query import FieldFilter

from app.repositories.report_repository import ReportRepository


def current_link(db, doctor_uid: str, patient_uid: str) -> dict[str, Any] | None:
    """The link of this doctor and patient now, or None (never linked, or unlinked)."""
    snap = db.collection("doctors").document(doctor_uid).collection("patients").document(patient_uid).get()
    if not snap.exists:
        return None
    link = snap.to_dict() or {}
    if not isinstance(link.get("seq"), int):  # a link from before numbers existed: give it its number first
        from app.repositories.doctor_repository import DoctorRepository

        for known in DoctorRepository(db).linked_patients(doctor_uid):
            if known["id"] == patient_uid:
                return {k: v for k, v in known.items() if k != "id"}
        return None
    return link


def linked_doctors(db, patient_uid: str) -> list[tuple[str, dict[str, Any]]]:
    """(doctorUid, link) of every doctor linked to the patient now. Found through the patient's conversations (one is
    made with every link; a single-field query, no extra index), then checked against the link itself."""
    query = db.collection("conversations").where(filter=FieldFilter("patientUid", "==", patient_uid))
    doctors = sorted({(s.to_dict() or {}).get("doctorUid") for s in query.stream()} - {None, ""})
    out = []
    for doctor_uid in doctors:
        if isinstance(doctor_uid, str):
            link = current_link(db, doctor_uid, patient_uid)
            if link is not None:
                out.append((doctor_uid, link))
    return out


def may_receive(link: dict[str, Any], generated_at: datetime) -> bool:
    """A doctor receives a report only when linked before (or when) it was generated."""
    linked_at = link.get("linkedAt")
    return not isinstance(linked_at, datetime) or linked_at <= generated_at


def patient_may_read(report: dict[str, Any] | None, patient_uid: str) -> bool:
    return bool(report) and report.get("patientUid") == patient_uid and report.get("status") == "ready"


def _valid(delivery: dict[str, Any] | None, link: dict[str, Any] | None) -> bool:
    seq = (link or {}).get("seq")
    return delivery is not None and link is not None and seq is not None and delivery.get("linkSeq") == seq


def doctor_delivery(
    repo: ReportRepository, db, report: dict[str, Any] | None, doctor_uid: str, patient_uid: str
) -> dict[str, Any] | None:
    """The delivery that lets this doctor open this report now, or None."""
    if not report or report.get("patientUid") != patient_uid or report.get("status") != "ready":
        return None
    link = current_link(db, doctor_uid, patient_uid)
    delivery = repo.delivery(report["id"], doctor_uid)
    return delivery if _valid(delivery, link) else None


def doctor_reports(
    repo: ReportRepository, db, doctor_uid: str, patient_uid: str
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(report, delivery) of every report this doctor may open now for the patient, newest first."""
    link = current_link(db, doctor_uid, patient_uid)
    if link is None:
        return []
    out = []
    for report in repo.of_patient(patient_uid):
        if report.get("status") != "ready":
            continue
        delivery = repo.delivery(report["id"], doctor_uid)
        if _valid(delivery, link):
            out.append((report, delivery))
    return out
