"""PlanCycleState (C) and the business rules of the plan cycle.

Business rules implemented (from the Generate My Plan requirements)
1. One active plan per patient. The same client request_id never creates a second plan (idempotency).
2. A plan whose glucose outcome is NOT_MET is "unsuccessful". Consecutive unsuccessful plans are counted:
     1st -> exactly ONE adapted second plan becomes available
     2nd -> medical escalation: doctor AND caregiver alerted, patient informed, NO automatic third plan
3. INSUFFICIENT_DATA never counts as unsuccessful (it is never recorded as a clinical failure).
4. Adherence is recorded separately and never changes the count; it only hints how to adapt tasks. Its class
   (adherent / low_adherence / unknown, see classify_adherence) is recorded with every evaluation.
5. A critical glucose event escalates IMMEDIATELY at any time, interrupting the active plan.
6. Each escalation alerts each recipient once (dedupe keys); repeated critical readings of the same open
   episode are attached to the existing escalation instead of creating new alerts.
7. A plan escalation is closed only when a doctor records medical follow-up; then a new cycle may start.
8. GMP 2.0.0 (M1): AT MOST TWO PLANS PER CYCLE (plans_in_cycle, counted when a plan STARTS):
     P1 = the initial plan; P2 = the single adapted plan, available after P1 ended without 'met' (not met,
     insufficient data, not evaluated, or interrupted by a critical event - an interrupted plan uses its slot).
     After P1 with insufficient data, P2 also needs enough information to adapt it (else: missing information).
     P2 ending without 'met' -> no third plan, ever: a plan-limit escalation (cycle_plan_limit) - or, for two
     unsuccessful plans, the consecutive escalation - sends the patient to the doctor. A critical event that
     interrupts P2 creates ONLY its critical escalation; the doctor's follow-up of it then starts a new cycle.
     A follow-up of a critical event that interrupted P1 leaves the remaining P2 slot usable (D4 = A).
     'met' ends the cycle (a new one starts, no doctor review needed).

All functions are pure: they take a state and return a NEW state (+ a decision). Storage must save the new
state with a compare-and-set on `revision`, so two parallel requests cannot both succeed.
"""
from __future__ import annotations

import json
import math
import re
import uuid
from datetime import datetime, timedelta
from enum import Enum

from pydantic import AwareDatetime, Field, model_validator

from .common import SCHEMA_VERSION, Contract, PlanDuration, Recipient
from .plan import (AdherenceEvaluation, AdherenceLevel, OutcomeEvaluation, OutcomeResult, Plan, PlanKind, PlanStatus,
                   check_outcome_against_plan)
from .safety_config import (ClinicalSafetyConfig, Comparison, DeliveryChannel, RuleKind, SafetyRule, checked_config,
                            trusted_config)
from .trust import TrustError, TrustedCareTeam, VerifiedEpisode, VerifiedPlanEvaluation, require_care_team

MAX_CONSECUTIVE_UNSUCCESSFUL = 2      # business rule (also asserted by the safety config)
MAX_PLANS_PER_CYCLE = 2               # GMP 2.0.0 (M1): P1 + the one adapted P2; never a third automatic plan

# Same tolerance the backend already applies when it accepts readings (app/routers/glucose.py ReadingIn._not_future):
# a reading time up to 5 minutes ahead of the server clock is device clock skew; anything later is rejected.
# This is an existing app value, not a clinical one. tests/test_gmp_backend_alignment.py keeps the two in step.
FUTURE_READING_TOLERANCE = timedelta(minutes=5)


# ------------------------------------------------------------------------------------------ records
class CareTeam(Contract):
    doctor_id: str | None = None
    caregiver_id: str | None = None
    caregiver_link_active: bool = False


class SafetyFlag(Contract):
    flag_id: str
    rule_id: str
    severity: str = Field(pattern="^(critical|warning)$")
    detected_at: AwareDatetime
    episode_id: str = Field(description="one episode = consecutive readings inside the same band")
    reading_ids: list[str] = Field(min_length=1)
    values_mg_dl: list[float] = Field(min_length=1)
    status: str = Field("open", pattern="^(open|monitoring|escalated|recorded_late|resolved)$",
                        description="monitoring = abnormal, recorded only; recorded_late = too old to notify anyone")


class CycleStatus(str, Enum):
    READY_FOR_INITIAL_PLAN = "ready_for_initial_plan"
    PLAN_ACTIVE = "plan_active"
    ADAPTED_PLAN_ELIGIBLE = "adapted_plan_eligible"
    DATA_COLLECTION_REQUIRED = "data_collection_required"
    ESCALATION_REQUIRED = "escalation_required"                # alerts not yet all delivered
    AWAITING_MEDICAL_FOLLOW_UP = "awaiting_medical_follow_up"  # alerts delivered, waiting for the doctor


ESCALATED = {CycleStatus.ESCALATION_REQUIRED, CycleStatus.AWAITING_MEDICAL_FOLLOW_UP}
_ESCALATION_KEY_PREFIXES = ("unsuccessful_plans", "critical", "plan_limit")  # dedupe keys "<prefix>:<patient_id>:..."


class EscalationReason(str, Enum):
    CONSECUTIVE_UNSUCCESSFUL_PLANS = "consecutive_unsuccessful_plans"
    CRITICAL_GLUCOSE_EVENT = "critical_glucose_event"
    CYCLE_PLAN_LIMIT = "cycle_plan_limit"    # 2.0.0: both plans of the cycle used, P2 not 'met' (and not two NOT_MET)


CYCLE_RESTARTING_REASONS = (EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS, EscalationReason.CYCLE_PLAN_LIMIT)


class AdherenceClass(str, Enum):
    """2.0.0: recorded with every evaluation, separately from the glucose outcome. Never inferred from missing data."""
    ADHERENT = "adherent"
    LOW_ADHERENCE = "low_adherence"
    UNKNOWN = "unknown"


def classify_adherence(adherence) -> AdherenceClass:
    """The approved mapping (M1 decision R5): confirmed -> adherent; partial -> low_adherence; no_evidence -> unknown
    (missing evidence is NOT non-adherence); unknown or no evaluation -> unknown."""
    level = getattr(adherence, "level", None)
    if level == AdherenceLevel.CONFIRMED:
        return AdherenceClass.ADHERENT
    if level == AdherenceLevel.PARTIAL:
        return AdherenceClass.LOW_ADHERENCE
    return AdherenceClass.UNKNOWN


class DeliveryStatus(str, Enum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"                     # will be retried
    NOT_APPLICABLE = "not_applicable"     # e.g. no caregiver linked


class AlertDelivery(Contract):
    recipient: Recipient
    channel: DeliveryChannel = Field(description="existing_alert_service = link the alert alerts_service.py already "
                                                 "created (never send a second one); plan_escalation = new notification")
    status: DeliveryStatus
    dedupe_key: str
    external_alert_id: str | None = Field(None, description="id of the alert in the backend `alerts` collection")
    attempts: int = Field(0, ge=0)
    last_attempt_at: AwareDatetime | None = None
    sent_at: AwareDatetime | None = None
    detail: str | None = None


class EscalationEvidence(Contract):
    """What the doctor receives: why, which plans, which readings / flags, which data snapshot."""
    summary: str
    plan_ids: list[str] = Field(default_factory=list)
    safety_flag_ids: list[str] = Field(default_factory=list)
    reading_ids: list[str] = Field(default_factory=list)
    snapshot_id: str | None = None


class Escalation(Contract):
    escalation_id: str
    reason: EscalationReason
    rule_id: str | None = None
    episode_id: str | None = Field(None, description="critical events: the glucose episode this escalation covers")
    triggered_at: AwareDatetime
    dedupe_key: str
    evidence: EscalationEvidence
    deliveries: list[AlertDelivery]
    acknowledged_by: str | None = None
    acknowledged_at: AwareDatetime | None = None

    @property
    def delivered(self) -> bool:
        """Every required notification was sent. A doctor or caregiver delivery that is NOT_APPLICABLE (no verified
        doctor / no active caregiver) is NOT a successful notification: the escalation stays 'escalation_required'
        (visible as unresolved) until the doctor closes it. What to do for patients without a doctor or caregiver is a
        supervisor decision; until then such escalations are never reported as fully delivered."""
        return all(d.status == DeliveryStatus.SENT
                   or (d.status == DeliveryStatus.NOT_APPLICABLE and d.recipient == Recipient.PATIENT)
                   for d in self.deliveries)


class PlanOutcomeRecord(Contract):
    plan_id: str
    kind: PlanKind
    sequence_in_cycle: int
    duration: PlanDuration
    outcome_result: OutcomeResult
    adherence_level: AdherenceLevel | None
    counted_as_unsuccessful: bool
    recorded_at: AwareDatetime
    note: str | None = None
    adherence_class: AdherenceClass | None = Field(None, description=(
        "2.0.0: set by an evaluation (classify_adherence); null for a critical-event interruption (not an evaluation)"))
    cycle_id: str | None = Field(None, description=(
        "2.0.0 (D-c): the cycle the plan belonged to (= its plan document's cycle_id). Set for every record written "
        "under 2.0.0; null only for a legacy (1.0.0) record whose cycle cannot be established from the stored history"))


class PlanCycleState(Contract):
    schema_version: str = SCHEMA_VERSION
    patient_id: str
    cycle_id: str
    cycle_number: int = Field(1, ge=1)
    status: CycleStatus = CycleStatus.READY_FOR_INITIAL_PLAN
    active_plan_id: str | None = None
    active_plan_kind: PlanKind | None = None
    active_plan_duration: PlanDuration | None = None
    consecutive_unsuccessful_plans: int = Field(0, ge=0, le=MAX_CONSECUTIVE_UNSUCCESSFUL)
    plans_in_cycle: int = Field(0, ge=0, le=MAX_PLANS_PER_CYCLE, description=(
        "2.0.0: plans STARTED in this cycle (P1 = 1, P2 = 2); an interrupted plan keeps its slot; reset only when a "
        "new cycle starts"))
    adapted_second_plan_available: bool = False
    data_collection_focus: bool = False
    open_escalations: list[Escalation] = Field(default_factory=list)
    escalation_history: list[Escalation] = Field(default_factory=list)
    plan_history: list[PlanOutcomeRecord] = Field(default_factory=list, description="all plans, all cycles")
    processed_request_ids: dict[str, str] = Field(default_factory=dict, description="request_id -> plan_id")
    evaluated_plan_ids: list[str] = Field(default_factory=list)
    revision: int = Field(0, ge=0, description="incremented on every change; storage compares-and-sets it")
    updated_at: AwareDatetime | None = None
    migrated_from: str | None = Field(None, description=(
        "2.0.0 (D-b): set only when this state's lineage was read from an older stored version (e.g. '1.0.0'); never "
        "changed afterwards. It permits exactly the legacy shapes 2.0.0 transitions never produce: an initial plan "
        "occupying a later slot, legacy records without a cycle, and a fail-closed exhausted cycle"))

    @model_validator(mode="after")
    def _consistent(self):
        if (self.status == CycleStatus.PLAN_ACTIVE) != (self.active_plan_id is not None):
            raise ValueError("status plan_active <=> active_plan_id is set")
        if self.active_plan_id and not (self.active_plan_kind and self.active_plan_duration):
            raise ValueError("an active plan needs active_plan_kind and active_plan_duration")
        if self.active_plan_id is None and (self.active_plan_kind is not None or self.active_plan_duration is not None):
            # F3 (4.2 review, second half): the three active-plan fields are set together or not at all
            raise ValueError("without an active plan, active_plan_kind and active_plan_duration must be None")
        if self.adapted_second_plan_available and self.consecutive_unsuccessful_plans != 1:
            raise ValueError("an adapted second plan is only available after exactly one unsuccessful plan")
        if (self.status in ESCALATED) != bool(self.open_escalations):
            raise ValueError("escalation statuses <=> at least one open escalation")
        if self.consecutive_unsuccessful_plans >= MAX_CONSECUTIVE_UNSUCCESSFUL and not any(
                e.reason == EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS for e in self.open_escalations):
            raise ValueError("two unsuccessful plans require an open consecutive-plans escalation")
        # 2.0.0 (M1): the two-plan limit
        legacy = self.migrated_from is not None
        if legacy and (self.migrated_from == SCHEMA_VERSION or not self.migrated_from.strip()):
            raise ValueError("migrated_from names an OLDER released version (or is null)")
        if self.active_plan_id is not None and self.active_plan_kind is not None:
            slot = 2 if self.active_plan_kind == PlanKind.ADAPTED_SECOND else 1
            legacy_later_slot = (legacy and self.active_plan_kind == PlanKind.INITIAL       # D-b, migrated states only
                                 and self.plans_in_cycle == MAX_PLANS_PER_CYCLE)
            if self.plans_in_cycle != slot and not legacy_later_slot:
                raise ValueError(f"an active {self.active_plan_kind.value} plan is plan {slot} of its cycle: "
                                 f"plans_in_cycle must be {slot}")
        if (self.active_plan_id is None and self.plans_in_cycle >= MAX_PLANS_PER_CYCLE and not self.open_escalations
                and not legacy):                                     # D-a: a fail-closed legacy cycle has no escalation
            raise ValueError("both plans of the cycle are used: the doctor must be involved (an open escalation)")
        # D-c: explicit cycle attribution. The plans started in this cycle are its attributed records + the active plan.
        if not legacy and any(r.cycle_id is None for r in self.plan_history):
            raise ValueError("every plan_history record needs its cycle_id (only migrated legacy records may lack it)")
        attributed = sum(1 for r in self.plan_history if r.cycle_id == self.cycle_id)
        started = attributed + (1 if self.active_plan_id is not None else 0)
        if not legacy and self.plans_in_cycle != started:
            raise ValueError(f"plans_in_cycle must be the plans started in this cycle ({started}: its records + the "
                             f"active plan), got {self.plans_in_cycle}")
        if legacy and self.plans_in_cycle < min(started, MAX_PLANS_PER_CYCLE):    # never fewer than the evidence
            raise ValueError(f"a migrated state cannot count fewer plans than its history shows ({started})")
        if self.adapted_second_plan_available and self.plans_in_cycle != 1:
            raise ValueError("an adapted second plan is only available while exactly one plan of the cycle is used")
        if self.consecutive_unsuccessful_plans > self.plans_in_cycle:
            raise ValueError("a cycle cannot have more unsuccessful plans than plans")
        if self.data_collection_focus and self.plans_in_cycle != 1:
            raise ValueError("the data-collection focus applies only to the cycle's second plan")
        return self

    @property
    def escalation_triggered(self) -> bool:
        return bool(self.open_escalations)


# ------------------------------------------------------------------------------------------ errors & decisions
class CycleError(Exception):
    pass


class InvalidReading(ValueError):
    """A glucose value or time that cannot be classified (NaN, infinity, negative, not a number, future time ...).
    Raised instead of returning a classification, so an invalid reading can never come back as 'normal'."""


def _valid_number(value, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidReading(f"{what} must be a number, got {type(value).__name__}")
    try:
        as_float = float(value)                  # an int too large for a float raises OverflowError
    except OverflowError as e:
        raise InvalidReading(f"{what} is too large to be a glucose value") from e
    if not math.isfinite(as_float):
        raise InvalidReading(f"{what} must be a finite number, got {value!r}")
    if as_float < 0:
        raise InvalidReading(f"{what} cannot be negative, got {value!r}")
    return as_float


class RequestOutcome(str, Enum):
    ALLOWED = "allowed"
    DUPLICATE_REQUEST = "duplicate_request"            # same request_id already created a plan
    ACTIVE_PLAN_EXISTS = "active_plan_exists"
    MEDICAL_FOLLOW_UP_REQUIRED = "medical_follow_up_required"
    PLAN_LIMIT_REACHED = "plan_limit_reached"                  # 2.0.0: both plans of the cycle are used (never a P3)
    MISSING_INFORMATION_REQUIRED = "missing_information_required"   # 2.0.0: P2 after insufficient data needs more info


class PlanRequestDecision(Contract):
    outcome: RequestOutcome
    allowed: bool
    plan_kind: PlanKind | None = None
    sequence_in_cycle: int | None = None
    data_collection_focus: bool = False
    existing_plan_id: str | None = None
    message: str


class NextStep(str, Enum):
    NEW_INITIAL_PLAN_AVAILABLE = "new_initial_plan_available"
    ADAPTED_SECOND_PLAN_AVAILABLE = "adapted_second_plan_available"
    DATA_COLLECTION_PLAN_AVAILABLE = "data_collection_plan_available"
    MEDICAL_ESCALATION = "medical_escalation"


class AdaptationHint(str, Enum):           # derived from ADHERENCE only, never from glucose
    SIMPLIFY_TASKS = "simplify_tasks"
    KEEP_OR_PROGRESS = "keep_or_progress"
    COLLECT_MORE_EVIDENCE = "collect_more_evidence"


class EvaluationDecision(Contract):
    duplicate: bool = False
    counted_as_unsuccessful: bool
    consecutive_unsuccessful_plans: int
    next_step: NextStep
    adaptation_hint: AdaptationHint | None
    escalation_id: str | None = None
    adherence_class: AdherenceClass | None = None       # 2.0.0: recorded separately from the glucose outcome
    plans_in_cycle: int | None = None                   # 2.0.0: after this evaluation (0 = a new cycle started)


class CriticalDecision(Contract):
    duplicate: bool
    escalation_id: str
    interrupted_plan_id: str | None = None
    deliveries_to_send: list[Recipient]


# ------------------------------------------------------------------------------------------ helpers
def new_cycle_state(patient_id: str, now: datetime) -> PlanCycleState:
    return PlanCycleState(patient_id=patient_id, cycle_id=f"cyc_{uuid.uuid4().hex[:12]}", updated_at=now)


# ------------------------------------------------------------------------------------------ T0 genesis validation
# U1 Step 4 (mini-task 4.1). A generated cycle id: "cyc_" + 12 lowercase hex (uuid4), as built by new_cycle_state and
# by the two cycle-restart transitions.
_GENERATED_CYCLE_ID = re.compile(r"cyc_[0-9a-f]{12}")     # used with fullmatch ("$" would accept a trailing "\n")


class InvalidGenesis(CycleError):
    """A revision-0 cycle state that is not a fresh new_cycle_state(). `problems` lists every violation as
    "<field>: <reason>"; nothing is stored."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("invalid genesis cycle state: " + "; ".join(problems))


_MISSING = object()             # a field absent from a model_construct() state (reading it would raise AttributeError)


def validate_genesis(state: PlanCycleState, patient_id: str | None = None) -> None:
    """T0: `state` must have exactly the initial structure new_cycle_state() produces - revision 0, cycle 1, a
    generated cycle id, status ready_for_initial_plan, no active plan, counter 0, no focus / adapted plan, and no
    history, escalations, request ids or evaluated plans. Raises InvalidGenesis listing every violation.

    `patient_id` (optional): the id the caller asked for. The state's patient_id must then be EXACTLY that string - the
    model strips whitespace, so e.g. "patA " would otherwise give a state of patient "patA" stored under the record id
    "patA _00000000" (4.1 follow-up W1). No id format is imposed, only exact consistency.

    Field-by-field on purpose (not just re-validation): model_copy() / model_construct() skip the model validators. A
    field missing from a model_construct() state is reported as "<field>: missing" (W2), never as AttributeError."""
    if not isinstance(state, PlanCycleState):
        raise InvalidGenesis([f"state: must be a PlanCycleState, got {type(state).__name__}"])
    p = []

    def get(field):
        value = getattr(state, field, _MISSING)
        if value is _MISSING:
            p.append(f"{field}: missing")
        return value

    version = get("schema_version")
    if version is not _MISSING and version != SCHEMA_VERSION:
        p.append(f"schema_version: must be {SCHEMA_VERSION!r}, got {version!r}")
    pid = get("patient_id")
    if pid is not _MISSING:
        if not isinstance(pid, str) or not pid.strip():
            p.append("patient_id: must be a non-empty string")
        elif patient_id is not None and (type(patient_id) is not str or pid != patient_id):
            p.append(f"patient_id: the state's patient_id {pid!r} is not exactly the requested id {patient_id!r}")
    cycle_id = get("cycle_id")
    if cycle_id is not _MISSING and (not isinstance(cycle_id, str) or not _GENERATED_CYCLE_ID.fullmatch(cycle_id)):
        p.append(f"cycle_id: must be a generated id 'cyc_' + 12 lowercase hex, got {cycle_id!r}")
    expected = {"revision": 0, "cycle_number": 1, "status": CycleStatus.READY_FOR_INITIAL_PLAN,
                "active_plan_id": None, "active_plan_kind": None, "active_plan_duration": None,
                "consecutive_unsuccessful_plans": 0, "plans_in_cycle": 0, "adapted_second_plan_available": False,
                "data_collection_focus": False, "migrated_from": None, "open_escalations": [], "escalation_history": [],
                "plan_history": [], "processed_request_ids": {}, "evaluated_plan_ids": []}
    for field, value in expected.items():
        actual = get(field)
        if actual is not _MISSING and (type(actual) is not type(value) or actual != value):   # 0 vs False, [] vs ()
            p.append(f"{field}: must be {value!r} in a genesis state, got {actual!r}")
    t = get("updated_at")
    if t is not _MISSING and (not isinstance(t, datetime) or t.tzinfo is None or t.utcoffset() is None):
        p.append(f"updated_at: must be a timezone-aware datetime, got {t!r}")
    if p:
        raise InvalidGenesis(p)


def _next(state: PlanCycleState, now: datetime, **changes) -> PlanCycleState:
    data = state.model_dump()
    data.update(changes)
    data["revision"] = state.revision + 1
    data["updated_at"] = now
    return PlanCycleState.model_validate(data)


def _trusted_team(care_team, patient_id: str) -> TrustedCareTeam:
    try:
        return require_care_team(care_team, patient_id)
    except TrustError as e:
        raise CycleError(str(e)) from e


def _deliveries(recipients: list[Recipient], care: TrustedCareTeam, key: str,
                channels: dict[Recipient, DeliveryChannel] | None = None) -> list[AlertDelivery]:
    out = []
    for r in recipients:
        missing = (r == Recipient.DOCTOR and not care.doctor_id) or \
                  (r == Recipient.CAREGIVER and not (care.caregiver_id and care.caregiver_link_active))
        channel = (channels or {}).get(r, DeliveryChannel.PLAN_ESCALATION)
        out.append(AlertDelivery(recipient=r, channel=channel, dedupe_key=f"{key}:{r.value}",
                                 status=DeliveryStatus.NOT_APPLICABLE if missing else DeliveryStatus.PENDING,
                                 detail=_missing_detail(r, care) if missing else None))
    return out


def _missing_detail(r: Recipient, care: TrustedCareTeam) -> str:
    why = [p for p in care.problems if p.startswith(r.value)]
    return f"no active {r.value} linked" + (f" ({'; '.join(why)})" if why else "")


def _status_after_escalations(plans_in_cycle: int, data_focus: bool) -> CycleStatus:
    """The status with no active plan and no open escalation. 2.0.0: it follows from the plans used in this cycle
    (one used -> the adapted second plan is next) and the data-collection focus - no longer from the unsuccessful count
    (P1 may have ended without being unsuccessful: insufficient data, not evaluated, interrupted)."""
    if data_focus:
        return CycleStatus.DATA_COLLECTION_REQUIRED
    return CycleStatus.ADAPTED_PLAN_ELIGIBLE if plans_in_cycle == 1 else CycleStatus.READY_FOR_INITIAL_PLAN


def _adaptation_hint(adherence: AdherenceEvaluation | None) -> AdaptationHint:
    if adherence is None or adherence.level == AdherenceLevel.UNKNOWN:
        return AdaptationHint.COLLECT_MORE_EVIDENCE
    if adherence.level in (AdherenceLevel.NO_EVIDENCE, AdherenceLevel.PARTIAL):
        return AdaptationHint.SIMPLIFY_TASKS
    return AdaptationHint.KEEP_OR_PROGRESS


# ------------------------------------------------------------------------------------------ 1. requesting a plan
def check_plan_request(state: PlanCycleState, request_id: str, *,
                       adaptation_information_sufficient: bool = False) -> PlanRequestDecision:
    """Can a plan be generated now, and which kind? Does not change the state.

    2.0.0 two-plan limit: plans_in_cycle 0 -> P1 (initial); 1 -> P2 (the one adapted plan); 2 -> never (PLAN_LIMIT_
    REACHED; the model already requires an open escalation then, so MEDICAL_FOLLOW_UP_REQUIRED normally answers first).
    After P1 ended with insufficient data (data-collection focus), P2 is allowed only when the caller has established
    that enough information exists to adapt it safely (`adaptation_information_sufficient=True`); otherwise
    MISSING_INFORMATION_REQUIRED. No sufficiency rule is configured yet, so the default is False (fail closed)."""
    if request_id in state.processed_request_ids:
        return PlanRequestDecision(outcome=RequestOutcome.DUPLICATE_REQUEST, allowed=False,
                                   existing_plan_id=state.processed_request_ids[request_id],
                                   message="This request already created a plan; returning the existing plan.")
    if state.status in ESCALATED:
        return PlanRequestDecision(outcome=RequestOutcome.MEDICAL_FOLLOW_UP_REQUIRED, allowed=False,
                                   message="Medical follow-up is needed before a new plan can be generated.")
    if state.active_plan_id:
        return PlanRequestDecision(outcome=RequestOutcome.ACTIVE_PLAN_EXISTS, allowed=False,
                                   existing_plan_id=state.active_plan_id,
                                   message="You already have an active plan.")
    used = state.plans_in_cycle
    if type(used) is not int or used >= MAX_PLANS_PER_CYCLE:
        return PlanRequestDecision(outcome=RequestOutcome.PLAN_LIMIT_REACHED, allowed=False,
                                   message="Both plans of this cycle have been used. Your doctor needs to review "
                                           "before a new plan can start.")
    second = used == 1
    if second and state.data_collection_focus and adaptation_information_sufficient is not True:
        return PlanRequestDecision(outcome=RequestOutcome.MISSING_INFORMATION_REQUIRED, allowed=False,
                                   data_collection_focus=True,
                                   message="More information is needed before your adapted plan can be prepared.")
    return PlanRequestDecision(outcome=RequestOutcome.ALLOWED, allowed=True,
                               plan_kind=PlanKind.ADAPTED_SECOND if second else PlanKind.INITIAL,
                               sequence_in_cycle=2 if second else 1,
                               data_collection_focus=state.data_collection_focus,
                               message="Adapted second plan." if second else "New plan.")


def register_plan_start(state: PlanCycleState, *, plan_id: str, request_id: str, kind: PlanKind,
                        duration: PlanDuration, now: datetime,
                        adaptation_information_sufficient: bool = False) -> PlanCycleState:
    decision = check_plan_request(state, request_id,
                                  adaptation_information_sufficient=adaptation_information_sufficient)
    if decision.outcome == RequestOutcome.DUPLICATE_REQUEST and decision.existing_plan_id == plan_id:
        return state                                                     # idempotent replay
    if not decision.allowed:
        raise CycleError(decision.outcome.value)
    if kind != decision.plan_kind:
        raise CycleError(f"expected a {decision.plan_kind.value} plan, got {kind.value}")
    return _next(state, now, status=CycleStatus.PLAN_ACTIVE, active_plan_id=plan_id, active_plan_kind=kind,
                 active_plan_duration=duration, data_collection_focus=False,
                 adapted_second_plan_available=False,          # the one adapted attempt is now in use
                 plans_in_cycle=state.plans_in_cycle + 1,      # 2.0.0: the slot is used from the START
                 processed_request_ids={**state.processed_request_ids, request_id: plan_id})


# ------------------------------------------------------------------------------------------ T1 plan-start validation
# U1 Step 4 (mini-task 4.2). Structural only: it proves a successor has exactly the shape register_plan_start() gives
# for the STORED previous state - not that the start was authorized (Step 5). The stored plan record is checked by
# storage (it needs the store).

class InvalidCycleState(CycleError):
    """A proposed cycle-state successor that is not a valid, canonical PlanCycleState (it breaks the model's own rules,
    e.g. status plan_active without a plan, or would be normalised on reload). `problems` lists the reasons; nothing is
    stored. (U1 Step 4.2 review, F1.)"""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("invalid cycle state: " + "; ".join(problems))


class InvalidPlanStart(CycleError):
    """A cycle-state successor that changes request ids or the active plan but is not a legitimate plan start (T1).
    `problems` lists every violation as "<field>: <reason>"; nothing is stored."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("invalid plan start: " + "; ".join(problems))


def _active_plan(state: PlanCycleState) -> tuple:
    return (getattr(state, "active_plan_id", _MISSING), getattr(state, "active_plan_kind", _MISSING),
            getattr(state, "active_plan_duration", _MISSING))


def _plain_request_ids(value) -> bool:
    """Exactly a dict of str -> str (no subclass with its own __eq__ / keys / values)."""
    return type(value) is dict and all(type(k) is str and type(v) is str for k, v in dict.items(value))


def _plain_active_plan(state: PlanCycleState) -> bool:
    plan_id, kind, duration = _active_plan(state)
    return ((plan_id is None or type(plan_id) is str) and (kind is None or type(kind) is PlanKind)
            and (duration is None or type(duration) is PlanDuration))


def is_plan_start(previous: PlanCycleState, new: PlanCycleState) -> bool:
    """D1 trigger: the request ids changed, OR the new state has an active plan whose (id, kind, duration) differs from
    the previous active plan (a start, an X->Y swap, or a kind / duration change while active). A plan that is CLOSED
    (active -> none) is not a plan start.

    F2 (4.2 review): change detection never relies on the values' own __eq__. If the request ids or the active-plan
    fields are not of the exact plain types (dict of str -> str; str / PlanKind / PlanDuration / None), the change
    cannot be compared reliably and is treated as a plan start - so it is VALIDATED (and rejected unless genuine).
    Plain dicts are compared with dict.__eq__ itself, plain values with their own exact types."""
    old_ids = getattr(previous, "processed_request_ids", _MISSING)
    new_ids = getattr(new, "processed_request_ids", _MISSING)
    if not (_plain_request_ids(old_ids) and _plain_request_ids(new_ids)
            and _plain_active_plan(previous) and _plain_active_plan(new)):
        return True
    if dict.__eq__(old_ids, new_ids) is not True:
        return True
    return new.active_plan_id is not None and _active_plan(new) != _active_plan(previous)


def validate_plan_start(previous: PlanCycleState, new: PlanCycleState) -> tuple[str, str]:
    """T1: `new` must be exactly what register_plan_start() produces from `previous` (the stored state) for the one
    request id it adds. Returns (request_id, plan_id); raises InvalidPlanStart listing every violation.

    The transition rules are not duplicated: after the request-id / plan-id / timestamp / eligibility checks, the real
    register_plan_start() is REPLAYED with the extracted ids, the proposed kind and duration and now=new.updated_at,
    and the replayed state must equal `new` field by field (exact types)."""
    p: list[str] = []
    old_ids = getattr(previous, "processed_request_ids", _MISSING)
    new_ids = getattr(new, "processed_request_ids", _MISSING)
    if not (_plain_request_ids(old_ids) and _plain_request_ids(new_ids)):
        raise InvalidPlanStart(["processed_request_ids: must be a plain dict of str -> str in both states"])
    removed = sorted(k for k in old_ids if k not in new_ids)
    modified = sorted(k for k in old_ids if k in new_ids and new_ids[k] != old_ids[k])
    added = [k for k in new_ids if k not in old_ids]
    if removed:
        p.append(f"processed_request_ids: existing request ids were removed: {removed}")
    if modified:
        p.append(f"processed_request_ids: existing request ids were changed: {modified}")
    if len(added) != 1:
        p.append(f"processed_request_ids: a plan start adds exactly one request id, got {len(added)}")
    if getattr(previous, "active_plan_id", None) is not None:
        p.append(f"previous: already has an active plan {previous.active_plan_id!r}; no plan can be started")
    elif getattr(previous, "status", None) in ESCALATED:
        p.append("previous: medical follow-up is required; no plan can be started")
    if p:
        raise InvalidPlanStart(p)

    request_id = added[0]
    plan_id = new_ids[request_id]
    if type(request_id) is not str or not request_id:
        p.append(f"processed_request_ids: the new request id must be a non-empty str, got {request_id!r}")
    if type(plan_id) is not str or plan_id != getattr(new, "active_plan_id", _MISSING):
        p.append(f"processed_request_ids: the new entry's plan id {plan_id!r} is not the active plan id "
                 f"{getattr(new, 'active_plan_id', None)!r}")
    used_by = sorted(k for k, v in old_ids.items() if v == plan_id)
    if used_by:
        p.append(f"processed_request_ids: plan id {plan_id!r} was already started by request(s) {used_by}")
    kind, duration = getattr(new, "active_plan_kind", None), getattr(new, "active_plan_duration", None)
    if not isinstance(kind, PlanKind):
        p.append(f"active_plan_kind: must be a PlanKind, got {kind!r}")
    if not isinstance(duration, PlanDuration):
        p.append(f"active_plan_duration: must be a PlanDuration, got {duration!r}")
    t = getattr(new, "updated_at", None)
    if not isinstance(t, datetime) or t.tzinfo is None or t.utcoffset() is None:
        p.append(f"updated_at: must be a timezone-aware datetime, got {t!r}")
    if p:
        raise InvalidPlanStart(p)

    try:                                                     # the real transition, on the stored previous state
        expected = register_plan_start(previous, plan_id=plan_id, request_id=request_id, kind=kind, duration=duration,
                                       now=t)
    except CycleError as e:                                  # eligibility was checked above: this is the kind rule
        raise InvalidPlanStart([f"active_plan_kind: {e}"]) from e
    except ValueError as e:                                  # the replayed state is not a valid PlanCycleState
        raise InvalidPlanStart([f"state: the replayed plan start is invalid: {str(e).splitlines()[0]}"]) from e
    for field in PlanCycleState.model_fields:
        want, got = getattr(expected, field), getattr(new, field, _MISSING)
        if type(want) is not type(got) or want != got:
            p.append(f"{field}: a plan start gives {want!r}, got {'<missing>' if got is _MISSING else repr(got)}")
    if not p and expected.model_dump(mode="json") != new.model_dump(mode="json"):     # backstop (nested look-alikes)
        p.append("state: differs from the replayed plan start")
    if p:
        raise InvalidPlanStart(p)
    return request_id, plan_id


# ------------------------------------------------------------------------------------------ evaluation closures (4.3)
# U1 Step 4 (mini-task 4.3), H4 decision (5.1): until an approved evaluator exists, storage must reject every
# evaluation transition T2-T5 (met, insufficient_data / not_evaluated, not_met, consecutive not_met escalation). The
# ONLY closure of an active plan that may be stored is T6, the critical-event interruption (recorded as not_evaluated,
# never counted - it is not an evaluation). This section checks only what distinguishes that T6 shape from an
# evaluation result; the complete T6 validation (deliveries, dedupe keys, rule / episode, evidence details,
# escalation history) is mini-task 4.4. Structural only - not authorization, not reading authenticity (U3).

class EvaluationNotPermitted(CycleError):
    """A cycle-state successor that closes a plan or records a plan outcome in a way only an evaluation (T2-T5) does.
    Evaluation results cannot be stored until an approved evaluator exists (H4); a critical-event interruption (T6) is
    the only permitted closure. `problems` lists every violation as "<field>: <reason>"; nothing is stored."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("evaluation results cannot be stored until an approved evaluator exists: " + "; ".join(problems))


_INTERRUPTION_NOTE = re.compile(r"interrupted by critical event (\S+)")


def _plain_list(value, item_type) -> bool:
    """Exactly a list whose items are exactly `item_type` (no subclass with its own __eq__ / iteration)."""
    return type(value) is list and all(type(item) is item_type for item in list.__iter__(value))


def _json(model) -> dict | None:
    """The plain JSON data of a model (pydantic reads the underlying values, so a field value's own __eq__ cannot fake
    a comparison of this data); None if it cannot be serialised strictly."""
    try:
        return json.loads(json.dumps(model.model_dump(mode="json", warnings="error"), allow_nan=False))
    except (ValueError, TypeError, AttributeError):
        return None


def closes_a_plan(previous: PlanCycleState, new: PlanCycleState) -> bool:
    """E1 trigger (broad, fail-safe): the plan outcome history or the evaluated plan ids change, OR the previous active
    plan is gone. If any of these fields is not of its exact plain type (list of PlanOutcomeRecord, list of str; str /
    PlanKind / PlanDuration / None) the change cannot be compared reliably and counts as a closure - it is VALIDATED.
    Plain data is compared through its JSON form, never through the values' own __eq__."""
    for state in (previous, new):
        if not (_plain_list(getattr(state, "plan_history", _MISSING), PlanOutcomeRecord)
                and _plain_list(getattr(state, "evaluated_plan_ids", _MISSING), str) and _plain_active_plan(state)):
            return True
    old_records, new_records = [_json(r) for r in previous.plan_history], [_json(r) for r in new.plan_history]
    if None in old_records or None in new_records or old_records != new_records:   # unserialisable counts as changed
        return True
    if list.__eq__(previous.evaluated_plan_ids, new.evaluated_plan_ids) is not True:
        return True
    return previous.active_plan_id is not None and new.active_plan_id is None


def validate_critical_interruption(previous: PlanCycleState, new: PlanCycleState) -> None:
    """E2: a closure is stored ONLY if it has the shape record_critical_event() gives when it interrupts the active
    plan: the previous active plan X ends; exactly one record for X is appended (not_evaluated, not counted, no
    adherence, recorded at updated_at, note "interrupted by critical event <flag>"); X is appended to evaluated_plan_ids;
    exactly one new open escalation is appended, for a CRITICAL GLUCOSE EVENT, referencing X and that flag, triggered at
    updated_at; status escalation_required; and nothing an evaluation would change (counter, cycle, data-collection
    focus, adapted-plan availability) changes. Anything else - every T2-T5 shape included - raises
    EvaluationNotPermitted. `previous` is the stored state (storage passes it)."""
    p: list[str] = []
    for what, state in (("previous", previous), ("new", new)):
        for field, item in (("plan_history", PlanOutcomeRecord), ("evaluated_plan_ids", str),
                            ("open_escalations", Escalation)):
            if not _plain_list(getattr(state, field, _MISSING), item):
                p.append(f"{field}: must be a plain list of {item.__name__} in the {what} state")
        if not _plain_active_plan(state):
            p.append(f"active_plan_id: the {what} active plan must be plain str / PlanKind / PlanDuration values")
    if p:
        raise EvaluationNotPermitted(p)
    old, nd = _json(previous), _json(new)
    if old is None or nd is None:
        raise EvaluationNotPermitted(["state: cannot be serialised to plain data"])
    x = old["active_plan_id"]
    if x is None:
        raise EvaluationNotPermitted(["previous: has no active plan; plan outcome history and evaluated plan ids "
                                      "cannot change without one"])
    for field in ("active_plan_id", "active_plan_kind", "active_plan_duration"):
        if nd[field] is not None:
            p.append(f"{field}: a critical-event interruption ends the active plan (must be None)")

    flag = None
    old_hist, new_hist = old["plan_history"], nd["plan_history"]
    if len(new_hist) != len(old_hist) + 1 or new_hist[:len(old_hist)] != old_hist:
        p.append("plan_history: must keep every previous record unchanged and append exactly one")
    else:
        rec = new_hist[-1]
        want = {"plan_id": x, "kind": old["active_plan_kind"], "duration": old["active_plan_duration"],
                "sequence_in_cycle": 2 if old["active_plan_kind"] == PlanKind.ADAPTED_SECOND.value else 1,
                "outcome_result": OutcomeResult.NOT_EVALUATED.value, "adherence_level": None,
                "counted_as_unsuccessful": False, "recorded_at": nd["updated_at"], "adherence_class": None,
                "cycle_id": old["cycle_id"]}                         # D-c: the record belongs to the plan's cycle
        p += [f"plan_history: the new record's {k} must be {v!r} for a critical-event interruption, got {rec.get(k)!r}"
              for k, v in want.items() if rec.get(k) != v]
        note = _INTERRUPTION_NOTE.fullmatch(rec.get("note") or "")
        if not note:
            p.append(f"plan_history: the new record's note must be 'interrupted by critical event <flag>', "
                     f"got {rec.get('note')!r}")
        else:
            flag = note.group(1)
    if nd["evaluated_plan_ids"] != [*old["evaluated_plan_ids"], x]:
        p.append(f"evaluated_plan_ids: must be the previous ids with {x!r} appended")

    old_esc, new_esc = old["open_escalations"], nd["open_escalations"]
    if len(new_esc) != len(old_esc) + 1 or new_esc[:len(old_esc)] != old_esc:
        p.append("open_escalations: a critical-event interruption keeps every open escalation and appends exactly one")
    else:
        esc = new_esc[-1]
        if esc.get("reason") != EscalationReason.CRITICAL_GLUCOSE_EVENT.value:
            p.append(f"open_escalations: the new escalation must be a {EscalationReason.CRITICAL_GLUCOSE_EVENT.value}, "
                     f"got {esc.get('reason')!r}")
        evidence = esc.get("evidence") or {}
        if evidence.get("plan_ids") != [x]:
            p.append(f"open_escalations: the new escalation must reference the interrupted plan {x!r}, "
                     f"got {evidence.get('plan_ids')!r}")
        if flag is not None and flag not in (evidence.get("safety_flag_ids") or []):
            p.append(f"open_escalations: the new escalation must carry the interrupting flag {flag!r}")
        if esc.get("triggered_at") != nd["updated_at"]:
            p.append("open_escalations: the new escalation must be triggered at updated_at")
    if nd["status"] != CycleStatus.ESCALATION_REQUIRED.value:
        p.append(f"status: a critical-event interruption gives {CycleStatus.ESCALATION_REQUIRED.value!r}, "
                 f"got {nd['status']!r}")
    for field in ("consecutive_unsuccessful_plans", "cycle_id", "cycle_number", "data_collection_focus",
                  "adapted_second_plan_available", "plans_in_cycle",    # 2.0.0: the interrupted plan keeps its slot
                  "migrated_from"):                                     # D-b: the lineage marker never changes
        if nd[field] != old[field]:
            p.append(f"{field}: only an evaluation changes it; a critical-event interruption keeps {old[field]!r}")
    if p:
        raise EvaluationNotPermitted(p)


# 4.3 review F-1: an evaluation's side effects without the closure. Only an evaluation (T2-T5) or the doctor's
# follow-up of one changes these five fields or creates a consecutive_unsuccessful_plans escalation: T9 after such an
# escalation (counter 0, new cycle, focus / adapted flag False) and T9 closing the last escalation with counter 1
# (adapted flag True). Both follow-ups need an evaluation to have been stored first; under H4 (option (i)) they are
# deliberately not storable either - their pure transition functions are unchanged. A validated plan start (T1) is
# exempt: its replay already fixes every field.
_EVALUATION_FIELDS = (("consecutive_unsuccessful_plans", int), ("cycle_id", str), ("cycle_number", int),
                      ("data_collection_focus", bool), ("adapted_second_plan_available", bool),
                      ("plans_in_cycle", int))          # 2.0.0 (M1, R6): the plan counter is protected the same way


def _is_follow_up_cycle_restart(previous: PlanCycleState, new: PlanCycleState) -> bool:
    """2.0.0 decision R1: the doctor's follow-up (T9) of a critical event that interrupted P2 starts a new cycle. True
    only for exactly that shape, read from plain data: the stored state used both plans (plans_in_cycle exactly 2), has
    no active plan and exactly ONE open escalation, a critical-glucose one, which the successor moves into the history
    (no open escalation left). Whether the T9 itself is legitimate (acknowledgement, doctor, signature) is checked by
    the escalation rules (E5) and the Stage 5a authorization; this only decides which values the five fields must take."""
    prev_open, new_open = getattr(previous, "open_escalations", _MISSING), getattr(new, "open_escalations", _MISSING)
    prev_hist, new_hist = getattr(previous, "escalation_history", _MISSING), getattr(new, "escalation_history", _MISSING)
    if not all(_plain_list(v, Escalation) for v in (prev_open, new_open, prev_hist, new_hist)):
        return False
    plans = getattr(previous, "plans_in_cycle", _MISSING)
    if type(plans) is not int or plans != MAX_PLANS_PER_CYCLE or getattr(previous, "active_plan_id", _MISSING) is not None:
        return False
    if len(prev_open) != 1 or len(new_open) != 0 or len(new_hist) != len(prev_hist) + 1:
        return False
    moved, closed = _json(prev_open[0]), _json(new_hist[-1])
    return (moved is not None and closed is not None
            and moved.get("reason") == EscalationReason.CRITICAL_GLUCOSE_EVENT.value
            and closed.get("escalation_id") == moved.get("escalation_id"))


def validate_no_evaluation_effects(previous: PlanCycleState, new: PlanCycleState) -> None:
    """Raise EvaluationNotPermitted if `new` changes any of the six evaluation fields (exact types: an int that is a
    bool, or a bool that is an int, is never "unchanged") or contains a consecutive_unsuccessful_plans or cycle_plan_limit
    escalation, open or in the history, that `previous` (the stored state) does not contain identically. Escalations
    are compared as plain JSON data, never through the values' own __eq__.

    2.0.0 (R1): the single exception is the doctor's follow-up that closes a critical escalation after both plans of the
    cycle were used (_is_follow_up_cycle_restart) - it must give EXACTLY the new-cycle values (counter 0, plans 0, focus
    and adapted flag False, cycle_number + 1, a new generated cycle id)."""
    p: list[str] = []
    restart = _is_follow_up_cycle_restart(previous, new)
    if restart:
        old_cycle = getattr(previous, "cycle_id", _MISSING)
        old_number = getattr(previous, "cycle_number", _MISSING)
        want = {"consecutive_unsuccessful_plans": 0, "plans_in_cycle": 0, "data_collection_focus": False,
                "adapted_second_plan_available": False,
                "cycle_number": old_number + 1 if type(old_number) is int else _MISSING}
        for field, kind in _EVALUATION_FIELDS:
            value = getattr(new, field, _MISSING)
            if type(value) is not kind:
                p.append(f"{field}: must be exactly {kind.__name__}, got {type(value).__name__}")
            elif field == "cycle_id":
                if not _GENERATED_CYCLE_ID.fullmatch(value) or value == old_cycle:
                    p.append(f"cycle_id: a follow-up that starts a new cycle needs a NEW generated cycle id, got {value!r}")
            elif value != want[field]:
                p.append(f"{field}: a follow-up that starts a new cycle sets it to {want[field]!r}, got {value!r}")
    else:
        for field, kind in _EVALUATION_FIELDS:
            old_value, new_value = getattr(previous, field, _MISSING), getattr(new, field, _MISSING)
            if type(old_value) is not kind or type(new_value) is not kind:
                p.append(f"{field}: must be exactly {kind.__name__} in both states, got {type(old_value).__name__} / "
                         f"{type(new_value).__name__}")
            elif old_value != new_value:                     # exact builtin types: their own == is the builtin one
                p.append(f"{field}: only an evaluation or its follow-up changes it; it must stay {old_value!r}, "
                         f"got {new_value!r}")
    fields_unchanged = not p                         # exactly typed and equal to the stored values (or the restart values)
    escalations: dict[str, dict[str, list]] = {}
    for what, state in (("previous", previous), ("new", new)):
        for field in ("open_escalations", "escalation_history"):
            value = getattr(state, field, _MISSING)
            if not _plain_list(value, Escalation):
                p.append(f"{field}: must be a plain list of Escalation in the {what} state")
                continue
            data = [_json(e) for e in value]
            if None in data:
                p.append(f"{field}: the {what} state's escalations cannot be serialised to plain data")
            escalations.setdefault(what, {})[field] = [d for d in data if d is not None]
    known = [e for data in escalations.get("previous", {}).values() for e in data]
    for reason in (EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS.value, EscalationReason.CYCLE_PLAN_LIMIT.value):
        for field, data in escalations.get("new", {}).items():
            if any(e.get("reason") == reason and e not in known for e in data):     # plain dicts: builtin comparison
                p.append(f"{field}: a new {reason} escalation can only come from an evaluation (T2-T5), which cannot "
                         f"be stored until an approved evaluator exists")
    # R-1 (4.3 final review): the status. The model already ties it to the state where a plan is active (plan_active)
    # or an escalation is open (escalation_required / awaiting_medical_follow_up). With NEITHER, every transition sets
    # it from the counter and the data-collection focus (_status_after_escalations: genesis, T2-T4, T9 closing the
    # last escalation) - so a forged evaluation-only status (adapted_plan_eligible, data_collection_required) is
    # refused there. Checked only when the five fields above are unchanged (a changed one is already reported; the
    # status then follows from the stored counter / focus).
    status = getattr(new, "status", _MISSING)
    if type(status) is not CycleStatus:
        p.append(f"status: must be exactly a CycleStatus, got {type(status).__name__}")
    elif (fields_unchanged and getattr(new, "active_plan_id", _MISSING) is None
          and escalations.get("new", {}).get("open_escalations") == []):
        expected = _status_after_escalations(new.plans_in_cycle, new.data_collection_focus)
        if new.migrated_from is not None and new.plans_in_cycle >= MAX_PLANS_PER_CYCLE:
            expected = status                    # D-a: a fail-closed legacy cycle keeps its stored status (no rule fits)
        if status is not expected:
            p.append(f"status: with no active plan and no open escalation it follows from the plans used in the cycle "
                     f"and the data-collection focus ({expected.value}); got {status.value}")
    old_m, new_m = getattr(previous, "migrated_from", _MISSING), getattr(new, "migrated_from", _MISSING)
    if any(m is not None and type(m) is not str for m in (old_m, new_m)) or old_m != new_m:
        p.append(f"migrated_from: the legacy lineage marker never changes; it must stay {old_m!r}, got {new_m!r}")
    if p:
        raise EvaluationNotPermitted(p)


# ------------------------------------------------------------------------------------------ escalation integrity (4.3.1)
# U1 Step 4, mini-task 4.3.1 (Storage Integrity Hardening): existing open escalations and the escalation history can
# change ONLY as a permitted transition changes them - T6 appends one new escalation, T7 grows one escalation's
# evidence, T8 progresses one delivery, T9 moves one escalation into the history. Exact types are checked on the
# caller's object; every value is compared on the reloaded successor (exactly the payload that is written) against
# the stored previous state, as plain JSON. The CONTENT of a new T6 escalation (dedupe-key value, initial deliveries,
# acknowledgement, rule / episode, summary, authenticity) is mini-task 4.4. Structural only: not authorization (Step
# 5, e.g. that acknowledged_by is the patient's doctor), not reading or alert authenticity (U3), not clock order.

class InvalidEscalationChange(CycleError):
    """A successor that removes, modifies, duplicates or replaces an escalation in a way no permitted transition does.
    `problems` lists every violation as "<field>: <reason>"; nothing is stored."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("escalation change not permitted: " + "; ".join(problems))


def _str_or_none(value) -> bool:
    return value is None or type(value) is str


def _evidence_growth(name: str, old: dict, oe: dict, ne: dict) -> list[str]:
    """E8 (T7): one flag flg_<reading>_<rule> and that one reading are appended; nothing else changes."""
    p = [f"{name}: the evidence {k} never changes" for k in sorted(set(oe) | set(ne))
         if k not in ("safety_flag_ids", "reading_ids") and oe.get(k) != ne.get(k)]
    of, nf, orr, nr = oe["safety_flag_ids"], ne["safety_flag_ids"], oe["reading_ids"], ne["reading_ids"]
    if nf[:len(of)] != of or nr[:len(orr)] != orr:
        p.append(f"{name}: existing flag and reading ids keep their exact values and order")
    elif len(nf) != len(of) + 1 or len(nr) != len(orr) + 1:
        p.append(f"{name}: a critical reading attaches exactly one new flag id and one new reading id")
    else:
        flag, reading = nf[-1], nr[-1]
        if flag in of or reading in orr:
            p.append(f"{name}: the attached flag or reading is already part of this escalation")
        if old.get("rule_id") is None or flag != f"flg_{reading}_{old['rule_id']}":
            p.append(f"{name}: the attached flag must be flg_<reading id>_<rule id> of this escalation, got {flag!r}")
    return p


def _same_instant(value, at) -> bool:
    """H-1 (4.3.1 review): timestamps are compared as INSTANTS, never as serialised text. Storage writes the top-level
    updated_at in UTC (iso()) while nested timestamps keep their offset, so the same instant can read '...+00:00' and
    '...+03:00'. Both values come from the validated successor (plain, timezone-aware datetimes)."""
    return (type(value) is datetime and type(at) is datetime and value.utcoffset() is not None
            and at.utcoffset() is not None and value == at)


def _delivery_progress(name: str, od: list, nd: list, written: list, at: datetime) -> list[str]:
    """E9 (T8): exactly one delivery records one attempt; every other delivery and the order stay as they are.
    `od` / `nd` are the stored / written deliveries as plain JSON; `written` the written AlertDelivery objects (for the
    timestamp instants); `at` the written updated_at."""
    if len(od) != len(nd):
        return [f"{name}: deliveries are never added or removed"]
    diff = [i for i, (a, b) in enumerate(zip(od, nd)) if a != b]
    if len(diff) != 1:
        return [f"{name}: one transition records exactly one delivery attempt, got {len(diff)} changed deliveries"]
    a, b = od[diff[0]], nd[diff[0]]
    who = f"{name}: delivery {a.get('recipient')!r}"
    p = [f"{who}: its {k} never changes" for k in ("recipient", "channel", "dedupe_key") if a.get(k) != b.get(k)]
    if a.get("status") not in (DeliveryStatus.PENDING.value, DeliveryStatus.FAILED.value):
        p.append(f"{who}: a {a.get('status')} delivery is final")
    if b.get("status") not in (DeliveryStatus.SENT.value, DeliveryStatus.FAILED.value):
        p.append(f"{who}: an attempt ends as sent or failed, got {b.get('status')!r}")
    if a.get("sent_at") is not None:
        p.append(f"{who}: a delivery that was not sent cannot have sent_at")
    if b.get("attempts") != a.get("attempts", 0) + 1:
        p.append(f"{who}: attempts must grow by exactly one")
    d = written[diff[0]]
    if not _same_instant(d.last_attempt_at, at):
        p.append(f"{who}: last_attempt_at must be updated_at")
    if not (_same_instant(d.sent_at, at) if b.get("status") == DeliveryStatus.SENT.value else d.sent_at is None):
        p.append(f"{who}: sent_at is updated_at when sent, otherwise None")
    if (b.get("status") == DeliveryStatus.SENT.value and b.get("channel") == DeliveryChannel.EXISTING_ALERT_SERVICE.value
            and not b.get("external_alert_id")):
        p.append(f"{who}: an existing_alert_service delivery is sent only with the id of the alert it links")
    return p


def validate_escalation_changes(previous: PlanCycleState, new: PlanCycleState, successor: PlanCycleState) -> None:
    """E1-E10 (4.3.1). `previous` is the stored state, `new` the caller's successor (exact types), `successor` the
    state reloaded from the exact payload that will be written (all values). Raises InvalidEscalationChange.

    E1 ids unique across open escalations + history.  E2 history: exact prefix, at most one appended (only by E5).
    E3 open escalations: kept in order, removed only by E5, a new one only at the end with a never-used id.  E4 at most
    one escalation change per transition.  E5 T9: one open escalation moved, only acknowledged_by (exact non-empty str)
    / acknowledged_at (exact aware datetime, = updated_at) set.  E6 T6: one new escalation appended (its content: 4.4).
    E7 fixed fields of an existing open escalation (id, reason, rule, episode, triggered_at, dedupe key,
    acknowledgement).  E8 T7 evidence growth.  E9 T8 delivery progress.  E10 with open escalations the status follows
    the deliveries: awaiting_medical_follow_up only if every open escalation is delivered, else escalation_required."""
    p: list[str] = []
    for field in ("open_escalations", "escalation_history"):                    # exact types (caller's object)
        if not _plain_list(getattr(new, field, _MISSING), Escalation):
            p.append(f"{field}: must be a plain list of Escalation")
    if p:
        raise InvalidEscalationChange(p)
    for i, e in enumerate(new.open_escalations):
        name = f"open_escalations[{i}]"
        for f in ("safety_flag_ids", "reading_ids"):
            if not _plain_list(getattr(getattr(e, "evidence", None), f, _MISSING), str):
                p.append(f"{name}: evidence {f} must be a plain list of str")
        deliveries = getattr(e, "deliveries", _MISSING)
        if not _plain_list(deliveries, AlertDelivery):
            p.append(f"{name}: deliveries must be a plain list of AlertDelivery")
            continue
        for d in deliveries:
            if type(getattr(d, "attempts", None)) is not int:
                p.append(f"{name}: delivery attempts must be exactly an int")
            if not (_str_or_none(getattr(d, "external_alert_id", None)) and _str_or_none(getattr(d, "detail", None))):
                p.append(f"{name}: delivery external_alert_id and detail must be exactly str or None")
    if p:
        raise InvalidEscalationChange(p)

    old, nd = _json(previous), _json(successor)                                 # values: stored vs written
    if old is None or nd is None:
        raise InvalidEscalationChange(["state: cannot be serialised to plain data"])
    at = successor.updated_at                                                     # an instant (H-1), not text
    po, ph, no, nh = old["open_escalations"], old["escalation_history"], nd["open_escalations"], nd["escalation_history"]
    ids = lambda escalations: [e.get("escalation_id") for e in escalations]       # noqa: E731

    every = ids(no) + ids(nh)                                                     # E1
    if len(every) != len(set(every)):
        p.append("escalations: every escalation id must be unique across open escalations and history")
    if nh[:len(ph)] != ph:                                                        # E2
        p.append("escalation_history: existing entries are never removed, changed or reordered")
    added = nh[len(ph):]
    open_now = ids(no)
    kept = [e for e in po if e.get("escalation_id") in open_now]                  # E3
    removed = [e for e in po if e.get("escalation_id") not in open_now]
    if ids(no[:len(kept)]) != ids(kept):
        p.append("open_escalations: existing open escalations keep their order; a new one is only appended at the end")
    fresh = no[len(kept):]
    used = set(ids(po) + ids(ph))
    if any(i in used for i in ids(fresh)):                                        # E6
        p.append("open_escalations: a new escalation needs an id never used before")

    if removed or added:                                                          # E5 (T9)
        if len(removed) != 1 or len(added) != 1:
            p.append("open_escalations: an escalation is only removed by the doctor's follow-up, which moves exactly "
                     "that one into the history")
        else:
            r, h = removed[0], added[0]
            entry = new.escalation_history[len(previous.escalation_history)] \
                if len(new.escalation_history) == len(nh) else None
            by, t = getattr(entry, "acknowledged_by", None), getattr(entry, "acknowledged_at", None)
            if type(by) is not str or not by:
                p.append("escalation_history: acknowledged_by must be exactly a non-empty str")
            if type(t) is not datetime or t.tzinfo is None or t.utcoffset() is None:
                p.append("escalation_history: acknowledged_at must be exactly a timezone-aware datetime")
            if r.get("acknowledged_by") is not None or r.get("acknowledged_at") is not None:
                p.append("open_escalations: the moved escalation was already acknowledged while open")
            written = successor.escalation_history[len(ph)] if len(successor.escalation_history) == len(nh) else None
            content = {k: v for k, v in h.items() if k != "acknowledged_at"}
            expected = {**{k: v for k, v in r.items() if k != "acknowledged_at"}, "acknowledged_by": h.get("acknowledged_by")}
            if content != expected or not _same_instant(getattr(written, "acknowledged_at", None), at):
                p.append("escalation_history: the moved escalation is unchanged except acknowledged_by and "
                         "acknowledged_at = updated_at")

    changed = 0
    by_id = {e.get("escalation_id"): e for e in no}
    written_by_id = {e.escalation_id: e for e in successor.open_escalations}
    for o in kept:                                                                # E7, E8, E9
        n = by_id[o.get("escalation_id")]
        if n == o:
            continue
        changed += 1
        name = f"open_escalations[{o.get('escalation_id')}]"
        fixed = sorted(k for k in set(o) | set(n) if k not in ("evidence", "deliveries") and o.get(k) != n.get(k))
        if fixed:
            p.append(f"{name}: {', '.join(fixed)} never change while the escalation is open")
            continue
        evidence_changed, deliveries_changed = o["evidence"] != n["evidence"], o["deliveries"] != n["deliveries"]
        if evidence_changed and deliveries_changed:
            p.append(f"{name}: evidence (T7) and deliveries (T8) never change in the same transition")
        elif evidence_changed:
            p += _evidence_growth(name, o, o["evidence"], n["evidence"])
        else:
            p += _delivery_progress(name, o["deliveries"], n["deliveries"],
                                    written_by_id[o.get("escalation_id")].deliveries, at)
    if len(removed) + len(fresh) + changed > 1:                                   # E4
        p.append("escalations: one transition makes at most one escalation change (T6, T7, T8 or T9)")

    if successor.open_escalations:                                                # E10
        want = (CycleStatus.AWAITING_MEDICAL_FOLLOW_UP if all(e.delivered for e in successor.open_escalations)
                else CycleStatus.ESCALATION_REQUIRED)
        if successor.status is not want:
            p.append(f"status: with open escalations it follows the deliveries ({want.value}), got "
                     f"{successor.status.value}")
    if p:
        raise InvalidEscalationChange(p)


# ------------------------------------------------------------------------------------------ new escalations (4.4 H-2)
# U1 Step 4, mini-task 4.4 item H-2: a NEW escalation (an id the stored previous state has in neither list) must be
# exactly what record_critical_event (T6) builds: one open, appended, unacknowledged escalation of a usable trusted
# CRITICAL rule, whose deliveries are rebuilt here from that trusted rule and the care team storage resolves itself.
# Values come from the reloaded successor (the written payload), exact types from the caller's object.
# LIMITS (structural, not authenticity): the id format and the episode prefix are shape checks only; an unverified
# continuation's episode id comes from the caller's previous assessment; the reading itself - that it exists, its
# value and age - is NOT verified (U3: record_critical_event still accepts readings that are not stored); what
# snapshot_id refers to is not verified.

class InvalidNewEscalation(CycleError):
    """A new escalation that is not exactly the initial escalation a trusted critical event (T6) creates. `problems`
    lists every violation as "<field>: <reason>"; nothing is stored."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("new escalation not permitted: " + "; ".join(problems))


_GENERATED_ESCALATION_ID = re.compile(r"esc_[0-9a-f]{12}")


def new_escalation_ids(previous: PlanCycleState, successor: PlanCycleState) -> list[str]:
    """Ids of escalations in the successor - open OR in the history - that the stored previous state has in neither
    list (a repeated new id is listed once per occurrence)."""
    known = {e.escalation_id for e in [*previous.open_escalations, *previous.escalation_history]}
    return [e.escalation_id for e in [*successor.open_escalations, *successor.escalation_history]
            if e.escalation_id not in known]


def _new_escalation_problems(label: str, previous: PlanCycleState, caller, written: Escalation, at,
                             care_team: TrustedCareTeam, config: ClinicalSafetyConfig) -> list[str]:
    p: list[str] = []
    # exact types (the caller's object)
    if type(caller) is not Escalation:
        return [f"{label}: must be exactly an Escalation"]
    for f in ("escalation_id", "rule_id", "episode_id", "dedupe_key"):
        if type(getattr(caller, f, None)) is not str:
            p.append(f"{label}: {f} must be exactly a str")
    if type(getattr(caller, "reason", None)) is not EscalationReason:
        p.append(f"{label}: reason must be exactly an EscalationReason")
    ev = getattr(caller, "evidence", None)
    if type(ev) is not EscalationEvidence:
        p.append(f"{label}: evidence must be exactly an EscalationEvidence")
    else:
        if type(getattr(ev, "summary", None)) is not str or not _str_or_none(getattr(ev, "snapshot_id", None)):
            p.append(f"{label}: the evidence summary must be exactly a str and snapshot_id exactly str or None")
        for f in ("plan_ids", "safety_flag_ids", "reading_ids"):
            if not _plain_list(getattr(ev, f, _MISSING), str):
                p.append(f"{label}: evidence {f} must be a plain list of str")
    if getattr(caller, "acknowledged_by", None) is not None or getattr(caller, "acknowledged_at", None) is not None:
        p.append(f"{label}: a new escalation is never already acknowledged")
    if p:
        return p

    # values (the written successor) against the trusted sources
    rule = next((r for r in config.safety_rules if r.rule_id == written.rule_id), None)
    if written.reason is not EscalationReason.CRITICAL_GLUCOSE_EVENT or rule is None \
            or rule.kind != RuleKind.CRITICAL or not config.rule_usable(rule):
        return [f"{label}: must come from a usable critical rule of the trusted safety configuration, got reason "
                f"{written.reason.value!r} and rule {written.rule_id!r}"]
    if not _GENERATED_ESCALATION_ID.fullmatch(written.escalation_id):
        p.append(f"{label}: escalation_id must have the generated form esc_<12 hex characters>")
    ev = written.evidence
    reading = ev.reading_ids[0] if len(ev.reading_ids) == 1 else None
    if reading is None:
        p.append(f"{label}: a critical event records exactly one reading, got {len(ev.reading_ids)}")
    elif ev.safety_flag_ids != [f"flg_{reading}_{rule.rule_id}"]:
        p.append(f"{label}: the flag must be exactly flg_<reading id>_<rule id> of that reading")
    # M-1 (H-2 review): a reading escalates once. record_critical_event treats a repeated reading as a no-op, so a
    # new escalation may not reuse ANY reading or flag already recorded in a stored escalation - open or in the history,
    # first escalation or attached later (T7) - whatever episode id it claims. Compared with the STORED previous state.
    stored = [*previous.open_escalations, *previous.escalation_history]
    used_readings = {r for e in stored for r in e.evidence.reading_ids}
    used_flags = {f for e in stored for f in e.evidence.safety_flag_ids}
    repeated = sorted({r for r in ev.reading_ids if r in used_readings} | {f for f in ev.safety_flag_ids if f in used_flags})
    if reading is not None and f"flg_{reading}_{rule.rule_id}" in used_flags:
        repeated = sorted(set(repeated) | {f"flg_{reading}_{rule.rule_id}"})
    if repeated:
        p.append(f"{label}: reading / flag already recorded in a stored escalation (a reading escalates once): "
                 f"{repeated}")
    if ev.summary != f"Critical glucose reading ({rule.rule_id}).":
        p.append(f"{label}: the evidence summary must be the one a critical event writes")
    if ev.plan_ids != ([previous.active_plan_id] if previous.active_plan_id else []):
        p.append(f"{label}: plan_ids must be the stored state's active plan (or none)")
    prefix = f"ep_{rule.rule_id}_"
    if not written.episode_id.startswith(prefix) or written.episode_id == prefix:
        p.append(f"{label}: the episode must belong to rule {rule.rule_id!r} ({prefix}...)")
    key = None
    if reading is not None:
        seen = any(e.episode_id == written.episode_id for e in [*previous.open_escalations, *previous.escalation_history])
        key = f"critical:{previous.patient_id}:{written.episode_id}" + (f":{reading}" if seen else "")
        if written.dedupe_key != key:
            p.append(f"{label}: dedupe_key must be {key!r} (derived from the stored state)")
    if not _same_instant(written.triggered_at, at):
        p.append(f"{label}: triggered_at must be updated_at")
    if written.acknowledged_by is not None or written.acknowledged_at is not None:
        p.append(f"{label}: a new escalation is never already acknowledged")
    if key is not None:
        expected = [_json(d) for d in _deliveries(rule.notify, care_team, key, rule.delivery_channels)]
        actual = [_json(d) for d in written.deliveries]
        if None in actual or actual != expected:
            p.append(f"{label}: deliveries must be exactly the initial deliveries of the trusted rule for the current "
                     f"care team")
    return p


def validate_new_escalations(previous: PlanCycleState, new: PlanCycleState, successor: PlanCycleState,
                             care_team: TrustedCareTeam) -> None:
    """H-2. Every new escalation (new_escalation_ids) - in whichever list - must be exactly ONE open, appended,
    unacknowledged T6 escalation. `previous` is the stored state, `new` the caller's object (exact types), `successor`
    the reloaded written state (values), `care_team` resolved by storage itself (app.gmp.trusted.resolve_care_team) and
    required to be issued for this patient. Raises InvalidNewEscalation."""
    fresh = new_escalation_ids(previous, successor)
    if not fresh:
        return
    try:
        care_team = require_care_team(care_team, previous.patient_id)
    except TrustError as e:
        raise InvalidNewEscalation([f"care_team: {e}"]) from e
    p: list[str] = []
    if len(fresh) != 1:
        p.append(f"escalations: one transition adds at most one new escalation, got {len(fresh)}")
    open_ids = [e.escalation_id for e in successor.open_escalations]
    history_ids = {e.escalation_id for e in successor.escalation_history}
    config = trusted_config()
    for eid in fresh:
        label = f"new escalation {eid!r}"
        if eid in history_ids:
            p.append(f"{label}: a new escalation is first stored OPEN, exactly as a critical event (T6) creates it")
            continue
        index = open_ids.index(eid)
        if index != len(open_ids) - 1:
            p.append(f"{label}: a new escalation is appended after every existing open escalation")
        caller = new.open_escalations[index] if len(new.open_escalations) == len(open_ids) else None
        p += _new_escalation_problems(label, previous, caller, successor.open_escalations[index],
                                      successor.updated_at, care_team, config)
    if p:
        raise InvalidNewEscalation(p)


# ------------------------------------------------------------------------------------------ real transitions (D4)
# U1 Step 4, deferred decision D4: every transition function changes at least one field besides `revision` and
# `updated_at` (T1 the active plan / request ids, T6 an escalation, T7 evidence, T8 a delivery, T9 the history);
# their no-op replays return the SAME revision (storage's replay path, which writes nothing). A new revision that
# changes nothing else - only the revision and / or the timestamp - records no transition and is refused.

def validate_real_transition(previous: PlanCycleState, successor: PlanCycleState) -> None:
    """Raise InvalidCycleState unless `successor` (the reloaded written state) differs from `previous` (the stored
    state) in some field other than `revision` and `updated_at`. Compared as plain JSON, never through __eq__."""
    old, written = _json(previous), _json(successor)
    if old is None or written is None:
        raise InvalidCycleState(["state: cannot be compared as plain data"])
    for data in (old, written):
        data.pop("revision", None)
        data.pop("updated_at", None)
    if old == written:
        raise InvalidCycleState(["state: a new revision must record a transition; only revision / updated_at changed"])


def escalation_change_kind(previous: PlanCycleState, successor: PlanCycleState) -> tuple[str, dict] | None:
    """Step 5a: which successors need an authorization. Called AFTER validate_escalation_changes (E1-E10), so the
    shape is already one permitted change. ("t8", {escalation_id, recipient, status}) - one delivery of an existing
    open escalation changed; ("t9", {escalation_id, acknowledged_by}) - one open escalation moved to the history;
    None - anything else (T0 / T1 / T6 / T7 / no escalation change). Compared as plain JSON."""
    old, new = _json(previous), _json(successor)
    if old is None or new is None:
        return None
    old_open = {e["escalation_id"]: e for e in old["open_escalations"]}
    new_open = {e["escalation_id"]: e for e in new["open_escalations"]}
    moved = [e for e in new["escalation_history"][len(old["escalation_history"]):] if e["escalation_id"] in old_open]
    if len(moved) == 1 and moved[0]["escalation_id"] not in new_open:
        return "t9", {"escalation_id": moved[0]["escalation_id"], "acknowledged_by": moved[0]["acknowledged_by"]}
    for eid, before in old_open.items():
        after = new_open.get(eid)
        if after is None or after["deliveries"] == before["deliveries"]:
            continue
        changed = [b for a, b in zip(before["deliveries"], after["deliveries"]) if a != b]
        if len(changed) == 1:
            return "t8", {"escalation_id": eid, "recipient": changed[0]["recipient"], "status": changed[0]["status"]}
    return None


# ------------------------------------------------------------------------------------------ 2. evaluating a plan
def record_plan_evaluation(state: PlanCycleState, *, evaluation: VerifiedPlanEvaluation, care_team: TrustedCareTeam,
                           now: datetime, snapshot_id: str | None = None):
    """Apply an end-of-plan evaluation. Returns (new_state, EvaluationDecision).

    H4 plan binding (Phase 1.1 follow-up): the plan, the outcome and the adherence come ONLY from a
    VerifiedPlanEvaluation, which only the server-side flow app.gmp.evaluation can issue - it loads the ORIGINAL plan
    from storage (get_plan) and never takes a plan, outcome values, verdicts or adherence from a caller. A plan or
    outcome object passed in any other way is refused. `care_team` must come from app.gmp.trusted.resolve_care_team.
    """
    if not isinstance(evaluation, VerifiedPlanEvaluation):
        raise CycleError("the evaluation must be produced by the server-side evaluation flow (app.gmp.evaluation)")
    if evaluation.patient_id != state.patient_id:
        raise CycleError(f"the evaluation belongs to patient {evaluation.patient_id}, not {state.patient_id}")
    plan = evaluation.plan                               # parsed fresh from the immutable snapshot taken at issue
    if plan.plan_id != evaluation.plan_id or plan.patient_id != evaluation.patient_id:
        raise CycleError("the verified evaluation is inconsistent")
    return _apply_plan_evaluation(state, plan_id=evaluation.plan_id, outcome=evaluation.outcome,
                                  adherence=evaluation.adherence, care_team=care_team, now=now, plan=plan,
                                  snapshot_id=snapshot_id)


def _apply_plan_evaluation(state: PlanCycleState, *, plan_id: str,
                           outcome: OutcomeEvaluation, adherence: AdherenceEvaluation | None,
                           care_team: TrustedCareTeam, now: datetime, plan: Plan, snapshot_id: str | None = None):
    """The plan-cycle rules of an end-of-plan evaluation (unchanged Phase 1 / 1.1 logic). PRIVATE: production code
    reaches it only through record_plan_evaluation with a VerifiedPlanEvaluation; tests call it directly to exercise
    the business rules (tests/test_gmp_h4_bypasses.py checks that no other app module calls it).

    `plan` (required) is the evaluated plan - in production the plan as stored (get_plan in GMP storage). Both `plan`
    and `outcome` are validated AGAIN here, because model_construct() / model_copy(update=...) skip validation: a plan
    changed that way (e.g. a model prediction marked as a success criterion) is rejected. The plan must be this
    patient's plan `plan_id` (and, while active, match the cycle's kind / duration / cycle), and every check must
    score one of ITS success criteria (check_outcome_against_plan): unknown ids, model predictions and review-only
    items are rejected. `care_team` must be resolved by app.gmp.trusted.resolve_care_team for this patient.
    """
    care_team = _trusted_team(care_team, state.patient_id)
    if not isinstance(plan, Plan):
        raise CycleError("the evaluated plan is required")
    try:
        plan = Plan.model_validate(plan.model_dump())
    except ValueError as e:
        raise CycleError(f"the evaluated plan is not a valid plan: {e}") from e
    try:
        outcome = OutcomeEvaluation.model_validate(outcome.model_dump())
    except (ValueError, AttributeError) as e:
        raise CycleError(f"inconsistent outcome evaluation: {e}") from e
    if plan.plan_id != plan_id or plan.patient_id != state.patient_id:
        raise CycleError("the evaluated plan does not match plan_id / patient")
    if plan_id == state.active_plan_id and (plan.kind != state.active_plan_kind
                                            or plan.duration != state.active_plan_duration
                                            or plan.cycle_id != state.cycle_id):
        raise CycleError("the evaluated plan does not match the active plan recorded in the cycle state")
    try:
        check_outcome_against_plan(plan, outcome)
    except ValueError as e:
        raise CycleError(str(e)) from e
    if plan_id in state.evaluated_plan_ids:
        last = next(r for r in reversed(state.plan_history) if r.plan_id == plan_id)
        return state, EvaluationDecision(duplicate=True, counted_as_unsuccessful=last.counted_as_unsuccessful,
                                         consecutive_unsuccessful_plans=state.consecutive_unsuccessful_plans,
                                         next_step=_current_next_step(state), adaptation_hint=None)
    if plan_id != state.active_plan_id:
        raise CycleError("only the active plan can be evaluated")

    kind = state.active_plan_kind
    slot = state.plans_in_cycle                            # 1 = P1, 2 = P2 (the model ties it to the active kind)
    unsuccessful = outcome.counts_as_unsuccessful          # adherence plays NO part here
    adherence_class = classify_adherence(adherence)        # recorded separately (R5); never changes the count
    record = PlanOutcomeRecord(plan_id=plan_id, kind=kind, sequence_in_cycle=2 if kind == PlanKind.ADAPTED_SECOND else 1,
                               duration=state.active_plan_duration, outcome_result=outcome.result,
                               adherence_level=adherence.level if adherence else None,
                               counted_as_unsuccessful=unsuccessful, recorded_at=now, adherence_class=adherence_class,
                               cycle_id=state.cycle_id)
    common = dict(active_plan_id=None, active_plan_kind=None, active_plan_duration=None, plan_history=[*state.plan_history, record],
                  evaluated_plan_ids=[*state.evaluated_plan_ids, plan_id])
    hint = _adaptation_hint(adherence)

    if outcome.result == OutcomeResult.MET:                # the cycle ends successfully: a new cycle, no doctor needed
        new = _next(state, now, **common, status=CycleStatus.READY_FOR_INITIAL_PLAN, consecutive_unsuccessful_plans=0,
                    adapted_second_plan_available=False, data_collection_focus=False, plans_in_cycle=0,
                    cycle_id=f"cyc_{uuid.uuid4().hex[:12]}", cycle_number=state.cycle_number + 1)
        return new, EvaluationDecision(counted_as_unsuccessful=False, consecutive_unsuccessful_plans=0,
                                       next_step=NextStep.NEW_INITIAL_PLAN_AVAILABLE, adaptation_hint=hint,
                                       adherence_class=adherence_class, plans_in_cycle=0)

    count = state.consecutive_unsuccessful_plans + (1 if unsuccessful else 0)
    if slot < MAX_PLANS_PER_CYCLE:                         # P1 ended without 'met': the one adapted plan (P2) is next
        data_focus = outcome.result == OutcomeResult.INSUFFICIENT_DATA
        new = _next(state, now, **common, consecutive_unsuccessful_plans=count, data_collection_focus=data_focus,
                    adapted_second_plan_available=count == 1,
                    status=_status_after_escalations(slot, data_focus))
        step = NextStep.DATA_COLLECTION_PLAN_AVAILABLE if data_focus else NextStep.ADAPTED_SECOND_PLAN_AVAILABLE
        return new, EvaluationDecision(counted_as_unsuccessful=unsuccessful, consecutive_unsuccessful_plans=count,
                                       next_step=step, adaptation_hint=hint, adherence_class=adherence_class,
                                       plans_in_cycle=slot)

    # P2 ended without 'met': the two-plan limit is reached - NO third plan; the doctor must review (escalation).
    # Two NOT_MET plans keep their established consecutive escalation; every other P2 result (one NOT_MET plan,
    # insufficient data, not evaluated) is a cycle_plan_limit escalation - never recorded as a clinical failure.
    cycle_plans = [r.plan_id for r in state.plan_history][-1:] + [plan_id]
    if count >= MAX_CONSECUTIVE_UNSUCCESSFUL:
        reason, key = EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS, f"unsuccessful_plans:{state.patient_id}:{state.cycle_id}"
        summary = "Glucose did not improve as expected over two consecutive plans."
    else:
        reason, key = EscalationReason.CYCLE_PLAN_LIMIT, f"plan_limit:{state.patient_id}:{state.cycle_id}"
        summary = (f"Both plans of this cycle have been used; the second plan ended as '{outcome.result.value}' "
                   f"(adherence: {adherence_class.value}). Automatic plan generation has stopped until the doctor's "
                   f"follow-up.")
    esc = Escalation(
        escalation_id=f"esc_{uuid.uuid4().hex[:12]}", reason=reason, triggered_at=now, dedupe_key=key,
        evidence=EscalationEvidence(summary=summary, plan_ids=cycle_plans, snapshot_id=snapshot_id),
        deliveries=_deliveries([Recipient.PATIENT, Recipient.DOCTOR, Recipient.CAREGIVER], care_team, key))
    new = _next(state, now, **common, consecutive_unsuccessful_plans=count, adapted_second_plan_available=False,
                data_collection_focus=False, status=CycleStatus.ESCALATION_REQUIRED,
                open_escalations=[*state.open_escalations, esc])
    return new, EvaluationDecision(counted_as_unsuccessful=unsuccessful, consecutive_unsuccessful_plans=count,
                                   next_step=NextStep.MEDICAL_ESCALATION, adaptation_hint=None,
                                   escalation_id=esc.escalation_id, adherence_class=adherence_class,
                                   plans_in_cycle=slot)


def _current_next_step(state: PlanCycleState) -> NextStep:
    if state.status in ESCALATED:
        return NextStep.MEDICAL_ESCALATION
    if state.status == CycleStatus.DATA_COLLECTION_REQUIRED:
        return NextStep.DATA_COLLECTION_PLAN_AVAILABLE
    if state.plans_in_cycle == 1 and state.active_plan_id is None:     # 2.0.0: P1 used -> P2 is next
        return NextStep.ADAPTED_SECOND_PLAN_AVAILABLE
    return NextStep.NEW_INITIAL_PLAN_AVAILABLE


def plan_status(state: PlanCycleState, plan_id: str) -> PlanStatus | None:
    """2.0.0 (R4): a plan's status comes from the cycle state (authoritative), never from the immutable plan document.
    active -> ACTIVE; closed by a critical-event interruption -> INTERRUPTED_CRITICAL; closed by an evaluation ->
    COMPLETED; a plan this cycle state never started -> None."""
    if state.active_plan_id is not None and state.active_plan_id == plan_id:
        return PlanStatus.ACTIVE
    for record in reversed(state.plan_history):
        if record.plan_id == plan_id:
            interrupted = (record.outcome_result == OutcomeResult.NOT_EVALUATED
                           and _INTERRUPTION_NOTE.fullmatch(record.note or "") is not None)
            return PlanStatus.INTERRUPTED_CRITICAL if interrupted else PlanStatus.COMPLETED
    return None


# ------------------------------------------------------------------------------------------ 3. classifying readings
class ReadingClass(str, Enum):
    NORMAL = "normal"
    ABNORMAL = "abnormal_record_and_monitor"           # record + keep monitoring; no doctor/caregiver alert
    CRITICAL = "critical_escalate"                     # immediate escalation to doctor AND caregiver
    UNCLASSIFIED = "unclassified_rules_not_configured" # a critical rule cannot run -> critical cannot be ruled out


class RecentReading(Contract):
    reading_id: str
    taken_at: AwareDatetime
    value_mg_dl: float

    @model_validator(mode="after")
    def _valid(self):
        _valid_number(self.value_mg_dl, f"recent reading {self.reading_id} value_mg_dl")
        return self


class ReadingAssessment(Contract):
    reading_id: str
    value_mg_dl: float
    taken_at: AwareDatetime
    classification: ReadingClass
    rule_id: str | None = None
    episode_id: str | None = None
    starts_new_episode: bool = False
    too_old_to_notify: bool = False
    flag: SafetyFlag | None = None
    rules_not_configured: list[str] = Field(default_factory=list)


def _hits(rule: SafetyRule, value: float, config: ClinicalSafetyConfig) -> bool:
    limit = config.threshold(rule.threshold_ref)
    return value < limit if rule.comparison == Comparison.BELOW else value > limit


def classify_reading(*, reading_id: str, value_mg_dl: float, taken_at: datetime, now: datetime,
                     config: ClinicalSafetyConfig | None = None, recent: list[RecentReading] = (),
                     previous: ReadingAssessment | None = None) -> ReadingAssessment:
    """Classify ONE reading with the configured rules (critical rules are checked first).

    * The TRUSTED configuration is used unless `config` is given; a given config is accepted only if it cannot
      classify less strictly than the trusted one (safety_config.checked_config): no trusted threshold may be
      changed (only left unconfigured, which gives 'unclassified'), no trusted rule removed or altered.
      Otherwise UntrustedConfiguration is raised. Production callers should not pass `config` at all.
    * Thresholds and conditions come only from the configuration (single reading, or N readings within X minutes).
    * Episodes follow backend/app/alerts_service.py: a new episode starts when a reading ENTERS a band;
      readings that stay in the same band continue the episode (`previous` = the patient's previous assessment).
    * If any critical rule is not configured (or there is no critical rule at all), a reading that no configured
      critical rule catches is UNCLASSIFIED - it is never silently treated as normal or merely abnormal.
    * If any other rule is not configured, a reading that no configured rule catches is UNCLASSIFIED, not normal
      (it might be what the missing rule would have flagged).
    * Invalid input raises InvalidReading and is never classified: non-numbers, NaN, +/- infinity, negative values,
      naive datetimes, and reading times more than FUTURE_READING_TOLERANCE after `now` (the backend already
      refuses those). Within the tolerance the reading counts as taken `now` (age 0), so it stays notifiable.
    """
    value_mg_dl = _valid_number(value_mg_dl, "value_mg_dl")
    for name, t in (("taken_at", taken_at), ("now", now)):
        if not isinstance(t, datetime) or t.tzinfo is None or t.utcoffset() is None:
            raise InvalidReading(f"{name} must be a timezone-aware datetime")
    if taken_at > now + FUTURE_READING_TOLERANCE:
        raise InvalidReading(f"reading time {taken_at.isoformat()} is in the future (now {now.isoformat()}); "
                             f"it cannot be classified until its time is corrected")
    recent = [r if isinstance(r, RecentReading) else RecentReading.model_validate(r) for r in recent]
    for r in recent:                            # model_construct() skips validation - check again
        _valid_number(r.value_mg_dl, f"recent reading {r.reading_id} value_mg_dl")
    config = checked_config(config)             # trusted, or re-validated and proven not to weaken the trusted one

    not_configured = [r.rule_id for r in config.safety_rules if not config.rule_usable(r)]
    crit_missing = (not any(r.kind == RuleKind.CRITICAL for r in config.safety_rules)
                    or any(r.kind == RuleKind.CRITICAL and r.rule_id in not_configured for r in config.safety_rules))
    base = dict(reading_id=reading_id, value_mg_dl=value_mg_dl, taken_at=taken_at, rules_not_configured=not_configured)

    for rule in sorted(config.safety_rules, key=lambda r: r.priority):
        if rule.rule_id in not_configured or not _hits(rule, value_mg_dl, config):
            continue
        if rule.kind == RuleKind.ABNORMAL and crit_missing:
            break                                         # cannot rule out "critical" -> unclassified below
        if rule.min_occurrences_ref:
            window = timedelta(minutes=config.threshold(rule.within_minutes_ref))
            n = 1 + sum(1 for r in recent if r.reading_id != reading_id and taken_at - window <= r.taken_at <= taken_at
                        and _hits(rule, r.value_mg_dl, config))
            if n < config.threshold(rule.min_occurrences_ref):
                continue
        continues = previous is not None and previous.rule_id == rule.rule_id and previous.episode_id is not None
        episode = previous.episode_id if continues else f"ep_{rule.rule_id}_{reading_id}"
        critical = rule.kind == RuleKind.CRITICAL
        too_old = critical and _too_old(rule, taken_at, now, config)
        flag = SafetyFlag(flag_id=f"flg_{reading_id}_{rule.rule_id}", rule_id=rule.rule_id, severity=rule.severity,
                          detected_at=now, episode_id=episode, reading_ids=[reading_id], values_mg_dl=[value_mg_dl],
                          status=("recorded_late" if too_old else "open") if critical else "monitoring")
        return ReadingAssessment(**base, classification=ReadingClass.CRITICAL if critical else ReadingClass.ABNORMAL,
                                 rule_id=rule.rule_id, episode_id=episode, starts_new_episode=not continues,
                                 too_old_to_notify=too_old, flag=flag)
    return ReadingAssessment(**base, classification=ReadingClass.UNCLASSIFIED if (crit_missing or not_configured)
                             else ReadingClass.NORMAL)


def _too_old(rule: SafetyRule, taken_at: datetime, now: datetime, config: ClinicalSafetyConfig) -> bool:
    """Older than the rule's notification window. A (tolerated) future time counts as age 0, never as 'old'."""
    if rule.max_reading_age_ref is None:
        return False
    age_minutes = max(0.0, (now - taken_at).total_seconds() / 60)
    return age_minutes > config.threshold(rule.max_reading_age_ref)


# ------------------------------------------------------------------------------------------ 3b. critical escalation
def _trusted_rule(assessment: ReadingAssessment, supplied: SafetyRule | None,
                  now: datetime) -> tuple[SafetyRule, ClinicalSafetyConfig]:
    """The authoritative rule for a critical assessment. Who is notified, and how, never comes from the caller."""
    config = trusted_config()
    rule = next((r for r in config.safety_rules if r.rule_id == assessment.rule_id), None)
    if rule is None:
        raise CycleError(f"rule '{assessment.rule_id}' is not part of the trusted safety configuration")
    if rule.kind != RuleKind.CRITICAL or not config.rule_usable(rule):
        raise CycleError(f"trusted rule '{rule.rule_id}' is not a usable critical rule")
    if supplied is not None and supplied.model_dump(mode="json") != rule.model_dump(mode="json"):
        raise CycleError(f"the supplied rule '{supplied.rule_id}' differs from the trusted safety configuration; "
                         f"notification rules cannot be replaced or weakened by the caller")
    value = _valid_number(assessment.value_mg_dl, "value_mg_dl")
    if not _hits(rule, value, config):
        raise CycleError(f"reading {assessment.reading_id} ({value} mg/dL) does not meet trusted rule '{rule.rule_id}'")
    flag = assessment.flag
    if flag is None or flag.rule_id != rule.rule_id or assessment.reading_id not in flag.reading_ids \
            or flag.episode_id != assessment.episode_id \
            or flag.flag_id != f"flg_{assessment.reading_id}_{rule.rule_id}":    # as classify_reading builds it
        raise CycleError("critical assessment has no matching safety flag")
    if assessment.taken_at > now + FUTURE_READING_TOLERANCE:
        raise CycleError("reading time is in the future; it cannot be escalated until its time is corrected")
    prefix = f"ep_{rule.rule_id}_"                  # episode ids are "ep_<rule>_<reading that started the episode>"
    episode = assessment.episode_id
    if not isinstance(episode, str) or not episode.startswith(prefix) or len(episode) == len(prefix):
        raise CycleError(f"episode id {episode!r} is not a valid episode of rule '{rule.rule_id}'")
    if assessment.starts_new_episode and episode != prefix + assessment.reading_id:
        raise CycleError("an assessment that starts a new episode must use its own reading id as the episode id")
    return rule, config


def _check_verified_episode(v: VerifiedEpisode | None, state: PlanCycleState, a: ReadingAssessment) -> bool:
    """True if `v` proves (from stored readings) the episode of assessment `a`; CycleError if it does not match."""
    if v is None:
        return False
    if not isinstance(v, VerifiedEpisode):
        raise CycleError("verified_episode must come from app.gmp.trusted.assess_stored_reading")
    if (v.patient_id, v.reading_id, v.rule_id, v.episode_id, v.value_mg_dl, v.taken_at) != \
            (state.patient_id, a.reading_id, a.rule_id, a.episode_id, a.value_mg_dl, a.taken_at):
        raise CycleError("verified_episode does not match this patient / reading / episode")
    return True


def record_critical_event(state: PlanCycleState, *, assessment: ReadingAssessment, rule: SafetyRule | None = None,
                          care_team: TrustedCareTeam, now: datetime, snapshot_id: str | None = None,
                          verified_episode: VerifiedEpisode | None = None):
    """Escalate a CRITICAL reading immediately - first plan, adapted plan, no plan or awaiting follow-up alike.

    One escalation per glucose episode: more readings of the same episode are attached without new alerts;
    a new episode (glucose left the band and came back) alerts again, even if earlier escalations are still open.
    Returns (new_state, CriticalDecision).

    The rule (recipients, channels, thresholds, notification window) is taken from the TRUSTED configuration
    (safety_config.trusted_config). `rule` is optional; if given it must equal the trusted rule exactly, otherwise
    CycleError - a modified or incomplete rule can never drop the doctor or caregiver. Whether the reading is too
    old to notify is recomputed from the trusted window, so a caller-set flag cannot suppress an escalation.
    `care_team` must be resolved by app.gmp.trusted.resolve_care_team for this patient.

    Episode ids are not trusted on their own. A reading whose episode matches an existing escalation - still OPEN or
    already CLOSED by the doctor - is attached / treated as a duplicate only with `verified_episode`
    (app.gmp.trusted.assess_stored_reading, derived from the stored readings); without it a new escalation is raised
    (fail-safe) with its own dedupe keys. Replaying the very same reading (same flag) is always a no-op. Whether a
    long-running episode should end after some time is a supervisor decision - no time limit is applied.
    """
    care_team = _trusted_team(care_team, state.patient_id)
    if assessment.classification != ReadingClass.CRITICAL or (rule is not None and assessment.rule_id != rule.rule_id):
        raise CycleError("only readings classified as critical are escalated; abnormal readings are recorded and monitored")
    rule, trusted = _trusted_rule(assessment, rule, now)
    verified = _check_verified_episode(verified_episode, state, assessment)
    if _too_old(rule, assessment.taken_at, now, trusted):
        raise CycleError("reading is older than the configured notification window: record it, do not alert")
    flag = assessment.flag

    same_episode = [e for e in [*state.open_escalations, *state.escalation_history]
                    if e.episode_id == assessment.episode_id]
    for e in same_episode:                                   # exact replay of a reading already recorded: no-op
        if flag.flag_id in e.evidence.safety_flag_ids:
            return state, CriticalDecision(duplicate=True, escalation_id=e.escalation_id, deliveries_to_send=[])
    if same_episode and verified:                            # continuation proven by the stored readings: no new alert
        for i, e in enumerate(state.open_escalations):      # same episode still open -> attach
            if e.episode_id == assessment.episode_id:
                ev = e.evidence.model_copy(update={"safety_flag_ids": [*e.evidence.safety_flag_ids, flag.flag_id],
                                                   "reading_ids": [*e.evidence.reading_ids, *flag.reading_ids]})
                escs = list(state.open_escalations)
                escs[i] = e.model_copy(update={"evidence": ev})
                return _next(state, now, open_escalations=escs), CriticalDecision(
                    duplicate=True, escalation_id=e.escalation_id, deliveries_to_send=[])
        return state, CriticalDecision(duplicate=True, escalation_id=same_episode[0].escalation_id,
                                       deliveries_to_send=[])          # closed by the doctor
    # An UNVERIFIED claim to an existing episode (open or closed) never suppresses alerts: escalate, with dedupe keys
    # of its own so a downstream sender cannot drop the alerts as repeats of the earlier escalation.
    key = f"critical:{state.patient_id}:{assessment.episode_id}"
    if same_episode:
        key += f":{assessment.reading_id}"
    esc = Escalation(escalation_id=f"esc_{uuid.uuid4().hex[:12]}", reason=EscalationReason.CRITICAL_GLUCOSE_EVENT,
                     rule_id=rule.rule_id, episode_id=assessment.episode_id, triggered_at=now, dedupe_key=key,
                     evidence=EscalationEvidence(summary=f"Critical glucose reading ({rule.rule_id}).",
                                                 safety_flag_ids=[flag.flag_id], reading_ids=flag.reading_ids,
                                                 plan_ids=[state.active_plan_id] if state.active_plan_id else [],
                                                 snapshot_id=snapshot_id),
                     deliveries=_deliveries(rule.notify, care_team, key, rule.delivery_channels))
    changes = dict(status=CycleStatus.ESCALATION_REQUIRED, open_escalations=[*state.open_escalations, esc])
    interrupted = state.active_plan_id
    if interrupted:
        rec = PlanOutcomeRecord(plan_id=interrupted, kind=state.active_plan_kind,
                                sequence_in_cycle=2 if state.active_plan_kind == PlanKind.ADAPTED_SECOND else 1,
                                duration=state.active_plan_duration,
                                outcome_result=OutcomeResult.NOT_EVALUATED, adherence_level=None,
                                counted_as_unsuccessful=False, recorded_at=now,
                                note=f"interrupted by critical event {flag.flag_id}", cycle_id=state.cycle_id)
        changes.update(active_plan_id=None, active_plan_kind=None, active_plan_duration=None,
                       plan_history=[*state.plan_history, rec], evaluated_plan_ids=[*state.evaluated_plan_ids, interrupted])
    new = _next(state, now, **changes)
    return new, CriticalDecision(duplicate=False, escalation_id=esc.escalation_id, interrupted_plan_id=interrupted,
                                 deliveries_to_send=[d.recipient for d in esc.deliveries if d.status == DeliveryStatus.PENDING])


# ------------------------------------------------------------------------------------------ 4. alert delivery
def pending_deliveries(state: PlanCycleState) -> list[tuple[str, AlertDelivery]]:
    """What the (future) notification service still has to send: (escalation_id, delivery)."""
    return [(e.escalation_id, d) for e in state.open_escalations for d in e.deliveries
            if d.status in (DeliveryStatus.PENDING, DeliveryStatus.FAILED)]


def record_alert_delivery(state: PlanCycleState, *, escalation_id: str, recipient: Recipient, success: bool,
                          now: datetime, detail: str | None = None, external_alert_id: str | None = None):
    """Record one delivery. Returns (new_state, sent_now). A delivery already SENT is never sent again.

    For channel existing_alert_service the backend does NOT send anything new: it links the alert that
    alerts_service.py already created for this reading (external_alert_id), so nobody is alerted twice.
    """
    escs = list(state.open_escalations)
    for i, e in enumerate(escs):
        if e.escalation_id != escalation_id:
            continue
        dels = list(e.deliveries)
        for j, d in enumerate(dels):
            if d.recipient != recipient:
                continue
            if d.status in (DeliveryStatus.SENT, DeliveryStatus.NOT_APPLICABLE):
                return state, False                                      # duplicate alert prevented
            if success and d.channel == DeliveryChannel.EXISTING_ALERT_SERVICE and not external_alert_id:
                raise CycleError("existing_alert_service deliveries must link the alert id created by alerts_service.py")
            dels[j] = d.model_copy(update={
                "status": DeliveryStatus.SENT if success else DeliveryStatus.FAILED,
                "attempts": d.attempts + 1, "last_attempt_at": now, "external_alert_id": external_alert_id,
                "sent_at": now if success else None, "detail": detail})
            escs[i] = e.model_copy(update={"deliveries": dels})
            all_done = all(x.delivered for x in escs)
            status = CycleStatus.AWAITING_MEDICAL_FOLLOW_UP if all_done else CycleStatus.ESCALATION_REQUIRED
            return _next(state, now, open_escalations=escs, status=status), success
        raise CycleError(f"recipient {recipient.value} is not part of escalation {escalation_id}")
    raise CycleError(f"no open escalation {escalation_id}")


# ------------------------------------------------------------------------------------------ 5. medical follow-up
def acknowledge_medical_follow_up(state: PlanCycleState, *, escalation_id: str, actor_role: str, actor_id: str,
                                  care_team: TrustedCareTeam, now: datetime) -> PlanCycleState:
    """The patient's ASSIGNED doctor records that medical follow-up happened. Only then can plans start again.

    `care_team` must be a TrustedCareTeam resolved by app.gmp.trusted.resolve_care_team for `state.patient_id`
    (users/<patient>.doctor_id pointing to a user with role "doctor"); a hand-built CareTeam is refused. Rejected
    (CycleError): an untrusted or other patient's care team, a role other than "doctor", an empty / non-string actor
    id, a patient with no verified doctor, any doctor other than the verified one (exact id match), and an
    escalation that is not open for this patient. That the caller really IS `actor_id` must be established by
    authentication (the future API's session token), not by this function.

    Consecutive-plans escalation -> counter reset, a new cycle starts.
    Plan-limit escalation (2.0.0) -> the same: counter and plan count reset, a new cycle starts.
    Critical-event escalation    -> counter unchanged (the interrupted plan was not counted). 2.0.0: the interrupted
        plan keeps its slot. If P1 was interrupted, the remaining P2 slot stays usable (decision R2, D4 = A). If both
        plans of the cycle are used (P2 interrupted) and this follow-up closes the LAST open escalation, a new cycle
        starts (decision R1) - no third plan is ever possible in the old cycle.
    """
    care_team = _trusted_team(care_team, state.patient_id)
    if actor_role != "doctor":
        raise CycleError("only the patient's doctor can record medical follow-up")
    if not isinstance(actor_id, str) or not actor_id.strip():
        raise CycleError("the acknowledging doctor must be identified")
    if not care_team.doctor_id:
        raise CycleError("this patient has no assigned doctor, so no doctor can record medical follow-up")
    if actor_id != care_team.doctor_id:
        raise CycleError("only the patient's assigned doctor can record medical follow-up")
    esc = next((e for e in state.open_escalations if e.escalation_id == escalation_id), None)
    if esc is None:
        raise CycleError(f"no open escalation {escalation_id}")
    if not any(esc.dedupe_key.startswith(f"{prefix}:{state.patient_id}:") for prefix in _ESCALATION_KEY_PREFIXES):
        raise CycleError(f"escalation {escalation_id} does not belong to patient {state.patient_id}")
    closed = esc.model_copy(update={"acknowledged_by": actor_id, "acknowledged_at": now})
    remaining = [e for e in state.open_escalations if e.escalation_id != escalation_id]
    changes = dict(open_escalations=remaining, escalation_history=[*state.escalation_history, closed])
    count, data_focus, plans = state.consecutive_unsuccessful_plans, state.data_collection_focus, state.plans_in_cycle
    restart = esc.reason in CYCLE_RESTARTING_REASONS or (
        esc.reason == EscalationReason.CRITICAL_GLUCOSE_EVENT and plans >= MAX_PLANS_PER_CYCLE
        and state.active_plan_id is None and not remaining)                                  # R1
    if restart:
        count, data_focus, plans = 0, False, 0
        changes.update(consecutive_unsuccessful_plans=0, adapted_second_plan_available=False,
                       data_collection_focus=False, plans_in_cycle=0, cycle_id=f"cyc_{uuid.uuid4().hex[:12]}",
                       cycle_number=state.cycle_number + 1)
    if remaining:
        changes["status"] = CycleStatus.AWAITING_MEDICAL_FOLLOW_UP if all(e.delivered for e in remaining) \
            else CycleStatus.ESCALATION_REQUIRED
    else:
        changes["status"] = _status_after_escalations(plans, data_focus)
        changes["adapted_second_plan_available"] = count == 1
    return _next(state, now, **changes)
