"""The normalized nutrition record every source is mapped to (Meal Analysis, Phase 1).

A ``NutritionRecord`` is ONE record of ONE source, exactly as that source published it:

* ``ref`` = (source, the source's own record ID). Bahrain ``FOOD_0001`` and USDA ``fdcId 170416`` are different
  namespaces and are never compared, merged or assumed to describe the same food.
* Values are the source's values per its own basis (100 g or 100 ml), with the source's units. Nothing is corrected,
  converted or filled in. A value the source does not give is ``None`` with a status saying why (not defined,
  trace, below a limit, withheld by the dataset's validation, or not reported) - never 0.
* Quality: the source's review status and quality flags are carried unchanged.

Records are immutable (frozen dataclasses, read-only mappings and tuples).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Mapping


class NutritionSourceError(Exception):
    """A nutrition source could not be loaded or used. Nothing from it may be used."""


class Source(str, Enum):
    BAHRAIN_FCT = "bahrain_fct"      # Bahrain Food Composition Database (Ministry of Health, 2025 tables)
    USDA_FDC = "usda_fdc"            # USDA FoodData Central


class FoodKind(str, Enum):
    """What a record describes. A prepared dish or a packaged product is never an individual ingredient."""
    PREPARED_DISH = "prepared_dish"          # composite food as served (Bahrain traditional_dish)
    PACKAGED_PRODUCT = "packaged_product"    # a manufacturer's product (Bahrain market_product, USDA Branded)
    GENERIC_FOOD = "generic_food"            # USDA Foundation / SR Legacy reference foods


class BasisUnit(str, Enum):
    GRAM = "g"
    MILLILITRE = "ml"


class ValueStatus(str, Enum):
    REPORTED = "reported"            # the source gives a number
    NOT_DEFINED = "not_defined"      # printed "ND"
    TRACE = "trace"                  # printed "T"
    BELOW_LIMIT = "below_limit"      # printed "<x": below the reported limit x (the value is NOT x and NOT 0)
    EXCLUDED = "excluded"            # withheld by the dataset's own validation (suspect value)
    NOT_REPORTED = "not_reported"    # the source has no value for this nutrient


class ReviewStatus(str, Enum):
    # Bahrain dataset's own data_status codes
    VERIFIED = "verified"
    VERIFIED_WITH_WARNINGS = "verified_with_warnings"
    NEEDS_MANUAL_REVIEW = "needs_manual_review"
    NO_NUTRIENT_DATA = "no_nutrient_data"
    # USDA data types (USDA's own data, not reviewed by this project)
    REFERENCE_DATA = "reference_data"            # Foundation / SR Legacy
    MANUFACTURER_LABEL = "manufacturer_label"    # Branded (label values reported by the manufacturer)


#: review statuses whose values may be used for calculation (the others need a person to look first)
USABLE_REVIEW_STATUSES = frozenset({ReviewStatus.VERIFIED, ReviewStatus.VERIFIED_WITH_WARNINGS,
                                    ReviewStatus.REFERENCE_DATA, ReviewStatus.MANUFACTURER_LABEL})


@dataclass(frozen=True)
class FoodRef:
    source: Source
    record_id: str

    def __post_init__(self):
        if not isinstance(self.source, Source) or not isinstance(self.record_id, str) or not self.record_id:
            raise ValueError("a FoodRef needs a Source and the source's own record ID")

    def __str__(self) -> str:
        return f"{self.source.value}:{self.record_id}"


@dataclass(frozen=True)
class NutrientValue:
    """One nutrient of one record, per the record's basis. ``value`` is None unless ``status`` is REPORTED."""
    value: float | None
    unit: str | None
    status: ValueStatus
    limit: float | None = None          # BELOW_LIMIT: the printed limit (informational only, never used as a value)
    printed: str | None = None          # the text as printed in the source, when known
    note: str | None = None             # e.g. which USDA nutrient number supplied the value

    def __post_init__(self):
        if (self.status == ValueStatus.REPORTED) != (self.value is not None):
            raise ValueError("a nutrient has a value exactly when its status is 'reported'")
        if self.value is not None and (not isinstance(self.value, (int, float)) or isinstance(self.value, bool)
                                       or self.value != self.value or self.value < 0):
            raise ValueError("a reported nutrient value is a non-negative number")


@dataclass(frozen=True)
class QualityFlag:
    code: str
    severity: str | None
    message: str | None = None
    nutrient: str | None = None


@dataclass(frozen=True)
class NutritionRecord:
    ref: FoodRef
    name: str
    food_kind: FoodKind
    category: str | None
    basis_amount: float
    basis_unit: BasisUnit
    nutrients: Mapping[str, NutrientValue]
    source_name: str
    source_version: str                  # Bahrain database_version / USDA data type + publication date
    review_status: ReviewStatus
    preparation: frozenset[str] = frozenset()      # preparation terms the SOURCE states (never inferred)
    basis_as_printed: str | None = None
    source_checksum: str | None = None             # SHA-256 of the dataset file the record was read from
    quality_flags: tuple[QualityFlag, ...] = ()
    names: tuple[str, ...] = ()                    # the source's own names / aliases / search terms
    details: Mapping[str, str] = field(default_factory=dict)   # page, data-source codes, brand, ... (as given)

    def __post_init__(self):
        if not isinstance(self.ref, FoodRef):
            raise ValueError("ref must be a FoodRef")
        if not isinstance(self.basis_unit, BasisUnit) or not self.basis_amount or self.basis_amount <= 0:
            raise ValueError("a record needs a positive basis in g or ml")
        for k, v in self.nutrients.items():
            if not isinstance(v, NutrientValue):
                raise ValueError(f"nutrient {k} is not a NutrientValue")
        object.__setattr__(self, "nutrients", MappingProxyType(dict(self.nutrients)))
        object.__setattr__(self, "details", MappingProxyType(dict(self.details)))
        object.__setattr__(self, "preparation", frozenset(self.preparation))
        object.__setattr__(self, "quality_flags", tuple(self.quality_flags))
        object.__setattr__(self, "names", tuple(self.names))

    def value(self, key: str) -> NutrientValue:
        """The nutrient as the source gives it; NOT_REPORTED when the source has nothing for it."""
        return self.nutrients.get(key) or NutrientValue(None, None, ValueStatus.NOT_REPORTED)

    @property
    def preparation_state(self) -> str | None:
        return ", ".join(sorted(self.preparation)) or None

    @property
    def usable_for_calculation(self) -> bool:
        return self.review_status in USABLE_REVIEW_STATUSES

    def flagged_nutrients(self) -> frozenset[str]:
        """Nutrients the source's own quality checks flagged as suspicious."""
        return frozenset(f.nutrient for f in self.quality_flags if f.nutrient)

    def missing_nutrients(self, keys) -> tuple[str, ...]:
        return tuple(k for k in keys if self.value(k).status != ValueStatus.REPORTED)

    def has_flag(self, code: str) -> bool:
        return any(f.code == code for f in self.quality_flags)
