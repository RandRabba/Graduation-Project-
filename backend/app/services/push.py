"""Android push notifications to a patient when the doctor writes (Firebase Cloud Messaging, Admin SDK).

Sent by this server only, after the doctor's message is stored (app/api/v1/chat.py), in the background: the doctor's
answer never waits for it, and a failure never undoes the message. Private by design: the notification says only that
the doctor wrote, never what (nothing medical on the lock screen); its data identifies the message, not its content.
One notification per message (the backend sends it only when the message is new, and the phone shows a later one in
place of an earlier one: same tag). Devices Firebase no longer accepts (app uninstalled, token expired) are forgotten.
Logs give counts and error codes only: no token, no text.
"""

import logging
import os
from typing import Any

from app.core.config import settings
from app.repositories.device_repository import DeviceRepository

logger = logging.getLogger(__name__)

CHANNEL_ID = "doctor_messages"  # the Android channel the Patient App creates (patient_interface/lib/push.dart)
TAG = "doctor-chat"             # one notification for the chat, replaced by the next one

TEXTS = {
    "en": ("New message from your doctor", "You have received a new message."),
    "ar": ("رسالة جديدة من طبيبك", "لقد تلقيت رسالة جديدة."),
}

# Firebase answers meaning "this token will never work again" (an invalid argument counts only when it is the token)
_GONE = {"UNREGISTERED", "NOT_FOUND", "SENDER_ID_MISMATCH"}
_GONE_TYPES = {"UnregisteredError", "SenderIdMismatchError"}


def token_gone(exc: Exception | None) -> bool:
    if exc is None:
        return False
    code = _code(exc)
    if code in _GONE or type(exc).__name__ in _GONE_TYPES:
        return True
    return code == "INVALID_ARGUMENT" and "registration token" in str(exc).lower()


def enabled() -> bool:
    """Off when switched off, and always off against the Firestore emulator: there is no FCM emulator, and a local
    test must never reach the real Firebase project."""
    return settings.PUSH_NOTIFICATIONS and not os.environ.get("FIRESTORE_EMULATOR_HOST")


def build_messages(devices: list[dict[str, Any]], message_id: str) -> list[Any]:
    from firebase_admin import messaging

    out = []
    for device in devices:
        title, body = TEXTS.get(device.get("lang"), TEXTS["en"])
        out.append(
            messaging.Message(
                token=device["token"],
                notification=messaging.Notification(title=title, body=body),
                data={"type": "doctor_message", "messageId": message_id},
                android=messaging.AndroidConfig(
                    priority="high",
                    collapse_key=TAG,
                    # no click_action: a tap then opens the app's launcher activity, which hands the notification to
                    # the app (getInitialMessage / onMessageOpenedApp) and the app opens the chat. A click_action needs
                    # an intent filter for that action in the app; without one the tap does nothing (seen on Android 13).
                    notification=messaging.AndroidNotification(channel_id=CHANNEL_ID, tag=TAG, visibility="private"),
                ),
            )
        )
    return out


def send_each(messages: list[Any]):
    """Firebase's batch send (replaced in tests)."""
    from firebase_admin import messaging

    from app.core.firebase import initialize_firebase

    initialize_firebase()
    return messaging.send_each(messages)


def _code(exc: Exception | None) -> str:
    if exc is None:
        return ""
    return str(getattr(exc, "code", None) or type(exc).__name__)


def notify_doctor_message(db, patient_uid: str, message_id: str) -> dict[str, int]:
    """Push "new message from your doctor" to every device of the patient. Never raises. Answers the counts
    ``{"devices", "sent", "failed", "removed"}`` (for the tests and the log)."""
    result = {"devices": 0, "sent": 0, "failed": 0, "removed": 0}
    if not enabled():
        return result
    try:
        repo = DeviceRepository(db)
        devices = repo.devices_of(patient_uid)
        result["devices"] = len(devices)
        if not devices:
            return result
        answers = send_each(build_messages(devices, message_id)).responses
        for device, answer in zip(devices, answers):
            if answer.success:
                result["sent"] += 1
                continue
            result["failed"] += 1
            if token_gone(answer.exception):
                repo.remove(device["key"])
                result["removed"] += 1
            else:
                logger.warning("Push to one device failed: %s", _code(answer.exception))
        logger.info("Doctor message push: %s", result)
    except Exception as exc:  # the message is stored already; the patient sees it when they open the chat
        logger.warning("Doctor message push failed: %s", _code(exc))
        result["failed"] = result["devices"] or 1
    return result
