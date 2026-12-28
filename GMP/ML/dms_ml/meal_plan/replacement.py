"""Patient meal replacement: assess, suggest and apply the replacement of ONE meal of an active plan.

    assess_replacement(...)      -> ReplacementOutcome   a meal the patient CHOSE (a template of the approved registry)
    replacement_alternatives(...) -> list[ReplacementOutcome]   meals GMP suggests; every one has passed every check
    ReplacementOutcome.plan      the complete new plan (only when suitable) - already independently validated

Rules (nothing here relaxes a rule of the generator; the patient chooses, GMP decides)
* The meal is judged by its INGREDIENTS and the catalogue values, never by its name or category alone.
* Patient data are the CURRENT ones (the caller passes a fresh snapshot): eligibility, allergies, dietary restrictions,
  conditions / medications rules (assessment.assess_patient), approved targets.
* Category: a template may fill a slot of one of its own approved categories (templates.fits_slot). Another category
  needs an APPROVED cross-category rule (category_rules.evaluate): prohibited -> refused; no rule / unresolved ->
  refused (fail safe). The patient cannot override it.
* Ingredients: EVERY component passes the hard food filter (restrictions.FoodFilter): unknown allergen data, any
  allergen of the patient, an unconfirmed dietary restriction, a targeted nutrient that is not reported -> refused.
* Portion: one PERMITTED scale of the template (policy P01-P04), closest to the reference amounts, such that the meal
  meets its slot targets AND the day - with the other meals unchanged - meets its daily targets. No other portion
  source exists. If no permitted portion fits, the reason is reported with the calculated values (smallest permitted
  portion when every portion is too large, largest when every portion is too small).
* Nutrition: energy, carbohydrate, protein, fat and fibre per ingredient, meal and day (arithmetic.py). A missing value
  stays missing (never 0). Fibre has no target unless one is approved (D6): it is shown, never a reason on its own.
* Provenance (D7): each value carries the source nutrient and its basis (measured / calculated / estimated /
  not stated) from the catalogue; estimated / not-stated values are marked, never presented as clinically approved.
* Variety (policy P07-P08) is re-checked for every window that contains the changed day.
* The rest of the plan is copied UNCHANGED. The whole new plan is validated by validator.py (V01-V23); a plan that no
  longer passes with the current data (e.g. a newly recorded allergy affects another meal) is never patched: the
  answer is "plan_needs_new_generation".
* ``binding_sha256`` binds a result to the patient, plan content, day, slot, meal, portion and every input version
  (patient data, targets, catalogue, templates, policy, category rules). The GMP Backend stores it with a 5-minute
  lifetime and requires the SAME binding when the patient confirms (confirmation always recomputes everything).
"""
from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import Field

from . import arithmetic
from .assessment import assess_patient, assessment_notes
from .catalogue import FoodCatalogue, is_production_catalogue
from .category_rules import CategoryRuleSet, evaluate as evaluate_category, template_categories
from .contracts import (NUTRIENT_KEYS, Contract, GenerationMetadata, GenerationRequest, MealPlan, MealPlanDraft,
                        MealReplacement, MissingInfo, NutrientInterval, NutrientKey, NutrientSource,
                        PatientDataSnapshot, PlanDay, PlannedItem, PlannedMeal, PlanSlot, ReplacedItem, ReplacedMeal,
                        TemplateRef, derive_seed, sha256_of)
from .glucose import adjustment_notes, glucose_context
from .policy import GenerationPolicy, is_production_policy
from .portions import grid, scaled_amount
from .restrictions import FoodFilter
from .templates import MealTemplate, TemplateRegistry, fits_slot, is_production_registry, template_problems
from .text_screen import engine_text_problem
from .validator import validate_plan

REPLACEMENT_VERSION = "1.0.0"
REASON_CODE = r"^[a-z][a-z0-9_]{2,60}$"


# ------------------------------------------------------------------------------------------------------ results
class ReplacementReason(Contract):
    code: str = Field(pattern=REASON_CODE)
    detail: str = Field(min_length=1, max_length=300)
    nutrient: NutrientKey | None = None
    value: float | None = None
    limit: float | None = None
    scope: Literal["meal", "day", "ingredient", "category", "patient", "plan", "portion", "variety"] | None = None
    food_ref: str | None = Field(None, max_length=40)
    allergens: tuple[str, ...] = ()


class ItemAssessment(Contract):
    item_id: str
    food_ref: str
    food_name: str
    amount: float
    unit: str
    portion_origin: Literal["template", "scaled"]
    nutrients: dict[NutrientKey, NutrientInterval]
    sources: dict[NutrientKey, NutrientSource] = Field(default_factory=dict,
                                                       description="per reported value: source nutrient and basis "
                                                                   "(absent = not classified)")
    quality_flags: tuple[str, ...] = ()


class TargetComparison(Contract):
    nutrient: NutrientKey
    value: NutrientInterval
    minimum: float | None = None
    maximum: float | None = None
    result: Literal["within", "below", "above", "not_targeted", "not_available"]


class ReplacementAssessment(Contract):
    version: Literal["1.0.0"] = REPLACEMENT_VERSION
    status: Literal["suitable", "unsuitable", "cannot_assess"]
    requested_kind: Literal["chosen_meal", "suggested_alternative"]
    patient_id: str
    plan_id: str
    plan_content_sha256: str
    day_index: int
    date: str
    slot_id: str
    meal_type: str
    slot_category: str | None = None
    template: TemplateRef | None = None
    template_name_en: str | None = None
    template_categories: tuple[str, ...] = ()
    category: Literal["same_category", "permitted", "prohibited", "rule_missing", "not_approved",
                      "not_assessed"] = "not_assessed"
    category_rule_id: str | None = None
    category_rule_set: str | None = None
    portion_scale: float | None = None
    portion_basis: Literal["fits_targets", "smallest_permitted", "largest_permitted", "reference", "none"] = "none"
    items: tuple[ItemAssessment, ...] = ()
    meal_totals: dict[NutrientKey, NutrientInterval] | None = None
    meal_check: tuple[TargetComparison, ...] = ()
    day_totals: dict[NutrientKey, NutrientInterval] | None = None
    day_check: tuple[TargetComparison, ...] = ()
    current_meal: ReplacedMeal | None = None
    reasons: tuple[ReplacementReason, ...] = ()
    notes: tuple[str, ...] = ()
    input_versions: dict[str, str] = Field(default_factory=dict)
    binding_sha256: str
    assessed_at: datetime


@dataclass(frozen=True)
class ReplacementOutcome:
    assessment: ReplacementAssessment
    plan: MealPlan | None = None              # the validated new plan (only when suitable)


@dataclass(frozen=True)
class ReplacementInputs:
    plan: MealPlan                            # the patient's ACTIVE plan
    request: GenerationRequest                # the replacement request (trigger patient_meal_replacement)
    snapshot: PatientDataSnapshot             # CURRENT patient data, made for this request
    catalogue: FoodCatalogue
    registry: TemplateRegistry
    policy: GenerationPolicy
    now: datetime
    category_rules: CategoryRuleSet | None = None
    new_plan_id: str | None = None


# ------------------------------------------------------------------------------------------------------ helpers
def relevant_patient_data_sha256(snapshot: PatientDataSnapshot) -> str:
    """Hash of the patient data a replacement depends on: the whole bundle except its delivery time and the glucose
    readings (monitoring data the replacement checks do not use; a critical reading reaches GMP as a safety event,
    which blocks replacement separately)."""
    data = snapshot.bundle.model_dump(mode="json", exclude={"generated_at", "glucose_readings"})
    return sha256_of(data)


def _input_versions(inp: ReplacementInputs) -> dict[str, str]:
    ts = inp.snapshot.bundle.nutrition_targets.target_set
    return {"patient_data": relevant_patient_data_sha256(inp.snapshot),
            "target_set": sha256_of(ts) if ts is not None else "none",
            "catalogue": inp.catalogue.sha256, "templates": inp.registry.sha256, "policy": inp.policy.sha256,
            "category_rules": inp.category_rules.sha256 if inp.category_rules is not None else "none",
            "engine": REPLACEMENT_VERSION, "data_use": inp.request.data_use}


def _binding(inp: ReplacementInputs, day: int, slot: str, template: MealTemplate | None, scale, items, status) -> str:
    return sha256_of({"patient": inp.plan.patient_id, "plan_id": inp.plan.plan_id,
                      "plan_content": inp.plan.validation.plan_content_sha256, "day": day, "slot": slot,
                      "template": None if template is None else [template.template_id, template.version],
                      "scale": None if scale is None else str(scale),
                      "items": [[i.food_ref, i.amount, i.unit] for i in items], "status": status,
                      "inputs": _input_versions(inp)})


def _summary(meal: PlannedMeal) -> ReplacedMeal:
    return ReplacedMeal(origin=meal.origin, template=meal.template, source_meal=meal.source_meal,
                        items=tuple(ReplacedItem(food_ref=i.food_ref, amount=i.amount, unit=i.unit)
                                    for i in meal.items), totals=meal.totals)


def _fmt(x) -> str:
    return f"{float(x):.10g}"


def _comparisons(totals, ranges, keys=NUTRIENT_KEYS) -> tuple[TargetComparison, ...]:
    out = []
    for k in keys:
        r = ranges.get(k)
        t = totals[k]
        if r is None:
            res = "not_targeted"
        elif not t.exact:
            res = "not_available"
        elif r.minimum is not None and t.lower < r.minimum:
            res = "below"
        elif r.maximum is not None and t.lower > r.maximum:
            res = "above"
        else:
            res = "within"
        out.append(TargetComparison(nutrient=k, value=t, minimum=None if r is None else r.minimum,
                                    maximum=None if r is None else r.maximum, result=res))
    return tuple(out)


def _food_reason(code: str, ref: str, food, patient_allergens) -> ReplacementReason:
    name = food.name_en if food is not None else ref
    if code == "contains_patient_allergen":
        groups = tuple(sorted(set(food.contains_allergens) & set(patient_allergens)))
        return ReplacementReason(code="contains_patient_allergen", scope="ingredient", food_ref=ref, allergens=groups,
                                 detail=f"{name} contains or may contain {', '.join(g.replace('_', ' ') for g in groups)}"
                                        f", which is on the patient's allergy list")
    if code == "allergen_unknown_for_patient":
        groups = tuple(sorted(a for a in patient_allergens if food is not None and food.allergen_status
                              and food.allergen_status.get(a) != "absent"))
        return ReplacementReason(code="allergen_information_unknown", scope="ingredient", food_ref=ref, allergens=groups,
                                 detail=f"it is not known whether {name} contains "
                                        f"{', '.join(g.replace('_', ' ') for g in groups)}, so it cannot be used for "
                                        f"this patient")
    if code == "allergen_data_unreviewed":
        return ReplacementReason(code="allergen_information_unknown", scope="ingredient", food_ref=ref,
                                 detail=f"allergen information for {name} is not available, so it cannot be "
                                        f"used for a patient with allergies")
    if code.startswith("restriction_not_confirmed_"):
        r = code.removeprefix("restriction_not_confirmed_")
        return ReplacementReason(code="restriction_not_confirmed", scope="ingredient", food_ref=ref,
                                 detail=f"{name} is not confirmed {r.replace('_', '-')}")
    if code.startswith("targeted_nutrient_not_reported_"):
        k = code.removeprefix("targeted_nutrient_not_reported_")
        return ReplacementReason(code="nutrient_value_missing", scope="ingredient", food_ref=ref, nutrient=k,
                                 detail=f"{name} has no published value for {k.replace('_', ' ')}, which has an "
                                        f"approved target")
    return ReplacementReason(code="ingredient_not_usable", scope="ingredient", food_ref=ref,
                             detail=f"{name} cannot be used ({code.replace('_', ' ')})")


def _variety_keys(meal: PlannedMeal) -> str:
    return f"template:{meal.template.template_id}" if meal.origin == "new" else f"meal:{meal.source_meal.meal_record_id}"


# ------------------------------------------------------------------------------------------------------ core
def _context(inp: ReplacementInputs, day_index: int, slot_id: str):
    """Common pre-checks. -> (day, slot, reasons_or_None, food_filter, ts)."""
    plan, req, snap = inp.plan, inp.request, inp.snapshot
    reasons = []
    if not (1 <= day_index <= len(plan.days)):
        return None, None, [ReplacementReason(code="day_not_in_plan", scope="plan",
                                              detail=f"day {day_index} is not part of this plan")], None, None
    day = plan.days[day_index - 1]
    slot = next((s for s in day.slots if s.slot_id == slot_id), None)
    if slot is None:
        return day, None, [ReplacementReason(code="slot_not_in_plan", scope="plan",
                                             detail=f"the plan has no {slot_id} slot")], None, None
    if snap.patient_id != plan.patient_id or req.patient_id != plan.patient_id or snap.request_id != req.request_id:
        reasons.append(ReplacementReason(code="patient_mismatch", scope="patient",
                                         detail="the request, plan and patient data belong to different requests"))
    if {req.data_use, inp.catalogue.data_use, inp.registry.data_use, inp.policy.data_use} != {plan.data_use}:
        reasons.append(ReplacementReason(code="data_use_mismatch", scope="plan",
                                         detail="synthetic test inputs and production inputs are never mixed"))
    if req.data_use == "production" and not (is_production_policy(inp.policy) and
                                             is_production_catalogue(inp.catalogue) and
                                             is_production_registry(inp.registry)):
        reasons.append(ReplacementReason(code="inputs_not_approved", scope="plan",
                                         detail="no approved policy, catalogue and template registry are pinned"))
    if (req.start_date, req.duration_days, req.time_zone) != (plan.start_date, plan.duration_days, plan.time_zone):
        reasons.append(ReplacementReason(code="request_differs_from_plan", scope="plan",
                                         detail="the replacement request does not describe this plan"))
    if reasons:
        return day, slot, reasons, None, None
    assessment = assess_patient(snap.bundle, req, inp.policy, inp.now)
    if not assessment.proceed:
        return day, slot, [ReplacementReason(code=f"patient_{r.code}"[:61], scope="patient", detail=r.detail[:300])
                           for r in assessment.refusal_reasons], None, None
    ts = snap.bundle.nutrition_targets.target_set
    if req.slot_configuration != plan.slot_configuration or set(ts.per_slot) != set(plan.slot_configuration.slot_ids):
        return day, slot, [ReplacementReason(code="plan_needs_new_generation", scope="plan",
                                             detail="the approved meal structure changed since this plan was made")], \
            None, None
    ff = FoodFilter(catalogue=inp.catalogue, bundle=snap.bundle, policy=inp.policy, targeted=ts.targeted_nutrients,
                    data_use=req.data_use)
    return day, slot, None, ff, ts


def _evaluate(inp: ReplacementInputs, day_index: int, slot_id: str, template_id: str, *, requested_kind: str,
              assessment_id: str | None, validate: bool = True) -> ReplacementOutcome:
    plan = inp.plan
    snap = inp.snapshot
    now = inp.now
    day, slot, pre, ff, ts = _context(inp, day_index, slot_id)
    base = dict(requested_kind=requested_kind, patient_id=plan.patient_id, plan_id=plan.plan_id,
                plan_content_sha256=plan.validation.plan_content_sha256, day_index=day_index,
                date=day.date.isoformat() if day else "", slot_id=slot_id,
                meal_type=slot.meal_type if slot else "", slot_category=slot.category if slot else None,
                current_meal=_summary(slot.meal) if slot else None, input_versions=_input_versions(inp),
                assessed_at=now)
    if pre:
        return ReplacementOutcome(ReplacementAssessment(status="cannot_assess", reasons=tuple(pre),
                                                        binding_sha256=_binding(inp, day_index, slot_id, None, None,
                                                                                (), "cannot_assess"), **base))
    reasons: list[ReplacementReason] = []
    notes: list[str] = []
    t = next((x for x in inp.registry.usable_templates() if x.template_id == template_id), None)
    if t is None:
        reasons.append(ReplacementReason(code="meal_not_in_catalogue", scope="plan",
                                         detail="this meal is not in the approved meal catalogue"))
        return ReplacementOutcome(ReplacementAssessment(
            status="unsuitable", reasons=tuple(reasons),
            binding_sha256=_binding(inp, day_index, slot_id, None, None, (), "unsuitable"), **base))
    base.update(template=TemplateRef(template_id=t.template_id, version=t.version), template_name_en=t.name_en,
                template_categories=template_categories(t))
    for p in template_problems(t, inp.catalogue):
        reasons.append(ReplacementReason(code="meal_inconsistent_with_catalogue", scope="plan",
                                         detail=f"the meal does not match the food catalogue ({p})"[:300]))
    cur = slot.meal
    if cur.origin == "new" and cur.template is not None and cur.template.template_id == t.template_id:
        reasons.append(ReplacementReason(code="already_in_this_slot", scope="plan",
                                         detail="this meal is already planned for this slot"))
    # category ------------------------------------------------------------------------------------------------
    cat_rule = cat_set = None
    if fits_slot(t, slot):
        category = "same_category"
    else:
        d = evaluate_category(inp.category_rules, slot.category, template_categories(t), data_use=plan.data_use)
        category, cat_rule, cat_set = d.result, (d.rule.rule_id if d.rule else None), d.rule_set
        if d.result == "prohibited":
            reasons.append(ReplacementReason(code="category_prohibited", scope="category",
                                             detail=f"an approved rule does not allow this meal in the "
                                                    f"{(slot.category or slot.meal_type).replace('_', ' ')} slot"))
        elif d.result in ("rule_missing", "not_approved"):
            reasons.append(ReplacementReason(code="category_rule_missing" if d.result == "rule_missing"
                                             else "category_rules_not_approved", scope="category",
                                             detail=f"no approved rule allows a meal of this category in the "
                                                    f"{(slot.category or slot.meal_type).replace('_', ' ')} slot"))
    base.update(category=category, category_rule_id=cat_rule, category_rule_set=cat_set)
    # ingredients ---------------------------------------------------------------------------------------------
    allergens = snap.bundle.allergies.allergens
    for c in t.components:
        r = ff.reason(c.food_ref)
        if r is not None:
            reasons.append(_food_reason(r, c.food_ref, inp.catalogue.foods.get(c.food_ref), allergens))
    # portion and nutrition -----------------------------------------------------------------------------------
    rules = inp.policy.portion
    ranges, daily = ts.per_slot[slot.slot_id], ts.daily
    others = []
    for s in day.slots:
        if s.slot_id == slot.slot_id:
            continue
        nuts = []
        for it in s.meal.items:
            food = inp.catalogue.foods.get(it.food_ref)
            if food is None:
                return ReplacementOutcome(ReplacementAssessment(
                    status="unsuitable", reasons=(ReplacementReason(
                        code="plan_needs_new_generation", scope="plan",
                        detail="a food of another meal of this day is no longer in the catalogue"),),
                    binding_sha256=_binding(inp, day_index, slot_id, t, None, (), "unsuitable"), **base))
            nuts.append(arithmetic.item_nutrients(food, it.amount))
        others.append(arithmetic.total(nuts))
    foods_ok = all(c.food_ref in inp.catalogue.foods for c in t.components)
    candidates = []
    if foods_ok:
        for s in grid(rules.min_scale, rules.max_scale, rules.scale_step):
            items, nuts, ok = [], [], True
            for n, comp in enumerate(t.components, start=1):
                amount = scaled_amount(comp.reference_amount, s, rules.amount_step) if comp.scalable \
                    else comp.reference_amount
                if amount <= 0:
                    ok = False
                    break
                items.append(PlannedItem(item_id=f"i{n}", food_ref=comp.food_ref, amount=amount, unit=comp.unit,
                                         portion_origin="scaled" if (comp.scalable and s != 1) else "template",
                                         nutrients=arithmetic.item_nutrients(inp.catalogue.food(comp.food_ref),
                                                                             amount)))
                nuts.append(items[-1].nutrients)
            if ok:
                mt = arithmetic.total(nuts)
                candidates.append((s, tuple(items), mt, arithmetic.total([mt, *others])))
    chosen, basis = None, "none"
    for s, items, mt, dt in candidates:              # grid order: closest to the reference first
        if arithmetic.fits(mt, ranges) and arithmetic.fits(dt, daily):
            chosen, basis = (s, items, mt, dt), "fits_targets"
            break
    if chosen is None and candidates:
        chosen, basis = _diagnose(candidates, ranges, daily, reasons)
    if not candidates and foods_ok:
        reasons.append(ReplacementReason(code="portion_outside_permitted_limits", scope="portion",
                                         detail="no permitted portion of this meal can be calculated"))
    items_out, mt, dt, scale = (), None, None, None
    if chosen is not None:
        scale, items, mt, dt = chosen
        items_out = tuple(_item_out(i, inp.catalogue) for i in items)
        base.update(portion_scale=float(scale), portion_basis=basis, items=items_out, meal_totals=mt,
                    meal_check=_comparisons(mt, ranges), day_totals=dt, day_check=_comparisons(dt, daily))
        notes += _notes(items_out, ranges, mt)
    # variety -------------------------------------------------------------------------------------------------
    if chosen is not None:
        key = f"template:{t.template_id}"
        w, cap = inp.policy.variety.window_days, inp.policy.variety.max_uses_in_window
        keys = [[_variety_keys(s.meal) for s in d.slots] for d in plan.days]
        idx = [s.slot_id for s in day.slots].index(slot.slot_id)
        keys[day_index - 1][idx] = key
        for end in range(day_index - 1, min(len(keys), day_index - 1 + w)):
            n = Counter(k for d in keys[max(0, end - w + 1):end + 1] for k in d)[key]
            if n > cap:
                reasons.append(ReplacementReason(code="variety_limit_reached", scope="variety",
                                                 detail=f"this meal would appear {n} times within {w} days; the "
                                                        f"approved limit is {cap}", value=n, limit=cap))
                break
    # whole-plan validation -------------------------------------------------------------------------------------
    new_plan = None
    if not reasons and validate:
        record = MealReplacement(requested_kind=requested_kind, replaced_at=now, previous_plan_id=plan.plan_id,
                                 previous_meal=_summary(cur),
                                 category_basis="same_category" if category == "same_category"
                                 else "cross_category_rule", category_rule_set=cat_set, category_rule_id=cat_rule,
                                 assessment_id=assessment_id)
        new_plan, failed = _build_plan(inp, day_index, slot, t, chosen, record)
        if new_plan is None:
            reasons.append(ReplacementReason(
                code="plan_needs_new_generation", scope="plan",
                detail=("with the current patient data and rules the plan no longer passes validation ("
                        + ", ".join(failed)[:200] + "); a new plan must be generated")[:300]))
    status = "suitable" if not reasons else "unsuitable"
    reasons = [r if not engine_text_problem(r.detail) else r.model_copy(update={"detail": r.code.replace("_", " ")})
               for r in reasons]
    a = ReplacementAssessment(status=status, reasons=tuple(reasons), notes=tuple(notes),
                              binding_sha256=_binding(inp, day_index, slot_id, t, scale,
                                                      [i for i in (chosen[1] if chosen else ())], status), **base)
    return ReplacementOutcome(a, new_plan if status == "suitable" else None)


def _diagnose(candidates, ranges, daily, reasons):
    """No permitted portion fits: report WHY with calculated values.
    1. If no permitted portion meets the MEAL's own targets: the meal-level reasons, at the smallest permitted portion
       when every portion is too large, at the largest when every portion is too small.
    2. Otherwise (some portions fit the meal, none fits the day with the other meals unchanged): the day-level reasons,
       among the portions that meet the meal's targets."""
    slot_ok = [c for c in candidates if arithmetic.fits(c[2], ranges)]
    if slot_ok:
        scope, rng, pos, pool = "day", daily, 3, slot_ok
        lo_label, hi_label = "the smallest portion that meets this meal's targets", \
            "the largest portion that meets this meal's targets"
    else:
        scope, rng, pos, pool = "meal", ranges, 2, candidates
        lo_label, hi_label = "the smallest permitted portion", "the largest permitted portion"
    by_scale = sorted(pool, key=lambda c: c[0])
    smallest, largest = by_scale[0], by_scale[-1]
    reference = next((c for c in pool if c[0] == 1), pool[0])
    found = []
    for k, r in rng.items():
        lo_t, hi_t = smallest[pos][k], largest[pos][k]
        if not (lo_t.exact and hi_t.exact):
            found.append(("missing", k, None, None))
        elif r.maximum is not None and lo_t.lower > r.maximum:
            found.append(("above", k, lo_t.lower, r.maximum))
        elif r.minimum is not None and hi_t.lower < r.minimum:
            found.append(("below", k, hi_t.lower, r.minimum))
    what = "this meal" if scope == "meal" else "the day (with the other meals unchanged)"
    approved = "Approved" if scope == "meal" else "Approved daily"
    for kind, k, value, limit in found:
        name = k.replace("_kcal", "").replace("_g", "").replace("_", " ")
        unit = "kcal" if k.endswith("kcal") else "g"
        if kind == "missing":
            reasons.append(ReplacementReason(code="nutrient_value_missing", scope=scope, nutrient=k,
                                             detail=f"{name} of {what} cannot be calculated (a value is missing) and "
                                                    f"it has an approved target"))
        elif kind == "above":
            reasons.append(ReplacementReason(code=f"{scope}_target_exceeded", scope=scope, nutrient=k, value=value,
                                             limit=limit, detail=f"{name.capitalize()} of {what} at {lo_label}: "
                                                                 f"{_fmt(value)} {unit}. {approved} maximum: "
                                                                 f"{_fmt(limit)} {unit}."))
        else:
            reasons.append(ReplacementReason(code=f"{scope}_target_not_reached", scope=scope, nutrient=k,
                                             value=value, limit=limit,
                                             detail=f"{name.capitalize()} of {what} at {hi_label}: {_fmt(value)} "
                                                    f"{unit}. {approved} minimum: {_fmt(limit)} {unit}."))
    kinds = {f[0] for f in found}
    if not found:
        reasons.append(ReplacementReason(code="no_permitted_portion_fits", scope="portion",
                                         detail="no permitted portion of this meal meets all approved targets of the "
                                                "meal and the day together"))
        return reference, "reference"
    if "above" in kinds and "below" not in kinds:
        return smallest, "smallest_permitted"
    if "below" in kinds and "above" not in kinds:
        return largest, "largest_permitted"
    return reference, "reference"


def _item_out(item: PlannedItem, catalogue: FoodCatalogue) -> ItemAssessment:
    food = catalogue.food(item.food_ref)
    return ItemAssessment(item_id=item.item_id, food_ref=item.food_ref, food_name=food.name_en, amount=item.amount,
                          unit=item.unit, portion_origin=item.portion_origin, nutrients=item.nutrients,
                          sources=dict(food.nutrient_sources or {}), quality_flags=food.quality_flags)


def _notes(items: tuple[ItemAssessment, ...], ranges, mt) -> list[str]:
    notes = []
    if "fiber_g" not in ranges:
        notes.append("fiber_not_targeted" if mt["fiber_g"].exact else "fiber_not_available_not_targeted")
    bases = {s.basis for i in items for s in i.sources.values()}
    if "estimated" in bases:
        notes.append("contains_estimated_values")
    if "not_stated" in bases:
        notes.append("contains_values_without_stated_derivation")
    if any(not i.sources for i in items):
        notes.append("some_values_not_classified")
    return notes


def _build_plan(inp: ReplacementInputs, day_index: int, slot, t: MealTemplate, chosen, record: MealReplacement):
    """The complete new plan: every other meal copied unchanged; validated as a whole. -> (MealPlan | None, failed)"""
    plan, req, snap, cat = inp.plan, inp.request, inp.snapshot, inp.catalogue
    ts = snap.bundle.nutrition_targets.target_set
    scale, items, mt, _ = chosen
    meal = PlannedMeal(meal_id=f"d{day_index}-{slot.slot_id}", origin="new",
                       template=TemplateRef(template_id=t.template_id, version=t.version), items=items, totals=mt,
                       target_check=arithmetic.check_against(mt, ts.per_slot[slot.slot_id]), replacement=record)
    days = list(plan.days)
    d = days[day_index - 1]
    new_slots = tuple(PlanSlot(slot_id=s.slot_id, meal_type=s.meal_type, meal=meal, category=s.category)
                      if s.slot_id == slot.slot_id else s for s in d.slots)
    dt = arithmetic.total([s.meal.totals for s in new_slots])
    days[day_index - 1] = PlanDay(day_index=d.day_index, date=d.date, slots=new_slots, totals=dt,
                                  target_check=arithmetic.check_against(dt, ts.daily))
    used = sorted({it.food_ref for x in days for s in x.slots for it in s.meal.items})
    if any(r not in cat.foods for r in used):
        return None, ("V04_food_refs",)
    assessment = assess_patient(snap.bundle, req, inp.policy, inp.now)
    notes = assessment_notes(assessment) + adjustment_notes(glucose_context(snap.bundle))
    if snap.bundle.confirmed_meals.status != "provided":
        notes.append(MissingInfo(field="confirmed_meals", status=snap.bundle.confirmed_meals.status,
                                 effect="no confirmed meal history: no meal could be preserved"))
    md = GenerationMetadata(
        engine_version=plan.metadata.engine_version, policy_id=inp.policy.policy_id,
        policy_version=inp.policy.version, policy_sha256=inp.policy.sha256, catalogue_id=cat.catalogue_id,
        catalogue_version=cat.version, catalogue_sha256=cat.sha256, template_registry_id=inp.registry.registry_id,
        template_registry_version=inp.registry.version, template_registry_sha256=inp.registry.sha256,
        target_set_id=ts.target_set_id, target_set_version=ts.version, target_set_sha256=sha256_of(ts),
        snapshot_id=snap.snapshot_id, snapshot_sha256=snap.bundle_sha256,
        seed=derive_seed(req.request_id, snap.bundle_sha256), generated_at=inp.now)
    try:
        draft = MealPlanDraft(
            schema_version=plan.schema_version, plan_id=inp.new_plan_id or f"mp-{req.request_id}",
            request_id=req.request_id, patient_id=plan.patient_id, data_use=plan.data_use, created_at=inp.now,
            duration_days=plan.duration_days, start_date=plan.start_date, end_date=plan.end_date,
            time_zone=plan.time_zone, slot_configuration=req.slot_configuration, targets_used=ts,
            foods={r: cat.food(r) for r in used}, days=tuple(days), metadata=md, exclusions_summary=(),
            missing_information=tuple(notes), disclaimers=inp.policy.disclaimers)
    except ValueError:
        return None, ("V18_completeness",)
    report = validate_plan(draft, request=req, snapshot=snap, catalogue=cat, registry=inp.registry,
                           policy=inp.policy, validated_at=inp.now, category_rules=inp.category_rules,
                           previous_plan=plan)
    if not report.passed:
        return None, tuple(c.check_id for c in report.failed)
    return MealPlan(**{k: getattr(draft, k) for k in MealPlanDraft.model_fields}, validation=report), ()


# ------------------------------------------------------------------------------------------------------ API
def assess_replacement(inp: ReplacementInputs, *, day_index: int, slot_id: str, template_id: str,
                       requested_kind: Literal["chosen_meal", "suggested_alternative"] = "chosen_meal",
                       assessment_id: str | None = None) -> ReplacementOutcome:
    """Assess ONE meal for ONE slot of the active plan. Suitable -> ``plan`` is the validated new plan."""
    return _evaluate(inp, day_index, slot_id, template_id, requested_kind=requested_kind,
                     assessment_id=assessment_id)


def replacement_candidates(inp: ReplacementInputs, *, day_index: int, slot_id: str,
                           exclude: tuple[str, ...] = ()) -> list[str]:
    """Template ids GMP may suggest for the slot, in a deterministic order: same-category meals first, then meals
    allowed by an approved cross-category rule; the current meal and ``exclude`` are left out."""
    if not (1 <= day_index <= len(inp.plan.days)):
        return []
    day = inp.plan.days[day_index - 1]
    slot = next((s for s in day.slots if s.slot_id == slot_id), None)
    if slot is None:
        return []
    cur = slot.meal.template.template_id if slot.meal.origin == "new" and slot.meal.template else None
    seed = inp.plan.metadata.seed
    out = []
    for t in inp.registry.usable_templates():
        if t.template_id == cur or t.template_id in exclude:
            continue
        if fits_slot(t, slot):
            rank = 0
        elif evaluate_category(inp.category_rules, slot.category, template_categories(t),
                               data_use=inp.plan.data_use).allowed:
            rank = 1
        else:
            continue
        rot = hashlib.sha256(f"{seed}|replace|{day_index}|{slot_id}|{t.template_id}".encode()).hexdigest()
        out.append((rank, rot, t.template_id))
    return [x[2] for x in sorted(out)]


def replacement_alternatives(inp: ReplacementInputs, *, day_index: int, slot_id: str, exclude: tuple[str, ...] = (),
                             limit: int = 3) -> list[ReplacementOutcome]:
    """Up to ``limit`` meals that PASSED every check for this slot (each with its validated new plan)."""
    out = []
    for tid in replacement_candidates(inp, day_index=day_index, slot_id=slot_id, exclude=exclude):
        quick = _evaluate(inp, day_index, slot_id, tid, requested_kind="suggested_alternative", assessment_id=None,
                          validate=False)
        if quick.assessment.status != "suitable":
            continue
        full = _evaluate(inp, day_index, slot_id, tid, requested_kind="suggested_alternative", assessment_id=None)
        if full.assessment.status == "suitable":
            out.append(full)
            if len(out) >= limit:
                break
    return out


def binding_for(outcome: ReplacementOutcome) -> str:
    return outcome.assessment.binding_sha256
