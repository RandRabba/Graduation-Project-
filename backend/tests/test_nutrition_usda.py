"""USDA FoodData Central client (Meal Analysis, Phase 1). Fully offline: every HTTP call goes to an
httpx.MockTransport. All FDC payloads below are SYNTHETIC (fictional IDs 9000001+, made-up values)."""
import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.services.nutrition.models import BasisUnit, FoodKind, ReviewStatus, Source, ValueStatus
from app.services.nutrition.usda import (UsdaFdcClient, UsdaUnavailableError, parse_nutrients, record_from_fdc,
                                         usda_client_from_settings)

KEY = "TEST-KEY-not-a-real-key"


def n(number, unit, value):
    return {"nutrientNumber": number, "unitName": unit, "value": value}


def food(fdc_id=9000001, description="Yogurt, plain, whole milk", data_type="SR Legacy", nutrients=None, **extra):
    return {"fdcId": fdc_id, "description": description, "dataType": data_type, "publicationDate": "2019-04-01",
            "foodNutrients": nutrients if nutrients is not None else
            [n("208", "KCAL", 61.0), n("205", "G", 4.66), n("203", "G", 3.47), n("204", "G", 3.25)], **extra}


class Recorder:
    def __init__(self, handler):
        self.handler, self.requests = handler, []

    def __call__(self, request):
        self.requests.append(request)
        return self.handler(request)


def client_with(handler, **kw):
    rec = Recorder(handler)
    return UsdaFdcClient(KEY, http_client=httpx.Client(transport=httpx.MockTransport(rec)), **kw), rec


def ok(foods):
    return lambda request: httpx.Response(200, json={"foods": foods})


# ---------------------------------------------------------------- records
def test_record_keeps_fdc_id_and_source_info():
    r = record_from_fdc(food(foodCategory={"description": "Dairy and Egg Products"}, ndbNumber="1116"))
    assert r.ref.source == Source.USDA_FDC and r.ref.record_id == "9000001" and str(r.ref) == "usda_fdc:9000001"
    assert r.name == "Yogurt, plain, whole milk" and r.category == "Dairy and Egg Products"
    assert r.source_name == "USDA FoodData Central" and r.source_version == "SR Legacy (2019-04-01)"
    assert r.review_status == ReviewStatus.REFERENCE_DATA and r.food_kind == FoodKind.GENERIC_FOOD
    assert (r.basis_amount, r.basis_unit) == (100.0, BasisUnit.GRAM)
    assert r.details["ndbNumber"] == "1116" and r.usable_for_calculation


def test_missing_nutrients_are_not_reported_not_zero():
    r = record_from_fdc(food(nutrients=[n("205", "G", 4.66)]))
    assert r.value("carbohydrate_g").value == 4.66
    for k in ("energy_kcal", "fat_g", "fiber_g", "sodium_mg"):
        assert r.value(k).value is None and r.value(k).status == ValueStatus.NOT_REPORTED
    assert r.missing_nutrients(["energy_kcal", "carbohydrate_g"]) == ("energy_kcal",)


def test_energy_priority_and_no_kj_conversion():
    assert parse_nutrients([n("958", "KCAL", 70), n("208", "KCAL", 61)])["energy_kcal"].value == 61
    e = parse_nutrients([n("957", "KCAL", 72), n("958", "KCAL", 70)])["energy_kcal"]
    assert e.value == 70 and "958" in e.note
    assert "energy_kcal" not in parse_nutrients([n("208", "kJ", 255)])          # kJ is not converted


def test_unexpected_units_and_bad_values_are_left_out():
    out = parse_nutrients([n("307", "G", 0.05), n("205", "G", -1), n("203", "G", None), n("204", "G", True),
                           {"nutrient": {"number": "291", "unitName": "G"}, "amount": 2.0}, "junk"])
    assert set(out) == {"fiber_g"} and out["fiber_g"].value == 2.0


@pytest.mark.parametrize("bad", [food(data_type="Survey (FNDDS)"), food(fdc_id=None), food(fdc_id="abc"),
                                 food(fdc_id=True), food(description=""), "x"])
def test_unrepresentable_records_dropped(bad):
    assert record_from_fdc(bad) is None


def test_branded_basis_from_serving_unit():
    ml = record_from_fdc(food(data_type="Branded", servingSizeUnit="MLT", brandOwner="Synthetic Dairy Co"))
    assert ml.basis_unit == BasisUnit.MILLILITRE and ml.food_kind == FoodKind.PACKAGED_PRODUCT
    assert ml.review_status == ReviewStatus.MANUFACTURER_LABEL and ml.details["brandOwner"] == "Synthetic Dairy Co"
    assert record_from_fdc(food(data_type="Branded", servingSizeUnit="g")).basis_unit == BasisUnit.GRAM
    assert record_from_fdc(food(data_type="Branded", servingSizeUnit="cup")) is None     # basis unknown
    assert record_from_fdc(food(data_type="Branded")) is None


def test_preparation_only_from_description():
    assert record_from_fdc(food(description="Chicken, breast, meat only, cooked, roasted")).preparation == \
        {"cooked", "roasted"}
    assert record_from_fdc(food()).preparation == frozenset()


# ---------------------------------------------------------------- client: requests and security
def test_key_sent_in_header_never_in_url_or_repr():
    c, rec = client_with(ok([food()]))
    c.search("yogurt plain whole milk")
    req = rec.requests[0]
    assert req.headers["X-Api-Key"] == KEY
    assert KEY not in str(req.url) and "api_key" not in str(req.url)
    assert req.url.path == "/fdc/v1/foods/search" and req.method == "POST"
    assert KEY not in repr(c)


def test_search_requests_only_generic_types_by_default():
    c, rec = client_with(ok([food(), food(9000002, data_type="Branded", servingSizeUnit="g")]))
    out = c.search("yogurt")
    import json
    assert json.loads(rec.requests[0].content)["dataType"] == ["Foundation", "SR Legacy"]
    assert [r.ref.record_id for r in out] == ["9000001"]              # branded answer ignored


def test_unsupported_data_types_rejected():
    c, rec = client_with(ok([]))
    with pytest.raises(ValueError):
        c.search("yogurt", data_types=("Survey (FNDDS)",))
    assert rec.requests == []


def test_empty_query_makes_no_request():
    c, rec = client_with(ok([food()]))
    assert c.search("  !! 123 ") == () and rec.requests == []


@pytest.mark.parametrize("response, reason", [
    (httpx.Response(429), "rate limit"), (httpx.Response(401), "key rejected"), (httpx.Response(403), "key rejected"),
    (httpx.Response(500), "service error"), (httpx.Response(302), "unexpected"),
    (httpx.Response(200, text="<html>"), "invalid response"), (httpx.Response(200, json={"x": 1}), "invalid response"),
])
def test_api_errors_mapped(response, reason):
    c, _ = client_with(lambda request: response)
    with pytest.raises(UsdaUnavailableError, match=reason) as e:
        c.search("yogurt")
    assert KEY not in str(e.value)


@pytest.mark.parametrize("exc, reason", [(httpx.ReadTimeout("t"), "timed out"),
                                         (httpx.ConnectError("c"), "unreachable")])
def test_network_errors_mapped(exc, reason):
    def boom(request):
        raise exc
    c, _ = client_with(boom)
    with pytest.raises(UsdaUnavailableError, match=reason):
        c.search("yogurt")


def test_errors_are_not_cached():
    calls = []

    def flaky(request):
        calls.append(1)
        return httpx.Response(500) if len(calls) == 1 else httpx.Response(200, json={"foods": [food()]})
    c, _ = client_with(flaky)
    with pytest.raises(UsdaUnavailableError):
        c.search("yogurt")
    assert len(c.search("yogurt")) == 1 and len(calls) == 2


def test_get_record_and_404():
    c, rec = client_with(lambda r: httpx.Response(404) if r.url.path.endswith("/9") else httpx.Response(200, json=food()))
    assert c.get_record(9000001).ref.record_id == "9000001"
    assert rec.requests[0].url.path == "/fdc/v1/food/9000001"
    assert c.get_record("9") is None
    with pytest.raises(ValueError):
        c.get_record("9000001/../x")


# ---------------------------------------------------------------- cache
def test_cache_avoids_repeated_requests_and_expires():
    now = [0.0]
    c, rec = client_with(ok([food()]), cache_ttl_seconds=100, negative_ttl_seconds=10, clock=lambda: now[0])
    a = c.search("Yogurt")
    assert c.search("yogurt!") == a and len(rec.requests) == 1        # same normalized query -> cached
    now[0] = 101
    c.search("yogurt")
    assert len(rec.requests) == 2


def test_negative_cache_shorter():
    now = [0.0]
    c, rec = client_with(ok([]), cache_ttl_seconds=100, negative_ttl_seconds=10, clock=lambda: now[0])
    assert c.search("zzz") == ()
    c.search("zzz")
    assert len(rec.requests) == 1
    now[0] = 11
    c.search("zzz")
    assert len(rec.requests) == 2


def test_cache_holds_records_only():
    c, _ = client_with(ok([food()]))
    c.search("yogurt")
    for value in c._cache.values():
        assert all(type(r).__name__ == "NutritionRecord" for r in value[1])


# ---------------------------------------------------------------- settings
def test_factory_disabled_or_without_key():
    assert usda_client_from_settings(Settings(USDA_FDC_ENABLED=False, USDA_FDC_API_KEY=SecretStr(KEY))) is None
    assert usda_client_from_settings(Settings(USDA_FDC_ENABLED=True, USDA_FDC_API_KEY=SecretStr("  "))) is None
    c = usda_client_from_settings(Settings(USDA_FDC_ENABLED=True, USDA_FDC_API_KEY=SecretStr(KEY),
                                           USDA_FDC_TIMEOUT_SECONDS=3))
    assert isinstance(c, UsdaFdcClient) and c._timeout == 3


def test_settings_never_show_the_key():
    s = Settings(USDA_FDC_API_KEY=SecretStr(KEY))
    assert KEY not in repr(s) and KEY not in str(s.model_dump())


def test_client_requires_key():
    with pytest.raises(ValueError):
        UsdaFdcClient("")
