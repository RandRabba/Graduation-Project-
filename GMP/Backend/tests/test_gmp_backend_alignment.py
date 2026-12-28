"""Generate My Plan contracts must agree with the existing DMS backend wherever they claim to.

These tests check CONSISTENCY with the application's current code and configuration only. They do NOT show that
any glucose threshold is clinically approved: the thresholds are the app's existing values and stay marked
"existing_app_value_requires_clinical_validation" until a clinician validates them.

If one of these tests fails, the contracts and the app have drifted apart. Decide which side is right; do not
"fix" the test by copying the new value across without that decision.
"""
import typing
from datetime import datetime, timezone

import pytest

from app import config as app_config
from app.alerts_service import level_of
from app.gmp.contracts.common import DiabetesType, GlucoseSource
from app.gmp.contracts.cycle import ReadingClass, classify_reading
from app.gmp.contracts.safety_config import ValidationStatus, load_config
from app.gmp.contracts.snapshot import GlucoseReading
from app.routers.auth import RegisterIn
from app.routers.glucose import ReadingIn

CONFIG = load_config()


def _literal_values(model, field: str) -> set:
    """Allowed values of a Literal[...] field, also when it is Optional (Literal[...] | None)."""
    ann = model.model_fields[field].annotation
    if typing.get_origin(ann) is typing.Literal:
        return set(typing.get_args(ann))
    literals = [a for a in typing.get_args(ann) if typing.get_origin(a) is typing.Literal]
    assert len(literals) == 1, f"{model.__name__}.{field} is not a Literal field"
    return set(typing.get_args(literals[0]))


def _bounds(model, field: str) -> dict:
    """ge / le constraints declared with Field(ge=..., le=...)."""
    out = {}
    for m in model.model_fields[field].metadata:
        for name in ("ge", "gt", "le", "lt"):
            if getattr(m, name, None) is not None:
                out[name] = getattr(m, name)
    return out


# ---------------------------------------------------------------- 1. diabetes types
def test_diabetes_types_match_registration():
    assert {t.value for t in DiabetesType} == _literal_values(RegisterIn, "diabetes_type")


# ---------------------------------------------------------------- 2. glucose sources
def test_glucose_sources_match_reading_endpoint():
    assert {s.value for s in GlucoseSource} == _literal_values(ReadingIn, "source")


# ---------------------------------------------------------------- 3. glucose value bounds
def test_glucose_value_bounds_match_reading_endpoint():
    contract, backend = _bounds(GlucoseReading, "value_mg_dl"), _bounds(ReadingIn, "value")
    assert backend == {"ge": 20, "le": 600}  # guards the helper: the backend really declares these bounds
    assert contract == backend


# ---------------------------------------------------------------- 4. safety thresholds
THRESHOLDS = {
    "glucose_critical_low_mg_dl": app_config.GLUCOSE_CRITICAL_LOW,
    "glucose_low_mg_dl": app_config.GLUCOSE_LOW,
    "glucose_high_mg_dl": app_config.GLUCOSE_HIGH,
    "glucose_critical_high_mg_dl": app_config.GLUCOSE_CRITICAL_HIGH,
    "critical_alert_max_reading_age_minutes": app_config.CAREGIVER_FORWARD_MAX_AGE_MINUTES,
}


@pytest.mark.parametrize("key", sorted(THRESHOLDS))
def test_safety_threshold_equals_app_config(key):
    assert CONFIG.threshold(key) == THRESHOLDS[key]


@pytest.mark.parametrize("key", sorted(THRESHOLDS))
def test_safety_threshold_is_still_marked_unvalidated(key):
    # Equal to the app's value is NOT the same as clinically approved.
    assert CONFIG.thresholds[key].status == ValidationStatus.EXISTING_APP_VALUE


# ---------------------------------------------------------------- 5. reading bands at the boundaries
# The app's alert level for a value -> the class the contracts must give the same value.
EXPECTED_CLASS = {
    "veryLow": ReadingClass.CRITICAL,
    "low": ReadingClass.ABNORMAL,
    "inRange": ReadingClass.NORMAL,
    "high": ReadingClass.ABNORMAL,
    "veryHigh": ReadingClass.CRITICAL,
}
# Just below, on, and just above every band edge (taken from the app config), plus the allowed extremes.
_EDGES = (app_config.GLUCOSE_CRITICAL_LOW, app_config.GLUCOSE_LOW, app_config.GLUCOSE_HIGH, app_config.GLUCOSE_CRITICAL_HIGH)
BOUNDARY_VALUES = [20.0] + [round(e + d, 1) for e in _EDGES for d in (-0.1, 0.0, 0.1)] + [600.0]


@pytest.mark.parametrize("value", BOUNDARY_VALUES)
def test_reading_classification_matches_app_alert_bands(value):
    now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
    result = classify_reading(reading_id="r1", value_mg_dl=value, taken_at=now, now=now, config=CONFIG, recent=[])
    assert result.classification == EXPECTED_CLASS[level_of(value)]
