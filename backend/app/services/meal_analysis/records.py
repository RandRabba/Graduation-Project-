"""Stored meal analysis records: build, confirm/correct, read back (Meal Analysis, Phase 3).

Kept free of FastAPI and Firestore so it can be tested on plain dictionaries.

Rules:
* The AI result (``aiResult``) is stored once and never changed. A confirmation is stored next to it.
* Corrections are re-evaluated with the Phase 1 nutrition sources only (``MealAnalysisService.evaluate_nutrition``);
  no nutrition value is ever produced by the vision model or typed in by a user.
* A component the patient keeps unchanged keeps its AI values. A component whose identification the AI was unsure
  about is matched only once the patient keeps (= confirms) or corrects it.
* Missing values stay missing (None) and partial totals stay partial.
* Time zone snapshot: a confirmation stores the zone the meal was confirmed in, decided here (phone zone if valid,
  else the profile zone, else the ``Asia/Hebron`` fallback). Re-confirming with the same ``eaten_at`` (the same
  moment) keeps the earlier snapshot, also ``zone_unknown`` for a meal confirmed before snapshots existed (its zone
  is never taken from the patient's current one); a different ``eaten_at`` gets a new snapshot.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from pydantic import ValidationError

from app.schemas.meal_analysis import (ComponentDecisionIn, ConfirmationIn, ConfirmationOut, ConfirmedComponent,
                                       ConfirmedPortion, DashboardMealOut, MealAnalysisRecordOut)
from app.services.patient_time_zone import resolve_meal_time_zone
from .schemas import ComponentResult, MealAnalysisResult

MAX_EATEN_AT_AGE = timedelta(days=30)
MAX_EATEN_AT_FUTURE = timedelta(minutes=10)
DASHBOARD_NUTRIENTS = {"carbs": "carbohydrate_g", "kcal": "energy_kcal", "protein": "protein_g", "fat": "fat_g"}
RECORD_SCHEMA_VERSION = "meal-analysis-record-v1"


class ConfirmationError(ValueError):
    """The confirmation request cannot be applied (message is safe to show)."""


class StoredRecordError(RuntimeError):
    """A stored document does not have the expected structure."""


# ------------------------------------------------------------------------------------------------ new record
def new_record(patient_uid: str, result: MealAnalysisResult, now: datetime) -> dict[str, Any]:
    """The Firestore document for a fresh analysis: the AI result and nothing about the photo.

    ``image_notes`` (the model's free-text description of the photo, e.g. what a non-food photo shows) is NOT
    stored: it describes the photo itself rather than the meal."""
    stored = result.model_copy(update={"image_notes": None})
    return {"schemaVersion": RECORD_SCHEMA_VERSION, "status": "pending_review", "patientUid": patient_uid,
            "createdAt": now, "updatedAt": now, "aiResult": stored.model_dump(mode="json"), "confirmation": None,
            "discardedAt": None}


# ------------------------------------------------------------------------------------------------ confirmation
def _ai_kept(c: ComponentResult) -> ConfirmedComponent:
    return ConfirmedComponent(
        component_id=c.component_id, origin="ai_kept", ai_component_id=c.component_id, display_name=c.display_name,
        food_identity=c.food_identity, preparation=c.preparation,
        portion=ConfirmedPortion(amount=c.portion.amount, unit=c.portion.unit, source="ai_visual_estimate",
                                 confidence=c.portion.confidence),
        nutrition_match=c.nutrition_match, nutrients=c.nutrients, missing_data=c.missing_data,
        contributes_to_totals=c.contributes_to_totals)


def _evaluated(service, *, component_id, origin, ai: ComponentResult | None, identity, display_name, preparation,
               food_type, brand, amount, unit, portion_source, portion_confidence, portion_usable):
    match_out, nutrients, missing, contributes = service.evaluate_nutrition(
        food_identity=identity, preparation=preparation, food_type=food_type, brand=brand, portion_amount=amount,
        portion_unit=unit, portion_usable=portion_usable)
    return ConfirmedComponent(
        component_id=component_id, origin=origin, ai_component_id=ai.component_id if ai else None,
        display_name=display_name, food_identity=identity, preparation=tuple(preparation),
        portion=ConfirmedPortion(amount=amount, unit=unit, source=portion_source, confidence=portion_confidence),
        nutrition_match=match_out, nutrients=nutrients, missing_data=tuple(missing), contributes_to_totals=contributes)


def _correct(service, ai: ComponentResult, d: ComponentDecisionIn) -> ConfirmedComponent:
    identity = " ".join(d.food_identity.lower().split()) if d.food_identity else ai.food_identity
    same_food = identity == ai.food_identity
    preparation = d.preparation if d.preparation is not None else (ai.preparation if same_food else ())
    if d.portion_amount is not None:
        amount, unit, source, confidence, usable = d.portion_amount, d.portion_unit, "user_entered", None, True
    else:
        amount, unit, source = ai.portion.amount, ai.portion.unit, "ai_visual_estimate"
        confidence, usable = ai.portion.confidence, ai.portion.status == "estimated"
    name = d.display_name or (ai.display_name if same_food else identity)
    return _evaluated(service, component_id=ai.component_id, origin="user_corrected", ai=ai, identity=identity,
                      display_name=name, preparation=preparation,
                      food_type=ai.food_type if same_food else "prepared_dish",
                      brand=ai.brand if same_food else None, amount=amount, unit=unit, portion_source=source,
                      portion_confidence=confidence, portion_usable=usable)


def build_confirmation(service, ai_result: MealAnalysisResult, body: ConfirmationIn, *, previous_revision: int,
                       now: datetime, previous: ConfirmationOut | None = None,
                       profile: dict[str, Any] | None = None) -> ConfirmationOut:
    """``previous`` is the confirmation being replaced (None the first time); ``profile`` is the patient's own
    ``users/{uid}`` data, read by the caller with the uid of the token (for the profile zone)."""
    ai_by_id = {c.component_id: c for c in ai_result.components}
    decisions: dict[str, ComponentDecisionIn] = {}
    added = []
    for d in body.components:
        if d.action == "add":
            added.append(d)
            continue
        if d.component_id not in ai_by_id:
            raise ConfirmationError(f"unknown component {d.component_id}")
        if d.component_id in decisions:
            raise ConfirmationError(f"more than one decision for {d.component_id}")
        decisions[d.component_id] = d

    components, removed = [], []
    for ai in ai_result.components:
        d = decisions.get(ai.component_id)
        action = d.action if d else "keep"
        if action == "remove":
            removed.append(ai.component_id)
        elif action == "correct":
            components.append(_correct(service, ai, d))
        elif ai.nutrition_match.status == "not_attempted":
            # the AI was unsure; keeping it means the patient confirms this food, so it is matched now
            components.append(_evaluated(
                service, component_id=ai.component_id, origin="ai_kept", ai=ai, identity=ai.food_identity,
                display_name=ai.display_name, preparation=ai.preparation, food_type=ai.food_type, brand=ai.brand,
                amount=ai.portion.amount, unit=ai.portion.unit, portion_source="ai_visual_estimate",
                portion_confidence=ai.portion.confidence, portion_usable=ai.portion.status == "estimated"))
        else:
            components.append(_ai_kept(ai))
    for i, d in enumerate(added, start=1):
        identity = " ".join(d.food_identity.lower().split())
        components.append(_evaluated(
            service, component_id=f"u{i}", origin="user_added", ai=None, identity=identity,
            display_name=d.display_name or identity, preparation=d.preparation or (), food_type="prepared_dish",
            brand=None, amount=d.portion_amount, unit=d.portion_unit, portion_source="user_entered",
            portion_confidence=None, portion_usable=True))
    if not components:
        raise ConfirmationError("nothing to confirm: every component was removed (discard the analysis instead)")

    eaten_at = body.eaten_at or ai_result.analysed_at
    if eaten_at > now + MAX_EATEN_AT_FUTURE:
        raise ConfirmationError("eaten_at is in the future")
    if eaten_at < now - MAX_EATEN_AT_AGE:
        raise ConfirmationError("eaten_at is more than 30 days ago")
    if previous is not None and previous.eaten_at == eaten_at:      # the same moment (offsets may differ)
        time_zone, time_zone_source = previous.time_zone, previous.time_zone_source
    else:
        snapshot = resolve_meal_time_zone(body.device_time_zone, profile)
        time_zone, time_zone_source = snapshot.name, snapshot.source
    return ConfirmationOut(
        meal_type=body.meal_type, eaten_at=eaten_at, confirmed_at=now, revision=previous_revision + 1,
        components=tuple(components), removed_ai_components=tuple(removed),
        totals=service.totals(components),
        corrected=bool(removed or added or any(d.action == "correct" for d in decisions.values())),
        time_zone=time_zone, time_zone_source=time_zone_source)


# ------------------------------------------------------------------------------------------------ read back
def record_out(doc: dict[str, Any]) -> MealAnalysisRecordOut:
    try:
        return MealAnalysisRecordOut(
            id=doc["id"], status=doc["status"], created_at=doc["createdAt"], updated_at=doc["updatedAt"],
            ai_result=MealAnalysisResult.model_validate(doc["aiResult"]),
            confirmation=ConfirmationOut.model_validate(doc["confirmation"]) if doc.get("confirmation") else None,
            discarded_at=doc.get("discardedAt"))
    except (KeyError, TypeError, ValidationError) as e:
        raise StoredRecordError(f"stored meal analysis {doc.get('id')!r} is not readable") from e


def dashboard_meal(doc: dict[str, Any]) -> DashboardMealOut:
    """A confirmed analysis as one dashboard meal row. Incomplete nutrient totals are null (never a partial sum
    shown as if complete, never 0)."""
    record = record_out(doc)
    c = record.confirmation
    if record.status != "confirmed" or c is None:
        raise StoredRecordError("only confirmed analyses are dashboard meals")
    values, missing = {}, []
    for field, key in DASHBOARD_NUTRIENTS.items():
        total = c.totals.nutrients.get(key)
        if total is not None and total.complete and total.amount is not None:
            values[field] = round(total.amount, 1)
        else:
            values[field] = None
            missing.append(key)
    names = [comp.display_name for comp in c.components]
    return DashboardMealOut(id=record.id, name=", ".join(names), type=c.meal_type, at=int(c.eaten_at.timestamp()),
                            items=names, partial=c.totals.status != "complete", totalsStatus=c.totals.status,
                            missing=missing, corrected=c.corrected, **values)
