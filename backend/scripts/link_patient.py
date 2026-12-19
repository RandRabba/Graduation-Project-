"""Link a patient to a doctor (or remove the link).

Until the link-code flow exists, this is how a doctor gets patients. It writes
doctors/{doctorUid}/patients/{patientUid}, which only the backend can read, and
gives the patient a number for this doctor (the id the dashboard uses).

Run from the backend folder, with the virtual environment active:

    python -m scripts.link_patient roa@example.com patient1@example.com
    python -m scripts.link_patient roa@example.com patient1@example.com --remove

One doctor per patient: linking a patient who is linked to another doctor is refused (remove that link first).
``--remove`` leaves the same state as the Patient App's "Unlink Doctor" (app/services/patient_links.py): the link is
deleted and the conversation is marked ``unlinkedAt``, never deleted.
"""

import argparse
import sys

from firebase_admin import auth

from app.auth.models import ROLE_DOCTOR, ROLE_PATIENT
from app.core.firebase import get_firestore_client
from app.repositories.chat_repository import ChatRepository
from app.repositories.doctor_repository import DoctorRepository
from app.services import patient_links


def _account(db, email: str, role: str):
    """The uid of the account with this email and role, or None (it explains why)."""
    try:
        user = auth.get_user_by_email(email)
    except auth.UserNotFoundError:
        print(f"No Firebase account for {email}.")
        return None
    snapshot = db.collection("users").document(user.uid).get()
    found = (snapshot.to_dict() or {}).get("role") if snapshot.exists else None
    if found != role:
        print(f"{email} is {'a ' + found if found else 'not set up in the DMS'}, not a {role}.")
        return None
    return user.uid


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("doctor_email")
    parser.add_argument("patient_email")
    parser.add_argument("--remove", action="store_true", help="end the link instead of creating it")
    args = parser.parse_args(argv)

    doctor_email = args.doctor_email.strip().lower()
    patient_email = args.patient_email.strip().lower()
    db = get_firestore_client()

    doctor_uid = _account(db, doctor_email, ROLE_DOCTOR)
    patient_uid = _account(db, patient_email, ROLE_PATIENT)
    if doctor_uid is None or patient_uid is None:
        return 1

    repo = DoctorRepository(db)
    chat = ChatRepository(db)
    if args.remove:
        patient_links.unlink_patient(repo, chat, patient_uid, doctor_uid)
        print(f"{patient_email} is no longer linked to {doctor_email}.")
    else:
        other = patient_links.other_doctor(repo, patient_uid, doctor_uid)
        if other is not None:
            other_email = (repo.user_profile(other) or {}).get("email") or other
            print(
                f"{patient_email} is already linked to another doctor ({other_email}). "
                f"A patient has one doctor: remove that link first with --remove."
            )
            return 1
        seq, created = repo.link(doctor_uid, patient_uid, patient_email)
        doctor = repo.user_profile(doctor_uid) or {}
        chat.ensure_conversation(
            doctor_uid, patient_uid, str(doctor.get("fullName") or doctor.get("email") or "")
        )
        what = "is now linked to" if created else "was already linked to"
        print(f"{patient_email} {what} {doctor_email} as patient number {seq}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
