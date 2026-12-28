"""SOURCE FOOD RECORD LAYER (food catalogue Phase 2): the frozen BFCT 2025 records exactly as published.

    records = load_bfct_source(path)                      pinned SHA-256; strict JSON; never writes
    rec = records["bahrain_fct:FOOD_0038"]
    rec.nutrients["sodium_mg"]                            all 38 source nutrients, each with state / value / unit
    rec.raw()                                             a fresh copy of the ORIGINAL source record (lossless)

Rules
* Nothing is changed: IDs, Arabic / English names, aliases, printed names, category, basis (as stored AND as printed),
  every nutrient value with its unit and printed text, annotations, source references (document, pages, rows, data
  source per table, data status, verification), the recipe annex text, quality flags, excluded values and duplicate
  groups are kept. ``raw_canonical`` holds the whole source record; tests prove every record round-trips.
* Value states: value present -> reported; annotation not_defined / trace / below_limit (with its limit) / excluded ->
  that state; neither -> not_reported. A state never becomes a number; nothing is converted (no kJ -> kcal, no
  ml <-> g, no unit change).
* Immutable: records are frozen models; nested source data is only reachable as copies (``raw()``), so the review
  workflow can never edit a source value.
* Backward compatible: the engine-facing FoodSnapshot (5 nutrients, contracts.NUTRIENT_KEYS) is unchanged; the
  38-nutrient view is an ADDITIONAL layer. ``engine_nutrients()`` gives exactly the 5 FoodNutrient values that
  catalogue_build.bahrain_food_snapshots produces (tested).
* Recipe annex: ``recipe_text`` is the source text verbatim. Quantities parsed from it (``parsed_items``) are
  SUGGESTIONS marked "unverified" - never facts, never used for nutrition.

This module imports only the standard library, pydantic and this package (no pandas): it may be used at runtime.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from .contracts import NUTRIENT_KEYS, Contract, FoodNutrient, canonical_json

BFCT_PINNED_SHA256 = "8d63f77cd2b024f5e296981acd9f23ac07b9b318511dd9afd35896685c7af74a"   # = food_data.bahrain_fct
SOURCE = "bahrain_fct"
ENGINE_KEY = {"energy_kcal": "energy_kcal", "carbohydrate_g": "carbohydrate_g", "protein_g": "protein_g",
              "fat_g": "fat_g", "fiber_g": "fiber_g"}           # engine key -> source key (identical names)
SourceState = Literal["reported", "not_defined", "trace", "below_limit", "excluded", "not_reported"]


class SourceError(ValueError):
    """The file is not the pinned BFCT document or is malformed. Nothing is loaded."""


class SourceNutrient(Contract):
    key: str
    state: SourceState
    value: float | None = None
    limit: float | None = None
    unit: str | None = Field(description="the source's unit for this nutrient (nutrient_definitions; None where "
                                         "the source gives none), never converted")
    printed: str | None = Field(None, description="the cell text as printed in the source")
    published_for_type: bool = Field(description="does the source publish this nutrient for this food type?")


class ParsedItem(Contract):
    """One recipe-annex line. ``quantity`` / ``unit`` are an AUTOMATIC reading of the text: unverified."""
    text: str
    quantity: float | None = None
    unit: str | None = None
    name: str | None = None
    verification: Literal["unverified"] = "unverified"
    issue: str | None = Field(None, description="why no quantity could be read (missing amount / unit)")


class SourceFoodRecord(Contract):
    food_ref: str
    food_id: str
    source: Literal["bahrain_fct"] = SOURCE
    record_sha256: str = Field(description="SHA-256 of the canonical JSON of the source record")
    name_en: str
    name_ar: str | None
    aliases: tuple[str, ...]
    category: str
    subcategory: str | None
    food_type: Literal["traditional_dish", "market_product"]
    basis_amount: float
    basis_unit: str
    basis_as_printed: str | None
    basis_ambiguous: bool = Field(description="the printed basis mentions ml for a record stored per g "
                                              "(needs a human basis decision)")
    data_status: str
    quality_flags: tuple[str, ...] = Field(description="'<severity>:<code>:<nutrient>' as in the source")
    nutrients: dict[str, SourceNutrient]
    recipe_text: str | None = Field(description="recipe annex ingredients EXACTLY as printed")
    parsed_items: tuple[ParsedItem, ...] = ()
    raw_canonical: str = Field(repr=False, description="the whole source record (canonical JSON)")

    def raw(self) -> dict[str, Any]:
        """A fresh copy of the original source record."""
        return json.loads(self.raw_canonical)

    def engine_nutrients(self) -> dict[str, FoodNutrient]:
        """The 5 engine nutrients as FoodNutrient (identical to catalogue_build.bahrain_food_snapshots)."""
        out = {}
        for key in NUTRIENT_KEYS:
            n = self.nutrients.get(ENGINE_KEY[key])
            if n is None or n.state == "not_reported" or (n.state == "below_limit" and n.limit is None):
                out[key] = FoodNutrient(state="not_reported")
            elif n.state == "reported":
                out[key] = FoodNutrient(state="reported", value=n.value)
            elif n.state == "below_limit":
                out[key] = FoodNutrient(state="below_limit", limit=n.limit)
            else:
                out[key] = FoodNutrient(state=n.state)
        return out

    @property
    def missing_quantities(self) -> tuple[str, ...]:
        return tuple(p.text for p in self.parsed_items if p.quantity is None)


_ITEM = re.compile(r"^\s*(?P<q>\d+(?:\.\d+)?)\s*(?P<u>g|kg|ml|l)\s+(?P<n>.+?)\s*\.?\s*$", re.IGNORECASE)
_NUMBER_ONLY = re.compile(r"^\s*\d+(?:\.\d+)?\s+\S")


def parse_item(text: str) -> ParsedItem:
    m = _ITEM.match(text)
    if m:
        return ParsedItem(text=text, quantity=float(m.group("q")), unit=m.group("u").lower(),
                          name=m.group("n").strip(" ."))
    issue = "number without a unit" if _NUMBER_ONLY.match(text) else "no quantity"
    return ParsedItem(text=text, issue=issue)


def _strict_json(data: bytes):
    def no_dup(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise SourceError("duplicate key in JSON")
            out[k] = v
        return out
    def no_constant(name):
        raise SourceError(f"non-standard JSON constant {name}")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=no_dup, parse_constant=no_constant)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise SourceError("not valid UTF-8 JSON") from None


def _nutrient(key: str, f: dict, definitions: dict) -> SourceNutrient:
    d = definitions.get(key, {})
    value = f.get("nutrients", {}).get(key)
    ann = f.get("nutrient_annotations", {}).get(key)
    printed = f.get("printed_values", {}).get(key)
    published = f["food_type"] in d.get("available_for", [f["food_type"]])
    if value is not None:
        return SourceNutrient(key=key, state="reported", value=float(value), unit=d.get("unit"),
                              printed=printed, published_for_type=published)
    if ann:
        return SourceNutrient(key=key, state=ann["status"], limit=ann.get("limit"), unit=d.get("unit"),
                              printed=ann.get("printed", printed), published_for_type=published)
    return SourceNutrient(key=key, state="not_reported", unit=d.get("unit"), printed=printed,
                          published_for_type=published)


def source_records(document: dict) -> dict[str, SourceFoodRecord]:
    keys = document["nutrient_keys"]
    definitions = document["nutrient_definitions"]
    out = {}
    for f in document["foods"]:
        recipe = f.get("recipe_ingredients") or None
        basis = f["nutritional_basis"]
        printed = basis.get("as_printed")
        ambiguous = basis["unit"] == "g" and "ml" in (printed or "").lower().replace("mlt", "ml")
        ref = f"{SOURCE}:{f['food_id']}"
        out[ref] = SourceFoodRecord(
            food_ref=ref, food_id=f["food_id"], record_sha256=hashlib.sha256(canonical_json(f).encode()).hexdigest(),
            name_en=f["canonical_name_en"], name_ar=f.get("canonical_name_ar"), aliases=tuple(f.get("aliases") or ()),
            category=f["category"], subcategory=f.get("subcategory"), food_type=f["food_type"],
            basis_amount=float(basis["amount"]), basis_unit=basis["unit"], basis_as_printed=printed,
            basis_ambiguous=ambiguous, data_status=f["source_information"]["data_status"],
            quality_flags=tuple(f"{q['severity']}:{q['code']}:{q.get('nutrient')}" for q in f.get("quality_flags", [])),
            nutrients={k: _nutrient(k, f, definitions) for k in keys},
            recipe_text=recipe["ingredients_as_printed"] if recipe else None,
            parsed_items=tuple(parse_item(t) for t in recipe["ingredient_items"]) if recipe else (),
            raw_canonical=canonical_json(f))
    return out


def load_bfct_source(path, *, expected_sha256: str = BFCT_PINNED_SHA256) -> dict[str, SourceFoodRecord]:
    """Read the BFCT JSON (never written). A file with any other content is refused."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        raise SourceError("the BFCT file cannot be read") from None
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise SourceError("the BFCT file does not match the pinned SHA-256")
    return source_records(_strict_json(raw))
