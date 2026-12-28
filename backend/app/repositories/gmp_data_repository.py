"""Read-only Firestore access for the GMP patient-data bundle (reuses the existing repositories; writes nothing).

Linked doctors are found through the existing link documents ``doctors/{doctorUid}/patients/{patientUid}``
(a collection-group query on "patients" filtered by ``patientUid``; it needs the matching single-field index in
Firestore - see firebase/README.md). This class is exercised in tests through a fake with the same methods; the
real Firestore queries are NOT covered by the automated tests.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from google.cloud.firestore import FieldFilter

from app.repositories.clinical_repository import ClinicalRepository
from app.repositories.doctor_repository import DoctorRepository
from app.repositories.meal_analysis_repository import MealAnalysisRepository
from app.repositories.patient_info_repository import PatientInfoRepository

MAX_READINGS = 2000
MAX_MEALS = 500
MAX_CONSULTATIONS = 50


class GmpDataRepository:
    def __init__(self, db) -> None:
        self._db = db
        self._doctors = DoctorRepository(db)
        self._clinical = ClinicalRepository(db)
        self._meals = MealAnalysisRepository(db)
        self._info = PatientInfoRepository(db)

    def profile(self, patient_uid: str) -> dict[str, Any] | None:
        return self._doctors.user_profile(patient_uid)

    def linked_doctors(self, patient_uid: str) -> list[str]:
        query = self._db.collection_group("patients").where(filter=FieldFilter("patientUid", "==", patient_uid))
        out = set()
        for snap in query.stream():
            parent = snap.reference.parent.parent          # doctors/{doctorUid}
            if parent is not None and parent.parent.id == "doctors":
                out.add(parent.id)
        return sorted(out)

    def doctor_linked(self, doctor_uid: str, patient_uid: str) -> bool:
        snap = self._db.collection("doctors").document(doctor_uid).collection("patients").document(patient_uid).get()
        return bool(snap.exists)

    def consultations(self, doctor_uid: str, patient_uid: str) -> list[dict[str, Any]]:
        return self._clinical.consultations(doctor_uid, patient_uid, limit=MAX_CONSULTATIONS)

    def prescriptions(self, doctor_uid: str, patient_uid: str) -> list[dict[str, Any]]:
        return self._clinical.prescriptions(doctor_uid, patient_uid)

    def readings(self, patient_uid: str, *, since: datetime) -> list[dict[str, Any]]:
        return self._doctors.readings(patient_uid, limit=MAX_READINGS, since=since)

    def confirmed_meals(self, patient_uid: str, *, since: datetime) -> list[dict[str, Any]]:
        return self._meals.confirmed_meals(patient_uid, limit=MAX_MEALS, since=since)

    def patient_info(self, patient_uid: str) -> dict[str, Any]:
        """Allergies / restrictions / sex records, measurements and nutrition target sets (services/patient_info.py
        decides what GMP receives)."""
        return {"sections": self._info.sections(patient_uid), "measurements": self._info.measurements(patient_uid),
                "target_sets": self._info.target_sets(patient_uid)}
