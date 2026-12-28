"""RELEASED configuration: the food catalogue, the meal templates and the generation rules GMP uses for real patients,
built from the validated candidate data and an explicit release settings file - WITHOUT any approval workflow.

    result = build_release(settings, candidate_catalogue, evidence, definitions)   -> ReleaseResult
    (raises ReleaseRefused listing EVERY missing / invalid setting - nothing is defaulted)

A release replaces the former approval gates by a controlled, versioned configuration:
* every input is the validated candidate data (the candidate validator must report 0 problems);
* every choice that affects patients is an explicit setting in the release file - none has a default:
  - `alternative_energy`: "accept" | "exclude"  (the 18 USDA energy values given only as Atwater energy);
  - `allergen_absence_basis`: "none" | "ingredient_level" | "ingredient_and_cross_contact" (what counts as "absent");
  - `include_draft_template_amounts`: true | false (templates with engineering-draft reference amounts);
  - `policy`: a value for every generation-rule setting (P01-P22);
* the outputs carry the release id / version / time; the engine accepts them only when pinned in the release
  registries (catalogue.PRODUCTION_CATALOGUES, templates.PRODUCTION_TEMPLATE_REGISTRIES, policy.PRODUCTION_POLICIES)
  and, in the GMP Backend, by path + SHA-256.

Allergens per food and group (never weakened): "present" from presence evidence; "absent" ONLY from absence evidence
admitted by `allergen_absence_basis`; everything else "unknown" (which excludes the food for a patient with that
allergy). A single-food identity is never treated as proof that cross-contact is impossible unless the release says
"ingredient_and_cross_contact" AND the evidence itself states cross-contact "excluded".
Dietary attributes: "unknown" unless the release file states them per food.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from pydantic import Field

from . import arithmetic
from .allergen_evidence import AllergenEvidenceSet
from .catalogue import CatalogueSource, FoodCatalogue
from .catalogue_candidate import CandidateCatalogue
from .catalogue_publish import MAX_COMPONENT_AMOUNT, per_serving_amounts
from .catalogue_recipes import RecipeDefinition
from .catalogue_review import REQUIRED_NUTRIENTS
from .catalogue_source_usda import USDA_FOUNDATION_SHA256
from .contracts import (ALLERGEN_CODES, DIETARY_RESTRICTIONS, ID, NUTRIENT_KEYS, SEMVER, CategoryAssignment, Contract,
                        FoodNutrient, FoodSnapshot, NutrientSource)
from .policy import GenerationPolicy, PolicyApproval
from .policy_proposal import PolicyProposal
from .templates import MealTemplate, ReviewRecord, TemplateComponent, TemplateRegistry

ABSENCE_BASES = ("none", "ingredient_level", "ingredient_and_cross_contact")


class ReleaseRefused(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("release refused: " + "; ".join(problems))
        self.problems = problems


class ReleaseSettings(Contract):
    release_id: str = Field(pattern=ID)
    version: str = Field(pattern=SEMVER)
    released_by: str = Field(pattern=ID, description="who releases (project role / id) - not an approval")
    released_at: datetime
    alternative_energy: str | None = None
    allergen_absence_basis: str | None = None
    include_draft_template_amounts: bool | None = None
    dietary_attributes: dict[str, dict[str, str]] = Field(default_factory=dict)
    policy: dict[str, object] = Field(default_factory=dict, description="setting -> value, every P01-P22 setting")


@dataclass
class ReleaseResult:
    catalogue: FoodCatalogue
    registry: TemplateRegistry
    policy: GenerationPolicy
    manifest: dict
    excluded: list[tuple[str, str]] = field(default_factory=list)


def _settings_problems(s: ReleaseSettings, proposal: PolicyProposal, cat: CandidateCatalogue) -> list[str]:
    p = []
    if s.alternative_energy not in ("accept", "exclude"):
        p.append("alternative_energy must be 'accept' or 'exclude'")
    if s.allergen_absence_basis not in ABSENCE_BASES:
        p.append(f"allergen_absence_basis must be one of {ABSENCE_BASES}")
    if s.include_draft_template_amounts is None:
        p.append("include_draft_template_amounts must be true or false")
    refs = {f.canonical_id for f in cat.foods}
    for ref, attrs in s.dietary_attributes.items():
        if ref not in refs:
            p.append(f"dietary_attributes: {ref} is not a catalogue food")
        for r, v in attrs.items():
            if r not in DIETARY_RESTRICTIONS or v not in ("compatible", "incompatible"):
                p.append(f"dietary_attributes {ref}: {r}={v!r} (restriction / value unknown)")
    settings = {i.setting for i in proposal.items}
    missing = sorted(k for k in settings if s.policy.get(k) is None)       # absent or null = not decided
    if missing:
        p.append("policy settings without a value: " + ", ".join(missing))
    unknown = sorted(set(s.policy) - settings)
    if unknown:
        p.append("unknown policy settings: " + ", ".join(unknown))
    return p


def _allergen_status(ref: str, evidence: AllergenEvidenceSet, basis: str) -> dict[str, str]:
    status = {g: "unknown" for g in ALLERGEN_CODES}
    for e in evidence.for_food(ref):
        if e.status in ("present", "may_contain"):
            if status[e.allergen] != "present":
                status[e.allergen] = e.status
    for e in evidence.for_food(ref):
        if e.status != "absent" or status[e.allergen] in ("present", "may_contain"):
            continue
        method = evidence.method(e.method_id)
        if basis == "ingredient_level":
            status[e.allergen] = "absent"
        elif basis == "ingredient_and_cross_contact" and e.cross_contact == "excluded" and method is not None \
                and method.answers_cross_contact:
            status[e.allergen] = "absent"
    return status


def _food(f, settings: ReleaseSettings, evidence: AllergenEvidenceSet) -> FoodSnapshot:
    nutrients, sources = {}, {}
    for k in NUTRIENT_KEYS:
        n = f.nutrients[k]
        usable = n.state == "reported" and n.value is not None and not (
            n.needs_acceptance and settings.alternative_energy != "accept")
        if usable:
            nutrients[k] = FoodNutrient(state="reported", value=float(n.value))
            if n.source_nutrient:
                sources[k] = NutrientSource(source_nutrient=n.source_nutrient, basis=n.basis or "not_stated",
                                            derivation_code=n.derivation_code)
        else:
            nutrients[k] = FoodNutrient(state="not_reported")          # missing stays missing, never 0
    status = _allergen_status(f.canonical_id, evidence, settings.allergen_absence_basis)
    attrs = {r: "unknown" for r in DIETARY_RESTRICTIONS}
    attrs.update(settings.dietary_attributes.get(f.canonical_id, {}))
    return FoodSnapshot(
        food_ref=f.canonical_id, source="usda_fdc", source_record_id=f.source_record_id, name_en=f.name_en,
        name_ar=f.name_ar, food_kind="generic_food", basis_amount=f.basis_amount, basis_unit=f.basis_unit,
        basis_status="confirmed", nutrients=nutrients, review_status=f"released {settings.release_id}"[:40],
        quality_flags=f.quality_flags, source_version=f"USDA FDC record {f.source_record_sha256[:16]}",
        source_sha256=USDA_FOUNDATION_SHA256, allergen_data="per_allergen", allergen_status=status,
        contains_allergens=tuple(sorted(g for g, v in status.items() if v in ("present", "may_contain"))),
        dietary_attributes=attrs, usable=True, unusable_reasons=(), nutrient_sources=sources or None)


def _policy(settings: ReleaseSettings, proposal: PolicyProposal) -> GenerationPolicy:
    v = settings.policy
    sub = lambda prefix: {k.split(".")[1]: v[k] for k in v if k.startswith(prefix)}        # noqa: E731
    return GenerationPolicy(
        policy_id=proposal.policy_id, version=settings.version, data_use="production",
        approval=PolicyApproval(status="released", approved_by=settings.released_by,
                                approved_at=settings.released_at, reference=f"release {settings.release_id}"),
        portion=sub("portion."), variety=sub("variety."), preservation=sub("preservation."),
        eligible_diabetes_types=tuple(v["eligible_diabetes_types"]),
        required_patient_fields=tuple(v["required_patient_fields"]),
        require_known_conditions=v["require_known_conditions"], condition_rules=v["condition_rules"],
        require_known_medications=v["require_known_medications"], medication_rule=v["medication_rule"],
        require_known_restrictions=v["require_known_restrictions"], allow_ambiguous_basis=v["allow_ambiguous_basis"],
        max_candidates_per_slot=v["max_candidates_per_slot"], max_search_steps=v["max_search_steps"],
        disclaimers=tuple(v["disclaimers"]))


def build_release(settings: ReleaseSettings, candidate: CandidateCatalogue, evidence: AllergenEvidenceSet,
                  definitions: list[RecipeDefinition], proposal: PolicyProposal) -> ReleaseResult:
    problems = _settings_problems(settings, proposal, candidate)
    if candidate.data_use != "production" or evidence.data_use != "production":
        problems.append("release inputs must be the production candidate data")
    if problems:
        raise ReleaseRefused(problems)
    try:
        policy = _policy(settings, proposal)
    except ValueError as exc:                                             # an out-of-range value, a bad text, ...
        raise ReleaseRefused([f"policy values invalid: {str(exc).splitlines()[0]}"]) from None

    foods = {f.canonical_id: _food(f, settings, evidence) for f in candidate.foods}
    catalogue = FoodCatalogue(
        catalogue_id=f"gmp-released-{settings.release_id}"[:64], version=settings.version, data_use="production",
        sources=(CatalogueSource(source="usda_fdc", version="USDA FoodData Central Foundation (released subset)",
                                 sha256=USDA_FOUNDATION_SHA256,
                                 description=f"GMP release {settings.release_id} of the validated candidate foods"),),
        foods=foods)

    excluded, templates = [], []
    when = settings.released_at.isoformat()
    for d in sorted(definitions, key=lambda x: x.recipe_id):
        draft = any("PROPOSED DRAFT" in (c.quantity_source or "") for c in d.components)
        if draft and not settings.include_draft_template_amounts:
            excluded.append((d.template_id, "draft_reference_amounts_not_released"))
            continue
        if not d.categories:
            excluded.append((d.template_id, "no_meal_category"))
            continue
        missing_foods = [c.food_ref for c in d.components if c.food_ref not in foods]
        if missing_foods:
            excluded.append((d.template_id, "food_not_in_release:" + ",".join(missing_foods)))
            continue
        # drafts without serving data: each quantity IS the reference amount of one meal (the same reading as the
        # candidate template validation, template_candidate.py)
        amounts = per_serving_amounts(d) if d.serving is not None else \
            {c.component_id: float(c.quantity) for c in d.components}
        if any(not (0 < a <= MAX_COMPONENT_AMOUNT) for a in amounts.values()):
            excluded.append((d.template_id, "component_amount_out_of_range"))
            continue
        totals = arithmetic.total([arithmetic.item_nutrients(foods[c.food_ref], amounts[c.component_id])
                                   for c in d.components])
        inexact = [k for k in REQUIRED_NUTRIENTS if not totals[k].exact]
        if inexact:
            excluded.append((d.template_id, "serving_total_not_exact:" + ",".join(inexact)))
            continue
        cats = tuple(CategoryAssignment(category=c.category, reason=c.reason, status="released",
                                        reviewed_by=settings.released_by, reviewed_at=when) for c in d.categories)
        templates.append(MealTemplate(
            template_id=d.template_id, version=d.version, name_en=d.name_en, name_ar=d.name_ar,
            meal_types=d.meal_types, categories=cats,
            components=tuple(TemplateComponent(component_id=f"c{n}", food_ref=c.food_ref,
                                               reference_amount=amounts[c.component_id], unit=c.unit,
                                               scalable=c.scalable) for n, c in enumerate(d.components, 1)),
            review=ReviewRecord(status="released", reviewed_by=settings.released_by, reviewed_at=when),
            approval="released", source=("; ".join(d.sources) or f"release {settings.release_id}")[:200],
            data_use="production"))
    if not templates:
        raise ReleaseRefused(["no template can be released"] + [f"{t}: {r}" for t, r in excluded])
    registry = TemplateRegistry(registry_id=f"gmp-released-{settings.release_id}"[:64], version=settings.version,
                                data_use="production", templates=tuple(templates), substitutions=())
    manifest = {
        "release_id": settings.release_id, "version": settings.version, "released_by": settings.released_by,
        "released_at": when, "catalogue": {"id": catalogue.catalogue_id, "sha256": catalogue.sha256,
                                           "foods": len(foods)},
        "registry": {"id": registry.registry_id, "sha256": registry.sha256, "templates": len(templates)},
        "policy": {"id": policy.policy_id, "version": policy.version, "sha256": policy.sha256},
        "settings": {"alternative_energy": settings.alternative_energy,
                     "allergen_absence_basis": settings.allergen_absence_basis,
                     "include_draft_template_amounts": settings.include_draft_template_amounts,
                     "dietary_attributes_for_foods": len(settings.dietary_attributes)},
        "inputs": {"candidate_catalogue_sha256": candidate.sha256, "allergen_evidence_sha256": evidence.sha256},
        "excluded_templates": excluded}
    return ReleaseResult(catalogue, registry, policy, manifest, excluded)
