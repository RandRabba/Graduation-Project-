"""Meal analysis: photo -> recognised components -> verified nutrition (Meal Analysis, Phase 2).

    service = meal_analysis_service_from_settings(settings)      # None when ANTHROPIC_API_KEY is not set
    result = service.analyze(photo_bytes)                         # -> schemas.MealAnalysisResult

Steps, per photo:
1. The photo is prepared IN MEMORY (image.prepared_image) and released (wiped/closed) as soon as recognition ends,
   also on errors. It is never written to disk, cached, hashed, logged or put in the result.
2. Claude recognises the visible foods (vision.ClaudeMealRecognizer): identity, visible preparation, confidence, and
   an AI visual portion estimate.
3. Each confidently identified component is matched with the Phase 1 matcher (Bahrain FCT first for local dishes,
   USDA only when configured). Only a single suitable verified record is used; its source and original ID are kept.
4. Nutrition = that record's values x the estimated portion (Phase 1 calculation). Missing values stay missing.
5. Totals add only components with a matched record AND a usable portion estimate; anything else makes the totals
   partial, and each component says why it does or does not contribute. Claude never supplies nutrition values.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from ..nutrition.bahrain import BahrainDataset, bahrain_dataset_from_settings
from ..nutrition.calculation import CalculationError, Portion, calculate_portion
from ..nutrition.matching import FoodQuery, MatchResult, MatchStatus, match_food
from ..nutrition.models import BasisUnit, FoodKind, Source
from ..nutrition.usda import UsdaFdcClient, usda_client_from_settings
from .image import ImageProcessingError, prepared_image
from .schemas import (CandidateOut, ComponentResult, MealAnalysisResult, ModelInfo, NutrientOut, NutrientTotalOut,
                      NutritionMatchOut, NutritionSourceInfo, PortionEstimate, TotalsOut)
from .vision import (ClaudeMealRecognizer, RecognizedItem, VisionNotConfiguredError, VisionResult,
                     claude_recognizer_from_settings)

logger = logging.getLogger(__name__)

#: nutrients reported per component and in the totals
TOTAL_NUTRIENTS = ("energy_kcal", "carbohydrate_g", "sugars_g", "fiber_g", "protein_g", "fat_g", "sodium_mg")


class MealAnalysisService:
    def __init__(self, recognizer: ClaudeMealRecognizer | None, bahrain: BahrainDataset, usda: UsdaFdcClient | None = None,
                 *, min_identification_confidence: float = 0.6, min_portion_confidence: float = 0.4,
                 max_upload_bytes: int = 15 * 1024 * 1024, max_edge: int = 1568, max_pixels: int = 50_000_000,
                 clock=lambda: datetime.now(timezone.utc)):
        for v in (min_identification_confidence, min_portion_confidence):
            if not 0 <= v <= 1:
                raise ValueError("confidence thresholds are between 0 and 1")
        self.recognizer, self.bahrain, self.usda = recognizer, bahrain, usda
        self.min_id, self.min_portion = min_identification_confidence, min_portion_confidence
        self.image_limits = {"max_upload_bytes": max_upload_bytes, "max_edge": max_edge, "max_pixels": max_pixels}
        self._clock = clock

    # ------------------------------------------------------------------ entry point
    def analyze(self, photo: bytes) -> MealAnalysisResult:
        """Raises image.ImageProcessingError (unusable photo) or vision.VisionServiceError (recognition failed).
        Never returns or keeps the photo."""
        if self.recognizer is None:
            raise VisionNotConfiguredError("Meal photo analysis is not configured on this server.")
        with prepared_image(photo, **self.image_limits) as image:
            vision = self.recognizer.recognize(image)
        # the prepared image is wiped and closed here, before any nutrition lookup
        return self._build_result(vision)

    # ------------------------------------------------------------------ components
    def _portion(self, item: RecognizedItem) -> PortionEstimate:
        if item.portion_amount is None:
            return PortionEstimate(amount=None, unit=None, confidence=0.0, status="not_estimated",
                                   note=item.portion_note or "the portion could not be estimated from the photo")
        status = "estimated" if item.portion_confidence >= self.min_portion else "low_confidence"
        return PortionEstimate(amount=item.portion_amount, unit=item.portion_unit,
                               confidence=item.portion_confidence, status=status, note=item.portion_note)

    def _identification_status(self, item: RecognizedItem) -> str:
        if item.alternative_identities:
            return "ambiguous"
        return "confident" if item.identification_confidence >= self.min_id else "low_confidence"

    @staticmethod
    def _match_out(match: MatchResult) -> NutritionMatchOut:
        rec = match.record
        return NutritionMatchOut(
            status=match.status.value, reason=match.reason,
            source=rec.ref.source.value if rec else None, source_name=rec.source_name if rec else None,
            record_id=rec.ref.record_id if rec else None, record_name=rec.name if rec else None,
            source_version=rec.source_version if rec else None, review_status=rec.review_status.value if rec else None,
            basis=f"per {rec.basis_amount:g} {rec.basis_unit.value}" if rec else None,
            candidates=tuple(CandidateOut(ref=c.ref, name=c.name, accepted=c.accepted, reason=c.reason)
                             for c in match.candidates))

    def evaluate_nutrition(self, *, food_identity: str, preparation=(), food_type: str = "prepared_dish",
                           brand: str | None = None, portion_amount: float | None = None,
                           portion_unit: str | None = None, portion_usable: bool = True):
        """Phase 1 matching + calculation for one food (used for recognised items and for user corrections).
        Returns (NutritionMatchOut, {nutrient: NutrientOut}, [missing-data reasons], contributes_to_totals).
        Nutrition values only ever come from the matched verified record; nothing is estimated here."""
        missing: list[str] = []
        calculated = None
        query = FoodQuery(food_identity, preparation=frozenset(preparation),
                          kind=FoodKind.PACKAGED_PRODUCT if food_type == "packaged_product" else None,
                          portion_unit=BasisUnit(portion_unit) if portion_unit else None, brand=brand)
        match = match_food(query, bahrain=self.bahrain, usda=self.usda)
        match_out = self._match_out(match)
        if match.status != MatchStatus.MATCHED:
            missing.append(f"no verified nutrition record ({match.status.value}): {match.reason}")
        elif portion_amount is None or portion_unit is None:
            missing.append("portion not estimated")
        elif not portion_usable:
            missing.append(f"portion confidence is below {self.min_portion:.2f}")
        else:
            try:
                calculated = calculate_portion(match.record, Portion(portion_amount, portion_unit),
                                               nutrient_keys=TOTAL_NUTRIENTS)
            except CalculationError as e:
                missing.append(f"nutrition could not be calculated: {e}")
        nutrients = {}
        if calculated is not None:
            for k, v in calculated.nutrients.items():
                nutrients[k] = NutrientOut(amount=round(v.amount, 3) if v.amount is not None else None, unit=v.unit,
                                           status=v.status.value)
                if v.amount is None:
                    missing.append(f"{k}: not available in the source record ({v.status.value})")
        return match_out, nutrients, missing, calculated is not None

    def _component(self, index: int, item: RecognizedItem) -> ComponentResult:
        portion = self._portion(item)
        id_status = self._identification_status(item)
        if id_status != "confident":
            why = (f"identification is ambiguous (could also be: {', '.join(item.alternative_identities)})"
                   if id_status == "ambiguous" else
                   f"identification confidence {item.identification_confidence:.2f} is below "
                   f"{self.min_id:.2f}")
            match_out, nutrients, missing, contributes = (
                NutritionMatchOut(status="not_attempted", reason=f"not matched: {why}"), {}, [why], False)
        else:
            match_out, nutrients, missing, contributes = self.evaluate_nutrition(
                food_identity=item.food_identity, preparation=item.preparation, food_type=item.food_type,
                brand=item.brand, portion_amount=portion.amount, portion_unit=portion.unit,
                portion_usable=portion.status == "estimated")
        return ComponentResult(
            component_id=f"c{index + 1}", display_name=item.name, food_identity=item.food_identity,
            preparation=item.preparation, food_type=item.food_type, is_composite=item.is_composite,
            visible_parts=item.visible_parts, brand=item.brand, visibility=item.visibility,
            identification_confidence=item.identification_confidence, identification_status=id_status,
            alternative_identities=item.alternative_identities, portion=portion, nutrition_match=match_out,
            nutrients=nutrients, missing_data=tuple(missing), contributes_to_totals=contributes, note=item.note)

    # ------------------------------------------------------------------ totals
    @staticmethod
    def totals(components, extra_partial_reasons=()) -> TotalsOut:
        """Totals over components that contribute (each has ``component_id``, ``contributes_to_totals`` and
        ``nutrients`` {key: NutrientOut}). Missing values are never counted as 0: a nutrient is ``complete`` only
        when every component contributed a value, otherwise the totals are partial."""
        counted = [c for c in components if c.contributes_to_totals]
        if not counted:
            return TotalsOut(status="unavailable", components_counted=0, components_total=len(components),
                             nutrients={k: NutrientTotalOut(amount=None, unit=None, complete=False,
                                                            components_included=0,
                                                            missing_from=tuple(c.component_id for c in components))
                                        for k in TOTAL_NUTRIENTS},
                             note="no component has both a verified nutrition record and a usable portion")
        not_counted = tuple(c.component_id for c in components if not c.contributes_to_totals)
        nutrients = {}
        for k in TOTAL_NUTRIENTS:
            values = [(c, c.nutrients.get(k)) for c in counted]
            present = [(c, v) for c, v in values if v is not None and v.amount is not None]
            units = {v.unit for _, v in present}
            if len(units) > 1:      # never add different units
                nutrients[k] = NutrientTotalOut(amount=None, unit=None, complete=False, components_included=0,
                                                missing_from=tuple(c.component_id for c in components))
                continue
            missing_ids = tuple(c.component_id for c, v in values if v is None or v.amount is None) + not_counted
            nutrients[k] = NutrientTotalOut(
                amount=round(sum(v.amount for _, v in present), 3) if present else None,
                unit=next(iter(units)) if units else None, complete=not missing_ids,
                components_included=len(present), missing_from=tuple(dict.fromkeys(missing_ids)))
        reasons = list(extra_partial_reasons)
        if not_counted:
            reasons.append(f"components not counted: {', '.join(not_counted)}")
        if any(not n.complete for n in nutrients.values()) and not not_counted:
            reasons.append("some nutrients are missing in the source records")
        complete = not reasons
        return TotalsOut(status="complete" if complete else "partial", components_counted=len(counted),
                         components_total=len(components), nutrients=nutrients,
                         note="all identified components are included" if complete else "; ".join(reasons))

    # ------------------------------------------------------------------ result
    def _build_result(self, vision: VisionResult) -> MealAnalysisResult:
        warnings = list(vision.warnings)
        components = [self._component(i, item) for i, item in enumerate(vision.items)]
        partial_reasons = []
        dropped = [w for w in vision.warnings if "dropped" in w]
        if dropped:
            partial_reasons.append(f"{len(dropped)} recognised item(s) were invalid and dropped")
        if vision.unidentified_items:
            partial_reasons.append(f"{len(vision.unidentified_items)} visible item(s) could not be identified")
            warnings.append("some visible items could not be identified: " + "; ".join(vision.unidentified_items))
        if not vision.is_food_image:
            warnings.append("the photo does not appear to show food or drink")
        if self.usda is None and any(c.nutrition_match.status == "unknown" for c in components):
            warnings.append("USDA FoodData Central is not configured: foods missing from the Bahrain database are "
                            "reported as unknown")
        if any(c.nutrition_match.status == "source_unavailable" for c in components):
            warnings.append("a nutrition source could not be reached: some components could not be matched")
        for c in components:
            if c.portion.status != "estimated" and c.nutrition_match.status == "matched":
                warnings.append(f"{c.component_id} ({c.display_name}): portion estimate not reliable enough; "
                                "not included in the totals")
        totals = self.totals(components, partial_reasons)
        if totals.status != "complete" and components:
            warnings.append("nutrition totals are partial: " + totals.note if totals.status == "partial" else
                            "nutrition totals are unavailable: " + totals.note)

        used_usda = sorted({c.nutrition_match.source_version for c in components
                            if c.nutrition_match.source == Source.USDA_FDC.value})
        sources = [NutritionSourceInfo(source="bahrain_fct", name=self.bahrain.database_name,
                                       version=self.bahrain.database_version, checksum=self.bahrain.sha256),
                   NutritionSourceInfo(source="usda_fdc", name="USDA FoodData Central",
                                       version=", ".join(used_usda) or None, enabled=self.usda is not None)]
        result = MealAnalysisResult(
            analysis_id=str(uuid.uuid4()), analysed_at=self._clock(), is_food_image=vision.is_food_image,
            image_notes=vision.image_notes, components=tuple(components),
            unidentified_items=vision.unidentified_items, totals=totals, warnings=tuple(warnings),
            model=ModelInfo(model_requested=vision.model_requested, model_served=vision.model_served,
                            fallback_used=vision.fallback_used, effort=vision.effort,
                            prompt_version=vision.prompt_version, request_id=vision.request_id),
            nutrition_sources=tuple(sources))
        logger.info("Meal analysis %s: %d components, %d counted, totals %s", result.analysis_id, len(components),
                    totals.components_counted, totals.status)
        return result


def meal_analysis_service_from_settings(settings) -> MealAnalysisService:
    """The configured service. Without ANTHROPIC_API_KEY it has no recognizer: ``analyze`` then raises
    VisionNotConfiguredError, while nutrition evaluation of user corrections still works."""
    return MealAnalysisService(
        claude_recognizer_from_settings(settings), bahrain_dataset_from_settings(settings),
        usda_client_from_settings(settings),
        min_identification_confidence=settings.MEAL_MIN_IDENTIFICATION_CONFIDENCE,
        min_portion_confidence=settings.MEAL_MIN_PORTION_CONFIDENCE,
        max_upload_bytes=settings.MEAL_IMAGE_MAX_UPLOAD_BYTES, max_edge=settings.MEAL_IMAGE_MAX_EDGE,
        max_pixels=settings.MEAL_IMAGE_MAX_PIXELS)


__all__ = ["MealAnalysisService", "meal_analysis_service_from_settings", "ImageProcessingError", "TOTAL_NUTRIENTS"]
