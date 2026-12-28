"""Doctor-patient link contract - relationship family, version 1.0.0 (M2.2; decisions D6, A3, A4, A8).

One stored record per change: doctor_patient_links/<patient_id>_<revision:08d>, append-only. The LATEST revision of a
patient is the relationship. A doctor has access only while that latest revision is ACTIVE for exactly the doctor in
users/<patient>.doctor_id (checked by app.gmp.trusted.resolve_care_team) - nothing here grants access by itself.

Who may write what (validate_link_transition, checked before every write):
    pending    the PATIENT, after selecting this doctor (users.doctor_id already points to them). Starts a request when
               there is no revision yet, the previous revision is for another doctor, or the previous request for this
               doctor was declined or ended. Never written over a pending / active revision for the same doctor.
    active     ONLY that doctor: confirms the pending request, or - with no revision at all - the legacy request
    declined   implied by users.doctor_id (origin legacy_selection, revision 0). Never written by the patient.
    ended      the patient (withdraws a pending request or ends an active relationship) or the doctor (ends an active
               relationship). A legacy request may also be ended by the patient (revision 0).
Every revision: revision = previous + 1 (0 when none), same patient, and doctor_id == users.doctor_id at write time.
"""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

RELATIONSHIP_CONTRACT_VERSION = "1.0.0"


class DoctorLinkStatus(str, Enum):
    PENDING = "pending"
    ACTIVE = "active"
    DECLINED = "declined"
    ENDED = "ended"


class DoctorLinkOrigin(str, Enum):
    PATIENT_SELECTION = "patient_selection"     # the patient selected the doctor after M2.2
    LEGACY_SELECTION = "legacy_selection"       # users.doctor_id set before M2.2; the request is derived, never assumed


class InvalidLinkTransition(ValueError):
    """The new revision is not a permitted change of the patient's latest revision."""

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


def _valid_id(value: str) -> str:
    """Stored account ids: any non-blank string, like the users records they name. (Request path values are checked
    separately and strictly by the routers: 1-128 characters, no control characters.)"""
    if not value or not value.strip():
        raise ValueError("must be a non-blank account id")
    return value


def _exact_int_revision(value):
    """M2.2 correction (§7): the revision must ALREADY be an exact int - checked BEFORE any conversion. A string such
    as "0" would otherwise be coerced to 0 (and SQLite orders text above every integer, so a corrupted record could
    become the 'latest' one); bool, float and every other type are rejected too. A stored record that fails this is
    unreadable (storage.LinkRecordError) and is handled fail closed: no doctor, status relationship_unverifiable."""
    if type(value) is not int:
        raise ValueError(f"revision must be an integer, got {type(value).__name__}")
    return value


class DoctorPatientLinkRevision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_version: str = RELATIONSHIP_CONTRACT_VERSION
    patient_id: str
    doctor_id: str
    revision: int = Field(ge=0)
    status: DoctorLinkStatus
    origin: DoctorLinkOrigin
    changed_by_role: Literal["patient", "doctor"]
    changed_by_id: str
    changed_at: AwareDatetime

    _ids = field_validator("patient_id", "doctor_id", "changed_by_id")(_valid_id)
    _revision_type = field_validator("revision", mode="before")(_exact_int_revision)

    @model_validator(mode="after")
    def _consistent(self):
        if self.contract_version != RELATIONSHIP_CONTRACT_VERSION:
            raise ValueError(f"contract_version must be {RELATIONSHIP_CONTRACT_VERSION!r}")
        if type(self.revision) is not int:
            raise ValueError("revision must be exactly an int")
        if self.patient_id == self.doctor_id:
            raise ValueError("a patient cannot be their own doctor")
        expected_actor = self.patient_id if self.changed_by_role == "patient" else self.doctor_id
        if self.changed_by_id != expected_actor:
            raise ValueError(f"changed_by_id must be the {self.changed_by_role} of this link")
        allowed_roles = {DoctorLinkStatus.PENDING: {"patient"}, DoctorLinkStatus.ACTIVE: {"doctor"},
                         DoctorLinkStatus.DECLINED: {"doctor"}, DoctorLinkStatus.ENDED: {"patient", "doctor"}}
        if self.changed_by_role not in allowed_roles[self.status]:
            raise ValueError(f"a {self.status.value} revision cannot be written by the {self.changed_by_role}")
        if self.status == DoctorLinkStatus.PENDING and self.origin != DoctorLinkOrigin.PATIENT_SELECTION:
            raise ValueError("a pending revision is always a patient selection")
        return self


def validate_link_transition(previous: DoctorPatientLinkRevision | None, new: DoctorPatientLinkRevision, *,
                             users_doctor_id) -> None:
    """Raise InvalidLinkTransition unless `new` is a permitted successor of `previous` (the patient's latest revision,
    None when there is none) while users/<patient>.doctor_id is `users_doctor_id`.

    M2.2 correction (E3): a PENDING request is written BEFORE users.doctor_id changes (request first, then selection),
    so a pending revision is not tied to users.doctor_id. That cannot grant access: pending never counts, and ACTIVE /
    DECLINED / ENDED keep the users.doctor_id check - a doctor can only answer, or anyone end, the CURRENT selection.
    E5: a pending request over an ACTIVE revision of the same doctor is permitted only while users.doctor_id names
    another doctor (a stale confirmation is never reused: the doctor must confirm again)."""
    p: list[str] = []
    if type(new) is not DoctorPatientLinkRevision or (previous is not None
                                                      and type(previous) is not DoctorPatientLinkRevision):
        raise InvalidLinkTransition(["revisions must be DoctorPatientLinkRevision instances"])
    if previous is not None and previous.patient_id != new.patient_id:
        p.append("patient_id: a revision continues the same patient's links")
    expected_revision = 0 if previous is None else previous.revision + 1
    if new.revision != expected_revision:
        p.append(f"revision: must be {expected_revision}, got {new.revision}")
    status = new.status
    selected = type(users_doctor_id) is str and new.doctor_id == users_doctor_id
    if status != DoctorLinkStatus.PENDING and not selected:
        p.append("doctor_id: must be the doctor the patient currently selects (users.doctor_id)")
    same_doctor = previous is not None and previous.doctor_id == new.doctor_id
    prev_status = previous.status if previous is not None else None

    if status == DoctorLinkStatus.PENDING:
        if same_doctor and prev_status == DoctorLinkStatus.PENDING:
            p.append("pending: this doctor already has a pending request")
        elif same_doctor and prev_status == DoctorLinkStatus.ACTIVE and selected:
            p.append("pending: this doctor already has an active relationship with the current selection")
    elif status in (DoctorLinkStatus.ACTIVE, DoctorLinkStatus.DECLINED):
        if previous is None:
            if new.origin != DoctorLinkOrigin.LEGACY_SELECTION:
                p.append("origin: answering a request without any revision is answering the legacy request")
        elif not (same_doctor and prev_status == DoctorLinkStatus.PENDING):
            p.append(f"{status.value}: only a pending request for this doctor can be answered")
        elif new.origin != previous.origin:
            p.append("origin: the answer keeps the origin of the request")
    elif status == DoctorLinkStatus.ENDED:
        if previous is None:
            if new.changed_by_role != "patient" or new.origin != DoctorLinkOrigin.LEGACY_SELECTION:
                p.append("ended: without any revision only the patient can end the legacy request")
        elif not same_doctor:
            p.append("ended: only the current link's doctor relationship can be ended")
        elif new.changed_by_role == "doctor" and prev_status != DoctorLinkStatus.ACTIVE:
            p.append("ended: a doctor can end only an active relationship")
        elif new.changed_by_role == "patient" and prev_status not in (DoctorLinkStatus.PENDING,
                                                                       DoctorLinkStatus.ACTIVE):
            p.append("ended: the patient can end only a pending request or an active relationship")
        elif new.origin != previous.origin:
            p.append("origin: ending keeps the origin of the request")
    if p:
        raise InvalidLinkTransition(p)
