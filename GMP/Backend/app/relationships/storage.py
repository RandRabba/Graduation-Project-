"""Doctor-patient link storage (M2.2): APPEND-ONLY revisions in doctor_patient_links/<patient_id>_<revision:08d>.

The only module that writes this collection (tests/test_m22_doctor_links.py checks it). A revision is written with
Store.create, so of two concurrent writers of the same revision exactly one succeeds (the other gets
LinkRevisionConflict and must re-read and decide again). Nothing is ever updated or deleted.

Reading is strict: an unknown contract_version, a document that is not a valid revision, or a document whose content
does not match its id raises LinkRecordError. Callers that decide ACCESS (app.gmp.trusted.resolve_care_team) treat that
as "not confirmed" (fail closed); store availability errors are never converted and always propagate.
"""
from __future__ import annotations

from pydantic import ValidationError

from ..config import iso
from ..store import AlreadyExists, Store
from .contracts import (RELATIONSHIP_CONTRACT_VERSION, DoctorLinkStatus, DoctorPatientLinkRevision,
                        validate_link_transition)

LINKS = "doctor_patient_links"


class LinkRecordError(Exception):
    """A stored link document cannot be read as a valid revision (unknown version, invalid content, id mismatch)."""


class LinkRevisionConflict(Exception):
    """Another writer stored this revision first. Re-read the latest revision and decide again; never overwrite."""


def link_doc_id(patient_id: str, revision: int) -> str:
    return f"{patient_id}_{revision:08d}"


def _load(doc: dict) -> DoctorPatientLinkRevision:
    if not isinstance(doc, dict):
        raise LinkRecordError("not a document")
    data = {k: v for k, v in doc.items() if k != "id"}
    if data.get("contract_version") != RELATIONSHIP_CONTRACT_VERSION:
        raise LinkRecordError(f"unsupported contract_version {data.get('contract_version')!r}")
    try:
        link = DoctorPatientLinkRevision.model_validate(data)
    except ValidationError as e:
        raise LinkRecordError("not a valid doctor-patient link revision") from e
    if doc.get("id") != link_doc_id(link.patient_id, link.revision):
        raise LinkRecordError("the document id does not match its patient and revision")
    return link


def _payload(link: DoctorPatientLinkRevision) -> dict:
    data = link.model_dump(mode="json")
    data["changed_at"] = iso(link.changed_at)             # one UTC format: text order == time order
    return data


def latest_link(store: Store, patient_id: str) -> DoctorPatientLinkRevision | None:
    """The patient's latest revision, or None if there is none. LinkRecordError if it cannot be read."""
    docs = store.query(LINKS, [("patient_id", "==", patient_id)], order_by="revision", descending=True, limit=1)
    if not docs:
        return None
    link = _load(docs[0])
    if link.patient_id != patient_id:
        raise LinkRecordError("the latest revision belongs to another patient")
    return link


def link_history(store: Store, patient_id: str) -> list[DoctorPatientLinkRevision]:
    """Every revision of the patient, oldest first."""
    docs = store.query(LINKS, [("patient_id", "==", patient_id)], order_by="revision", descending=True)
    return [_load(d) for d in reversed(docs)]


def candidate_patient_ids(store: Store, doctor_id: str, status: DoctorLinkStatus) -> list[str]:
    """Patients with ANY revision of this doctor and status - candidates only: the caller must check that it is the
    latest revision (latest_link) before using it."""
    docs = store.query(LINKS, [("doctor_id", "==", doctor_id), ("status", "==", status.value)])
    return sorted({d.get("patient_id") for d in docs if isinstance(d.get("patient_id"), str)})


def append_link(store: Store, previous: DoctorPatientLinkRevision | None, new: DoctorPatientLinkRevision, *,
                users_doctor_id) -> DoctorPatientLinkRevision:
    """Validate the transition, then create revision `new.revision` (atomic). LinkRevisionConflict if it exists."""
    validate_link_transition(previous, new, users_doctor_id=users_doctor_id)
    try:
        store.create(LINKS, link_doc_id(new.patient_id, new.revision), _payload(new))
    except AlreadyExists as e:
        raise LinkRevisionConflict(f"revision {new.revision} of patient {new.patient_id} already exists") from e
    return new
