"""One doctor per patient, and the patient's unlink.

The DMS serves one doctor: a patient is linked to at most one doctor at a time. Linking a second doctor is refused
(``POST /link-codes/redeem`` answers 409 ``already_linked_to_another_doctor``, ``scripts/link_patient.py`` refuses);
linking the same doctor again changes nothing.

Unlinking (``POST /me/doctor/unlink`` from the Patient App, or ``scripts/link_patient.py --remove``) deletes the link
documents and marks the conversations ``unlinkedAt``. It never deletes a conversation, message, instruction or
prescription: the patient keeps them as history, and the Firestore rules already stop new patient messages (they need
the link) while the backend answers 404 to the doctor for a patient who is not linked. Both callers use
``unlink_patient`` so they leave the same state.

Works on the repositories only (no FastAPI, no Firestore client), so it is easy to test.
"""

from dataclasses import dataclass

from app.repositories.chat_repository import ChatRepository
from app.repositories.doctor_repository import DoctorRepository

# The Patient App tells this refusal apart by this code (lib/doctor_link.dart).
ALREADY_LINKED_TO_ANOTHER_DOCTOR = "already_linked_to_another_doctor"


def other_doctor(repo: DoctorRepository, patient_uid: str, doctor_uid: str) -> str | None:
    """A doctor other than ``doctor_uid`` that the patient is linked to now; None when there is none."""
    for uid in repo.doctors_of(patient_uid):
        if uid != doctor_uid:
            return uid
    return None


@dataclass(frozen=True)
class UnlinkResult:
    links_removed: int
    conversations_marked: int


def unlink_patient(
    repo: DoctorRepository, chat: ChatRepository, patient_uid: str, doctor_uid: str | None = None
) -> UnlinkResult:
    """Ends the patient's link with ``doctor_uid``, or with every doctor when it is None.

    1. Deletes each of those links that exists.
    2. Sets ``unlinkedAt`` on each of the patient's conversations (only those of ``doctor_uid`` when given) whose
       doctor is no longer linked and that has no ``unlinkedAt`` yet.

    Idempotent: called again, or with no link, it changes nothing; after a half-finished call it finishes the job.
    """
    linked = repo.doctors_of(patient_uid)
    removed = [uid for uid in linked if doctor_uid is None or uid == doctor_uid]
    for uid in removed:
        repo.unlink(uid, patient_uid)
    still_linked = set(linked) - set(removed)

    marked = 0
    for conversation in chat.conversations_of(patient_uid):
        uid = conversation.get("doctorUid")
        if not isinstance(uid, str) or not uid or uid in still_linked:
            continue
        if doctor_uid is not None and uid != doctor_uid:
            continue
        if chat.mark_unlinked(uid, patient_uid):
            marked += 1
    return UnlinkResult(links_removed=len(removed), conversations_marked=marked)
