"""RECORDING REVIEW DECISIONS (versioning + audit history for the policy proposal and the category matrix).

The doctor's decisions are captured in a decision file and APPLIED here to produce the NEXT VERSION of the document,
with an audit entry per changed item. This module records decisions; it never makes, defaults or approves one:

    new, history = apply_policy_decisions(proposal, decisions)       decisions: [{"item_id", "value", "decided_by",
                                                                                   "decided_at", "note"}]
    new, history = apply_matrix_decisions(matrix, decisions)          decisions: [{"slot_category", "meal_category",
                                                                                   "decision", "reason",
                                                                                   "decided_by", "decided_at"}]
    approved = approve_document(doc, approved_by=..., approved_at=..., reference=...)   (separate, explicit step)

Rules
* every decision names who decided and when; production decisions may not come from "test-" identities;
* a PRODUCTION decision or approval is accepted only from a reviewer registered in
  catalogue_review.CATALOGUE_REVIEWERS (the same registry as the food reviews; EMPTY until the project lead registers
  the clinical approver, GOV-1) - so until then every real decision is refused, never recorded under an invented name;
* an approval needs a written reference (decision document / meeting record);
* every PRODUCTION decision cites its evidence (e.g. the signed decision form and its item: "form 2027-01-10 E-2
  P07"), stored in the audit entry; decision dates must be real ISO dates, never in the future; one item may be
  decided only once per batch (no silent "last one wins");
* a decision can only fill an undecided / proposed item or change a decided one with a new audit entry (never
  silently); the version number is bumped (minor) on every applied change;
* a document is approved only by an explicit approve_document call, and only when nothing is left undecided
  (policy) - an approved document cannot be edited (a change starts a new candidate version).
"""
from __future__ import annotations

from datetime import datetime

from pydantic import Field

from .category_rules import CategoryRuleMatrix
from .contracts import ID, TEST_PREFIX, Contract
from .policy import PolicyApproval
from .policy_proposal import PolicyProposal, undecided


class DecisionRefused(ValueError):
    pass


class AuditEntry(Contract):
    document: str
    from_version: str
    to_version: str
    item: str
    old: object = None
    new: object = None
    decided_by: str = Field(pattern=ID)
    decided_at: str = Field(min_length=10, max_length=40)
    note: str = Field("", max_length=400)
    evidence: str = Field("", max_length=200)


def _bump(v: str) -> str:
    major, minor, patch = (int(x) for x in v.split("."))
    return f"{major}.{minor + 1}.0"


def _check_identity(who: str, data_use: str):
    if not who:
        raise DecisionRefused("a decision names who made it")
    if data_use == "production" and who.startswith(TEST_PREFIX):
        raise DecisionRefused("production decisions cannot come from test identities")
    if data_use == "production":
        from .catalogue_review import reviewer_problem      # one registry for every clinical decision
        problem = reviewer_problem(who, data_use)
        if problem:
            raise DecisionRefused(problem)


def _check_record(d: dict, data_use: str) -> str:
    """Date and evidence of one decision; returns the evidence text."""
    raw = d.get("decided_at")
    try:
        when = datetime.fromisoformat(str(raw))
    except ValueError:
        raise DecisionRefused(f"decided_at {raw!r} is not an ISO date") from None
    now = datetime.now(when.tzinfo) if when.tzinfo else datetime.now()
    if when > now:
        raise DecisionRefused(f"decided_at {raw!r} lies in the future")
    evidence = str(d.get("evidence") or "").strip()
    if data_use == "production" and len(evidence) < 3:
        raise DecisionRefused("a production decision cites its evidence (signed decision form and item)")
    return evidence


def _no_duplicates(keys: list) -> None:
    seen = set()
    for k in keys:
        if k in seen:
            raise DecisionRefused(f"{k} is decided twice in one batch")
        seen.add(k)


def apply_policy_decisions(p: PolicyProposal, decisions: list[dict]) -> tuple[PolicyProposal, list[AuditEntry]]:
    if p.status == "approved":
        raise DecisionRefused("an approved proposal cannot be edited; start a new candidate version")
    items = {i.item_id: i for i in p.items}
    to_version = _bump(p.version)
    history = []
    _no_duplicates([d.get("item_id") for d in decisions])
    for d in decisions:
        iid = d.get("item_id")
        if iid not in items:
            raise DecisionRefused(f"unknown policy item {iid!r}")
        if d.get("value") is None:
            raise DecisionRefused(f"{iid}: a decision carries a value (leave the item out to keep it undecided)")
        _check_identity(d.get("decided_by", ""), p.data_use)
        evidence = _check_record(d, p.data_use)
        old = items[iid]
        items[iid] = old.model_copy(update={"value": d["value"], "status": "decided", "decided_by": d["decided_by"],
                                            "decided_at": d["decided_at"], "note": d.get("note", old.note)})
        type(old).model_validate(items[iid].model_dump())                  # re-validate the decided item
        history.append(AuditEntry(document=p.policy_id, from_version=p.version, to_version=to_version, item=iid,
                                  old=old.value, new=d["value"], decided_by=d["decided_by"],
                                  decided_at=d["decided_at"], note=d.get("note", ""), evidence=evidence))
    if not history:
        return p, []
    new = PolicyProposal.model_validate({**p.model_dump(), "version": to_version,
                                         "items": [items[i.item_id].model_dump() for i in p.items]})
    return new, history


def apply_matrix_decisions(m: CategoryRuleMatrix, decisions: list[dict]) -> tuple[CategoryRuleMatrix,
                                                                                  list[AuditEntry]]:
    if m.status == "approved":
        raise DecisionRefused("an approved matrix cannot be edited; start a new candidate version")
    cells = {(e.slot_category, e.meal_category): e for e in m.entries}
    to_version = _bump(m.version)
    history = []
    _no_duplicates([(d.get("slot_category"), d.get("meal_category")) for d in decisions])
    for d in decisions:
        key = (d.get("slot_category"), d.get("meal_category"))
        if key not in cells:
            raise DecisionRefused(f"unknown matrix cell {key}")
        if cells[key].decision == "same_category":
            raise DecisionRefused(f"{key}: same-category cells follow the template categories, not the matrix")
        if d.get("decision") not in ("permitted", "prohibited", "undecided"):
            raise DecisionRefused(f"{key}: decision must be permitted, prohibited or undecided")
        _check_identity(d.get("decided_by", ""), m.data_use)
        evidence = _check_record(d, m.data_use)
        old = cells[key]
        cells[key] = old.model_copy(update={"decision": d["decision"], "reason": d.get("reason")})
        type(old).model_validate(cells[key].model_dump())                  # a decided cell needs its reason
        history.append(AuditEntry(document=m.matrix_id, from_version=m.version, to_version=to_version,
                                  item=f"{key[0]}<-{key[1]}", old=old.decision, new=d["decision"],
                                  decided_by=d["decided_by"], decided_at=d["decided_at"], note=d.get("reason") or "",
                                  evidence=evidence))
    if not history:
        return m, []
    new = CategoryRuleMatrix.model_validate({**m.model_dump(), "version": to_version,
                                             "entries": [cells[(e.slot_category, e.meal_category)].model_dump()
                                                         for e in m.entries]})
    return new, history


def approve_document(doc, *, approved_by: str, approved_at: datetime, reference: str):
    """The explicit approval step (recorded by the reviewer); refuses incomplete documents."""
    _check_identity(approved_by, doc.data_use)
    if not isinstance(reference, str) or len(reference.strip()) < 3:
        raise DecisionRefused("an approval names its written reference (decision document / meeting record)")
    if isinstance(doc, PolicyProposal):
        missing = undecided(doc)
        if missing:
            raise DecisionRefused("cannot approve: undecided settings " + ", ".join(missing))
        return PolicyProposal.model_validate({**doc.model_dump(), "status": "approved", "approved_by": approved_by,
                                              "approved_at": approved_at, "approval_reference": reference})
    if isinstance(doc, CategoryRuleMatrix):
        status = "synthetic_test" if doc.data_use == "synthetic_test" else "approved"
        return CategoryRuleMatrix.model_validate({**doc.model_dump(), "status": "approved", "approval": PolicyApproval(
            status=status, approved_by=approved_by, approved_at=approved_at, reference=reference).model_dump()})
    raise DecisionRefused("unsupported document")
