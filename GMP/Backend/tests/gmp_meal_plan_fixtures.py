"""SYNTHETIC test fixtures and test doubles for the GMP meal-plan backend tests.

All foods, targets, templates and policies are made-up test values labelled synthetic_test - not clinical data.
The Firebase verifier, the System Backend client and the doctor authority are TEST DOUBLES: they do not prove that
real Firebase verification or real service credentials are configured.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from dms_ml.meal_plan.catalogue import CatalogueSource, FoodCatalogue
from dms_ml.meal_plan.contracts import (DIETARY_RESTRICTIONS, AllergyField, ConditionsField, ConfirmedMealsField,
                                        DateOfBirthField, DiabetesTypeField, FoodNutrient, FoodSnapshot,
                                        GlucoseReadingsField, MeasurementField, MedicationsField, NutrientRange,
                                        PatientDataBundle, RestrictionsField, SexField, TargetProvenance, TargetSet,
                                        TargetsField)
from dms_ml.meal_plan.policy import GenerationPolicy, PolicyApproval, PortionRules, PreservationRules, VarietyRules
from dms_ml.meal_plan.templates import MealTemplate, ReviewRecord, TemplateComponent, TemplateRegistry

from app.gmp.meal_plans.data_source import SourceRejected, SourceUnavailable
from app.gmp.meal_plans.identity import InvalidIdentity, VerifiedIdentity
from app.gmp.meal_plans.orchestrator import EngineConfig

NOW = datetime(2027, 1, 3, 9, 0, tzinfo=timezone.utc)
START = date(2027, 1, 4)
FOODS = {"BREAD": (250, 45, 7), "EGG": (155, 1, 0), "SALAD": (20, 4, 2), "CHICKEN": (165, 0, 0),
         "RICE": (110, 23, 1.8), "LENTILS": (115, 20, 8), "YOGURT": (60, 5, 0), "APPLE": (52, 14, 2.4),
         "DATES": (280, 75, 8), "HUMMUS": (170, 14, 6), "FISH": (140, 0, 0)}
ALLERGENS = {"BREAD": ("cereals_containing_gluten",), "EGG": ("eggs",), "YOGURT": ("milk",), "FISH": ("fish",),
             "HUMMUS": ("sesame",)}


def ref(n):
    return f"synthetic_test:{n}"


def catalogue():
    foods = {}
    for n, (e, c, f) in FOODS.items():
        foods[ref(n)] = FoodSnapshot(
            food_ref=ref(n), source="synthetic_test", source_record_id=n, name_en=f"Test {n.lower()}",
            food_kind="synthetic_test_food", basis_amount=100.0, basis_unit="g", basis_status="confirmed",
            nutrients={"energy_kcal": FoodNutrient(state="reported", value=float(e)),
                       "carbohydrate_g": FoodNutrient(state="reported", value=float(c)),
                       "fiber_g": FoodNutrient(state="reported", value=float(f)),
                       "protein_g": FoodNutrient(state="not_reported"), "fat_g": FoodNutrient(state="not_reported")},
            review_status="synthetic_test", source_version="synthetic-test-1", allergen_data="synthetic_test",
            contains_allergens=ALLERGENS.get(n, ()), dietary_attributes={r: "unknown" for r in DIETARY_RESTRICTIONS},
            usable=True)
    return FoodCatalogue(catalogue_id="test-backend-catalogue", version="1.0.0", data_use="synthetic_test",
                         sources=(CatalogueSource(source="synthetic_test", version="synthetic-test-1",
                                                  description="SYNTHETIC test foods"),), foods=foods)


def _t(tid, mt, comps):
    return MealTemplate(template_id=tid, version="1.0.0", name_en=f"Test {tid}", meal_types=(mt,),
                        components=tuple(TemplateComponent(component_id=f"c{i}", food_ref=ref(n), reference_amount=a,
                                                           unit="g", scalable=True)
                                         for i, (n, a) in enumerate(comps, 1)),
                        review=ReviewRecord(status="synthetic_test", reviewed_by="test-reviewer"),
                        approval="test_only", source="SYNTHETIC", data_use="synthetic_test")


def registry():
    return TemplateRegistry(registry_id="test-backend-templates", version="1.0.0", data_use="synthetic_test",
                            templates=(
                                _t("MT-T-B1", "breakfast", [("EGG", 100), ("BREAD", 60), ("SALAD", 80)]),
                                _t("MT-T-B2", "breakfast", [("YOGURT", 150), ("DATES", 30), ("APPLE", 50)]),
                                _t("MT-T-B3", "breakfast", [("HUMMUS", 80), ("BREAD", 60), ("SALAD", 80)]),
                                _t("MT-T-L1", "lunch", [("CHICKEN", 120), ("RICE", 150), ("SALAD", 100)]),
                                _t("MT-T-L2", "lunch", [("LENTILS", 200), ("BREAD", 40), ("SALAD", 100)]),
                                _t("MT-T-L3", "lunch", [("FISH", 120), ("RICE", 150), ("SALAD", 100)]),
                                _t("MT-T-D1", "dinner", [("CHICKEN", 100), ("BREAD", 50), ("SALAD", 100)]),
                                _t("MT-T-D2", "dinner", [("LENTILS", 150), ("RICE", 100), ("SALAD", 80)]),
                                _t("MT-T-D3", "dinner", [("EGG", 100), ("BREAD", 50), ("SALAD", 80)])))


def policy():
    return GenerationPolicy(
        policy_id="test-backend-policy", version="1.0.0", data_use="synthetic_test",
        approval=PolicyApproval(status="synthetic_test", approved_by="test-approver", approved_at=NOW,
                                reference="SYNTHETIC test policy"),
        portion=PortionRules(min_scale=0.5, max_scale=1.5, scale_step=0.1, amount_step=5, min_adjustment=0.5,
                             max_adjustment=1.5),
        variety=VarietyRules(window_days=7, max_uses_in_window=3),
        preservation=PreservationRules(enabled=True, accept_estimated_portions=False, max_history_meals_per_type=3),
        eligible_diabetes_types=("type1", "type2"), required_patient_fields=(), require_known_conditions=True,
        condition_rules={}, require_known_medications=True, medication_rule="approved_no_rule_needed",
        require_known_restrictions=True, allow_ambiguous_basis=False, max_candidates_per_slot=8,
        max_search_steps=100_000, disclaimers=("SYNTHETIC TEST PLAN. It does not replace advice from your care "
                                               "team.",))


def engine():
    return EngineConfig(data_use="synthetic_test", catalogue=catalogue(), registry=registry(), policy=policy())


def R(lo=None, hi=None):
    return NutrientRange(minimum=lo, maximum=hi)


def targets(uid):
    return TargetSet(target_set_id="test-targets", version="1.0.0", patient_id=uid, data_use="synthetic_test",
                     effective_from=date(2026, 12, 1),
                     daily={"energy_kcal": R(700, 1700), "carbohydrate_g": R(60, 200)},
                     per_slot={"breakfast": {"energy_kcal": R(200, 450), "carbohydrate_g": R(20, 60)},
                               "lunch": {"energy_kcal": R(300, 650), "carbohydrate_g": R(30, 75)},
                               "dinner": {"energy_kcal": R(250, 600), "carbohydrate_g": R(20, 65)}},
                     provenance=TargetProvenance(kind="synthetic_test", supplied_by="test-dietitian",
                                                 supplier_role="test", source="SYNTHETIC targets", recorded_at=NOW,
                                                 approval_status="synthetic_test"))


def bundle(uid, *, allergies="none", with_targets=True):
    allergy = {"none": AllergyField(status="provided", confirmed_none=True),
               "unknown": AllergyField(status="unknown")}[allergies]
    ts = targets(uid) if with_targets else None
    return PatientDataBundle(
        patient_id=uid, generated_at=NOW, source="test-double-system-backend",
        date_of_birth=DateOfBirthField(status="provided", value=date(1970, 1, 1)), sex=SexField(status="not_collected"),
        diabetes_type=DiabetesTypeField(status="provided", value="type2", patient_reported=True),
        height=MeasurementField(status="not_collected", unit="cm"),
        weight=MeasurementField(status="not_collected", unit="kg"), allergies=allergy,
        conditions=ConditionsField(status="provided"), medications=MedicationsField(status="provided"),
        dietary_restrictions=RestrictionsField(status="provided"),
        glucose_readings=GlucoseReadingsField(status="provided", window_days=90),
        confirmed_meals=ConfirmedMealsField(status="provided"),
        nutrition_targets=TargetsField(status="provided" if ts else "not_collected", target_set=ts))


class FakeVerifier:
    """TEST DOUBLE for Firebase: token 'tok-<uid>' -> uid."""

    def verify(self, token):
        if not token.startswith("tok-"):
            raise InvalidIdentity("bad token")
        return VerifiedIdentity(uid=token[4:], token=token)


class FakeSource:
    """TEST DOUBLE for the System Backend patient-data API."""

    def __init__(self):
        self.bundles = {}
        self.unavailable = False
        self.calls = 0

    def fetch_bundle(self, identity):
        self.calls += 1
        if self.unavailable:
            raise SourceUnavailable("test: unavailable")
        if identity.uid not in self.bundles:
            raise SourceRejected(404, "test: unknown patient")
        return self.bundles[identity.uid]


class FakeAuthority:
    """TEST DOUBLE for the System Backend doctor-link check."""

    def __init__(self, links):
        self.links = links

    def linked_doctor(self, doctor, patient_uid):
        if patient_uid not in self.links.get(doctor.uid, ()):
            raise SourceRejected(403, "test: not linked")
        return doctor.uid
