"""PRODUCT-LABEL ALLERGEN IMPORT (production-readiness, allergen infrastructure). Turns label / manufacturer
declarations captured by a person into AllergenEvidence items. No label data exist yet (external dependency); this
module only defines the capture format, its validation and the conversion - it never creates a statement that is
not on the label.

Capture format (JSON list; one entry per captured product label, see data/allergen_evidence/LABEL_CAPTURE_TEMPLATE.json)
    {"capture_id": "LBL-0001", "food_ref": "usda_fdc:2758994", "product": "<name as on the label>",
     "brand": "...", "label_version": "<pack / batch / date as printed>", "captured_by": "<person>",
     "captured_at": "YYYY-MM-DD", "photo_reference": "<where the label photo is kept>",
     "contains": ["cereals_containing_gluten", ...],         # allergens EMPHASISED in the ingredient list
     "may_contain": ["sesame", ...],                          # precautionary ("may contain") statement
     "free_from": [],                                         # ONLY an explicit "free from X" claim on the pack
     "ingredients_text": "<verbatim ingredient list>"}

Conversion rules (fail closed)
    contains     -> status present
    may_contain  -> status may_contain
    free_from    -> status absent, cross-contact "excluded" (an explicit free-from claim covers cross-contact)
    every other Annex II group -> status absent with cross-contact NOT ASSESSED: a label lists allergenic
                    INGREDIENTS, so a group not mentioned is not an ingredient, but precautionary labelling is
                    voluntary - the group therefore stays UNKNOWN in resolution (allergen_evidence.resolve)
Method "label-declaration-v1" is a CANDIDATE: its absence statements become effective only after approval.
A food may have several captures; contradictions between captures are reported (allergen_evidence.conflicts).
"""
from __future__ import annotations

import re

from pydantic import Field, model_validator

from .allergen_evidence import ALLERGEN_GROUPS, AllergenEvidence, EvidenceMethod
from .contracts import AllergenCode, Contract

LABEL_SOURCE_ID = "product-label"
LABEL_METHOD = EvidenceMethod(
    method_id="label-declaration-v1", statements=("present", "may_contain", "absent"), answers_cross_contact=True,
    description="CANDIDATE: allergens emphasised in the ingredient list are present; a precautionary statement means "
                "may contain; an explicit free-from claim means absent including cross-contact; any other group is "
                "absent as an ingredient only (cross-contact not assessed). Needs approval before absence counts.")


class LabelCapture(Contract):
    capture_id: str = Field(pattern=r"^LBL-\d{4,6}$")
    food_ref: str = Field(min_length=3, max_length=40)
    product: str = Field(min_length=2, max_length=200)
    brand: str = Field(min_length=1, max_length=120)
    label_version: str = Field(min_length=2, max_length=120)
    captured_by: str = Field(min_length=3, max_length=120)
    captured_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    photo_reference: str = Field(min_length=3, max_length=300)
    contains: tuple[AllergenCode, ...] = ()
    may_contain: tuple[AllergenCode, ...] = ()
    free_from: tuple[AllergenCode, ...] = ()
    ingredients_text: str = Field(min_length=3, max_length=4000)

    @model_validator(mode="after")
    def _v(self):
        sets = {"contains": set(self.contains), "may_contain": set(self.may_contain), "free_from": set(self.free_from)}
        for name, s in sets.items():
            if len(s) != len(getattr(self, name)):
                raise ValueError(f"{self.capture_id}: duplicate group in {name}")
        for a, b in (("contains", "may_contain"), ("contains", "free_from"), ("may_contain", "free_from")):
            both = sets[a] & sets[b]
            if both:
                raise ValueError(f"{self.capture_id}: {sorted(both)} listed in both {a} and {b}")
        return self


def _eid(capture_id: str, group: str, suffix: str) -> str:
    return f"AE-{capture_id}-{re.sub('[^A-Z0-9]', '-', group.upper())}-{suffix}"


def evidence_from_label(c: LabelCapture) -> list[AllergenEvidence]:
    out = []
    ref = f"label '{c.product}' ({c.brand}, {c.label_version}); photo {c.photo_reference}"[:400]
    for g in ALLERGEN_GROUPS:
        if g in c.contains:
            status, cross, suf = "present", "not_assessed", "P"
        elif g in c.may_contain:
            status, cross, suf = "may_contain", "not_assessed", "M"
        elif g in c.free_from:
            status, cross, suf = "absent", "excluded", "F"
        else:
            status, cross, suf = "absent", "not_assessed", "A"
        out.append(AllergenEvidence(evidence_id=_eid(c.capture_id, g, suf), food_ref=c.food_ref, allergen=g,
                                    status=status, cross_contact=cross, source_id=LABEL_SOURCE_ID,
                                    method_id=LABEL_METHOD.method_id, reference=ref, recorded_by=c.captured_by,
                                    recorded_at=c.captured_at))
    return out


def import_label_captures(raw: list[dict], catalogue_refs: set[str]) -> tuple[list[AllergenEvidence], list[str]]:
    """-> (evidence, problems). Invalid captures are reported and skipped; nothing is guessed."""
    evidence, problems, ids = [], [], set()
    for i, item in enumerate(raw):
        try:
            c = LabelCapture.model_validate(item)
        except ValueError as exc:
            problems.append(f"entry {i}: invalid capture ({str(exc).splitlines()[0][:160]})")
            continue
        if c.capture_id in ids:
            problems.append(f"{c.capture_id}: duplicate capture id")
            continue
        ids.add(c.capture_id)
        if c.food_ref not in catalogue_refs:
            problems.append(f"{c.capture_id}: food {c.food_ref} is not in the catalogue")
            continue
        evidence += evidence_from_label(c)
    return evidence, problems
