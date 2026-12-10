"""Reminders in ``patients/{patientUid}/reminders``, the collection the Patient App reads and schedules.

The patient creates their own reminders there from the app (``source: 'patient'``); the backend adds the
doctor's (``source: 'doctor'``) with the Admin SDK. ``assignedBy`` is the doctor's display name (the app
shows it); ``assignedByUid`` says which doctor it was, so a doctor only lists and deletes their own.
"""

from typing import Any

from google.cloud.firestore import FieldFilter


class ReminderRepository:
    def __init__(self, db) -> None:
        self._db = db

    def _reminders(self, patient_uid: str):
        return self._db.collection("patients").document(patient_uid).collection("reminders")

    def add(self, patient_uid: str, data: dict[str, Any]) -> dict[str, Any]:
        """Store one reminder and return it with its id (and the server's times)."""
        ref = self._reminders(patient_uid).document()
        ref.set(data)
        return {"id": ref.id, **(ref.get().to_dict() or {})}

    def by_doctor(self, patient_uid: str, doctor_uid: str, *, limit: int) -> list[dict[str, Any]]:
        """The reminders this doctor set for this patient (at most ``limit``; one equality filter, no index needed)."""
        query = self._reminders(patient_uid).where(filter=FieldFilter("assignedByUid", "==", doctor_uid)).limit(limit)
        return [{"id": s.id, **(s.to_dict() or {})} for s in query.stream()]

    def get(self, patient_uid: str, reminder_id: str) -> dict[str, Any] | None:
        snapshot = self._reminders(patient_uid).document(reminder_id).get()
        return {"id": snapshot.id, **(snapshot.to_dict() or {})} if snapshot.exists else None

    def delete(self, patient_uid: str, reminder_id: str) -> None:
        self._reminders(patient_uid).document(reminder_id).delete()
