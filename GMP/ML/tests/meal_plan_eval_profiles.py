"""SYNTHETIC EVALUATION PROFILES for the GMP meal-plan engine (Phase 8). ENGINEERING EVALUATION ONLY.

Every patient, target, template, substitution and policy here is MADE UP. Nothing is a clinical target, a real
patient, an approved template or an approved policy. Everything is labelled synthetic_test (documents), ``test-``
(people) and ``synthetic_test:`` (foods), exactly like tests/meal_plan_fixtures.py, so none of it can be mixed with
production data (the engine refuses mixed data uses).

Two template libraries:
  * FIXTURE  - the 13 templates of meal_plan_fixtures.py (3 per main meal, 4 snacks);
  * EXTENDED - FIXTURE + 16 more SYNTHETIC templates made from the same synthetic foods, to see how the engine uses a
    larger library over 30 / 90 days.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import meal_plan_fixtures as fx
from dms_ml.meal_plan.contracts import AllergyField, make_snapshot

R = fx.R
_t = fx._t

EXTRA_TEMPLATES = (          # SYNTHETIC test-only templates (made-up combinations of the synthetic foods)
    _t("MT-T-BRK-CHEESE", ["breakfast"], [("BREAD_WG", 60), ("CHEESE", 30), ("SALAD", 80)]),
    _t("MT-T-BRK-LEN", ["breakfast"], [("LENTILS", 150), ("BREAD_WG", 40), ("SALAD", 50)]),
    _t("MT-T-BRK-FRUIT", ["breakfast"], [("YOGURT", 200), ("APPLE", 100), ("NUTS", 10)]),
    _t("MT-T-BRK-EGGHUM", ["breakfast"], [("EGG", 100), ("HUMMUS", 40), ("BREAD_WG", 40)]),
    _t("MT-T-LUN-CHKBREAD", ["lunch"], [("CHICKEN", 150), ("BREAD_WG", 60), ("SALAD", 150)]),
    _t("MT-T-LUN-FISHBROWN", ["lunch"], [("FISH", 150), ("RICE_BROWN", 150), ("SALAD", 100)]),
    _t("MT-T-LUN-HUM", ["lunch"], [("HUMMUS", 100), ("BREAD_WG", 80), ("SALAD", 150)]),
    _t("MT-T-LUN-EGGRICE", ["lunch"], [("EGG", 100), ("RICE_BROWN", 150), ("SALAD", 100)]),
    _t("MT-T-DIN-FISHLEN", ["dinner"], [("FISH", 120), ("LENTILS", 100), ("SALAD", 100)]),
    _t("MT-T-DIN-HUM", ["dinner"], [("HUMMUS", 80), ("BREAD_WG", 60), ("SALAD", 100)]),
    _t("MT-T-DIN-CHKBROWN", ["dinner"], [("CHICKEN", 120), ("RICE_BROWN", 120), ("SALAD", 150)]),
    _t("MT-T-DIN-LENSALAD", ["dinner"], [("LENTILS", 200), ("SALAD", 150)]),
    _t("MT-T-SNK-HUM", ["snack"], [("HUMMUS", 40), ("SALAD", 80)]),
    _t("MT-T-SNK-CHEESEAPPLE", ["snack"], [("CHEESE", 20), ("APPLE", 100)]),
    _t("MT-T-SNK-YOGNUTS", ["snack"], [("YOGURT", 100), ("NUTS", 10)]),
    _t("MT-T-SNK-BREAD", ["snack"], [("BREAD_WG", 30), ("CHEESE", 15)]),
)
LIBRARIES = {"fixture": fx.TEMPLATES, "extended": fx.TEMPLATES + EXTRA_TEMPLATES}


def _lower_carb_targets(snacks: int):
    """SYNTHETIC lower-carbohydrate target set (made-up numbers, NOT a clinical recommendation)."""
    per_slot = {"breakfast": {"energy_kcal": R(250, 450), "carbohydrate_g": R(15, 40)},
                "lunch": {"energy_kcal": R(350, 650), "carbohydrate_g": R(25, 55)},
                "dinner": {"energy_kcal": R(280, 600), "carbohydrate_g": R(15, 45), "fiber_g": R(5, None)}}
    for n in range(1, snacks + 1):
        per_slot[f"snack_{n}"] = {"energy_kcal": R(60, 250), "carbohydrate_g": R(5, 25)}
    return fx.targets(snacks, target_set_id="test-targets-lowcarb", per_slot=per_slot,
                      daily={"energy_kcal": R(1100, 1900 + 250 * (snacks - 1)),
                             "carbohydrate_g": R(80, 160 + 25 * (snacks - 1))})


def _higher_energy_targets(snacks: int):
    """SYNTHETIC higher-energy target set (made-up numbers, NOT a clinical recommendation)."""
    per_slot = {"breakfast": {"energy_kcal": R(380, 600), "carbohydrate_g": R(30, 70)},
                "lunch": {"energy_kcal": R(500, 800), "carbohydrate_g": R(40, 90)},
                "dinner": {"energy_kcal": R(420, 750), "carbohydrate_g": R(30, 80), "fiber_g": R(5, None)}}
    for n in range(1, snacks + 1):
        per_slot[f"snack_{n}"] = {"energy_kcal": R(100, 300), "carbohydrate_g": R(5, 40)}
    return fx.targets(snacks, target_set_id="test-targets-higher", per_slot=per_slot,
                      daily={"energy_kcal": R(1500, 2400 + 300 * (snacks - 1)),
                             "carbohydrate_g": R(120, 280 + 40 * (snacks - 1))})


def _history():
    """SYNTHETIC confirmed meals: one that fits (kept), one with too much rice (portion adjustment), one with white
    bread and too little fibre (substitution), one that nothing small can fix (not preservable)."""
    return (
        fx.cmeal("rec-eval-brk-fits", "breakfast", [("EGG", 100), ("BREAD_WG", 60), ("SALAD", 80)], day=12),
        fx.cmeal("rec-eval-lun-rice", "lunch", [("CHICKEN", 120), ("RICE_WHITE", 300), ("SALAD", 100)], day=13),
        fx.cmeal("rec-eval-din-white", "dinner", [("CHICKEN", 100), ("BREAD_WHITE", 80)], day=14),
        fx.cmeal("rec-eval-snk-dates", "snack", [("DATES", 150)], day=15),
    )


@dataclass(frozen=True)
class Profile:
    """One SYNTHETIC patient scenario."""
    profile_id: str
    description: str
    snacks: int = 1
    bundle_kwargs: dict = field(default_factory=dict)
    targets: object = "default"            # "default" (fixture targets) or a callable snacks -> TargetSet
    expect: str = "plan"                    # "plan" or "refused" (safe refusal expected)

    def inputs(self, duration: int, library: str = "extended") -> dict:
        kw = dict(self.bundle_kwargs)
        if callable(self.targets):
            kw["target_set"] = self.targets(self.snacks)
        req = fx.request(duration, request_id=f"test-eval-{self.profile_id}-d{duration:02d}", snacks=self.snacks)
        b = fx.bundle(snacks=self.snacks, **kw)
        snap = make_snapshot(b, request_id=req.request_id, created_at=fx.NOW)
        return dict(request=req, snapshot=snap, catalogue=fx.catalogue(),
                    registry=fx.registry(templates=LIBRARIES[library]), policy=fx.policy())


PROFILES = (
    Profile("p01-baseline", "fixture targets, no restrictions, no meal history, 1 snack"),
    Profile("p02-lowcarb", "SYNTHETIC lower-carbohydrate targets", targets=_lower_carb_targets),
    Profile("p03-higher-energy", "SYNTHETIC higher-energy targets", targets=_higher_energy_targets),
    Profile("p04-vegetarian", "dietary restriction: vegetarian", bundle_kwargs={"restrictions": ("vegetarian",)}),
    Profile("p05-allergy-milk-egg", "allergies: milk and eggs (synthetic allergen data)",
            bundle_kwargs={"allergies": AllergyField(status="provided", allergens=("milk", "eggs"),
                                                     source="test")}),
    Profile("p06-history", "meal history: keep / portion change / substitution / not preservable",
            bundle_kwargs={"meals": _history()}),
    Profile("p07-two-snacks", "meal slots: 3 meals + 2 snacks", snacks=2),
    Profile("p08-allergies-unknown", "allergy information not collected (must refuse safely)",
            bundle_kwargs={"allergies": AllergyField(status="not_collected")}, expect="refused"),
    Profile("p09-no-targets", "no nutrition targets (must refuse; never defaulted)",
            bundle_kwargs={"target_set": None}, expect="refused"),
    Profile("p10-contradictory", "contradictory targets (daily minimum above the sum of slot maxima)",
            targets=lambda snacks: fx.targets(snacks, daily={"energy_kcal": R(5000, None),
                                                             "carbohydrate_g": R(100, 220)}),
            expect="refused"),
)
DURATIONS = (7, 14, 30, 90)
