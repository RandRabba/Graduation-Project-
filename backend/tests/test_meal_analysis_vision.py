"""Meal Analysis Phase 2: in-memory image preparation and Claude recognition (all offline, synthetic data)."""
import io
import json

import anthropic
import httpx2
import pytest
from PIL import Image

from app.services.meal_analysis.image import ImageProcessingError, prepared_image
from app.services.meal_analysis.vision import (OUTPUT_SCHEMA, PROMPT_VERSION, SYSTEM_PROMPT, ClaudeMealRecognizer,
                                               VisionNotConfiguredError, VisionRateLimitedError, VisionRefusedError,
                                               VisionRejectedError, VisionResponseError, VisionTimeoutError,
                                               VisionUnavailableError, claude_recognizer_from_settings,
                                               parse_vision_output)
from tests.meal_fakes import FakeAnthropic, item, response, synthetic_image, vision_payload

LIMITS = {"max_edge": 1568, "max_upload_bytes": 15 * 1024 * 1024, "max_pixels": 50_000_000}


# ================================================================ image preparation
@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_supported_formats_reencoded_as_jpeg(fmt):
    with prepared_image(synthetic_image(fmt), **LIMITS) as img:
        assert img.media_type == "image/jpeg" and img.data[:2] == b"\xff\xd8"
        assert img.original_format == fmt and img.sent_size == (640, 480)


def test_large_image_resized_and_transparency_flattened():
    with prepared_image(synthetic_image("PNG", size=(4000, 3000), mode="RGBA"), **LIMITS) as img:
        assert img.resized and max(img.sent_size) == 1568


def test_exif_metadata_removed():
    raw = synthetic_image(exif_gps=True)
    assert Image.open(io.BytesIO(raw)).getexif().get(0x8825)            # the synthetic input has GPS data
    with prepared_image(raw, **LIMITS) as img:
        exif = Image.open(io.BytesIO(img.data)).getexif()
        assert 0x8825 not in exif and 0x010F not in exif


@pytest.mark.parametrize("raw, message", [
    (b"", "empty"), (b"not an image at all", "not a readable image"), ("text", "not image data"),
    (synthetic_image("GIF"), "Unsupported image format"), (synthetic_image()[:200], "not a readable image"),
])
def test_invalid_images_rejected(raw, message):
    with pytest.raises(ImageProcessingError, match=message):
        with prepared_image(raw, **LIMITS):
            pass


def test_size_limits():
    raw = synthetic_image()
    with pytest.raises(ImageProcessingError) as e:
        with prepared_image(raw, max_edge=1568, max_upload_bytes=len(raw) - 1, max_pixels=50_000_000):
            pass
    assert e.value.too_large
    with pytest.raises(ImageProcessingError, match="dimensions"):
        with prepared_image(raw, max_edge=1568, max_upload_bytes=10**8, max_pixels=1000):
            pass


def test_prepared_image_released_after_use_and_on_error():
    with prepared_image(synthetic_image(), **LIMITS) as img:
        assert not img.released and "bytes" not in repr(img).lower() and len(img.data) > 100
    assert img.released
    with pytest.raises(ImageProcessingError):
        img.data
    with pytest.raises(RuntimeError):
        with prepared_image(synthetic_image(), **LIMITS) as img2:
            raise RuntimeError("boom")
    assert img2.released


def test_pillow_images_closed(monkeypatch):
    opened = []
    real_open = Image.open

    def tracking_open(*a, **k):
        im = real_open(*a, **k)
        opened.append(im)
        return im
    monkeypatch.setattr("app.services.meal_analysis.image.Image.open", tracking_open)
    with prepared_image(synthetic_image(size=(3000, 2000)), **LIMITS):
        pass
    assert opened
    for im in opened:
        with pytest.raises(ValueError):
            im.getpixel((0, 0))          # closed image


# ================================================================ response parsing
def test_parse_multiple_items_and_composite():
    payload = vision_payload([
        item("Maqluba", composite=True, parts=["rice", "fried aubergine", "chicken"]),
        item("Dolma", "dolma with meat", composite=True, parts=["vine leaves"], amount=150),
        item("Yogurt", "yogurt plain whole milk", food_type="single_food", amount=120),
    ])
    is_food, items, unidentified, notes, warnings = parse_vision_output(json.dumps(payload))
    assert is_food and len(items) == 3 and warnings == []
    assert items[0].is_composite and items[0].visible_parts == ("rice", "fried aubergine", "chicken")
    assert items[1].food_identity == "dolma with meat" and items[2].portion_amount == 120.0


@pytest.mark.parametrize("text", ["not json", "[]", json.dumps({"items": []}), json.dumps({"is_food_image": "yes",
                                  "items": []}), json.dumps(vision_payload([item("X")], is_food=False)),
                                  json.dumps(vision_payload([item("X")] * 31))])
def test_malformed_responses_rejected(text):
    with pytest.raises(VisionResponseError):
        parse_vision_output(text)


@pytest.mark.parametrize("bad", [
    {"identification_confidence": 1.5}, {"identification_confidence": "high"}, {"portion_confidence": -0.1},
    {"food_type": "snack"}, {"visibility": "hidden"}, {"name": ""}, {"food_identity": None},
    {"is_composite": "no"}, {"visible_parts": "rice"}, {"identification_confidence": float("nan")},
])
def test_invalid_items_dropped_with_warning(bad):
    payload = vision_payload([item("Hummus"), {**item("Bad"), **bad}])
    _, items, _, _, warnings = parse_vision_output(json.dumps(payload))
    assert [i.name for i in items] == ["Hummus"]
    assert len(warnings) == 1 and "item 2 dropped" in warnings[0]


@pytest.mark.parametrize("amount, unit", [(0, "g"), (-5, "g"), (5000, "g"), (100, "cup"), (100, None),
                                          (None, "g"), (True, "g")])
def test_implausible_portions_become_not_estimated(amount, unit):
    _, items, _, _, warnings = parse_vision_output(json.dumps(vision_payload([item("Hummus", amount=amount,
                                                                                    unit=unit)])))
    assert items[0].portion_amount is None and items[0].portion_unit is None and items[0].portion_confidence == 0
    assert warnings


def test_unknown_preparation_terms_dropped():
    _, items, _, _, warnings = parse_vision_output(json.dumps(vision_payload([item("Fish",
                                                                                    preparation=["fried",
                                                                                                 "magic"])])))
    assert items[0].preparation == ("fried",) and warnings


# ================================================================ recognizer
def recognize(outcome, **kw):
    client = FakeAnthropic(outcome)
    rec = ClaudeMealRecognizer(client=client, **kw)
    with prepared_image(synthetic_image(), **LIMITS) as img:
        return rec.recognize(img), client


def test_request_shape_and_result_metadata():
    result, client = recognize(response(vision_payload([item("Hummus")])))
    call = client.messages.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["has_image"] and call["media_type"] == "image/jpeg"
    assert call["output_config"]["format"]["schema"] == OUTPUT_SCHEMA and call["output_config"]["effort"] == "medium"
    assert call["thinking"] == {"type": "adaptive"}
    assert call["betas"] is None and call["fallbacks"] is None          # refusal fallback is OFF by default
    assert result.prompt_version == PROMPT_VERSION and result.model_served == "claude-opus-5-5"
    assert result.request_id == "req_synthetic" and not result.fallback_used
    assert "nutri" in SYSTEM_PROMPT.lower() and "never output calories" in SYSTEM_PROMPT


def test_refusal_fallback_only_when_enabled():
    result, client = recognize(response(vision_payload([])), refusal_fallback=True)
    assert client.messages.calls[0]["fallbacks"] == "default"
    assert client.messages.calls[0]["betas"] == ["server-side-fallback-2026-07-01"]
    from app.core.config import Settings
    assert Settings().MEAL_VISION_REFUSAL_FALLBACK is False


def test_fallback_model_recorded():
    result, _ = recognize(response(vision_payload([item("Hummus")]), model="claude-opus-4-8"))
    assert result.fallback_used and result.model_served == "claude-opus-4-8"
    assert any("fallback model" in w for w in result.warnings)


@pytest.mark.parametrize("outcome, error", [
    (response(None, text=None, stop="refusal"), VisionRefusedError),
    (response(vision_payload([])), None),
    (response(None, text='{"is_food_image": true, "items": [', stop="max_tokens"), VisionResponseError),
    (response(None, text="   "), VisionResponseError),
    (response(None, text="Sorry, here is the result: {...}"), VisionResponseError),
])
def test_response_problems(outcome, error):
    if error is None:
        result, _ = recognize(outcome)
        assert result.items == ()
    else:
        with pytest.raises(error):
            recognize(outcome)


def _req():
    return httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def _status(cls, code):
    return cls("synthetic error", response=httpx2.Response(code, request=_req()), body=None)


@pytest.mark.parametrize("exc, error", [
    (anthropic.APITimeoutError(request=_req()), VisionTimeoutError),
    (anthropic.APIConnectionError(request=_req()), VisionUnavailableError),
    (_status(anthropic.AuthenticationError, 401), VisionNotConfiguredError),
    (_status(anthropic.NotFoundError, 404), VisionNotConfiguredError),
    (_status(anthropic.RateLimitError, 429), VisionRateLimitedError),
    (_status(anthropic.InternalServerError, 500), VisionUnavailableError),
    (_status(anthropic.BadRequestError, 400), VisionRejectedError),
])
def test_api_errors_translated(exc, error):
    with pytest.raises(error) as e:
        recognize(exc)
    assert "sk-ant" not in e.value.message and e.value.__cause__ is None


def test_factory_and_key_handling():
    from pydantic import SecretStr
    from app.core.config import Settings
    assert claude_recognizer_from_settings(Settings(ANTHROPIC_API_KEY=SecretStr(""))) is None
    r = claude_recognizer_from_settings(Settings(ANTHROPIC_API_KEY=SecretStr("sk-ant-SYNTHETIC-not-real")))
    assert isinstance(r, ClaudeMealRecognizer) and "sk-ant" not in repr(r)
    with pytest.raises(VisionNotConfiguredError):
        ClaudeMealRecognizer(api_key="")
    with pytest.raises(ValueError):
        ClaudeMealRecognizer(client=FakeAnthropic(None), effort="extreme")
