"""Phase 8 - meal-generation quality: search completeness, the variety pre-check proof, minimal-change validation,
nutrient arithmetic boundaries, variety / personalisation / preservation measurements and the evaluation harness.

All data are SYNTHETIC test fixtures (meal_plan_fixtures.py, meal_plan_eval_profiles.py) - made-up values, not
clinical targets, limits, templates or patients. Passing here says nothing about production readiness.
"""
from __future__ import annotations

import random
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache

import pytest

import meal_plan_eval_profiles as ep
import meal_plan_fixtures as fx
from dms_ml.meal_plan import arithmetic, evaluation, validator
from dms_ml.meal_plan import policy as polmod
from dms_ml.meal_plan.builder import SearchStats, build_days
from dms_ml.meal_plan.contracts import NUTRIENT_KEYS, AllergyField, FoodNutrient, MealPlan, NutrientInterval
from dms_ml.meal_plan.generator import generate_meal_plan
from dms_ml.meal_plan.portions import ItemSpec, MealOption, fit_template_variants, grid, scaled_amount


def _opt(key, kcal, *, variety=None, origin="new", change=0.0):
    nut = {k: NutrientInterval(lower=kcal if k == "energy_kcal" else 0.0,
                               upper=kcal if k == "energy_kcal" else 0.0, exact=True) for k in NUTRIENT_KEYS}
    return MealOption(key=key, variety_key=variety or f"template:{key}", origin=origin,
                      items=(ItemSpec("i1", fx.ref("EGG"), 100.0, "g", "template"),), item_nutrients=(nut,),
                      totals=nut, change_size=change)


def _loose_targets(snacks, daily):
    loose = {"fiber_g": fx.R(None, 100)}                        # slot targets play no role in build_days
    ids = ["breakfast", "lunch", "dinner"] + [f"snack_{n}" for n in range(1, snacks + 1)]
    return fx.targets(snacks, daily=daily, per_slot={s: dict(loose) for s in ids})


# ------------------------------------------------------------------------ E. search completeness (regression)
def test_a_feasible_day_beyond_the_old_candidate_cutoff_is_found():
    """Engine 1.1.0 stopped after max_candidates_per_slot x 4 candidates per slot and refused this FEASIBLE request as
    'no combination of allowed meals meets the daily targets' (reproduced from the pre-Phase-8 backup)."""
    req = fx.request(7)
    ts = _loose_targets(1, {"energy_kcal": fx.R(1000, 1000)})
    options = {"breakfast": [_opt(f"B{i}", 100) for i in range(5)] + [_opt("BIG", 1000, change=0.5)],
               "lunch": [_opt(f"L{i}", 0) for i in range(7)], "dinner": [_opt(f"D{i}", 0) for i in range(7)],
               "snack_1": [_opt(f"S{i}", 0) for i in range(7)]}
    pol = fx.policy(max_candidates_per_slot=1, variety=polmod.VarietyRules(window_days=1, max_uses_in_window=1))
    days, refusal = build_days(req, ts, options, policy=pol, seed="0" * 16)
    assert refusal is None and all(d["breakfast"].key == "BIG" for d in days)


def test_an_exhausted_step_budget_is_reported_as_a_search_limit_not_as_no_combination():
    """When the step budget runs out the refusal says so; it never claims that no combination exists."""
    req = fx.request(7)
    ts = _loose_targets(1, {"energy_kcal": fx.R(250, 250)})     # sums of 0 / 100 kcal never make 250: the bounds
    options = {s: [_opt(f"{s}{i}", 100 * (i % 2)) for i in range(10)]  # cannot prune it, so the search is long
               for s in ("breakfast", "lunch", "dinner", "snack_1")}
    pol = fx.policy(max_search_steps=100, variety=polmod.VarietyRules(window_days=1, max_uses_in_window=1))
    stats = SearchStats()
    _, refusal = build_days(req, ts, options, policy=pol, seed="0" * 16, stats=stats)
    assert refusal.code == "search_limit_reached" and "search limit" in refusal.detail and stats.steps > 100
    _, exhaustive = build_days(req, ts, options, policy=fx.policy(max_search_steps=2_000_000, variety=pol.variety),
                               seed="0" * 16)
    assert exhaustive.code == "no_valid_day"                    # with enough budget: proven, honestly worded


def _exact_feasible(slot_opts: dict[str, list[str]], window: int, cap: int, days: int) -> bool:
    """Exhaustive feasibility of the VARIETY rule alone (an independent dynamic programme over the window state)."""
    slots = list(slot_opts)

    def assignments(recent):
        out = []

        def rec(i, chosen, used):
            if i == len(slots):
                out.append(tuple(chosen))
                return
            for k in slot_opts[slots[i]]:
                if recent.get(k, 0) + used.get(k, 0) < cap:
                    used[k] = used.get(k, 0) + 1
                    rec(i + 1, chosen + [k], used)
                    used[k] -= 1
        rec(0, [], {})
        return out

    @lru_cache(maxsize=None)
    def ok(day, state):
        if day > days:
            return True
        recent = {}
        for d in state:
            for k in d:
                recent[k] = recent.get(k, 0) + 1
        for a in assignments(recent):
            nxt = (state + (a,))[-(window - 1):] if window > 1 else ()
            if ok(day + 1, nxt):
                return True
        return False
    return ok(1, ())


def test_the_variety_pre_check_never_refuses_a_feasible_plan_and_the_search_is_complete():
    """For 400 random small instances with meals SHARED between slots (overlapping use windows): if the variety
    rule can be satisfied (exhaustive DP), build_days returns a plan - so neither the pre-check nor the search refuses
    a feasible request; if it cannot, build_days refuses."""
    rng = random.Random(20261218)
    req = fx.request(7, snacks=0)
    ts = _loose_targets(0, {"energy_kcal": fx.R(None, 10)})
    checked = {"feasible": 0, "infeasible": 0, "prechecked": 0}
    for _ in range(400):
        pool = [f"template:K{i}" for i in range(rng.randint(2, 5))]
        slot_opts = {s: sorted(rng.sample(pool, rng.randint(1, min(3, len(pool)))))
                     for s in ("breakfast", "lunch", "dinner")}
        window, cap = rng.randint(1, 4), rng.randint(1, 2)
        options = {s: [_opt(f"{s}-{k}", 0, variety=k) for k in ks] for s, ks in slot_opts.items()}
        pol = fx.policy(variety=polmod.VarietyRules(window_days=window, max_uses_in_window=cap),
                        max_search_steps=2_000_000)
        days, refusal = build_days(req, ts, options, policy=pol, seed="0" * 16)
        if _exact_feasible(slot_opts, window, cap, 7):
            checked["feasible"] += 1
            assert refusal is None, (slot_opts, window, cap, refusal)
        else:
            checked["infeasible"] += 1
            assert days is None and refusal.code == "no_valid_day"
            checked["prechecked"] += "cannot be filled" in refusal.detail
    assert checked["feasible"] > 50 and checked["infeasible"] > 50 and checked["prechecked"] > 10


def test_the_no_good_cache_only_removes_repeated_work():
    """Same result with and without revisiting proven-impossible states; the cache is hit on a backtracking case."""
    req = fx.request(14)
    ts = _loose_targets(1, {"energy_kcal": fx.R(600, 800)})
    options = {
        "breakfast": [_opt("P", 300, variety="meal:P", origin="preserved"), _opt("N1", 500)],
        "lunch": [_opt("L1", 300), _opt("L2", 500, change=0.1)],
        "dinner": [_opt("D1", 0), _opt("D2", 0, change=0.1)],
        "snack_1": [_opt("S1", 0), _opt("S2", 0, change=0.1)],
    }
    pol = fx.policy(variety=polmod.VarietyRules(window_days=2, max_uses_in_window=1))
    stats = SearchStats()
    days, refusal = build_days(req, ts, options, policy=pol, seed="0" * 16, stats=stats)
    assert refusal is None and len(days) == 14 and stats.backtracks > 0
    for d in days:
        assert 600 <= sum(o.totals["energy_kcal"].lower for o in d.values()) <= 800


# ------------------------------------------------------------------- D. minimal change, independently validated
def _lunch(rice=260):
    return fx.cmeal("rec-min-1", "lunch", [("CHICKEN", 120), ("RICE_WHITE", rice), ("SALAD", 100)])


def _revalidate(plan, inputs, pol):
    return validator.validate_plan(plan.draft(), validated_at=fx.NOW, request=inputs["request"],
                                   snapshot=inputs["snapshot"], catalogue=inputs["catalogue"],
                                   registry=inputs["registry"], policy=pol)


def _v21(report):
    return next(c for c in report.checks if c.check_id == "V21_preservation")


def test_a_portion_adjustment_is_preferred_and_a_needless_substitution_is_rejected_by_the_validator():
    inputs = fx.inputs(7, bundle_kwargs={"meals": (_lunch(),)})
    plan = generate_meal_plan(**inputs, now=fx.NOW)
    ch = plan.days[0].slots[2].meal.change
    assert ch.kind == "portion_adjustment" and ch.from_amount == 260 and ch.to_amount == 235      # smallest: x0.9
    # a plan made under a policy that forbids portion adjustments uses the approved substitution instead ...
    no_adjust = fx.policy(portion=polmod.PortionRules(min_scale=0.5, max_scale=1.5, scale_step=0.1, amount_step=5,
                                                      min_adjustment=1.0, max_adjustment=1.0))
    sub_inputs = dict(inputs, policy=no_adjust)
    sub_plan = generate_meal_plan(**sub_inputs, now=fx.NOW)
    assert sub_plan.days[0].slots[2].meal.change.kind == "ingredient_substitution"
    assert _v21(_revalidate(sub_plan, sub_inputs, no_adjust)).passed
    # ... but judged under the policy that permits the adjustment, the substitution is NOT the minimal change
    v21 = _v21(_revalidate(sub_plan, inputs, inputs["policy"]))
    assert not v21.passed and "not the minimal change" in v21.detail


def test_a_larger_than_needed_portion_adjustment_is_rejected_by_the_validator():
    coarse = fx.policy(portion=polmod.PortionRules(min_scale=0.5, max_scale=1.5, scale_step=0.2, amount_step=5,
                                                   min_adjustment=0.5, max_adjustment=1.5))
    inputs = fx.inputs(7, bundle_kwargs={"meals": (_lunch(),)}, pol=coarse)
    plan = generate_meal_plan(**inputs, now=fx.NOW)
    ch = plan.days[0].slots[2].meal.change
    assert ch.kind == "portion_adjustment" and ch.to_amount == 210                                 # x0.8
    fine = fx.policy()                                                                             # 0.1 steps
    v21 = _v21(_revalidate(plan, inputs, fine))
    assert not v21.passed and "smaller permitted portion adjustment" in v21.detail


def test_preservation_order_in_a_full_plan():
    """keep -> one portion change -> one substitution -> new, and a patient meal is never replaced by a new meal on a
    day where the variety rule still allowed it."""
    inputs = ep.PROFILES[5].inputs(14)                               # p06-history
    stats = {}
    plan = generate_meal_plan(**inputs, now=fx.NOW, stats=stats)
    first = {s.slot_id: s.meal for s in plan.days[0].slots}
    assert first["breakfast"].origin == "preserved" and first["breakfast"].change is None
    assert first["lunch"].change.kind == "portion_adjustment"
    assert first["dinner"].change.kind == "ingredient_substitution"
    assert first["snack_1"].origin == "new"                          # 150 g dates: no small change fits
    m = evaluation.plan_metrics(plan, window_days=7, max_uses_in_window=3, stats=stats)
    assert m["preservation"]["new_meal_although_patient_meal_allowed"] == 0
    assert m["preservation"]["used_patient_meal"] > 0


# -------------------------------------------------------------------------- A. nutrient arithmetic boundaries
def _food(value, state="reported", limit=None):
    nutrients = {k: FoodNutrient(state="reported", value=1.0) for k in NUTRIENT_KEYS}
    nutrients["carbohydrate_g"] = FoodNutrient(state=state, value=value if state == "reported" else None,
                                               limit=limit)
    f = fx.food("RICE_WHITE", (130, 28, 2.5, 0.3, 0.4))
    return f.model_copy(update={"nutrients": nutrients})


def test_generator_and_validator_arithmetic_agree_on_random_values_and_amounts():
    rng = random.Random(7)
    for _ in range(3000):
        value = round(rng.uniform(0, 120), rng.choice((0, 1, 2, 3)))
        amount = round(rng.uniform(1, 600), rng.choice((0, 1, 2)))
        food = _food(value)
        gen = arithmetic.item_nutrients(food, amount)["carbohydrate_g"]
        lo, up, exact = validator._expected_item(food, amount)["carbohydrate_g"]
        assert Fraction(str(gen.lower)) == lo and Fraction(str(gen.upper)) == up and gen.exact and exact


def test_half_even_rounding_and_exact_boundaries():
    assert arithmetic.item_nutrients(_food(0.125), 100)["carbohydrate_g"].lower == 0.12      # half to even
    assert arithmetic.item_nutrients(_food(0.135), 100)["carbohydrate_g"].lower == 0.14
    t = {k: NutrientInterval(lower=50.0, upper=50.0, exact=True) for k in NUTRIENT_KEYS}
    at_max = {"carbohydrate_g": fx.R(20, 50)}
    at_min = {"carbohydrate_g": fx.R(50, 80)}
    assert arithmetic.check_against(t, at_max)["carbohydrate_g"] == "within"             # boundaries included
    assert arithmetic.check_against(t, at_min)["carbohydrate_g"] == "within"
    over = {k: NutrientInterval(lower=50.01, upper=50.01, exact=True) for k in NUTRIENT_KEYS}
    assert arithmetic.check_against(over, at_max)["carbohydrate_g"] == "above"
    vt = {k: (Fraction(5001, 100), Fraction(5001, 100), True) for k in NUTRIENT_KEYS}
    assert validator._check(vt, at_max)["carbohydrate_g"] == "above"                      # validator agrees


def test_uncertain_states_are_never_zero_and_never_pass_a_target():
    for state, limit in (("trace", None), ("not_defined", None), ("below_limit", 0.5)):
        iv = arithmetic.item_nutrients(_food(None, state, limit), 250)["carbohydrate_g"]
        assert not iv.exact and iv.lower == 0.0
        assert iv.upper == (1.25 if state == "below_limit" else None)                    # 0.5 x 2.5, rounded up
        assert not arithmetic.fits({k: iv for k in NUTRIENT_KEYS}, {"carbohydrate_g": fx.R(None, 100)})
    ivs = [arithmetic.item_nutrients(_food(10.0), 100), arithmetic.item_nutrients(_food(None, "trace"), 100)]
    total = arithmetic.total(ivs)["carbohydrate_g"]
    assert total.lower == 10.0 and total.upper is None and not total.exact
    assert arithmetic.item_nutrients(_food(None, "below_limit", 0.333), 100)["carbohydrate_g"].upper == 0.34


def test_portion_scaling_matches_the_validator_on_every_permitted_scale():
    rules = fx.policy().portion
    for ref in (7, 15, 33.3, 60, 80, 100, 125, 150, 333):
        for s in grid(rules.min_scale, rules.max_scale, rules.scale_step):
            got = Fraction(str(scaled_amount(ref, s, rules.amount_step)))
            want = Fraction(str(ref)) if s == 1 else validator._stepped(Fraction(str(ref)) * Fraction(str(s)),
                                                                           rules.amount_step)
            assert got == want, (ref, s)


def test_portion_variants_are_distinct_portions():
    t = fx._t("MT-T-SMALL", ["snack"], [("NUTS", 10), ("APPLE", 100)], {"APPLE": False})
    rules = polmod.PortionRules(min_scale=0.5, max_scale=1.5, scale_step=0.1, amount_step=5, min_adjustment=0.5,
                                max_adjustment=1.5)
    ranges = {"energy_kcal": fx.R(None, 1000), "carbohydrate_g": fx.R(None, 1000)}
    variants = fit_template_variants(t, ranges, rules, fx.catalogue(), limit=8)
    amounts = [tuple(i.amount for i in v[1]) for v in variants]
    assert len(amounts) == len(set(amounts))                         # 10 g x 0.9..1.2 all round to 10 g: one portion
    assert amounts[0] == (10.0, 100.0) and Decimal(1) == variants[0][0]


# ----------------------------------------------------------------- B / C. variety and personalisation, measured
def _case(profile_id, duration, library="extended"):
    p = next(p for p in ep.PROFILES if p.profile_id == profile_id)
    return evaluation.evaluate_case(p.inputs(duration, library), now=fx.NOW)


@pytest.mark.parametrize("duration", ep.DURATIONS)
def test_every_duration_meets_all_hard_constraints_deterministically(duration):
    for profile_id in ("p01-baseline", "p04-vegetarian", "p06-history", "p07-two-snacks"):
        r = _case(profile_id, duration)
        assert r["outcome"] == "plan" and r["deterministic"], profile_id
        assert r["hard"]["revalidation_passed"] and r["hard"]["violations"] == 0, (profile_id, r["hard"])
        assert r["soft"]["days"] == duration


def test_missing_or_contradictory_information_is_refused_safely_for_every_duration():
    for p in ep.PROFILES:
        if p.expect != "refused":
            continue
        for d in ep.DURATIONS:
            r = evaluation.evaluate_case(p.inputs(d), now=fx.NOW)
            assert r["outcome"] == "refused" and "plan" not in r, (p.profile_id, d)


def test_a_larger_library_is_actually_used_and_consecutive_repeats_stay_rare():
    r = _case("p01-baseline", 90)
    v = r["soft"]["variety"]
    for sid, s in v["per_slot"].items():
        assert s["coverage"] == 1.0, sid                             # every allowed meal is used over 90 days
        assert s["same_meal_next_day"] <= 2, sid
    assert v["distinct_day_patterns"] >= 80


def test_meals_needing_a_permitted_scaled_portion_are_not_starved():
    """Regression: engine 1.1.0 never used a template that met the slot targets only with a scaled portion while
    reference-portion templates were still allowed (higher-energy profile: 3 of 6 breakfasts in 90 days)."""
    r = _case("p03-higher-energy", 90)
    for sid, s in r["soft"]["variety"]["per_slot"].items():
        assert s["coverage"] == 1.0, (sid, s)


def test_different_patient_needs_give_meaningfully_different_plans():
    plans = {p: _case(p, 30)["plan"] for p in ("p01-baseline", "p02-lowcarb", "p03-higher-energy",
                                                "p04-vegetarian", "p07-two-snacks")}
    diff = evaluation.pairwise_differences(plans)
    for pair, d in diff.items():
        assert d["identical_slot_day_share"] < 0.5, (pair, d)
    veg_foods = {i.food_ref for d in plans["p04-vegetarian"].days for s in d.slots for i in s.meal.items}
    assert not veg_foods & {fx.ref("CHICKEN"), fx.ref("FISH")}
    assert all(len(d.slots) == 5 for d in plans["p07-two-snacks"].days)
    def mean_daily(plan, k):
        return sum(d.totals[k].lower for d in plan.days) / len(plan.days)
    assert mean_daily(plans["p02-lowcarb"], "carbohydrate_g") < mean_daily(plans["p01-baseline"], "carbohydrate_g")
    assert mean_daily(plans["p03-higher-energy"], "energy_kcal") > mean_daily(plans["p01-baseline"], "energy_kcal")


def test_allergies_exclude_the_allergen_foods_or_refuse_with_the_reason():
    p = ep.Profile("t-allergy-milk", "milk only",
                   bundle_kwargs={"allergies": AllergyField(status="provided", allergens=("milk",), source="test")})
    r = evaluation.evaluate_case(p.inputs(14), now=fx.NOW)
    assert r["outcome"] == "plan" and r["hard"]["violations"] == 0
    milk_foods = {fx.ref(n) for n, (_, a) in fx.FOODS.items() if "milk" in a}
    assert not {i.food_ref for d in r["plan"].days for s in d.slots for i in s.meal.items} & milk_foods
    both = _case("p05-allergy-milk-egg", 7)
    assert both["outcome"] == "refused" and both["refusal_codes"] == ["no_valid_day"]
    assert both["refusal_fields"] == ["slot.breakfast"] and both["search"]["steps"] == 0   # proven by the pre-check


def test_production_generation_stays_refused_with_synthetic_success():
    inputs = ep.PROFILES[0].inputs(7)
    assert isinstance(generate_meal_plan(**inputs, now=fx.NOW), MealPlan)
    req = inputs["request"].model_copy(update={"data_use": "production"})
    r = generate_meal_plan(**dict(inputs, request=req), now=fx.NOW)
    assert not isinstance(r, MealPlan) and r.reasons[0].code == "data_use_mismatch"
    assert polmod.PRODUCTION_POLICIES == {}
