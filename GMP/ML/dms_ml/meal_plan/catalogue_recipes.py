"""RECIPE and SNACK definitions (food catalogue Phase 2). Structure only - no recipe, snack, quantity or serving is
provided by this module; definitions are authored and reviewed by people and published only when approved and
complete (catalogue_publish.py).

composition_method
  analysed_dish               the nutrition of the dish is ONE analysed source record (e.g. a BFCT traditional dish,
                              per 100 g as served): exactly one component with role "dish" (its served amount);
                              optional "side" components (e.g. bread) with their own amounts. "ingredient" components
                              are NOT allowed (that would count the dish's ingredients twice).
  calculated_from_ingredients the nutrition is the sum of "ingredient" components (documented quantities of the WHOLE
                              batch, in each record's own basis unit) divided by ``serving.servings_per_batch``. No
                              cooking-yield or retention factor is applied (none is approved).
  single_food                 a snack that is one food: exactly one component, amount = one serving.
  food_combination            a snack of several foods, each with its amount per serving.

The model checks STRUCTURE only, so incomplete drafts can be stored; completeness (quantities, units, references,
approval) is judged by the builder and the independent checker, with reasons.
``unlinked_ingredients``: documented ingredients without a catalogue record (e.g. "salt", "mixed spices"); while any
are listed, the allergen and nutrition picture is incomplete and the definition is not publishable.
"""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .catalogue_review import Decision, NameEntry, ReviewStatus
from .contracts import CATEGORY_MEAL_TYPE, SEMVER, CategoryAssignment, Contract, DataUse, FoodRef, MealType

METHODS_BY_KIND = {"recipe": ("analysed_dish", "calculated_from_ingredients"),
                   "snack": ("single_food", "food_combination", "analysed_dish")}


class RecipeComponent(Contract):
    component_id: str = Field(pattern=r"^c\d{1,2}$")
    food_ref: FoodRef
    role: Literal["dish", "ingredient", "side", "food"]
    quantity: float | None = Field(None, gt=0, allow_inf_nan=False, description="None = not documented")
    unit: str | None = Field(None, description="must equal the food record's basis unit (no conversion)")
    quantity_source: str | None = Field(None, max_length=200, description="where the quantity is documented")
    scalable: bool = True


class RecipeServing(Contract):
    definition: Literal["as_served_amount", "fraction_of_batch"]
    servings_per_batch: int | None = Field(None, ge=1, le=100)
    label_en: str = Field(min_length=1, max_length=120)
    label_ar: str | None = Field(None, max_length=120)
    source: str = Field(min_length=1, max_length=200)
    record: Decision


class RecipeDefinition(Contract):
    recipe_id: str = Field(pattern=r"^(RCP|SNK)-\d{4}$")
    version: str = Field(pattern=SEMVER)
    kind: Literal["recipe", "snack"]
    data_use: DataUse
    name_en: str = Field(min_length=1, max_length=120)
    name_ar: str | None = Field(None, max_length=120)
    aliases: tuple[NameEntry, ...] = ()
    regions: tuple[str, ...] = Field((), description="as documented by the source (never inferred)")
    meal_types: tuple[MealType, ...] = Field(min_length=1)
    categories: tuple[CategoryAssignment, ...] = Field(
        (), description="meal categories, each with its reason; 'proposed' until the reviewer reviews it (Phase 3)")
    composition_method: Literal["analysed_dish", "calculated_from_ingredients", "single_food", "food_combination"]
    components: tuple[RecipeComponent, ...] = Field(min_length=1, max_length=12)
    unlinked_ingredients: tuple[str, ...] = ()
    serving: RecipeServing | None = None
    method_text: str | None = Field(None, max_length=4000)
    sources: tuple[str, ...] = Field(min_length=1)
    status: ReviewStatus = "imported"
    reviewed: Decision | None = None
    approved: Decision | None = None
    rejection: Decision | None = None

    @model_validator(mode="after")
    def _v(self):
        if self.composition_method not in METHODS_BY_KIND[self.kind]:
            raise ValueError(f"a {self.kind} uses one of {METHODS_BY_KIND[self.kind]}")
        if self.kind == "snack" and self.meal_types != ("snack",):
            raise ValueError("a snack has meal_types ['snack']")
        cats = [c.category for c in self.categories]
        if len(cats) != len(set(cats)):
            raise ValueError("each category once per definition")
        if self.categories and {CATEGORY_MEAL_TYPE[c] for c in cats} != set(self.meal_types):
            raise ValueError("the categories must cover exactly the definition's meal types")
        if self.recipe_id.startswith("SNK") != (self.kind == "snack"):
            raise ValueError("SNK- ids are snacks, RCP- ids are recipes")
        ids = [c.component_id for c in self.components]
        if len(ids) != len(set(ids)):
            raise ValueError("component ids are unique")
        if (self.status == "approved") != (self.approved is not None):
            raise ValueError("an approved definition records who approved it (and only an approved one does)")
        if self.status in ("reviewed", "approved") and self.reviewed is None:
            raise ValueError("a reviewed / approved definition records who reviewed it")
        if (self.status == "rejected") != (self.rejection is not None):
            raise ValueError("a rejected definition records the reason")
        return self

    @model_serializer(mode="wrap")
    def _ser(self, handler):
        data = handler(self)
        if not data.get("categories"):
            data.pop("categories", None)            # definitions written before Phase 3 are unchanged
        return data

    @property
    def template_id(self) -> str:
        return f"MT-{self.recipe_id}"
