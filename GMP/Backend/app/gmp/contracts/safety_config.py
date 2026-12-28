"""Clinical safety configuration (D): structure + loader.

Rules of this file
* No clinical number is invented here. A threshold either
    - reuses a value that already exists in the DMS app (backend/app/config.py), marked
      EXISTING_APP_VALUE (still requires clinical validation), or
    - is left empty (value = None) with status NOT_CONFIGURED until a clinician provides it.
* Anything that depends on an empty threshold reports itself as unusable instead of guessing.
* The config never contains medication or insulin instructions - there is no field for them.
"""
from __future__ import annotations

import json
import math
from enum import Enum
from pathlib import Path

from pydantic import Field, model_validator

from .common import Contract, GlucoseMetric, PlanDuration, Recipient

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "config" / "clinical_safety_config.json"

# Keys of the glucose band thresholds, lowest first (they must be strictly increasing when configured).
GLUCOSE_BAND_ORDER = ("glucose_critical_low_mg_dl", "glucose_low_mg_dl", "glucose_high_mg_dl",
                      "glucose_critical_high_mg_dl")


class UntrustedConfiguration(ValueError):
    """A safety configuration that is not the trusted one and would weaken it."""


class ValidationStatus(str, Enum):
    EXISTING_APP_VALUE = "existing_app_value_requires_clinical_validation"
    CLINICALLY_APPROVED = "clinically_approved"
    NOT_CONFIGURED = "not_configured"
    BUSINESS_RULE = "business_rule"          # product decision, not a clinical value


class ConfiguredValue(Contract):
    value: float | None
    unit: str
    status: ValidationStatus
    source: str = Field(description="Where the value comes from (file / guideline / clinician)")
    approved_by: str | None = None
    approved_on: str | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _status_matches_value(self):
        if self.value is not None and not math.isfinite(self.value):
            raise ValueError("a configured value must be a finite number (NaN / infinity are not usable)")
        if self.value is None and self.status != ValidationStatus.NOT_CONFIGURED:
            raise ValueError("a value of null must have status not_configured")
        if self.value is not None and self.status == ValidationStatus.NOT_CONFIGURED:
            raise ValueError("status not_configured requires value null")
        if self.status == ValidationStatus.CLINICALLY_APPROVED and not (self.approved_by and self.approved_on):
            raise ValueError("clinically_approved values need approved_by and approved_on")
        return self

    @property
    def usable(self) -> bool:
        return self.value is not None


class Comparison(str, Enum):
    BELOW = "below"
    ABOVE = "above"


class RuleKind(str, Enum):
    CRITICAL = "critical_glucose_event"       # immediate escalation: doctor AND caregiver (approved behaviour)
    ABNORMAL = "abnormal_glucose_event"       # out of range but not critical: record and keep monitoring


class RuleAction(str, Enum):
    ESCALATE_IMMEDIATELY = "escalate_immediately"
    RECORD_AND_MONITOR = "record_and_monitor"


class DeliveryChannel(str, Enum):
    EXISTING_ALERT_SERVICE = "existing_alert_service"   # backend/app/alerts_service.py already alerts this recipient
    PLAN_ESCALATION = "plan_escalation"                 # new escalation notification (Generate My Plan)


class SafetyRule(Contract):
    rule_id: str
    description: str
    kind: RuleKind
    action: RuleAction
    metric: str = Field(description="glucose_reading_mg_dl")
    comparison: Comparison
    threshold_ref: str = Field(description="key in `thresholds`")
    min_occurrences_ref: str | None = Field(None, description="key in `thresholds`; null = a single reading is enough")
    within_minutes_ref: str | None = Field(None, description="window for min_occurrences (required together)")
    max_reading_age_ref: str | None = Field(None, description="only readings this recent trigger notifications")
    priority: int = Field(ge=1, description="1 is checked first; critical rules must outrank abnormal rules")
    severity: str = Field(pattern="^(critical|warning)$")
    notify: list[Recipient]
    notify_status: dict[Recipient, ValidationStatus] = Field(
        description="whether notifying each recipient is existing app behaviour, an approved business rule, ...")
    delivery_channels: dict[Recipient, DeliveryChannel]
    source: str

    @model_validator(mode="after")
    def _approved_behaviour(self):
        if (self.min_occurrences_ref is None) != (self.within_minutes_ref is None):
            raise ValueError(f"{self.rule_id}: min_occurrences_ref and within_minutes_ref go together")
        if set(self.notify) != set(self.notify_status) or set(self.notify) != set(self.delivery_channels):
            raise ValueError(f"{self.rule_id}: notify_status / delivery_channels must cover exactly the notify recipients")
        team = {Recipient.DOCTOR, Recipient.CAREGIVER}
        if self.kind == RuleKind.CRITICAL:
            if self.action != RuleAction.ESCALATE_IMMEDIATELY or self.severity != "critical":
                raise ValueError(f"{self.rule_id}: critical readings must escalate immediately")
            if not team <= set(self.notify):
                raise ValueError(f"{self.rule_id}: critical readings must alert BOTH the doctor and the caregiver")
        else:
            if self.action != RuleAction.RECORD_AND_MONITOR or self.severity != "warning":
                raise ValueError(f"{self.rule_id}: abnormal readings are recorded and monitored, never escalated")
            if team & set(self.notify):
                raise ValueError(f"{self.rule_id}: abnormal readings must not alert the doctor or caregiver")
        return self

    @property
    def escalate_immediately(self) -> bool:
        return self.action == RuleAction.ESCALATE_IMMEDIATELY


class ClinicalSafetyConfig(Contract):
    config_version: str
    description: str
    thresholds: dict[str, ConfiguredValue]
    safety_rules: list[SafetyRule]
    data_sufficiency: dict[str, ConfiguredValue]
    expected_outcome_rules: dict[str, ConfiguredValue]
    hba1c: dict[str, ConfiguredValue]
    plan_cycle: dict[str, ConfiguredValue]
    plan_durations_days: dict[PlanDuration, int]

    @model_validator(mode="after")
    def _references_exist(self):
        for r in self.safety_rules:
            for ref in [r.threshold_ref, r.min_occurrences_ref, r.within_minutes_ref, r.max_reading_age_ref]:
                if ref is not None and ref not in self.thresholds:
                    raise ValueError(f"rule {r.rule_id} references unknown threshold '{ref}'")
        crit = [r.priority for r in self.safety_rules if r.kind == RuleKind.CRITICAL]
        abn = [r.priority for r in self.safety_rules if r.kind == RuleKind.ABNORMAL]
        if crit and abn and max(crit) >= min(abn):
            raise ValueError("critical rules must be checked before abnormal rules (lower priority numbers)")
        if len({r.rule_id for r in self.safety_rules}) != len(self.safety_rules):
            raise ValueError("rule_id values must be unique")
        mx = self.plan_cycle.get("max_consecutive_unsuccessful_plans")
        if mx is None or mx.value != 2:
            raise ValueError("plan_cycle.max_consecutive_unsuccessful_plans must be 2 (business rule)")
        # Structural sanity of the glucose bands (no clinical value is implied: only ORDER and sign are checked).
        # The bands must nest like backend/app/alerts_service.py level_of(): critical low < low < high < critical high.
        configured = [(k, self.thresholds[k].value) for k in GLUCOSE_BAND_ORDER
                      if k in self.thresholds and self.thresholds[k].value is not None]
        if any(v <= 0 for _, v in configured):
            raise ValueError("glucose thresholds must be positive")
        for (k1, v1), (k2, v2) in zip(configured, configured[1:]):
            if not v1 < v2:
                raise ValueError(f"threshold order is invalid: {k1} ({v1}) must be below {k2} ({v2})")
        for key, cv in self.thresholds.items():
            if cv.value is not None and cv.value <= 0 and (key.endswith("_minutes") or key.endswith("_occurrences")):
                raise ValueError(f"{key} must be positive")
        return self

    # ------------------------------------------------------------------ helpers
    def threshold(self, key: str) -> float | None:
        return self.thresholds[key].value

    def rule_usable(self, rule: SafetyRule) -> bool:
        """A rule may run only when every threshold it needs has a value."""
        refs = [rule.threshold_ref, rule.min_occurrences_ref, rule.within_minutes_ref, rule.max_reading_age_ref]
        return all(self.thresholds[r].usable for r in refs if r is not None)

    def items_requiring_validation(self) -> list[str]:
        out = []
        for section in ["thresholds", "data_sufficiency", "expected_outcome_rules", "hba1c"]:
            for k, v in getattr(self, section).items():
                if v.status in (ValidationStatus.EXISTING_APP_VALUE, ValidationStatus.NOT_CONFIGURED):
                    out.append(f"{section}.{k}: {v.status.value}")
        for r in self.safety_rules:
            for who, st in r.notify_status.items():
                if st not in (ValidationStatus.CLINICALLY_APPROVED, ValidationStatus.BUSINESS_RULE):
                    out.append(f"safety_rules.{r.rule_id}.notify.{who.value}: {st.value}")
        return out

    @property
    def max_consecutive_unsuccessful_plans(self) -> int:
        return int(self.plan_cycle["max_consecutive_unsuccessful_plans"].value)


def load_config(path: Path | str = DEFAULT_CONFIG_PATH) -> ClinicalSafetyConfig:
    return ClinicalSafetyConfig.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


def trusted_config() -> ClinicalSafetyConfig:
    """The AUTHORITATIVE safety configuration: the shipped, validated config file, read fresh on every call.

    Safety decisions that notify people (record_critical_event) take their rules from here, never from a rule or
    config object supplied by the caller. A fresh copy is returned so no caller can modify a shared instance.
    """
    return load_config(DEFAULT_CONFIG_PATH)


def revalidated(config: ClinicalSafetyConfig) -> ClinicalSafetyConfig:
    """Re-run every validator. model_copy(update=...) / model_construct() skip validation, so a config built that
    way could break the safety invariants (e.g. a critical rule that no longer alerts the doctor)."""
    return ClinicalSafetyConfig.model_validate(config.model_dump(mode="json"))


def weakening_problems(config: ClinicalSafetyConfig, trusted: ClinicalSafetyConfig) -> list[str]:
    """Ways in which `config` could classify a reading LESS strictly than `trusted`. Empty list = may be used.

    Allowed (cannot downgrade a reading):
      * a trusted threshold left as is, or set to null (the rules using it become unusable -> 'unclassified');
      * a threshold the trusted config leaves null AND no trusted rule uses (only extra rules can use it);
      * extra rules checked AFTER every trusted rule of the same kind (the config validator already forces
        critical rules ahead of abnormal ones).
    Refused: any other threshold value, a trusted rule that is missing or changed in any way, and an extra rule
    whose priority is lower than or EQUAL to a trusted rule of its kind (equal priorities run in list order, so an
    extra rule could catch the reading first and replace the trusted rule's notification window).
    """
    problems = []
    trusted_refs = {ref for r in trusted.safety_rules
                    for ref in (r.threshold_ref, r.min_occurrences_ref, r.within_minutes_ref, r.max_reading_age_ref) if ref}
    for key, tv in trusted.thresholds.items():
        cv = config.thresholds.get(key)
        if cv is None:
            problems.append(f"threshold {key} is missing")
        elif cv.value is None:
            continue                                     # unconfigured -> fail-safe 'unclassified'
        elif tv.value is None:
            if key in trusted_refs:
                problems.append(f"threshold {key} is not configured in the trusted config and cannot be set by a caller")
        elif cv.value != tv.value:
            problems.append(f"threshold {key} = {cv.value} differs from the trusted value {tv.value}")
    mine = {r.rule_id: r for r in config.safety_rules}
    for r in trusted.safety_rules:
        if r.rule_id not in mine:
            problems.append(f"trusted rule {r.rule_id} is missing")
        elif mine[r.rule_id].model_dump(mode="json") != r.model_dump(mode="json"):
            problems.append(f"trusted rule {r.rule_id} was changed")
    trusted_ids = {r.rule_id for r in trusted.safety_rules}
    for r in config.safety_rules:
        if r.rule_id in trusted_ids:
            continue
        ahead = [t.rule_id for t in trusted.safety_rules if t.kind == r.kind and r.priority <= t.priority]
        if ahead:
            problems.append(f"extra rule {r.rule_id} (priority {r.priority}) would be checked before or together "
                            f"with trusted rule(s) {', '.join(ahead)}")
    return problems


def checked_config(config: ClinicalSafetyConfig | None) -> ClinicalSafetyConfig:
    """The configuration classification may use: the trusted one when None, otherwise `config` re-validated and
    proven not to weaken the trusted one (UntrustedConfiguration otherwise)."""
    trusted = trusted_config()
    if config is None:
        return trusted
    config = revalidated(config)
    problems = weakening_problems(config, trusted)
    if problems:
        raise UntrustedConfiguration("safety configuration would weaken the trusted configuration: " + "; ".join(problems))
    return config


# metrics the outcome rules may refer to (kept here so the config and the Plan contract agree)
OUTCOME_METRICS = [m.value for m in GlucoseMetric]
