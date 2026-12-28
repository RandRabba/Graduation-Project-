"""Cross-layer check: a nutrient the catalogue does not report (protein / fat in the SYNTHETIC fixture foods) is never
presented by the API as an exact value - in a stored plan's meal and day totals, and in a replacement assessment's
items and totals. Unknown stays unknown (open upper bound, exact=false); it never becomes 0."""
from __future__ import annotations

import pytest

pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")

from test_gmp_meal_replacement import A, H, env, make_plan, suitable  # noqa: E402,F401

UNREPORTED = ("protein_g", "fat_g")          # not_reported for every fixture food
REPORTED = ("energy_kcal", "carbohydrate_g", "fiber_g")


def _walk_ranges(obj, path=""):
    """Every {lower, upper, exact} range inside a JSON answer, with the nutrient key it belongs to."""
    if isinstance(obj, dict):
        if set(obj) >= {"lower", "upper", "exact"}:
            yield path.rsplit(".", 1)[-1], obj
        for k, v in obj.items():
            yield from _walk_ranges(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk_ranges(v, f"{path}[{i}]")


def _check(answer):
    seen = {"unreported": 0, "reported": 0}
    for nutrient, r in _walk_ranges(answer):
        if nutrient in UNREPORTED:
            seen["unreported"] += 1
            assert r["exact"] is False and r["upper"] is None, (nutrient, r)    # never an exact 0
        elif nutrient in REPORTED:
            seen["reported"] += 1
            assert r["exact"] is True and r["lower"] == r["upper"], (nutrient, r)
    assert seen["unreported"] > 0 and seen["reported"] > 0
    return seen


def test_a_stored_plan_never_turns_an_unreported_nutrient_into_zero(env):
    plan = make_plan(env)
    _check(plan)
    stored = env["client"].get(f"/gmp/meal-plans/{plan['plan_id']}", headers=H(A)).json()
    _check(stored)


def test_a_replacement_assessment_keeps_unknown_values_unknown(env):
    plan = make_plan(env)
    _, data = suitable(env, plan)
    seen = _check(data["chosen"])
    assert seen["unreported"] >= 2 * 2                       # item and total level, both nutrients
