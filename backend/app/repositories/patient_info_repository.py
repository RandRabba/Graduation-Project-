"""Firestore access for GMP patient information. SERVER-WRITTEN ONLY.

* ``patients/{uid}/gmpPatientInfo/{section}``     the CURRENT record of a section (``allergies``,
  ``dietary_restrictions``, ``sex``), with its provenance (who supplied it, role, when, review status).
* ``patients/{uid}/gmpPatientInfoHistory/{id}``   every version ever written (append-only audit trail).
* ``patients/{uid}/gmpMeasurements/{id}``         height / weight measurements (one document each, never edited).
* ``patients/{uid}/gmpNutritionTargets/{id}``     clinician-entered nutrition target sets and their lifecycle.

None of these paths has a rule in firebase/firestore.rules, so Firestore DENIES every client (patient app, caregiver,
dashboard) read and write: only this server (admin credentials) reaches them, which is what makes the recorded
provenance trustworthy (firebase/tests/gmp_patient_info.rules.test.js).
"""
from __future__ import annotations

from typing import Any

from google.cloud import firestore

SECTIONS = ("allergies", "dietary_restrictions", "sex")
MAX_MEASUREMENTS = 200
MAX_TARGET_SETS = 100


def run_transaction(db, work):
    """``work(transaction)`` in a Firestore transaction (a separate function so tests can use the in-memory fake)."""
    return firestore.transactional(work)(db.transaction())


class PatientInfoRepository:
    def __init__(self, db) -> None:
        self._db = db

    def _patient(self, uid: str):
        return self._db.collection("patients").document(uid)

    # -------------------------------------------------------------------------------------------- sections
    def section(self, uid: str, name: str) -> dict[str, Any] | None:
        snap = self._patient(uid).collection("gmpPatientInfo").document(name).get()
        return snap.to_dict() if snap.exists else None

    def sections(self, uid: str) -> dict[str, dict[str, Any] | None]:
        return {name: self.section(uid, name) for name in SECTIONS}

    def put_section(self, uid: str, name: str, record: dict[str, Any]) -> dict[str, Any]:
        """Replace the current record and append the same record to the history (one batch)."""
        batch = self._db.batch()
        batch.set(self._patient(uid).collection("gmpPatientInfo").document(name), record)
        batch.set(self._patient(uid).collection("gmpPatientInfoHistory").document(), {**record, "section": name})
        batch.commit()
        return record

    def history(self, uid: str) -> list[dict[str, Any]]:
        return [s.to_dict() or {} for s in self._patient(uid).collection("gmpPatientInfoHistory").stream()]

    # ---------------------------------------------------------------------------------------- measurements
    def measurements(self, uid: str) -> list[dict[str, Any]]:
        col = self._patient(uid).collection("gmpMeasurements")
        query = col.order_by("recorded_at", direction=firestore.Query.DESCENDING).limit(MAX_MEASUREMENTS)
        return [{"id": s.id, **(s.to_dict() or {})} for s in query.stream()]

    def add_measurement(self, uid: str, record: dict[str, Any]) -> dict[str, Any]:
        ref = self._patient(uid).collection("gmpMeasurements").document()
        ref.set(record)
        return {"id": ref.id, **record}

    # ----------------------------------------------------------------------------------- nutrition targets
    def _targets(self, uid: str):
        return self._patient(uid).collection("gmpNutritionTargets")

    def target_sets(self, uid: str) -> list[dict[str, Any]]:
        query = self._targets(uid).order_by("created_at", direction=firestore.Query.DESCENDING).limit(MAX_TARGET_SETS)
        return [{"id": s.id, **(s.to_dict() or {})} for s in query.stream()]

    def target_set(self, uid: str, target_id: str) -> dict[str, Any] | None:
        snap = self._targets(uid).document(target_id).get()
        return {"id": snap.id, **(snap.to_dict() or {})} if snap.exists else None

    def create_target_set(self, uid: str, record: dict[str, Any]) -> dict[str, Any]:
        ref = self._targets(uid).document()
        ref.set(record)
        return {"id": ref.id, **record}

    def transition_target_set(self, uid: str, target_id: str, change):
        """Read the target set (and the patient's other sets) in ONE transaction and apply
        ``change(current, others) -> {doc_id: update}``; returns the updated target set, or None if it is missing.
        ``change`` raises to refuse the transition (nothing is written)."""
        ref = self._targets(uid).document(target_id)

        def work(transaction):
            snap = ref.get(transaction=transaction)
            if not snap.exists:
                return None
            current = {"id": snap.id, **(snap.to_dict() or {})}
            others = [{"id": s.id, **(s.to_dict() or {})} for s in self._targets(uid).stream(transaction=transaction)
                      if s.id != target_id]
            updates = change(current, others)
            for doc_id, update in updates.items():
                transaction.update(self._targets(uid).document(doc_id), update)
            return {**current, **updates.get(target_id, {})}
        return run_transaction(self._db, work)
