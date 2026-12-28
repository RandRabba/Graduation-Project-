import hashlib
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator

from ..alerts_service import alerts_for_readings
from ..config import iso, now
from ..security import require_role
from ..store import AlreadyExists, Store, get_store

router = APIRouter(prefix="/glucose", tags=["glucose"])


class ReadingIn(BaseModel):
    value: float = Field(ge=20, le=600, description="mg/dL")
    timestamp: datetime = Field(description="When the reading was taken. Naive times are treated as UTC.")
    # manual = typed by the patient; dexcom / meter = pushed by a device integration
    source: Literal["manual", "dexcom", "meter"] = "manual"
    sensor: str | None = Field(None, max_length=64)
    note: str | None = Field(None, max_length=200)

    @field_validator("timestamp")
    @classmethod
    def _not_future(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        if v > now() + timedelta(minutes=5):
            raise ValueError("Reading time can't be in the future.")
        return v


class ReadingsIn(BaseModel):
    readings: list[ReadingIn] = Field(min_length=1, max_length=500)


def _reading_id(patient_id: str, r: ReadingIn) -> str:
    # one reading per patient, source and second — re-syncing the same data is a no-op
    second = iso(r.timestamp.replace(microsecond=0))
    return hashlib.sha256(f"{patient_id}|{r.source}|{second}".encode()).hexdigest()[:32]


@router.post("/readings", status_code=201)
def add_readings(body: ReadingsIn, user: dict = Depends(require_role("patient")), store: Store = Depends(get_store)):
    created, duplicates = [], 0
    for r in body.readings:
        doc = {
            "patient_id": user["id"],
            "value": round(r.value, 1),
            "timestamp": iso(r.timestamp.replace(microsecond=0)),
            "source": r.source,
            "sensor": r.sensor,
            "note": r.note,
            "created_at": iso(now()),
        }
        try:
            created.append(store.create("glucose_readings", _reading_id(user["id"], r), doc))
        except AlreadyExists:
            duplicates += 1
    alerts = alerts_for_readings(store, user, created)
    return {"created": [_out(r) for r in created], "duplicates": duplicates, "alerts": alerts}


def _out(r: dict) -> dict:
    return {k: r.get(k) for k in ("id", "value", "timestamp", "source", "sensor", "note")}


def page_readings(store: Store, patient_id: str, limit: int, before: datetime | None) -> dict:
    where = [("patient_id", "==", patient_id)]
    if before:
        where.append(("timestamp", "<", iso(before)))
    items = store.query("glucose_readings", where, order_by="timestamp", descending=True, limit=limit)
    full = len(items) == limit
    if full:
        # keep every reading of the boundary second on this page, so the exclusive cursor skips none
        last = items[-1]["timestamp"]
        seen = {r["id"] for r in items}
        same = store.query("glucose_readings", [("patient_id", "==", patient_id), ("timestamp", "==", last)])
        items += [r for r in same if r["id"] not in seen]
    return {"items": [_out(r) for r in items], "next_before": items[-1]["timestamp"] if full else None}


@router.get("/readings")
def list_readings(
    limit: int = Query(50, ge=1, le=200),
    before: datetime | None = None,
    user: dict = Depends(require_role("patient")),
    store: Store = Depends(get_store),
):
    """Newest first. Pass `next_before` from the previous page to load older readings."""
    return page_readings(store, user["id"], limit, before)
