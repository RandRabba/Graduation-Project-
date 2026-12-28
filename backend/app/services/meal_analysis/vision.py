"""Meal photo recognition with Claude (Meal Analysis, Phase 2). Adapted from Mama (lib/claude_service.py).

    recognizer = claude_recognizer_from_settings(settings)        # None when ANTHROPIC_API_KEY is not set
    result = recognizer.recognize(prepared_image)                 # -> VisionResult (validated)

Claude does VISUAL RECOGNITION ONLY: which foods are visible, how they are prepared (when visible), how sure it is,
and a rough portion estimate. It never supplies nutrition values; those come only from the Phase 1 nutrition
sources. Its output is constrained by a JSON schema (structured outputs) and then validated again here: anything
that does not fit is rejected (whole response) or dropped with a warning (single item) - never repaired by guessing.

PRIVACY: the image is sent to the Anthropic API for this one request and is not kept: no cache, no file, no log.
The request (which contains the base64 image) is built inside ``recognize`` and discarded when it returns. The
``anthropic`` SDK logger is kept at WARNING so request bodies are never logged.
"""
from __future__ import annotations

import base64
import json
import logging
import math
import re
from dataclasses import dataclass, field

import anthropic

from ..nutrition.usda import PREPARATION_TERMS
from .image import PreparedImage

logger = logging.getLogger(__name__)
for _name in ("anthropic", "httpx", "httpx2", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

PROMPT_VERSION = "dms-meal-vision-v1"
FOOD_TYPES = ("prepared_dish", "single_food", "drink", "packaged_product")
VISIBILITY = ("clearly_visible", "partially_visible")
PORTION_UNITS = ("g", "ml")
MAX_PORTION = {"g": 3000.0, "ml": 3000.0}
MAX_ITEMS = 30
VALID_EFFORTS = ("low", "medium", "high", "xhigh", "max")

SYSTEM_PROMPT = """You analyse meal photos for a diabetes management system. Your job is VISUAL RECOGNITION ONLY. The system looks up all nutrition values itself in verified food composition databases; you must never output calories, carbohydrates or any other nutrient values, and you must not give medical advice.

1. Decide whether the photo shows food or drink. If not, set is_food_image to false, return an empty items list and describe briefly in image_notes what the photo shows instead.
2. Analyse the WHOLE photo. Return one item for every separately served food or drink: each dish, side, bread, salad, sauce or dip served in its own container, and each drink. For example a table with maqluba, dolma, a salad and a bowl of yogurt gives four items.
3. A composite dish (one dish made of several ingredients, e.g. maqluba, biryani, a sandwich, a mixed salad) is ONE item with is_composite true. List the parts you can actually see in visible_parts. Do NOT split it into ingredient items, and do not guess its recipe, hidden ingredients or ingredient quantities.
4. Name only what you can see. Never add ingredients that are usually present but not visible. If something is clearly food but you cannot tell which food, still list it with your best name, a low identification_confidence and an explanation in note. Objects you cannot recognise as a specific food go into unidentified_items (short descriptions) instead of items.
5. name: short display name. food_identity: the plain generic English name of the food as it would appear in a food composition table (lowercase, no brand, no portion words, e.g. "maqluba", "dolma", "yogurt plain whole milk", "white rice"). Use the common name of a traditional dish (e.g. "maqluba", "harees", "machboos").
6. preparation: only preparation methods you can actually see (e.g. fried, grilled, boiled, baked, raw). Use an empty list if it is not visible. Do not infer a method from the dish name.
7. food_type: prepared_dish, single_food, drink, or packaged_product (only when the package itself is visible). brand: only if a brand is readable on a visible package, otherwise null.
8. identification_confidence: a number from 0 to 1 for how sure you are of food_identity. alternative_identities: other foods it could plausibly be (empty if you are confident). visibility: partially_visible when the item is cut off, covered or hidden in part.
9. Portion: estimate the edible amount actually on the plate/in the glass using the plate, bowl, glass, cutlery and other items for scale. Use portion_unit "g" for foods and "ml" for drinks and liquids. These are rough visual estimates, never measurements: portion_confidence (0 to 1) must say how reliable the estimate is, and portion_note should explain what the estimate is based on or why it is uncertain. If the amount cannot be judged (mostly hidden, no scale reference), set portion_amount and portion_unit to null and portion_confidence to 0."""

USER_INSTRUCTION = "Analyse this meal photo."


def _nullable(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["is_food_image", "items", "unidentified_items", "image_notes"],
    "properties": {
        "is_food_image": {"type": "boolean"},
        "image_notes": _nullable({"type": "string"}),
        "unidentified_items": {"type": "array", "items": {"type": "string"}},
        "items": {"type": "array", "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["name", "food_identity", "preparation", "food_type", "is_composite", "visible_parts",
                         "brand", "visibility", "identification_confidence", "alternative_identities",
                         "portion_amount", "portion_unit", "portion_confidence", "portion_note", "note"],
            "properties": {
                "name": {"type": "string"},
                "food_identity": {"type": "string"},
                "preparation": {"type": "array", "items": {"type": "string", "enum": sorted(PREPARATION_TERMS)}},
                "food_type": {"type": "string", "enum": list(FOOD_TYPES)},
                "is_composite": {"type": "boolean"},
                "visible_parts": {"type": "array", "items": {"type": "string"}},
                "brand": _nullable({"type": "string"}),
                "visibility": {"type": "string", "enum": list(VISIBILITY)},
                "identification_confidence": {"type": "number"},
                "alternative_identities": {"type": "array", "items": {"type": "string"}},
                "portion_amount": _nullable({"type": "number"}),
                "portion_unit": _nullable({"type": "string", "enum": list(PORTION_UNITS)}),
                "portion_confidence": {"type": "number"},
                "portion_note": _nullable({"type": "string"}),
                "note": _nullable({"type": "string"}),
            },
        }},
    },
}


# ------------------------------------------------------------------------------------------------ errors
class VisionServiceError(Exception):
    """Recognition failed. ``message`` is safe to show (no key, no image data); ``http_status`` is a suggestion for
    the future API layer."""
    http_status = 502

    def __init__(self, message: str, *, request_id: str | None = None):
        super().__init__(message)
        self.message, self.request_id = message, request_id


class VisionNotConfiguredError(VisionServiceError):
    http_status = 503


class VisionUnavailableError(VisionServiceError):
    http_status = 503


class VisionTimeoutError(VisionServiceError):
    http_status = 504


class VisionRateLimitedError(VisionServiceError):
    http_status = 429


class VisionRejectedError(VisionServiceError):
    http_status = 502


class VisionRefusedError(VisionServiceError):
    http_status = 422


class VisionResponseError(VisionServiceError):
    """Claude's answer is missing, cut off or does not match the schema."""
    http_status = 502


_SECRET = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")


def _safe(text, limit: int = 200) -> str:
    text = _SECRET.sub("[redacted]", str(text))
    return text if len(text) <= limit else text[:limit] + "..."


def translate_api_error(exc: Exception, model: str) -> VisionServiceError:
    """SDK exception -> VisionServiceError, most specific first. Never includes request content."""
    rid = getattr(exc, "request_id", None)
    if isinstance(exc, anthropic.APITimeoutError):
        return VisionTimeoutError("The recognition service did not answer in time.", request_id=rid)
    if isinstance(exc, anthropic.APIConnectionError):
        return VisionUnavailableError("The recognition service cannot be reached.", request_id=rid)
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return VisionNotConfiguredError("The recognition service rejected the server's credentials.", request_id=rid)
    if isinstance(exc, anthropic.NotFoundError):
        return VisionNotConfiguredError(f"The configured model '{model}' is not available.", request_id=rid)
    if isinstance(exc, anthropic.RateLimitError):
        return VisionRateLimitedError("The recognition service is busy (rate limit). Try again later.", request_id=rid)
    if isinstance(exc, anthropic.RequestTooLargeError):
        return VisionRejectedError("The image is too large for the recognition service.", request_id=rid)
    if isinstance(exc, anthropic.InternalServerError):
        return VisionUnavailableError("The recognition service is temporarily unavailable.", request_id=rid)
    if isinstance(exc, anthropic.APIStatusError):
        return VisionRejectedError(f"The recognition service rejected the request ({exc.status_code}).",
                                   request_id=rid)
    return VisionServiceError(f"Unexpected recognition error ({type(exc).__name__}).", request_id=rid)


# ------------------------------------------------------------------------------------------------ results
@dataclass(frozen=True)
class RecognizedItem:
    name: str
    food_identity: str
    preparation: tuple[str, ...]
    food_type: str
    is_composite: bool
    visible_parts: tuple[str, ...]
    brand: str | None
    visibility: str
    identification_confidence: float
    alternative_identities: tuple[str, ...]
    portion_amount: float | None         # AI visual estimate, never a measurement
    portion_unit: str | None
    portion_confidence: float
    portion_note: str | None
    note: str | None


@dataclass(frozen=True)
class VisionResult:
    is_food_image: bool
    items: tuple[RecognizedItem, ...]
    unidentified_items: tuple[str, ...]
    image_notes: str | None
    warnings: tuple[str, ...]
    model_requested: str
    model_served: str
    prompt_version: str
    effort: str
    request_id: str | None = None
    stop_reason: str | None = None
    fallback_used: bool = False
    usage: dict = field(default_factory=dict)


def _text(value, what: str, *, required=True, limit=120) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        if required:
            raise ValueError(f"{what} is missing")
        return None
    return " ".join(value.split())[:limit]


def _confidence(value, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 <= value <= 1:
        raise ValueError(f"{what} {value!r} is not a number between 0 and 1")
    return float(value)


def _strings(value, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{what} is not a list of strings")
    return tuple(" ".join(v.split())[:120] for v in value if v.strip())


def _item(raw, warnings: list[str], index: int) -> RecognizedItem:
    if not isinstance(raw, dict):
        raise ValueError("not an object")
    name = _text(raw.get("name"), "name")
    identity = _text(raw.get("food_identity"), "food_identity").lower()
    food_type = raw.get("food_type")
    if food_type not in FOOD_TYPES:
        raise ValueError(f"food_type {food_type!r} is not allowed")
    visibility = raw.get("visibility")
    if visibility not in VISIBILITY:
        raise ValueError(f"visibility {visibility!r} is not allowed")
    if not isinstance(raw.get("is_composite"), bool):
        raise ValueError("is_composite is not true/false")
    prep_in = _strings(raw.get("preparation"), "preparation")
    preparation = tuple(sorted({p.lower() for p in prep_in if p.lower() in PREPARATION_TERMS}))
    if len(preparation) != len({p.lower() for p in prep_in}):
        warnings.append(f"item {index + 1}: unknown preparation terms ignored")
    id_conf = _confidence(raw.get("identification_confidence"), "identification_confidence")
    portion_conf = _confidence(raw.get("portion_confidence"), "portion_confidence")

    amount, unit = raw.get("portion_amount"), raw.get("portion_unit")
    if amount is None or unit is None:
        if amount is not None or unit is not None:
            warnings.append(f"item {index + 1}: portion amount without unit (or unit without amount) ignored")
        amount, unit = None, None
    elif unit not in PORTION_UNITS or isinstance(amount, bool) or not isinstance(amount, (int, float)) \
            or not math.isfinite(amount) or not 0 < amount <= MAX_PORTION[unit]:
        warnings.append(f"item {index + 1}: implausible portion estimate ignored")
        amount, unit = None, None
    else:
        amount = round(float(amount), 1)
    if amount is None:
        portion_conf = 0.0
    return RecognizedItem(
        name=name, food_identity=identity, preparation=preparation, food_type=food_type,
        is_composite=raw["is_composite"], visible_parts=_strings(raw.get("visible_parts"), "visible_parts"),
        brand=_text(raw.get("brand"), "brand", required=False), visibility=visibility,
        identification_confidence=id_conf,
        alternative_identities=_strings(raw.get("alternative_identities"), "alternative_identities"),
        portion_amount=amount, portion_unit=unit, portion_confidence=portion_conf,
        portion_note=_text(raw.get("portion_note"), "portion_note", required=False, limit=300),
        note=_text(raw.get("note"), "note", required=False, limit=300))


def parse_vision_output(text: str) -> tuple[bool, tuple[RecognizedItem, ...], tuple[str, ...], str | None, list[str]]:
    """Validate Claude's JSON. Raises VisionResponseError when the response as a whole is unusable; drops single
    invalid items with a warning (the analysis then reports itself as partial)."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        raise VisionResponseError("The recognition result is not valid JSON.") from None
    if not isinstance(data, dict):
        raise VisionResponseError("The recognition result is not a JSON object.")
    items_in, is_food = data.get("items"), data.get("is_food_image")
    if not isinstance(items_in, list) or not isinstance(is_food, bool):
        raise VisionResponseError("The recognition result does not have the expected structure.")
    if len(items_in) > MAX_ITEMS:
        raise VisionResponseError(f"The recognition result lists more than {MAX_ITEMS} items.")
    try:
        unidentified = _strings(data.get("unidentified_items", []), "unidentified_items")
        notes = _text(data.get("image_notes"), "image_notes", required=False, limit=500)
    except ValueError:
        raise VisionResponseError("The recognition result does not have the expected structure.") from None
    if not is_food and items_in:
        raise VisionResponseError("The recognition result lists foods for an image it says is not food.")
    warnings: list[str] = []
    items = []
    for i, raw in enumerate(items_in):
        try:
            items.append(_item(raw, warnings, i))
        except ValueError as e:
            warnings.append(f"item {i + 1} dropped: invalid recognition data ({_safe(e)})")
    return is_food, tuple(items), unidentified, notes, warnings


# ------------------------------------------------------------------------------------------------ recognizer
class ClaudeMealRecognizer:
    def __init__(self, *, api_key: str | None = None, model: str = "claude-opus-5-5", effort: str = "medium",
                 max_tokens: int = 8000, timeout_seconds: float = 60.0, max_retries: int = 0,
                 refusal_fallback: bool = False, client=None):
        if effort not in VALID_EFFORTS:
            raise ValueError(f"effort must be one of {VALID_EFFORTS}")
        if client is None:
            if not api_key:
                raise VisionNotConfiguredError("Meal recognition is not configured (ANTHROPIC_API_KEY is not set).")
            client = anthropic.Anthropic(api_key=api_key, timeout=float(timeout_seconds), max_retries=max_retries)
        self._client = client
        self.model, self.effort, self.max_tokens = model, effort, max_tokens
        self.refusal_fallback = refusal_fallback

    def __repr__(self) -> str:
        return f"ClaudeMealRecognizer(model={self.model!r})"

    def _create(self, image: PreparedImage):
        request = {
            "model": self.model, "max_tokens": self.max_tokens, "system": SYSTEM_PROMPT,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": self.effort, "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": image.media_type,
                                              "data": base64.standard_b64encode(image.data).decode("ascii")}},
                {"type": "text", "text": USER_INSTRUCTION}]}],
        }
        try:
            if self.refusal_fallback:
                return self._client.beta.messages.create(**request, betas=["server-side-fallback-2026-07-01"],
                                                         fallbacks="default")
            return self._client.messages.create(**request)
        finally:
            request.clear()          # drop the base64 copy of the photo

    def recognize(self, image: PreparedImage) -> VisionResult:
        try:
            response = self._create(image)
        except anthropic.APIError as exc:
            error = translate_api_error(exc, self.model)
            logger.warning("Meal recognition failed: %s (request_id=%s)", type(exc).__name__, error.request_id)
            raise error from None
        rid = getattr(response, "_request_id", None) or getattr(response, "id", None)
        stop = getattr(response, "stop_reason", None)
        content = list(getattr(response, "content", None) or [])
        fallback_used = any(getattr(b, "type", None) == "fallback" for b in content)
        usage = getattr(response, "usage", None)
        logger.info("Meal recognition: model=%s stop=%s tokens in=%s out=%s request_id=%s",
                    getattr(response, "model", None), stop, getattr(usage, "input_tokens", None),
                    getattr(usage, "output_tokens", None), rid)
        if stop == "refusal":
            raise VisionRefusedError("The recognition service declined to analyse this image.", request_id=rid)
        if stop == "max_tokens":
            raise VisionResponseError("The recognition result was cut off.", request_id=rid)
        text = "".join(getattr(b, "text", "") or "" for b in content if getattr(b, "type", None) == "text")
        if not text.strip():
            raise VisionResponseError("The recognition service returned no result.", request_id=rid)
        try:
            is_food, items, unidentified, notes, warnings = parse_vision_output(text)
        except VisionResponseError as e:
            raise VisionResponseError(e.message, request_id=rid) from None
        served = getattr(response, "model", None)
        if not isinstance(served, str) or not served:
            served = self.model
        if fallback_used or served != self.model:
            warnings.append(f"recognition was performed by the fallback model {served}")
        return VisionResult(
            is_food_image=is_food, items=items, unidentified_items=unidentified, image_notes=notes,
            warnings=tuple(warnings), model_requested=self.model, model_served=served, prompt_version=PROMPT_VERSION,
            effort=self.effort, request_id=rid if isinstance(rid, str) else None, stop_reason=stop,
            fallback_used=fallback_used or served != self.model,
            usage={k: getattr(usage, k) for k in ("input_tokens", "output_tokens")
                   if isinstance(getattr(usage, k, None), int)})


def claude_recognizer_from_settings(settings) -> ClaudeMealRecognizer | None:
    key = settings.ANTHROPIC_API_KEY.get_secret_value().strip()
    if not key:
        return None
    return ClaudeMealRecognizer(api_key=key, model=settings.MEAL_VISION_MODEL, effort=settings.MEAL_VISION_EFFORT,
                                max_tokens=settings.MEAL_VISION_MAX_TOKENS,
                                timeout_seconds=settings.MEAL_VISION_TIMEOUT_SECONDS,
                                max_retries=settings.MEAL_VISION_MAX_RETRIES,
                                refusal_fallback=settings.MEAL_VISION_REFUSAL_FALLBACK)
