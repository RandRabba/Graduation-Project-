"""USDA FoodData Central client (Meal Analysis, Phase 1). Adapted from the Mama prototype (lib/external_nutrition.py).

    usda_client_from_settings(settings) -> UsdaFdcClient | None      None when disabled or no key is configured
    client.search(query, data_types=...) -> tuple[NutritionRecord, ...]
    client.get_record(fdc_id) -> NutritionRecord | None

* The API key comes only from settings (.env: USDA_FDC_API_KEY). It is sent in the ``X-Api-Key`` header (never in
  the URL), never logged and never shown in errors or ``repr``.
* Every request has a timeout. Network errors, timeouts, rate limits, rejected keys, server errors and malformed
  answers raise UsdaUnavailableError; nothing is guessed in their place.
* Records keep USDA's ``fdcId`` (as ``usda_fdc:<fdcId>``), description, data type, publication date and units.
  Nutrients are mapped by USDA nutrient NUMBER and only when the unit is the expected one; anything else stays
  "not reported" (no kJ -> kcal or other conversions).
* Basis: Foundation and SR Legacy values are per 100 g. Branded values are per 100 g or per 100 ml according to the
  record's ``servingSizeUnit``; a branded record whose unit is neither is dropped (its basis cannot be known).
  Branded data is only searched when explicitly requested.
* Cache: answers (nutrition records only, including "no result") are kept IN MEMORY for a limited time, to avoid
  repeated requests. Nothing is written to disk, and no image or patient data ever reaches this module.

Data: USDA FoodData Central, public domain (CC0 1.0), https://fdc.nal.usda.gov
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import OrderedDict

import httpx

from .models import (BasisUnit, FoodKind, FoodRef, NutrientValue, NutritionRecord, NutritionSourceError,
                     ReviewStatus, Source, ValueStatus)

logger = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)       # request lines are never logged
logging.getLogger("httpcore").setLevel(logging.WARNING)

SOURCE_NAME = "USDA FoodData Central"
BASE_URL = "https://api.nal.usda.gov/fdc/v1"
GENERIC_DATA_TYPES = ("Foundation", "SR Legacy")
BRANDED_DATA_TYPES = ("Branded",)
SUPPORTED_DATA_TYPES = frozenset(GENERIC_DATA_TYPES + BRANDED_DATA_TYPES)
MAX_CACHE_ENTRIES = 512

# USDA nutrient number -> (our key, the unit USDA must report it in). Energy: 208 first, then Atwater 958 / 957.
NUTRIENT_NUMBERS = {
    "205": ("carbohydrate_g", "g"), "203": ("protein_g", "g"), "204": ("fat_g", "g"), "291": ("fiber_g", "g"),
    "269": ("sugars_g", "g"), "269.3": ("sugars_g", "g"), "255": ("water", "g"), "606": ("sfa_g", "g"),
    "645": ("mufa_g", "g"), "646": ("pufa_g", "g"), "605": ("tfa_g", "g"), "601": ("cholesterol_mg", "mg"),
    "307": ("sodium_mg", "mg"), "306": ("potassium_mg", "mg"), "301": ("calcium_mg", "mg"),
    "303": ("iron_mg", "mg"), "304": ("magnesium_mg", "mg"), "305": ("phosphorus_mg", "mg"),
    "309": ("zinc_mg", "mg"), "401": ("vitamin_c_mg", "mg"),
}
ENERGY_NUMBERS = ("208", "958", "957")
ENERGY_NOTES = {"208": "USDA nutrient 208 (Energy)", "958": "USDA nutrient 958 (Energy, Atwater specific factors)",
                "957": "USDA nutrient 957 (Energy, Atwater general factors)"}
UNITS = {"KCAL": "kcal", "G": "g", "MG": "mg", "UG": "mcg", "µG": "mcg", "MCG": "mcg", "IU": "IU", "KJ": "kJ"}
BRANDED_BASIS = {"g": BasisUnit.GRAM, "grm": BasisUnit.GRAM, "ml": BasisUnit.MILLILITRE, "mlt": BasisUnit.MILLILITRE}

# Preparation words USDA puts in its descriptions; recorded only when the description itself contains them.
PREPARATION_TERMS = frozenset({
    "raw", "cooked", "boiled", "fried", "roasted", "baked", "grilled", "broiled", "steamed", "stewed", "braised",
    "toasted", "dried", "dehydrated", "canned", "frozen", "microwaved", "poached", "smoked", "pickled", "sauteed",
    "scrambled", "fermented", "unprepared", "prepared"})


class UsdaUnavailableError(NutritionSourceError):
    """USDA FoodData Central could not be used for this request."""

    def __init__(self, reason: str):
        super().__init__(f"USDA FoodData Central unavailable: {reason}")
        self.reason = reason


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", str(text or "").lower())


def preparation_terms(description: str) -> frozenset[str]:
    return frozenset(w for w in words(description) if w in PREPARATION_TERMS)


def _number(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v >= 0 else None


def _nutrient_fields(n: dict) -> tuple[str, str, float | None]:
    nested = n.get("nutrient") if isinstance(n.get("nutrient"), dict) else {}
    number = str(n.get("nutrientNumber") or n.get("number") or nested.get("number") or "")
    unit = str(n.get("unitName") or nested.get("unitName") or "").upper()
    return number, UNITS.get(unit, unit.lower()), _number(n.get("value", n.get("amount")))


def parse_nutrients(food_nutrients) -> dict[str, NutrientValue]:
    """USDA foodNutrients -> {our key: NutrientValue}. Unexpected units are not converted: the nutrient is left out."""
    out: dict[str, NutrientValue] = {}
    energy: dict[str, float] = {}
    for n in food_nutrients or []:
        if not isinstance(n, dict):
            continue
        number, unit, value = _nutrient_fields(n)
        if value is None:
            continue
        if number in ENERGY_NUMBERS and unit == "kcal":
            energy.setdefault(number, value)
        elif number in NUTRIENT_NUMBERS:
            key, expected = NUTRIENT_NUMBERS[number]
            if unit == expected and key not in out:
                out[key] = NutrientValue(value, unit, ValueStatus.REPORTED, note=f"USDA nutrient {number}")
    for number in ENERGY_NUMBERS:
        if number in energy:
            out["energy_kcal"] = NutrientValue(energy[number], "kcal", ValueStatus.REPORTED, note=ENERGY_NOTES[number])
            break
    return out


def record_from_fdc(food: dict) -> NutritionRecord | None:
    """One FoodData Central food (search result or detail) -> NutritionRecord; None if it cannot be represented
    faithfully (unsupported data type, missing ID, unknown basis)."""
    if not isinstance(food, dict):
        return None
    data_type = str(food.get("dataType") or "")
    fdc_id = food.get("fdcId")
    if data_type not in SUPPORTED_DATA_TYPES or isinstance(fdc_id, bool) or not isinstance(fdc_id, (int, str)) \
            or not str(fdc_id).isdigit():
        return None
    description = str(food.get("description") or "").strip()
    if not description:
        return None
    if data_type in BRANDED_DATA_TYPES:
        basis = BRANDED_BASIS.get(str(food.get("servingSizeUnit") or "").strip().lower())
        if basis is None:
            return None
        kind, review = FoodKind.PACKAGED_PRODUCT, ReviewStatus.MANUFACTURER_LABEL
    else:
        basis, kind, review = BasisUnit.GRAM, FoodKind.GENERIC_FOOD, ReviewStatus.REFERENCE_DATA
    published = str(food.get("publicationDate") or food.get("publishedDate") or "unknown date")
    category = food.get("foodCategory")
    if isinstance(category, dict):
        category = category.get("description")
    details = {"data_type": data_type, "published": published}
    for key in ("brandOwner", "brandName", "gtinUpc", "ndbNumber"):
        if food.get(key):
            details[key] = str(food[key])
    return NutritionRecord(
        ref=FoodRef(Source.USDA_FDC, str(fdc_id)), name=description, food_kind=kind,
        category=str(category) if category else None, basis_amount=100.0, basis_unit=basis,
        basis_as_printed=f"per 100 {basis.value}", nutrients=parse_nutrients(food.get("foodNutrients")),
        source_name=SOURCE_NAME, source_version=f"{data_type} ({published})", review_status=review,
        preparation=preparation_terms(description), names=(description,), details=details)


class UsdaFdcClient:
    def __init__(self, api_key: str, *, timeout_seconds: float = 5.0, http_client: httpx.Client | None = None,
                 cache_ttl_seconds: float = 7 * 24 * 3600, negative_ttl_seconds: float = 24 * 3600,
                 clock=time.monotonic):
        if not api_key or not str(api_key).strip():
            raise ValueError("a USDA FoodData Central API key is required")
        self.__key = str(api_key).strip()
        self._client = http_client or httpx.Client(timeout=timeout_seconds)
        self._timeout = timeout_seconds
        self._ttl, self._neg_ttl, self._clock = cache_ttl_seconds, negative_ttl_seconds, clock
        self._cache: OrderedDict = OrderedDict()
        self._lock = threading.Lock()
        self.requests_made = 0

    def __repr__(self) -> str:                      # never show the key
        return "UsdaFdcClient(configured=True)"

    # -- cache (records only, in memory) ---------------------------------------
    def _cached(self, key):
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return False, None
            stored_at, value = entry
            ttl = self._ttl if value else self._neg_ttl
            if self._clock() - stored_at > ttl:
                del self._cache[key]
                return False, None
            self._cache.move_to_end(key)
            return True, value

    def _store(self, key, value):
        with self._lock:
            self._cache[key] = (self._clock(), value)
            self._cache.move_to_end(key)
            while len(self._cache) > MAX_CACHE_ENTRIES:
                self._cache.popitem(last=False)

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    # -- HTTP --------------------------------------------------------------------
    def _request(self, method: str, path: str, **kwargs):
        self.requests_made += 1
        try:
            response = self._client.request(method, f"{BASE_URL}{path}", headers={"X-Api-Key": self.__key},
                                            timeout=self._timeout, **kwargs)
        except httpx.TimeoutException as exc:
            raise UsdaUnavailableError("request timed out") from None
        except httpx.HTTPError:
            raise UsdaUnavailableError("service unreachable") from None
        status = response.status_code
        if status == 404:
            return None
        if status == 429:
            raise UsdaUnavailableError("rate limit reached")
        if status in (401, 403):
            raise UsdaUnavailableError("API key rejected")
        if status >= 500:
            raise UsdaUnavailableError(f"service error {status}")
        if status != 200:
            raise UsdaUnavailableError(f"unexpected response {status}")
        try:
            return response.json()
        except ValueError:
            raise UsdaUnavailableError("invalid response") from None

    def search(self, query: str, *, data_types=GENERIC_DATA_TYPES, page_size: int = 25) -> tuple[NutritionRecord, ...]:
        """Candidate records for ``query`` (USDA's own search). Only the requested data types are kept."""
        types = tuple(sorted(set(data_types)))
        if not types or not set(types) <= SUPPORTED_DATA_TYPES:
            raise ValueError(f"unsupported USDA data types {data_types!r}")
        text = " ".join(words(query))
        if not text:
            return ()
        key = ("search", text, types, int(page_size))
        hit, value = self._cached(key)
        if hit:
            return value
        data = self._request("POST", "/foods/search",
                             json={"query": text, "dataType": list(types), "pageSize": int(page_size)})
        foods = data.get("foods") if isinstance(data, dict) else None
        if data is not None and not isinstance(foods, list):
            raise UsdaUnavailableError("invalid response")
        records = []
        for food in foods or []:
            rec = record_from_fdc(food)
            if rec is not None and str((food or {}).get("dataType")) in types:
                records.append(rec)
        result = tuple(records)
        self._store(key, result)
        logger.info("USDA FDC search: %d candidate records", len(result))
        return result

    def get_record(self, fdc_id: str | int) -> NutritionRecord | None:
        """One food by its FoodData Central ID (None when USDA has no such food)."""
        if isinstance(fdc_id, bool) or not str(fdc_id).isdigit():
            raise ValueError("fdc_id must be a FoodData Central numeric ID")
        key = ("food", str(fdc_id))
        hit, value = self._cached(key)
        if hit:
            return value[0] if value else None
        data = self._request("GET", f"/food/{fdc_id}")
        rec = record_from_fdc(data) if data is not None else None
        self._store(key, (rec,) if rec else ())
        return rec


def usda_client_from_settings(settings) -> UsdaFdcClient | None:
    if not settings.USDA_FDC_ENABLED:
        return None
    key = settings.USDA_FDC_API_KEY.get_secret_value().strip()
    if not key:
        logger.warning("USDA_FDC_ENABLED is true but USDA_FDC_API_KEY is empty: USDA lookups are disabled")
        return None
    return UsdaFdcClient(key, timeout_seconds=settings.USDA_FDC_TIMEOUT_SECONDS,
                         cache_ttl_seconds=settings.USDA_FDC_CACHE_TTL_SECONDS,
                         negative_ttl_seconds=settings.USDA_FDC_NEGATIVE_CACHE_TTL_SECONDS)
