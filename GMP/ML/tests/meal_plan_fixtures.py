"""SYNTHETIC TEST FIXTURES for dms_ml.meal_plan. Every value here is made up for software tests.

Nothing in this file is a clinical target, portion limit, food composition value or recommendation. Foods use the
``synthetic_test:`` namespace, approvals name ``test-`` reviewers and every document is labelled synthetic_test,
so none of it can be mistaken for (or mixed with) production data.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from dms_ml.meal_plan.catalogue import CatalogueSource, FoodCatalogue
from dms_ml.meal_plan.contracts import (DIETARY_RESTRICTIONS, AllergyField, ConditionEntry, ConditionsField,
                                        ConfirmedMeal, ConfirmedMealItem, ConfirmedMealsField, DateOfBirthField,
                                        DiabetesTypeField, FoodNutrient, FoodSnapshot, GenerationRequest,
                                        GlucoseReadingEntry, GlucoseReadingsField, MeasurementField, MedicationEntry,
                                        MedicationsField, NutrientRange, PatientDataBundle, RestrictionsField,
                                        SexField, SlotConfiguration, SlotSpec, TargetProvenance, TargetSet,
                                        TargetsField, make_snapshot)
from dms_ml.meal_plan.policy import GenerationPolicy, PolicyApproval, PortionRules, PreservationRules, VarietyRules
from dms_ml.meal_plan.templates import MealTemplate, ReviewRecord, SubstitutionRule, TemplateComponent, \
    TemplateRegistry

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)
START = date(2027, 1, 4)
PATIENT = "test-patient-0001"

# name -> (energy_kcal, carbohydrate_g, protein_g, fat_g, fiber_g) per 100 g, allergens  [SYNTHETIC VALUES]
FOODS = {
    "BREAD_WG": ((250, 45, 9, 3, 7), ("cereals_containing_gluten",)),
    "BREAD_WHITE": ((265, 50, 8, 3, 2.5), ("cereals_containing_gluten",)),
    "EGG": ((155, 1, 13, 11, 0), ("eggs",)),
    "CHEESE": ((300, 2, 18, 24, 0), ("milk",)),
    "RICE_WHITE": ((130, 28, 2.5, 0.3, 0.4), ()),
    "RICE_BROWN": ((110, 23, 2.5, 0.9, 1.8), ()),
    "CHICKEN": ((165, 0, 31, 3.6, 0), ()),
    "FISH": ((140, 0, 25, 4, 0), ("fish",)),
    "LENTILS": ((115, 20, 9, 0.4, 8), ()),
    "SALAD": ((20, 4, 1, 0.2, 2), ()),
    "YOGURT": ((60, 5, 4, 3, 0), ("milk",)),
    "DATES": ((280, 75, 2.5, 0.4, 8), ()),
    "APPLE": ((52, 14, 0.3, 0.2, 2.4), ()),
    "NUTS": ((600, 20, 20, 50, 10), ("tree_nuts",)),
    "HUMMUS": ((170, 14, 8, 10, 6), ("sesame",)),
}
KEYS = ("energy_kcal", "carbohydrate_g", "protein_g", "fat_g", "fiber_g")
VEGETARIAN = {"BREAD_WG", "BREAD_WHITE", "EGG", "CHEESE", "RICE_WHITE", "RICE_BROWN", "LENTILS", "SALAD", "YOGURT",
              "DATES", "APPLE", "NUTS", "HUMMUS"}


def ref(name: str) -> str:
    return f"synthetic_test:{name}"


def food(name, values, allergens=(), *, usable=True, energy_state="reported", basis_status="confirmed"):
    nutrients = {}
    for k, v in zip(KEYS, values):
        if k == "energy_kcal" and energy_state != "reported":
            nutrients[k] = FoodNutrient(state=energy_state)
        else:
            nutrients[k] = FoodNutrient(state="reported", value=float(v))
    attrs = {r: "unknown" for r in DIETARY_RESTRICTIONS}
    attrs["vegetarian"] = "compatible" if name in VEGETARIAN else "incompatible"
    return FoodSnapshot(food_ref=ref(name), source="synthetic_test", source_record_id=name,
                        name_en=f"Test food {name.lower()}", name_ar=None, food_kind="synthetic_test_food",
                        basis_amount=100.0, basis_unit="g", basis_status=basis_status, nutrients=nutrients,
                        review_status="synthetic_test", source_version="synthetic-test-1",
                        allergen_data="synthetic_test", contains_allergens=tuple(allergens),
                        dietary_attributes=attrs, usable=usable,
                        unusable_reasons=() if usable else ("synthetic_unusable",))


def catalogue(extra=()) -> FoodCatalogue:
    foods = {ref(n): food(n, v, a) for n, (v, a) in FOODS.items()}
    foods[ref("MYSTERY")] = food("MYSTERY", (0, 10, 1, 1, 1), energy_state="not_reported")
    foods[ref("BROKEN")] = food("BROKEN", (100, 10, 1, 1, 1), usable=False)
    foods[ref("AMBIG")] = food("AMBIG", (100, 10, 1, 1, 1), basis_status="ambiguous_printed_basis")
    for f in extra:
        foods[f.food_ref] = f
    sources = [CatalogueSource(source="synthetic_test", version="synthetic-test-1",
                               description="SYNTHETIC test foods (made-up values)")]
    for src in sorted({f.source for f in foods.values()} - {"synthetic_test"}):
        sources.append(CatalogueSource(source=src, version="synthetic-test-fixture",
                                       description="SYNTHETIC test fixture records in a real namespace"))
    return FoodCatalogue(catalogue_id="test-catalogue", version="1.0.0", data_use="synthetic_test",
                         sources=tuple(sources), foods=foods)


def _t(tid, meal_types, comps, scalable=None):
    scalable = scalable or {}
    return MealTemplate(
        template_id=tid, version="1.0.0", name_en=f"Test template {tid}", meal_types=tuple(meal_types),
        components=tuple(TemplateComponent(component_id=f"c{n}", food_ref=ref(name), reference_amount=amt, unit="g",
                                           scalable=scalable.get(name, True))
                         for n, (name, amt) in enumerate(comps, 1)),
        review=ReviewRecord(status="synthetic_test", reviewed_by="test-reviewer"), approval="test_only",
        source="SYNTHETIC test template", data_use="synthetic_test")


TEMPLATES = (
    _t("MT-T-BRK-EGG", ["breakfast"], [("EGG", 100), ("BREAD_WG", 60), ("SALAD", 80)], {"SALAD": False}),
    _t("MT-T-BRK-YOG", ["breakfast"], [("YOGURT", 150), ("DATES", 30), ("NUTS", 15)]),
    _t("MT-T-BRK-HUM", ["breakfast"], [("HUMMUS", 80), ("BREAD_WG", 60), ("SALAD", 80)]),
    _t("MT-T-LUN-CHK", ["lunch"], [("CHICKEN", 120), ("RICE_BROWN", 150), ("SALAD", 100)]),
    _t("MT-T-LUN-FISH", ["lunch"], [("FISH", 120), ("RICE_WHITE", 150), ("SALAD", 100)]),
    _t("MT-T-LUN-LEN", ["lunch"], [("LENTILS", 200), ("BREAD_WG", 40), ("SALAD", 100)]),
    _t("MT-T-DIN-CHK", ["dinner"], [("CHICKEN", 100), ("BREAD_WG", 50), ("SALAD", 100)]),
    _t("MT-T-DIN-LEN", ["dinner"], [("LENTILS", 150), ("RICE_BROWN", 100), ("SALAD", 80)]),
    _t("MT-T-DIN-EGG", ["dinner"], [("EGG", 100), ("CHEESE", 30), ("BREAD_WG", 50), ("SALAD", 80)]),
    _t("MT-T-SNK-APPLE", ["snack"], [("APPLE", 150)]),
    _t("MT-T-SNK-YOG", ["snack"], [("YOGURT", 150)]),
    _t("MT-T-SNK-NUTS", ["snack"], [("NUTS", 20), ("APPLE", 100)]),
    _t("MT-T-SNK-DATES", ["snack"], [("DATES", 30), ("YOGURT", 100)]),
)
SUBSTITUTIONS = (
    SubstitutionRule(rule_id="SUB-T-BREAD-WG", from_food_ref=ref("BREAD_WHITE"), to_food_ref=ref("BREAD_WG"),
                     amount_ratio=1.0, meal_types=("breakfast", "lunch", "dinner"), approval="test_only",
                     data_use="synthetic_test", source="SYNTHETIC test substitution"),
    SubstitutionRule(rule_id="SUB-T-RICE-BROWN", from_food_ref=ref("RICE_WHITE"), to_food_ref=ref("RICE_BROWN"),
                     amount_ratio=1.0, meal_types=("lunch", "dinner"), approval="test_only",
                     data_use="synthetic_test", source="SYNTHETIC test substitution"),
)


def registry(templates=TEMPLATES, substitutions=SUBSTITUTIONS) -> TemplateRegistry:
    return TemplateRegistry(registry_id="test-templates", version="1.0.0", data_use="synthetic_test",
                            templates=tuple(templates), substitutions=tuple(substitutions))


DISCLAIMER = ("SYNTHETIC TEST PLAN. This meal plan supports self-management and does not replace advice from "
              "your care team.")


def policy(**changes) -> GenerationPolicy:
    base = dict(
        policy_id="test-policy", version="1.0.0", data_use="synthetic_test",
        approval=PolicyApproval(status="synthetic_test", approved_by="test-approver", approved_at=NOW,
                                reference="SYNTHETIC test policy - not a clinical policy"),
        portion=PortionRules(min_scale=0.5, max_scale=1.5, scale_step=0.1, amount_step=5, min_adjustment=0.5,
                             max_adjustment=1.5),
        variety=VarietyRules(window_days=7, max_uses_in_window=3),
        preservation=PreservationRules(enabled=True, accept_estimated_portions=False, max_history_meals_per_type=5),
        eligible_diabetes_types=("type1", "type2"), required_patient_fields=(), require_known_conditions=True,
        condition_rules={"hypertension": "no_dietary_rule_needed"}, require_known_medications=True,
        medication_rule="approved_no_rule_needed", require_known_restrictions=True, allow_ambiguous_basis=False,
        max_candidates_per_slot=8, max_search_steps=200_000, disclaimers=(DISCLAIMER,))
    base.update(changes)
    return GenerationPolicy(**base)


def slots(snacks: int = 1) -> SlotConfiguration:
    specs = [SlotSpec(slot_id="breakfast", meal_type="breakfast", order=1),
             SlotSpec(slot_id="lunch", meal_type="lunch", order=3),
             SlotSpec(slot_id="dinner", meal_type="dinner", order=5)]
    snack_orders = [2, 4, 6, 7][:snacks]
    specs += [SlotSpec(slot_id=f"snack_{n}", meal_type="snack", order=o) for n, o in enumerate(snack_orders, 1)]
    return SlotConfiguration(configuration_id=f"test-slots-{snacks}", version="1.0.0",
                             slots=tuple(sorted(specs, key=lambda s: s.order)))


def R(lo=None, hi=None) -> NutrientRange:
    return NutrientRange(minimum=lo, maximum=hi)


def targets(snacks: int = 1, *, patient=PATIENT, **changes) -> TargetSet:
    per_slot = {"breakfast": {"energy_kcal": R(250, 450), "carbohydrate_g": R(20, 55)},
                "lunch": {"energy_kcal": R(350, 650), "carbohydrate_g": R(30, 70)},
                "dinner": {"energy_kcal": R(280, 600), "carbohydrate_g": R(20, 60), "fiber_g": R(5, None)}}
    for n in range(1, snacks + 1):
        per_slot[f"snack_{n}"] = {"energy_kcal": R(60, 250), "carbohydrate_g": R(5, 35)}
    base = dict(target_set_id="test-targets", version="1.0.0", patient_id=patient, data_use="synthetic_test",
                effective_from=date(2026, 12, 1), effective_until=None,
                daily={"energy_kcal": R(1100, 1900 + 250 * (snacks - 1)),
                       "carbohydrate_g": R(100, 220 + 35 * (snacks - 1))},
                per_slot=per_slot,
                provenance=TargetProvenance(kind="synthetic_test", supplied_by="test-dietitian",
                                            supplier_role="test", source="SYNTHETIC test targets", recorded_at=NOW,
                                            approval_status="synthetic_test"))
    base.update(changes)
    return TargetSet(**base)


def cmeal(record, meal_type, items, *, revision=1, source="measured", day=10):
    return ConfirmedMeal(meal_record_id=record, revision=revision, meal_type=meal_type,
                         eaten_at=datetime(2026, 12, day, 8, 0, tzinfo=timezone.utc),
                         items=tuple(ConfirmedMealItem(food_ref=ref(n), amount=a, unit="g", portion_source=source)
                                     for n, a in items))


def bundle(*, patient=PATIENT, allergies=None, meals=(), restrictions=(), conditions=(), medications=(),
           readings=(), target_set="default", snacks=1, **fields) -> PatientDataBundle:
    allergies = allergies if allergies is not None else AllergyField(status="provided", confirmed_none=True,
                                                                      source="test")
    ts = targets(snacks, patient=patient) if target_set == "default" else target_set
    base = dict(
        patient_id=patient, generated_at=NOW, source="synthetic-test-system-backend",
        date_of_birth=DateOfBirthField(status="provided", value=date(1970, 5, 1), source="test"),
        sex=SexField(status="not_collected"),
        diabetes_type=DiabetesTypeField(status="provided", value="type2", patient_reported=True, source="test"),
        height=MeasurementField(status="not_collected", unit="cm"),
        weight=MeasurementField(status="not_collected", unit="kg"),
        allergies=allergies,
        conditions=ConditionsField(status="provided", items=tuple(ConditionEntry(code=c) for c in conditions)),
        medications=MedicationsField(status="provided",
                                     items=tuple(MedicationEntry(name=m, status="active") for m in medications)),
        dietary_restrictions=RestrictionsField(status="provided", items=tuple(restrictions)),
        glucose_readings=GlucoseReadingsField(status="provided", window_days=90, items=tuple(readings)),
        confirmed_meals=ConfirmedMealsField(status="provided", items=tuple(meals)),
        nutrition_targets=TargetsField(status="provided" if ts else "not_collected", target_set=ts))
    base.update(fields)
    return PatientDataBundle(**base)


def reading(rid, classification, value=150.0, day=17):
    return GlucoseReadingEntry(reading_id=rid, measured_at=datetime(2026, 12, day, 7, 0, tzinfo=timezone.utc),
                               value_mg_dl=value, classification=classification,
                               classification_source="SYNTHETIC test classification")


def request(duration=7, *, request_id="test-req-0001", patient=PATIENT, snacks=1, **changes) -> GenerationRequest:
    base = dict(request_id=request_id, patient_id=patient, requested_at=NOW, duration_days=duration,
                start_date=START, time_zone="Asia/Bahrain", slot_configuration=slots(snacks),
                data_use="synthetic_test")
    base.update(changes)
    return GenerationRequest(**base)


def inputs(duration=7, *, snacks=1, bundle_kwargs=None, request_kwargs=None, cat=None, reg=None, pol=None):
    req = request(duration, snacks=snacks, **(request_kwargs or {}))
    b = bundle(snacks=snacks, **(bundle_kwargs or {}))
    snap = make_snapshot(b, request_id=req.request_id, created_at=NOW)
    return dict(request=req, snapshot=snap, catalogue=cat or catalogue(), registry=reg or registry(),
                policy=pol or policy())
