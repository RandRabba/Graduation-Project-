"""INDEPENDENT meal-plan validator.

It never trusts the generator: every number is recomputed from the authoritative inputs (the pinned catalogue, the
patient snapshot, the template registry and the policy) with its OWN arithmetic (fractions.Fraction - the generator
uses decimal.Decimal in arithmetic.py, which is not imported here) and compared with what the plan states.
A plan is patient-visible only after validate_plan() returned a report with passed=True bound to its content hash
(contracts.MealPlan enforces the binding); verify_meal_plan() re-runs the whole validation for a stored plan.

Checks (all always run; each lists its failures)
  V01 duration            V02 dates / time zone       V03 slot configuration      V04 food references
  V05 food provenance     V06 units and basis         V07 item nutrients          V08 meal totals
  V09 daily totals        V10 per-meal targets        V11 daily targets           V12 nutrient completeness
  V13 allergies / restrictions   V14 templates        V15 policy and targets      V16 portions
  V17 catalogue           V18 completeness / ids      V19 text safety             V20 metadata / seed
  V21 preservation integrity     V22 variety          V23 patient replacement

V21 for plan content >= 1.1.0 also checks the MINIMAL-CHANGE order independently: a modified meal's original must
fail its slot targets; an ingredient substitution is allowed only if NO permitted one-item portion adjustment meets
the targets; a portion adjustment must be the smallest permitted relative change that meets them.

V23 (patient meal replacement, replacement.py): a meal with a replacement record is a template meal; a
"same_category" record needs a template of the slot's own category, a "cross_category_rule" record needs the APPROVED
rule it names (category_rules; V14 refuses any other template outside its categories). With ``previous_plan`` (the
plan being replaced) EXACTLY ONE meal differs, it carries a record pointing at that plan and summarising the meal it
replaced, and every other meal is identical.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from fractions import Fraction

from .catalogue import FoodCatalogue, is_production_catalogue
from .contracts import (FOOD_REF_RE, ING_RE, NUTRIENT_KEYS, REAL_FOOD_REF_RE, GenerationRequest, MealPlan, allergen_verdict,
                        MealPlanDraft, PatientDataSnapshot, ValidationCheck, ValidationReport, derive_seed, sha256_of)
from .policy import GenerationPolicy, is_production_policy
from .category_rules import evaluate as evaluate_category, template_categories
from .templates import TemplateRegistry, fits_slot, is_production_registry
from .text_screen import engine_text_problem, medication_problem

VALIDATOR_VERSION = "1.0.0"
HALF = Fraction(1, 2)


def F(x) -> Fraction:
    return Fraction(str(x))


def _half_even_int(x: Fraction) -> int:
    fl = x.numerator // x.denominator
    rem = x - fl
    if rem > HALF or (rem == HALF and fl % 2 == 1):
        fl += 1
    return fl


def _cent(x: Fraction) -> Fraction:
    return Fraction(_half_even_int(x * 100), 100)


def _cent_up(x: Fraction) -> Fraction:
    n = x * 100
    return Fraction(-((-n.numerator) // n.denominator), 100)


def _expected_item(food, amount) -> dict[str, tuple[Fraction, Fraction | None, bool]]:
    factor = F(amount) / F(food.basis_amount)
    out = {}
    for k in NUTRIENT_KEYS:
        n = food.nutrients[k]
        if n.state == "reported":
            v = _cent(F(n.value) * factor)
            out[k] = (v, v, True)
        elif n.state == "below_limit":
            out[k] = (Fraction(0), _cent_up(F(n.limit) * factor), False)
        else:
            out[k] = (Fraction(0), None, False)
    return out


def _sum(parts):
    out = {}
    for k in NUTRIENT_KEYS:
        lows = [p[k][0] for p in parts]
        ups = [p[k][1] for p in parts]
        out[k] = (sum(lows, Fraction(0)), None if any(u is None for u in ups) else sum(ups, Fraction(0)),
                  all(p[k][2] for p in parts))
    return out


def _same(stored, expected) -> bool:
    lo, up, ex = expected
    return F(stored.lower) == lo and stored.exact == ex and \
        ((stored.upper is None and up is None) or (stored.upper is not None and up is not None and F(stored.upper) == up))


def _check(totals, ranges) -> dict[str, str]:
    out = {}
    for k in NUTRIENT_KEYS:
        r = ranges.get(k)
        if r is None:
            out[k] = "not_targeted"
            continue
        lo, _, ex = totals[k]
        if not ex:
            out[k] = "not_exact"
        elif r.minimum is not None and lo < F(r.minimum):
            out[k] = "below"
        elif r.maximum is not None and lo > F(r.maximum):
            out[k] = "above"
        else:
            out[k] = "within"
    return out


def _grid(lo, hi, step, skip_one=False) -> list[Fraction]:
    lo, hi, st = F(lo), F(hi), F(step)
    vals, v = [], Fraction(1)
    while v >= lo:
        vals.append(v)
        v -= st
    v = 1 + st
    while v <= hi:
        vals.append(v)
        v += st
    return [x for x in vals if not (skip_one and x == 1)]


def _stepped(amount: Fraction, step) -> Fraction:
    return _half_even_int(amount / F(step)) * F(step)


def _fitting_adjustments(orig, ranges, catalogue, step, adjust_grid) -> list[Fraction]:
    """|r - 1| of every permitted one-item portion adjustment of the ORIGINAL meal that meets the slot targets."""
    base = [_expected_item(catalogue.food(f), a) for f, a, _ in orig]
    out = []
    for r in adjust_grid:
        for idx, (f, a, _) in enumerate(orig):
            amount = _stepped(a * r, step)
            if amount <= 0 or amount == a:
                continue
            parts = list(base)
            parts[idx] = _expected_item(catalogue.food(f), amount)
            if all(v in ("within", "not_targeted") for v in _check(_sum(parts), ranges).values()):
                out.append(abs(r - 1))
    return out


class _Checks:
    def __init__(self):
        self.items: dict[str, list[str]] = {}

    def fail(self, check_id: str, msg: str):
        self.items.setdefault(check_id, []).append(msg)

    def report(self, ids, plan_sha, validated_at) -> ValidationReport:
        checks = []
        for cid in ids:
            fails = self.items.get(cid, [])
            checks.append(ValidationCheck(check_id=cid, passed=not fails, failures=len(fails),
                                          detail="; ".join(fails[:5])[:400]))
        return ValidationReport(validator_version=VALIDATOR_VERSION, validated_at=validated_at,
                                plan_content_sha256=plan_sha, passed=all(c.passed for c in checks),
                                checks=tuple(checks))


CHECK_IDS = ("V01_duration", "V02_dates", "V03_slots", "V04_food_refs", "V05_food_provenance", "V06_units_basis",
             "V07_item_nutrients", "V08_meal_totals", "V09_day_totals", "V10_meal_targets", "V11_daily_targets",
             "V12_nutrient_completeness", "V13_allergy_restrictions", "V14_templates", "V15_policy_targets",
             "V16_portions", "V17_catalogue", "V18_completeness", "V19_text_safety", "V20_metadata",
             "V21_preservation", "V22_variety", "V23_replacement")


def validate_plan(plan: MealPlanDraft, *, request: GenerationRequest, snapshot: PatientDataSnapshot,
                  catalogue: FoodCatalogue, registry: TemplateRegistry, policy: GenerationPolicy,
                  validated_at: datetime, category_rules=None, previous_plan=None) -> ValidationReport:
    """``category_rules``: the approved cross-category rule set (needed only for cross-category replacements).
    ``previous_plan``: the plan a patient replacement was made from (V23 then checks that only one meal changed)."""
    c = _Checks()
    try:
        _run(plan, request, snapshot, catalogue, registry, policy, c, category_rules)
        _replacement(plan, previous_plan, c)
    except Exception as exc:          # a malformed plan must FAIL validation, never crash past it
        c.fail("V18_completeness", f"validation could not complete: {type(exc).__name__}")
    if isinstance(plan, MealPlan):
        plan = plan.draft()
    return c.report(CHECK_IDS, plan.content_sha256(), validated_at)


def verify_meal_plan(plan: MealPlan, *, request, snapshot, catalogue, registry, policy,
                     validated_at: datetime, category_rules=None, previous_plan=None) -> ValidationReport:
    """Re-run the full validation on a stored / received plan (e.g. before it is shown)."""
    return validate_plan(plan.draft(), request=request, snapshot=snapshot, catalogue=catalogue, registry=registry,
                         policy=policy, validated_at=validated_at, category_rules=category_rules,
                         previous_plan=previous_plan)


def _replacement(plan, previous, c: _Checks):
    """V23 - structural checks of patient replacements (the meal's own numbers are checked by V07-V16 and V22)."""
    for day in plan.days:
        for slot in day.slots:
            rec = slot.meal.replacement
            if rec is not None and (slot.meal.origin != "new" or slot.meal.template is None):
                c.fail("V23_replacement", f"day {day.day_index} {slot.slot_id}: a replaced meal is a template meal")
    if previous is None:
        return
    if (previous.patient_id, previous.data_use, previous.start_date, previous.duration_days, previous.time_zone) != \
            (plan.patient_id, plan.data_use, plan.start_date, plan.duration_days, plan.time_zone):
        c.fail("V23_replacement", "the plan does not continue the previous plan (patient, dates or time zone)")
        return
    changed = []
    for old_day, new_day in zip(previous.days, plan.days):
        old = {s.slot_id: s for s in old_day.slots}
        for s in new_day.slots:
            o = old.get(s.slot_id)
            if o is None or o.meal != s.meal or o.meal_type != s.meal_type or o.category != s.category:
                changed.append((new_day.day_index, s, o))
    if len(changed) != 1:
        c.fail("V23_replacement", f"{len(changed)} meals differ from the previous plan (exactly one may change)")
        return
    day_index, s, o = changed[0]
    rec = s.meal.replacement
    if rec is None or rec.previous_plan_id != previous.plan_id:
        c.fail("V23_replacement", f"day {day_index} {s.slot_id}: the changed meal has no replacement record for "
                                  f"the previous plan")
        return
    pm = rec.previous_meal
    if o is None or (pm.origin, pm.template, pm.source_meal) != (o.meal.origin, o.meal.template, o.meal.source_meal) \
            or [(i.food_ref, i.amount, i.unit) for i in pm.items] != \
            [(i.food_ref, i.amount, i.unit) for i in o.meal.items] or pm.totals != o.meal.totals:
        c.fail("V23_replacement", f"day {day_index} {s.slot_id}: the record does not describe the replaced meal")


def _run(plan, request, snapshot, catalogue, registry, policy, c: _Checks, category_rules=None):
    bundle = snapshot.bundle
    ts = bundle.nutrition_targets.target_set
    prod = plan.data_use == "production"

    # V01 ---------------------------------------------------------------------------------------------------------
    if plan.duration_days != request.duration_days or plan.duration_days not in (7, 14, 30, 90):
        c.fail("V01_duration", "duration differs from the request or is unsupported")
    if len(plan.days) != request.duration_days:
        c.fail("V01_duration", f"{len(plan.days)} days for a {request.duration_days}-day request")
    # V02 ---------------------------------------------------------------------------------------------------------
    if plan.start_date != request.start_date or plan.end_date != request.end_date:
        c.fail("V02_dates", "start / end date differ from the request")
    if plan.time_zone != request.time_zone:
        c.fail("V02_dates", "time zone differs from the request")
    for i, day in enumerate(plan.days):
        if day.day_index != i + 1 or day.date != request.start_date + timedelta(days=i):
            c.fail("V02_dates", f"day {i + 1} has index {day.day_index} / date {day.date}")
    # V03 ---------------------------------------------------------------------------------------------------------
    if plan.slot_configuration != request.slot_configuration:
        c.fail("V03_slots", "slot configuration differs from the request")
    expected_slots = [(s.slot_id, s.meal_type, s.category) for s in request.slot_configuration.slots]
    for day in plan.days:
        got = [(s.slot_id, s.meal_type, s.category) for s in day.slots]     # categories kept on every day
        if got != expected_slots:
            c.fail("V03_slots", f"day {day.day_index}: slots {got} != configuration")

    # V04 / V05 / V06 / V12 / V13 - foods ------------------------------------------------------------------------
    used = {it.food_ref for d in plan.days for s in d.slots for it in s.meal.items}
    if set(plan.foods) != used:
        c.fail("V04_food_refs", "the foods table differs from the foods actually used")
    targeted = ts.targeted_nutrients if ts else NUTRIENT_KEYS
    allergies = bundle.allergies
    if allergies.status != "provided":
        c.fail("V13_allergy_restrictions", "allergy information is not confirmed")
    for ref in sorted(used | set(plan.foods)):
        if ING_RE.search(ref) or not FOOD_REF_RE.fullmatch(ref):
            c.fail("V04_food_refs", f"invalid food reference {ref}")
            continue
        if prod and not REAL_FOOD_REF_RE.fullmatch(ref):
            c.fail("V04_food_refs", f"non-production food reference {ref}")
        cat_food = catalogue.foods.get(ref)
        if cat_food is None:
            c.fail("V04_food_refs", f"{ref} is not in the catalogue")
            continue
        if ref not in plan.foods or plan.foods[ref] != cat_food:
            c.fail("V05_food_provenance", f"{ref}: values / provenance differ from the pinned catalogue")
        if not cat_food.usable:
            c.fail("V05_food_provenance", f"{ref} is not usable ({', '.join(cat_food.unusable_reasons)[:80]})")
        if cat_food.basis_status != "confirmed" and not policy.allow_ambiguous_basis:
            c.fail("V06_units_basis", f"{ref} has an ambiguous basis and the policy does not allow it")
        for k in targeted:
            if cat_food.nutrients[k].state != "reported":
                c.fail("V12_nutrient_completeness", f"{ref}: targeted nutrient {k} is {cat_food.nutrients[k].state}")
        verdict = allergen_verdict(cat_food, allergies.allergens)
        if verdict == "allergen_data_unreviewed":
            c.fail("V13_allergy_restrictions", f"{ref}: allergen data unreviewed for an allergic patient")
        elif verdict == "allergen_unknown_for_patient":
            c.fail("V13_allergy_restrictions", f"{ref}: a patient allergen is unknown for this food (never allergen-free)")
        elif verdict == "contains_patient_allergen":
            c.fail("V13_allergy_restrictions", f"{ref} contains a patient allergen")
        for r in bundle.dietary_restrictions.items:
            if cat_food.dietary_attributes[r] != "compatible":
                c.fail("V13_allergy_restrictions", f"{ref} is not confirmed compatible with {r}")

    # V07-V11, V16, V18, V21 - meals ------------------------------------------------------------------------------
    confirmed = {(m.meal_record_id, m.revision): m for m in bundle.confirmed_meals.items}
    rules = policy.portion
    scale_grid = _grid(rules.min_scale, rules.max_scale, rules.scale_step)
    adjust_grid = _grid(rules.min_adjustment, rules.max_adjustment, rules.scale_step, skip_one=True)
    subs = {s.rule_id: s for s in registry.usable_substitutions()}
    usable_templates = {t.template_id: t for t in registry.usable_templates()}
    variety_by_day: list[list[str]] = []
    minimal_cache: dict = {}
    for day in plan.days:
        meal_totals = []
        day_keys = []
        for slot in day.slots:
            meal = slot.meal
            where = f"day {day.day_index} {slot.slot_id}"
            if meal.meal_id != f"d{day.day_index}-{slot.slot_id}":
                c.fail("V18_completeness", f"{where}: meal id {meal.meal_id}")
            if [i.item_id for i in meal.items] != [f"i{n}" for n in range(1, len(meal.items) + 1)]:
                c.fail("V18_completeness", f"{where}: item ids are not i1..in")
            item_exp = []
            for it in meal.items:
                food = catalogue.foods.get(it.food_ref)
                if food is None:
                    c.fail("V07_item_nutrients", f"{where} {it.item_id}: unknown food")
                    item_exp.append({k: (Fraction(0), None, False) for k in NUTRIENT_KEYS})
                    continue
                if it.unit != food.basis_unit:
                    c.fail("V06_units_basis", f"{where} {it.item_id}: unit {it.unit} vs basis {food.basis_unit}")
                exp = _expected_item(food, it.amount)
                item_exp.append(exp)
                for k in NUTRIENT_KEYS:
                    if not _same(it.nutrients[k], exp[k]):
                        c.fail("V07_item_nutrients", f"{where} {it.item_id} {k}: stated value is not "
                                                     "per-basis value x amount")
                for k in targeted:
                    if not exp[k][2]:
                        c.fail("V12_nutrient_completeness", f"{where} {it.item_id}: {k} is not exact")
            mt = _sum(item_exp)
            meal_totals.append(mt)
            for k in NUTRIENT_KEYS:
                if not _same(meal.totals[k], mt[k]):
                    c.fail("V08_meal_totals", f"{where} {k}: meal total differs from the sum of its items")
            ranges = ts.per_slot.get(slot.slot_id, {}) if ts else {}
            chk = _check(mt, ranges)
            for k, v in chk.items():
                if v not in ("within", "not_targeted"):
                    c.fail("V10_meal_targets", f"{where} {k}: {v}")
                if meal.target_check[k] != v:
                    c.fail("V10_meal_targets", f"{where} {k}: stated check {meal.target_check[k]} != {v}")
            # origins ---------------------------------------------------------------------------------------------
            if meal.origin == "new":
                t = usable_templates.get(meal.template.template_id) if meal.template else None
                if t is None or t.version != meal.template.version:
                    c.fail("V14_templates", f"{where}: template not in the registry or not approved for this use")
                else:
                    if not fits_slot(t, slot):
                        rec = meal.replacement
                        d = evaluate_category(category_rules, slot.category, template_categories(t),
                                              data_use=plan.data_use)
                        if rec is None or rec.category_basis != "cross_category_rule" or d.result != "permitted" \
                                or (rec.category_rule_id, rec.category_rule_set) != (d.rule.rule_id, d.rule_set):
                            c.fail("V14_templates", f"{where}: template not for {slot.category or slot.meal_type}")
                    elif meal.replacement is not None and meal.replacement.category_basis != "same_category":
                        c.fail("V23_replacement", f"{where}: a same-category meal is recorded as cross-category")
                    comps = t.components
                    if [i.food_ref for i in meal.items] != [x.food_ref for x in comps]:
                        c.fail("V14_templates", f"{where}: items do not match the template components")
                    else:
                        ok_scale = False
                        for s in scale_grid:
                            if all(F(i.amount) == (F(x.reference_amount) if (not x.scalable or s == 1)
                                                   else _stepped(F(x.reference_amount) * s, rules.amount_step))
                                   for i, x in zip(meal.items, comps)):
                                ok_scale = True
                                break
                        if not ok_scale:
                            c.fail("V16_portions", f"{where}: amounts are not one permitted scale of the template")
                    day_keys.append(f"template:{meal.template.template_id}")
            else:
                src = confirmed.get((meal.source_meal.meal_record_id, meal.source_meal.revision))
                day_keys.append(f"meal:{meal.source_meal.meal_record_id}")
                if src is None:
                    c.fail("V21_preservation", f"{where}: source meal not in the patient's confirmed meals")
                    continue
                if src.meal_type != slot.meal_type:
                    c.fail("V21_preservation", f"{where}: source meal is a {src.meal_type}")
                if not policy.preservation.enabled or (not policy.preservation.accept_estimated_portions and
                                                       not src.is_measured):
                    c.fail("V21_preservation", f"{where}: the policy does not allow preserving this meal")
                orig = [(i.food_ref, F(i.amount), i.unit) for i in src.items]
                got = [(i.food_ref, F(i.amount), i.unit) for i in meal.items]
                if meal.origin == "preserved":
                    if got != orig:
                        c.fail("V21_preservation", f"{where}: a preserved meal differs from the original")
                else:
                    ch = meal.change
                    diffs = [n for n, (a, b) in enumerate(zip(orig, got)) if a != b]
                    if len(orig) != len(got) or len(diffs) != 1 or meal.items[diffs[0]].item_id != ch.item_id:
                        c.fail("V21_preservation", f"{where}: a modified meal must differ in exactly the one "
                                                   "recorded item")
                    else:
                        n = diffs[0]
                        if (ch.from_food_ref, F(ch.from_amount), ch.unit) != orig[n] or \
                                (ch.to_food_ref, F(ch.to_amount), ch.unit) != got[n]:
                            c.fail("V21_preservation", f"{where}: the recorded change does not match the items")
                        if ch.kind == "portion_adjustment":
                            if not any(_stepped(orig[n][1] * r, rules.amount_step) == got[n][1]
                                       for r in adjust_grid):
                                c.fail("V16_portions", f"{where}: adjustment outside the permitted range / step")
                        else:
                            rule = subs.get(ch.substitution_rule_id)
                            if rule is None or rule.from_food_ref != orig[n][0] or rule.to_food_ref != got[n][0] \
                                    or slot.meal_type not in rule.meal_types:
                                c.fail("V21_preservation", f"{where}: substitution rule missing / not approved")
                            elif _stepped(orig[n][1] * F(rule.amount_ratio), rules.amount_step) != got[n][1]:
                                c.fail("V16_portions", f"{where}: substituted amount does not follow the rule")
                        eff = {k: mt[k][0] - _sum([_expected_item(catalogue.food(f), a) for f, a, _ in orig])[k][0]
                               for k in NUTRIENT_KEYS} if all(catalogue.foods.get(f) for f, _, _ in orig) else {}
                        for k, v in ch.nutrient_effect.items():
                            if k in eff and F(v) != eff[k]:
                                c.fail("V21_preservation", f"{where}: recorded nutrient effect for {k} is wrong")
                        if plan.schema_version != "1.0.0" and all(catalogue.foods.get(f) for f, _, _ in orig):
                            # WHY the meal was changed: recomputed independently from the ORIGINAL meal
                            before = _check(_sum([_expected_item(catalogue.food(f), a) for f, a, _ in orig]), ranges)
                            failing = tuple(sorted(f"{k}:{v}" for k, v in before.items() if v in ("below", "above")))
                            if not failing:
                                c.fail("V21_preservation", f"{where}: the original meal already met its targets - "
                                                           "a modification is not allowed")
                            elif tuple(ch.fixes) != failing:
                                c.fail("V21_preservation", f"{where}: recorded reason {list(ch.fixes)} != "
                                                           f"{list(failing)}")
                            # MINIMAL change (independent): portion adjustment before substitution, smallest first
                            key = (src.meal_record_id, src.revision, slot.slot_id)
                            if key not in minimal_cache:
                                minimal_cache[key] = _fitting_adjustments(orig, ranges, catalogue, rules.amount_step,
                                                                          adjust_grid)
                            fitting = minimal_cache[key]
                            if ch.kind == "ingredient_substitution" and fitting:
                                c.fail("V21_preservation", f"{where}: a permitted one-item portion adjustment meets "
                                                           "the targets - a substitution is not the minimal change")
                            elif ch.kind == "portion_adjustment" and fitting:
                                used = [abs(r - 1) for r in adjust_grid
                                        if _stepped(orig[n][1] * r, rules.amount_step) == got[n][1]]
                                if used and min(fitting) < min(used):
                                    c.fail("V21_preservation", f"{where}: a smaller permitted portion adjustment "
                                                               "meets the targets")
        dt = _sum(meal_totals) if meal_totals else None
        if dt:
            for k in NUTRIENT_KEYS:
                if not _same(day.totals[k], dt[k]):
                    c.fail("V09_day_totals", f"day {day.day_index} {k}: day total differs from its meals")
            chk = _check(dt, ts.daily if ts else {})
            for k, v in chk.items():
                if v not in ("within", "not_targeted"):
                    c.fail("V11_daily_targets", f"day {day.day_index} {k}: {v}")
                if day.target_check[k] != v:
                    c.fail("V11_daily_targets", f"day {day.day_index} {k}: stated check != {v}")
        variety_by_day.append(day_keys)

    # V22 variety --------------------------------------------------------------------------------------------------
    w, cap = policy.variety.window_days, policy.variety.max_uses_in_window
    for end in range(len(variety_by_day)):
        counts = Counter(k for d in variety_by_day[max(0, end - w + 1):end + 1] for k in d)
        for k, n in counts.items():
            if n > cap:
                c.fail("V22_variety", f"{k} used {n} times in the {w} days ending on day {end + 1}")

    # V14 / V15 / V17 / V20 - registries, policy, targets, metadata -------------------------------------------------
    md = plan.metadata
    if registry.data_use != plan.data_use or (prod and not is_production_registry(registry)):
        c.fail("V14_templates", "template registry not approved for this data use")
    if (md.template_registry_id, md.template_registry_version, md.template_registry_sha256) != \
            (registry.registry_id, registry.version, registry.sha256):
        c.fail("V14_templates", "template registry identity / hash differs")
    if (md.policy_id, md.policy_version, md.policy_sha256) != (policy.policy_id, policy.version, policy.sha256):
        c.fail("V15_policy_targets", "policy identity / hash differs")
    if policy.data_use != plan.data_use or (prod and not is_production_policy(policy)):
        c.fail("V15_policy_targets", "policy not approved for this data use")
    if ts is None or plan.targets_used != ts:
        c.fail("V15_policy_targets", "targets used differ from the patient's current targets")
    elif (md.target_set_id, md.target_set_version, md.target_set_sha256) != \
            (ts.target_set_id, ts.version, sha256_of(ts)):
        c.fail("V15_policy_targets", "target set identity / hash differs")
    else:
        if prod and ts.provenance.approval_status not in ("approved", "pending_approval", "released"):
            c.fail("V15_policy_targets", "production targets are neither submitted nor calculated by a released protocol")
        if prod and ts.provenance.kind == "approved_method":
            from .targets import APPROVED_METHODS, RELEASED_TARGET_PROTOCOLS
            key = (ts.provenance.method_id, ts.provenance.method_version)
            if key not in APPROVED_METHODS and key not in RELEASED_TARGET_PROTOCOLS:
                c.fail("V15_policy_targets", "the target protocol is not released")
        if ts.effective_from > plan.start_date or (ts.effective_until and ts.effective_until < plan.end_date):
            c.fail("V15_policy_targets", "targets are not effective for the whole plan")
        if set(ts.per_slot) != set(request.slot_configuration.slot_ids):
            c.fail("V15_policy_targets", "per-slot targets do not match the slots")
    if (md.catalogue_id, md.catalogue_version, md.catalogue_sha256) != \
            (catalogue.catalogue_id, catalogue.version, catalogue.sha256):
        c.fail("V17_catalogue", "catalogue identity / hash differs from the pinned catalogue")
    if catalogue.data_use != plan.data_use or (prod and not is_production_catalogue(catalogue)):
        c.fail("V17_catalogue", "catalogue not approved for this data use")
    if plan.request_id != request.request_id or plan.patient_id != request.patient_id or \
            snapshot.patient_id != request.patient_id or snapshot.request_id != request.request_id:
        c.fail("V20_metadata", "request / patient identity differs")
    if plan.data_use != request.data_use:
        c.fail("V20_metadata", "data use differs from the request")
    if (md.snapshot_id, md.snapshot_sha256) != (snapshot.snapshot_id, snapshot.bundle_sha256):
        c.fail("V20_metadata", "snapshot reference differs")
    if md.seed != derive_seed(request.request_id, snapshot.bundle_sha256):
        c.fail("V20_metadata", "seed is not derived from the request and snapshot")

    # V19 text -----------------------------------------------------------------------------------------------------
    for ref, food in plan.foods.items():
        if medication_problem(food.name_en) or medication_problem(food.name_ar):
            c.fail("V19_text_safety", f"{ref}: name contains medication language")
    if tuple(plan.disclaimers) != tuple(policy.disclaimers):
        c.fail("V19_text_safety", "disclaimers differ from the approved policy")
    for text in (*plan.disclaimers, *(m.effect for m in plan.missing_information)):
        if engine_text_problem(text):
            c.fail("V19_text_safety", "plan text contains medication language or a claim")
    if re.search(r"ING\d{3}", plan.model_dump_json()):
        c.fail("V04_food_refs", "a synthetic ING identifier appears in the plan")
