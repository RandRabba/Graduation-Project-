"""Food-level hard filters, applied BEFORE any ranking. A preference can never re-admit a filtered food.

A food is allowed for a patient only if
  1. it is in the catalogue and usable (source review status / quality, unit known);
  2. its basis is not ambiguous - unless the policy explicitly allows it;
  3. every TARGETED nutrient is 'reported' (an unknown value cannot be checked against a target);
  4. allergens: the patient's allergy information is confirmed; when the patient has allergies the food's allergen
     data must be reviewed and must not contain any of them (unreviewed -> excluded: unknown is not 'none');
  5. every confirmed dietary restriction is 'compatible' for the food (unknown -> excluded);
  6. production plans never use synthetic foods; food names pass the medication screen.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .catalogue import FoodCatalogue
from .contracts import PatientDataBundle, allergen_verdict
from .policy import GenerationPolicy
from .text_screen import medication_problem


@dataclass
class FoodFilter:
    catalogue: FoodCatalogue
    bundle: PatientDataBundle
    policy: GenerationPolicy
    targeted: tuple[str, ...]
    data_use: str
    _cache: dict = field(default_factory=dict)

    def reason(self, ref: str) -> str | None:
        """None when allowed, else a reason code."""
        if ref in self._cache:
            return self._cache[ref]
        self._cache[ref] = r = self._reason(ref)
        return r

    def _reason(self, ref: str) -> str | None:
        food = self.catalogue.foods.get(ref)
        if food is None:
            return "food_not_in_catalogue"
        if self.data_use == "production" and food.source == "synthetic_test":
            return "synthetic_food_in_production"
        if not food.usable:
            return "food_unusable"
        if food.basis_status != "confirmed" and not self.policy.allow_ambiguous_basis:
            return "ambiguous_basis_not_allowed"
        for key in self.targeted:
            if food.nutrients[key].state != "reported":
                return f"targeted_nutrient_not_reported_{key}"
        allergies = self.bundle.allergies
        if allergies.status != "provided":
            return "allergy_information_missing"
        verdict = allergen_verdict(food, allergies.allergens)
        if verdict:
            return verdict
        restrictions = self.bundle.dietary_restrictions
        for r in restrictions.items:
            if food.dietary_attributes[r] != "compatible":
                return f"restriction_not_confirmed_{r}"
        if medication_problem(food.name_en) or medication_problem(food.name_ar):
            return "food_name_fails_text_screen"
        return None

    def allowed(self, ref: str) -> bool:
        return self.reason(ref) is None
