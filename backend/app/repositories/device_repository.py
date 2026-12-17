"""The patients' Android devices that receive push notifications (Firebase Cloud Messaging).

Collection used: ``fcmDevices/{key}`` with ``uid``, ``token``, ``lang`` ('en' or 'ar'), ``platform`` ('android'),
``updatedAt``. ``key`` is made from the token, so one device is stored once: when another patient signs in on the same
phone, the device moves to that patient and the previous one no longer gets its notifications. Written and read only
here (Admin SDK). ``firebase/firestore.rules`` has no rule for the collection, so no app can read or write it.
"""

import hashlib
from typing import Any

from google.cloud import firestore
from google.cloud.firestore import FieldFilter

COLLECTION = "fcmDevices"
MAX_DEVICES = 10  # per patient; the oldest are dropped beyond this


def device_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:40]


class DeviceRepository:
    def __init__(self, db) -> None:
        self._db = db

    def _devices(self):
        return self._db.collection(COLLECTION)

    def register(self, uid: str, token: str, lang: str, platform: str) -> None:
        """This device now notifies ``uid`` (and nobody else)."""
        self._devices().document(device_key(token)).set(
            {"uid": uid, "token": token, "lang": lang, "platform": platform, "updatedAt": firestore.SERVER_TIMESTAMP}
        )
        mine = self.devices_of(uid)
        if len(mine) > MAX_DEVICES:
            mine.sort(key=lambda d: d.get("updatedAt").timestamp() if hasattr(d.get("updatedAt"), "timestamp") else 0)
            for old in mine[: len(mine) - MAX_DEVICES]:
                self._devices().document(old["key"]).delete()

    def unregister(self, uid: str, token: str) -> bool:
        """Stop notifying ``uid`` on this device (sign-out). Another patient's device is never removed."""
        ref = self._devices().document(device_key(token))
        snapshot = ref.get()
        if not snapshot.exists or (snapshot.to_dict() or {}).get("uid") != uid:
            return False
        ref.delete()
        return True

    def devices_of(self, uid: str) -> list[dict[str, Any]]:
        """``[{key, token, lang, ...}]`` of the patient's devices."""
        out = []
        for snapshot in self._devices().where(filter=FieldFilter("uid", "==", uid)).stream():
            data = snapshot.to_dict() or {}
            if isinstance(data.get("token"), str) and data["token"]:
                out.append({"key": snapshot.id, **data})
        return out

    def remove(self, key: str) -> None:
        """Forget a device whose token Firebase no longer accepts."""
        self._devices().document(key).delete()
