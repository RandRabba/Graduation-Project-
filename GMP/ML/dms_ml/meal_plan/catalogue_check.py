"""INDEPENDENT CATALOGUE CHECKER (food catalogue Phase 2). It never trusts the builder (catalogue_publish.py is not
imported) and never approves anything: it re-derives every published item from the RAW source records, the reviews
and the definitions, and lists every problem (empty list = the published catalogue is consistent).

    problems = check_published(catalogue, registry, source, reviews, definitions, reviewers=None)

Checks
  C1  every published food is a source record with exactly one APPROVED review for its current source hash
  C2  its basis is unambiguous or decided "confirmed_as_stored"; basis unit g / ml; servings defined in that unit
  C3  its 5 engine nutrients equal the RAW source values / states (recomputed here from raw(), not from the layer)
  C4  allergens reviewed for all 14 codes and listed fail-closed; dietary attributes reviewed and copied exactly
  C5  nutrition review accepted, every medium / high flag accepted, needs_manual_review explicitly accepted,
      no_nutrient_data never published; energy + carbohydrate reported
  C6  every published template comes from ONE approved definition of the same data use
  C7  each component references a published food, has a documented quantity, a unit equal to the food basis unit,
      and the template amount equals the documented per-serving amount (Fraction arithmetic)
  C8  no food appears twice in a template; an analysed dish is not combined with ingredient components; nothing
      unlinked; serving complete
  C9  every decision is by a permitted reviewer (registered for production, "test-" for synthetic data)
  C10 every published substitution is usable and connects two published foods; approved ones name a reviewer
"""
from __future__ import annotations

from fractions import Fraction

from .catalogue_review import ALLERGEN_CODES, FoodReview, reviewer_problem
from .contracts import DIETARY_RESTRICTIONS, NUTRIENT_KEYS


def _raw_engine_value(raw: dict, key: str):
    """(state, value, limit) of an engine nutrient straight from the raw source record."""
    value = raw.get("nutrients", {}).get(key)
    ann = raw.get("nutrient_annotations", {}).get(key)
    if value is not None:
        return "reported", float(value), None
    if ann:
        if ann["status"] == "below_limit" and ann.get("limit") is None:
            return "not_reported", None, None
        return ann["status"], None, ann.get("limit")
    return "not_reported", None, None


def _decisions(review: FoodReview):
    for d in (review.basis.record, review.allergens.record, review.dietary.record, review.nutrition.record,
              review.reviewed, review.approved, *(s.record for s in review.servings)):
        if d is not None:
            yield d.decided_by


def _raw_facts(rec) -> dict:
    """The raw facts the checker recomputes, read from the record's ORIGINAL published form: the BFCT layout, or a
    USDA Foundation record (catalogue_source_usda.UsdaFoodRecord: raw_basis / raw_engine_value read raw())."""
    if getattr(rec, "source", "bahrain_fct") == "usda_fdc":
        amount, unit, printed = rec.raw_basis()
        return {"printed": (printed or "").lower(), "unit": unit, "amount": amount, "status": rec.data_status,
                "flags": list(rec.quality_flags), "engine": rec.raw_engine_value}
    raw = rec.raw()
    return {"printed": (raw["nutritional_basis"].get("as_printed") or "").lower(),
            "unit": raw["nutritional_basis"]["unit"], "amount": float(raw["nutritional_basis"]["amount"]),
            "status": raw["source_information"]["data_status"],
            "flags": [f"{q['severity']}:{q['code']}:{q.get('nutrient')}" for q in raw.get("quality_flags", [])],
            "engine": lambda key: _raw_engine_value(raw, key)}


def check_published(catalogue, registry, source: dict, reviews: list, definitions: list, *,
                    reviewers: dict | None = None) -> list[str]:
    p: list[str] = []
    if catalogue is None:
        if registry is not None and (registry.templates or registry.substitutions):
            p.append("C6 templates or substitutions published without a catalogue")
        return p
    use = catalogue.data_use
    by_ref: dict[str, list] = {}
    for r in reviews:
        by_ref.setdefault(r.food_ref, []).append(r)

    for ref, food in catalogue.foods.items():
        rec = source.get(ref)
        rs = by_ref.get(ref, [])
        if rec is None:
            p.append(f"C1 {ref}: not a source record")
            continue
        if len(rs) != 1 or rs[0].status != "approved" or rs[0].data_use != use:
            p.append(f"C1 {ref}: needs exactly one approved review of this data use")
            continue
        rv = rs[0]
        if rv.source_record_sha256 != rec.record_sha256:
            p.append(f"C1 {ref}: the source changed since the review")
        facts = _raw_facts(rec)
        printed = facts["printed"]
        if ("ml" in printed and facts["unit"] == "g") and rv.basis.decision != "confirmed_as_stored":
            p.append(f"C2 {ref}: ambiguous basis not decided")
        if rv.basis.decision == "rejected" or facts["unit"] not in ("g", "ml"):
            p.append(f"C2 {ref}: basis rejected or unsupported")
        if not rv.servings or any(s.unit != facts["unit"] for s in rv.servings):
            p.append(f"C2 {ref}: serving missing or not in the basis unit")
        if food.basis_unit != facts["unit"] or food.basis_amount != facts["amount"]:
            p.append(f"C2 {ref}: published basis differs from the source")
        for key in NUTRIENT_KEYS:
            state, value, limit = facts["engine"](key)
            n = food.nutrients[key]
            if (n.state, n.value, n.limit) != (state, value, limit):
                p.append(f"C3 {ref} {key}: published {n.state}/{n.value} != source {state}/{value}")
            if hasattr(rec, "raw_engine_source"):           # USDA: D7 source attribution / value basis copied exactly
                src = rec.raw_engine_source(key)
                got = (food.nutrient_sources or {}).get(key)
                want = None if src is None else (src[0], src[1], src[2])
                have = None if got is None else (got.source_nutrient, got.derivation_code, got.basis)
                if want != have:
                    p.append(f"C3 {ref} {key}: published source attribution {have} != source {want}")
        if rv.allergens.status != "reviewed" or set(rv.allergens.values) != set(ALLERGEN_CODES):
            p.append(f"C4 {ref}: allergens not reviewed")
        else:
            expected = {c for c, v in rv.allergens.values.items() if v != "does_not_contain"}
            if set(food.contains_allergens) != expected or food.allergen_data != "reviewed":
                p.append(f"C4 {ref}: published allergens differ from the review (fail closed)")
        if rv.dietary.status != "reviewed" or any(food.dietary_attributes[r] != rv.dietary.attributes.get(r)
                                                  for r in DIETARY_RESTRICTIONS):
            p.append(f"C4 {ref}: dietary attributes not reviewed or not copied exactly")
        status = facts["status"]
        if rv.nutrition.status != "accepted" or status == "no_nutrient_data" or \
                (status == "needs_manual_review" and not rv.nutrition.accept_review_status):
            p.append(f"C5 {ref}: nutritional data not accepted")
        for flag in facts["flags"]:
            if flag.split(":")[0] in ("medium", "high") and flag not in rv.nutrition.accepted_flags:
                p.append(f"C5 {ref}: quality flag {flag} not accepted")
        for key in ("energy_kcal", "carbohydrate_g"):
            if facts["engine"](key)[0] != "reported":
                p.append(f"C5 {ref}: {key} not reported")
        for who in _decisions(rv):
            if reviewer_problem(who, use, reviewers):
                p.append(f"C9 {ref}: decision by a reviewer who is not permitted ({who})")

    defs = {}
    for d in definitions:
        defs.setdefault(d.template_id, []).append(d)
    for t in (registry.templates if registry else ()):
        ds = defs.get(t.template_id, [])
        if len(ds) != 1 or ds[0].status != "approved" or ds[0].data_use != use or ds[0].version != t.version:
            p.append(f"C6 {t.template_id}: needs exactly one approved definition (same data use and version)")
            continue
        d = ds[0]
        for who in (d.reviewed.decided_by, d.approved.decided_by, d.serving.record.decided_by if d.serving else ""):
            if reviewer_problem(who, use, reviewers):
                p.append(f"C9 {t.template_id}: decision by a reviewer who is not permitted ({who})")
        if len(t.components) != len(d.components):
            p.append(f"C7 {t.template_id}: components differ from the definition")
            continue
        n_serv = d.serving.servings_per_batch if d.serving else None
        calc = d.composition_method == "calculated_from_ingredients"
        for tc, dc in zip(t.components, d.components):
            food = catalogue.foods.get(dc.food_ref)
            if tc.food_ref != dc.food_ref or food is None:
                p.append(f"C7 {t.template_id}: {dc.food_ref} is not a published food of the definition")
                continue
            if dc.quantity is None or dc.unit is None or dc.unit != food.basis_unit or tc.unit != dc.unit:
                p.append(f"C7 {t.template_id} {dc.component_id}: quantity / unit not documented in the basis unit")
                continue
            expected = Fraction(str(dc.quantity)) / n_serv if calc else Fraction(str(dc.quantity))
            if not calc or n_serv:
                if Fraction(str(tc.reference_amount)) != Fraction(str(float(expected))):
                    p.append(f"C7 {t.template_id} {dc.component_id}: amount is not the documented per-serving "
                             f"amount")
        refs = [c.food_ref for c in t.components]
        if len(refs) != len(set(refs)):
            p.append(f"C8 {t.template_id}: a food is counted twice")
        roles = [c.role for c in d.components]
        if d.composition_method == "analysed_dish" and ("ingredient" in roles or roles.count("dish") != 1):
            p.append(f"C8 {t.template_id}: analysed dish combined with ingredients (double counting)")
        if d.unlinked_ingredients or d.serving is None or (calc and not n_serv):
            p.append(f"C8 {t.template_id}: unlinked ingredients or incomplete serving")
    for s in (registry.substitutions if registry else ()):
        if s.from_food_ref not in catalogue.foods or s.to_food_ref not in catalogue.foods:
            p.append(f"C10 {s.rule_id}: connects a food that is not published")
        if use == "production" and (s.approval != "approved" or s.review is None or not s.review.reviewed_by):
            p.append(f"C10 {s.rule_id}: production substitution without approval and a named reviewer")
        if s.review is not None and reviewer_problem(s.review.reviewed_by or "", use, reviewers):
            p.append(f"C10 {s.rule_id}: reviewer not permitted")
    return p
