"""ISOLATED ENGINEERING DEMO of GMP meal generation on REAL USDA ingredients (decisions D1-D3, 2026-12-23).

What is real: the 25 USDA FoodData Central SR Legacy records (data/usda_subset/gmp_basic_ingredients_v1.json, built
by scripts/build_usda_subset.py from the pinned April 2018 release) - their IDs, descriptions, nutrient values,
units, derivations and household measures, copied verbatim.

What is TEST-ONLY / SYNTHETIC (never patient data, never approved, never production):
* the meal templates below: team-authored combinations of those records. Every quantity is ONE USDA household
  measure (or two of the same measure), traceable as (fdc_id, portion_id, multiplier) - a MEASURE, not a
  recommended serving or approved portion. NLEA label servings are not used;
* the patient profiles and nutrition targets (made-up numbers labelled synthetic_test);
* the generation policy (tests/meal_plan_fixtures.policy(): synthetic portion / variety rules).

Isolation: everything is data_use "synthetic_test" (subset, catalogue, templates, policy, targets, request), so the
engine refuses to mix it with production (data_use_mismatch), nothing here is pinned in a production registry,
and allergen / dietary data stay unreviewed / unknown (fail closed). This module lives in tests/ - no production
code path imports it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import meal_plan_fixtures as fx
from dms_ml.meal_plan.catalogue import CatalogueSource, FoodCatalogue, load_usda_subset, usda_food_snapshots
from dms_ml.meal_plan.contracts import AllergyField, make_snapshot
from dms_ml.meal_plan.templates import (MealTemplate, ReviewRecord, TemplateComponent, TemplateRegistry)

REPO = Path(__file__).resolve().parents[1]
SUBSET_PATH = REPO / "data" / "usda_subset" / "gmp_basic_ingredients_v1.json"
SUBSET_SHA256 = "3994a2d992c4395cc57b32a52aebdbcf9508fb56ee3078e87792f9173f9457f3"
R = fx.R


def subset():
    return load_usda_subset(SUBSET_PATH, expected_sha256=SUBSET_SHA256)


def catalogue() -> FoodCatalogue:
    s = subset()
    return FoodCatalogue(catalogue_id="test-usda-demo-catalogue", version="1.0.0", data_use="synthetic_test",
                         sources=(CatalogueSource(source="usda_fdc", version=f"{s.subset_id}@{s.version}",
                                                  sha256=s.sha256,
                                                  description="USDA FoodData Central SR Legacy (April 2018), CC0 - "
                                                              "engineering demo subset, not reviewed for patients"),),
                         foods=usda_food_snapshots(s))


@dataclass(frozen=True)
class Spec:
    template_id: str
    name_en: str
    name_ar: str
    meal_types: tuple[str, ...]
    components: tuple[tuple[int, int, int], ...]          # (fdc_id, USDA portion_id, multiplier)
    fixed: frozenset = field(default_factory=frozenset)    # fdc_ids not scaled by the engine (e.g. oil)
    version: str = "1.0.0"


OIL = 171413
SPECS = (
    Spec("MT-T-USDA-BRK-EGGPITA", "Hard-boiled eggs with white pita, tomato and cucumber",
         "بيض مسلوق مع خبز بيتا أبيض وطماطم وخيار", ("breakfast",),
         ((173424, 92500, 2), (174915, 95147, 1), (170457, 86686, 1), (168409, 83049, 1))),
    Spec("MT-T-USDA-BRK-YOGBANANA", "Plain whole-milk yogurt with banana", "لبن زبادي كامل الدسم مع موز",
         ("breakfast",), ((171284, 88362, 1), (173944, 93514, 1))),
    Spec("MT-T-USDA-BRK-EGGWWPITA", "Hard-boiled egg with whole-wheat pita, tomato and olive oil",
         "بيضة مسلوقة مع خبز بيتا أسمر وطماطم وزيت زيتون", ("breakfast",),
         ((173424, 92500, 1), (174916, 95148, 1), (170457, 86683, 1), (OIL, 88669, 1)), frozenset({OIL})),
    Spec("MT-T-USDA-BRK-MILKPITA", "Whole milk with whole-wheat pita and cucumber", "حليب كامل مع خبز بيتا أسمر وخيار",
         ("breakfast",), ((171265, 88314, 1), (174916, 95149, 1), (168409, 83049, 1))),
    Spec("MT-T-USDA-BRK-LFYOGAPPLE", "Low-fat plain yogurt with apple", "لبن زبادي قليل الدسم مع تفاح",
         ("breakfast",), ((170886, 87494, 1), (171688, 89194, 1))),
    Spec("MT-T-USDA-MAIN-CHKRICE", "Roasted chicken breast with rice, lettuce and tomato",
         "صدر دجاج مشوي مع أرز وخس وطماطم", ("lunch",),
         ((171477, 88819, 1), (169757, 85462, 1), (169247, 84506, 1), (170457, 86683, 1), (OIL, 88669, 1)),
         frozenset({OIL}), version="1.1.0"),
    Spec("MT-T-USDA-MAIN-LENTILONION", "Boiled lentils with onion and olive oil", "عدس مسلوق مع بصل وزيت زيتون",
         ("lunch",), ((172421, 90596, 1), (170000, 85860, 1), (OIL, 88667, 1)), frozenset({OIL}), version="1.1.0"),
    Spec("MT-T-USDA-MAIN-CHICKPEAPOTATO", "Boiled chickpeas with boiled potato, cucumber and lettuce",
         "حمص مسلوق مع بطاطا مسلوقة وخيار وخس", ("dinner",),
         ((173757, 93226, 1), (170440, 86654, 1), (168409, 83049, 1), (169247, 84506, 1), (OIL, 88669, 1)),
         frozenset({OIL}), version="1.1.0"),
    Spec("MT-T-USDA-LUN-CHKPOTATO", "Roasted chicken breast with boiled potato and cucumber",
         "صدر دجاج مشوي مع بطاطا مسلوقة وخيار", ("lunch",),
         ((171477, 88817, 1), (170440, 86653, 1), (168409, 83049, 1))),
    Spec("MT-T-USDA-MAIN-CHICKPEASALAD", "Chickpea salad with tomato, cucumber, onion, olive oil and pita",
         "سلطة حمص مع طماطم وخيار وبصل وزيت زيتون وخبز بيتا", ("lunch",),
         ((173757, 93226, 1), (170457, 86686, 1), (168409, 83049, 1), (170000, 85861, 1), (OIL, 88667, 1),
          (174916, 95149, 1)), frozenset({OIL}), version="1.1.0"),
    Spec("MT-T-USDA-DIN-EGGPOTATO", "Hard-boiled eggs with boiled potato, lettuce and tomato",
         "بيض مسلوق مع بطاطا مسلوقة وخس وطماطم", ("dinner",),
         ((173424, 92500, 2), (170440, 86654, 1), (169247, 84506, 1), (170457, 86683, 1))),
    Spec("MT-T-USDA-MAIN-LENTILPITA", "Boiled lentils with whole-wheat pita, tomato and lettuce",
         "عدس مسلوق مع خبز بيتا أسمر وطماطم وخس", ("dinner",),
         ((172421, 90596, 1), (174916, 95149, 1), (170457, 86686, 1), (169247, 84506, 1)), version="1.1.0"),
    Spec("MT-T-USDA-SNK-APPLE", "Apple", "تفاحة", ("snack",), ((171688, 89193, 1),)),
    Spec("MT-T-USDA-SNK-BANANA", "Banana", "موزة", ("snack",), ((173944, 93515, 1),)),
    Spec("MT-T-USDA-SNK-ORANGE", "Orange", "برتقالة", ("snack",), ((169097, 84230, 1),)),
    Spec("MT-T-USDA-SNK-YOGURT", "Plain whole-milk yogurt", "لبن زبادي كامل الدسم", ("snack",), ((171284, 88364, 1),)),
    Spec("MT-T-USDA-SNK-MILK", "Whole milk", "حليب كامل الدسم", ("snack",), ((171265, 88314, 1),)),
    Spec("MT-T-USDA-SNK-LFYOGURT", "Plain low-fat yogurt", "لبن زبادي قليل الدسم", ("snack",), ((170886, 87494, 1),)),
    # ---- added 2026-12-23 (demo variety): same USDA records, USDA household measures, team-authored combinations
    Spec("MT-T-USDA-BRK-EGGLETTUCEPITA", "Hard-boiled eggs with white pita, lettuce and cucumber",
         "بيض مسلوق مع خبز بيتا أبيض وخس وخيار", ("breakfast",),
         ((173424, 92500, 2), (174915, 95146, 1), (169247, 84507, 2), (168409, 83049, 1))),
    Spec("MT-T-USDA-BRK-YOGORANGE", "Plain whole-milk yogurt with orange", "لبن زبادي كامل الدسم مع برتقال",
         ("breakfast",), ((171284, 88362, 1), (169097, 84230, 1))),
    Spec("MT-T-USDA-BRK-MILKBANANAPITA", "Whole milk with banana and whole-wheat pita",
         "حليب كامل مع موز وخبز بيتا أسمر", ("breakfast",),
         ((171265, 88314, 1), (173944, 93514, 1), (174916, 95149, 1))),
    Spec("MT-T-USDA-BRK-CHICKPEAPITA", "Boiled chickpeas with whole-wheat pita, tomato and olive oil",
         "حمص مسلوق مع خبز بيتا أسمر وطماطم وزيت زيتون", ("breakfast",),
         ((173757, 93226, 1), (174916, 95149, 1), (170457, 86683, 1), (OIL, 88669, 1)), frozenset({OIL})),
    Spec("MT-T-USDA-LUN-LENTILRICE", "Boiled lentils with rice and onion", "عدس مسلوق مع أرز وبصل", ("lunch",),
         ((172421, 90596, 1), (169757, 85462, 1), (170000, 85862, 1), (OIL, 88669, 1)), frozenset({OIL})),
    Spec("MT-T-USDA-LUN-CHKCHICKPEA", "Roasted chicken breast with chickpeas, lettuce and tomato",
         "صدر دجاج مشوي مع حمص وخس وطماطم", ("lunch",),
         ((171477, 88819, 1), (173757, 93226, 1), (169247, 84506, 1), (170457, 86683, 1), (OIL, 88669, 1)),
         frozenset({OIL})),
    Spec("MT-T-USDA-LUN-CHKPITASALAD", "Roasted chicken breast with whole-wheat pita, lettuce, tomato and cucumber",
         "صدر دجاج مشوي مع خبز بيتا أسمر وخس وطماطم وخيار", ("lunch",),
         ((171477, 88817, 1), (174916, 95148, 1), (169247, 84506, 1), (170457, 86686, 1), (168409, 83049, 1))),
    Spec("MT-T-USDA-LUN-EGGRICE", "Hard-boiled eggs with rice and cucumber", "بيض مسلوق مع أرز وخيار", ("lunch",),
         ((173424, 92500, 2), (169757, 85462, 1), (168409, 83049, 1))),
    Spec("MT-T-USDA-DIN-CHKLENTIL", "Roasted chicken breast with boiled lentils and tomato",
         "صدر دجاج مشوي مع عدس مسلوق وطماطم", ("dinner",),
         ((171477, 88819, 1), (172421, 90596, 1), (170457, 86686, 1))),
    Spec("MT-T-USDA-DIN-YOGPITASALAD", "Whole-milk yogurt with whole-wheat pita, cucumber, tomato and lettuce",
         "لبن زبادي كامل مع خبز بيتا أسمر وخيار وطماطم وخس", ("dinner",),
         ((171284, 88362, 1), (174916, 95148, 1), (168409, 83049, 1), (170457, 86683, 1), (169247, 84506, 1))),
    Spec("MT-T-USDA-DIN-CHICKPEARICE", "Boiled chickpeas with rice and onion", "حمص مسلوق مع أرز وبصل", ("dinner",),
         ((173757, 93226, 1), (169757, 85462, 1), (170000, 85862, 1), (OIL, 88669, 1)), frozenset({OIL})),
    Spec("MT-T-USDA-DIN-CHKPOTATOSALAD", "Roasted chicken breast with boiled potato, lettuce and tomato",
         "صدر دجاج مشوي مع بطاطا مسلوقة وخس وطماطم", ("dinner",),
         ((171477, 88819, 1), (170440, 86653, 1), (169247, 84506, 1), (170457, 86683, 1), (OIL, 88669, 1)),
         frozenset({OIL})),
    Spec("MT-T-USDA-DIN-EGGPITASALAD", "Hard-boiled eggs with white pita, tomato, cucumber and lettuce",
         "بيض مسلوق مع خبز بيتا أبيض وطماطم وخيار وخس", ("dinner",),
         ((173424, 92500, 2), (174915, 95146, 1), (170457, 86686, 1), (168409, 83049, 1), (169247, 84506, 1))),
    Spec("MT-T-USDA-SNK-LFYOGBANANA", "Plain low-fat yogurt with banana", "لبن زبادي قليل الدسم مع موز", ("snack",),
         ((170886, 87496, 1), (173944, 93513, 1))),
    Spec("MT-T-USDA-SNK-YOGORANGE", "Plain whole-milk yogurt with orange", "لبن زبادي كامل الدسم مع برتقال",
         ("snack",), ((171284, 88364, 1), (169097, 84229, 1))),
    Spec("MT-T-USDA-SNK-PITAYOGURT", "Whole-wheat pita with plain whole-milk yogurt",
         "خبز بيتا أسمر مع لبن زبادي كامل الدسم", ("snack",), ((174916, 95149, 1), (171284, 88364, 1))),
    Spec("MT-T-USDA-SNK-YOGCUCUMBER", "Plain whole-milk yogurt with cucumber", "لبن زبادي كامل الدسم مع خيار",
         ("snack",), ((171284, 88364, 1), (168409, 83049, 1))),
    Spec("MT-T-USDA-SNK-APPLEMILK", "Apple with whole milk", "تفاحة مع حليب كامل الدسم", ("snack",),
         ((171688, 89195, 1), (171265, 88314, 1))),
    # fuller combinations (still one USDA measure per food) so higher targets need less engine scaling
    Spec("MT-T-USDA-DIN-CHKRICECUCUMBER", "Roasted chicken breast with rice, cucumber and olive oil",
         "صدر دجاج مشوي مع أرز وخيار وزيت زيتون", ("dinner",),
         ((171477, 88817, 1), (169757, 85462, 1), (168409, 83049, 1), (OIL, 88669, 1)), frozenset({OIL})),
    Spec("MT-T-USDA-DIN-LENTILPITAOIL", "Boiled lentils with whole-wheat pita and olive oil",
         "عدس مسلوق مع خبز بيتا أسمر وزيت زيتون", ("dinner",),
         ((172421, 90596, 1), (174916, 95148, 1), (OIL, 88667, 1)), frozenset({OIL})),
    Spec("MT-T-USDA-DIN-CHICKPEACHK", "Boiled chickpeas with roasted chicken breast and tomato",
         "حمص مسلوق مع صدر دجاج مشوي وطماطم", ("dinner",),
         ((173757, 93226, 1), (171477, 88819, 1), (170457, 86686, 1))),
    Spec("MT-T-USDA-DIN-EGGPOTATOOIL", "Hard-boiled eggs with boiled potato, lettuce and olive oil",
         "بيض مسلوق مع بطاطا مسلوقة وخس وزيت زيتون", ("dinner",),
         ((173424, 92500, 2), (170440, 86653, 1), (169247, 84506, 1), (OIL, 88667, 1)), frozenset({OIL})),
    Spec("MT-T-USDA-LUN-CHKLENTILPITA", "Roasted chicken breast with boiled lentils and whole-wheat pita",
         "صدر دجاج مشوي مع عدس مسلوق وخبز بيتا أسمر", ("lunch",),
         ((171477, 88819, 1), (172421, 90596, 1), (174916, 95149, 1))),
)


def gram_weights() -> dict[int, tuple[int, float]]:
    """USDA portion_id -> (fdc_id, gram_weight) from the subset."""
    return {p.portion_id: (f.fdc_id, p.gram_weight) for f in subset().foods for p in f.portions}


def provenance() -> dict[str, dict[str, dict]]:
    """template_id -> component_id -> {fdc_id, portion_id, multiplier, gram_weight, measure} (traceability)."""
    s = subset()
    by_id = {p.portion_id: p for f in s.foods for p in f.portions}
    out = {}
    for spec in SPECS:
        out[spec.template_id] = {
            f"c{n}": {"fdc_id": fid, "portion_id": pid, "multiplier": m, "gram_weight": by_id[pid].gram_weight,
                      "measure": f"{by_id[pid].amount:g} {by_id[pid].modifier} {by_id[pid].portion_description}".strip()}
            for n, (fid, pid, m) in enumerate(spec.components, 1)}
    return out


def templates() -> tuple[MealTemplate, ...]:
    g = gram_weights()
    out = []
    for spec in SPECS:
        comps = []
        for n, (fid, pid, m) in enumerate(spec.components, 1):
            food, grams = g[pid]
            if food != fid:
                raise ValueError(f"{spec.template_id}: portion {pid} is not a measure of FDC {fid}")
            comps.append(TemplateComponent(component_id=f"c{n}", food_ref=f"usda_fdc:{fid}",
                                           reference_amount=grams * m, unit="g", scalable=fid not in spec.fixed))
        out.append(MealTemplate(template_id=spec.template_id, version=spec.version, name_en=spec.name_en,
                                name_ar=spec.name_ar, meal_types=spec.meal_types, components=tuple(comps),
                                review=ReviewRecord(status="synthetic_test", reviewed_by="test-gmp-demo-team"),
                                approval="test_only", source="TEST-ONLY demo template; amounts = USDA SR Legacy "
                                                             "household measures (FoodData Central, CC0)",
                                data_use="synthetic_test"))
    return tuple(out)


def registry() -> TemplateRegistry:
    return TemplateRegistry(registry_id="test-usda-demo-templates", version="1.0.0", data_use="synthetic_test",
                            templates=templates())


# ------------------------------------------------------------------------- SYNTHETIC patients and test targets
def _targets(snacks, *, ts_id, daily, per_slot):
    slots = dict(per_slot)
    snack = slots.pop("snack")
    for n in range(1, snacks + 1):
        slots[f"snack_{n}"] = snack
    return fx.targets(snacks, target_set_id=ts_id, daily=daily, per_slot=slots)


TARGETS = {     # SYNTHETIC test targets (made-up numbers, NOT clinical values) - energy kcal, carbohydrate g
    "standard": dict(ts_id="test-demo-standard",
                     daily={"energy_kcal": R(1100, 1750), "carbohydrate_g": R(120, 240)},
                     per_slot={"breakfast": {"energy_kcal": R(170, 350), "carbohydrate_g": R(18, 45)},
                               "lunch": {"energy_kcal": R(320, 560), "carbohydrate_g": R(30, 80)},
                               "dinner": {"energy_kcal": R(260, 520), "carbohydrate_g": R(25, 75)},
                               "snack": {"energy_kcal": R(55, 160), "carbohydrate_g": R(4, 30)}}),
    "lower_carb": dict(ts_id="test-demo-lowcarb",
                       daily={"energy_kcal": R(1000, 1650), "carbohydrate_g": R(90, 175)},
                       per_slot={"breakfast": {"energy_kcal": R(170, 350), "carbohydrate_g": R(15, 35)},
                                 "lunch": {"energy_kcal": R(300, 560), "carbohydrate_g": R(25, 55)},
                                 "dinner": {"energy_kcal": R(250, 520), "carbohydrate_g": R(20, 50)},
                                 "snack": {"energy_kcal": R(50, 160), "carbohydrate_g": R(3, 16)}}),
    "higher_energy": dict(ts_id="test-demo-higher",
                          daily={"energy_kcal": R(1500, 2300), "carbohydrate_g": R(150, 300)},
                          per_slot={"breakfast": {"energy_kcal": R(260, 480), "carbohydrate_g": R(25, 65)},
                                    "lunch": {"energy_kcal": R(420, 720), "carbohydrate_g": R(40, 100)},
                                    "dinner": {"energy_kcal": R(380, 680), "carbohydrate_g": R(35, 95)},
                                    "snack": {"energy_kcal": R(90, 250), "carbohydrate_g": R(8, 40)}}),
}


def _history():
    """SYNTHETIC confirmed meals on the same USDA records: one that fits (kept) and one with too much rice."""
    meal = _cm
    return (meal("rec-demo-brk", "breakfast", [(173424, 100.0), (174915, 28.0), (170457, 123.0)]),
            meal("rec-demo-lun", "lunch", [(171477, 86.0), (169757, 316.0), (169247, 47.0)]))


def _cm(rid, mtype, items):
    from datetime import datetime, timezone
    from dms_ml.meal_plan.contracts import ConfirmedMeal, ConfirmedMealItem
    return ConfirmedMeal(meal_record_id=rid, revision=1, meal_type=mtype,
                         eaten_at=datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc),
                         items=tuple(ConfirmedMealItem(food_ref=f"usda_fdc:{fid}", amount=g, unit="g",
                                                       portion_source="measured") for fid, g in items))


@dataclass(frozen=True)
class Profile:
    """One SYNTHETIC patient (made-up; never a real person)."""
    profile_id: str
    description: str
    targets: str | None = "standard"
    snacks: int = 1
    bundle_kwargs: dict = field(default_factory=dict)
    expect: str = "plan"

    def inputs(self, duration: int) -> dict:
        kw = dict(self.bundle_kwargs)
        kw["target_set"] = _targets(self.snacks, **TARGETS[self.targets]) if self.targets else None
        req = fx.request(duration, request_id=f"test-demo-{self.profile_id}-d{duration:02d}", snacks=self.snacks)
        b = fx.bundle(snacks=self.snacks, **kw)
        return dict(request=req, snapshot=make_snapshot(b, request_id=req.request_id, created_at=fx.NOW),
                    catalogue=catalogue(), registry=registry(), policy=fx.policy())


PROFILES = (
    Profile("a-standard", "SYNTHETIC: standard test targets, no allergies (confirmed none), 1 snack"),
    Profile("b-lower-carb", "SYNTHETIC: lower-carbohydrate test targets", targets="lower_carb"),
    Profile("c-higher-energy", "SYNTHETIC: higher-energy test targets", targets="higher_energy"),
    Profile("d-two-snacks", "SYNTHETIC: standard test targets, 2 snacks", snacks=2),
    Profile("e-meal-history", "SYNTHETIC: measured meal history on the same USDA records",
            bundle_kwargs={"meals": _history()}),
    Profile("f-milk-allergy", "SYNTHETIC: milk allergy - USDA allergen data unreviewed, so every food is excluded "
                              "(fail closed)",
            bundle_kwargs={"allergies": AllergyField(status="provided", allergens=("milk",), source="test")},
            expect="refused"),
    Profile("g-vegetarian", "SYNTHETIC: vegetarian - USDA dietary attributes unknown, so every food is excluded "
                            "(fail closed)", bundle_kwargs={"restrictions": ("vegetarian",)}, expect="refused"),
    Profile("h-no-targets", "SYNTHETIC: no nutrition targets (never defaulted)", targets=None, expect="refused"),
)
DURATIONS = (7, 14, 30, 90)


def subset_json() -> dict:
    return json.loads(SUBSET_PATH.read_text(encoding="utf-8"))
