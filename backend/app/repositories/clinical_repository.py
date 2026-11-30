"""Firestore access for consultations and prescriptions.

* ``doctors/{doctorUid}/patients/{patientUid}/consultations/{id}``   the doctor's own record of a consultation,
  as the dashboard sends it, plus ``createdAt`` (server time). Under the admin-only ``doctors`` tree: neither the
  patient nor any app can read it.
* ``conversations/{doctorUid}_{patientUid}/prescriptions/{versionId}``   the prescription versions the Patient App
  shows (the dashboard works them out from the consultations and sends them here): ``doctorUid``,
  ``prescriptionId``, ``versionId``, ``consultationId``, ``drugName``, ``dose``, ``unit``, ``route``, ``frequency``,
  ``times`` ("HH:MM" texts), ``startDate`` and ``endDate`` ("YYYY-MM-DD" texts or null), ``status``, ``updatedAt``.
  Written here only; the patient can read them (``firebase/firestore.rules``).
"""

from typing import Any

from google.cloud import firestore

from app.repositories.chat_repository import conversation_id


class ClinicalRepository:
    def __init__(self, db) -> None:
        self._db = db

    def _consultations(self, doctor_uid: str, patient_uid: str):
        link = self._db.collection("doctors").document(doctor_uid).collection("patients").document(patient_uid)
        return link.collection("consultations")

    def consultations(self, doctor_uid: str, patient_uid: str, *, limit: int) -> list[dict[str, Any]]:
        """The newest ``limit`` consultations (by the time they took place), oldest first; ``id`` is the document id."""
        query = (
            self._consultations(doctor_uid, patient_uid)
            .order_by("at", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        return [{"id": s.id, **(s.to_dict() or {})} for s in reversed(list(query.stream()))]

    def prescriptions(self, doctor_uid: str, patient_uid: str) -> list[dict[str, Any]]:
        """Every prescription version this doctor sent for the patient (see ``sync_prescriptions``)."""
        collection = (
            self._db.collection("conversations").document(conversation_id(doctor_uid, patient_uid)).collection("prescriptions")
        )
        return [s.to_dict() or {} for s in collection.stream()]

    def add_consultation(self, doctor_uid: str, patient_uid: str, record: dict[str, Any]) -> dict[str, Any]:
        """Store a consultation and return it as stored (with its new ``id``)."""
        ref = self._consultations(doctor_uid, patient_uid).document()
        ref.set({**record, "createdAt": firestore.SERVER_TIMESTAMP})
        return {"id": ref.id, **record}

    def sync_prescriptions(self, doctor_uid: str, patient_uid: str, items: list[dict[str, Any]]) -> int:
        """Write (or rewrite) these prescription versions in one batch; the same version twice is one document."""
        collection = (
            self._db.collection("conversations").document(conversation_id(doctor_uid, patient_uid)).collection("prescriptions")
        )
        batch = self._db.batch()
        for item in items:
            batch.set(
                collection.document(item["versionId"]),
                {**item, "doctorUid": doctor_uid, "updatedAt": firestore.SERVER_TIMESTAMP},
            )
        batch.commit()
        return len(items)
