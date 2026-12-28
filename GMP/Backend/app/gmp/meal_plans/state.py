"""MealPlanPatientState - the GMP Backend's lifecycle record for one patient (one revision per change).

    active_plan_id   the ONE plan the patient sees (None before the first plan)
    versions         every committed plan (PlanVersion, from the meal-plan contract): active / superseded
    episodes         critical-glucose episodes, each with exactly ONE clinical regeneration attempt
    holds            temporary generation holds (set when the patient is still critical after the attempt;
                     released only by a documented doctor clearance)
    processed_events recent glucose events already handled (the durable event ledger in plan_store is the
                     authoritative duplicate check; this list is the in-state audit trail)

Regeneration attempt of an episode (schema 1.1.0)
    pending       the attempt is owed but not running (new episode, or released after a TECHNICAL failure)
    in_progress   claimed by one worker (claim_id) until claimed_until; an expired claim may be taken over
    succeeded     clinical outcome: a validated plan was activated (same revision)
    refused       clinical outcome: generation / validation refused; the previous plan stays active
    not_applicable  clinical outcome: there was no active plan to regenerate
    technical_failure_exhausted  MAX_TECHNICAL_FAILURES technical failures in a row; treated as completed so a
                  persistent critical state still leads to a hold (fail safe)
Only the four last states COMPLETE the attempt (completed_at is set). Technical failures never complete it.

Invariants (validated): at most one active version and it is active_plan_id; at most one active hold; at most one
episode that is open or on hold; an active hold belongs to an on-hold episode; claims only while in_progress.
"""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from dms_ml.meal_plan.contracts import ID, REQUEST_ID, Contract, GlucoseClassification, PlanVersion, UtcDatetime

STATE_SCHEMA_VERSION = "1.1.0"
MAX_PROCESSED_EVENTS = 2000
COMPLETED = ("succeeded", "refused", "not_applicable", "technical_failure_exhausted")


class GlucoseEvent(Contract):
    """An AUTHORITATIVE classification of one reading, sent by the System Backend. GMP never classifies."""
    event_id: str = Field(pattern=ID)
    patient_id: str = Field(pattern=ID)
    reading_id: str = Field(pattern=ID)
    measured_at: UtcDatetime
    classification: GlucoseClassification
    classification_source: str = Field(min_length=1, max_length=120)


class ProcessedEvent(Contract):
    event_id: str = Field(pattern=ID)
    classification: GlucoseClassification
    outcome: Literal["recorded", "episode_opened", "episode_resolved", "already_regenerating", "hold_set",
                     "recorded_during_hold", "late_reading"]
    at: UtcDatetime


class CriticalEpisode(Contract):
    episode_id: str = Field(pattern=ID)
    opened_by_event: str = Field(pattern=ID)
    opened_at: UtcDatetime
    regeneration: Literal["pending", "in_progress", "succeeded", "refused", "not_applicable",
                          "technical_failure_exhausted"]
    regeneration_request_id: str = Field(pattern=REQUEST_ID)
    claim_id: str | None = Field(None, pattern=ID)
    claimed_until: UtcDatetime | None = None
    technical_failures: int = Field(0, ge=0)
    last_technical_error: str | None = Field(None, max_length=200)
    completed_at: UtcDatetime | None = None
    regeneration_plan_id: str | None = Field(None, pattern=ID)
    regeneration_detail: str | None = Field(None, max_length=300)
    status: Literal["open", "resolved", "on_hold", "cleared"]
    closed_at: UtcDatetime | None = None

    @model_validator(mode="after")
    def _v(self):
        if (self.status in ("resolved", "cleared")) != (self.closed_at is not None):
            raise ValueError("a closed episode records when it closed (and only a closed one does)")
        if (self.regeneration == "succeeded") != (self.regeneration_plan_id is not None):
            raise ValueError("a successful regeneration names its plan (and only it does)")
        if (self.regeneration == "in_progress") != (self.claim_id is not None and self.claimed_until is not None):
            raise ValueError("exactly an in-progress attempt carries a claim")
        if (self.regeneration in COMPLETED) != (self.completed_at is not None):
            raise ValueError("exactly a completed attempt records when it completed")
        if self.status in ("resolved", "on_hold", "cleared") and self.regeneration not in COMPLETED:
            raise ValueError("an episode closes or holds only after its attempt completed")
        return self

    @property
    def attempt_completed(self) -> bool:
        return self.regeneration in COMPLETED


class GenerationHold(Contract):
    hold_id: str = Field(pattern=ID)
    reason: Literal["critical_after_regeneration"]
    episode_id: str = Field(pattern=ID)
    critical_event_id: str = Field(pattern=ID)
    set_at: UtcDatetime
    status: Literal["active", "cleared"]
    cleared_by: str | None = Field(None, pattern=ID)
    cleared_at: UtcDatetime | None = None
    decision_reference: str | None = Field(None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def _v(self):
        cleared = (self.cleared_by, self.cleared_at, self.decision_reference)
        if (self.status == "cleared") != all(x is not None for x in cleared):
            raise ValueError("a cleared hold records who cleared it, when, and the clinical decision reference")
        if self.status == "active" and any(x is not None for x in cleared):
            raise ValueError("an active hold has no clearance data")
        return self


class MealPlanPatientState(Contract):
    schema_version: Literal["1.1.0"] = STATE_SCHEMA_VERSION
    patient_id: str = Field(pattern=ID)
    revision: int = Field(ge=0)
    updated_at: UtcDatetime
    active_plan_id: str | None = Field(None, pattern=ID)
    versions: tuple[PlanVersion, ...] = ()
    episodes: tuple[CriticalEpisode, ...] = ()
    holds: tuple[GenerationHold, ...] = ()
    processed_events: tuple[ProcessedEvent, ...] = Field((), max_length=MAX_PROCESSED_EVENTS)

    @model_validator(mode="after")
    def _invariants(self):
        active = [v for v in self.versions if v.status == "active"]
        if len(active) > 1:
            raise ValueError("never two active plans")
        if (active[0].plan_id if active else None) != self.active_plan_id:
            raise ValueError("active_plan_id must be the one active version")
        ids = [v.plan_id for v in self.versions]
        if len(ids) != len(set(ids)) or [v.version_number for v in self.versions] != list(range(1, len(ids) + 1)):
            raise ValueError("plan versions are unique and numbered 1..n")
        reqs = [v.request_id for v in self.versions]
        if len(reqs) != len(set(reqs)):
            raise ValueError("one committed plan per request id")
        if sum(h.status == "active" for h in self.holds) > 1:
            raise ValueError("at most one active hold")
        if sum(e.status in ("open", "on_hold") for e in self.episodes) > 1:
            raise ValueError("at most one open critical episode")
        for h in self.holds:
            if h.status == "active":
                ep = next((e for e in self.episodes if e.episode_id == h.episode_id), None)
                if ep is None or ep.status != "on_hold":
                    raise ValueError("an active hold belongs to an on-hold episode")
        ev = [p.event_id for p in self.processed_events]
        if len(ev) != len(set(ev)):
            raise ValueError("an event is processed once")
        return self

    @property
    def active_hold(self) -> GenerationHold | None:
        return next((h for h in self.holds if h.status == "active"), None)

    @property
    def open_episode(self) -> CriticalEpisode | None:
        return next((e for e in self.episodes if e.status in ("open", "on_hold")), None)

    @property
    def active_version(self) -> PlanVersion | None:
        return next((v for v in self.versions if v.status == "active"), None)

    def processed(self, event_id: str) -> ProcessedEvent | None:
        return next((p for p in self.processed_events if p.event_id == event_id), None)

    def version_for_request(self, request_id: str) -> PlanVersion | None:
        return next((v for v in self.versions if v.request_id == request_id), None)


def new_state(patient_id: str, now) -> MealPlanPatientState:
    return MealPlanPatientState(patient_id=patient_id, revision=0, updated_at=now)
