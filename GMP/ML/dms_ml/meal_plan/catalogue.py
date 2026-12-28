"""Pinned, read-only food catalogue for meal-plan generation (no pandas, no network).

    catalogue = load_catalogue(path, expected_sha256=...)     strict JSON, verified SHA-256 of the content
    catalogue.food(ref) / catalogue.sha256 / catalogue.usable_refs()
    subset = load_usda_subset(path, expected_sha256=...)       frozen USDA FoodData Central subset (schema below)
    usda_food_snapshots(subset)                                  -> {food_ref: FoodSnapshot}

Sources keep their own namespaces and IDs (``bahrain_fct:FOOD_xxxx``, ``usda_fdc:<fdcId>``); records of different
sources are never merged or compared. Values are the source's per-basis values with explicit states; nothing is
converted (no g <-> ml, no kJ -> kcal) or filled in.

Production status
* PRODUCTION_CATALOGUES is EMPTY: no catalogue has been approved for real patients (Bahrain basis ambiguity, no
  serving sizes, no reviewed allergen data). A catalogue built by catalogue_build.py is labelled
  "synthetic_test" until a reviewed release is pinned here.
* PRODUCTION_USDA_SUBSET is None: no reviewed USDA subset exists. The live USDA client in the System Backend is
  never used for generation (results are not reproducible). Tests use fixture subsets only.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .contracts import (DIETARY_RESTRICTIONS, NUTRIENT_KEYS, SEMVER, SHA256, Contract, DataUse, FoodNutrient,
                        FoodSnapshot, sha256_of)

CATALOGUE_SCHEMA_VERSION = "1.0.0"


class CatalogueError(ValueError):
    """The catalogue / subset file is not the pinned, well-formed document. Nothing is loaded."""


class CatalogueSource(Contract):
    source: Literal["bahrain_fct", "usda_fdc", "synthetic_test"]
    version: str = Field(min_length=1, max_length=120)
    sha256: str | None = Field(None, pattern=SHA256)
    description: str = Field(min_length=1, max_length=300)


class FoodCatalogue(Contract):
    schema_version: Literal["1.0.0"] = CATALOGUE_SCHEMA_VERSION
    catalogue_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{2,60}$")
    version: str = Field(pattern=SEMVER)
    data_use: DataUse
    sources: tuple[CatalogueSource, ...] = Field(min_length=1)
    foods: dict[str, FoodSnapshot] = Field(min_length=1)

    @model_validator(mode="after")
    def _v(self):
        declared = {s.source for s in self.sources}
        for ref, food in self.foods.items():
            if ref != food.food_ref:
                raise ValueError(f"key {ref} differs from food_ref {food.food_ref}")
            if food.source not in declared:
                raise ValueError(f"{ref}: source {food.source} is not declared")
            if self.data_use == "production" and food.source == "synthetic_test":
                raise ValueError("a production catalogue never contains synthetic foods")
        return self

    @property
    def sha256(self) -> str:
        return sha256_of(self)

    def food(self, ref: str) -> FoodSnapshot:
        if ref not in self.foods:
            raise KeyError(f"unknown food {ref!r}")
        return self.foods[ref]

    def usable_refs(self) -> tuple[str, ...]:
        return tuple(sorted(r for r, f in self.foods.items() if f.usable))


def _strict_json(data: bytes):
    def no_dup(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise CatalogueError("duplicate key in JSON")
            out[k] = v
        return out

    def no_constant(name):
        raise CatalogueError(f"non-standard JSON constant {name}")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=no_dup, parse_constant=no_constant)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise CatalogueError("not valid UTF-8 JSON") from None


def load_catalogue(path, *, expected_sha256: str) -> FoodCatalogue:
    """Load a catalogue file; its CONTENT hash (canonical JSON) must equal ``expected_sha256``."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        raise CatalogueError("the catalogue file cannot be read") from None
    try:
        cat = FoodCatalogue.model_validate(_strict_json(raw))
    except ValueError as exc:
        if isinstance(exc, CatalogueError):
            raise
        raise CatalogueError(f"catalogue does not match the contract: {str(exc)[:300]}") from None
    if cat.sha256 != expected_sha256:
        raise CatalogueError("catalogue content does not match the pinned SHA-256")
    return cat


# No catalogue is approved for real patients yet: {catalogue_id: (version, sha256)}.
PRODUCTION_CATALOGUES: dict[str, tuple[str, str]] = {}


def is_production_catalogue(cat: FoodCatalogue) -> bool:
    pin = PRODUCTION_CATALOGUES.get(cat.catalogue_id)
    return cat.data_use == "production" and pin == (cat.version, cat.sha256)


# -------------------------------------------------------------------------------------------------- USDA subset
def _drop_absent(data: dict, names_defaults: dict) -> dict:
    """Optional fields added later are left out of the serialised form when absent, so the content hashes of
    subsets written before they existed do not change."""
    for name in names_defaults:
        if name in data and data[name] in (None, (), [], {}):      # absent, in python or JSON form
            data.pop(name)
    return data


class UsdaDerivation(Contract):
    """How USDA obtained the value (SR Legacy food_nutrient.derivation_id -> food_nutrient_derivation.csv), kept
    VERBATIM. ``stated=False``: the source gives no derivation code for this value (recorded, never guessed)."""
    stated: bool
    code: str | None = Field(None, max_length=10)
    description: str | None = Field(None, max_length=300)

    @model_validator(mode="after")
    def _v(self):
        if self.stated != (self.code is not None):
            raise ValueError("a stated derivation has its code; an unstated one has none")
        return self


class UsdaNutrient(Contract):
    state: Literal["reported", "not_reported"]
    value: float | None = Field(None, ge=0, allow_inf_nan=False)
    nutrient_number: str | None = Field(None, pattern=r"^\d{3}(\.\d)?$", description="USDA nutrient number used")
    unit: str | None = Field(None, max_length=10, description="USDA unit name as published (e.g. KCAL, G, MG)")
    derivation: UsdaDerivation | None = Field(None, description="None = not recorded (subsets before 2026-12-23)")

    @model_validator(mode="after")
    def _v(self):
        if (self.state == "reported") != (self.value is not None and self.nutrient_number is not None):
            raise ValueError("a reported value names its USDA nutrient number; not_reported has neither")
        return self

    @model_serializer(mode="wrap")
    def _ser(self, handler):
        return _drop_absent(handler(self), {"unit": None, "derivation": None})


class UsdaPortion(Contract):
    """A USDA household measure (SR Legacy food_portion.csv) with its gram weight, kept VERBATIM. A measure is a
    description of an amount, NOT a recommended serving."""
    portion_id: int = Field(ge=1)
    seq_num: int | None = None
    amount: float = Field(gt=0, allow_inf_nan=False)
    measure_unit: str = Field(min_length=1, max_length=40)
    modifier: str = Field("", max_length=200)
    portion_description: str = Field("", max_length=200)
    gram_weight: float = Field(gt=0, allow_inf_nan=False)


class UsdaSubsetFood(Contract):
    fdc_id: int = Field(ge=1, le=9_999_999_999)
    description: str = Field(min_length=1, max_length=200)
    data_type: Literal["Foundation", "SR Legacy"]
    publication_date: date
    basis_amount: Literal[100] = 100
    basis_unit: Literal["g"] = "g"
    nutrients: dict[str, UsdaNutrient]
    allergen_review: Literal["reviewed", "unreviewed"] = "unreviewed"
    contains_allergens: tuple[str, ...] = ()
    extra_nutrients: dict[Literal["sugars_g", "sodium_mg"], UsdaNutrient] = Field(
        default_factory=dict, description="source nutrients outside the engine's 5 (kept, not used by the engine)")
    portions: tuple[UsdaPortion, ...] = Field((), description="USDA household measures with gram weights")

    @model_validator(mode="after")
    def _v(self):
        if set(self.nutrients) != set(NUTRIENT_KEYS):
            raise ValueError("every nutrient key is present with an explicit state")
        if self.allergen_review == "unreviewed" and self.contains_allergens:
            raise ValueError("unreviewed allergen data lists no allergens")
        ids = [p.portion_id for p in self.portions]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate portion id")
        return self

    @model_serializer(mode="wrap")
    def _ser(self, handler):
        return _drop_absent(handler(self), {"extra_nutrients": {}, "portions": ()})


class UsdaSubset(Contract):
    """A frozen, reviewed selection of USDA FDC Foundation / SR Legacy records (CC0). Branded records are not
    accepted (label data, per 100 g OR ml)."""
    schema_version: Literal["1.0.0"] = "1.0.0"
    subset_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{2,60}$")
    version: str = Field(pattern=SEMVER)
    fdc_release: str = Field(min_length=1, max_length=60, description="FoodData Central release the data come from")
    data_use: DataUse
    review_status: Literal["reviewed", "unreviewed", "synthetic_test"]
    reviewed_by: str | None = Field(None, max_length=120)
    foods: tuple[UsdaSubsetFood, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _v(self):
        ids = [f.fdc_id for f in self.foods]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate fdc_id")
        if (self.data_use == "synthetic_test") != (self.review_status == "synthetic_test"):
            raise ValueError("synthetic_test subsets are labelled synthetic_test (and only they are)")
        if self.review_status == "reviewed" and not self.reviewed_by:
            raise ValueError("a reviewed subset names its reviewer")
        return self

    @property
    def sha256(self) -> str:
        return sha256_of(self)


PRODUCTION_USDA_SUBSET: tuple[str, str] | None = None     # (version, sha256) once a reviewed subset exists


def load_usda_subset(path, *, expected_sha256: str) -> UsdaSubset:
    try:
        raw = Path(path).read_bytes()
    except OSError:
        raise CatalogueError("the USDA subset file cannot be read") from None
    try:
        subset = UsdaSubset.model_validate(_strict_json(raw))
    except ValueError as exc:
        if isinstance(exc, CatalogueError):
            raise
        raise CatalogueError(f"USDA subset does not match the contract: {str(exc)[:300]}") from None
    if subset.sha256 != expected_sha256:
        raise CatalogueError("USDA subset content does not match the pinned SHA-256")
    return subset


def derivation_flags(f: UsdaSubsetFood) -> tuple[str, ...]:
    """Visible notes on values USDA did not measure: 'info:USDA_ASSUMED_ZERO:<key>' (derivation code Z) and
    'info:USDA_DERIVATION_NOT_STATED:<key>' (no code in the source). Informational - the values are USDA's own."""
    out = []
    for key in NUTRIENT_KEYS:
        d = f.nutrients[key].derivation
        if d is None:
            continue
        if not d.stated:
            out.append(f"info:USDA_DERIVATION_NOT_STATED:{key}")
        elif d.code == "Z":
            out.append(f"info:USDA_ASSUMED_ZERO:{key}")
    return tuple(out)


def usda_food_snapshots(subset: UsdaSubset) -> dict[str, FoodSnapshot]:
    """Subset records -> FoodSnapshots. A record is usable only if the subset itself is reviewed (or a labelled
    test subset); energy / carbohydrate must be reported. Derivation notes become quality_flags (derivation_flags).
    Dietary attributes stay "unknown" and unreviewed allergen data lists nothing (fail closed downstream)."""
    out = {}
    for f in subset.foods:
        reasons = []
        if subset.review_status == "unreviewed":
            reasons.append("usda_subset_unreviewed")
        for key in ("energy_kcal", "carbohydrate_g"):
            if f.nutrients[key].state != "reported":
                reasons.append(f"{key}_not_reported")
        ref = f"usda_fdc:{f.fdc_id}"
        out[ref] = FoodSnapshot(
            food_ref=ref, source="usda_fdc", source_record_id=str(f.fdc_id), name_en=f.description, name_ar=None,
            food_kind="generic_food", basis_amount=100.0, basis_unit="g", basis_status="confirmed",
            nutrients={k: FoodNutrient(state=n.state, value=n.value) for k, n in f.nutrients.items()},
            review_status=f"{f.data_type} ({subset.review_status})", quality_flags=derivation_flags(f),
            source_version=f"{subset.subset_id}@{subset.version} / FDC {subset.fdc_release}",
            source_sha256=subset.sha256,
            allergen_data="reviewed" if f.allergen_review == "reviewed" else "unreviewed",
            contains_allergens=f.contains_allergens if f.allergen_review == "reviewed" else (),
            dietary_attributes={r: "unknown" for r in DIETARY_RESTRICTIONS},
            usable=not reasons, unusable_reasons=tuple(reasons))
    return out
