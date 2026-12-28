"""Meal templates and approved ingredient substitutions (versioned registry).

A template is a reviewed combination of real catalogue foods with reference amounts. Its nutrients are always
derived from the catalogue (template_totals) - never stored in the template. A substitution rule says that one food
may replace another (with an amount ratio) when preserving a patient's meal.

PRODUCTION_TEMPLATE_REGISTRIES is EMPTY: no template or substitution has been reviewed / approved by a dietitian.
Test registries are labelled synthetic_test; their templates are "test_only" and are never usable for real patients.
"""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_serializer, model_validator

from . import arithmetic
from .catalogue import FoodCatalogue
from .contracts import CATEGORY_MEAL_TYPE, ID, SEMVER, TEST_PREFIX, CategoryAssignment, Contract, DataUse, FoodRef, \
    MealType, NutrientInterval, Unit, sha256_of
from .text_screen import engine_text_problem, medication_problem

TEMPLATE_SCHEMA_VERSION = "1.0.0"


class ReviewRecord(Contract):
    status: Literal["reviewed", "unreviewed", "released", "synthetic_test"]
    reviewed_by: str | None = Field(None, pattern=ID)
    reviewed_at: str | None = Field(None, max_length=40)

    @model_validator(mode="after")
    def _v(self):
        if self.status in ("reviewed", "released") and not self.reviewed_by:
            raise ValueError("a reviewed / released record names its reviewer or release")
        if self.status == "synthetic_test" and not (self.reviewed_by or "").startswith(TEST_PREFIX):
            raise ValueError("synthetic_test reviews name a 'test-' reviewer")
        return self


class TemplateComponent(Contract):
    component_id: str = Field(pattern=r"^c\d{1,2}$")
    food_ref: FoodRef
    reference_amount: float = Field(gt=0, le=2000, allow_inf_nan=False)
    unit: Unit
    scalable: bool


class MealTemplate(Contract):
    template_id: str = Field(pattern=r"^MT-[A-Z0-9-]{3,40}$")
    version: str = Field(pattern=SEMVER)
    name_en: str = Field(min_length=1, max_length=120)
    name_ar: str | None = Field(None, max_length=120)
    meal_types: tuple[MealType, ...] = Field(min_length=1)
    components: tuple[TemplateComponent, ...] = Field(min_length=1, max_length=12)
    review: ReviewRecord
    # "released": part of a released template set (no approver needed); "approved": legacy, by a reviewer
    approval: Literal["approved", "released", "pending", "test_only"]
    source: str = Field(min_length=1, max_length=200)
    data_use: DataUse
    categories: tuple[CategoryAssignment, ...] = Field(
        (), description="meal categories with their reasons and review (Phase 3); empty = matched on meal_types only "
                        "(templates written before Phase 3; never accepted as approved)")

    @model_validator(mode="after")
    def _v(self):
        if (self.data_use == "synthetic_test") != (self.approval == "test_only"):
            raise ValueError("synthetic_test templates are test_only (and only they are)")
        cats = [c.category for c in self.categories]
        if len(cats) != len(set(cats)):
            raise ValueError("each category once per template")
        if self.categories and {CATEGORY_MEAL_TYPE[c] for c in cats} != set(self.meal_types):
            raise ValueError("the categories must cover exactly the template's meal types")
        if self.approval == "approved" and (not self.categories or any(c.status != "reviewed"
                                                                        for c in self.categories)):
            raise ValueError("an approved template has reviewed categories, each with its reason and reviewer")
        if self.data_use == "synthetic_test" and any(c.status == "reviewed" and not str(c.reviewed_by).startswith(
                TEST_PREFIX) for c in self.categories):
            raise ValueError("synthetic_test templates use 'test-' category reviewers")
        if self.data_use == "synthetic_test" and self.review.status != "synthetic_test":
            raise ValueError("synthetic_test templates carry a synthetic_test review")
        if self.approval == "approved" and self.review.status != "reviewed":
            raise ValueError("an approved template must be reviewed")
        if self.approval == "released" and (self.review.status != "released" or not self.categories or
                                            any(c.status != "released" for c in self.categories)):
            raise ValueError("a released template carries the release record and released categories")
        ids = [c.component_id for c in self.components]
        refs = [c.food_ref for c in self.components]
        if len(ids) != len(set(ids)) or len(refs) != len(set(refs)):
            raise ValueError("component ids and foods are unique within a template")
        if not any(c.scalable for c in self.components):
            raise ValueError("a template has at least one scalable component")
        for t in (self.name_en, self.name_ar):
            if engine_text_problem(t):
                raise ValueError("template names must not contain medication language or claims")
        for c in self.categories:
            if engine_text_problem(c.reason):
                raise ValueError("category reasons must not contain medication language or claims")
        return self

    @model_serializer(mode="wrap")
    def _ser(self, handler):
        data = handler(self)
        if not data.get("categories"):
            data.pop("categories", None)            # templates written before Phase 3 keep their content hash
        return data


def fits_slot(template: MealTemplate, slot) -> bool:
    """May this template fill this slot? The meal type must match; when the slot has a category and the template has
    categories, the slot's category must be one of the template's (a morning-snack template never fills an evening
    slot). Templates without categories (written before Phase 3) are matched on the meal type only."""
    if slot.meal_type not in template.meal_types:
        return False
    category = getattr(slot, "category", None)
    if category is None or not template.categories:
        return True
    return category in {c.category for c in template.categories}


class SubstitutionRule(Contract):
    """``review``: WHO reviewed the rule (the shared ReviewRecord, as for templates). Required for an "approved" rule
    (a named reviewer; nobody is invented here); optional otherwise. A rule without a review serialises exactly as
    before this field existed, so the content hashes of existing registries do not change."""
    rule_id: str = Field(pattern=r"^SUB-[A-Z0-9-]{3,40}$")
    from_food_ref: FoodRef
    to_food_ref: FoodRef
    amount_ratio: float = Field(gt=0, le=5, allow_inf_nan=False, description="new amount = old amount x ratio")
    meal_types: tuple[MealType, ...] = Field(min_length=1)
    approval: Literal["approved", "pending", "test_only"]
    data_use: DataUse
    source: str = Field(min_length=1, max_length=200)
    review: ReviewRecord | None = None

    @model_validator(mode="after")
    def _v(self):
        if self.from_food_ref == self.to_food_ref:
            raise ValueError("a substitution changes the food")
        if (self.data_use == "synthetic_test") != (self.approval == "test_only"):
            raise ValueError("synthetic_test substitutions are test_only (and only they are)")
        if self.approval == "approved" and (self.review is None or self.review.status != "reviewed"):
            raise ValueError("an approved substitution names its reviewer (review.status 'reviewed')")
        if self.review is not None and (self.review.status == "synthetic_test") != (self.data_use == "synthetic_test"):
            raise ValueError("synthetic_test reviews only on synthetic_test rules")
        return self

    @model_serializer(mode="wrap")
    def _without_absent_review(self, handler):
        data = handler(self)
        if self.review is None:
            data.pop("review", None)
        return data


class TemplateRegistry(Contract):
    schema_version: Literal["1.0.0"] = TEMPLATE_SCHEMA_VERSION
    registry_id: str = Field(pattern=ID)
    version: str = Field(pattern=SEMVER)
    data_use: DataUse
    templates: tuple[MealTemplate, ...] = ()
    substitutions: tuple[SubstitutionRule, ...] = ()

    @model_validator(mode="after")
    def _v(self):
        keys = [t.template_id for t in self.templates]
        if len(keys) != len(set(keys)):
            raise ValueError("one version per template id in a registry")
        rules = [s.rule_id for s in self.substitutions]
        if len(rules) != len(set(rules)):
            raise ValueError("duplicate substitution rule id")
        for item in (*self.templates, *self.substitutions):
            if item.data_use != self.data_use:
                raise ValueError("every template / rule has the registry's data use")
        return self

    @property
    def sha256(self) -> str:
        return sha256_of(self)

    def template(self, template_id: str) -> MealTemplate | None:
        return next((t for t in self.templates if t.template_id == template_id), None)

    def usable_templates(self) -> tuple[MealTemplate, ...]:
        allowed = ("test_only",) if self.data_use == "synthetic_test" else ("approved", "released")
        return tuple(sorted((t for t in self.templates if t.approval in allowed), key=lambda t: t.template_id))

    def usable_substitutions(self) -> tuple[SubstitutionRule, ...]:
        allowed = "test_only" if self.data_use == "synthetic_test" else "approved"
        return tuple(sorted((s for s in self.substitutions if s.approval == allowed), key=lambda s: s.rule_id))


# {registry_id: (version, sha256)} - the RELEASE registry: EMPTY until a template set is released.
PRODUCTION_TEMPLATE_REGISTRIES: dict[str, tuple[str, str]] = {}


def is_production_registry(reg: TemplateRegistry) -> bool:
    return reg.data_use == "production" and PRODUCTION_TEMPLATE_REGISTRIES.get(reg.registry_id) == \
        (reg.version, reg.sha256)


def template_problems(template: MealTemplate, catalogue: FoodCatalogue) -> list[str]:
    """Reasons the template cannot be used with this catalogue (empty = consistent)."""
    problems = []
    for c in template.components:
        food = catalogue.foods.get(c.food_ref)
        if food is None:
            problems.append(f"{c.component_id}:food_not_in_catalogue")
        elif food.basis_unit != c.unit:
            problems.append(f"{c.component_id}:unit_differs_from_food_basis")
        elif medication_problem(food.name_en) or medication_problem(food.name_ar):
            problems.append(f"{c.component_id}:food_name_fails_text_screen")
    return problems


def template_totals(template: MealTemplate, catalogue: FoodCatalogue) -> dict[str, NutrientInterval]:
    """Nutrients of the template at its reference amounts, derived from the catalogue."""
    return arithmetic.total([arithmetic.item_nutrients(catalogue.food(c.food_ref), c.reference_amount)
                             for c in template.components])
