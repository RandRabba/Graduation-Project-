"""Repeatable engineering evaluation of the GMP meal-plan engine (Phase 8) on SYNTHETIC profiles.

    python scripts/evaluate_meal_plans.py [--library extended|fixture] [--durations 7 14 30 90]
                                          [--json OUT.json] [--engine-root PATH]

Every input is a labelled SYNTHETIC test fixture (tests/meal_plan_eval_profiles.py). The results describe engine
behaviour on made-up data only: they are NOT clinical results and do NOT mean the engine is ready for production
(production generation stays refused until real approvals exist).

--engine-root runs the same evaluation against another copy of the dms_ml package (e.g. an older engine extracted
from a backup) to compare before / after on identical inputs. Writes nothing unless --json is given.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _load(engine_root: Path):
    sys.path.insert(0, str(REPO / "tests"))
    sys.path.insert(0, str(engine_root))
    import dms_ml.meal_plan.generator as generator  # noqa: E402  (from engine_root)
    try:
        import dms_ml.meal_plan.evaluation as evaluation
    except ModuleNotFoundError:                     # older engine: use this repository's measurement code
        spec = importlib.util.spec_from_file_location("dms_ml.meal_plan.evaluation",
                                                      REPO / "dms_ml" / "meal_plan" / "evaluation.py")
        evaluation = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = evaluation
        spec.loader.exec_module(evaluation)
    import meal_plan_eval_profiles as profiles
    import meal_plan_fixtures as fx
    return generator, evaluation, profiles, fx


def run(engine_root: Path, library: str, durations: list[int]) -> dict:
    generator, evaluation, profiles, fx = _load(engine_root)
    results, plans = [], {d: {} for d in durations}
    for p in profiles.PROFILES:
        for d in durations:
            r = evaluation.evaluate_case(p.inputs(d, library), now=fx.NOW, generate=generator.generate_meal_plan)
            plan = r.pop("plan", None)
            if plan is not None:
                plans[d][p.profile_id] = plan
            r.update(profile=p.profile_id, duration=d, expected=p.expect,
                     as_expected=(r["outcome"] == p.expect))
            results.append(r)
    differences = {d: evaluation.pairwise_differences(plans[d]) for d in durations}
    return {"engine_version": getattr(generator, "ENGINE_VERSION", "?"), "library": library,
            "label": "SYNTHETIC ENGINEERING EVALUATION - not clinical, not production", "cases": results,
            "profile_differences": differences}


def summary(report: dict) -> str:
    lines = [f"# GMP engine {report['engine_version']} - library {report['library']} ({report['label']})", "",
             "| profile | days | outcome | violations | det. | steps | backtracks | time s | kept/mod/new |"
             " distinct meals | max slot share | same next day | distinct foods | top food share |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in report["cases"]:
        s = c.get("search") or {}
        if c["outcome"] != "plan":
            lines.append(f"| {c['profile']} | {c['duration']} | refused: {','.join(c['refusal_codes'])} | - | "
                         f"{c['deterministic']} | {s.get('steps', '-')} | {s.get('backtracks', '-')} | "
                         f"{c['elapsed_s']} | - | - | - | - | - | - |")
            continue
        soft, hard = c["soft"], c["hard"]
        o = soft["origins"]
        per = soft["variety"]["per_slot"].values()
        lines.append(
            f"| {c['profile']} | {c['duration']} | plan | {hard['violations']} | {c['deterministic']} | "
            f"{s.get('steps', '-')} | {s.get('backtracks', '-')} | {c['elapsed_s']} | "
            f"{o.get('preserved', 0)}/{o.get('modified', 0)}/{o.get('new', 0)} | "
            f"{soft['variety']['distinct_meals_used']} | {max(x['largest_share_of_days'] for x in per)} | "
            f"{sum(x['same_meal_next_day'] for x in per)} | {soft['ingredients']['distinct_foods']} | "
            f"{soft['ingredients']['largest_share_of_days_with_one_food']} |")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--library", choices=("extended", "fixture"), default="extended")
    ap.add_argument("--durations", type=int, nargs="+", default=[7, 14, 30, 90])
    ap.add_argument("--json", type=Path)
    ap.add_argument("--engine-root", type=Path, default=REPO)
    a = ap.parse_args(argv)
    report = run(a.engine_root.resolve(), a.library, a.durations)
    print(summary(report))
    if a.json:
        a.json.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    bad = [c for c in report["cases"] if not c["as_expected"] or not c["deterministic"]
           or (c["outcome"] == "plan" and c["hard"]["violations"])]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
