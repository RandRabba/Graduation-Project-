"""Meal Analysis Phase 2: photo -> components -> verified nutrition, end to end with mocked Claude and mocked USDA.
Bahrain records come from the real dataset (read only). Images are generated shapes, not meal photos; USDA
records are fictional (IDs 9000001+)."""
import base64
import builtins
import json
import logging
import math
import os
import tempfile

import httpx
import pytest

from app.core.config import settings
from app.services.meal_analysis.image import ImageProcessingError
from app.services.meal_analysis.schemas import MealAnalysisResult
from app.services.meal_analysis.service import MealAnalysisService, meal_analysis_service_from_settings
from app.services.meal_analysis.vision import (ClaudeMealRecognizer, VisionNotConfiguredError, VisionResponseError,
                                               VisionUnavailableError)
from app.services.nutrition.bahrain import load_bahrain_dataset
from app.services.nutrition.usda import UsdaFdcClient
from tests.meal_fakes import FakeAnthropic, item, response, synthetic_image, vision_payload


@pytest.fixture(scope="module")
def ds():
    return load_bahrain_dataset(settings.BAHRAIN_FCT_PATH, settings.BAHRAIN_FCT_SHA256)


def usda_mock(foods=(), status=200):
    def handler(request):
        if status != 200:
            return httpx.Response(status)
        return httpx.Response(200, json={"foods": list(foods)})
    return UsdaFdcClient("TEST-KEY", http_client=httpx.Client(transport=httpx.MockTransport(handler)))


YOGURT_FDC = {"fdcId": 9000001, "description": "Yogurt, plain, whole milk", "dataType": "SR Legacy",
              "publicationDate": "2019-04-01",
              "foodNutrients": [{"nutrientNumber": "208", "unitName": "KCAL", "value": 61.0},
                                {"nutrientNumber": "205", "unitName": "G", "value": 4.66},
                                {"nutrientNumber": "203", "unitName": "G", "value": 3.47},
                                {"nutrientNumber": "204", "unitName": "G", "value": 3.25}]}


def service(ds, payload_or_outcome, usda=None, **kw):
    outcome = response(payload_or_outcome) if isinstance(payload_or_outcome, dict) else payload_or_outcome
    client = FakeAnthropic(outcome)
    return MealAnalysisService(ClaudeMealRecognizer(client=client), ds, usda, **kw), client


def comp(result, cid):
    return next(c for c in result.components if c.component_id == cid)


# ================================================================ multiple foods / composite / sources
SPREAD = vision_payload([
    item("Maqluba", composite=True, parts=["rice", "fried aubergine", "chicken pieces"], amount=350),
    item("Dolma", "dolma with meat", composite=True, parts=["stuffed vine leaves"], amount=150),
    item("Tabbouleh", food_type="prepared_dish", amount=100),
    item("Yogurt", "yogurt plain whole milk", food_type="single_food", amount=120),
])


def test_multiple_foods_without_usda(ds):
    svc, _ = service(ds, SPREAD)
    r = svc.analyze(synthetic_image())
    assert [c.display_name for c in r.components] == ["Maqluba", "Dolma", "Tabbouleh", "Yogurt"]
    maq = comp(r, "c1")
    assert maq.is_composite and maq.visible_parts == ("rice", "fried aubergine", "chicken pieces")
    assert maq.nutrition_match.status == "unknown" and maq.nutrition_match.record_id is None   # no invented record
    assert not maq.contributes_to_totals and maq.nutrients == {}
    dolma = comp(r, "c2")
    assert dolma.nutrition_match.status == "matched" and dolma.nutrition_match.source == "bahrain_fct"
    assert dolma.nutrition_match.record_id.startswith("FOOD_") and dolma.contributes_to_totals
    assert comp(r, "c4").nutrition_match.status == "unknown"          # yogurt: USDA not configured
    assert r.totals.status == "partial" and "c1" in r.totals.note and "c4" in r.totals.note
    assert any("USDA FoodData Central is not configured" in w for w in r.warnings)
    usda_info = next(s for s in r.nutrition_sources if s.source == "usda_fdc")
    assert not usda_info.enabled and usda_info.version is None


def test_bahrain_and_usda_matching(ds):
    svc, _ = service(ds, SPREAD, usda=usda_mock([YOGURT_FDC]))
    r = svc.analyze(synthetic_image())
    yog = comp(r, "c4")
    assert yog.nutrition_match.status == "matched" and yog.nutrition_match.source == "usda_fdc"
    assert yog.nutrition_match.record_id == "9000001" and yog.nutrition_match.source_version == "SR Legacy (2019-04-01)"
    assert math.isclose(yog.nutrients["carbohydrate_g"].amount, 4.66 * 1.2)
    dolma = comp(r, "c2")
    assert dolma.nutrition_match.source == "bahrain_fct"               # local dish: Bahrain, not USDA
    rec = ds.get(dolma.nutrition_match.record_id)
    assert math.isclose(dolma.nutrients["carbohydrate_g"].amount, rec.value("carbohydrate_g").value * 1.5,
                        rel_tol=1e-6)
    sources = {s.source: s for s in r.nutrition_sources}
    assert sources["bahrain_fct"].version == "1.0.0" and sources["bahrain_fct"].checksum == ds.sha256
    assert sources["usda_fdc"].enabled and sources["usda_fdc"].version == "SR Legacy (2019-04-01)"
    total_carb = r.totals.nutrients["carbohydrate_g"]
    counted = [c for c in r.components if c.contributes_to_totals]
    assert math.isclose(total_carb.amount, sum(c.nutrients["carbohydrate_g"].amount for c in counted), rel_tol=1e-6)
    assert r.totals.status == "partial"                                 # maqluba still unknown


def test_complete_totals_when_everything_is_known(ds):
    svc, _ = service(ds, vision_payload([item("Chicken machboos", "machboos dajaj", composite=True,
                                              parts=["rice", "chicken"], amount=300)]))
    r = svc.analyze(synthetic_image())
    c = comp(r, "c1")
    assert c.nutrition_match.record_id == "FOOD_0008" and c.contributes_to_totals and c.missing_data == ()
    assert r.totals.status == "complete" and r.totals.components_counted == 1
    assert all(n.complete for n in r.totals.nutrients.values())
    assert math.isclose(r.totals.nutrients["energy_kcal"].amount,
                        ds.get("FOOD_0008").value("energy_kcal").value * 3, rel_tol=1e-6)


def test_missing_nutrients_stay_missing_and_make_totals_partial(ds):
    svc, _ = service(ds, vision_payload([item("Khubz", "khubz tanoor", amount=80)]))
    r = svc.analyze(synthetic_image())
    c = comp(r, "c1")
    assert c.nutrients["fat_g"].amount is None and c.nutrients["fat_g"].status == "not_defined"
    assert any(m.startswith("fat_g") for m in c.missing_data)
    fat = r.totals.nutrients["fat_g"]
    assert fat.amount is None and not fat.complete and fat.missing_from == ("c1",)     # None, never 0
    assert r.totals.status == "partial"


# ================================================================ uncertainty
def test_low_confidence_identification_not_matched(ds):
    svc, _ = service(ds, vision_payload([item("Hummus", id_conf=0.4)]))
    c = comp(svc.analyze(synthetic_image()), "c1")
    assert c.identification_status == "low_confidence" and c.nutrition_match.status == "not_attempted"
    assert not c.contributes_to_totals and "below" in c.missing_data[0]


def test_ambiguous_identification_not_matched(ds):
    svc, _ = service(ds, vision_payload([item("White dip", "hummus", id_conf=0.8,
                                              alternatives=["baba ghanoush", "labneh"])]))
    r = svc.analyze(synthetic_image())
    c = comp(r, "c1")
    assert c.identification_status == "ambiguous" and c.nutrition_match.status == "not_attempted"
    assert r.totals.status == "unavailable" and all(n.amount is None for n in r.totals.nutrients.values())


def test_portion_uncertainty(ds):
    svc, _ = service(ds, vision_payload([
        item("Hummus", amount=None, unit=None, portion_conf=0, portion_note="bowl mostly hidden"),
        item("Tabbouleh", amount=90, portion_conf=0.2),
        item("Khubz", "khubz tanoor", amount=80, portion_conf=0.8)]))
    r = svc.analyze(synthetic_image())
    hidden, low, ok = comp(r, "c1"), comp(r, "c2"), comp(r, "c3")
    assert hidden.portion.status == "not_estimated" and hidden.portion.amount is None
    assert low.portion.status == "low_confidence" and not low.contributes_to_totals
    assert hidden.nutrition_match.status == "matched" and not hidden.contributes_to_totals   # record known, amount not
    for c in (hidden, low, ok):
        assert c.portion.source == "ai_visual_estimate" and c.portion.is_measurement is False
    assert ok.contributes_to_totals and r.totals.status == "partial" and r.totals.components_counted == 1


def test_drink_in_ml_never_converted_to_grams(ds):
    svc, _ = service(ds, vision_payload([item("Hummus", amount=200, unit="ml", portion_conf=0.8)]))
    c = comp(svc.analyze(synthetic_image()), "c1")
    assert c.nutrition_match.status == "unknown" and not c.contributes_to_totals
    assert "no g/ml interchange" in c.nutrition_match.candidates[0].reason


def test_unidentified_and_invalid_items_make_totals_partial(ds):
    payload = vision_payload([item("Chicken machboos", "machboos dajaj", amount=300),
                              {**item("Broken"), "identification_confidence": 7}],
                             unidentified=["small dark sauce in a cup"])
    r = service(ds, payload)[0].analyze(synthetic_image())
    assert len(r.components) == 1 and r.unidentified_items == ("small dark sauce in a cup",)
    assert r.totals.status == "partial" and "dropped" in r.totals.note and "could not be identified" in r.totals.note


def test_not_a_food_image(ds):
    r = service(ds, vision_payload([], is_food=False, notes="a synthetic orange rectangle"))[0] \
        .analyze(synthetic_image())
    assert not r.is_food_image and r.components == () and r.totals.status == "unavailable"
    assert any("does not appear to show food" in w for w in r.warnings)


# ================================================================ failures
def test_usda_unavailable(ds):
    svc, _ = service(ds, vision_payload([item("Yogurt", "yogurt plain whole milk", food_type="single_food")]),
                     usda=usda_mock(status=503))
    r = svc.analyze(synthetic_image())
    c = comp(r, "c1")
    assert c.nutrition_match.status == "source_unavailable" and not c.contributes_to_totals
    assert any("could not be reached" in w for w in r.warnings)


def test_image_processing_errors_before_any_api_call(ds):
    svc, client = service(ds, vision_payload([]))
    for bad in (b"", b"\x89PNG broken", synthetic_image("GIF")):
        with pytest.raises(ImageProcessingError):
            svc.analyze(bad)
    assert client.messages.calls == []


def test_vision_errors_propagate(ds):
    import anthropic
    import httpx2
    svc, _ = service(ds, anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com")))
    with pytest.raises(VisionUnavailableError):
        svc.analyze(synthetic_image())
    svc, _ = service(ds, response(None, text="{not json"))
    with pytest.raises(VisionResponseError):
        svc.analyze(synthetic_image())


# ================================================================ privacy
def test_result_never_contains_image_data(ds, caplog):
    raw = synthetic_image()
    svc, client = service(ds, SPREAD, usda=usda_mock([YOGURT_FDC]))
    with caplog.at_level(logging.DEBUG):
        r = svc.analyze(raw)
    sent_prefix = client.messages.calls[0]["b64_prefix"]
    raw_b64 = base64.standard_b64encode(raw).decode()[:16]
    dumped = r.model_dump_json()
    for needle in (sent_prefix, raw_b64, "/9j/", "base64", "data:image", "http"):
        assert needle not in dumped
        assert needle not in caplog.text
    assert not any(k in json.loads(dumped) for k in ("image", "photo", "image_url", "image_bytes"))
    with pytest.raises(Exception):
        MealAnalysisResult(**{**r.model_dump(), "image_url": "x"})      # schema forbids extra fields


def test_no_files_written_and_prepared_image_released(ds, monkeypatch):
    seen = []
    svc, _ = service(ds, SPREAD)
    real_recognize = svc.recognizer.recognize

    def spy(image):
        seen.append(image)
        return real_recognize(image)
    monkeypatch.setattr(svc.recognizer, "recognize", spy)

    def no_files(*a, **k):
        raise AssertionError("the analysis tried to write or open a file")
    tmp_before = set(os.listdir(tempfile.gettempdir()))
    cwd_before = set(os.listdir("."))
    monkeypatch.setattr(builtins, "open", no_files)
    for name in ("NamedTemporaryFile", "TemporaryFile", "SpooledTemporaryFile", "mkstemp", "mkdtemp"):
        monkeypatch.setattr(tempfile, name, no_files)
    svc.analyze(synthetic_image())
    monkeypatch.undo()
    assert seen and seen[0].released                                   # wiped before nutrition lookup ended
    assert set(os.listdir(".")) == cwd_before
    assert not {f for f in set(os.listdir(tempfile.gettempdir())) - tmp_before if "jpg" in f.lower()}


def test_image_released_when_recognition_fails(ds, monkeypatch):
    import anthropic
    import httpx2
    seen = []
    svc, _ = service(ds, anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.anthropic.com")))
    real = svc.recognizer.recognize
    monkeypatch.setattr(svc.recognizer, "recognize", lambda img: (seen.append(img), real(img))[1])
    with pytest.raises(Exception):
        svc.analyze(synthetic_image())
    assert seen[0].released


def test_no_photo_cache(ds):
    svc, client = service(ds, SPREAD)
    raw = synthetic_image()
    svc.analyze(raw)
    svc.analyze(raw)
    assert len(client.messages.calls) == 2                              # identical photo -> analysed again
    assert not any("cache" in k for k in vars(svc)) and not any("cache" in k for k in vars(svc.recognizer))


def test_factory(monkeypatch):
    from pydantic import SecretStr
    from app.core.config import Settings
    no_key = meal_analysis_service_from_settings(Settings(ANTHROPIC_API_KEY=SecretStr("")))
    assert no_key.recognizer is None
    with pytest.raises(VisionNotConfiguredError):
        no_key.analyze(synthetic_image())
    svc =meal_analysis_service_from_settings(Settings(ANTHROPIC_API_KEY=SecretStr("sk-ant-SYNTHETIC"),
                                                       USDA_FDC_ENABLED=False))
    assert isinstance(svc, MealAnalysisService) and svc.usda is None and svc.min_id == 0.6
    with pytest.raises(ValueError):
        MealAnalysisService(svc.recognizer, svc.bahrain, min_identification_confidence=2)
