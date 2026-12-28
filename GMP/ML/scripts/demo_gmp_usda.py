"""ISOLATED ENGINEERING DEMO: GMP meal plans on real USDA SR Legacy ingredients (tests/gmp_usda_demo.py).

    python scripts/demo_gmp_usda.py [--out docs/meal_recommendation/evaluation/gmp_usda_demo_results.md] [--force]

Runs every SYNTHETIC profile for 7 / 14 / 30 / 90 days through the unchanged engine (generate -> independent
validation -> re-validation), prints a summary and writes a results document with sample days. Test mode only:
synthetic targets, test-only templates (USDA household measures), synthetic policy; ingredients NOT reviewed for
allergens or dietary suitability. Nothing here is a recommendation for a real person.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "tests")]

import gmp_usda_demo as demo  # noqa: E402
import meal_plan_fixtures as fx  # noqa: E402
from dms_ml.meal_plan.evaluation import evaluate_case, pairwise_differences  # noqa: E402

LABEL = ("ISOLATED ENGINEERING DEMO - synthetic patients, synthetic test targets, test-only templates whose amounts "
         "are USDA household measures (not recommended servings); ingredients are real USDA FoodData Central SR "
         "Legacy records (CC0) NOT reviewed for allergens or dietary suitability. Not clinical output.")


def day_text(plan, index, names) -> list[str]:
    d = plan.days[index]
    out = [f"**Day {d.day_index} ({d.date})** - total {d.totals['energy_kcal'].lower:g} kcal, "
           f"{d.totals['carbohydrate_g'].lower:g} g carbohydrate"]
    for s in d.slots:
        m = s.meal
        tag = m.origin + (f" ({m.change.kind}: {m.change.from_amount:g} -> {m.change.to_amount:g} g, fixes "
                          f"{', '.join(m.change.fixes)})" if m.change else "")
        items = "; ".join(f"{names[i.food_ref]} {i.amount:g} g" for i in m.items)
        name = next((t.name_en for t in demo.templates() if m.template and t.template_id == m.template.template_id),
                    "patient's own meal")
        out.append(f"- {s.slot_id}: *{name}* [{tag}] - {items} = {m.totals['energy_kcal'].lower:g} kcal, "
                   f"{m.totals['carbohydrate_g'].lower:g} g carb")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=REPO / "docs" / "meal_recommendation" / "evaluation" /
                    "gmp_usda_demo_results.md")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    names = {r: f.name_en for r, f in demo.catalogue().foods.items()}
    rows, plans30, samples = [], {}, {}
    for p in demo.PROFILES:
        for d in demo.DURATIONS:
            r = evaluate_case(p.inputs(d), now=fx.NOW)
            if r["outcome"] == "plan":
                s = r["soft"]
                carbs = [day.totals["carbohydrate_g"].lower for day in r["plan"].days]
                kcal = [day.totals["energy_kcal"].lower for day in r["plan"].days]
                rows.append(f"| {p.profile_id} | {d} | plan | {r['hard']['violations']} | {r['deterministic']} | "
                            f"{s['origins']} | {s['variety']['distinct_meals_used']} | "
                            f"{min(kcal):g}-{max(kcal):g} | {min(carbs):g}-{max(carbs):g} | "
                            f"{r['search']['steps']} | {r['elapsed_s']} |")
                if d == 30:
                    plans30[p.profile_id] = r["plan"]
                if d == 7:
                    samples[p.profile_id] = r["plan"]
            else:
                rows.append(f"| {p.profile_id} | {d} | refused: {', '.join(r['refusal_codes'])} "
                            f"({', '.join(x or '' for x in r['refusal_fields'])}) | - | {r['deterministic']} | - | - | "
                            f"- | - | - | {r['elapsed_s']} |")
    diffs = pairwise_differences(plans30)
    lines = ["# GMP isolated demo on real USDA ingredients - results", "", f"> {LABEL}", "",
             "Profiles (all SYNTHETIC): " + "; ".join(f"`{p.profile_id}` {p.description}" for p in demo.PROFILES), "",
             "| profile | days | outcome | hard violations | deterministic | origins | distinct meals | "
             "daily kcal (min-max) | daily carb g (min-max) | search steps | time s |",
             "|---|---|---|---|---|---|---|---|---|---|---|", *rows, "",
             "## How different the 30-day plans are (pairs of profiles)", "",
             "| pair | meal Jaccard distance | food Jaccard distance | identical slot-days |", "|---|---|---|---|",
             *[f"| {k} | {v['meal_jaccard_distance']} | {v['food_jaccard_distance']} | "
               f"{v['identical_slot_day_share']} |" for k, v in diffs.items()], "",
             "## Sample days (7-day plans)", ""]
    for pid in ("a-standard", "b-lower-carb", "c-higher-energy", "e-meal-history"):
        lines += [f"### {pid}", "", *day_text(samples[pid], 0, names), "", *day_text(samples[pid], 1, names), ""]
    text = "\n".join(lines) + "\n"
    print("\n".join(rows))
    if a.out.exists() and not a.force:
        print(f"{a.out} exists - not overwritten (use --force)")
        return 0
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(text, encoding="utf-8")
    print(f"written: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
