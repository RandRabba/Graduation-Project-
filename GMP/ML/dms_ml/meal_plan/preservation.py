"""Meal preservation - mandatory GMP behaviour. For every confirmed meal of the slot's meal type (most recent first):

  1. all foods allowed and the meal fits the slot targets        -> PRESERVED (unchanged, exact original items)
  2. else ONE portion adjustment of ONE item makes it fit          -> MODIFIED (smallest relative change first)
  3. else ONE approved ingredient substitution makes it fit        -> MODIFIED (first item, then rule id)
  4. else                                                          -> not preservable (a new meal may be used)

A whole meal is never replaced while a preserved / modified option exists for the slot: the builder ranks
preserved < modified < new. The confirmed meal history is read only (contracts are frozen) and never modified.
Whether photo-estimated / typed portions may be preserved is an explicit policy decision
(PreservationRules.accept_estimated_portions).
"""
from __future__ import annotations

from collections import Counter

from . import arithmetic
from .arithmetic import dec
from .catalogue import FoodCatalogue
from .contracts import ConfirmedMeal, NutrientRange, SourceMealRef
from .policy import GenerationPolicy
from .portions import ItemSpec, MealOption, grid
from .restrictions import FoodFilter
from .templates import TemplateRegistry


def _items(meal: ConfirmedMeal) -> list[ItemSpec]:
    return [ItemSpec(f"i{n}", it.food_ref, it.amount, it.unit, "preserved") for n, it in enumerate(meal.items, 1)]


def _evaluate(items: list[ItemSpec], catalogue: FoodCatalogue):
    nuts = [arithmetic.item_nutrients(catalogue.food(i.food_ref), i.amount) for i in items]
    return tuple(nuts), arithmetic.total(nuts)


def preserve_meal(meal: ConfirmedMeal, ranges: dict[str, NutrientRange], *, catalogue: FoodCatalogue,
                  food_filter: FoodFilter, registry: TemplateRegistry, policy: GenerationPolicy,
                  exclusions: Counter) -> MealOption | None:
    src = SourceMealRef(meal_record_id=meal.meal_record_id, revision=meal.revision)
    variety = f"meal:{meal.meal_record_id}"
    if not policy.preservation.accept_estimated_portions and not meal.is_measured:
        exclusions["estimated_portions_not_accepted"] += 1
        return None
    items = _items(meal)
    for it in items:
        reason = food_filter.reason(it.food_ref)
        if reason is not None:
            exclusions[f"confirmed_meal_{reason}"] += 1
            return None
        if catalogue.food(it.food_ref).basis_unit != it.unit:
            exclusions["confirmed_meal_unit_differs_from_basis"] += 1
            return None
    nuts, totals = _evaluate(items, catalogue)
    # WHY a change would be needed: the slot-target checks the ORIGINAL meal fails (recorded with every change)
    fixes = tuple(sorted(f"{k}:{v}" for k, v in arithmetic.check_against(totals, ranges).items()
                         if v in ("below", "above")))
    if arithmetic.fits(totals, ranges):
        return MealOption(key=f"P:{meal.meal_record_id}:{meal.revision}", variety_key=variety, origin="preserved",
                          items=tuple(items), item_nutrients=nuts, totals=totals, source_meal=src)

    rules = policy.portion
    best = None
    for r in grid(rules.min_adjustment, rules.max_adjustment, rules.scale_step, skip_one=True):
        for idx, it in enumerate(items):
            new_amount = arithmetic.round_to_step(dec(it.amount) * r, rules.amount_step)
            if new_amount <= 0 or new_amount == it.amount:
                continue
            changed = list(items)
            changed[idx] = ItemSpec(it.item_id, it.food_ref, new_amount, it.unit, "adjusted")
            n2, t2 = _evaluate(changed, catalogue)
            if arithmetic.fits(t2, ranges):
                best = (r, idx, changed, n2, t2, new_amount)
                break
        if best:
            break
    if best:
        r, idx, changed, n2, t2, new_amount = best
        it = items[idx]
        change = dict(kind="portion_adjustment", item_id=it.item_id, from_food_ref=it.food_ref,
                      to_food_ref=it.food_ref, from_amount=it.amount, to_amount=new_amount, unit=it.unit,
                      substitution_rule_id=None, nutrient_effect=arithmetic.effect(totals, t2), fixes=fixes)
        return MealOption(key=f"M:{meal.meal_record_id}:{meal.revision}:portion:{it.item_id}", variety_key=variety,
                          origin="modified", items=tuple(changed), item_nutrients=n2, totals=t2, source_meal=src,
                          change=change, change_size=float(abs(r - 1)))

    for idx, it in enumerate(items):
        for rule in registry.usable_substitutions():
            if rule.from_food_ref != it.food_ref or meal.meal_type not in rule.meal_types:
                continue
            if not food_filter.allowed(rule.to_food_ref) or catalogue.food(rule.to_food_ref).basis_unit != it.unit:
                continue
            new_amount = arithmetic.round_to_step(dec(it.amount) * dec(rule.amount_ratio), rules.amount_step)
            if new_amount <= 0:
                continue
            changed = list(items)
            changed[idx] = ItemSpec(it.item_id, rule.to_food_ref, new_amount, it.unit, "substituted")
            n2, t2 = _evaluate(changed, catalogue)
            if arithmetic.fits(t2, ranges):
                change = dict(kind="ingredient_substitution", item_id=it.item_id, from_food_ref=it.food_ref,
                              to_food_ref=rule.to_food_ref, from_amount=it.amount, to_amount=new_amount,
                              unit=it.unit, substitution_rule_id=rule.rule_id,
                              nutrient_effect=arithmetic.effect(totals, t2), fixes=fixes)
                return MealOption(key=f"M:{meal.meal_record_id}:{meal.revision}:sub:{it.item_id}:{rule.rule_id}",
                                  variety_key=variety, origin="modified", items=tuple(changed), item_nutrients=n2,
                                  totals=t2, source_meal=src, change=change, change_size=1.0)
    exclusions["confirmed_meal_cannot_be_preserved"] += 1
    return None


def preservation_options(meals: tuple[ConfirmedMeal, ...], meal_type: str, ranges: dict[str, NutrientRange], *,
                         catalogue: FoodCatalogue, food_filter: FoodFilter, registry: TemplateRegistry,
                         policy: GenerationPolicy, exclusions: Counter,
                         usable_ids: frozenset[str] | None = None) -> list[MealOption]:
    """usable_ids: meal records the assessment accepted (e.g. not future-dated); None = all."""
    if not policy.preservation.enabled:
        return []
    of_type = sorted((m for m in meals if m.meal_type == meal_type
                      and (usable_ids is None or m.meal_record_id in usable_ids)),
                     key=lambda m: (m.eaten_at, m.meal_record_id, m.revision), reverse=True)
    latest: dict[str, ConfirmedMeal] = {}
    for m in of_type:                                   # newest revision of each record only
        latest.setdefault(m.meal_record_id, m)
    chosen = list(latest.values())[:policy.preservation.max_history_meals_per_type]
    out = []
    for m in chosen:
        opt = preserve_meal(m, ranges, catalogue=catalogue, food_filter=food_filter, registry=registry,
                            policy=policy, exclusions=exclusions)
        if opt is not None:
            out.append(opt)
    return out
