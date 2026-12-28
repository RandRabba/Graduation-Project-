"""Firestore access for stored glucose forecasts (Phase 5.5). SYNTHETIC TEST ACCOUNTS ONLY.

``patients/{patientUid}/glucoseForecasts/{recordId}``   one stored A1 forecast of the patient. Written ONLY by this
server (Admin SDK). ``firebase/firestore.rules`` has no rule for it and denies everything not matched (decision R0),
so no app (patient, caregiver, doctor) can read or write it directly; a future API route serves the history.

Records are only ever CREATED (``create()``): never updated, overwritten or deleted here. The record id is
deterministic (app/services/glucose_forecast/records.py), so an identical request, or two at the same moment, find
the one record that exists instead of writing another. A single ``create()`` is atomic: a failed write leaves no
partial record. Field list: records.py.
"""
from __future__ import annotations

from typing import Any

from google.api_core.exceptions import AlreadyExists
from google.cloud import firestore

from app.services.glucose_forecast.records import COLLECTION, RECORD_ID_RE, SERVER_TIMESTAMP_FIELD


class StoredForecastMissing(RuntimeError):
    """The record exists according to Firestore's create(), but could not be read back."""


class GlucoseForecastRepository:
    def __init__(self, db) -> None:
        self._db = db

    def _ref(self, patient_uid: str, record_id: str):
        if not RECORD_ID_RE.fullmatch(record_id):
            raise ValueError("not a forecast record id")
        return self._db.collection("patients").document(patient_uid).collection(COLLECTION).document(record_id)

    def create_or_get(self, patient_uid: str, record_id: str, record: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        """Store ``record`` unless a record with this id exists. Returns (created, the record as stored).

        created=True: ``record`` was written (plus the server ``createdAt``). created=False: an earlier (or a
        concurrent) identical request stored it first; the existing document is returned UNCHANGED."""
        ref = self._ref(patient_uid, record_id)
        try:
            ref.create({**record, SERVER_TIMESTAMP_FIELD: firestore.SERVER_TIMESTAMP})
        except AlreadyExists:
            snapshot = ref.get()
            if not snapshot.exists:
                raise StoredForecastMissing("record reported as existing but not found") from None
            return False, snapshot.to_dict()
        return True, dict(record)
