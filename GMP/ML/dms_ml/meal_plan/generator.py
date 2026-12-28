"""generate_meal_plan(...) -> MealPlan | GenerationRefusal

    1. request / data-use consistency and production approvals (policy, catalogue, templates)
    2+3. patient nutritional assessment (assessment.py): required / optional / missing / invalid / contradictory /
         unapproved information, the structured nutritional requirements (from approved targets only)
    4. hard food filters (restrictions.py) -> slot options: preserved / modified confirmed meals, then templates
    5. single-day search + multi-day generation (builder.py)
    6. plan assembly with generator-side arithmetic (arithmetic.py)
    7. INDEPENDENT validation (validator.py); failure -> refusal, never a plan
Deterministic: the same request, snapshot, catalogue, registry, policy and clock value give the same result.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime

from . import arithmetic
from .builder import SearchStats, _note, build_days, slot_options
from .catalogue import FoodCatalogue, is_production_catalogue
from .contracts import (ExclusionSummary, GenerationMetadata, GenerationRefusal, GenerationRequest, MealChange,
                        MealPlan, MealPlanDraft, MissingInfo, PatientDataSnapshot, PlanDay, PlannedItem,
                        PlannedMeal, PlanSlot, RefusalReason, derive_seed, sha256_of)
from .assessment import assess_patient, assessment_notes
from .glucose import adjustment_notes, glucose_context
from .policy import GenerationPolicy, is_production_policy
from .restrictions import FoodFilter
from .templates import TemplateRegistry, is_production_registry
from .validator import validate_plan

# 1.1.0: assessment, portion variants, cross-day backtracking, modification reasons
# 1.2.0: exhaustive per-day candidate search (no false "no combination" refusals), no-good cache, recent-use ranking,
#        distinct portion variants
# 1.3.0: ranking preferences only - within-day variety (an option already placed today ranks after the others, e.g.
#        two different snacks) and "avoid yesterday" for new MAIN meals; no option is ever removed
ENGINE_VERSION = "1.3.0"


def _summary(exclusions: Counter, examples: dict) -> tuple[ExclusionSummary, ...]:
    return tuple(ExclusionSummary(reason_code=code[:61], count=n, examples=tuple(examples.get(code, ()))[:5])
                 for code, n in sorted(exclusions.items()) if n > 0)


def generate_meal_plan(*, request: GenerationRequest, snapshot: PatientDataSnapshot, catalogue: FoodCatalogue,
                       registry: TemplateRegistry, policy: GenerationPolicy, now: datetime,
                       plan_id: str | None = None, stats: dict | None = None) -> MealPlan | GenerationRefusal:
    """``stats`` (optional, engineering evaluation only): filled with search counters and the candidate summary of
    each slot. It never changes the result and is not part of the plan."""
    bundle = snapshot.bundle
    exclusions: Counter = Counter()
    examples: dict = {}

    def refuse(stage, reasons, missing=(), failed=()):
        return GenerationRefusal(request_id=request.request_id, patient_id=request.patient_id, refused_at=now,
                                 stage=stage, reasons=tuple(reasons), missing_information=tuple(missing),
                                 failed_checks=tuple(failed), exclusions_summary=_summary(exclusions, examples))

    # 1 ------------------------------------------------------------------------------------------------------------
    if snapshot.request_id != request.request_id or snapshot.patient_id != request.patient_id:
        return refuse("request", [RefusalReason(code="patient_mismatch", field="snapshot",
                                                detail="the snapshot was made for another request / patient")])
    mismatched = [n for n, du in (("catalogue", catalogue.data_use), ("templates", registry.data_use),
                                  ("policy", policy.data_use)) if du != request.data_use]
    if mismatched:
        return refuse("request", [RefusalReason(code="data_use_mismatch", field=",".join(mismatched),
                                                detail="synthetic test inputs and production inputs are never "
                                                       "mixed")])
    if request.data_use == "production":
        if not is_production_policy(policy):
            return refuse("policy", [RefusalReason(code="policy_not_approved", field="policy",
                                                   detail="no released generation policy is pinned")])
        if not is_production_catalogue(catalogue):
            return refuse("catalogue", [RefusalReason(code="catalogue_not_approved", field="catalogue",
                                                      detail="no released food catalogue is pinned")])
        if not is_production_registry(registry):
            return refuse("templates", [RefusalReason(code="templates_not_approved", field="templates",
                                                      detail="no released meal templates are pinned")])
    # 2 + 3 --------------------------------------------------------------------------------------------------------
    assessment = assess_patient(bundle, request, policy, now)
    notes = assessment_notes(assessment)
    if not assessment.proceed:
        return refuse(assessment.refusal_stage, assessment.refusal_reasons, notes)
    ts = bundle.nutrition_targets.target_set
    notes += adjustment_notes(glucose_context(bundle))
    if bundle.confirmed_meals.status != "provided":
        notes.append(MissingInfo(field="confirmed_meals", status=bundle.confirmed_meals.status,
                                 effect="no confirmed meal history: no meal could be preserved"))
    elif len(assessment.usable_confirmed_meals) < len({m.meal_record_id for m in bundle.confirmed_meals.items}):
        notes.append(MissingInfo(field="confirmed_meals", status="invalid",
                                 effect="confirmed meals dated after the patient data were not used"))
    # 4 / 5 --------------------------------------------------------------------------------------------------------
    food_filter = FoodFilter(catalogue=catalogue, bundle=bundle, policy=policy, targeted=ts.targeted_nutrients,
                             data_use=request.data_use)
    for ref in catalogue.usable_refs():
        r = food_filter.reason(ref)
        if r is not None:
            _note(exclusions, examples, f"food_{r}", ref)
    seed = derive_seed(request.request_id, snapshot.bundle_sha256)
    options = slot_options(request, ts, bundle, catalogue=catalogue, registry=registry, policy=policy,
                           food_filter=food_filter, exclusions=exclusions, examples=examples,
                           usable_meal_ids=frozenset(assessment.usable_confirmed_meals))
    search = SearchStats()
    days, refusal = build_days(request, ts, options, policy=policy, seed=seed, stats=search)
    if stats is not None:
        stats.update(search=search, options={
            sid: {"candidates": len(opts), "distinct_meals": len({o.variety_key for o in opts}),
                  "preservable": sorted({o.variety_key for o in opts if o.origin != "new"}),
                  "by_origin": dict(Counter(o.origin for o in opts))}
            for sid, opts in options.items()})
    if refusal is not None:
        return refuse("generation", [refusal], notes)
    # 6 ------------------------------------------------------------------------------------------------------------
    plan_days = []
    for i, chosen in enumerate(days, start=1):
        slots, meal_totals = [], []
        for spec in request.slot_configuration.slots:
            opt = chosen[spec.slot_id]
            items = tuple(PlannedItem(item_id=it.item_id, food_ref=it.food_ref, amount=it.amount, unit=it.unit,
                                      portion_origin=it.portion_origin, nutrients=nut)
                          for it, nut in zip(opt.items, opt.item_nutrients))
            totals = arithmetic.total([dict(n) for n in opt.item_nutrients])
            meal = PlannedMeal(meal_id=f"d{i}-{spec.slot_id}", origin=opt.origin, template=opt.template,
                               source_meal=opt.source_meal,
                               change=MealChange(**opt.change) if opt.change else None, items=items, totals=totals,
                               target_check=arithmetic.check_against(totals, ts.per_slot[spec.slot_id]))
            slots.append(PlanSlot(slot_id=spec.slot_id, meal_type=spec.meal_type, meal=meal, category=spec.category))
            meal_totals.append(totals)
        day_totals = arithmetic.total(meal_totals)
        plan_days.append(PlanDay(day_index=i, date=request.start_date.fromordinal(request.start_date.toordinal()
                                                                                  + i - 1),
                                 slots=tuple(slots), totals=day_totals,
                                 target_check=arithmetic.check_against(day_totals, ts.daily)))
    used = sorted({it.food_ref for d in plan_days for s in d.slots for it in s.meal.items})
    metadata = GenerationMetadata(
        engine_version=ENGINE_VERSION, policy_id=policy.policy_id, policy_version=policy.version,
        policy_sha256=policy.sha256, catalogue_id=catalogue.catalogue_id, catalogue_version=catalogue.version,
        catalogue_sha256=catalogue.sha256, template_registry_id=registry.registry_id,
        template_registry_version=registry.version, template_registry_sha256=registry.sha256,
        target_set_id=ts.target_set_id, target_set_version=ts.version, target_set_sha256=sha256_of(ts),
        snapshot_id=snapshot.snapshot_id, snapshot_sha256=snapshot.bundle_sha256, seed=seed, generated_at=now)
    draft = MealPlanDraft(
        plan_id=plan_id or f"mp-{request.request_id}", request_id=request.request_id,
        patient_id=request.patient_id, data_use=request.data_use, created_at=now,
        duration_days=request.duration_days, start_date=request.start_date, end_date=request.end_date,
        time_zone=request.time_zone, slot_configuration=request.slot_configuration, targets_used=ts,
        foods={r: catalogue.food(r) for r in used}, days=tuple(plan_days), metadata=metadata,
        exclusions_summary=_summary(exclusions, examples), missing_information=tuple(notes),
        disclaimers=policy.disclaimers)
    # 7 ------------------------------------------------------------------------------------------------------------
    report = validate_plan(draft, request=request, snapshot=snapshot, catalogue=catalogue, registry=registry,
                           policy=policy, validated_at=now)
    if not report.passed:
        return refuse("validation", [RefusalReason(code="validation_failed", field="plan",
                                                   detail="the generated plan failed independent validation")],
                      notes, report.failed)
    return MealPlan(**{k: getattr(draft, k) for k in MealPlanDraft.model_fields}, validation=report)
