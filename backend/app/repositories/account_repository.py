"""Firestore side of changing a patient's email.

* ``links/{email}``: a caregiver invitation or link. Its id is the caregiver's email, and the
  rules (``isLinkedCaregiver``) give whoever signs in with that email the caregiver's access,
  so a patient must never take such an email.
* ``caregiverNotifications``: read by whoever signs in with ``caregiverEmail`` (rules), so an
  email that still has notifications is refused too, even after its link was removed.
* ``users/{uid}.email``: the profile copy of the sign-in email.
* ``users/{uid}.timeZone``: the patient's IANA time zone (see ``app/services/patient_time_zone.py``).
* ``doctors/{doctorUid}/patients/{uid}.patientEmail``: written when the patient was linked.
"""

from google.cloud import firestore
from google.cloud.firestore import FieldFilter

from app.auth.models import ROLE_DOCTOR
from app.services.patient_time_zone import PROFILE_FIELD, PROFILE_UPDATED_FIELD


class AccountRepository:
    def __init__(self, db) -> None:
        self._db = db

    def caregiver_email(self, email: str) -> bool:
        """Whether [email] is a caregiver's: invited, linked, or with notifications."""
        if self._db.collection("links").document(email).get().exists:
            return True
        query = (
            self._db.collection("caregiverNotifications")
            .where(filter=FieldFilter("caregiverEmail", "==", email))
            .limit(1)
        )
        return any(True for _ in query.stream())

    def set_profile_email(self, uid: str, email: str) -> None:
        self._db.collection("users").document(uid).update({"email": email})

    def profile(self, uid: str) -> dict | None:
        """``users/{uid}`` as a dict, or None when there is no such document."""
        snapshot = self._db.collection("users").document(uid).get()
        return snapshot.to_dict() if snapshot.exists else None

    def set_time_zone(self, uid: str, name: str) -> None:
        """Stores an already checked IANA name in ``users/{uid}.timeZone``; the other fields are kept."""
        self._db.collection("users").document(uid).update(
            {PROFILE_FIELD: name, PROFILE_UPDATED_FIELD: firestore.SERVER_TIMESTAMP}
        )

    def set_doctor_link_emails(self, uid: str, email: str) -> int:
        """Updates ``patientEmail`` in the link document of every doctor following the patient.

        Looks the doctors up in ``users`` (role ``doctor``) rather than with a collection-group
        query, which would need a new index. Returns how many links were updated.
        """
        doctors = self._db.collection("users").where(filter=FieldFilter("role", "==", ROLE_DOCTOR))
        updated = 0
        for doctor in doctors.stream():
            ref = self._db.collection("doctors").document(doctor.id).collection("patients").document(uid)
            if ref.get().exists:
                ref.update({"patientEmail": email})
                updated += 1
        return updated
