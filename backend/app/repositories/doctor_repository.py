"""Firestore access for the doctor API (read-mostly).

Collections used (see firebase/README.md):

* ``users/{uid}``                         profile and role of every account
* ``doctors/{doctorUid}/patients/{uid}``   "this doctor follows this patient".
  ``seq`` is the patient's number for this doctor (1, 2, 3...): the dashboard
  uses whole numbers as patient ids, and the numbers never reach other doctors
  or Firebase uids into URLs. ``doctors/{doctorUid}.lastSeq`` is the last
  number handed out, so a number is never reused after an unlink.
  The Firestore rules never match ``doctors/...``, so apps cannot read or
  write it; only this server (Admin SDK) and the scripts can.
* ``doctors/{doctorUid}/patients/{uid}/acks/{key}``  notifications the doctor has reviewed
  (``id`` = the dashboard's notification id, ``at``); the key is a hash of the id
* ``patients/{uid}/readings/{id}``         the patient's glucose readings
* ``patients/{uid}/alerts/{id}``           the patient's alerts; the ones of type ``emergency`` are SOS calls
* ``caregiverNotifications/{uid}_{alertId}``  what the caregiver was told about an alert (``read`` = opened)
"""

import hashlib
from datetime import datetime
from typing import Any

from google.cloud import firestore
from google.cloud.firestore import FieldFilter


def _with_id(snapshot) -> dict[str, Any]:
    return {"id": snapshot.id, **(snapshot.to_dict() or {})}


def _seconds(value: Any) -> float:
    return value.timestamp() if isinstance(value, datetime) else 0.0


class DoctorRepository:
    def __init__(self, db) -> None:
        self._db = db

    # ---- accounts -------------------------------------------------------

    def user_profile(self, uid: str) -> dict[str, Any] | None:
        snapshot = self._db.collection("users").document(uid).get()
        return snapshot.to_dict() if snapshot.exists else None

    # ---- doctor <-> patient links --------------------------------------

    def _doctor(self, doctor_uid: str):
        return self._db.collection("doctors").document(doctor_uid)

    def _links(self, doctor_uid: str):
        return self._doctor(doctor_uid).collection("patients")

    @staticmethod
    def _has_seq(link: dict[str, Any]) -> bool:
        return isinstance(link.get("seq"), int) and not isinstance(link.get("seq"), bool)

    def _next_seq(self, doctor_uid: str, links: list[dict[str, Any]]) -> int:
        snapshot = self._doctor(doctor_uid).get()
        last = (snapshot.to_dict() or {}).get("lastSeq") if snapshot.exists else 0
        known = [last] if isinstance(last, int) else []
        known += [link["seq"] for link in links if self._has_seq(link)]
        seq = max(known, default=0) + 1
        self._doctor(doctor_uid).set({"lastSeq": seq}, merge=True)
        return seq

    def linked_patients(self, doctor_uid: str) -> list[dict[str, Any]]:
        """Link documents of the doctor; ``id`` is the patient's uid.

        A link made before numbers existed gets its number here, oldest first,
        and keeps it from then on.
        """
        links = [_with_id(s) for s in self._links(doctor_uid).stream()]
        old_first = sorted(
            (link for link in links if not self._has_seq(link)),
            key=lambda link: (_seconds(link.get("linkedAt")), link["id"]),
        )
        for link in old_first:
            link["seq"] = self._next_seq(doctor_uid, links)
            self._links(doctor_uid).document(link["id"]).set({"seq": link["seq"]}, merge=True)
        return links

    def patient_uid_for(self, doctor_uid: str, seq: int) -> str | None:
        """The uid of the doctor's patient number ``seq``; None if there is none."""
        query = self._links(doctor_uid).where(filter=FieldFilter("seq", "==", seq)).limit(1)
        for snapshot in query.stream():
            return snapshot.id
        # Maybe an old link that has no number yet: give numbers out, then look again.
        for link in self.linked_patients(doctor_uid):
            if link["seq"] == seq:
                return link["id"]
        return None

    def link(self, doctor_uid: str, patient_uid: str, patient_email: str) -> tuple[int, bool]:
        """Link a patient. Returns (the patient's number, whether a link was created).

        Linking a patient who is already linked changes nothing.
        """
        links = self.linked_patients(doctor_uid)
        for existing in links:
            if existing["id"] == patient_uid:
                return existing["seq"], False
        seq = self._next_seq(doctor_uid, links)
        self._links(doctor_uid).document(patient_uid).set(
            {
                "patientUid": patient_uid,
                "patientEmail": patient_email,
                "linkedAt": firestore.SERVER_TIMESTAMP,
                "seq": seq,
            }
        )
        return seq, True

    def unlink(self, doctor_uid: str, patient_uid: str) -> None:
        self._links(doctor_uid).document(patient_uid).delete()

    def acknowledge(self, doctor_uid: str, patient_uid: str, notification_id: str) -> None:
        """Record that the doctor reviewed a notification of this patient (idempotent)."""
        key = hashlib.sha256(notification_id.encode("utf-8")).hexdigest()[:32]
        ack = self._links(doctor_uid).document(patient_uid).collection("acks").document(key)
        ack.set({"id": notification_id, "at": firestore.SERVER_TIMESTAMP})

    # ---- patient data ---------------------------------------------------

    def dose_logs(self, patient_uid: str, *, since_day: str) -> list[dict[str, Any]]:
        """The doses the patient marked as taken, from the day ``since_day`` ("YYYY-MM-DD") on."""
        query = self._db.collection("patients").document(patient_uid).collection("doses")
        query = query.where(filter=FieldFilter("day", ">=", since_day))
        return [_with_id(s) for s in query.stream()]

    def sos_calls(self, patient_uid: str, *, limit: int) -> list[dict[str, Any]]:
        """The patient's SOS calls (``emergency`` alerts), newest first; ``id`` is the document id.

        Only an equality filter is used, so no composite index is needed; the few SOS calls of one patient are
        sorted here.
        """
        query = self._db.collection("patients").document(patient_uid).collection("alerts")
        query = query.where(filter=FieldFilter("type", "==", "emergency"))
        calls = [_with_id(s) for s in query.stream()]
        calls.sort(key=lambda c: _seconds(c.get("at")), reverse=True)
        return calls[:limit]

    def caregiver_notification(self, patient_uid: str, alert_id: str) -> dict[str, Any] | None:
        """The notification the patient's alert ``alert_id`` made for the caregiver (``{uid}_{alertId}``); None if none."""
        snapshot = self._db.collection("caregiverNotifications").document(f"{patient_uid}_{alert_id}").get()
        return snapshot.to_dict() if snapshot.exists else None

    def readings(
        self, patient_uid: str, *, limit: int, since: datetime | None = None
    ) -> list[dict[str, Any]]:
        """Newest readings first; ``id`` is the document id."""
        query = self._db.collection("patients").document(patient_uid).collection("readings")
        if since is not None:
            query = query.where(filter=FieldFilter("at", ">=", since))
        query = query.order_by("at", direction=firestore.Query.DESCENDING).limit(limit)
        return [_with_id(s) for s in query.stream()]
