"""Firestore access for the doctor <-> patient chat.

Collections used (see firebase/README.md):

* ``conversations/{doctorUid}_{patientUid}``              one conversation per doctor and patient
  (``doctorUid``, ``patientUid``, ``doctorName``, ``createdAt``, and ``patientReadAt``, which the
  patient app sets when it opens the chat). Made here with the Admin SDK when a patient is linked
  (or the first time the doctor opens the chat of an older link), because the Patient App finds
  its doctor by looking for the conversation of its own uid.
* ``conversations/{id}/messages/{messageId}``              ``senderRole`` ('doctor' or 'patient'),
  ``senderUid``, ``text``, ``createdAt`` (server time).
* ``conversations/{id}/instructions/{instructionId}``      the doctor's medical instructions to the patient:
  ``doctorUid``, ``text``, ``createdAt``. Written here only; the patient can read them.

The doctor's messages are written by this server only. The patient's are written by the Patient App
straight into Firestore, under the rules in ``firebase/firestore.rules``.
"""

from typing import Any

from google.cloud import firestore

MAX_TEXT = 2000  # characters; the Firestore rules and the Patient App use the same limit


def conversation_id(doctor_uid: str, patient_uid: str) -> str:
    return f"{doctor_uid}_{patient_uid}"


class ChatRepository:
    def __init__(self, db) -> None:
        self._db = db

    def _conversation(self, doctor_uid: str, patient_uid: str):
        return self._db.collection("conversations").document(conversation_id(doctor_uid, patient_uid))

    def ensure_conversation(self, doctor_uid: str, patient_uid: str, doctor_name: str) -> None:
        """Make the conversation if it does not exist; keep the doctor's name up to date."""
        ref = self._conversation(doctor_uid, patient_uid)
        snapshot = ref.get()
        data = snapshot.to_dict() if snapshot.exists else None
        if data is None:
            ref.set(
                {
                    "doctorUid": doctor_uid,
                    "patientUid": patient_uid,
                    "doctorName": doctor_name,
                    "createdAt": firestore.SERVER_TIMESTAMP,
                }
            )
        elif data.get("doctorName") != doctor_name:
            ref.update({"doctorName": doctor_name})

    def messages(self, doctor_uid: str, patient_uid: str, *, limit: int) -> list[dict[str, Any]]:
        """The newest ``limit`` messages, oldest first; ``id`` is the document id."""
        query = (
            self._conversation(doctor_uid, patient_uid)
            .collection("messages")
            .order_by("createdAt", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        rows = [{"id": s.id, **(s.to_dict() or {})} for s in query.stream()]
        rows.reverse()
        return rows

    def instructions(self, doctor_uid: str, patient_uid: str, *, limit: int) -> list[dict[str, Any]]:
        """The newest ``limit`` instructions, newest first."""
        query = (
            self._conversation(doctor_uid, patient_uid)
            .collection("instructions")
            .order_by("createdAt", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        return [{"id": s.id, **(s.to_dict() or {})} for s in query.stream()]

    def add_instruction(self, doctor_uid: str, patient_uid: str, text: str) -> dict[str, Any]:
        """Store a medical instruction for the patient and return it (with the server's time)."""
        ref = self._conversation(doctor_uid, patient_uid).collection("instructions").document()
        ref.set({"doctorUid": doctor_uid, "text": text, "createdAt": firestore.SERVER_TIMESTAMP})
        return {"id": ref.id, **(ref.get().to_dict() or {})}

    def add_doctor_message(self, doctor_uid: str, patient_uid: str, text: str) -> dict[str, Any]:
        """Store a message from the doctor and return it (with the time the server gave it)."""
        ref = self._conversation(doctor_uid, patient_uid).collection("messages").document()
        ref.set(
            {
                "senderRole": "doctor",
                "senderUid": doctor_uid,
                "text": text,
                "createdAt": firestore.SERVER_TIMESTAMP,
            }
        )
        return {"id": ref.id, **(ref.get().to_dict() or {})}
