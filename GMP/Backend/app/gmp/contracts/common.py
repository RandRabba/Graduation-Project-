"""Shared building blocks for the Generate My Plan data contracts.

All contracts are Pydantic v2 models - the same library the DMS FastAPI backend uses - so the backend can import
them directly as request / response / storage schemas in the integration phase.

Conventions
* Timestamps are timezone-aware (the backend stores UTC ISO-8601). Calendar days use `date`.
* Glucose is always mg/dL, HbA1c always %, nutrients grams, energy kcal.
* Unknown fields are rejected (extra="forbid"), so misspelled or unexpected data - including simulator
  ground-truth columns - can never slip into a plan.
"""
from __future__ import annotations

from datetime import date, timedelta
from enum import Enum

from pydantic import BaseModel, ConfigDict

# 2.0.0 (GMP M1): plans_in_cycle and the two-plan limit, plan-limit escalations, adherence classes, and immutable plan
# documents (status / progress / evaluations live in the cycle state and in separate records). 1.0.0 stays released
# and readable: app/gmp/storage.py upgrades 1.0.0 documents on read, in memory only (stored records are never changed).
SCHEMA_VERSION = "2.0.0"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, validate_assignment=True)


# ------------------------------------------------------------------------------------------ plan durations
class PlanDuration(str, Enum):
    SEVEN_DAYS = "7_days"
    ONE_MONTH = "1_month"
    THREE_MONTHS = "3_months"


# Whole weeks keep weekly / monthly reviews aligned: 1 month = 4 weeks, 3 months = 12 weeks.
# Product decision (not clinical) - see docs/generate_my_plan/DATA_CONTRACT.md "Open decisions".
DURATION_DAYS = {PlanDuration.SEVEN_DAYS: 7, PlanDuration.ONE_MONTH: 28, PlanDuration.THREE_MONTHS: 84}

# Plan structure per duration: (phase unit, number of phases, scheduled review days counted from day 1)
DURATION_STRUCTURE = {
    PlanDuration.SEVEN_DAYS: {"phase_unit": "day_block", "phases": 1, "phase_days": 7, "review_days": [7]},
    PlanDuration.ONE_MONTH: {"phase_unit": "week", "phases": 4, "phase_days": 7, "review_days": [7, 14, 21, 28]},
    PlanDuration.THREE_MONTHS: {"phase_unit": "month", "phases": 3, "phase_days": 28, "review_days": [28, 56, 84]},
}


def plan_end_date(start: date, duration: PlanDuration) -> date:
    return start + timedelta(days=DURATION_DAYS[duration] - 1)


def review_dates(start: date, duration: PlanDuration) -> list[date]:
    return [start + timedelta(days=d - 1) for d in DURATION_STRUCTURE[duration]["review_days"]]


# ------------------------------------------------------------------------------------------ shared enums
class DiabetesType(str, Enum):           # identical to the backend's RegisterIn.diabetes_type values
    TYPE1 = "type1"
    TYPE2 = "type2"
    GESTATIONAL = "gestational"
    PREDIABETES = "prediabetes"
    OTHER = "other"


class GlucoseSource(str, Enum):          # identical to the backend's ReadingIn.source values
    MANUAL = "manual"
    DEXCOM = "dexcom"
    METER = "meter"


class ReadingContext(str, Enum):
    FASTING = "fasting"
    PRE_MEAL = "pre_meal"
    POST_MEAL = "post_meal"
    BEDTIME = "bedtime"
    RANDOM = "random"
    UNKNOWN = "unknown"


class MealType(str, Enum):               # identical to the Flutter MealType enum
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"
    SNACK = "snack"


class DataStatus(str, Enum):
    SUFFICIENT = "sufficient"
    LIMITED = "limited"
    INSUFFICIENT = "insufficient"
    NOT_AVAILABLE = "not_available"
    UNASSESSED = "unassessed"             # the sufficiency rule has not been configured / validated yet


class TaskCompletionState(str, Enum):
    CONFIRMED = "confirmed_completion"
    PARTIAL = "partial_completion"
    NO_EVIDENCE = "no_completion_evidence"
    UNKNOWN = "unknown_insufficient_data"


class Recipient(str, Enum):
    PATIENT = "patient"
    DOCTOR = "doctor"
    CAREGIVER = "caregiver"


class GlucoseMetric(str, Enum):
    """Measurable quantities used for baselines, progress and expected outcomes."""
    MEAN_GLUCOSE = "mean_glucose_mg_dl"
    TIME_IN_RANGE = "time_in_range_pct"
    TIME_BELOW_RANGE = "time_below_range_pct"
    TIME_ABOVE_RANGE = "time_above_range_pct"
    GLUCOSE_CV = "glucose_cv_pct"
    MEAN_FASTING_GLUCOSE = "mean_fasting_glucose_mg_dl"
    MEAN_POST_MEAL_RISE = "mean_post_meal_rise_mg_dl"
    READINGS_PER_DAY = "readings_per_day"
    DAYS_WITH_READINGS = "days_with_readings"
    MEALS_LOGGED_PER_DAY = "meals_logged_per_day"
    HBA1C = "hba1c_percent"


METRIC_UNITS = {
    GlucoseMetric.MEAN_GLUCOSE: "mg/dL", GlucoseMetric.TIME_IN_RANGE: "%", GlucoseMetric.TIME_BELOW_RANGE: "%",
    GlucoseMetric.TIME_ABOVE_RANGE: "%", GlucoseMetric.GLUCOSE_CV: "%", GlucoseMetric.MEAN_FASTING_GLUCOSE: "mg/dL",
    GlucoseMetric.MEAN_POST_MEAL_RISE: "mg/dL", GlucoseMetric.READINGS_PER_DAY: "readings/day",
    GlucoseMetric.DAYS_WITH_READINGS: "days", GlucoseMetric.MEALS_LOGGED_PER_DAY: "meals/day",
    GlucoseMetric.HBA1C: "%",
}
