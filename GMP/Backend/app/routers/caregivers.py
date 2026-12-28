"""Patient → caregiver invitations.

One link per patient (document id = patient id). A caregiver sees nothing until they accept.
An active caregiver always receives emergency and critical glucose alerts; glucose history
is shared only if the patient turns `share_glucose` on.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel

from ..accounts import find_by_email, profile_card
from ..config import iso, now
from ..routers.glucose import page_readings
from ..security import require_role
from ..store import Store, get_store

router = APIRouter(tags=["caregivers"])
patient_only = require_role("patient")
caregiver_only = require_role("caregiver")


def _with_caregiver(store: Store, link: dict | None) -> dict | None:
    if not link:
        return None
    caregiver = store.get("users", link["caregiver_id"])
    return {**link, "caregiver": profile_card(caregiver) if caregiver else None}


# ---------- patient side ----------
@router.get("/caregivers/search")
def search_caregiver(email: str = Query(max_length=254), _: dict = Depends(patient_only), store: Store = Depends(get_store)):
    """Exact email match only, so the caregiver list can't be browsed."""
    user = find_by_email(store, email)
    if not user or user["role"] != "caregiver":
        raise HTTPException(404, "No caregiver account uses this email.")
    return profile_card(user)


@router.get("/caregiver-link")
def get_link(user: dict = Depends(patient_only), store: Store = Depends(get_store)):
    return _with_caregiver(store, store.get("caregiver_links", user["id"]))


class InviteIn(BaseModel):
    caregiver_id: str


@router.post("/caregiver-link", status_code=201)
def invite(body: InviteIn, user: dict = Depends(patient_only), store: Store = Depends(get_store)):
    """Invite a caregiver. Replaces any previous caregiver (they lose access immediately)."""
    caregiver = store.get("users", body.caregiver_id)
    if not caregiver or caregiver["role"] != "caregiver":
        raise HTTPException(404, "Caregiver not found.")
    link = store.set(
        "caregiver_links",
        user["id"],
        {
            "patient_id": user["id"],
            "patient_name": user["full_name"],
            "caregiver_id": caregiver["id"],
            "status": "pending",
            "share_glucose": False,
            "invited_at": iso(now()),
            "responded_at": None,
        },
    )
    return _with_caregiver(store, link)


class LinkPatch(BaseModel):
    share_glucose: bool


@router.patch("/caregiver-link")
def update_link(body: LinkPatch, user: dict = Depends(patient_only), store: Store = Depends(get_store)):
    if not store.get("caregiver_links", user["id"]):
        raise HTTPException(404, "No caregiver assigned.")
    return _with_caregiver(store, store.update("caregiver_links", user["id"], {"share_glucose": body.share_glucose}))


@router.delete("/caregiver-link", status_code=204)
def remove_link(user: dict = Depends(patient_only), store: Store = Depends(get_store)):
    store.delete("caregiver_links", user["id"])
    return Response(status_code=204)


# ---------- caregiver side ----------
def _link_for(store: Store, caregiver: dict, patient_id: str) -> dict:
    link = store.get("caregiver_links", patient_id)
    if not link or link["caregiver_id"] != caregiver["id"]:
        raise HTTPException(404, "Patient not found.")
    return link


@router.get("/caregiver/patients")
def my_patients(user: dict = Depends(caregiver_only), store: Store = Depends(get_store)):
    """Invitations and accepted links for this caregiver."""
    return store.query("caregiver_links", [("caregiver_id", "==", user["id"])])


class Decision(BaseModel):
    accept: bool


@router.post("/caregiver/patients/{patient_id}/respond")
def respond(patient_id: str, body: Decision, user: dict = Depends(caregiver_only), store: Store = Depends(get_store)):
    link = _link_for(store, user, patient_id)
    if link["status"] != "pending":
        raise HTTPException(409, "This invitation was already answered.")
    return store.update("caregiver_links", patient_id, {"status": "active" if body.accept else "declined", "responded_at": iso(now())})


@router.delete("/caregiver/patients/{patient_id}", status_code=204)
def leave(patient_id: str, user: dict = Depends(caregiver_only), store: Store = Depends(get_store)):
    _link_for(store, user, patient_id)
    store.delete("caregiver_links", patient_id)
    return Response(status_code=204)


@router.get("/caregiver/patients/{patient_id}/glucose")
def patient_glucose(
    patient_id: str,
    limit: int = Query(50, ge=1, le=200),
    before: datetime | None = None,
    user: dict = Depends(caregiver_only),
    store: Store = Depends(get_store),
):
    link = _link_for(store, user, patient_id)
    if link["status"] != "active" or not link.get("share_glucose"):
        raise HTTPException(403, "The patient hasn't shared their glucose readings with you.")
    return page_readings(store, patient_id, limit, before)
