"""CANDIDATE CATALOGUE (production-readiness workstream 2): one complete, validated REVIEW VIEW of every food, built
from the single sources of truth - the pinned source records, the food reviews and the allergen evidence set.

    cat = build_candidate_catalogue(source, reviews, evidence, catalogue_id=..., version=...)
    problems = validate_candidate_catalogue(cat, source, reviews, evidence)       (empty = consistent)

It is NOT an engine input and cannot become one: the engine only reads a FoodCatalogue produced by catalogue_publish
from APPROVED reviews (and, in production, pinned in PRODUCTION_CATALOGUES). This module therefore introduces no
second catalogue and no second source of truth; it lays out, per food, what is known, from where, how reliable it is
and what still needs a decision:

    canonical id, names, aliases, ingredients (as documented), household measures, basis, the 5 engine nutrients with
    their source nutrient / value basis / derivation code (D7; missing stays missing - never 0), allergen status per
    Annex II group from the evidence (present / may_contain / absent / unknown / conflict), quality flags,
    completeness, review status and approval status ("approved" only when the food review is approved).
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import Field

from .allergen_evidence import ALLERGEN_GROUPS, AllergenEvidenceSet, resolve
from .catalogue_review import FoodReview
from .catalogue_source_usda import ENGINE_UNITS
from .contracts import ID, NUTRIENT_KEYS, SEMVER, Contract, DataUse, sha256_of

CANDIDATE_CATALOGUE_VERSION = "1.0.0"


class CandidateNutrient(Contract):
    state: str
    value: float | None = None
    unit: str
    source_nutrient: str | None = None
    basis: Literal["measured", "calculated", "estimated", "not_stated"] | None = None
    derivation_code: str | None = None
    needs_acceptance: bool = False          # estimated / not stated / alternative nutrient (D1 / D3 / D7)


class CandidateAllergen(Contract):
    status: Literal["present", "may_contain", "absent", "unknown", "conflict"]
    evidence_ids: tuple[str, ...] = ()
    pending_evidence_ids: tuple[str, ...] = ()


class CandidatePortion(Contract):
    description: str
    gram_weight: float = Field(gt=0)
    source: str


class CandidateFood(Contract):
    canonical_id: str = Field(min_length=3, max_length=40)
    name_en: str
    name_ar: str | None = None
    aliases: tuple[str, ...] = ()
    source: str
    source_record_id: str
    source_record_sha256: str
    source_category: str | None = None
    composition: Literal["single_commodity_fresh", "single_commodity_other", "processed_or_multi_ingredient"]
    ingredients: tuple[str, ...] = Field(description="as documented by the source; empty = not published")
    ingredients_note: str
    basis_amount: float
    basis_unit: str
    portions: tuple[CandidatePortion, ...] = ()
    nutrients: dict[str, CandidateNutrient]
    allergens: dict[str, CandidateAllergen]
    quality_flags: tuple[str, ...] = ()
    completeness: dict[str, int | list]
    review_status: str
    approval_status: Literal["not_approved", "approved"]
    production_usable: bool = False


class CandidateCatalogue(Contract):
    schema_version: Literal["1.0.0"] = CANDIDATE_CATALOGUE_VERSION
    catalogue_id: str = Field(pattern=ID)
    version: str = Field(pattern=SEMVER)
    data_use: DataUse
    status: Literal["candidate"] = "candidate"
    allergen_evidence: str = Field(description="evidence set id@version and sha256")
    foods: tuple[CandidateFood, ...]

    @property
    def sha256(self) -> str:
        return sha256_of(self)


def _composition(ref, evidence: AllergenEvidenceSet) -> str:
    methods = {e.method_id for e in evidence.for_food(ref) if e.status == "absent"}
    if "single-commodity-absence-v1" in methods:
        return "single_commodity_fresh"
    if "single-commodity-absence-no-cross-contact-v1" in methods:
        return "single_commodity_other"
    return "processed_or_multi_ingredient"


def build_candidate_catalogue(source: dict, reviews: list[FoodReview], evidence: AllergenEvidenceSet, *,
                              catalogue_id: str, version: str, data_use: str = "production") -> CandidateCatalogue:
    foods = []
    for rv in sorted(reviews, key=lambda r: r.food_ref):
        rec = source[rv.food_ref]
        srcs = rec.engine_sources
        nutrients = {}
        flags = rec.quality_flags
        for k in NUTRIENT_KEYS:
            n = rec.engine_nutrients()[k]
            s = srcs[k]
            medium = any(f.startswith("medium:") and f.endswith(f":{k}") for f in flags)
            nutrients[k] = CandidateNutrient(state=n.state, value=n.value, unit=ENGINE_UNITS[k],
                                             source_nutrient=s.nutrient_number, basis=s.basis,
                                             derivation_code=s.derivation_code, needs_acceptance=medium)
        st = resolve(rv.food_ref, evidence)
        allergens = {g: CandidateAllergen(status=st.groups[g].status, evidence_ids=st.groups[g].evidence_ids,
                                          pending_evidence_ids=st.groups[g].pending) for g in ALLERGEN_GROUPS}
        comp = _composition(rv.food_ref, evidence)
        single = comp != "processed_or_multi_ingredient"
        portions = tuple(CandidatePortion(
            description=" ".join(str(x) for x in (p.get("amount"), p.get("measure_unit"), p.get("modifier"),
                                                  p.get("portion_description")) if x not in (None, "")).strip(),
            gram_weight=p["gram_weight"], source="USDA household measure (a measure, not a recommended serving)")
            for p in rec.portions if p.get("gram_weight"))
        missing = [k for k in NUTRIENT_KEYS if nutrients[k].state != "reported"]
        foods.append(CandidateFood(
            canonical_id=rv.food_ref, name_en=rv.display_name_en or rec.name_en, name_ar=rv.display_name_ar,
            aliases=tuple(f"{a.text} ({a.lang})" for a in rv.aliases), source=rec.source,
            source_record_id=rec.food_id, source_record_sha256=rec.record_sha256, source_category=rec.usda_category,
            composition=comp, ingredients=(rv.food_ref,) if single else (),
            ingredients_note="single unprocessed commodity: the record is its own ingredient" if single else
            "ingredient statement not published by the source (processed or multi-ingredient food)",
            basis_amount=rec.basis_amount, basis_unit=rec.basis_unit, portions=portions, nutrients=nutrients,
            allergens=allergens, quality_flags=flags,
            completeness={"engine_nutrients_reported": 5 - len(missing), "missing_nutrients": missing,
                          "allergen_groups_resolved": sum(1 for g in ALLERGEN_GROUPS
                                                          if st.groups[g].status in ("present", "may_contain",
                                                                                     "absent")),
                          "allergen_groups_unknown": len(st.by_status("unknown")),
                          "allergen_conflicts": len(st.by_status("conflict")),
                          "values_needing_acceptance": sum(1 for k in NUTRIENT_KEYS if nutrients[k].needs_acceptance),
                          "household_measures": len(portions)},
            review_status=rv.status, approval_status="approved" if rv.status == "approved" else "not_approved",
            production_usable=False))
    return CandidateCatalogue(catalogue_id=catalogue_id, version=version, data_use=data_use,
                              allergen_evidence=f"{evidence.evidence_set_id}@{evidence.version} {evidence.sha256}",
                              foods=tuple(foods))


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def validate_candidate_catalogue(cat: CandidateCatalogue, source: dict, reviews: list[FoodReview],
                                 evidence: AllergenEvidenceSet) -> list[str]:
    """Independent checks; every problem is listed (empty list = consistent)."""
    p = []
    ids = [f.canonical_id for f in cat.foods]
    for i in sorted({i for i in ids if ids.count(i) > 1}):
        p.append(f"duplicate canonical id {i}")
    recs = [(f.source, f.source_record_id) for f in cat.foods]
    for r in sorted({r for r in recs if recs.count(r) > 1}):
        p.append(f"duplicate source record {r}")
    names = [_norm(f.name_en) for f in cat.foods]
    for n in sorted({n for n in names if names.count(n) > 1}):
        p.append(f"duplicate food name '{n}'")
    by_ref = {r.food_ref: r for r in reviews}
    refs = set(ids)
    for f in cat.foods:
        rec = source.get(f.canonical_id)
        if rec is None:
            p.append(f"{f.canonical_id}: not a source record")
            continue
        if f.source_record_sha256 != rec.record_sha256:
            p.append(f"{f.canonical_id}: source record changed")
        if f.basis_unit not in ("g", "ml") or (f.basis_amount, f.basis_unit) != (rec.raw_basis()[0], rec.raw_basis()[1]):
            p.append(f"{f.canonical_id}: basis differs from the source or unsupported unit")
        for k in NUTRIENT_KEYS:
            n = f.nutrients[k]
            if n.unit != ENGINE_UNITS[k]:
                p.append(f"{f.canonical_id} {k}: unit {n.unit} != {ENGINE_UNITS[k]}")
            state, value, _ = rec.raw_engine_value(k)
            if (n.state, n.value) != (state, value):
                p.append(f"{f.canonical_id} {k}: {n.state}/{n.value} != source {state}/{value}")
            if n.state != "reported" and n.value is not None:
                p.append(f"{f.canonical_id} {k}: a missing value carries a number")
            raw = rec.raw_engine_source(k)
            got = None if n.source_nutrient is None else (n.source_nutrient, n.derivation_code, n.basis)
            if got != (None if raw is None else raw):
                p.append(f"{f.canonical_id} {k}: provenance {got} != source {raw}")
        if set(f.allergens) != set(ALLERGEN_GROUPS):
            p.append(f"{f.canonical_id}: allergen groups incomplete or unknown codes")
        st = resolve(f.canonical_id, evidence)
        for g in ALLERGEN_GROUPS:
            if g in f.allergens and f.allergens[g].status != st.groups[g].status:
                p.append(f"{f.canonical_id} {g}: allergen status differs from the evidence")
        rv = by_ref.get(f.canonical_id)
        if rv is None:
            p.append(f"{f.canonical_id}: no food review")
        elif (f.approval_status == "approved") != (rv.status == "approved"):
            p.append(f"{f.canonical_id}: approval status differs from the food review")
        if f.production_usable:
            p.append(f"{f.canonical_id}: a candidate record is never production-usable")
        for pt in f.portions:
            if pt.gram_weight <= 0:
                p.append(f"{f.canonical_id}: non-positive household measure")
        if f.ingredients and any(i not in refs for i in f.ingredients):
            p.append(f"{f.canonical_id}: ingredient not in the catalogue")
    for e in evidence.evidence:
        if e.food_ref not in refs:
            p.append(f"{e.evidence_id}: evidence for a food that is not in the catalogue")
    p.extend(_consistency_problems(cat))
    return sorted(set(p))


def _alias_text(alias: str) -> str:
    return _norm(re.sub(r"\s*\([a-z]{2}\)\s*$", "", alias))


def _consistency_problems(cat: CandidateCatalogue) -> list[str]:
    """Internal consistency of each record (no source needed): the completeness summary must describe the record it
    belongs to, values must be physically possible, and an alias must not point at a different food."""
    p = []
    owner: dict[str, str] = {}
    for f in cat.foods:
        for key in {_norm(f.name_en), *(_alias_text(a) for a in f.aliases)}:
            if key and owner.setdefault(key, f.canonical_id) != f.canonical_id:
                p.append(f"alias or name '{key}' names two foods ({owner[key]}, {f.canonical_id})")
    for f in cat.foods:
        c = f.completeness
        missing = [k for k in NUTRIENT_KEYS if f.nutrients[k].state != "reported"]
        expected = {"missing_nutrients": missing, "engine_nutrients_reported": len(NUTRIENT_KEYS) - len(missing),
                    "allergen_groups_unknown": sum(1 for a in f.allergens.values() if a.status == "unknown"),
                    "allergen_conflicts": sum(1 for a in f.allergens.values() if a.status == "conflict"),
                    "allergen_groups_resolved": sum(1 for a in f.allergens.values()
                                                    if a.status in ("present", "may_contain", "absent")),
                    "values_needing_acceptance": sum(1 for k in NUTRIENT_KEYS if f.nutrients[k].needs_acceptance),
                    "household_measures": len(f.portions)}
        for k, v in expected.items():
            if c.get(k) != v:
                p.append(f"{f.canonical_id}: completeness {k} {c.get(k)} does not describe the record ({v})")
        for k in NUTRIENT_KEYS:
            v = f.nutrients[k].value
            if v is not None and v < 0:
                p.append(f"{f.canonical_id} {k}: negative value")
        if f.basis_unit == "g":
            mass = sum(f.nutrients[k].value or 0.0 for k in ("carbohydrate_g", "protein_g", "fat_g")
                       if f.nutrients[k].state == "reported")
            if mass > f.basis_amount * 1.02:
                p.append(f"{f.canonical_id}: carbohydrate + protein + fat ({mass:g} g) exceed the {f.basis_amount:g} g "
                         f"basis - physically impossible")
    return p
