"""Matching and portion calculation (Meal Analysis, Phase 1). Offline. Bahrain records come from the real dataset
(read only); USDA answers are SYNTHETIC (fictional IDs 9000001+, made-up values) served by httpx.MockTransport."""
import math

import httpx
import pytest

from app.core.config import settings
from app.services.nutrition.bahrain import load_bahrain_dataset
from app.services.nutrition.calculation import (CalculationError, Portion, VerifiedDensity, calculate_portion,
                                                total_nutrients)
from app.services.nutrition.matching import FoodQuery, MatchResult, MatchStatus, match_food
from app.services.nutrition.models import (BasisUnit, FoodKind, FoodRef, NutrientValue, NutritionRecord,
                                           ReviewStatus, Source, ValueStatus)
from app.services.nutrition.usda import UsdaFdcClient, record_from_fdc


@pytest.fixture(scope="module")
def ds():
    return load_bahrain_dataset(settings.BAHRAIN_FCT_PATH, settings.BAHRAIN_FCT_SHA256)


def n(number, unit, value):
    return {"nutrientNumber": number, "unitName": unit, "value": value}


CORE = [n("208", "KCAL", 61.0), n("205", "G", 4.66), n("203", "G", 3.47)]


def fdc(fdc_id, description, data_type="SR Legacy", nutrients=CORE, **extra):
    return {"fdcId": fdc_id, "description": description, "dataType": data_type, "publicationDate": "2019-04-01",
            "foodNutrients": nutrients, **extra}


def usda(foods=None, status=200):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(status, json={"foods": foods or []}) if status == 200 else httpx.Response(status)
    return UsdaFdcClient("TEST-KEY", http_client=httpx.Client(transport=httpx.MockTransport(handler))), requests


# ================================================================ matching
def test_bahrain_dish_selected_without_asking_usda(ds):
    client, requests = usda([fdc(9000001, "Bread, tanoor")])
    r = match_food(FoodQuery("Khubz Tanoor"), bahrain=ds, usda=client)
    assert r.status == MatchStatus.MATCHED and str(r.record.ref) == "bahrain_fct:FOOD_0001"
    assert requests == []                                           # no unnecessary request
    assert match_food(FoodQuery("tanoor bread"), bahrain=ds).record.ref.record_id == "FOOD_0001"   # alias


def test_usda_selected_when_bahrain_has_no_suitable_record(ds):
    client, _ = usda([fdc(9000001, "Yogurt, plain, whole milk"), fdc(9000002, "Yogurt, Greek, plain, whole milk")])
    r = match_food(FoodQuery("yogurt plain whole milk"), bahrain=ds, usda=client)
    assert r.status == MatchStatus.MATCHED and str(r.record.ref) == "usda_fdc:9000001"
    rejected = [c for c in r.candidates if not c.accepted]
    assert [c.ref for c in rejected] == ["usda_fdc:9000002"] and "identity differs" in rejected[0].reason


def test_superficial_name_similarity_is_not_a_match(ds):
    client, _ = usda([fdc(9000001, "Yogurt, plain, whole milk")])
    r = match_food(FoodQuery("yogurt"), bahrain=ds, usda=client)
    assert r.status == MatchStatus.UNKNOWN and r.record is None
    # "yogurt full cream" is not the Bahrain phrase "yogurt full cream taibah" -> no Bahrain candidate at all
    r2 = match_food(FoodQuery("yogurt full cream"), bahrain=ds)
    assert r2.status == MatchStatus.UNKNOWN and r2.candidates == ()
    assert match_food(FoodQuery("khubz"), bahrain=ds).status == MatchStatus.UNKNOWN


def test_unknown_food(ds):
    client, requests = usda([])
    r = match_food(FoodQuery("maqluba"), bahrain=ds, usda=client)
    assert r.status == MatchStatus.UNKNOWN and r.record is None and len(requests) == 1
    r = match_food(FoodQuery("maqluba"), bahrain=ds, usda=None)
    assert r.status == MatchStatus.UNKNOWN and "not configured" in r.reason
    assert match_food(FoodQuery("  ?! "), bahrain=ds).status == MatchStatus.UNKNOWN


def test_ambiguous_when_several_suitable_records(ds):
    client, _ = usda([fdc(9000001, "Yogurt, plain, whole milk", "Foundation"),
                      fdc(9000002, "Yogurt, plain, whole milk", "SR Legacy")])
    r = match_food(FoodQuery("yogurt plain whole milk"), bahrain=ds, usda=client)
    assert r.status == MatchStatus.AMBIGUOUS and r.record is None
    assert "usda_fdc:9000001" in r.reason and "usda_fdc:9000002" in r.reason


def test_duplicate_bahrain_phrase_never_resolved_automatically(ds):
    r = match_food(FoodQuery("cocktail ring snack", kind=FoodKind.PACKAGED_PRODUCT), bahrain=ds)
    assert r.status == MatchStatus.UNKNOWN                          # both duplicates need manual review
    assert [c.ref for c in r.candidates] == ["bahrain_fct:FOOD_0094", "bahrain_fct:FOOD_0095"]
    assert all("needs_manual_review" in c.reason for c in r.candidates)


def test_preparation_must_be_stated_by_the_record(ds):
    foods = [fdc(9000001, "Chicken, breast, cooked, roasted"), fdc(9000002, "Chicken, breast, cooked, grilled"),
             fdc(9000003, "Chicken, breast, raw")]
    client, _ = usda(foods)
    r = match_food(FoodQuery("chicken breast", preparation=frozenset({"roasted"})), bahrain=ds, usda=client)
    assert r.status == MatchStatus.MATCHED and r.record.ref.record_id == "9000001"
    r = match_food(FoodQuery("grilled chicken breast"), bahrain=ds, usda=client)
    assert r.record.ref.record_id == "9000002"
    r = match_food(FoodQuery("chicken breast"), bahrain=ds, usda=client)     # preparation not stated
    assert r.status == MatchStatus.UNKNOWN and all("states no preparation" in c.reason for c in r.candidates)
    r = match_food(FoodQuery("chicken breast", preparation=frozenset({"cooked"})), bahrain=ds, usda=client)
    assert r.status == MatchStatus.AMBIGUOUS                                 # roasted or grilled?
    with pytest.raises(ValueError):
        FoodQuery("chicken", preparation=frozenset({"magic"}))


def test_food_type_and_brand(ds):
    r = match_food(FoodQuery("yogurt full cream taibah"), bahrain=ds)
    assert r.status == MatchStatus.UNKNOWN and "packaged_product" in r.candidates[0].reason
    q = FoodQuery("yogurt full cream taibah", kind=FoodKind.PACKAGED_PRODUCT)
    client, requests = usda([])
    r = match_food(q, bahrain=ds, usda=client)
    assert r.status == MatchStatus.MATCHED and r.record.ref.record_id == "FOOD_0145"
    import json
    assert json.loads(requests[0].content)["dataType"] == ["Branded"]       # packaged -> branded only
    r = match_food(FoodQuery("yogurt full cream taibah", kind=FoodKind.PACKAGED_PRODUCT, brand="Almarai"),
                   bahrain=ds)
    assert r.status == MatchStatus.UNKNOWN and "brand" in r.candidates[0].reason
    r = match_food(FoodQuery("yogurt full cream taibah", kind=FoodKind.PACKAGED_PRODUCT, brand="Taibah"),
                   bahrain=ds)
    assert r.status == MatchStatus.MATCHED


def test_basis_unit_mismatch_rejected(ds):
    r = match_food(FoodQuery("khubz tanoor", portion_unit=BasisUnit.MILLILITRE), bahrain=ds)
    assert r.status == MatchStatus.UNKNOWN and "no g/ml interchange" in r.candidates[0].reason
    assert match_food(FoodQuery("khubz tanoor", portion_unit=BasisUnit.GRAM), bahrain=ds).status == \
        MatchStatus.MATCHED


def test_quality_blocks_basis_suspect_and_unreviewed(ds):
    r = match_food(FoodQuery("large white bread alosra", kind=FoodKind.PACKAGED_PRODUCT), bahrain=ds)
    assert r.status == MatchStatus.UNKNOWN and "needs_manual_review" in r.candidates[0].reason
    client, _ = usda([fdc(9000001, "Lentils, raw", nutrients=[n("208", "KCAL", 352)])])   # no carbohydrate
    r = match_food(FoodQuery("lentils raw"), bahrain=ds, usda=client)
    assert r.status == MatchStatus.UNKNOWN and "carbohydrate_g" in r.candidates[0].reason


def test_usda_unavailable_is_reported_not_guessed(ds):
    client, _ = usda(status=503)
    r = match_food(FoodQuery("maqluba"), bahrain=ds, usda=client)
    assert r.status == MatchStatus.SOURCE_UNAVAILABLE and r.record is None
    q = FoodQuery("yogurt full cream taibah", kind=FoodKind.PACKAGED_PRODUCT)
    assert match_food(q, bahrain=ds, usda=client).status == MatchStatus.SOURCE_UNAVAILABLE


def test_match_result_consistency():
    with pytest.raises(ValueError):
        MatchResult(MatchStatus.MATCHED, FoodQuery("x"), None, "r")


# ================================================================ separation of sources
def test_sources_and_id_namespaces_stay_separate(ds):
    b = ds.get("FOOD_0001")
    u = record_from_fdc(fdc(9000001, "Yogurt, plain, whole milk"))
    assert b.ref != FoodRef(Source.USDA_FDC, "FOOD_0001")
    assert FoodRef(Source.BAHRAIN_FCT, "9000001") != u.ref
    assert (b.source_name, b.source_version) != (u.source_name, u.source_version)
    client, _ = usda([fdc(9000001, "Yogurt, plain, whole milk")])
    r = match_food(FoodQuery("yogurt plain whole milk"), bahrain=ds, usda=client)
    assert all(c.ref.startswith(("bahrain_fct:", "usda_fdc:")) for c in r.candidates)
    assert r.record.ref.source == Source.USDA_FDC and r.record.source_checksum is None
    with pytest.raises(ValueError):
        FoodRef("bahrain_fct", "FOOD_0001")             # a plain string is not a source
    with pytest.raises(ValueError):
        FoodRef(Source.USDA_FDC, "")


# ================================================================ calculation
def record(basis=BasisUnit.GRAM, **nutrients):
    """A SYNTHETIC record for calculation tests."""
    vals = {k: (NutrientValue(v, u, ValueStatus.REPORTED) if v is not None else NutrientValue(None, u, s))
            for k, (v, u, s) in nutrients.items()}
    return NutritionRecord(FoodRef(Source.USDA_FDC, "9000009"), "Synthetic food", FoodKind.GENERIC_FOOD, None, 100.0,
                           basis, vals, "SYNTHETIC", "test", ReviewStatus.REFERENCE_DATA)


def test_per_100g_calculation_real_record(ds):
    p = calculate_portion(ds.get("FOOD_0001"), Portion(150, "g"))
    assert math.isclose(p.nutrients["energy_kcal"].amount, 299 * 150 / 100)
    assert math.isclose(p.nutrients["carbohydrate_g"].amount, 62 * 1.5)
    assert p.nutrients["fat_g"].amount is None and p.nutrients["fat_g"].status == ValueStatus.NOT_DEFINED
    assert p.nutrients["tfa_g"].amount is None                         # "<0.20" is not 0.2 and not 0
    assert "fat_g" in p.missing() and p.record_ref == "bahrain_fct:FOOD_0001" and p.conversion is None


def test_per_100ml_handling():
    r = record(BasisUnit.MILLILITRE, energy_kcal=(42.0, "kcal", None))
    assert math.isclose(calculate_portion(r, Portion(250, BasisUnit.MILLILITRE)).nutrients["energy_kcal"].amount,
                        105.0)
    with pytest.raises(CalculationError, match="not interchangeable"):
        calculate_portion(r, Portion(250, "g"))


def test_invalid_unit_conversions(ds):
    with pytest.raises(CalculationError, match="not interchangeable"):
        calculate_portion(ds.get("FOOD_0001"), Portion(100, "ml"))
    for bad in [("100", "g"), (0, "g"), (-5, "g"), (float("nan"), "g"), (float("inf"), "g"), (True, "g")]:
        with pytest.raises(CalculationError):
            Portion(*bad)
    for unit in ["cup", "oz", "serving", "kg"]:
        with pytest.raises(CalculationError):
            Portion(100, unit)
    with pytest.raises(CalculationError):
        VerifiedDensity(1.03, "")
    with pytest.raises(CalculationError):
        VerifiedDensity(0, "lab")


def test_verified_density_conversion_is_explicit():
    r = record(BasisUnit.GRAM, carbohydrate_g=(5.0, "g", None))
    p = calculate_portion(r, Portion(200, "ml"), VerifiedDensity(1.03, "SYNTHETIC lab sheet"))
    assert math.isclose(p.basis_amount_used, 206.0) and math.isclose(p.nutrients["carbohydrate_g"].amount, 10.3)
    assert "1.03 g/ml" in p.conversion and "SYNTHETIC lab sheet" in p.conversion
    r_ml = record(BasisUnit.MILLILITRE, carbohydrate_g=(5.0, "g", None))
    p = calculate_portion(r_ml, Portion(103, "g"), VerifiedDensity(1.03, "SYNTHETIC lab sheet"))
    assert math.isclose(p.basis_amount_used, 100.0)


def test_totals_complete_and_partial(ds):
    bread = calculate_portion(ds.get("FOOD_0001"), Portion(100, "g"), nutrient_keys=["energy_kcal", "fat_g"])
    other = calculate_portion(record(energy_kcal=(50.0, "kcal", None), fat_g=(2.0, "g", None)), Portion(200, "g"))
    t = total_nutrients([bread, other])
    assert math.isclose(t.nutrients["energy_kcal"].amount, 299 + 100) and t.nutrients["energy_kcal"].complete
    fat = t.nutrients["fat_g"]
    assert fat.amount == 4.0 and not fat.complete and fat.components_included == 1 and fat.components_total == 2
    assert fat.missing_from == ("bahrain_fct:FOOD_0001",) and not t.complete
    none = total_nutrients([bread], ["fat_g", "sodium_mg"])
    assert none.nutrients["fat_g"].amount is None and none.nutrients["sodium_mg"].amount is None   # never 0
    with pytest.raises(CalculationError):
        total_nutrients([])


def test_totals_refuse_mixed_units():
    a = calculate_portion(record(vitamin_x=(1.0, "mg", None)), Portion(100, "g"))
    b = calculate_portion(record(vitamin_x=(1.0, "mcg", None)), Portion(100, "g"))
    with pytest.raises(CalculationError, match="different units"):
        total_nutrients([a, b])
