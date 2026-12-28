"""NUTRITIONAL / GENERATION POLICY PROPOSAL (production-readiness workstream 3).

A GenerationPolicy has no defaults: every portion limit, variety rule, preservation rule, eligibility rule and
condition / medication rule is a clinical or product decision. This module holds the PROPOSAL: one entry per policy
setting (P01-P22, the same IDs as the Doctor Approval Package, Section D) with its value LEFT EMPTY until decided.

    proposal = candidate_policy_proposal()                   every clinical value is None ("awaiting_decision")
    missing = undecided(proposal)                             the settings still needing a decision
    policy = to_generation_policy(proposal)                   raises PolicyNotReady unless EVERY setting is decided
                                                              and the proposal carries a recorded approval

Even a converted policy is NOT production-active: the engine accepts a production policy only when its id, version
and SHA-256 are registered in policy.PRODUCTION_POLICIES (empty) - a separate engineering step after approval.
Nothing here contains a nutritional target: targets are patient-specific, entered and approved per patient (D2/D4).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from .contracts import ID, SEMVER, Contract, DataUse
from .policy import GenerationPolicy, PolicyApproval


class PolicyItem(Contract):
    item_id: str = Field(pattern=r"^P\d{2}$")
    setting: str = Field(min_length=3, max_length=60)
    kind: Literal["clinical", "product", "technical", "text"]
    value: Any = None
    status: Literal["awaiting_decision", "proposed_technical", "decided"] = "awaiting_decision"
    decided_by: str | None = Field(None, pattern=ID)
    decided_at: str | None = Field(None, max_length=40)
    note: str = Field("", max_length=400)

    @model_validator(mode="after")
    def _v(self):
        if self.status == "decided" and (self.value is None or not self.decided_by or not self.decided_at):
            raise ValueError(f"{self.item_id}: a decided setting has a value and names who decided it and when")
        if self.status == "awaiting_decision" and self.value is not None:
            raise ValueError(f"{self.item_id}: an undecided setting carries no value")
        if self.status == "proposed_technical" and self.kind != "technical":
            raise ValueError(f"{self.item_id}: only technical settings may carry an engineering proposal")
        return self


class PolicyProposal(Contract):
    schema_version: Literal["1.0.0"] = "1.0.0"
    policy_id: str = Field(pattern=ID)
    version: str = Field(pattern=SEMVER)
    data_use: DataUse
    status: Literal["candidate", "approved"] = "candidate"
    approved_by: str | None = Field(None, pattern=ID)
    approved_at: datetime | None = None
    approval_reference: str | None = Field(None, max_length=200)
    items: tuple[PolicyItem, ...]

    @model_validator(mode="after")
    def _v(self):
        ids = [i.item_id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("one entry per policy item")
        if self.status == "approved" and not (self.approved_by and self.approved_at and self.approval_reference):
            raise ValueError("an approved proposal records who approved it, when and the reference")
        return self

    def item(self, setting: str) -> PolicyItem:
        return next(i for i in self.items if i.setting == setting)


# (id, setting, kind, note) - the same items as the Doctor Approval Package, Section D
ITEMS = [
    ("P01", "portion.min_scale", "clinical", "smallest portion of a new meal (fraction of the reference amounts)"),
    ("P02", "portion.max_scale", "clinical", "largest portion of a new meal (multiple of the reference amounts)"),
    ("P03", "portion.scale_step", "clinical", "step between permitted portion sizes"),
    ("P04", "portion.amount_step", "clinical", "rounding of every amount (g / ml)"),
    ("P05", "portion.min_adjustment", "clinical", "smallest change to one item of a patient's own meal"),
    ("P06", "portion.max_adjustment", "clinical", "largest change to one item of a patient's own meal"),
    ("P07", "variety.window_days", "product", "window in which repeats are counted"),
    ("P08", "variety.max_uses_in_window", "product", "how often one meal may appear in the window"),
    ("P09", "preservation.enabled", "product", "keep the patient's own confirmed meals when they fit"),
    ("P10", "preservation.accept_estimated_portions", "clinical", "may photo-estimated / typed portions be kept"),
    ("P11", "preservation.max_history_meals_per_type", "product", "recent meals considered per meal type"),
    ("P12", "eligible_diabetes_types", "clinical", "which diabetes types may receive a plan"),
    ("P13", "required_patient_fields", "clinical", "patient data required before a plan"),
    ("P14", "require_known_conditions", "clinical", "must medical conditions be known"),
    ("P15", "condition_rules", "clinical", "per condition: plan normally or block"),
    ("P16", "require_known_medications", "clinical", "must medications be known"),
    ("P17", "medication_rule", "clinical", "what to do with active medications"),
    ("P18", "require_known_restrictions", "clinical", "must dietary restrictions be known"),
    ("P19", "allow_ambiguous_basis", "clinical", "may foods with an ambiguous measurement basis be used"),
    ("P20", "max_candidates_per_slot", "technical", "portion variants tried per template (search breadth)"),
    ("P21", "max_search_steps", "technical", "upper limit of the plan search"),
    ("P22", "disclaimers", "text", "text shown with every plan (screened)"),
]
# Engineering proposals for the two TECHNICAL settings only (search effort; no clinical meaning). They are the values
# the engine has been tested with; the doctor / project lead still confirms them.
TECHNICAL = {"max_candidates_per_slot": 8, "max_search_steps": 200_000}


class PolicyNotReady(ValueError):
    pass


def candidate_policy_proposal(*, policy_id: str = "gmp-generation-policy", version: str = "1.0.0") -> PolicyProposal:
    items = []
    for iid, setting, kind, note in ITEMS:
        if setting in TECHNICAL:
            items.append(PolicyItem(item_id=iid, setting=setting, kind=kind, value=TECHNICAL[setting],
                                    status="proposed_technical", note=note + " - engineering proposal, to confirm"))
        else:
            items.append(PolicyItem(item_id=iid, setting=setting, kind=kind, note=note))
    return PolicyProposal(policy_id=policy_id, version=version, data_use="production", items=tuple(items))


def undecided(p: PolicyProposal) -> list[str]:
    return [f"{i.item_id} {i.setting}" for i in p.items if i.status != "decided"]


def to_generation_policy(p: PolicyProposal) -> GenerationPolicy:
    """Build the engine policy ONLY from a fully decided and approved proposal (never from proposals or defaults)."""
    missing = undecided(p)
    if missing:
        raise PolicyNotReady("settings not decided: " + ", ".join(missing))
    if p.status != "approved":
        raise PolicyNotReady("the proposal is not approved")
    v = {i.setting: i.value for i in p.items}
    return GenerationPolicy(
        policy_id=p.policy_id, version=p.version, data_use=p.data_use,
        approval=PolicyApproval(status="approved" if p.data_use == "production" else "synthetic_test",
                                approved_by=p.approved_by, approved_at=p.approved_at,
                                reference=p.approval_reference),
        portion={k.split(".")[1]: v[k] for k in v if k.startswith("portion.")},
        variety={k.split(".")[1]: v[k] for k in v if k.startswith("variety.")},
        preservation={k.split(".")[1]: v[k] for k in v if k.startswith("preservation.")},
        eligible_diabetes_types=tuple(v["eligible_diabetes_types"]),
        required_patient_fields=tuple(v["required_patient_fields"]),
        require_known_conditions=v["require_known_conditions"], condition_rules=v["condition_rules"],
        require_known_medications=v["require_known_medications"], medication_rule=v["medication_rule"],
        require_known_restrictions=v["require_known_restrictions"], allow_ambiguous_basis=v["allow_ambiguous_basis"],
        max_candidates_per_slot=v["max_candidates_per_slot"], max_search_steps=v["max_search_steps"],
        disclaimers=tuple(v["disclaimers"]))
