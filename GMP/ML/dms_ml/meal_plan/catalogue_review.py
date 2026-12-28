"""FOOD REVIEW LAYER (food catalogue Phase 2): human review decisions about a source food record, kept SEPARATE from
the record (catalogue_source.py) - a review never changes a source value.

A FoodReview records, for one ``food_ref`` and the exact source version it was made for (``source_record_sha256``):
  display names / aliases (with their sources), the MEASUREMENT-BASIS decision, SERVING definitions, the ALLERGEN
  review (the project's R1 scale: contains / contains_exempt_derivative / may_contain / does_not_contain for each of
  the 14 EU Annex II codes - same vocabulary and values as dms_ml.recommend.allergens; only does_not_contain clears),
  the DIETARY-attribute review, the NUTRITIONAL-data review (acceptance of the source's quality flags / status),
  who decided each item and when, the approval status and rejection reason, and the full status history.

Lifecycle (``transition``; no shortcut, every step recorded):
    imported -> incomplete | needs_review | rejected
    incomplete -> needs_review | rejected
    needs_review -> reviewed | incomplete | rejected
    reviewed -> approved | needs_review | rejected
    rejected -> needs_review
    approved: final for this version (a change = a new review version starting at needs_review)
"reviewed" and "approved" are refused while ``food_review_problems`` lists anything (nothing is approved by default
or by a validator).

Who may decide: CATALOGUE_REVIEWERS is EMPTY - no reviewer, role or permission is invented. Production decisions are
accepted only from a reviewer registered there (so today none is); synthetic_test reviews use "test-" reviewers. The
registry records names only; whether approval needs a second person is an open decision (not enforced).
"""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from .catalogue_source import SourceFoodRecord
from .contracts import (DIETARY_RESTRICTIONS, ID, TEST_PREFIX, Amount, AllergenCode, Contract, DataUse,
                        DietaryRestriction, Unit, UtcDatetime)

ALLERGEN_CODES: tuple[str, ...] = AllergenCode.__args__
AllergenValue = Literal["contains", "contains_exempt_derivative", "may_contain", "does_not_contain"]   # = R1 scale
ReviewStatus = Literal["imported", "incomplete", "needs_review", "reviewed", "approved", "rejected"]
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "imported": ("incomplete", "needs_review", "rejected"),
    "incomplete": ("needs_review", "rejected"),
    "needs_review": ("reviewed", "incomplete", "rejected"),
    "reviewed": ("approved", "needs_review", "rejected"),
    "rejected": ("needs_review",),
    "approved": (),
}
REQUIRED_NUTRIENTS = ("energy_kcal", "carbohydrate_g")   # the existing convention (catalogue.usda_food_snapshots,
#                                                          System Backend matching defaults): energy + carbohydrate

# {reviewer_id: "who (role / organisation) - as recorded by the supervisor"} - EMPTY: nobody is invented.
CATALOGUE_REVIEWERS: dict[str, str] = {}


class ReviewRefused(ValueError):
    pass


def reviewer_problem(reviewer: str, data_use: str, reviewers: dict | None = None) -> str | None:
    registry = CATALOGUE_REVIEWERS if reviewers is None else reviewers
    if data_use == "synthetic_test":
        return None if reviewer.startswith(TEST_PREFIX) else "synthetic_test reviews use 'test-' reviewers"
    if reviewer.startswith(TEST_PREFIX):
        return "a test reviewer cannot decide production data"
    return None if reviewer in registry else f"reviewer {reviewer!r} is not registered (CATALOGUE_REVIEWERS)"


class Decision(Contract):
    decided_by: str = Field(pattern=ID)
    decided_at: UtcDatetime
    evidence: str = Field(min_length=1, max_length=500, description="what the decision rests on (page, document, "
                                                                     "measurement, reason)")


class NameEntry(Contract):
    text: str = Field(min_length=1, max_length=200)
    lang: Literal["ar", "en"]
    region: str | None = Field(None, max_length=60)
    source: str = Field(min_length=1, max_length=200)


class BasisReview(Contract):
    decision: Literal["unresolved", "confirmed_as_stored", "rejected"] = "unresolved"
    record: Decision | None = None

    @model_validator(mode="after")
    def _v(self):
        if (self.decision == "unresolved") != (self.record is None):
            raise ValueError("a basis decision is recorded exactly when it is made")
        return self


class ServingDefinition(Contract):
    serving_id: str = Field(pattern=r"^[a-z0-9_]{1,40}$")
    label_en: str = Field(min_length=1, max_length=120)
    label_ar: str | None = Field(None, max_length=120)
    amount: Amount
    unit: Unit
    source: str = Field(min_length=1, max_length=200)
    record: Decision


class AllergenReview(Contract):
    status: Literal["unreviewed", "reviewed"] = "unreviewed"
    values: dict[AllergenCode, AllergenValue] = Field(default_factory=dict)
    record: Decision | None = None

    @model_validator(mode="after")
    def _v(self):
        if self.status == "unreviewed" and (self.values or self.record):
            raise ValueError("unreviewed allergen data carries no values (unknown is not 'none')")
        if self.status == "reviewed" and (set(self.values) != set(ALLERGEN_CODES) or self.record is None):
            raise ValueError("a reviewed allergen record gives a value for all 14 codes and who decided")
        return self

    @property
    def blocking(self) -> tuple[str, ...]:
        """Codes the food is treated as CONTAINING (fail closed: only does_not_contain clears a code)."""
        return tuple(c for c in ALLERGEN_CODES if self.values.get(c) != "does_not_contain")


class DietaryReview(Contract):
    status: Literal["unreviewed", "reviewed"] = "unreviewed"
    attributes: dict[DietaryRestriction, Literal["compatible", "incompatible", "unknown"]] = Field(
        default_factory=dict)
    record: Decision | None = None

    @model_validator(mode="after")
    def _v(self):
        if self.status == "unreviewed" and (self.attributes or self.record):
            raise ValueError("unreviewed dietary data carries no attributes")
        if self.status == "reviewed" and (set(self.attributes) != set(DIETARY_RESTRICTIONS) or self.record is None):
            raise ValueError("a reviewed dietary record covers every restriction and who decided")
        return self


class NutritionReview(Contract):
    """Acceptance of the SOURCE values for planning (values are never edited). ``accepted_flags`` must list every
    medium / high quality flag of the record; a record the source marks needs_manual_review needs an explicit
    ``accept_review_status``; no_nutrient_data can never be accepted."""
    status: Literal["unreviewed", "accepted", "rejected"] = "unreviewed"
    accepted_flags: tuple[str, ...] = ()
    accept_review_status: bool = False
    record: Decision | None = None

    @model_validator(mode="after")
    def _v(self):
        if (self.status == "unreviewed") != (self.record is None):
            raise ValueError("a nutrition decision is recorded exactly when it is made")
        return self


class StatusChange(Contract):
    from_status: ReviewStatus
    to_status: ReviewStatus
    by: str = Field(pattern=ID)
    at: UtcDatetime
    reason: str | None = Field(None, max_length=500)


class FoodReview(Contract):
    food_ref: str
    source_record_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    version: int = Field(ge=1)
    data_use: DataUse
    status: ReviewStatus = "imported"
    display_name_en: str | None = Field(None, max_length=200)
    display_name_ar: str | None = Field(None, max_length=200)
    aliases: tuple[NameEntry, ...] = ()
    basis: BasisReview = BasisReview()
    servings: tuple[ServingDefinition, ...] = ()
    allergens: AllergenReview = AllergenReview()
    dietary: DietaryReview = DietaryReview()
    nutrition: NutritionReview = NutritionReview()
    reviewed: Decision | None = None
    approved: Decision | None = None
    rejection: Decision | None = None
    history: tuple[StatusChange, ...] = ()

    @model_validator(mode="after")
    def _v(self):
        ids = [s.serving_id for s in self.servings]
        if len(ids) != len(set(ids)):
            raise ValueError("serving ids are unique")
        if (self.status == "approved") != (self.approved is not None):
            raise ValueError("an approved review records who approved it (and only an approved one does)")
        if self.status in ("reviewed", "approved") and self.reviewed is None:
            raise ValueError("a reviewed / approved review records who reviewed it")
        if (self.status == "rejected") != (self.rejection is not None):
            raise ValueError("a rejected review records the reason (and only a rejected one does)")
        return self


def imported_review(record: SourceFoodRecord, data_use: str) -> FoodReview:
    """The starting point for a source record: nothing reviewed."""
    return FoodReview(food_ref=record.food_ref, source_record_sha256=record.record_sha256, version=1,
                      data_use=data_use)


def decisions(review: FoodReview):
    for d in (review.basis.record, review.allergens.record, review.dietary.record, review.nutrition.record,
              review.reviewed, review.approved, *(s.record for s in review.servings)):
        if d is not None:
            yield d


def food_review_problems(review: FoodReview, record: SourceFoodRecord, *, reviewers: dict | None = None
                         ) -> list[str]:
    """Everything that stops this food from being reviewed / approved / published (empty = complete)."""
    out = []
    if review.food_ref != record.food_ref:
        out.append("review_for_another_food")
    if review.source_record_sha256 != record.record_sha256:
        out.append("source_changed_since_review")
    if record.basis_ambiguous and review.basis.decision != "confirmed_as_stored":
        out.append("basis_ambiguous_unresolved" if review.basis.decision == "unresolved" else "basis_rejected")
    elif not record.basis_ambiguous and review.basis.decision == "rejected":
        out.append("basis_rejected")
    if record.basis_unit not in ("g", "ml"):
        out.append(f"basis_unit_unsupported:{record.basis_unit}")
    if not review.servings:
        out.append("no_serving_definition")
    for s in review.servings:
        if s.unit != record.basis_unit:
            out.append(f"serving_unit_differs_from_basis:{s.serving_id}")     # no conversion, ever
    if review.allergens.status != "reviewed":
        out.append("allergens_unreviewed")
    if review.dietary.status != "reviewed":
        out.append("dietary_unreviewed")
    if record.data_status == "no_nutrient_data":
        out.append("source_no_nutrient_data")
    if review.nutrition.status != "accepted":
        out.append("nutrition_review_" + ("rejected" if review.nutrition.status == "rejected" else "missing"))
    else:
        if record.data_status == "needs_manual_review" and not review.nutrition.accept_review_status:
            out.append("source_needs_manual_review_not_accepted")
        for flag in record.quality_flags:
            if flag.split(":")[0] in ("medium", "high") and flag not in review.nutrition.accepted_flags:
                out.append(f"quality_flag_not_accepted:{flag}")
    for key in REQUIRED_NUTRIENTS:
        if record.nutrients[key].state != "reported":
            out.append(f"required_nutrient_not_reported:{key}")
    for d in decisions(review):
        p = reviewer_problem(d.decided_by, review.data_use, reviewers)
        if p:
            out.append(f"reviewer_not_permitted:{d.decided_by}")
    return sorted(set(out))


def transition(review: FoodReview, to: str, *, by: str, at, record: SourceFoodRecord, reason: str | None = None,
               reviewers: dict | None = None) -> FoodReview:
    """The next version of the review in status ``to`` (or ReviewRefused). Never skips a step."""
    if to not in TRANSITIONS[review.status]:
        raise ReviewRefused(f"{review.status} -> {to} is not a lifecycle step")
    p = reviewer_problem(by, review.data_use, reviewers)
    if p:
        raise ReviewRefused(p)
    update: dict = {"status": to, "version": review.version + 1,
                    "history": review.history + (StatusChange(from_status=review.status, to_status=to, by=by, at=at,
                                                              reason=reason),)}
    if to in ("reviewed", "approved"):
        problems = food_review_problems(review, record, reviewers=reviewers)
        if problems:
            raise ReviewRefused(f"cannot be {to}: {', '.join(problems)}")
        decision = Decision(decided_by=by, decided_at=at, evidence=reason or f"{to} (all review items complete)")
        update["reviewed" if to == "reviewed" else "approved"] = decision
    if to == "rejected":
        if not reason:
            raise ReviewRefused("a rejection states its reason")
        update["rejection"] = Decision(decided_by=by, decided_at=at, evidence=reason)
    if to == "needs_review":
        update.update(reviewed=None, approved=None, rejection=None)
    return FoodReview.model_validate({**review.model_dump(), **{k: (v.model_dump() if hasattr(v, "model_dump") else
                                                                   v) for k, v in update.items()}})
