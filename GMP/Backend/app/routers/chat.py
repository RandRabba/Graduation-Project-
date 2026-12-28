"""Patient ↔ doctor messaging. A conversation exists per (patient, doctor) pair and only those two can use it."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from ..accounts import profile_card, public_user
from ..config import iso, now
from ..relationships.service import LinkConflict, record_patient_selection, require_consistent_selection
from ..security import current_user, require_role
from ..store import AlreadyExists, Store, get_store

router = APIRouter(tags=["chat"])


@router.get("/doctors")
def list_doctors(_: dict = Depends(require_role("patient")), store: Store = Depends(get_store)):
    return [profile_card(d) for d in store.query("users", [("role", "==", "doctor")], order_by="full_name")]


class DoctorChoice(BaseModel):
    doctor_id: str


def _doctor(store: Store, doctor_id: str) -> dict:
    doctor = store.get("users", doctor_id)
    if not doctor or doctor["role"] != "doctor":
        raise HTTPException(404, "Doctor not found.")
    return doctor


def _summary(c: dict, user: dict) -> dict:
    """Conversation as seen by one participant, with an unread flag."""
    side = user["role"]
    other = "doctor" if side == "patient" else "patient"
    last_at, read_at = c.get("last_message_at"), c.get(f"{side}_read_at")
    unread = bool(last_at) and c.get("last_sender_role") == other and (not read_at or read_at < last_at)
    return {**c, "unread": unread}


@router.put("/patients/me/doctor")
def choose_doctor(body: DoctorChoice, user: dict = Depends(require_role("patient")), store: Store = Depends(get_store)):
    """Set the patient's doctor and open (or reuse) their conversation.

    M2.2 (D6, C3): the selection is only a REQUEST; the doctor gets access only after confirming it. Order (M2.2
    correction, E3/E4): 1. the pending request is recorded (append-only), 2. users.doctor_id is set, 3. both are checked
    to agree. The 200 response is unchanged. 409 {"code": ...}: "revision_conflict" (a concurrent change won twice),
    "selection_conflict" (a concurrent selection left the records disagreeing - nobody has access; select again),
    "relationship_record_unverifiable" (the latest link record cannot be read; nothing written). Store failures stay
    500 (E8): a failure at 1 changes nothing; a failure at 2 leaves an incomplete selection that selecting again
    completes."""
    doctor = _doctor(store, body.doctor_id)
    cid = f"{user['id']}_{doctor['id']}"
    try:
        conv = store.create(
            "conversations",
            cid,
            {
                "patient_id": user["id"],
                "doctor_id": doctor["id"],
                "patient_name": user["full_name"],
                "doctor_name": doctor["full_name"],
                "created_at": iso(now()),
                "last_message": None,
                "last_message_at": None,
                "last_sender_role": None,
            },
        )
    except AlreadyExists:
        conv = store.get("conversations", cid)
    try:
        record_patient_selection(store, user["id"], doctor["id"], now())          # 1. the request
        user = store.update("users", user["id"], {"doctor_id": doctor["id"]})    # 2. the selection
        require_consistent_selection(store, user["id"], doctor["id"])            # 3. both agree, or 409
    except LinkConflict as e:
        return JSONResponse({"code": e.code}, status_code=409)
    return {"user": public_user(user), "doctor": profile_card(doctor), "conversation": _summary(conv, user)}


@router.get("/conversations")
def list_conversations(user: dict = Depends(require_role("patient", "doctor")), store: Store = Depends(get_store)):
    field = "patient_id" if user["role"] == "patient" else "doctor_id"
    convs = store.query("conversations", [(field, "==", user["id"])])
    convs.sort(key=lambda c: c.get("last_message_at") or c["created_at"], reverse=True)
    return [_summary(c, user) for c in convs]


def _participant(store: Store, user: dict, conversation_id: str) -> dict:
    conv = store.get("conversations", conversation_id)
    if not conv or user["id"] not in (conv["patient_id"], conv["doctor_id"]):
        raise HTTPException(404, "Conversation not found.")
    return conv


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, user: dict = Depends(current_user), store: Store = Depends(get_store)):
    return _summary(_participant(store, user, conversation_id), user)


@router.get("/conversations/{conversation_id}/messages")
def list_messages(
    conversation_id: str,
    after: datetime | None = None,
    before: datetime | None = None,
    limit: int = Query(50, ge=1, le=200),
    user: dict = Depends(current_user),
    store: Store = Depends(get_store),
):
    """Oldest first. `after` fetches only newer messages (polling); `before` pages back through history."""
    _participant(store, user, conversation_id)
    where = [("conversation_id", "==", conversation_id)]
    if after:
        where.append(("created_at", ">", iso(after)))
        items = store.query("messages", where, order_by="created_at", limit=limit)
    else:
        if before:
            where.append(("created_at", "<", iso(before)))
        items = store.query("messages", where, order_by="created_at", descending=True, limit=limit)[::-1]
    return {"items": items, "has_more": not after and len(items) == limit}


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Message is empty.")
        return v


@router.post("/conversations/{conversation_id}/messages", status_code=201)
def send_message(conversation_id: str, body: MessageIn, user: dict = Depends(current_user), store: Store = Depends(get_store)):
    _participant(store, user, conversation_id)
    t = iso(now())
    msg = store.create(
        "messages",
        uuid.uuid4().hex,
        {"conversation_id": conversation_id, "sender_id": user["id"], "sender_role": user["role"], "text": body.text, "created_at": t},
    )
    store.update(
        "conversations",
        conversation_id,
        {"last_message": body.text[:120], "last_message_at": t, "last_sender_role": user["role"], f"{user['role']}_read_at": t},
    )
    return msg


@router.post("/conversations/{conversation_id}/read")
def mark_read(conversation_id: str, user: dict = Depends(current_user), store: Store = Depends(get_store)):
    _participant(store, user, conversation_id)
    return _summary(store.update("conversations", conversation_id, {f"{user['role']}_read_at": iso(now())}), user)
