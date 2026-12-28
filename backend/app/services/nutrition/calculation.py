"""Portion nutrient calculation (Meal Analysis, Phase 1).

    calculate_portion(record, Portion(150, "g"))             -> PortionNutrients
    calculate_portion(record, Portion(250, "ml"), density)   -> only with a VerifiedDensity when units differ
    total_nutrients([portion_a, portion_b, ...])             -> MealTotals (complete / partial per nutrient)

* amount = value_per_basis x portion / basis_amount (basis 100 g -> amount = per100g x grams / 100).
* The portion must be in the record's basis unit. g and ml are never interchanged, unless a VerifiedDensity
  (g per ml, with the source it comes from) is supplied by the caller; then the conversion is recorded.
* A nutrient the record does not report stays missing (None) with the source's reason. It is never treated as 0.
* Totals add only reported amounts and say, per nutrient, whether every component contributed (complete) or not
  (partial, with the components that are missing it).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

from .models import BasisUnit, NutritionRecord, ValueStatus


class CalculationError(ValueError):
    """The portion cannot be calculated from this record (invalid amount or incompatible units)."""


def _positive(x, what) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0:
        raise CalculationError(f"{what} must be a positive finite number")
    return float(x)


@dataclass(frozen=True)
class Portion:
    amount: float
    unit: BasisUnit

    def __post_init__(self):
        object.__setattr__(self, "amount", _positive(self.amount, "portion amount"))
        try:
            object.__setattr__(self, "unit", BasisUnit(self.unit))
        except ValueError:
            raise CalculationError(f"portion unit {self.unit!r} is not g or ml") from None


@dataclass(frozen=True)
class VerifiedDensity:
    """Grams per millilitre for ONE food, with where the figure comes from. Never a default."""
    g_per_ml: float
    source: str

    def __post_init__(self):
        object.__setattr__(self, "g_per_ml", _positive(self.g_per_ml, "density"))
        if not isinstance(self.source, str) or not self.source.strip():
            raise CalculationError("a verified density needs its source")


@dataclass(frozen=True)
class NutrientAmount:
    amount: float | None          # None = missing (never 0 in disguise)
    unit: str | None
    status: ValueStatus           # the source's status for this nutrient


@dataclass(frozen=True)
class PortionNutrients:
    record_ref: str
    record_name: str
    source_version: str
    portion: Portion
    basis_amount_used: float      # the portion expressed in the record's basis unit
    basis_unit: BasisUnit
    nutrients: Mapping[str, NutrientAmount]
    conversion: str | None = None  # set only when a verified density was used

    def __post_init__(self):
        object.__setattr__(self, "nutrients", MappingProxyType(dict(self.nutrients)))

    def missing(self) -> tuple[str, ...]:
        return tuple(k for k, v in self.nutrients.items() if v.amount is None)


def calculate_portion(record: NutritionRecord, portion: Portion, density: VerifiedDensity | None = None,
                      nutrient_keys=None) -> PortionNutrients:
    if not isinstance(portion, Portion):
        raise CalculationError("portion must be a Portion")
    conversion = None
    if portion.unit == record.basis_unit:
        amount_in_basis = portion.amount
    elif density is None:
        raise CalculationError(f"{record.ref}: values are per {record.basis_amount:g} {record.basis_unit.value}; the "
                               f"portion is in {portion.unit.value}. g and ml are not interchangeable without a "
                               f"verified density")
    elif portion.unit == BasisUnit.MILLILITRE:          # ml -> g
        amount_in_basis = portion.amount * density.g_per_ml
        conversion = f"{portion.amount:g} ml x {density.g_per_ml:g} g/ml ({density.source})"
    else:                                               # g -> ml
        amount_in_basis = portion.amount / density.g_per_ml
        conversion = f"{portion.amount:g} g / {density.g_per_ml:g} g/ml ({density.source})"
    factor = amount_in_basis / record.basis_amount
    keys = tuple(nutrient_keys) if nutrient_keys is not None else tuple(record.nutrients)
    out = {}
    for k in keys:
        v = record.value(k)
        out[k] = NutrientAmount(v.value * factor if v.status == ValueStatus.REPORTED else None, v.unit, v.status)
    return PortionNutrients(str(record.ref), record.name, record.source_version, portion, amount_in_basis,
                            record.basis_unit, out, conversion)


@dataclass(frozen=True)
class NutrientTotal:
    amount: float | None          # sum of the reported amounts; None if no component reported it
    unit: str | None
    complete: bool                # True only if EVERY component reported this nutrient
    components_included: int
    components_total: int
    missing_from: tuple[str, ...] = ()   # record refs of the components that did not report it


@dataclass(frozen=True)
class MealTotals:
    nutrients: Mapping[str, NutrientTotal]
    components: tuple[str, ...]
    complete: bool = field(default=False)   # True only if every nutrient is complete

    def __post_init__(self):
        object.__setattr__(self, "nutrients", MappingProxyType(dict(self.nutrients)))


def total_nutrients(portions, nutrient_keys=None) -> MealTotals:
    portions = tuple(portions)
    if not portions:
        raise CalculationError("no components to total")
    if nutrient_keys is None:
        keys = []
        for p in portions:
            keys += [k for k in p.nutrients if k not in keys]
    else:
        keys = list(nutrient_keys)
    totals = {}
    for k in keys:
        units = {p.nutrients[k].unit for p in portions if k in p.nutrients and p.nutrients[k].amount is not None}
        if len(units) > 1:
            raise CalculationError(f"{k}: components report different units {sorted(map(str, units))}")
        present = [p for p in portions if k in p.nutrients and p.nutrients[k].amount is not None]
        missing = tuple(p.record_ref for p in portions if p not in present)
        totals[k] = NutrientTotal(
            amount=sum(p.nutrients[k].amount for p in present) if present else None,
            unit=next(iter(units)) if units else None, complete=not missing,
            components_included=len(present), components_total=len(portions), missing_from=missing)
    return MealTotals(totals, tuple(p.record_ref for p in portions), all(t.complete for t in totals.values()))
