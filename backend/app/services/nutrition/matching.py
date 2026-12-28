"""Deterministic food -> nutrition-record matching (Meal Analysis, Phase 1).

    match_food(query, bahrain=dataset, usda=client_or_None) -> MatchResult

A result is ``matched`` only when exactly ONE suitable record exists across the sources. Otherwise it is
``ambiguous`` (several suitable records; none is chosen), ``unknown`` (no suitable record) or
``source_unavailable`` (a source that was needed could not be reached). Nothing is guessed, and every candidate that
was looked at is returned with the reason it was accepted or rejected.

Rules (all deterministic, no scores, no fuzzy or substring matching):

1. Identity
   * Bahrain: the query name must EXACTLY equal one of the record's own names / aliases / search terms, after the
     dataset's own normalization (search_index.phrases). Several records for one phrase -> ambiguous.
   * USDA: the identity words of the query (letters only, minus a few filler words and preparation words) must be
     EXACTLY the identity words of the USDA description. "yogurt" is NOT "Yogurt, Greek, plain, whole milk".
2. Preparation: the preparation words the query states (its ``preparation`` plus preparation words in its name) must
   all be stated by the record. For USDA, a query that states no preparation only accepts records that state none,
   so "rice" never silently becomes "rice, cooked". A Bahrain dish matched by its exact name is the dish as served.
3. Food type: packaged products are only accepted when the query is a packaged product (and the reverse); a query
   brand must appear in the record's own names / brand fields.
4. Basis / units: if the portion is given in g or ml, the record's basis must use the same unit (g <-> ml is never
   interchanged without a verified density, see calculation.py).
5. Quality: only records whose review status is usable (models.USABLE_REVIEW_STATUSES) and that carry no
   high-severity quality flag (e.g. BASIS_SUSPECT). The required nutrients (default: energy and carbohydrate) must be
   reported values.
6. Sources: a Bahrain prepared dish that is the single suitable Bahrain record is selected without asking USDA (the
   local composition data of the dish as served; e.g. a traditional dish). In every other case USDA is consulted too
   (if configured) and the single-suitable-record rule applies across both sources. Records of the two sources are
   never merged and their IDs are never compared.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .bahrain import BahrainDataset, normalize_phrase
from .models import BasisUnit, FoodKind, NutritionRecord, Source, ValueStatus
from .usda import BRANDED_DATA_TYPES, GENERIC_DATA_TYPES, PREPARATION_TERMS, UsdaFdcClient, UsdaUnavailableError, words

DEFAULT_REQUIRED_NUTRIENTS = ("energy_kcal", "carbohydrate_g")
FILLER_WORDS = frozenset({"a", "an", "the", "of"})


class MatchStatus(str, Enum):
    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    UNKNOWN = "unknown"
    SOURCE_UNAVAILABLE = "source_unavailable"


@dataclass(frozen=True)
class FoodQuery:
    name: str
    preparation: frozenset[str] = frozenset()   # preparation the meal description states (e.g. {"fried"})
    kind: FoodKind | None = None                # PACKAGED_PRODUCT only when the food is known to be one
    portion_unit: BasisUnit | None = None       # unit the portion is measured in, when known
    brand: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "preparation", frozenset(p.strip().lower() for p in self.preparation if p.strip()))
        unknown = self.preparation - PREPARATION_TERMS
        if unknown:
            raise ValueError(f"unknown preparation terms {sorted(unknown)}")

    @property
    def stated_preparation(self) -> frozenset[str]:
        return self.preparation | frozenset(w for w in words(self.name) if w in PREPARATION_TERMS)


@dataclass(frozen=True)
class CandidateDecision:
    ref: str                 # "bahrain_fct:FOOD_0001" / "usda_fdc:171284"
    name: str
    accepted: bool
    reason: str


@dataclass(frozen=True)
class MatchResult:
    status: MatchStatus
    query: FoodQuery
    record: NutritionRecord | None
    reason: str
    candidates: tuple[CandidateDecision, ...] = field(default=())

    def __post_init__(self):
        if (self.status == MatchStatus.MATCHED) != (self.record is not None):
            raise ValueError("a match result has a record exactly when it is 'matched'")


def identity_words(text: str) -> frozenset[str]:
    return frozenset(w for w in words(text) if w not in FILLER_WORDS and w not in PREPARATION_TERMS)


def _record_preparation(record: NutritionRecord) -> frozenset[str]:
    """Preparation the SOURCE states: its preparation field plus preparation words in its own names."""
    return record.preparation | frozenset(w for n in record.names for w in words(n) if w in PREPARATION_TERMS)


def _brand_ok(query: FoodQuery, record: NutritionRecord) -> bool:
    if not query.brand:
        return True
    brand = normalize_phrase(query.brand)
    texts = list(record.names) + [record.details.get(k, "") for k in ("brandOwner", "brandName")]
    return any(f" {brand} " in f" {normalize_phrase(t)} " for t in texts if t)


def _suitability(query: FoodQuery, record: NutritionRecord, required) -> str | None:
    """None if the record may be used for this query, otherwise the reason it may not (checks 2-5)."""
    if not record.usable_for_calculation:
        return f"review status '{record.review_status.value}' is not usable for calculation"
    high = sorted({f.code for f in record.quality_flags if f.severity == "high"})
    if high:
        return f"high-severity quality flag(s): {', '.join(high)}"
    packaged_query = query.kind == FoodKind.PACKAGED_PRODUCT
    if (record.food_kind == FoodKind.PACKAGED_PRODUCT) != packaged_query:
        return (f"record is a {record.food_kind.value}; query is "
                f"{'a packaged product' if packaged_query else 'not a packaged product'}")
    if not _brand_ok(query, record):
        return f"brand '{query.brand}' not stated by the record"
    if query.portion_unit is not None and query.portion_unit != record.basis_unit:
        return (f"record basis is per {record.basis_amount:g} {record.basis_unit.value}; portion is in "
                f"{query.portion_unit.value} (no g/ml interchange without a verified density)")
    missing_prep = query.stated_preparation - _record_preparation(record)
    if missing_prep:
        return f"preparation {sorted(missing_prep)} not stated by the record"
    missing = [k for k in required if record.value(k).status != ValueStatus.REPORTED]
    if missing:
        return f"required nutrient(s) not reported: {', '.join(missing)}"
    flagged = sorted(set(required) & record.flagged_nutrients())
    if flagged:
        return f"required nutrient(s) flagged by the source's quality checks: {', '.join(flagged)}"
    return None


def _bahrain_decisions(query, dataset: BahrainDataset, required):
    decisions, accepted = [], []
    for food_id in dataset.ids_for_phrase(query.name):
        rec = dataset.get(food_id)
        problem = _suitability(query, rec, required)
        decisions.append(CandidateDecision(str(rec.ref), rec.name, problem is None,
                                           problem or "exact name match; suitable"))
        if problem is None:
            accepted.append(rec)
    return decisions, accepted


def _usda_decisions(query, client: UsdaFdcClient, required):
    q_identity = identity_words(query.name)
    if not q_identity:
        return [], []
    types = BRANDED_DATA_TYPES if query.kind == FoodKind.PACKAGED_PRODUCT else GENERIC_DATA_TYPES
    text = " ".join(sorted(q_identity | query.stated_preparation))
    decisions, accepted = [], []
    for rec in client.search(text, data_types=types):
        r_identity = identity_words(rec.name)
        if r_identity != q_identity:
            decisions.append(CandidateDecision(str(rec.ref), rec.name, False,
                                               f"identity differs (record: {' '.join(sorted(r_identity))})"))
            continue
        r_prep = _record_preparation(rec)
        if not query.stated_preparation and r_prep:
            problem = f"record is {', '.join(sorted(r_prep))}; the query states no preparation"
        else:
            problem = _suitability(query, rec, required)
        decisions.append(CandidateDecision(str(rec.ref), rec.name, problem is None,
                                           problem or "same identity and preparation; suitable"))
        if problem is None:
            accepted.append(rec)
    return decisions, accepted


def match_food(query: FoodQuery, *, bahrain: BahrainDataset, usda: UsdaFdcClient | None = None,
               required_nutrients=DEFAULT_REQUIRED_NUTRIENTS) -> MatchResult:
    if not normalize_phrase(query.name):
        return MatchResult(MatchStatus.UNKNOWN, query, None, "empty food name")
    decisions, accepted = _bahrain_decisions(query, bahrain, required_nutrients)

    if len(accepted) == 1 and accepted[0].food_kind == FoodKind.PREPARED_DISH:
        return MatchResult(MatchStatus.MATCHED, query, accepted[0],
                           "single suitable Bahrain record for this dish (local composition data, as served)",
                           tuple(decisions))

    usda_note = ""
    if usda is None:
        usda_note = "USDA FoodData Central not configured"
    else:
        try:
            u_decisions, u_accepted = _usda_decisions(query, usda, required_nutrients)
        except UsdaUnavailableError as e:
            if not accepted:
                return MatchResult(MatchStatus.SOURCE_UNAVAILABLE, query, None,
                                   f"no suitable Bahrain record and {e}", tuple(decisions))
            return MatchResult(MatchStatus.SOURCE_UNAVAILABLE, query, None,
                               f"{e}; cannot confirm that the Bahrain candidate(s) are the only suitable records",
                               tuple(decisions))
        decisions += u_decisions
        accepted += u_accepted

    if len(accepted) == 1:
        rec = accepted[0]
        origin = "Bahrain" if rec.ref.source == Source.BAHRAIN_FCT else "USDA"
        reason = f"single suitable record ({origin})" + (f"; {usda_note}" if usda_note else "")
        return MatchResult(MatchStatus.MATCHED, query, rec, reason, tuple(decisions))
    if len(accepted) > 1:
        return MatchResult(MatchStatus.AMBIGUOUS, query, None,
                           f"{len(accepted)} suitable records: {', '.join(str(r.ref) for r in accepted)}; "
                           "none is chosen automatically", tuple(decisions))
    reason = "no suitable record" + (f" ({len(decisions)} candidate(s) rejected)" if decisions else "")
    return MatchResult(MatchStatus.UNKNOWN, query, None, reason + (f"; {usda_note}" if usda_note else ""),
                       tuple(decisions))
