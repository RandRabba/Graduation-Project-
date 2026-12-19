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

``unlinkedAt`` on a conversation: when the patient unlinked from that doctor (``POST /me/doctor/unlink`` or
``scripts/link_patient.py --remove``). Only a real timestamp means "unlinked"; a missing field and ``None`` both
mean "linked". Linking again sets it back to ``None`` and reuses the same conversation. The conversation, its
messages, instructions and prescriptions are never deleted on unlink: they stay readable as history.

The doctor's messages are written by this server only. The patient's are written by the Patient App
straight into Firestore, under the rules in ``firebase/firestore.rules``.
"""

from datetime import datetime
from typing import Any

from google.api_core.exceptions import AlreadyExists
from google.cloud import firestore
from google.cloud.firestore import FieldFilter
from google.cloud.firestore_v1.field_path import FieldPath

MAX_TEXT = 2000  # characters; the Firestore rules and the Patient App use the same limit


class MessageIdTaken(Exception):
    """The message id sent by the dashboard is already used by a different message."""


def conversation_id(doctor_uid: str, patient_uid: str) -> str:
    return f"{doctor_uid}_{patient_uid}"


def is_unlinked(conversation: dict[str, Any] | None) -> bool:
    """Whether the patient unlinked from this conversation's doctor: only a real timestamp counts."""
    return isinstance((conversation or {}).get("unlinkedAt"), datetime)


class ChatRepository:
    def __init__(self, db) -> None:
        self._db = db

    def _conversation(self, doctor_uid: str, patient_uid: str):
        return self._db.collection("conversations").document(conversation_id(doctor_uid, patient_uid))

    def ensure_conversation(self, doctor_uid: str, patient_uid: str, doctor_name: str) -> None:
        """Make the conversation if it does not exist; keep the doctor's name up to date.

        Called only while the patient is linked to this doctor (a link or relink, or a doctor route that already
        checked the link), so an existing conversation is marked linked again (``unlinkedAt`` back to ``None``).
        """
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
            return
        changes: dict[str, Any] = {}
        if data.get("doctorName") != doctor_name:
            changes["doctorName"] = doctor_name
        if data.get("unlinkedAt") is not None:
            changes["unlinkedAt"] = None
        if changes:
            ref.update(changes)

    def conversations_of(self, patient_uid: str) -> list[dict[str, Any]]:
        """Every conversation of the patient (linked or not); ``id`` is the document id."""
        query = self._db.collection("conversations").where(filter=FieldFilter("patientUid", "==", patient_uid))
        return [{"id": s.id, **(s.to_dict() or {})} for s in query.stream()]

    def mark_unlinked(self, doctor_uid: str, patient_uid: str) -> bool:
        """Records that the patient unlinked from this doctor (``unlinkedAt``, server time), only when the
        conversation exists and its ``unlinkedAt`` is missing or ``None``. Returns whether it changed anything."""
        ref = self._conversation(doctor_uid, patient_uid)
        snapshot = ref.get()
        if not snapshot.exists or (snapshot.to_dict() or {}).get("unlinkedAt") is not None:
            return False
        ref.update({"unlinkedAt": firestore.SERVER_TIMESTAMP})
        return True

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

    def watch_messages(self, doctor_uid: str, patient_uid: str, on_message) -> Any:
        """Calls ``on_message(message)`` for every message ADDED to this one conversation from now on
        (Firestore's real-time listener, through the Admin SDK). The messages already there are not
        sent: the first answer of the listener is the current state and is skipped. Returns an object
        with ``unsubscribe()``; the caller must call it when it stops listening."""
        state = {"first": True}

        def changed(snapshots, changes, read_time):  # runs on the Firestore client's own thread
            if state["first"]:
                state["first"] = False
                return
            for change in changes:
                if getattr(change.type, "name", str(change.type)) == "ADDED":
                    on_message({"id": change.document.id, **(change.document.to_dict() or {})})

        return self._conversation(doctor_uid, patient_uid).collection("messages").on_snapshot(changed)

    # ---- The doctor's inbox: new messages of ALL the doctor's conversations, one listener -------------------------

    def _inbox_query(self, doctor_uid: str):
        """Every message of every conversation of this doctor: a collection-group query on ``messages`` limited by
        document path to ``conversations/{doctorUid}_*`` (uids have no ``_``, so another doctor's conversations are never
        in the range). Needs no extra index: it only uses the document name."""
        conversations = self._db.collection("conversations")
        return (
            self._db.collection_group("messages")
            .where(filter=FieldFilter(FieldPath.document_id(), ">=", conversations.document(f"{doctor_uid}_")))
            .where(filter=FieldFilter(FieldPath.document_id(), "<", conversations.document(f"{doctor_uid}_\uf8ff")))
        )

    def check_inbox(self, doctor_uid: str) -> None:
        """Raises when the inbox query cannot run on this database (so the route can say so instead of streaming
        nothing)."""
        list(self._inbox_query(doctor_uid).limit(1).stream())

    def watch_doctor_inbox(self, doctor_uid: str, on_message, since: float | None = None) -> Any:
        """Calls ``on_message(message)`` for every message ADDED to any conversation of this doctor from now on, with
        ``patientUid`` (from the conversation id) and ``id``. One real-time listener for all conversations.

        ``since`` (Unix seconds): the messages stored at or after it are given first, oldest first (at most 200): what
        the dashboard missed while it was connecting or reconnecting. They come from the listener's first answer, which
        Firestore sends anyway, so no extra read is made. The caller must still check that the patient is linked.
        Returns an object with ``unsubscribe()``."""
        prefix, state = f"{doctor_uid}_", {"first": True}

        def emit(snapshot):
            conversation = snapshot.reference.parent.parent
            if conversation is None or not conversation.id.startswith(prefix):
                return
            on_message({"id": snapshot.id, "patientUid": conversation.id[len(prefix):], **(snapshot.to_dict() or {})})

        def created(snapshot) -> float | None:
            at = (snapshot.to_dict() or {}).get("createdAt")
            return at.timestamp() if isinstance(at, datetime) else None

        def changed(snapshots, changes, read_time):  # runs on the Firestore client's own thread
            if state["first"]:
                state["first"] = False
                if since is not None:
                    missed = [s for s in snapshots if (created(s) or -1) >= since]
                    for snapshot in sorted(missed, key=lambda s: created(s) or 0)[-200:]:
                        emit(snapshot)
                return
            for change in changes:
                if getattr(change.type, "name", str(change.type)) == "ADDED":
                    emit(change.document)

        return self._inbox_query(doctor_uid).on_snapshot(changed)

    def add_doctor_message(
        self, doctor_uid: str, patient_uid: str, text: str, message_id: str | None = None
    ) -> dict[str, Any]:
        """Store a message from the doctor and return it (with the time the server gave it).

        ``message_id`` (made by the dashboard) makes sending safe to repeat: when that message is already
        stored, the stored one is answered and nothing is written. ``created`` in the answer: whether this call
        stored it (False for a repeat), so the patient is notified once. Raises ``MessageIdTaken`` when the id
        belongs to a different message.

        One write, no read-back: the server time of a ``SERVER_TIMESTAMP`` field is the write's commit
        time, which Firestore answers with (``update_time``)."""
        messages = self._conversation(doctor_uid, patient_uid).collection("messages")
        ref = messages.document(message_id) if message_id else messages.document()
        data = {"senderRole": "doctor", "senderUid": doctor_uid, "text": text, "createdAt": firestore.SERVER_TIMESTAMP}
        try:
            result = ref.create(data)
        except AlreadyExists:
            stored = ref.get().to_dict() or {}
            if stored.get("senderRole") != "doctor" or stored.get("senderUid") != doctor_uid or stored.get("text") != text:
                raise MessageIdTaken(message_id) from None
            return {"id": ref.id, **stored, "created": False}
        at = getattr(result, "update_time", None)
        if at is None:  # a client that does not answer the commit time
            return {"id": ref.id, **(ref.get().to_dict() or {}), "created": True}
        return {"id": ref.id, **data, "createdAt": at, "created": True}
