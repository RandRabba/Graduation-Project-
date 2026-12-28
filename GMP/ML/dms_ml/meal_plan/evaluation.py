"""Engineering evaluation of the GMP meal-plan engine (Phase 8). MEASUREMENT ONLY.

Nothing here is a clinical rule, threshold or weight, and nothing here changes a plan. The numbers describe what the
engine produced for the inputs given; they are not combined into a score. Hard-constraint correctness and soft
quality measurements are reported separately:

hard (must hold for every plan; any failure is a defect)
  * the independent validator (validator.py) re-run on the stored plan passes every check V01-V22;
  * every stated meal / day target check is within (or not targeted);
  * a refusal is never a plan.

soft (descriptive; there is no approved target value for any of them)
  * origins: preserved / modified (portion adjustment, substitution) / new meals;
  * preservation: slot-days that had a preservable meal of the patient, how many used one, and how many used a new
    meal although a preservable meal was still allowed by the variety rule on that day ("not chosen" - the daily
    targets or the combination required a different meal);
  * variety: distinct meals used and per-slot coverage of the meals that were allowed for the slot, the largest share
    of a slot's days taken by one meal, the same meal in the same slot on consecutive days, distinct day patterns,
    normalised usage entropy per slot;
  * ingredients: distinct foods, foods per day, the largest share of days that contain one food;
  * search: steps, backtracks, no-good cache hits, wall time; determinism (identical content on a re-run).
"""
from __future__ import annotations

import inspect
import math
import time
from collections import Counter
from datetime import datetime
from itertools import combinations

from .contracts import GenerationRefusal, MealPlan
from .generator import generate_meal_plan
from .validator import verify_meal_plan


def meal_key(meal) -> str:
    """The variety identity of a planned meal (same identity as the variety rule)."""
    if meal.origin == "new":
        return f"template:{meal.template.template_id}"
    return f"meal:{meal.source_meal.meal_record_id}"


def _entropy(counts: Counter, available: int) -> float | None:
    total = sum(counts.values())
    if total == 0 or available <= 1:
        return None
    h = -sum((n / total) * math.log(n / total) for n in counts.values() if n)
    return round(h / math.log(available), 4)


def plan_metrics(plan: MealPlan, *, window_days: int, max_uses_in_window: int, stats: dict | None = None) -> dict:
    days = plan.days
    n_days = len(days)
    slot_ids = [s.slot_id for s in days[0].slots]
    keys_by_day = [[meal_key(s.meal) for s in d.slots] for d in days]

    origins = Counter(s.meal.origin for d in days for s in d.slots)
    kinds = Counter(s.meal.change.kind for d in days for s in d.slots if s.meal.change)

    # preservation opportunities ---------------------------------------------------------------------------------
    options = (stats or {}).get("options", {})
    with_preservable = used_preservable = not_chosen = 0
    for di, d in enumerate(days):
        window = Counter(k for kd in keys_by_day[max(0, di - window_days + 1):di] for k in kd)
        today = Counter(keys_by_day[di])
        for s in d.slots:
            preservable = options.get(s.slot_id, {}).get("preservable", [])
            if not preservable:
                continue
            with_preservable += 1
            if s.meal.origin != "new":
                used_preservable += 1
            elif any(window[k] + today[k] < max_uses_in_window for k in preservable):
                not_chosen += 1

    # variety ------------------------------------------------------------------------------------------------------
    per_slot = {}
    for i, sid in enumerate(slot_ids):
        counts = Counter(kd[i] for kd in keys_by_day)
        available = options.get(sid, {}).get("distinct_meals")
        consecutive = sum(1 for a, b in zip(keys_by_day, keys_by_day[1:]) if a[i] == b[i])
        per_slot[sid] = {
            "distinct_used": len(counts),
            "distinct_allowed": available,
            "coverage": round(len(counts) / available, 4) if available else None,
            "largest_share_of_days": round(max(counts.values()) / n_days, 4),
            "same_meal_next_day": consecutive,
            "usage_entropy_normalised": _entropy(counts, available or len(counts)),
        }
    all_counts = Counter(k for kd in keys_by_day for k in kd)
    foods_by_day = [{it.food_ref for s in d.slots for it in s.meal.items} for d in days]
    food_days = Counter(f for fd in foods_by_day for f in fd)

    return {
        "days": n_days,
        "slot_days": n_days * len(slot_ids),
        "origins": dict(sorted(origins.items())),
        "modifications_by_kind": dict(sorted(kinds.items())),
        "full_replacements_of_a_preservable_slot": not_chosen,
        "preservation": {"slot_days_with_preservable_meal": with_preservable,
                         "used_patient_meal": used_preservable,
                         "new_meal_although_patient_meal_allowed": not_chosen},
        "variety": {
            "distinct_meals_used": len(all_counts),
            "largest_uses_of_one_meal": max(all_counts.values()),
            "distinct_day_patterns": len({tuple(kd) for kd in keys_by_day}),
            "per_slot": per_slot,
        },
        "ingredients": {
            "distinct_foods": len(food_days),
            "mean_foods_per_day": round(sum(len(fd) for fd in foods_by_day) / n_days, 3),
            "largest_share_of_days_with_one_food": round(max(food_days.values()) / n_days, 4),
            "most_frequent_food": sorted(food_days.items(), key=lambda kv: (-kv[1], kv[0]))[0][0],
        },
    }


def hard_checks(plan: MealPlan, *, inputs: dict, now: datetime) -> dict:
    report = verify_meal_plan(plan, validated_at=now, **{k: inputs[k] for k in
                                                         ("request", "snapshot", "catalogue", "registry", "policy")})
    stated = [f"day {d.day_index} {s.slot_id} {k}" for d in plan.days for s in d.slots
              for k, v in s.meal.target_check.items() if v not in ("within", "not_targeted")]
    stated += [f"day {d.day_index} {k}" for d in plan.days for k, v in d.target_check.items()
               if v not in ("within", "not_targeted")]
    return {"revalidation_passed": report.passed,
            "failed_checks": [c.check_id for c in report.checks if not c.passed],
            "stated_target_checks_outside": stated[:10],
            "violations": sum(c.failures for c in report.checks) + len(stated)}


def evaluate_case(inputs: dict, *, now: datetime, generate=generate_meal_plan) -> dict:
    """Generate twice (determinism), time the first run, and measure. ``inputs`` = request, snapshot, catalogue,
    registry, policy (as for generate_meal_plan). ``generate`` lets an evaluation compare engine versions."""
    stats: dict = {}
    t0 = time.perf_counter()
    result = _call(generate, inputs, now, stats)
    elapsed = time.perf_counter() - t0
    again = _call(generate, inputs, now, {})
    deterministic = result.model_dump_json() == again.model_dump_json()
    search = stats.get("search")
    out = {"elapsed_s": round(elapsed, 4), "deterministic": deterministic,
           "search": None if search is None else {"steps": search.steps, "backtracks": search.backtracks,
                                                  "nogood_hits": search.nogood_hits,
                                                  "deepest_day": search.deepest_day}}
    if isinstance(result, GenerationRefusal):
        out.update(outcome="refused", stage=result.stage, refusal_codes=[r.code for r in result.reasons],
                   refusal_fields=[r.field for r in result.reasons])
        return out
    pol = inputs["policy"]
    out.update(outcome="plan", plan=result,
               hard=hard_checks(result, inputs=inputs, now=now),
               soft=plan_metrics(result, window_days=pol.variety.window_days,
                                 max_uses_in_window=pol.variety.max_uses_in_window, stats=stats))
    return out


def _call(generate, inputs, now, stats):
    if "stats" in inspect.signature(generate).parameters:
        return generate(**inputs, now=now, stats=stats)
    return generate(**inputs, now=now)                 # an older engine (before 1.2.0) has no stats parameter


def plan_difference(a: MealPlan, b: MealPlan) -> dict:
    """How different two plans are (personalisation check): Jaccard distance of meals and of foods used, and the
    share of slot-days with the same meal."""
    def jd(x, y):
        return round(1 - len(x & y) / len(x | y), 4) if x | y else 0.0
    ma = {meal_key(s.meal) for d in a.days for s in d.slots}
    mb = {meal_key(s.meal) for d in b.days for s in d.slots}
    fa = {it.food_ref for d in a.days for s in d.slots for it in s.meal.items}
    fb = {it.food_ref for d in b.days for s in d.slots for it in s.meal.items}
    same = total = 0
    for da, db in zip(a.days, b.days):
        sb = {s.slot_id: s.meal for s in db.slots}
        for s in da.slots:
            if s.slot_id in sb:
                total += 1
                same += meal_key(s.meal) == meal_key(sb[s.slot_id]) and \
                    [(i.food_ref, i.amount) for i in s.meal.items] == \
                    [(i.food_ref, i.amount) for i in sb[s.slot_id].items]
    return {"meal_jaccard_distance": jd(ma, mb), "food_jaccard_distance": jd(fa, fb),
            "identical_slot_day_share": round(same / total, 4) if total else None}


def pairwise_differences(plans: dict[str, MealPlan]) -> dict[str, dict]:
    return {f"{x}|{y}": plan_difference(plans[x], plans[y]) for x, y in combinations(sorted(plans), 2)}
