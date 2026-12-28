"""SAFE CATALOGUE BUILDER (food catalogue Phase 2): source records + APPROVED reviews + APPROVED recipe / snack
definitions -> the existing engine inputs (FoodCatalogue of FoodSnapshots, TemplateRegistry of MealTemplates).

    result = publish(source, reviews, definitions, substitutions, catalogue_id=..., registry_id=..., version=...,
                     data_use=...)
    result.catalogue / result.registry      None when nothing is publishable (the catalogue stays EMPTY)
    result.exclusions                       EVERY source record / definition / rule not published, with reasons

Only approved, complete, valid items are published; nothing is silently skipped, nothing is approved here, and the
meal-generation engine is unchanged (it receives ordinary FoodSnapshots and MealTemplates).

Food    published iff its review is "approved", food_review_problems() is empty (basis decided, servings defined,
        allergens / dietary / nutrition reviewed, required nutrients reported, reviewers permitted, source unchanged).
        The FoodSnapshot keeps the SOURCE values (5 engine nutrients, catalogue_source.engine_nutrients); allergens
        are fail-closed (every code not "does_not_contain" is listed as contained).
Recipe / snack  published iff "approved" by a permitted reviewer, every component references a PUBLISHED food, every
        quantity is documented, every unit equals the food's basis unit (no conversion), no food appears twice, a
        dish is not combined with ingredient components, nothing is unlinked, the serving is complete, the amounts
        fit the template contract, and energy + carbohydrate of one serving are exact.
Substitution  published iff usable (approved WITH a named reviewer, or test_only) and both foods are published.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from . import arithmetic
from .catalogue import CatalogueSource, FoodCatalogue
from .catalogue_recipes import RecipeDefinition
from .catalogue_review import REQUIRED_NUTRIENTS, FoodReview, food_review_problems, reviewer_problem
from .catalogue_source import BFCT_PINNED_SHA256, SourceFoodRecord
from .contracts import DIETARY_RESTRICTIONS, FoodSnapshot, NutrientSource
from .templates import MealTemplate, ReviewRecord, SubstitutionRule, TemplateComponent, TemplateRegistry

KIND = {"traditional_dish": "prepared_dish", "market_product": "packaged_product"}
MAX_COMPONENT_AMOUNT = 2000          # TemplateComponent.reference_amount limit


@dataclass(frozen=True)
class Exclusion:
    item: str                         # food_ref / recipe_id / rule_id
    kind: str                         # food / recipe / snack / substitution
    reasons: tuple[str, ...]


@dataclass
class PublishResult:
    catalogue: FoodCatalogue | None
    registry: TemplateRegistry | None
    exclusions: list[Exclusion] = field(default_factory=list)

    @property
    def published_foods(self) -> tuple[str, ...]:
        return tuple(sorted(self.catalogue.foods)) if self.catalogue else ()

    @property
    def published_templates(self) -> tuple[str, ...]:
        return tuple(t.template_id for t in self.registry.templates) if self.registry else ()


def food_snapshot(record: SourceFoodRecord, review: FoodReview) -> FoodSnapshot:
    attrs = {r: review.dietary.attributes.get(r, "unknown") for r in DIETARY_RESTRICTIONS}
    if getattr(record, "source", "bahrain_fct") == "usda_fdc":       # USDA Foundation record (Phase 3)
        ident = record.snapshot_identity()
        return FoodSnapshot(
            food_ref=record.food_ref, source="usda_fdc", source_record_id=ident["source_record_id"],
            name_en=review.display_name_en or record.name_en, name_ar=review.display_name_ar,
            food_kind=ident["food_kind"], basis_amount=record.basis_amount, basis_unit=record.basis_unit,
            basis_status="confirmed", nutrients=record.engine_nutrients(),
            review_status=f"approved review v{review.version}", quality_flags=record.quality_flags,
            source_version=ident["source_version"], source_sha256=ident["source_sha256"],
            allergen_data="reviewed", contains_allergens=review.allergens.blocking, dietary_attributes=attrs,
            usable=True, unusable_reasons=(),
            # D7: source attribution and value basis of every reported engine value, copied from the record
            nutrient_sources={k: NutrientSource(source_nutrient=s.nutrient_number, basis=s.basis,
                                                derivation_code=s.derivation_code)
                              for k, s in record.engine_sources.items() if s.nutrient_number is not None})
    return FoodSnapshot(
        food_ref=record.food_ref, source="bahrain_fct", source_record_id=record.food_id,
        name_en=review.display_name_en or record.name_en, name_ar=review.display_name_ar or record.name_ar,
        food_kind=KIND[record.food_type], basis_amount=record.basis_amount, basis_unit=record.basis_unit,
        basis_status="confirmed", nutrients=record.engine_nutrients(),
        review_status=f"approved review v{review.version}", quality_flags=record.quality_flags,
        source_version=f"BFCT 2025 record {record.record_sha256[:16]}", source_sha256=BFCT_PINNED_SHA256,
        allergen_data="reviewed", contains_allergens=review.allergens.blocking, dietary_attributes=attrs,
        usable=True, unusable_reasons=())


def _definition_problems(d: RecipeDefinition, foods: dict[str, FoodSnapshot], source: dict, data_use: str,
                         reviewers) -> list[str]:
    out = []
    if d.data_use != data_use:
        out.append("data_use_mismatch")
    if d.status != "approved":
        out.append(f"not_approved:{d.status}")
    if data_use == "production" and not d.categories:
        out.append("categories_missing")
    for cat in d.categories:
        if data_use == "production" and cat.status != "reviewed":
            out.append(f"category_not_reviewed:{cat.category}")
        if cat.reviewed_by and reviewer_problem(cat.reviewed_by, data_use, reviewers):
            out.append(f"reviewer_not_permitted:{cat.reviewed_by}")
    for dec in (d.reviewed, d.approved, d.serving.record if d.serving else None):
        if dec is not None and reviewer_problem(dec.decided_by, data_use, reviewers):
            out.append(f"reviewer_not_permitted:{dec.decided_by}")
    if d.unlinked_ingredients:
        out.append("unlinked_ingredients:" + ",".join(d.unlinked_ingredients)[:120])
    refs = [c.food_ref for c in d.components]
    for ref in sorted({r for r in refs if refs.count(r) > 1}):
        out.append(f"duplicate_food:{ref}")
    roles = [c.role for c in d.components]
    m = d.composition_method
    if m == "analysed_dish" and (roles.count("dish") != 1 or "ingredient" in roles or "food" in roles):
        out.append("double_counting_or_missing_dish" if "ingredient" in roles else "analysed_dish_needs_one_dish")
    if m == "calculated_from_ingredients" and set(roles) - {"ingredient"}:
        out.append("calculated_recipe_has_non_ingredient_component")
    if m == "single_food" and (len(d.components) != 1 or roles != ["food"]):
        out.append("single_food_needs_one_food_component")
    if m == "food_combination" and (len(d.components) < 2 or set(roles) != {"food"}):
        out.append("food_combination_needs_two_or_more_foods")
    for c in d.components:
        if c.food_ref not in source:
            out.append(f"food_not_in_source:{c.food_ref}")
        elif c.food_ref not in foods:
            out.append(f"food_not_published:{c.food_ref}")
        if c.quantity is None:
            out.append(f"quantity_missing:{c.component_id}")
        if c.unit is None:
            out.append(f"unit_missing:{c.component_id}")
        elif c.unit not in ("g", "ml"):
            out.append(f"unit_unsupported:{c.component_id}:{c.unit}")
        elif c.food_ref in foods and foods[c.food_ref].basis_unit != c.unit:
            out.append(f"unit_differs_from_basis:{c.component_id}")
    s = d.serving
    if s is None:
        out.append("serving_missing")
    elif m == "calculated_from_ingredients" and (s.definition != "fraction_of_batch" or not s.servings_per_batch):
        out.append("serving_incomplete:calculated_recipe_needs_servings_per_batch")
    elif m != "calculated_from_ingredients" and s.definition != "as_served_amount":
        out.append("serving_incomplete:amounts_are_per_serving")
    if not any(c.scalable for c in d.components):
        out.append("no_scalable_component")
    return out


def per_serving_amounts(d: RecipeDefinition) -> dict[str, float]:
    """component_id -> amount of ONE serving (batch quantity / servings for calculated recipes)."""
    if d.composition_method == "calculated_from_ingredients":
        n = d.serving.servings_per_batch
        return {c.component_id: float(Fraction(str(c.quantity)) / n) for c in d.components}
    return {c.component_id: c.quantity for c in d.components}


def publish(source: dict[str, SourceFoodRecord], reviews: list[FoodReview], definitions: list[RecipeDefinition],
            substitutions: list[SubstitutionRule] = (), *, catalogue_id: str, registry_id: str, version: str,
            data_use: str, reviewers: dict | None = None) -> PublishResult:
    exclusions: list[Exclusion] = []
    by_ref: dict[str, list[FoodReview]] = {}
    for r in reviews:
        by_ref.setdefault(r.food_ref, []).append(r)
    foods: dict[str, FoodSnapshot] = {}
    for ref, rec in sorted(source.items()):
        rs = by_ref.pop(ref, [])
        if not rs:
            exclusions.append(Exclusion(ref, "food", ("no_review",)))
            continue
        if len(rs) > 1:
            exclusions.append(Exclusion(ref, "food", ("several_reviews_for_one_food",)))
            continue
        review = rs[0]
        reasons = [] if review.status == "approved" else [f"review_not_approved:{review.status}"]
        if review.data_use != data_use:
            reasons.append("data_use_mismatch")
        reasons += food_review_problems(review, rec, reviewers=reviewers)
        if reasons:
            exclusions.append(Exclusion(ref, "food", tuple(sorted(set(reasons)))))
            continue
        foods[ref] = food_snapshot(rec, review)
    for ref in sorted(by_ref):                                   # reviews of foods that are not in the source
        exclusions.append(Exclusion(ref, "food", ("review_for_food_not_in_source",)))

    templates = []
    for d in sorted(definitions, key=lambda x: x.recipe_id):
        reasons = _definition_problems(d, foods, source, data_use, reviewers)
        if not reasons:
            amounts = per_serving_amounts(d)
            if any(not (0 < a <= MAX_COMPONENT_AMOUNT) for a in amounts.values()):
                reasons.append("component_amount_out_of_range")
            else:
                nuts = [arithmetic.item_nutrients(foods[c.food_ref], amounts[c.component_id]) for c in d.components]
                totals = arithmetic.total(nuts)
                for key in REQUIRED_NUTRIENTS:
                    if not totals[key].exact:
                        reasons.append(f"serving_total_not_exact:{key}")
        if not reasons:
            reviewer = d.approved.decided_by
            try:
                templates.append(MealTemplate(
                    template_id=d.template_id, version=d.version, name_en=d.name_en, name_ar=d.name_ar,
                    meal_types=d.meal_types, categories=d.categories,
                    components=tuple(TemplateComponent(component_id=f"c{n}", food_ref=c.food_ref,
                                                       reference_amount=amounts[c.component_id], unit=c.unit,
                                                       scalable=c.scalable)
                                     for n, c in enumerate(d.components, 1)),
                    review=ReviewRecord(status="synthetic_test" if data_use == "synthetic_test" else "reviewed",
                                        reviewed_by=reviewer, reviewed_at=d.approved.decided_at.isoformat()),
                    approval="test_only" if data_use == "synthetic_test" else "approved",
                    source="; ".join(d.sources)[:200], data_use=data_use))
            except ValueError as exc:
                reasons.append(f"template_contract:{str(exc).splitlines()[-1][:120]}")
        if reasons:
            exclusions.append(Exclusion(d.recipe_id, d.kind, tuple(dict.fromkeys(reasons))))

    rules = []
    for s in sorted(substitutions, key=lambda x: x.rule_id):
        reasons = []
        if s.data_use != data_use:
            reasons.append("data_use_mismatch")
        if s.approval != ("test_only" if data_use == "synthetic_test" else "approved"):
            reasons.append(f"not_approved:{s.approval}")
        if s.review is not None and reviewer_problem(s.review.reviewed_by or "", data_use, reviewers):
            reasons.append(f"reviewer_not_permitted:{s.review.reviewed_by}")
        if data_use == "production" and s.review is None:
            reasons.append("no_named_reviewer")
        for ref in (s.from_food_ref, s.to_food_ref):
            if ref not in foods:
                reasons.append(f"food_not_published:{ref}")
        if reasons:
            exclusions.append(Exclusion(s.rule_id, "substitution", tuple(reasons)))
        else:
            rules.append(s)

    if not foods:
        return PublishResult(None, None, exclusions)
    # declare exactly the sources of the published foods (a USDA-only catalogue never names Bahrain)
    present = {f.source for f in foods.values()}
    sources = []
    if "bahrain_fct" in present or not present:
        sources.append(CatalogueSource(source="bahrain_fct", version="BFCT 2025 (First Edition)", sha256=BFCT_PINNED_SHA256,
                                       description="Bahrain Food Composition Tables 2025 - approved, reviewed records only"))
    if "usda_fdc" in present:
        from .catalogue_source_usda import USDA_FOUNDATION_RELEASE, USDA_FOUNDATION_SHA256
        sources.append(CatalogueSource(source="usda_fdc", version=f"FoodData Central Foundation {USDA_FOUNDATION_RELEASE}",
                                       sha256=USDA_FOUNDATION_SHA256,
                                       description="USDA FoodData Central Foundation Foods (CC0 1.0) - approved, reviewed "
                                                   "records only"))
    catalogue = FoodCatalogue(catalogue_id=catalogue_id, version=version, data_use=data_use, sources=tuple(sources),
                              foods=foods)
    registry = TemplateRegistry(registry_id=registry_id, version=version, data_use=data_use,
                                templates=tuple(templates), substitutions=tuple(rules))
    return PublishResult(catalogue, registry, exclusions)
