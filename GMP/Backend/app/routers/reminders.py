import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator

from ..config import iso, now
from ..security import require_role
from ..store import Store, get_store

router = APIRouter(prefix="/reminders", tags=["reminders"])


class ReminderIn(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    description: str = Field("", max_length=300)
    category: Literal["glucose", "meal", "appointment", "general"] = "general"
    due_at: datetime = Field(description="First (or only) time it fires. Naive times are treated as UTC.")
    repeat: Literal["none", "daily", "weekly"] = "none"
    enabled: bool = True

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Enter a title.")
        return v


class ReminderPatch(BaseModel):
    enabled: bool


def _own(store: Store, user: dict, reminder_id: str) -> dict:
    r = store.get("reminders", reminder_id)
    if not r or r["user_id"] != user["id"]:
        # same answer whether it's missing or someone else's
        raise HTTPException(404, "Reminder not found.")
    return r


def _doc(body: ReminderIn) -> dict:
    return {**body.model_dump(), "description": body.description.strip(), "due_at": iso(body.due_at), "updated_at": iso(now())}


@router.get("")
def list_reminders(user: dict = Depends(require_role("patient")), store: Store = Depends(get_store)):
    return store.query("reminders", [("user_id", "==", user["id"])], order_by="due_at")


@router.post("", status_code=201)
def create_reminder(body: ReminderIn, user: dict = Depends(require_role("patient")), store: Store = Depends(get_store)):
    return store.create("reminders", uuid.uuid4().hex, {**_doc(body), "user_id": user["id"], "created_at": iso(now())})


@router.put("/{reminder_id}")
def replace_reminder(reminder_id: str, body: ReminderIn, user: dict = Depends(require_role("patient")), store: Store = Depends(get_store)):
    _own(store, user, reminder_id)
    return store.update("reminders", reminder_id, _doc(body))


@router.patch("/{reminder_id}")
def toggle_reminder(reminder_id: str, body: ReminderPatch, user: dict = Depends(require_role("patient")), store: Store = Depends(get_store)):
    _own(store, user, reminder_id)
    return store.update("reminders", reminder_id, {"enabled": body.enabled, "updated_at": iso(now())})


@router.delete("/{reminder_id}", status_code=204)
def delete_reminder(reminder_id: str, user: dict = Depends(require_role("patient")), store: Store = Depends(get_store)):
    _own(store, user, reminder_id)
    store.delete("reminders", reminder_id)
    return Response(status_code=204)
