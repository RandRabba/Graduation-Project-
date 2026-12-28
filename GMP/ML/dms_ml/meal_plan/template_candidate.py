"""CANDIDATE MEAL TEMPLATE VALIDATION (production-readiness workstream 3). Checks every draft meal / snack definition
against the candidate catalogue and reports what it is, what it would provide at its REFERENCE amounts, what
allergen information it inherits from its ingredients, and what still needs a decision. Nothing is approved here.

Personalised portions: a template's amounts are REFERENCE amounts (the starting point and the proportions). The
engine scales them per patient, per plan, to the patient's APPROVED targets within the approved portion rules
(policy P01-P04; portions.fit_template_variants / replacement.py). No fixed per-patient quantity exists anywhere.

Derived allergen status of a template (fail closed): a group is
    present      if any ingredient is present
    may_contain  if any ingredient may contain it (and none is present)
    conflict     if any ingredient is in conflict
    absent       only if EVERY ingredient is absent
    unknown      otherwise
"""
from __future__ import annotations

from fractions import Fraction

from .allergen_evidence import ALLERGEN_GROUPS
from .catalogue_candidate import CandidateCatalogue
from .catalogue_recipes import RecipeDefinition
from .contracts import NUTRIENT_KEYS

ORDER = ("conflict", "present", "may_contain", "unknown", "absent")


def derived_allergens(statuses: list[str]) -> str:
    if not statuses:
        return "unknown"
    if "conflict" in statuses:
        return "conflict"
    if "present" in statuses:
        return "present"
    if "may_contain" in statuses:
        return "may_contain"
    if all(s == "absent" for s in statuses):
        return "absent"
    return "unknown"


def validate_definition(d: RecipeDefinition, cat: CandidateCatalogue) -> dict:
    foods = {f.canonical_id: f for f in cat.foods}
    problems, review_items = [], []
    totals = {k: Fraction(0) for k in NUTRIENT_KEYS}
    complete = {k: True for k in NUTRIENT_KEYS}
    bases = {k: set() for k in NUTRIENT_KEYS}
    comps = []
    for c in d.components:
        f = foods.get(c.food_ref)
        if f is None:
            problems.append(f"{c.component_id}: food {c.food_ref} not in the candidate catalogue")
            complete = {k: False for k in NUTRIENT_KEYS}
            continue
        if c.unit != f.basis_unit:
            problems.append(f"{c.component_id}: unit {c.unit} differs from the food basis {f.basis_unit}")
        if c.quantity is None or c.quantity <= 0:
            problems.append(f"{c.component_id}: no documented quantity")
            continue
        draft = "PROPOSED DRAFT" in (c.quantity_source or "")
        if draft:
            review_items.append(f"{c.component_id} ({f.name_en}): reference amount {c.quantity} g is a PROPOSED DRAFT")
        for k in NUTRIENT_KEYS:
            n = f.nutrients[k]
            if n.state == "reported":
                totals[k] += Fraction(str(n.value)) * Fraction(str(c.quantity)) / Fraction(str(f.basis_amount))
                bases[k].add(n.basis or "not_classified")
                if n.needs_acceptance:
                    review_items.append(f"{c.component_id} ({f.name_en}): {k} value needs acceptance "
                                        f"({n.basis}, USDA {n.source_nutrient})")
            else:
                complete[k] = False
        comps.append({"component_id": c.component_id, "food_ref": c.food_ref, "food": f.name_en,
                      "reference_amount": c.quantity, "unit": c.unit, "scalable": c.scalable,
                      "amount_source": c.quantity_source})
    scalable = [c for c in d.components if c.scalable]
    if not scalable:
        problems.append("no scalable component: the portion cannot be personalised")
    allergen = {}
    for g in ALLERGEN_GROUPS:
        sts = [foods[c.food_ref].allergens[g].status for c in d.components if c.food_ref in foods]
        allergen[g] = derived_allergens(sts) if len(sts) == len(d.components) else "unknown"
    for cat_ in d.categories:
        if cat_.status != "reviewed":
            review_items.append(f"category '{cat_.category}' is {cat_.status} (reason: {cat_.reason[:80]})")
    if d.status != "approved":
        review_items.append(f"definition status '{d.status}': needs the doctor's decision")
    return {
        "template_id": f"MT-{d.recipe_id}", "recipe_id": d.recipe_id, "name_en": d.name_en, "kind": d.kind,
        "meal_types": list(d.meal_types), "categories": [{"category": c.category, "status": c.status}
                                                         for c in d.categories],
        "status": d.status, "approval": "approved" if d.status == "approved" else "not_approved",
        "components": comps, "scalable_components": len(scalable),
        "personalisation": "reference amounts scaled per patient to the approved targets within the approved "
                           "portion rules (P01-P04); no fixed patient quantity",
        "reference_totals": {k: (round(float(totals[k]), 2) if complete[k] else None) for k in NUTRIENT_KEYS},
        "reference_totals_complete": complete,
        "value_bases": {k: sorted(bases[k]) for k in NUTRIENT_KEYS},
        "allergens": allergen,
        "allergen_present": [g for g in ALLERGEN_GROUPS if allergen[g] == "present"],
        "allergen_unknown": [g for g in ALLERGEN_GROUPS if allergen[g] == "unknown"],
        "allergen_absent": [g for g in ALLERGEN_GROUPS if allergen[g] == "absent"],
        "problems": problems, "review_items": review_items,
    }


def validate_definitions(defs: list[RecipeDefinition], cat: CandidateCatalogue) -> dict:
    reports = [validate_definition(d, cat) for d in sorted(defs, key=lambda d: d.recipe_id)]
    ids = [d.recipe_id for d in defs]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    coverage = {mt: sum(1 for d in defs if mt in d.meal_types) for mt in ("breakfast", "lunch", "dinner", "snack")}
    cats = {}
    for d in defs:
        for c in d.categories:
            cats[c.category] = cats.get(c.category, 0) + 1
    return {"templates": reports, "duplicate_ids": dup, "coverage_by_meal_type": coverage,
            "coverage_by_category": dict(sorted(cats.items())),
            "approved": sum(1 for d in defs if d.status == "approved"),
            "problems": sum(len(r["problems"]) for r in reports)}
