from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..alerts_service import create_alert, forward_to_caregiver
from ..config import iso
from ..security import current_user, require_role
from ..store import Store, get_store

router = APIRouter(tags=["alerts"])


@router.get("/alerts")
def list_alerts(
    limit: int = Query(50, ge=1, le=200),
    before: datetime | None = None,
    user: dict = Depends(current_user),
    store: Store = Depends(get_store),
):
    """The signed-in user's alerts, newest first (patients: their own; caregivers: forwarded ones)."""
    where = [("user_id", "==", user["id"])]
    if before:
        where.append(("created_at", "<", iso(before)))
    items = store.query("alerts", where, order_by="created_at", descending=True, limit=limit)
    unread = store.query("alerts", [("user_id", "==", user["id"]), ("read", "==", False)], limit=100)
    return {
        "items": items,
        "next_before": items[-1]["created_at"] if len(items) == limit else None,
        "unread": len(unread),
    }


class AlertPatch(BaseModel):
    read: bool


def _own_alert(store: Store, user: dict, alert_id: str) -> dict:
    alert = store.get("alerts", alert_id)
    if not alert or alert["user_id"] != user["id"]:
        raise HTTPException(404, "Alert not found.")
    return alert


@router.patch("/alerts/{alert_id}")
def update_alert(alert_id: str, body: AlertPatch, user: dict = Depends(current_user), store: Store = Depends(get_store)):
    _own_alert(store, user, alert_id)
    return store.update("alerts", alert_id, {"read": body.read})


@router.post("/alerts/read-all")
def read_all(user: dict = Depends(current_user), store: Store = Depends(get_store)):
    unread = store.query("alerts", [("user_id", "==", user["id"]), ("read", "==", False)])
    for a in unread:
        store.update("alerts", a["id"], {"read": True})
    return {"updated": len(unread)}


class EmergencyIn(BaseModel):
    message: str | None = Field(None, max_length=300)


@router.post("/emergency", status_code=201)
def emergency(body: EmergencyIn, user: dict = Depends(require_role("patient")), store: Store = Depends(get_store)):
    """Patient SOS: recorded in their alert history and sent to their active caregiver."""
    latest = store.query("glucose_readings", [("patient_id", "==", user["id"])], order_by="timestamp", descending=True, limit=1)
    text = (body.message or "").strip() or f"{user['full_name']} needs help."
    alert = create_alert(
        store,
        user_id=user["id"],
        patient_id=user["id"],
        type="emergency",
        message=text,
        glucose=latest[0]["value"] if latest else None,
        reading_at=latest[0]["timestamp"] if latest else None,
        read=True,  # the patient sent it themselves
    )
    notified = forward_to_caregiver(store, user, alert)
    alert = store.update("alerts", alert["id"], {"caregiver_notified": notified})
    return {"alert": alert, "caregiver_notified": notified}
