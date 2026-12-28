"""ALLERGEN EVIDENCE LAYER (production-readiness workstream 1). Source-attributed evidence about the 14 allergen groups
of Regulation (EU) No 1169/2011 Annex II for each catalogue food, kept SEPARATE from nutrition and from the food
review. Nothing here approves anything; it only says what the evidence supports.

Why it exists: the catalogue's food source (USDA FoodData Central Foundation Foods) publishes NO allergen data, and
no authoritative per-food allergen dataset exists for generic foods. Reliable statements must therefore come from a
documented evidence item with its own source and method, and every group without such evidence stays UNKNOWN.

    resolve(food_ref, evidence, sources, methods) -> FoodAllergenStatus      per group: present / may_contain /
                                                                              absent / unknown / conflict
    proposed_allergen_values(status) -> dict | None   the R1-scale values for catalogue_review.AllergenReview ONLY when
                                                      all 14 groups are resolved; never sets a review to "reviewed"
    evidence_problems(evidence_set, catalogue_refs) -> list[str]             validation (empty = consistent)

Statuses of one evidence item
    present         the food contains the allergen (or an ingredient derived from it)
    may_contain     possible cross-contamination stated by the source (precautionary labelling) - blocks
    absent          the source states the allergen is not an ingredient; cross-contact assessed separately
Resolution per group (fail closed; the order matters)
    1. any EFFECTIVE present + any EFFECTIVE absent from different evidence  -> conflict (blocks; listed for review)
    2. any effective present                                               -> present
    3. any effective may_contain                                           -> may_contain
    4. effective absent AND the cross-contact question is effectively answered "no" -> absent
    5. otherwise                                                            -> unknown (blocks for allergic patients)
"Effective" = the item's SOURCE and METHOD are both approved for that kind of statement. Presence statements may come
from candidate methods (a presence statement can only ever exclude a food - fail safe); ABSENCE and "no cross-contact"
need an APPROVED method. Missing evidence is never read as absence, and a food name alone is never evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import Field, model_validator

from .contracts import ID, SEMVER, AllergenCode, Contract, DataUse, sha256_of
from .text_screen import medication_problem

ALLERGEN_GROUPS: tuple[str, ...] = AllergenCode.__args__
EvidenceStatus = Literal["present", "may_contain", "absent"]
GroupStatus = Literal["present", "may_contain", "absent", "unknown", "conflict"]
ApprovalState = Literal["candidate", "reviewed", "approved", "rejected", "synthetic_test"]


class EvidenceSource(Contract):
    """Where a statement comes from. ``authority`` says what kind of source it is; ``supports`` which statements it can
    carry at all (e.g. a regulatory definition supports no per-food statement)."""
    source_id: str = Field(pattern=r"^[a-z0-9_.-]{3,60}$")
    name: str = Field(min_length=3, max_length=200)
    url: str | None = Field(None, max_length=300)
    licence: str = Field(min_length=2, max_length=120)
    authority: Literal["regulatory_definition", "national_food_database", "manufacturer_declaration",
                       "product_label", "documented_food_identity", "crowdsourced", "synthetic_test"]
    supports: tuple[EvidenceStatus, ...] = ()
    limitations: str = Field(min_length=3, max_length=600)
    approval: ApprovalState = "candidate"


class EvidenceMethod(Contract):
    """How a statement was made from a source (e.g. 'the USDA record documents a single unprocessed commodity')."""
    method_id: str = Field(pattern=r"^[a-z0-9_.-]{3,60}$")
    description: str = Field(min_length=10, max_length=600)
    statements: tuple[EvidenceStatus, ...] = Field(min_length=1)
    answers_cross_contact: bool = False
    approval: ApprovalState = "candidate"
    approved_by: str | None = Field(None, pattern=ID)
    approved_at: str | None = Field(None, max_length=40)

    @model_validator(mode="after")
    def _v(self):
        if self.approval == "approved" and not (self.approved_by and self.approved_at):
            raise ValueError("an approved method names who approved it and when")
        if self.approval != "approved" and (self.approved_by or self.approved_at):
            raise ValueError("only an approved method carries an approver")
        return self


class AllergenEvidence(Contract):
    evidence_id: str = Field(pattern=r"^AE-[A-Z0-9-]{3,60}$")
    food_ref: str = Field(min_length=3, max_length=40)
    allergen: AllergenCode
    status: EvidenceStatus
    cross_contact: Literal["not_assessed", "possible", "excluded"] = "not_assessed"
    source_id: str
    method_id: str
    reference: str = Field(min_length=5, max_length=400, description="what in the source supports the statement")
    recorded_by: str = Field(min_length=3, max_length=120)
    recorded_at: str = Field(min_length=10, max_length=40)

    @model_validator(mode="after")
    def _v(self):
        if self.status == "may_contain" and self.cross_contact == "excluded":
            raise ValueError("a may-contain statement cannot exclude cross-contact")
        if medication_problem(self.reference):
            raise ValueError("references must not contain medication language")
        return self


class AllergenEvidenceSet(Contract):
    schema_version: Literal["1.0.0"] = "1.0.0"
    evidence_set_id: str = Field(pattern=ID)
    version: str = Field(pattern=SEMVER)
    data_use: DataUse
    status: Literal["candidate", "reviewed", "approved"] = "candidate"
    sources: tuple[EvidenceSource, ...]
    methods: tuple[EvidenceMethod, ...]
    evidence: tuple[AllergenEvidence, ...] = ()
    notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _v(self):
        for what, ids in (("source", [s.source_id for s in self.sources]),
                          ("method", [m.method_id for m in self.methods]),
                          ("evidence", [e.evidence_id for e in self.evidence])):
            if len(ids) != len(set(ids)):
                raise ValueError(f"duplicate {what} id")
        if self.status == "approved" and any(m.approval == "candidate" for m in self.methods
                                             if any(e.method_id == m.method_id for e in self.evidence)):
            raise ValueError("an approved evidence set cannot rely on candidate methods")
        return self

    @property
    def sha256(self) -> str:
        return sha256_of(self)

    def source(self, sid: str) -> EvidenceSource | None:
        return next((s for s in self.sources if s.source_id == sid), None)

    def method(self, mid: str) -> EvidenceMethod | None:
        return next((m for m in self.methods if m.method_id == mid), None)

    def for_food(self, ref: str) -> tuple[AllergenEvidence, ...]:
        return tuple(e for e in self.evidence if e.food_ref == ref)


@dataclass(frozen=True)
class GroupResult:
    status: GroupStatus
    evidence_ids: tuple[str, ...] = ()
    pending: tuple[str, ...] = ()          # evidence that would decide it once its method / source is approved


@dataclass(frozen=True)
class FoodAllergenStatus:
    food_ref: str
    groups: dict[str, GroupResult] = field(default_factory=dict)

    def by_status(self, status: str) -> tuple[str, ...]:
        return tuple(g for g in ALLERGEN_GROUPS if self.groups[g].status == status)

    @property
    def complete(self) -> bool:
        """Every group is present / may_contain / absent (nothing unknown or in conflict)."""
        return all(self.groups[g].status in ("present", "may_contain", "absent") for g in ALLERGEN_GROUPS)


def _method_approved(met: EvidenceMethod, es: AllergenEvidenceSet) -> bool:
    """A method counts as approved for PRODUCTION data only when its approver is a registered reviewer (the same
    registry as every other clinical decision: catalogue_review.CATALOGUE_REVIEWERS, empty until GOV-1). A hand-edited
    'approved' with an unregistered name therefore never turns an unknown allergen into an absence."""
    if es.data_use == "synthetic_test":
        return met.approval in ("approved", "synthetic_test")
    if met.approval != "approved" or not met.approved_by:
        return False
    from .catalogue_review import reviewer_problem
    return reviewer_problem(met.approved_by, es.data_use) is None


def _effective(e: AllergenEvidence, es: AllergenEvidenceSet, *, statement: str) -> bool:
    src, met = es.source(e.source_id), es.method(e.method_id)
    if src is None or met is None or statement not in src.supports or statement not in met.statements:
        return False
    if src.approval == "rejected" or met.approval == "rejected":
        return False
    if statement in ("present", "may_contain"):    # these can only EXCLUDE a food: a candidate method is enough
        return True
    ok = ("approved", "synthetic_test") if es.data_use == "synthetic_test" else ("approved",)
    return src.approval in ok and _method_approved(met, es)


def _cross_contact_excluded(e: AllergenEvidence, es: AllergenEvidenceSet) -> bool:
    met = es.method(e.method_id)
    return e.cross_contact == "excluded" and met is not None and met.answers_cross_contact and _method_approved(met, es)


def resolve(food_ref: str, es: AllergenEvidenceSet) -> FoodAllergenStatus:
    items = es.for_food(food_ref)
    groups = {}
    for g in ALLERGEN_GROUPS:
        ev = [e for e in items if e.allergen == g]
        present = [e for e in ev if e.status == "present" and _effective(e, es, statement="present")]
        maybe = [e for e in ev if e not in present and (
            (e.status == "may_contain" and _effective(e, es, statement="may_contain")) or
            (e.cross_contact == "possible" and _effective(e, es, statement="may_contain")))]
        absent = [e for e in ev if e.status == "absent" and _effective(e, es, statement="absent")]
        pending = tuple(e.evidence_id for e in ev if e not in present + maybe + absent)
        if present and absent:
            groups[g] = GroupResult("conflict", tuple(e.evidence_id for e in present + absent), pending)
        elif present:
            groups[g] = GroupResult("present", tuple(e.evidence_id for e in present), pending)
        elif maybe:
            groups[g] = GroupResult("may_contain", tuple(e.evidence_id for e in maybe), pending)
        elif absent and all(_cross_contact_excluded(e, es) for e in absent):
            groups[g] = GroupResult("absent", tuple(e.evidence_id for e in absent), pending)
        else:
            groups[g] = GroupResult("unknown", (), pending)
    return FoodAllergenStatus(food_ref, groups)


R1 = {"present": "contains", "may_contain": "may_contain", "absent": "does_not_contain"}


def proposed_allergen_values(status: FoodAllergenStatus) -> dict[str, str] | None:
    """R1-scale values (catalogue_review.AllergenReview.values) when EVERY group is resolved; None otherwise. A conflict
    or unknown group can never be turned into a value here (the food review stays 'unreviewed' - fail closed)."""
    if not status.complete:
        return None
    return {g: R1[status.groups[g].status] for g in ALLERGEN_GROUPS}


def blocking_groups(status: FoodAllergenStatus) -> tuple[str, ...]:
    """Groups that block the food for a patient allergic to them: everything except an effective 'absent'."""
    return tuple(g for g in ALLERGEN_GROUPS if status.groups[g].status != "absent")


def evidence_problems(es: AllergenEvidenceSet, catalogue_refs: set[str] | None = None) -> list[str]:
    out = []
    for e in es.evidence:
        if es.source(e.source_id) is None:
            out.append(f"{e.evidence_id}: unknown source {e.source_id}")
        elif e.status not in es.source(e.source_id).supports:
            out.append(f"{e.evidence_id}: source {e.source_id} cannot support a '{e.status}' statement")
        m = es.method(e.method_id)
        if m is None:
            out.append(f"{e.evidence_id}: unknown method {e.method_id}")
        elif e.status not in m.statements:
            out.append(f"{e.evidence_id}: method {e.method_id} does not make '{e.status}' statements")
        elif e.cross_contact == "excluded" and not m.answers_cross_contact:
            out.append(f"{e.evidence_id}: method {e.method_id} cannot exclude cross-contact")
        if catalogue_refs is not None and e.food_ref not in catalogue_refs:
            out.append(f"{e.evidence_id}: food {e.food_ref} is not in the catalogue")
        src = es.source(e.source_id)
        if src is not None and src.authority in ("regulatory_definition", "crowdsourced") and e.status == "absent":
            out.append(f"{e.evidence_id}: a {src.authority} source is never evidence of absence")
    seen = {}
    for e in es.evidence:
        key = (e.food_ref, e.allergen, e.source_id, e.method_id)
        if key in seen and seen[key] != e.status:
            out.append(f"{e.evidence_id}: contradicts {key} from the same source and method")
        seen.setdefault(key, e.status)
    return sorted(set(out))


def conflicts(es: AllergenEvidenceSet) -> list[tuple[str, str]]:
    """(food_ref, group) pairs where ANY two statements disagree (present / may_contain vs absent), approved or not -
    every disagreement is listed for review; resolve() additionally blocks effective ones."""
    out = []
    for ref in sorted({e.food_ref for e in es.evidence}):
        for g in ALLERGEN_GROUPS:
            st = {e.status for e in es.for_food(ref) if e.allergen == g}
            if "absent" in st and st & {"present", "may_contain"}:
                out.append((ref, g))
    return out
