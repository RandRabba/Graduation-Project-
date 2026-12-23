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
* ``patients/{uid}/weights/{id}``          the patient's body weights (never shared with caregivers)
* ``patients/{uid}/alerts/{id}``           the patient's alerts; the ones of type ``emergency`` are SOS calls. A glucose
  alert has the id of the reading that raised it (``{source}-{unix seconds}``) and stays when that reading is deleted
* ``caregiverNotifications/{uid}_{alertId}``  what the caregiver was told about an alert (``read`` = opened)
"""

import hashlib
from datetime import datetime
from typing import Any

from google.cloud import firestore
from google.cloud.firestore import FieldFilter

from app.repositories.chat_repository import conversation_id


# Glucose alerts read for one patient's window (see ``manual_critical_alerts``)
ALERTS_READ_MAX = 500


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

    def save_doctor_profile(self, uid: str, name: str, profile: dict[str, str]) -> None:
        """The doctor's own name (``fullName``, the field every app reads) and details
        (``doctorProfile``). Only these fields change; role and email are left alone."""
        self._db.collection("users").document(uid).update(
            {"fullName": name, "doctorProfile": {**profile, "updatedAt": firestore.SERVER_TIMESTAMP}}
        )

    def sync_profile_email(self, uid: str, email: str) -> bool:
        """Keep ``users/{uid}.email`` equal to the sign-in email (after a verified email change).
        Returns whether it changed."""
        ref = self._db.collection("users").document(uid)
        snapshot = ref.get()
        if not snapshot.exists or not email or (snapshot.to_dict() or {}).get("email") == email:
            return False
        ref.update({"email": email})
        return True

    def rename_in_conversations(self, doctor_uid: str, name: str) -> int:
        """The doctor's name copied on each existing conversation (the Patient App shows it).
        Only existing conversations are updated; none is created. Returns how many changed."""
        changed = 0
        for link in self.linked_patients(doctor_uid):
            ref = self._db.collection("conversations").document(conversation_id(doctor_uid, link["id"]))
            snapshot = ref.get()
            if snapshot.exists and (snapshot.to_dict() or {}).get("doctorName") != name:
                ref.update({"doctorName": name})
                changed += 1
        return changed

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

    def link_seq(self, doctor_uid: str, patient_uid: str) -> int | None:
        """The number of this patient for this doctor, or None when the patient is not (or no longer) linked."""
        snapshot = self._links(doctor_uid).document(patient_uid).get()
        if not snapshot.exists:
            return None
        link = snapshot.to_dict() or {}
        if self._has_seq(link):
            return link["seq"]
        for other in self.linked_patients(doctor_uid):  # an old link without a number yet
            if other["id"] == patient_uid:
                return other["seq"]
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

    def doctors_of(self, patient_uid: str) -> list[str]:
        """The uids of every doctor linked to the patient now (normally none or one), sorted.

        Looks the doctors up in ``users`` (role ``doctor``) and checks each one's link document, like
        ``AccountRepository.set_doctor_link_emails``: no collection-group query, so no new index.
        """
        doctors = self._db.collection("users").where(filter=FieldFilter("role", "==", "doctor"))
        return sorted(
            doctor.id for doctor in doctors.stream() if self._links(doctor.id).document(patient_uid).get().exists
        )

    def acknowledge(self, doctor_uid: str, patient_uid: str, notification_id: str) -> None:
        """Record that the doctor reviewed a notification of this patient (idempotent)."""
        key = hashlib.sha256(notification_id.encode("utf-8")).hexdigest()[:32]
        ack = self._links(doctor_uid).document(patient_uid).collection("acks").document(key)
        ack.set({"id": notification_id, "at": firestore.SERVER_TIMESTAMP})

    def acknowledgements(self, doctor_uid: str, patient_uid: str) -> list[dict[str, Any]]:
        """Every notification of this patient the doctor reviewed: ``[{id, at}]`` (see ``acknowledge``)."""
        out = []
        for snap in self._links(doctor_uid).document(patient_uid).collection("acks").stream():
            data = snap.to_dict() or {}
            if isinstance(data.get("id"), str) and data["id"]:
                out.append({"id": data["id"], "at": data.get("at")})
        return out

    def is_acknowledged(self, doctor_uid: str, patient_uid: str, notification_id: str) -> bool:
        """Whether the doctor reviewed this notification (see ``acknowledge``)."""
        key = hashlib.sha256(notification_id.encode("utf-8")).hexdigest()[:32]
        return self._links(doctor_uid).document(patient_uid).collection("acks").document(key).get().exists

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

    def manual_critical_alerts(self, patient_uid: str, *, since: datetime) -> list[dict[str, Any]]:
        """The critical glucose alerts of readings the patient typed in, stored for ``since`` or later, newest first.

        The alert's id is its reading's id, so ``manual-`` means a typed reading: the sensor simulator's (test data)
        and any unknown origin are left out. Only ``at`` is queried (no composite index), at most the newest
        ``ALERTS_READ_MAX`` alerts of the window; type and origin are filtered here.
        """
        query = self._db.collection("patients").document(patient_uid).collection("alerts")
        query = query.where(filter=FieldFilter("at", ">=", since))
        query = query.order_by("at", direction=firestore.Query.DESCENDING).limit(ALERTS_READ_MAX)
        return [
            alert
            for alert in (_with_id(s) for s in query.stream())
            if alert["id"].startswith("manual-") and alert.get("type") in ("critical_low", "critical_high")
        ]

    def reading_exists(self, patient_uid: str, reading_id: str) -> bool:
        """Whether the patient still has this reading (one document read)."""
        readings = self._db.collection("patients").document(patient_uid).collection("readings")
        return readings.document(reading_id).get().exists

    def caregiver_notification(self, patient_uid: str, alert_id: str) -> dict[str, Any] | None:
        """The notification the patient's alert ``alert_id`` made for the caregiver (``{uid}_{alertId}``); None if none."""
        snapshot = self._db.collection("caregiverNotifications").document(f"{patient_uid}_{alert_id}").get()
        return snapshot.to_dict() if snapshot.exists else None

    def weights(
        self, patient_uid: str, *, limit: int, since: datetime | None = None
    ) -> list[dict[str, Any]]:
        """Newest weights first; ``id`` is the document id."""
        query = self._db.collection("patients").document(patient_uid).collection("weights")
        if since is not None:
            query = query.where(filter=FieldFilter("at", ">=", since))
        query = query.order_by("at", direction=firestore.Query.DESCENDING).limit(limit)
        return [_with_id(s) for s in query.stream()]

    def readings(
        self, patient_uid: str, *, limit: int, since: datetime | None = None
    ) -> list[dict[str, Any]]:
        """Newest readings first; ``id`` is the document id."""
        query = self._db.collection("patients").document(patient_uid).collection("readings")
        if since is not None:
            query = query.where(filter=FieldFilter("at", ">=", since))
        query = query.order_by("at", direction=firestore.Query.DESCENDING).limit(limit)
        return [_with_id(s) for s in query.stream()]
