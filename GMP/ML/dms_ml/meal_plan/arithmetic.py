"""Generator-side nutrient arithmetic (Decimal). The validator re-implements the same rules independently with
fractions.Fraction (validator.py) and never calls this module.

Rules
* item value = round_half_even(per_basis x amount / basis_amount, 0.01)            (state 'reported')
* below_limit: [0, round_up(limit x amount / basis_amount, 0.01)]                    (the value is NOT the limit)
* trace / not_defined / excluded / not_reported: [0, unknown]                        (never 0)
* totals: lower = sum of lowers; upper = sum of uppers, unknown if any is unknown; exact iff every part is exact
"""
from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_HALF_EVEN, Decimal

from .contracts import NUTRIENT_KEYS, FoodSnapshot, NutrientInterval, NutrientRange

CENT = Decimal("0.01")


def dec(x: float | int | str) -> Decimal:
    return Decimal(str(x))


def item_nutrients(food: FoodSnapshot, amount: float) -> dict[str, NutrientInterval]:
    factor = dec(amount) / dec(food.basis_amount)
    out = {}
    for key in NUTRIENT_KEYS:
        n = food.nutrients[key]
        if n.state == "reported":
            v = float((dec(n.value) * factor).quantize(CENT, ROUND_HALF_EVEN))
            out[key] = NutrientInterval(lower=v, upper=v, exact=True)
        elif n.state == "below_limit":
            up = float((dec(n.limit) * factor).quantize(CENT, ROUND_CEILING))
            out[key] = NutrientInterval(lower=0.0, upper=up, exact=False)
        else:
            out[key] = NutrientInterval(lower=0.0, upper=None, exact=False)
    return out


def total(parts: list[dict[str, NutrientInterval]]) -> dict[str, NutrientInterval]:
    out = {}
    for key in NUTRIENT_KEYS:
        ivs = [p[key] for p in parts]
        lower = float(sum((dec(i.lower) for i in ivs), Decimal(0)))
        uppers = [i.upper for i in ivs]
        upper = None if any(u is None for u in uppers) else float(sum((dec(u) for u in uppers), Decimal(0)))
        out[key] = NutrientInterval(lower=lower, upper=upper, exact=all(i.exact for i in ivs))
    return out


def check_against(totals: dict[str, NutrientInterval], ranges: dict[str, NutrientRange]) -> dict[str, str]:
    """within / below / above for targeted nutrients (their totals must be exact); not_targeted otherwise."""
    out = {}
    for key in NUTRIENT_KEYS:
        r = ranges.get(key)
        if r is None:
            out[key] = "not_targeted"
            continue
        t = totals[key]
        if not t.exact:
            raise ValueError(f"{key} is targeted but its total is not exact")
        if r.minimum is not None and t.lower < r.minimum:
            out[key] = "below"
        elif r.maximum is not None and t.lower > r.maximum:
            out[key] = "above"
        else:
            out[key] = "within"
    return out


def fits(totals: dict[str, NutrientInterval], ranges: dict[str, NutrientRange]) -> bool:
    try:
        return all(v in ("within", "not_targeted") for v in check_against(totals, ranges).values())
    except ValueError:
        return False


def round_to_step(amount: Decimal, step: float) -> float:
    s = dec(step)
    return float((amount / s).quantize(Decimal(1), ROUND_HALF_EVEN) * s)


def effect(before: dict[str, NutrientInterval], after: dict[str, NutrientInterval]) -> dict[str, float]:
    return {k: float(dec(after[k].lower) - dec(before[k].lower)) for k in NUTRIENT_KEYS
            if before[k].exact and after[k].exact}
