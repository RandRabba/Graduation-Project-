"""Firestore access for meal analyses (Meal Analysis, Phase 3).

``patients/{patientUid}/mealAnalyses/{id}``   one meal analysis of the patient. Written ONLY by this server (Admin
SDK). ``firebase/firestore.rules`` has no rule for it, and the rules deny everything not matched, so the apps and
caregivers cannot read or write it; patients and doctors go through the API, which checks ownership.

The document id is the patient app's ``clientRequestId`` for the upload, so a retried upload finds the same document
instead of creating a second one.

Fields (all written here; there is NO field for the photo or anything derived from it):

* ``status``              ``processing`` (analysis running), ``pending_review``, ``confirmed``, ``discarded``
* ``patientUid``          owner
* ``createdAt``, ``updatedAt``   server times
* ``aiResult``            the analysis as produced (app/services/meal_analysis/schemas.MealAnalysisResult, JSON); never
                          changed after it is stored
* ``confirmation``        the patient's confirmation (app/schemas/meal_analysis.ConfirmationOut, JSON) or null
                          with its time zone snapshot (``time_zone``, ``time_zone_source``); confirmations
                          stored before snapshots have neither and read as ``zone_unknown`` (not rewritten)
* ``confirmedEatenAt``    timestamp, present ONLY while the analysis is confirmed. Doctor statistics read confirmed
                          meals by ordering on this field, so pending and discarded analyses (which do not have it)
                          can never appear there.
* ``discardedAt``         timestamp or null
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from google.api_core.exceptions import AlreadyExists
from google.cloud import firestore
from google.cloud.firestore import FieldFilter

COLLECTION = "mealAnalyses"
PROCESSING = "processing"


class MealAnalysisRepository:
    def __init__(self, db) -> None:
        self._db = db

    def _collection(self, patient_uid: str):
        return self._db.collection("patients").document(patient_uid).collection(COLLECTION)

    def _ref(self, patient_uid: str, record_id: str):
        return self._collection(patient_uid).document(record_id)

    def get(self, patient_uid: str, record_id: str) -> dict[str, Any] | None:
        snapshot = self._ref(patient_uid, record_id).get()
        return {"id": snapshot.id, **snapshot.to_dict()} if snapshot.exists else None

    def reserve(self, patient_uid: str, record_id: str, now: datetime) -> bool:
        """Create the ``processing`` placeholder. False if a document with this id already exists."""
        try:
            self._ref(patient_uid, record_id).create(
                {"status": PROCESSING, "patientUid": patient_uid, "createdAt": now, "updatedAt": now})
        except AlreadyExists:
            return False
        return True

    def take_over_stale(self, patient_uid: str, record_id: str, now: datetime) -> None:
        """Restart an abandoned ``processing`` placeholder (e.g. the server stopped during an analysis)."""
        self._ref(patient_uid, record_id).set(
            {"status": PROCESSING, "patientUid": patient_uid, "createdAt": now, "updatedAt": now})

    def release(self, patient_uid: str, record_id: str) -> None:
        """Remove a ``processing`` placeholder after a failed analysis, so the upload can be retried."""
        ref = self._ref(patient_uid, record_id)
        snapshot = ref.get()
        if snapshot.exists and (snapshot.to_dict() or {}).get("status") == PROCESSING:
            ref.delete()

    def save(self, patient_uid: str, record_id: str, data: dict[str, Any]) -> None:
        """Write the whole document (it never contains photo data)."""
        self._ref(patient_uid, record_id).set(data)

    def list_for_patient(self, patient_uid: str, *, limit: int) -> list[dict[str, Any]]:
        """The newest ``limit`` analyses (by creation), newest first, including all statuses."""
        query = self._collection(patient_uid).order_by("createdAt", direction=firestore.Query.DESCENDING).limit(limit)
        return [{"id": s.id, **(s.to_dict() or {})} for s in query.stream()]

    def confirmed_meals(self, patient_uid: str, *, limit: int, since: datetime | None = None) -> list[dict[str, Any]]:
        """Confirmed analyses only (ordered on ``confirmedEatenAt``, which only confirmed ones have), newest first."""
        return [d for d in self.eaten_at_documents(patient_uid, limit=limit, since=since)
                if d.get("status") == "confirmed"]       # defence in depth

    def eaten_at_documents(self, patient_uid: str, *, limit: int,
                           since: datetime | None = None) -> list[dict[str, Any]]:
        """Every document that has ``confirmedEatenAt`` (normally exactly the confirmed ones), newest first, NOT
        filtered: the meal history reports anything unexpected instead of dropping it. Read only."""
        query = self._collection(patient_uid)
        if since is not None:
            query = query.where(filter=FieldFilter("confirmedEatenAt", ">=", since))
        query = query.order_by("confirmedEatenAt", direction=firestore.Query.DESCENDING).limit(limit)
        return [{"id": s.id, **(s.to_dict() or {})} for s in query.stream()]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
