"""USDA FOUNDATION FOODS SOURCE LAYER (Phase 3): the pinned USDA FoodData Central Foundation Foods records exactly as
published (built by scripts/build_usda_foundation_source.py from the official zip; CC0 1.0, attribution requested).

    records = load_usda_foundation_source(path, expected_sha256=USDA_FOUNDATION_SHA256)
    rec = records["usda_fdc:321358"]
    rec.values                     every published nutrient value (USDA id, number, unit, amount, derivation, ...)
    rec.engine_nutrients()         the 5 engine nutrients as FoodNutrient (missing stays not_reported - never zero)
    rec.engine_sources             which USDA nutrient each engine value comes from, and its value basis
    rec.quality_flags              visible notes; estimated / unstated engine values are "medium" flags that a
                                   reviewer must accept explicitly (catalogue_review.food_review_problems)

Value basis (from USDA's own derivation codes; the mapping is explicit and total - an unknown code is "not_stated"):
    measured     analytical, or derived from analytical data       A AR AS DA PAK RKA RPA JA AI MA
    calculated   computed from other analysed nutrients by a       NC NP NR   (e.g. Atwater energy, nitrogen x factor
                 standard method                                              protein, carbohydrate by difference)
    estimated    imputed / borrowed / recipe / label / manufacturer-calculated / assumed zero   (every other code)
    not_stated   no derivation code published
Engine nutrients (the source nutrient used is recorded per food, never hidden):
    energy_kcal     Energy 208 (kcal); if USDA publishes no 208: Atwater specific 958, then Atwater general 957
    carbohydrate_g  Carbohydrate by difference 205; if absent: by summation 205.2
    protein_g 203 · fat_g 204 (total lipid) · fiber_g 291 (total dietary)          - no alternative is substituted
Records are immutable; ``raw()`` gives a fresh copy of the published record. Nothing is converted or computed.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from .contracts import NUTRIENT_KEYS, Contract, FoodNutrient

USDA_FOUNDATION_RELEASE = "2026-10-29"
# SHA-256 of the CANONICAL JSON content (sorted keys, no whitespace): independent of line endings / formatting
USDA_FOUNDATION_SHA256 = "159a58ee9456f6d12fea81e7b735f2aa38cc64f77c7b0875d50b6fd95a777a0d"
USDA_FOUNDATION_PATH = (Path(__file__).resolve().parents[2] / "data" / "usda_foundation"
                        / f"usda_fdc_foundation_{USDA_FOUNDATION_RELEASE}.source.json")

MEASURED = frozenset({"A", "AR", "AS", "DA", "PAK", "RKA", "RPA", "JA", "AI", "MA"})
CALCULATED = frozenset({"NC", "NP", "NR"})
KNOWN_ESTIMATED = frozenset({"BD", "BFAN", "BFCN", "BFFN", "BFFY", "BFNN", "BFNY", "BFPN", "BFPY", "BFSN", "BFSY", "BFYN",
                             "BFYY", "BFZN", "BFZY", "BNA", "CAAN", "CAFN", "CASN", "CAZN", "DI", "FLA", "FLC", "FLM",
                             "JO", "LC", "MC", "ML", "O", "PAE", "PIE", "PIK", "RA", "RC", "RF", "RK", "RKI", "RP", "RPI",
                             "S", "T", "Z", "LCCS", "LCSA", "LCSE", "LCSL", "LCSG", "LCCD", "LCGE", "LCGA", "LCGL"})
ValueBasis = Literal["measured", "calculated", "estimated", "not_stated"]
ENGINE_SOURCES: dict[str, tuple[str, ...]] = {"energy_kcal": ("208", "958", "957"), "carbohydrate_g": ("205", "205.2"),
                                              "protein_g": ("203",), "fat_g": ("204",), "fiber_g": ("291",)}
ENGINE_UNITS = {"energy_kcal": "KCAL", "carbohydrate_g": "G", "protein_g": "G", "fat_g": "G", "fiber_g": "G"}


class UsdaSourceError(ValueError):
    """The source file is not the pinned, well-formed document. Nothing is loaded."""


def value_basis(code: str | None) -> ValueBasis:
    if not code:
        return "not_stated"
    if code in MEASURED:
        return "measured"
    if code in CALCULATED:
        return "calculated"
    if code in KNOWN_ESTIMATED:
        return "estimated"
    return "not_stated"            # a code outside USDA's published table is never trusted


class UsdaValue(Contract):
    nutrient_id: int
    nutrient_number: str | None
    name: str | None
    unit: str | None
    amount: float | None = Field(None, allow_inf_nan=False, description="as published - USDA publishes some negative "
                                                                    "values (e.g. carbohydrate by difference)")
    data_points: float | None = None
    min: float | None = None
    max: float | None = None
    median: float | None = None
    footnote: str | None = None
    derivation_id: int | None = None
    derivation_code: str | None = None
    derivation_description: str | None = None

    @property
    def basis(self) -> ValueBasis:
        return value_basis(self.derivation_code)


class EngineSource(Contract):
    nutrient_number: str | None = Field(description="the USDA nutrient used; None = not published (not_reported)")
    basis: ValueBasis | None = None
    derivation_code: str | None = None


class UsdaFoodRecord(Contract):
    food_ref: str
    food_id: str
    source: Literal["usda_fdc"] = "usda_fdc"
    ndb_number: str | None
    name_en: str
    name_ar: None = None
    usda_category: str | None
    food_type: Literal["generic_food"] = "generic_food"
    publication_date: str
    basis_amount: float = 100.0
    basis_unit: Literal["g"] = "g"
    basis_ambiguous: bool = False
    values: tuple[UsdaValue, ...]
    portions: tuple[dict, ...] = ()
    source_decision: dict
    record_sha256: str
    raw_canonical: str = Field(repr=False)

    # ---- the interface shared with catalogue_source.SourceFoodRecord (review / publish / check) --------------------
    @property
    def data_status(self) -> str:
        return "ok" if any(v.amount is not None for v in self.values) else "no_nutrient_data"

    def raw(self) -> dict[str, Any]:
        return json.loads(self.raw_canonical)

    def _pick(self, key: str) -> UsdaValue | None:
        for number in ENGINE_SOURCES[key]:
            for v in self.values:
                if v.nutrient_number == number and v.amount is not None and v.amount >= 0 \
                        and v.unit == ENGINE_UNITS[key]:
                    return v
        return None

    def _negative(self, key: str) -> list[UsdaValue]:
        """Published NEGATIVE values for an engine nutrient: kept in the record, never used (and never made zero)."""
        return [v for v in self.values if v.nutrient_number in ENGINE_SOURCES[key] and v.amount is not None
                and v.amount < 0]

    @property
    def engine_sources(self) -> dict[str, EngineSource]:
        out = {}
        for key in NUTRIENT_KEYS:
            v = self._pick(key)
            out[key] = EngineSource(nutrient_number=None) if v is None else \
                EngineSource(nutrient_number=v.nutrient_number, basis=v.basis, derivation_code=v.derivation_code)
        return out

    def engine_nutrients(self) -> dict[str, FoodNutrient]:
        out = {}
        for key in NUTRIENT_KEYS:
            v = self._pick(key)
            out[key] = FoodNutrient(state="not_reported") if v is None else FoodNutrient(state="reported",
                                                                                          value=v.amount)
        return out

    @property
    def nutrients(self) -> dict[str, FoodNutrient]:
        return self.engine_nutrients()

    @property
    def quality_flags(self) -> tuple[str, ...]:
        """'<severity>:<code>:<nutrient>'. medium = must be accepted by the reviewer before the food can be reviewed /
        approved (estimated or unstated engine values, energy / carbohydrate from an alternative USDA nutrient);
        info = visible, standard (calculated values)."""
        flags = []
        for key, src in self.engine_sources.items():
            for v in self._negative(key):
                flags.append(f"medium:USDA_NEGATIVE_PUBLISHED_VALUE_{v.nutrient_number}:{key}")
            if src.nutrient_number is None:
                continue
            if src.basis == "estimated":
                flags.append(f"medium:USDA_ESTIMATED_{src.derivation_code}:{key}")
            elif src.basis == "not_stated":
                flags.append(f"medium:USDA_DERIVATION_NOT_STATED:{key}")
            elif src.basis == "calculated":
                flags.append(f"info:USDA_CALCULATED_{src.derivation_code}:{key}")
            if src.nutrient_number != ENGINE_SOURCES[key][0]:
                flags.append(f"medium:USDA_ALTERNATIVE_NUTRIENT_{src.nutrient_number}:{key}")
        return tuple(flags)

    def snapshot_identity(self) -> dict[str, Any]:
        return {"source": "usda_fdc", "source_record_id": self.food_id, "food_kind": "generic_food",
                "source_version": f"USDA FDC Foundation {USDA_FOUNDATION_RELEASE} record {self.record_sha256[:16]}",
                "source_sha256": USDA_FOUNDATION_SHA256}

    def raw_basis(self) -> tuple[float, str, str | None]:
        r = self.raw()
        return float(r["basis_amount"]), r["basis_unit"], None

    def raw_engine_value(self, key: str):
        """(state, value, limit) of an engine nutrient recomputed straight from the raw published record."""
        for number in ENGINE_SOURCES[key]:
            for v in self.raw()["values"]:
                if v["nutrient_number"] == number and v["amount"] is not None and v["amount"] >= 0 \
                        and v["unit"] == ENGINE_UNITS[key]:
                    return "reported", float(v["amount"]), None
        return "not_reported", None, None

    def raw_engine_source(self, key: str):
        """(source nutrient number, derivation code, basis) of an engine nutrient, straight from the raw record
        (None when the value is not reported) - used by the independent checker for the D7 provenance."""
        for number in ENGINE_SOURCES[key]:
            for v in self.raw()["values"]:
                if v["nutrient_number"] == number and v["amount"] is not None and v["amount"] >= 0 \
                        and v["unit"] == ENGINE_UNITS[key]:
                    return number, v.get("derivation_code"), value_basis(v.get("derivation_code"))
        return None


def _canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def load_usda_foundation_source(path=USDA_FOUNDATION_PATH, *, expected_sha256: str = USDA_FOUNDATION_SHA256
                                ) -> dict[str, UsdaFoodRecord]:
    try:
        data = Path(path).read_bytes()
    except OSError:
        raise UsdaSourceError("the USDA Foundation source file cannot be read") from None
    try:
        doc = json.loads(data)
    except ValueError:
        raise UsdaSourceError("the USDA Foundation source file is not JSON") from None
    if hashlib.sha256(_canonical(doc).encode("utf-8")).hexdigest() != expected_sha256:
        raise UsdaSourceError("the USDA Foundation source content does not match the pinned SHA-256")
    if doc.get("source_id") != "usda_fdc_foundation" or doc.get("release") != USDA_FOUNDATION_RELEASE:
        raise UsdaSourceError("not the pinned USDA Foundation release")
    out = {}
    for f in doc["foods"]:
        raw = _canonical(f)
        ref = f"usda_fdc:{f['fdc_id']}"
        if ref in out:
            raise UsdaSourceError(f"duplicate record {ref}")
        out[ref] = UsdaFoodRecord(
            food_ref=ref, food_id=str(f["fdc_id"]), ndb_number=f.get("ndb_number"), name_en=f["description"],
            usda_category=f.get("usda_category"), publication_date=f["publication_date"],
            values=tuple(UsdaValue(**v) for v in f["values"]), portions=tuple(f["portions"]),
            source_decision=f["source_decision"], record_sha256=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            raw_canonical=raw)
    return out
