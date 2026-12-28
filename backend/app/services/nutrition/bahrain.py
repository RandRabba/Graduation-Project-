"""Read-only loader for the Bahrain Food Composition Database (Meal Analysis, Phase 1).

    load_bahrain_dataset(path, expected_sha256) -> BahrainDataset

* The file is only READ. Its SHA-256 must equal the pinned value (settings.BAHRAIN_FCT_SHA256), so a changed or
  different file is refused instead of used silently. The dataset version is the file's own ``database_version``.
* Food IDs (``FOOD_0001`` ...) are kept exactly; nothing is renumbered, merged or added.
* Values are taken from each record's ``nutrients`` exactly as stored, with the units of ``nutrient_definitions``
  and the record's ``nutritional_basis``. A missing value keeps the reason the dataset gives in
  ``nutrient_annotations`` (not defined / trace / below limit / excluded after validation); a nutrient column the
  tables do not publish for that food type is "not reported". Nothing is corrected, converted or filled in.
* The dataset's own review status (``source_information.data_status``) and ``quality_flags`` are kept unchanged.
  Records marked ``needs_manual_review`` or ``no_nutrient_data`` are loaded (for audit) but are not usable for
  calculation (models.USABLE_REVIEW_STATUSES).
* Kinds: ``traditional_dish`` -> PREPARED_DISH, ``market_product`` -> PACKAGED_PRODUCT. Neither is ever an individual
  ingredient.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from .models import (BasisUnit, FoodKind, FoodRef, NutrientValue, NutritionRecord, NutritionSourceError,
                     QualityFlag, ReviewStatus, Source, ValueStatus)

SOURCE_NAME = "Bahrain Food Composition Database"
FOOD_ID_PATTERN = re.compile(r"^FOOD_\d{4}$")
FOOD_KINDS = {"traditional_dish": FoodKind.PREPARED_DISH, "market_product": FoodKind.PACKAGED_PRODUCT}
ANNOTATION_STATUSES = {"not_defined": ValueStatus.NOT_DEFINED, "trace": ValueStatus.TRACE,
                       "below_limit": ValueStatus.BELOW_LIMIT, "excluded": ValueStatus.EXCLUDED}
REVIEW_STATUSES = {s.value: s for s in (ReviewStatus.VERIFIED, ReviewStatus.VERIFIED_WITH_WARNINGS,
                                        ReviewStatus.NEEDS_MANUAL_REVIEW, ReviewStatus.NO_NUTRIENT_DATA)}


class BahrainDatasetError(NutritionSourceError):
    """The Bahrain dataset file is missing, changed, or not in the expected structure."""


# ------------------------------------------------------------------------------------------------ normalization
_ARABIC_MARKS = re.compile("[ؐ-ًؚ-ٰٟۖ-ۭـ]")   # diacritics + tatweel
_ARABIC_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
                              "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})


def normalize_phrase(text: str) -> str:
    """The dataset's own search normalization (search_index.normalization): NFKC; lowercase; Arabic diacritics and
    tatweel removed; letter folding; punctuation -> space; whitespace collapsed."""
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    s = _ARABIC_MARKS.sub("", s).translate(_ARABIC_FOLD)
    s = "".join(" " if unicodedata.category(ch)[0] in "PS" else ch for ch in s)
    return " ".join(s.split())


# ------------------------------------------------------------------------------------------------ dataset
def _reject_duplicate_keys(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise BahrainDatasetError(f"duplicate key {k!r} in the dataset file")
        out[k] = v
    return out


def _reject_constant(name):
    raise BahrainDatasetError(f"invalid number {name} in the dataset file")


@dataclass(frozen=True)
class BahrainDataset:
    database_name: str
    database_version: str
    sha256: str
    path: str
    records: Mapping[str, NutritionRecord]           # FOOD_ID -> record, in file order
    phrases: Mapping[str, tuple[str, ...]]           # the dataset's search_index.phrases (normalized -> IDs)
    _raw: Mapping[str, Any]

    def get(self, food_id: str) -> NutritionRecord | None:
        return self.records.get(food_id)

    def ids_for_phrase(self, text: str) -> tuple[str, ...]:
        """IDs whose own name / alias / search term is EXACTLY this phrase (after the dataset's normalization).
        No partial, substring or fuzzy matching."""
        return self.phrases.get(normalize_phrase(text), ())

    def raw_record(self, food_id: str) -> dict | None:
        """An independent copy of the record exactly as stored in the file (for audit)."""
        raw = self._raw.get(food_id)
        return copy.deepcopy(raw) if raw is not None else None

    @property
    def version_label(self) -> str:
        return f"{self.database_version} (sha256 {self.sha256[:12]})"


def _number(v, what: str) -> float | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise BahrainDatasetError(f"{what}: not a number: {v!r}")
    return float(v)


def _record(f: dict, keys: list[str], definitions: dict, version: str, sha: str) -> NutritionRecord:
    food_id = f.get("food_id")
    if not isinstance(food_id, str) or not FOOD_ID_PATTERN.match(food_id):
        raise BahrainDatasetError(f"invalid food_id {food_id!r}")
    kind = FOOD_KINDS.get(f.get("food_type"))
    if kind is None:
        raise BahrainDatasetError(f"{food_id}: unknown food_type {f.get('food_type')!r}")
    info = f.get("source_information") or {}
    review = REVIEW_STATUSES.get(info.get("data_status"))
    if review is None:
        raise BahrainDatasetError(f"{food_id}: unknown data_status {info.get('data_status')!r}")
    basis = f.get("nutritional_basis") or {}
    try:
        basis_unit = BasisUnit(basis.get("unit"))
    except ValueError:
        raise BahrainDatasetError(f"{food_id}: nutritional basis unit {basis.get('unit')!r} is neither g nor ml")
    basis_amount = _number(basis.get("amount"), f"{food_id} basis")
    nutrients_in, annotations = f.get("nutrients") or {}, f.get("nutrient_annotations") or {}
    printed = f.get("printed_values") or {}
    if set(nutrients_in) - set(keys) or set(annotations) - set(keys):
        raise BahrainDatasetError(f"{food_id}: nutrient keys outside the dataset's nutrient_keys")
    nutrients = {}
    for k in keys:
        value = _number(nutrients_in.get(k), f"{food_id}.{k}")
        ann = annotations.get(k)
        unit = (definitions.get(k) or {}).get("unit")
        if value is not None:
            if ann:
                raise BahrainDatasetError(f"{food_id}.{k}: a value and an annotation at once")
            nutrients[k] = NutrientValue(value, unit, ValueStatus.REPORTED, printed=printed.get(k))
        elif ann:
            status = ANNOTATION_STATUSES.get(ann.get("status"))
            if status is None:
                raise BahrainDatasetError(f"{food_id}.{k}: unknown annotation status {ann.get('status')!r}")
            nutrients[k] = NutrientValue(None, unit, status, limit=_number(ann.get("limit"), f"{food_id}.{k} limit"),
                                         printed=ann.get("printed"))
        else:
            nutrients[k] = NutrientValue(None, unit, ValueStatus.NOT_REPORTED)
    flags = tuple(QualityFlag(code=str(q.get("code")), severity=q.get("severity"), message=q.get("message"),
                              nutrient=q.get("nutrient")) for q in (f.get("quality_flags") or []))
    details = {"page": str(info.get("page_number")), "document": str(info.get("document"))}
    for table, src in (info.get("data_source") or {}).items():
        details[f"data_source.{table}"] = str((src or {}).get("source_code"))
    dup = f.get("duplicate_group")
    if dup:
        details["duplicate_group"] = str(dup.get("group_id"))
        details["duplicate_members"] = ",".join(dup.get("members") or [])
    if f.get("subcategory"):
        details["subcategory"] = str(f["subcategory"])
    names = tuple(n for n in [f.get("canonical_name_en"), f.get("canonical_name_ar"), *(f.get("aliases") or []),
                              *(f.get("search_terms") or [])] if isinstance(n, str) and n)
    return NutritionRecord(
        ref=FoodRef(Source.BAHRAIN_FCT, food_id), name=str(f.get("canonical_name_en") or food_id), food_kind=kind,
        category=f.get("category"), basis_amount=basis_amount, basis_unit=basis_unit,
        basis_as_printed=basis.get("as_printed"), nutrients=nutrients, source_name=SOURCE_NAME,
        source_version=version, source_checksum=sha, review_status=review, quality_flags=flags, names=names,
        details=details)


def load_bahrain_dataset(path: str | Path, expected_sha256: str) -> BahrainDataset:
    """Load and verify the dataset. Raises BahrainDatasetError (nothing is returned) on any problem."""
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise BahrainDatasetError(f"Bahrain dataset cannot be read: {e}") from e
    sha = hashlib.sha256(data).hexdigest()
    if not expected_sha256 or sha != expected_sha256.lower():
        raise BahrainDatasetError(f"Bahrain dataset checksum {sha} does not match the pinned "
                                  f"BAHRAIN_FCT_SHA256 (changed or different file)")
    try:
        doc = json.loads(data.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys,
                         parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError) as e:
        raise BahrainDatasetError(f"Bahrain dataset is not valid JSON: {e}") from e
    try:
        foods, keys, definitions = doc["foods"], doc["nutrient_keys"], doc["nutrient_definitions"]
        version, name = str(doc["database_version"]), str(doc["database_name"])
        counts, phrases_in = doc["record_counts"], doc["search_index"]["phrases"]
    except (KeyError, TypeError) as e:
        raise BahrainDatasetError(f"Bahrain dataset is missing {e}") from e
    if not isinstance(foods, list) or not foods:
        raise BahrainDatasetError("Bahrain dataset has no foods")
    records: dict[str, NutritionRecord] = {}
    raw: dict[str, Any] = {}
    for f in foods:
        rec = _record(f, keys, definitions, version, sha)
        if rec.ref.record_id in records:
            raise BahrainDatasetError(f"duplicate food_id {rec.ref.record_id}")
        records[rec.ref.record_id] = rec
        raw[rec.ref.record_id] = copy.deepcopy(f)
    if counts.get("total") != len(records):
        raise BahrainDatasetError(f"record_counts.total {counts.get('total')} != {len(records)} records")
    for ftype, kind in FOOD_KINDS.items():
        if counts.get(ftype) != sum(r.food_kind == kind for r in records.values()):
            raise BahrainDatasetError(f"record_counts.{ftype} does not match the records")
    phrases = {}
    for phrase, ids in phrases_in.items():
        if not isinstance(ids, list) or any(i not in records for i in ids):
            raise BahrainDatasetError(f"search phrase {phrase!r} refers to unknown food IDs")
        phrases[phrase] = tuple(ids)
    return BahrainDataset(database_name=name, database_version=version, sha256=sha, path=str(path),
                          records=MappingProxyType(records), phrases=MappingProxyType(phrases),
                          _raw=MappingProxyType(raw))


_CACHED: dict[tuple[str, str], BahrainDataset] = {}


def bahrain_dataset_from_settings(settings) -> BahrainDataset:
    """The configured dataset, loaded once per process (it is read only)."""
    key = (str(settings.BAHRAIN_FCT_PATH), str(settings.BAHRAIN_FCT_SHA256))
    if key not in _CACHED:
        _CACHED[key] = load_bahrain_dataset(*key)
    return _CACHED[key]
