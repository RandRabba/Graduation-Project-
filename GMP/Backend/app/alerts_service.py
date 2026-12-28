"""Turns glucose readings and SOS requests into stored alerts, and forwards critical ones to the caregiver."""

import uuid
from datetime import datetime, timedelta

from .config import (
    CAREGIVER_FORWARD_MAX_AGE_MINUTES,
    GLUCOSE_CRITICAL_HIGH,
    GLUCOSE_CRITICAL_LOW,
    GLUCOSE_HIGH,
    GLUCOSE_LOW,
    iso,
    now,
)
from .store import Store

# alert types the apps understand
GLUCOSE_ALERT = {"veryLow": "critical_low", "low": "low", "high": "high", "veryHigh": "critical_high"}
CRITICAL = {"critical_low", "critical_high", "emergency"}

_MESSAGES = {
    "critical_low": "Very low glucose: {v} mg/dL. Treat it now and follow your hypo plan.",
    "low": "Low glucose: {v} mg/dL.",
    "high": "High glucose: {v} mg/dL.",
    "critical_high": "Very high glucose: {v} mg/dL. Check ketones if advised and contact your care team.",
}


def level_of(mgdl: float) -> str:
    """Same bands as GlucoseLevel.of in lib/common.dart."""
    if mgdl < GLUCOSE_CRITICAL_LOW:
        return "veryLow"
    if mgdl < GLUCOSE_LOW:
        return "low"
    if mgdl <= GLUCOSE_HIGH:
        return "inRange"
    if mgdl <= GLUCOSE_CRITICAL_HIGH:
        return "high"
    return "veryHigh"


def create_alert(store: Store, *, user_id: str, patient_id: str, type: str, message: str, **extra) -> dict:
    data = {
        "user_id": user_id,  # who sees it
        "patient_id": patient_id,  # whose health it's about
        "type": type,
        "message": message,
        "created_at": iso(now()),
        "read": False,
        **extra,
    }
    return store.create("alerts", uuid.uuid4().hex, data)


def forward_to_caregiver(store: Store, patient: dict, alert: dict) -> bool:
    """Copy a critical alert to the patient's active caregiver. Returns True if someone was notified."""
    link = store.get("caregiver_links", patient["id"])
    if not link or link.get("status") != "active":
        return False
    create_alert(
        store,
        user_id=link["caregiver_id"],
        patient_id=patient["id"],
        patient_name=patient["full_name"],
        type=alert["type"],
        message=alert["message"],
        glucose=alert.get("glucose"),
        source_alert_id=alert["id"],
    )
    return True


def alerts_for_readings(store: Store, patient: dict, readings: list[dict]) -> list[dict]:
    """Alert when glucose *enters* an out-of-range band, not on every reading while it stays there."""
    created = []
    previous = None
    for r in sorted(readings, key=lambda r: r["timestamp"]):
        if previous is None:
            before = store.query(
                "glucose_readings",
                [("patient_id", "==", patient["id"]), ("timestamp", "<", r["timestamp"])],
                order_by="timestamp",
                descending=True,
                limit=1,
            )
            previous = level_of(before[0]["value"]) if before else "inRange"
        level = level_of(r["value"])
        if level != "inRange" and level != previous:
            kind = GLUCOSE_ALERT[level]
            alert = create_alert(
                store,
                user_id=patient["id"],
                patient_id=patient["id"],
                type=kind,
                message=_MESSAGES[kind].format(v=round(r["value"])),
                glucose=r["value"],
                reading_id=r["id"],
                reading_at=r["timestamp"],
            )
            recent = datetime.fromisoformat(r["timestamp"]) >= now() - timedelta(minutes=CAREGIVER_FORWARD_MAX_AGE_MINUTES)
            if kind in CRITICAL and recent:
                alert["caregiver_notified"] = forward_to_caregiver(store, patient, alert)
                store.update("alerts", alert["id"], {"caregiver_notified": alert["caregiver_notified"]})
            created.append(alert)
        previous = level
    return created
