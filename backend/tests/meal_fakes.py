"""Test helpers for Meal Analysis (Phase 2). Everything here is SYNTHETIC: generated coloured shapes instead of
photos, fake Claude responses, fictional USDA records (IDs 9000001+). No real patient data or meal photos."""
import io
import json
from types import SimpleNamespace

from PIL import Image


def synthetic_image(fmt="JPEG", size=(640, 480), mode="RGB", color=(200, 120, 40), exif_gps=False) -> bytes:
    """A generated solid-colour picture (not a photo)."""
    img = Image.new(mode, size, color if mode != "RGBA" else color + (128,))
    out = io.BytesIO()
    kwargs = {}
    if exif_gps and fmt == "JPEG":
        exif = Image.Exif()
        exif[0x010F] = "SyntheticCam"            # Make
        exif[0x8825] = {1: "N", 2: (26.0, 13.0, 0.0)}   # GPSInfo (fictional)
        kwargs["exif"] = exif.tobytes()
    img.save(out, format=fmt, **kwargs)
    return out.getvalue()


def item(name, identity=None, *, preparation=(), food_type="prepared_dish", composite=False, parts=(), brand=None,
         visibility="clearly_visible", id_conf=0.9, alternatives=(), amount=200.0, unit="g", portion_conf=0.7,
         portion_note="compared with a 26 cm plate", note=None):
    return {"name": name, "food_identity": identity or name.lower(), "preparation": list(preparation),
            "food_type": food_type, "is_composite": composite, "visible_parts": list(parts), "brand": brand,
            "visibility": visibility, "identification_confidence": id_conf,
            "alternative_identities": list(alternatives), "portion_amount": amount, "portion_unit": unit,
            "portion_confidence": portion_conf, "portion_note": portion_note, "note": note}


def vision_payload(items, *, is_food=True, unidentified=(), notes=None):
    return {"is_food_image": is_food, "items": list(items), "unidentified_items": list(unidentified),
            "image_notes": notes}


def response(payload=None, *, text=None, stop="end_turn", model="claude-opus-5-5", extra_blocks=()):
    body = text if text is not None else json.dumps(payload)
    blocks = list(extra_blocks) + ([SimpleNamespace(type="text", text=body)] if body is not None else [])
    return SimpleNamespace(content=blocks, stop_reason=stop, model=model, id="msg_synthetic",
                           _request_id="req_synthetic", usage=SimpleNamespace(input_tokens=1500, output_tokens=300))


class FakeMessages:
    def __init__(self, outcome):
        self.outcome, self.calls = outcome, []

    def create(self, **kwargs):
        content = kwargs["messages"][0]["content"]
        self.calls.append({"keys": sorted(kwargs), "model": kwargs.get("model"),
                           "has_image": any(c.get("type") == "image" for c in content),
                           "media_type": content[0]["source"]["media_type"],
                           "b64_prefix": content[0]["source"]["data"][:16],
                           "output_config": kwargs.get("output_config"), "betas": kwargs.get("betas"),
                           "fallbacks": kwargs.get("fallbacks"), "thinking": kwargs.get("thinking")})
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome(kwargs) if callable(self.outcome) else self.outcome


class FakeAnthropic:
    """Stands in for anthropic.Anthropic: .messages.create and .beta.messages.create (no network)."""

    def __init__(self, outcome):
        self.messages = FakeMessages(outcome)
        self.beta = SimpleNamespace(messages=self.messages)
