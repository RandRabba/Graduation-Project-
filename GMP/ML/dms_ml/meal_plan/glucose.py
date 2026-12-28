"""Glucose-related meal-adjustment interface.

GMP never classifies readings: the classification ("normal", "abnormal_controlled", "critical", "unclassified")
comes from the authoritative system in the patient-data bundle. The GMP Backend owns the lifecycle (one
regeneration per critical event, temporary hold, doctor clearance); this module only summarises the readings for the
generator and looks up APPROVED adjustment rules.

APPROVED_ADJUSTMENT_RULES is EMPTY: no rule that changes meals or targets in response to glucose readings has been
approved. With no rule, the plan is built from the approved targets only and this is stated in the plan's
missing_information - nothing is adjusted on a guess.
"""
from __future__ import annotations

from dataclasses import dataclass

from .contracts import MissingInfo, PatientDataBundle

APPROVED_ADJUSTMENT_RULES: dict[tuple[str, str], object] = {}


@dataclass(frozen=True)
class GlucoseContext:
    readings_status: str
    counts: dict[str, int]
    latest_classification: str | None

    @property
    def has_abnormal_or_critical(self) -> bool:
        return self.counts.get("abnormal_controlled", 0) > 0 or self.counts.get("critical", 0) > 0


def glucose_context(bundle: PatientDataBundle) -> GlucoseContext:
    field = bundle.glucose_readings
    counts = {k: 0 for k in ("normal", "abnormal_controlled", "critical", "unclassified")}
    for r in field.items:
        counts[r.classification] += 1
    latest = max(field.items, key=lambda r: (r.measured_at, r.reading_id)).classification if field.items else None
    return GlucoseContext(readings_status=field.status, counts=counts, latest_classification=latest)


def adjustment_notes(ctx: GlucoseContext) -> list[MissingInfo]:
    notes = []
    if ctx.readings_status != "provided":
        notes.append(MissingInfo(field="glucose_readings", status=ctx.readings_status,
                                 effect="no glucose readings were available to the plan"))
    if ctx.has_abnormal_or_critical and not APPROVED_ADJUSTMENT_RULES:
        notes.append(MissingInfo(field="glucose_adjustment_rules", status="not_approved",
                                 effect="abnormal readings were reported, but no glucose-based meal adjustment is "
                                        "approved: the plan follows the approved nutritional targets only"))
    return notes
