"""Portion calculation within the policy's limits (PortionRules). No limit is built in: the grid comes from the
policy, and a candidate that cannot meet its slot targets inside the grid is dropped (never stretched).

New meal (template):  one scale s for all scalable components, s on the grid min_scale..max_scale (step scale_step),
                      tried closest to 1 first; amount = reference (s == 1 or non-scalable) else
                      round_half_even(reference x s, amount_step).
Portion adjustment:   one component of a confirmed meal, ratio r on min_adjustment..max_adjustment (r != 1), tried
                      closest to 1 first; amount = round_half_even(original x r, amount_step).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from . import arithmetic
from .arithmetic import dec
from .catalogue import FoodCatalogue
from .contracts import NutrientInterval, NutrientRange, SourceMealRef, TemplateRef
from .policy import PortionRules
from .templates import MealTemplate


@dataclass(frozen=True)
class ItemSpec:
    item_id: str
    food_ref: str
    amount: float
    unit: str
    portion_origin: str


@dataclass(frozen=True)
class MealOption:
    """One candidate meal for one slot (before day assembly)."""
    key: str
    variety_key: str
    origin: str                       # preserved / modified / new
    items: tuple[ItemSpec, ...]
    item_nutrients: tuple[dict, ...]
    totals: dict[str, NutrientInterval]
    template: TemplateRef | None = None
    source_meal: SourceMealRef | None = None
    change: dict | None = None
    familiarity: int = 0
    change_size: float = 0.0

    @property
    def origin_rank(self) -> int:
        return {"preserved": 0, "modified": 1, "new": 2}[self.origin]


def grid(lo: float, hi: float, step: float, *, skip_one: bool = False) -> list[Decimal]:
    lo_d, hi_d, st = dec(lo), dec(hi), dec(step)
    values, v = [], dec(1)
    while v >= lo_d:
        values.append(v)
        v -= st
    v = dec(1) + st
    while v <= hi_d:
        values.append(v)
        v += st
    values = [x for x in values if not (skip_one and x == 1)]
    return sorted(values, key=lambda x: (abs(x - 1), x))


def scaled_amount(reference: float, s: Decimal, step: float) -> float:
    return float(reference) if s == 1 else arithmetic.round_to_step(dec(reference) * s, step)


def fit_template(template: MealTemplate, ranges: dict[str, NutrientRange], rules: PortionRules,
                 catalogue: FoodCatalogue) -> tuple[Decimal, tuple[ItemSpec, ...], tuple[dict, ...], dict] | None:
    """The fitting portion closest to the template's reference portion (None if no permitted portion fits)."""
    fits = fit_template_variants(template, ranges, rules, catalogue, limit=1)
    return fits[0] if fits else None


def fit_template_variants(template: MealTemplate, ranges: dict[str, NutrientRange], rules: PortionRules,
                          catalogue: FoodCatalogue, *, limit: int
                          ) -> list[tuple[Decimal, tuple[ItemSpec, ...], tuple[dict, ...], dict]]:
    """Every PERMITTED portion of the template that meets the slot targets, closest to the reference portion first
    (at most ``limit`` DISTINCT portions). Several variants give the day-level search room to balance the DAILY
    targets with different portions instead of refusing; each variant is still one policy-permitted scale.
    Two scales that round to the same amounts are one portion: the scale closest to 1 is kept and the duplicate does
    not use up the limit (engine < 1.2.0 counted duplicates against ``limit``)."""
    out = []
    seen: set[tuple[float, ...]] = set()
    for s in grid(rules.min_scale, rules.max_scale, rules.scale_step):
        if len(out) >= limit:
            break
        items, nuts = [], []
        ok = True
        for n, c in enumerate(template.components, start=1):
            amount = scaled_amount(c.reference_amount, s, rules.amount_step) if c.scalable else c.reference_amount
            if amount <= 0:
                ok = False
                break
            origin = "scaled" if (c.scalable and s != 1) else "template"
            items.append(ItemSpec(f"i{n}", c.food_ref, amount, c.unit, origin))
            nuts.append(arithmetic.item_nutrients(catalogue.food(c.food_ref), amount))
        if not ok:
            continue
        amounts = tuple(i.amount for i in items)
        if amounts in seen:
            continue
        seen.add(amounts)
        totals = arithmetic.total(nuts)
        if arithmetic.fits(totals, ranges):
            out.append((s, tuple(items), tuple(nuts), totals))
    return out
