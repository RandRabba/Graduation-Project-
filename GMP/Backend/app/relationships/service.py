"""Doctor-patient confirmation flows (M2.2; decisions D6, A1-A4, B1, B2, C2-C9).

Every decision is taken from the STORED records (users/<patient>, the latest link revision) re-read inside the attempt,
and every write is an append that fails on a concurrent writer (storage.LinkRevisionConflict). A lost race is retried
once from a fresh read; a second loss is LinkConflict("revision_conflict"). Access itself is never decided here: the
care-team resolver (app.gmp.trusted.resolve_care_team) grants a doctor only while the latest revision is ACTIVE for
exactly users.doctor_id - so any interleaving that leaves users and links disagreeing gives NOBODY access.

Doctor selection (M2.2 correction, E3/E4): REQUEST FIRST, then the selection, then a consistency check -
    1. record_patient_selection   append the pending request (append-only, CAS) - or reuse an existing one
    2. (caller) users.doctor_id   the selection itself (a plain write, no CAS)
    3. require_consistent_selection  re-read both; disagreement -> LinkConflict("selection_conflict"), never success
A failure at 1 changes nothing; a failure at 2 leaves a request that nobody can confirm (users.doctor_id does not name
its doctor) and the status 'selection_incomplete'; repeating the selection completes it without a second request.
A new selection therefore never produces 'users.doctor_id set, no link' - that state stays the legacy marker (E7).

Errors (mapped by app/routers/doctor_links.py and the chat route):
    LinkNotFound      unknown patient, not this doctor's request / patient, nothing to answer (one answer for all)
    LinkConflict      409 {"code": ...}: "revision_conflict" (a concurrent change won twice), "selection_conflict"
                      (the selection ended inconsistent), "relationship_record_unverifiable" (LinkUnverifiable)
    LinkUnverifiable  the latest link record cannot be read (E1): nothing is written, access stays denied, repair is
                      administrative
    NotPermitted      the signed-in account is not (any longer) a stored account of the needed role
"""
from __future__ import annotations

from datetime import datetime

from ..accounts import profile_card
from ..config import iso
from ..gmp.contracts.cycle import DeliveryStatus
from ..gmp.contracts.common import Recipient
from ..gmp.storage import load_cycle_state
from ..gmp.trusted import PrincipalError, principal_for_user
from ..store import Store
from .contracts import DoctorLinkOrigin, DoctorLinkStatus, DoctorPatientLinkRevision
from .storage import (LinkRecordError, LinkRevisionConflict, append_link, candidate_patient_ids, latest_link,
                      link_history)

USERS = "users"
ATTEMPTS = 2                                  # the first try + one retry from a fresh read (C3)
PENDING, ACTIVE, DECLINED, ENDED = (DoctorLinkStatus.PENDING, DoctorLinkStatus.ACTIVE, DoctorLinkStatus.DECLINED,
                                    DoctorLinkStatus.ENDED)


class LinkServiceError(Exception):
    pass


class LinkNotFound(LinkServiceError):
    """One answer for every 'not found / not yours / nothing to answer' case."""


class LinkConflict(LinkServiceError):
    def __init__(self, code: str = "revision_conflict"):
        self.code = code
        super().__init__(code)


class LinkUnverifiable(LinkConflict):
    """E1: the patient's latest link record is unreadable or of an unsupported version. Nothing is interpreted,
    skipped or written; the resolver grants no doctor; recovery is an administrative data repair."""

    def __init__(self):
        super().__init__("relationship_record_unverifiable")


class NotPermitted(LinkServiceError):
    pass


# ------------------------------------------------------------------------------------------ helpers
def _patient(store: Store, patient_id: str) -> dict | None:
    doc = store.get(USERS, patient_id)
    if not isinstance(doc, dict) or doc.get("role") != "patient" or doc.get("id", patient_id) != patient_id:
        return None
    return doc


def _doctor_principal(store: Store, user: dict):
    try:
        return principal_for_user(store, user, "doctor")
    except PrincipalError as e:
        raise NotPermitted("not a doctor account") from e


def _revision(previous, **fields) -> DoctorPatientLinkRevision:
    return DoctorPatientLinkRevision(revision=0 if previous is None else previous.revision + 1, **fields)


def _latest_or_unverifiable(store: Store, patient_id: str):
    """The latest revision for a WRITE decision; an unreadable one stops the operation (E1). Store errors propagate."""
    try:
        return latest_link(store, patient_id)
    except LinkRecordError as e:
        raise LinkUnverifiable() from e


def _readable_latest(store: Store, patient_id: str):
    """(readable, latest) for the doctor's lists: an unreadable record lists nothing for that patient (fail closed)."""
    try:
        return True, latest_link(store, patient_id)
    except LinkRecordError:
        return False, None


def _with_retry(attempt):
    """Run attempt() (which re-reads everything it decides on); a lost append race is retried once."""
    for _ in range(ATTEMPTS):
        try:
            return attempt()
        except LinkRevisionConflict:
            continue
    raise LinkConflict("revision_conflict")


def _request_started_at(store: Store, patient_id: str, doctor_id: str) -> str | None:
    """When the current request for this doctor was made: the newest pending revision for them (None: legacy). E6: an
    unreadable OLDER revision only blanks this informational value; the latest revision stays authoritative."""
    try:
        history = link_history(store, patient_id)
    except LinkRecordError:
        return None
    for link in reversed(history):
        if link.doctor_id != doctor_id:
            return None
        if link.status == PENDING:
            return iso(link.changed_at)
    return None


# ------------------------------------------------------------------------------------------ patient
def record_patient_selection(store: Store, patient_id: str, doctor_id: str, now: datetime):
    """Step 1 of PUT /patients/me/doctor, BEFORE users.doctor_id changes: make sure the latest revision is a request
    for this doctor. Nothing is written when it already is one - a pending request (also an incomplete one: retrying a
    selection never duplicates it), or an ACTIVE relationship while users.doctor_id already names this doctor (C6).
    An ACTIVE revision for this doctor while users.doctor_id names another doctor is a stale confirmation and is never
    reused: a new request is appended and the doctor must confirm again (E5)."""
    def attempt():
        patient = _patient(store, patient_id)
        if patient is None:
            raise LinkNotFound("not a patient account")
        latest = _latest_or_unverifiable(store, patient_id)
        selected = patient.get("doctor_id")
        if latest is not None and latest.doctor_id == doctor_id:
            if latest.status == PENDING or (latest.status == ACTIVE and selected == doctor_id):
                return latest
        new = _revision(latest, patient_id=patient_id, doctor_id=doctor_id, status=PENDING,
                        origin=DoctorLinkOrigin.PATIENT_SELECTION, changed_by_role="patient",
                        changed_by_id=patient_id, changed_at=now)
        return append_link(store, latest, new, users_doctor_id=selected)
    return _with_retry(attempt)


def require_consistent_selection(store: Store, patient_id: str, doctor_id: str) -> None:
    """Step 3, AFTER users.doctor_id was set: both records must now name this doctor, with a pending request or an
    active relationship. Otherwise a concurrent selection interleaved: LinkConflict("selection_conflict") - never a
    successful answer. Nothing is written here; access is decided by the resolver alone (it grants nobody then)."""
    patient = _patient(store, patient_id)
    latest = _latest_or_unverifiable(store, patient_id)
    if (patient is None or patient.get("doctor_id") != doctor_id or latest is None or latest.doctor_id != doctor_id
            or latest.status not in (PENDING, ACTIVE)):
        raise LinkConflict("selection_conflict")


def withdraw_patient_selection(store: Store, patient_id: str, now: datetime) -> bool:
    """DELETE /patients/me/doctor: ends the pending request or active relationship with the selected doctor (also a
    legacy request). users.doctor_id is NEVER changed (A3). Returns whether a revision was written (idempotent)."""
    def attempt():
        patient = _patient(store, patient_id)
        doctor_id = patient.get("doctor_id") if patient else None
        if not isinstance(doctor_id, str) or not doctor_id:
            return False
        latest = _latest_or_unverifiable(store, patient_id)
        if latest is None:                                  # the legacy request implied by users.doctor_id
            origin = DoctorLinkOrigin.LEGACY_SELECTION
        elif latest.doctor_id == doctor_id and latest.status in (PENDING, ACTIVE):
            origin = latest.origin
        else:                                               # nothing effective (ended / declined / mismatched)
            return False
        new = _revision(latest, patient_id=patient_id, doctor_id=doctor_id, status=ENDED, origin=origin,
                        changed_by_role="patient", changed_by_id=patient_id, changed_at=now)
        append_link(store, latest, new, users_doctor_id=doctor_id)
        return True
    return _with_retry(attempt)


def patient_link_view(store: Store, patient_id: str) -> dict:
    """GET /patients/me/doctor-link (C2). U = users.doctor_id, L = the latest revision:
        L unreadable            relationship_unverifiable (no doctor card, no detail - E1)
        no L, no U              none
        no L, U                 awaiting_confirmation (a legacy selection: new selections always write L first)
        L, no U  /  L.doctor != U   selection_incomplete (users and links disagree: nobody has access)
        L.doctor == U           L.status"""
    blank = {"doctor": None, "status": "none", "origin": None, "requested_at": None, "responded_at": None}
    patient = _patient(store, patient_id) or {}
    doctor_id = patient.get("doctor_id")
    try:
        latest = latest_link(store, patient_id)
    except LinkRecordError:
        return {**blank, "status": "relationship_unverifiable"}
    has_doctor = isinstance(doctor_id, str) and bool(doctor_id)
    doctor = store.get(USERS, doctor_id) if has_doctor else None
    card = profile_card(doctor) if isinstance(doctor, dict) and doctor.get("role") == "doctor" else None
    view = {**blank, "doctor": card}
    if latest is None:
        if not has_doctor:
            return blank
        return {**view, "status": "awaiting_confirmation", "origin": DoctorLinkOrigin.LEGACY_SELECTION.value}
    if not has_doctor or latest.doctor_id != doctor_id:     # users and links disagree: nobody has access
        return {**view, "status": "selection_incomplete"}
    return {**view, "status": latest.status.value, "origin": latest.origin.value,
            "requested_at": _request_started_at(store, patient_id, doctor_id),
            "responded_at": None if latest.status == PENDING else iso(latest.changed_at)}


# ------------------------------------------------------------------------------------------ doctor
def pending_requests(store: Store, user: dict) -> list[dict]:
    """GET /doctor/patient-requests - exactly request_ref, patient_id, full_name, origin, requested_at (B1)."""
    me = _doctor_principal(store, user).principal_id
    out = []
    for pid in candidate_patient_ids(store, me, PENDING):
        patient = _patient(store, pid)
        _, latest = _readable_latest(store, pid)
        if (patient is None or patient.get("doctor_id") != me or latest is None or latest.status != PENDING
                or latest.doctor_id != me):
            continue
        out.append({"request_ref": f"pending:{pid}:{latest.revision}", "patient_id": pid,
                    "full_name": patient.get("full_name"), "origin": latest.origin.value,
                    "requested_at": iso(latest.changed_at)})
    for doc in store.query(USERS, [("doctor_id", "==", me)]):
        pid = doc.get("id")
        if doc.get("role") != "patient" or not isinstance(pid, str):
            continue
        readable, latest = _readable_latest(store, pid)
        if not readable or latest is not None:              # only a patient with NO revision is a legacy request
            continue
        out.append({"request_ref": f"legacy:{pid}", "patient_id": pid, "full_name": doc.get("full_name"),
                    "origin": DoctorLinkOrigin.LEGACY_SELECTION.value, "requested_at": None})
    return sorted(out, key=lambda r: (r["requested_at"] is None, r["requested_at"] or "", r["patient_id"]))


def _answerable(store: Store, me: str, patient_id: str):
    """(patient, latest) when this doctor may answer the patient's request; LinkNotFound otherwise."""
    patient = _patient(store, patient_id)
    if patient is None or patient.get("doctor_id") != me:
        raise LinkNotFound("not this doctor's request")
    return patient, _latest_or_unverifiable(store, patient_id)     # E2: only the selected doctor learns of it


def _escalation_counts(store: Store, patient_id: str) -> tuple[int | None, int | None]:
    """B2: open escalations, and those whose doctor delivery is not 'sent'. Read AFTER the confirmation is stored and
    never written; (None, None) if the cycle state cannot be read (C8) - the confirmation stands either way."""
    try:
        state = load_cycle_state(store, patient_id)
    except Exception:                                        # noqa: BLE001 - counts are informational only
        return None, None
    if state is None:
        return 0, 0
    undelivered = sum(1 for e in state.open_escalations
                      if not any(d.recipient == Recipient.DOCTOR and d.status == DeliveryStatus.SENT
                                 for d in e.deliveries))
    return len(state.open_escalations), undelivered


def confirm(store: Store, user: dict, patient_id: str, now: datetime) -> dict:
    me = _doctor_principal(store, user).principal_id

    def attempt():
        patient, latest = _answerable(store, me, patient_id)
        if latest is not None and latest.doctor_id == me and latest.status == ACTIVE:
            return latest, False                                                 # C6: already confirmed
        if latest is None:
            origin = DoctorLinkOrigin.LEGACY_SELECTION
        elif latest.doctor_id == me and latest.status == PENDING:
            origin = latest.origin
        else:
            raise LinkNotFound("no request to answer")
        new = _revision(latest, patient_id=patient_id, doctor_id=me, status=ACTIVE, origin=origin,
                        changed_by_role="doctor", changed_by_id=me, changed_at=now)
        return append_link(store, latest, new, users_doctor_id=patient["doctor_id"]), True
    link, changed = _with_retry(attempt)
    open_count, undelivered = _escalation_counts(store, patient_id)
    return {"patient_id": patient_id, "status": link.status.value, "revision": link.revision,
            "origin": link.origin.value, "open_escalations": open_count, "undelivered_to_doctor": undelivered,
            "changed": changed}


def decline(store: Store, user: dict, patient_id: str, now: datetime) -> dict:
    me = _doctor_principal(store, user).principal_id

    def attempt():
        patient, latest = _answerable(store, me, patient_id)
        if latest is None:
            origin = DoctorLinkOrigin.LEGACY_SELECTION
        elif latest.doctor_id == me and latest.status == PENDING:
            origin = latest.origin
        else:
            raise LinkNotFound("no request to answer")
        new = _revision(latest, patient_id=patient_id, doctor_id=me, status=DECLINED, origin=origin,
                        changed_by_role="doctor", changed_by_id=me, changed_at=now)
        return append_link(store, latest, new, users_doctor_id=patient["doctor_id"])
    link = _with_retry(attempt)
    return {"patient_id": patient_id, "status": link.status.value, "revision": link.revision}


def end_by_doctor(store: Store, user: dict, patient_id: str, now: datetime) -> dict:
    me = _doctor_principal(store, user).principal_id

    def attempt():
        patient, latest = _answerable(store, me, patient_id)
        if latest is None or latest.doctor_id != me or latest.status != ACTIVE:
            raise LinkNotFound("no active relationship")
        new = _revision(latest, patient_id=patient_id, doctor_id=me, status=ENDED, origin=latest.origin,
                        changed_by_role="doctor", changed_by_id=me, changed_at=now)
        return append_link(store, latest, new, users_doctor_id=patient["doctor_id"])
    link = _with_retry(attempt)
    return {"patient_id": patient_id, "status": link.status.value, "revision": link.revision}


def confirmed_patients(store: Store, user: dict) -> list[dict]:
    """GET /doctor/patients - confirmed (and still selected) patients only: patient_id, full_name, confirmed_at (C9)."""
    me = _doctor_principal(store, user).principal_id
    out = []
    for pid in candidate_patient_ids(store, me, ACTIVE):
        patient = _patient(store, pid)
        _, latest = _readable_latest(store, pid)
        if (patient is None or patient.get("doctor_id") != me or latest is None or latest.status != ACTIVE
                or latest.doctor_id != me):
            continue
        out.append({"patient_id": pid, "full_name": patient.get("full_name"), "confirmed_at": iso(latest.changed_at)})
    return sorted(out, key=lambda r: ((r["full_name"] or "").lower(), r["patient_id"]))
