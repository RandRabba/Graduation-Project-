"""Slot options, ranking, single-day search and multi-day generation.

Ranking inside a slot (deterministic, after the hard filters):
  1. origin: preserved < modified < new         (meal preservation is never overridden by a preference)
  2. change size of a PATIENT meal (smaller first): kept < smallest portion adjustment < ... < substitution
  2a. (engine 1.3.0, MAIN meals only) a NEW meal used on the PREVIOUS day ranks after the other new meals
     ("avoid yesterday"). A preference only: the meal stays allowed, so a repeat is still chosen when no
     alternative fits; preserved / modified patient meals are unaffected (origin ranks first)
  3. familiarity of a new template (foods the patient already ate, more first)
  4. recent use: uses of the same meal in the current variety window, fewer first; then the day it was last used,
     earlier first (spreads the plan over the allowed meals; a preference only - it never excludes a meal)
  5. portion distance of a NEW meal from its template reference (closer first). For a new meal this is a portion
     preference, not a change to the patient's meal, so it ranks after recent use (engine < 1.2.0 ranked it before
     recent use: templates needing a permitted scaled portion were then never used while reference-portion
     templates were still allowed)
  6. rotation key sha256(seed | day | slot | option)   (deterministic variety across days)
  7. option key                                          (stable tie-break)
Variety: an option (template, or confirmed meal) may be used at most ``max_uses_in_window`` times in any
``window_days`` consecutive days (the same day included).
Within a day (engine 1.3.0): when the search fills a slot, an option ALREADY PLACED IN AN EARLIER SLOT OF THE SAME
DAY ranks after the others of the same origin (e.g. snack_2 prefers a snack different from snack_1). A preference
only: it never removes an option, so a day that was feasible stays feasible and a single eligible snack can still
fill both snack slots. Main slots draw from separate meal types, so this only matters for slots sharing options.

Candidates per slot: preserved / modified confirmed meals (preservation.py) and, for each usable template, up to
``max_candidates_per_slot`` PERMITTED portion variants that meet the slot targets (portions.fit_template_variants),
closest to the template's reference portion first - so the day search can balance the DAILY targets with a
different permitted portion instead of refusing.

Single day: depth-first search over the slots in configuration order. Partial sums prune on the daily maxima and on
the reachable daily minima (exact targeted nutrients only). Complete assignments that meet every daily range are
produced in ranking order (a generator), best first. Every ranked candidate is considered (engine < 1.2.0 stopped
after max_candidates_per_slot x 4 candidates per slot and could refuse a feasible plan as "no combination").

Multi-day: days are built in date order. If no valid day exists for day d given the earlier choices (typically the
variety rule), the search BACKTRACKS to day d-1's next-best valid assignment, and so on. A plan is returned only when
every day is complete; otherwise the WHOLE request is refused (no partial plan). The step limit
(policy.max_search_steps) bounds the total work across all days and turns an intractable search into a refusal.

No-good cache: whether days d..N can be completed depends only on d and the meals used in the window_days - 1 days
before d (the variety state); slot options, targets and ranking do not depend on anything else. A state proven
impossible is therefore remembered and not searched again. This removes repeated work only - it never removes a
solution.

Feasibility pre-check - proof that it is a NECESSARY condition (it never refuses a feasible plan): take any W =
min(window_days, duration) consecutive plan days (they exist because W <= duration). Every valid plan fills each slot
of a group G on each of those W days, i.e. W x |G| placements, each with an option of one of G's slots. A meal (one
variety key) is used at most `cap` times in any window of window_days >= W days, so at most `cap` times in these W
days, whichever slots of G use it (overlapping slots share ONE count - the same rule the search and validator V22
apply). Hence W x |G| <= |distinct variety keys of G| x cap. If the inequality fails no valid plan exists.
tests/test_meal_plan_evaluation.py checks this against exhaustive enumeration of small instances.
"""
from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field

from .arithmetic import dec
from .catalogue import FoodCatalogue
from .contracts import GenerationRequest, PatientDataBundle, RefusalReason, TargetSet, TemplateRef
from .policy import GenerationPolicy
from .portions import MealOption, fit_template_variants
from .preservation import preservation_options
from .restrictions import FoodFilter
from .templates import TemplateRegistry, fits_slot, template_problems


class SearchLimit(Exception):
    pass


@dataclass
class BuildResult:
    days: list[dict[str, MealOption]] | None
    refusal: RefusalReason | None
    exclusions: Counter
    examples: dict


def _note(exclusions: Counter, examples: dict, code: str, example: str):
    exclusions[code] += 1
    ex = examples.setdefault(code, [])
    if len(ex) < 5 and example not in ex:
        ex.append(example)


def slot_options(request: GenerationRequest, targets: TargetSet, bundle: PatientDataBundle, *,
                 catalogue: FoodCatalogue, registry: TemplateRegistry, policy: GenerationPolicy,
                 food_filter: FoodFilter, exclusions: Counter, examples: dict,
                 usable_meal_ids: frozenset[str] | None = None) -> dict[str, list[MealOption]]:
    eaten = {it.food_ref for m in bundle.confirmed_meals.items for it in m.items
             if usable_meal_ids is None or m.meal_record_id in usable_meal_ids}
    options: dict[str, list[MealOption]] = {}
    for slot in request.slot_configuration.slots:
        ranges = targets.per_slot[slot.slot_id]
        opts = preservation_options(bundle.confirmed_meals.items, slot.meal_type, ranges, catalogue=catalogue,
                                    food_filter=food_filter, registry=registry, policy=policy,
                                    exclusions=exclusions, usable_ids=usable_meal_ids)
        for t in registry.usable_templates():
            if not fits_slot(t, slot):            # meal type, and the slot's category when both carry one
                continue
            problems = template_problems(t, catalogue)
            if problems:
                _note(exclusions, examples, "template_inconsistent_with_catalogue", t.template_id)
                continue
            blocked = next((food_filter.reason(c.food_ref) for c in t.components
                            if food_filter.reason(c.food_ref)), None)
            if blocked:
                _note(exclusions, examples, f"template_{blocked}", t.template_id)
                continue
            variants = fit_template_variants(t, ranges, policy.portion, catalogue,
                                             limit=policy.max_candidates_per_slot)
            if not variants:
                _note(exclusions, examples, "template_cannot_meet_slot_targets", f"{t.template_id}@{slot.slot_id}")
                continue
            fam = sum(1 for c in t.components if c.food_ref in eaten)
            seen_amounts = set()
            for scale, items, nuts, totals in variants:
                amounts = tuple(i.amount for i in items)
                if amounts in seen_amounts:              # two scales rounding to the same portion: one candidate
                    continue
                seen_amounts.add(amounts)
                opts.append(MealOption(key=f"T:{t.template_id}@{scale.normalize()}",
                                       variety_key=f"template:{t.template_id}", origin="new", items=items,
                                       item_nutrients=nuts, totals=totals,
                                       template=TemplateRef(template_id=t.template_id, version=t.version),
                                       familiarity=fam, change_size=float(abs(scale - 1))))
        options[slot.slot_id] = opts
    return options


def _rotation(seed: str, day: int, slot: str, key: str) -> str:
    return hashlib.sha256(f"{seed}|{day}|{slot}|{key}".encode()).hexdigest()


def _rank(opts: list[MealOption], seed: str, day: int, slot: str, recent: Counter | None = None,
          last_used: dict[str, int] | None = None) -> list[MealOption]:
    recent = recent or Counter()
    last_used = last_used or {}
    def key(o: MealOption):
        new = o.origin == "new"
        return (o.origin_rank, 0.0 if new else o.change_size, -o.familiarity, recent[o.variety_key],
                last_used.get(o.variety_key, 0), o.change_size if new else 0.0, _rotation(seed, day, slot, o.key),
                o.key)
    return sorted(opts, key=key)


@dataclass
class SearchStats:
    """Engineering counters of one build_days call (not part of the plan)."""
    steps: int = 0
    backtracks: int = 0
    nogood_hits: int = 0
    deepest_day: int = 0
    prechecked_groups: list[str] = field(default_factory=list)


def build_days(request: GenerationRequest, targets: TargetSet, options: dict[str, list[MealOption]], *,
               policy: GenerationPolicy, seed: str, stats: SearchStats | None = None
               ) -> tuple[list[dict[str, MealOption]] | None, RefusalReason | None]:
    stats = stats if stats is not None else SearchStats()
    slots = request.slot_configuration.slot_ids
    for sid in slots:
        if not options[sid]:
            return None, RefusalReason(code="no_candidate_for_slot", field=f"slot.{sid}",
                                       detail=f"no allowed meal meets the targets of slot {sid}")
    daily = targets.daily
    exact_keys = [k for k in daily]
    # largest contribution each slot can make (for the reachable-minimum prune)
    slot_max = {sid: {k: max(dec(o.totals[k].lower) for o in options[sid]) for k in exact_keys} for sid in slots}
    window, cap = policy.variety.window_days, policy.variety.max_uses_in_window
    # Necessary condition (no search needed): within any `window` consecutive days a slot needs one meal per day and
    # each distinct meal may be used at most `cap` times, so distinct_meals x cap >= min(window, duration).
    # The same holds for any GROUP of slots sharing meals (a meal counts against one limit whichever slot uses it):
    # |distinct meals of the group| x cap >= span x |group|. Checked per slot, per meal type and for the whole day.
    span = min(window, request.duration_days)
    main_slots = [spec.slot_id for spec in request.slot_configuration.slots if spec.meal_type != "snack"]
    by_type: dict[str, list[str]] = {}
    for spec in request.slot_configuration.slots:
        by_type.setdefault(spec.meal_type, []).append(spec.slot_id)
    groups = [[sid] for sid in slots] + [g for g in by_type.values() if len(g) > 1] + [list(slots)]
    for group in groups:
        stats.prechecked_groups.append("+".join(group))
        distinct = len({o.variety_key for sid in group for o in options[sid]})
        if distinct * cap < span * len(group):
            where = group[0] if len(group) == 1 else "+".join(group)
            return None, RefusalReason(code="no_valid_day", field=f"slot.{where}"[:80],
                                       detail=f"slot(s) {where} have {distinct} distinct allowed meal(s); the variety "
                                              f"rule allows each at most {cap} time(s) in {window} days, so "
                                              f"{span} consecutive day(s) x {len(group)} slot(s) cannot be filled")

    def day_solutions(day: int, history: list[list[str]]):
        """Valid assignments for ``day`` given the earlier days, best-ranked first (lazily)."""
        recent = Counter(k for d in history[-(window - 1):] for k in d) if window > 1 else Counter()
        last_used = {k: n for n, d in enumerate(history, start=1) for k in d}
        ranked = {sid: _rank(options[sid], seed, day, sid, recent, last_used) for sid in slots}
        # 1.3.0 "avoid yesterday" (main meals, new meals only): stable re-sort, so every other ranking key keeps its
        # order (origin first: the patient's own meals are never demoted).
        yesterday = set(history[-1]) if history else set()
        for sid in main_slots:
            ranked[sid] = sorted(ranked[sid], key=lambda o: (o.origin_rank,
                                                             o.origin == "new" and o.variety_key in yesterday))
        chosen: dict[str, MealOption] = {}
        used: Counter = Counter()

        def dfs(i: int, sums: dict):
            stats.steps += 1
            if stats.steps > policy.max_search_steps:
                raise SearchLimit
            if i == len(slots):
                if all(daily[k].contains(float(sums[k])) for k in exact_keys):
                    yield dict(chosen)
                return
            sid = slots[i]
            # 1.3.0 within-day variety: an option already placed today moves behind the others of its origin
            # (stable sort; no option is removed). With nothing placed yet the order is unchanged.
            order = sorted(ranked[sid], key=lambda o: (o.origin_rank, used[o.variety_key] > 0)) if used else ranked[sid]
            for opt in order:
                if recent[opt.variety_key] + used[opt.variety_key] >= cap:
                    continue
                new = {k: sums[k] + dec(opt.totals[k].lower) for k in exact_keys}
                if any(daily[k].maximum is not None and new[k] > dec(daily[k].maximum) for k in exact_keys):
                    continue
                rest = slots[i + 1:]
                if any(daily[k].minimum is not None and
                       new[k] + sum((slot_max[s][k] for s in rest), dec(0)) < dec(daily[k].minimum)
                       for k in exact_keys):
                    continue
                chosen[sid] = opt
                used[opt.variety_key] += 1
                yield from dfs(i + 1, new)
                used[opt.variety_key] -= 1
                del chosen[sid]
        yield from dfs(0, {k: dec(0) for k in exact_keys})

    plan: list[dict[str, MealOption]] = []
    history: list[list[str]] = []
    stats.deepest_day = 1
    impossible: set = set()                               # (day, variety state) proven not completable

    def place(day: int) -> bool:
        if day > request.duration_days:
            return True
        stats.deepest_day = max(stats.deepest_day, day)
        window_state = tuple(tuple(sorted(d)) for d in history[-(window - 1):]) if window > 1 else ()
        state = (day, window_state)
        if state in impossible:
            stats.nogood_hits += 1
            return False
        for solution in day_solutions(day, history):
            plan.append(solution)
            history.append([solution[s].variety_key for s in slots])
            if place(day + 1):
                return True
            plan.pop()
            history.pop()                                 # backtrack: try this day's next-best assignment
            stats.backtracks += 1
        impossible.add(state)
        return False

    try:
        ok = place(1)
    except SearchLimit:
        return None, RefusalReason(code="search_limit_reached", field=f"day.{stats.deepest_day}",
                                   detail=f"the search limit was reached (furthest day reached: "
                                          f"{stats.deepest_day})")
    if not ok:
        deepest = [stats.deepest_day]
        return None, RefusalReason(code="no_valid_day", field=f"day.{deepest[0]}",
                                   detail=f"no combination of allowed meals meets the daily targets on day "
                                          f"{deepest[0]} within the variety rules, even after revisiting "
                                          f"earlier days")
    return plan, None
