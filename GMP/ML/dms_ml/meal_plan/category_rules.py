"""Cross-category replacement rules (patient meal replacement, replacement.py).

A template may always fill a slot of one of its OWN approved categories (templates.fits_slot - the doctor's category
decisions). A patient may also ask for a meal of ANOTHER category (e.g. a lunch meal for breakfast). That is allowed
only when an APPROVED rule set says so:

    evaluate(rule_set, slot_category, template_categories) -> CategoryDecision
        "permitted"      an approved rule permits one of the template's categories in this slot and none prohibits
        "prohibited"     an approved rule prohibits one of the template's categories in this slot
        "rule_missing"   no rule covers the combination, the slot / template has no category, or no rule set is
                         available - the request is REFUSED (fail safe; never read as permitted)
        "not_approved"   the rule set is not approved for this data use (production needs a pinned, registered set)

PRODUCTION_CATEGORY_RULE_SETS is EMPTY: no cross-category rule has been approved, and none is invented here. In
production every cross-category request is therefore refused ("rule_missing" / "not_approved"); same-category
replacements are unaffected. Tests build synthetic_test rule sets with "test-" approvers (not clinical rules).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import Field, model_validator

from .contracts import ID, SEMVER, Contract, DataUse, MealCategory, sha256_of
from .policy import PolicyApproval
from .text_screen import engine_text_problem

CATEGORY_RULES_SCHEMA_VERSION = "1.0.0"


class CrossCategoryRule(Contract):
    rule_id: str = Field(pattern=r"^CCR-[A-Z0-9-]{3,40}$")
    slot_category: MealCategory = Field(description="the category of the slot being filled")
    meal_category: MealCategory = Field(description="an approved category of the requested meal")
    decision: Literal["permitted", "prohibited"]
    reason: str = Field(min_length=10, max_length=300)

    @model_validator(mode="after")
    def _v(self):
        if self.slot_category == self.meal_category:
            raise ValueError("a cross-category rule joins two different categories")
        if engine_text_problem(self.reason):
            raise ValueError("rule reasons must not contain medication language or claims")
        return self


class CategoryRuleSet(Contract):
    schema_version: Literal["1.0.0"] = CATEGORY_RULES_SCHEMA_VERSION
    rule_set_id: str = Field(pattern=ID)
    version: str = Field(pattern=SEMVER)
    data_use: DataUse
    approval: PolicyApproval
    rules: tuple[CrossCategoryRule, ...] = ()

    @model_validator(mode="after")
    def _v(self):
        if (self.data_use == "synthetic_test") != (self.approval.status == "synthetic_test"):
            raise ValueError("synthetic_test rule sets carry a synthetic_test approval (and only they do)")
        ids = [r.rule_id for r in self.rules]
        pairs = [(r.slot_category, r.meal_category) for r in self.rules]
        if len(ids) != len(set(ids)) or len(pairs) != len(set(pairs)):
            raise ValueError("one rule per id and per (slot category, meal category)")
        return self

    @property
    def sha256(self) -> str:
        return sha256_of(self)

    @property
    def label(self) -> str:
        return f"{self.rule_set_id}@{self.version}"


# {rule_set_id: (version, sha256)} - EMPTY until a clinician approves cross-category rules.
PRODUCTION_CATEGORY_RULE_SETS: dict[str, tuple[str, str]] = {}


def is_production_category_rules(rs: CategoryRuleSet | None) -> bool:
    return rs is not None and rs.data_use == "production" and rs.approval.status == "approved" and \
        PRODUCTION_CATEGORY_RULE_SETS.get(rs.rule_set_id) == (rs.version, rs.sha256)


def usable_for(rs: CategoryRuleSet | None, data_use: str) -> bool:
    if rs is None or rs.data_use != data_use:
        return False
    return data_use == "synthetic_test" or is_production_category_rules(rs)


@dataclass(frozen=True)
class CategoryDecision:
    result: Literal["same_category", "permitted", "prohibited", "rule_missing", "not_approved"]
    rule: CrossCategoryRule | None = None
    rule_set: str | None = None

    @property
    def allowed(self) -> bool:
        return self.result in ("same_category", "permitted")


def evaluate(rs: CategoryRuleSet | None, slot_category: str | None, template_categories: tuple[str, ...], *,
             data_use: str) -> CategoryDecision:
    """Cross-category decision for a template that does NOT fit the slot by its own categories (fits_slot False)."""
    if slot_category is None or not template_categories:
        return CategoryDecision("rule_missing")
    if rs is None:
        return CategoryDecision("rule_missing")
    if not usable_for(rs, data_use):
        return CategoryDecision("not_approved", rule_set=rs.label)
    applicable = [r for r in rs.rules if r.slot_category == slot_category and r.meal_category in template_categories]
    prohibited = sorted((r for r in applicable if r.decision == "prohibited"), key=lambda r: r.rule_id)
    if prohibited:
        return CategoryDecision("prohibited", prohibited[0], rs.label)
    permitted = sorted((r for r in applicable if r.decision == "permitted"), key=lambda r: r.rule_id)
    if permitted:
        return CategoryDecision("permitted", permitted[0], rs.label)
    return CategoryDecision("rule_missing", rule_set=rs.label)


def template_categories(template) -> tuple[str, ...]:
    """The template's APPROVED / test categories (proposed ones never count)."""
    return tuple(c.category for c in template.categories if c.status in ("reviewed", "synthetic_test"))


# ------------------------------------------------------------------------------------------ doctor-review matrix
class MatrixEntry(Contract):
    """One (slot category, meal category) pair. Diagonal pairs are 'same_category': governed by the template's own
    approved categories (fits_slot), never by this matrix. Off-diagonal pairs start 'undecided' (= no rule = refused)."""
    slot_category: MealCategory
    meal_category: MealCategory
    decision: Literal["same_category", "undecided", "permitted", "prohibited"]
    reason: str | None = Field(None, max_length=300)
    review_priority: Literal["high", "normal"] = "normal"

    @model_validator(mode="after")
    def _v(self):
        same = self.slot_category == self.meal_category
        if same != (self.decision == "same_category"):
            raise ValueError("only (and every) diagonal pair is 'same_category'")
        if self.decision in ("permitted", "prohibited") and not self.reason:
            raise ValueError("a decided pair states its reason")
        if self.reason and engine_text_problem(self.reason):
            raise ValueError("reasons must not contain medication language or claims")
        return self


class CategoryRuleMatrix(Contract):
    schema_version: Literal["1.0.0"] = "1.0.0"
    matrix_id: str = Field(pattern=ID)
    version: str = Field(pattern=SEMVER)
    data_use: DataUse
    status: Literal["candidate", "approved"] = "candidate"
    approval: PolicyApproval | None = None
    entries: tuple[MatrixEntry, ...]

    @model_validator(mode="after")
    def _v(self):
        pairs = [(e.slot_category, e.meal_category) for e in self.entries]
        from .contracts import MEAL_CATEGORIES
        if sorted(pairs) != sorted((a, b) for a in MEAL_CATEGORIES for b in MEAL_CATEGORIES):
            raise ValueError("the matrix lists every (slot category, meal category) pair exactly once")
        if (self.status == "approved") != (self.approval is not None):
            raise ValueError("an approved matrix carries its approval (and only it does)")
        return self


def candidate_matrix(*, matrix_id: str = "gmp-category-matrix", version: str = "1.0.0") -> CategoryRuleMatrix:
    """Every off-diagonal pair UNDECIDED. Snack-to-snack pairs are marked high review priority (the three snack
    categories are the most likely candidates for interchange), without deciding anything."""
    from .contracts import CATEGORY_MEAL_TYPE, MEAL_CATEGORIES
    entries = []
    for s in MEAL_CATEGORIES:
        for m in MEAL_CATEGORIES:
            snack_pair = s != m and CATEGORY_MEAL_TYPE[s] == CATEGORY_MEAL_TYPE[m] == "snack"
            entries.append(MatrixEntry(slot_category=s, meal_category=m,
                                       decision="same_category" if s == m else "undecided",
                                       review_priority="high" if snack_pair else "normal"))
    return CategoryRuleMatrix(matrix_id=matrix_id, version=version, data_use="production", entries=tuple(entries))


class MatrixNotApproved(ValueError):
    pass


def rule_set_from_matrix(matrix: CategoryRuleMatrix) -> CategoryRuleSet:
    """The engine rule set from an APPROVED matrix: only permitted / prohibited pairs become rules; undecided pairs
    become no rule (refused, fail safe). An unapproved matrix never produces a rule set."""
    if matrix.status != "approved" or matrix.approval is None:
        raise MatrixNotApproved("the category matrix is not approved")
    rules = []
    for e in matrix.entries:
        if e.decision in ("permitted", "prohibited"):
            rules.append(CrossCategoryRule(
                rule_id=f"CCR-{e.slot_category.upper().replace('_', '-')}-{e.meal_category.upper().replace('_', '-')}",
                slot_category=e.slot_category, meal_category=e.meal_category, decision=e.decision, reason=e.reason))
    return CategoryRuleSet(rule_set_id=matrix.matrix_id, version=matrix.version, data_use=matrix.data_use,
                           approval=matrix.approval, rules=tuple(rules))
