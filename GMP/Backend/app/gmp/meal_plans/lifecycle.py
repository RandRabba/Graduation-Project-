"""Pure lifecycle transitions for GMP meal plans. Each returns a NEW state (revision + 1) or the same object when
nothing changes; plan_store commits it atomically (compare-and-set on the revision).

Glucose events carry the AUTHORITATIVE classification. GMP never classifies readings or invents thresholds.
Readings are judged by WHEN THEY WERE MEASURED (measured_at), not when the event arrived.

Critical episode (precise semantics)
  * OPENED by the first critical classification while no episode is open. Its single clinical regeneration
    attempt starts PENDING - nothing is consumed yet.
  * The attempt is CLAIMED by one worker (claim_attempt, atomic) and ends in exactly one of:
        clinical outcome  succeeded / refused / not_applicable          -> attempt COMPLETED (never repeated)
        technical failure (storage, data source or library unavailable) -> claim released, attempt PENDING again
                          (after MAX_TECHNICAL_FAILURES consecutive technical failures: technical_failure_exhausted,
                          treated as completed - fail safe, so a persistent critical state still leads to a hold)
    A claim expires after its lease (a crashed worker never blocks the attempt and never doubles it).
  * While the attempt is not completed: further critical or non-critical events are only recorded.
  * After completion:
        critical reading measured AFTER completed_at     -> "still critical": temporary generation HOLD
        non-critical reading measured AFTER completed_at -> episode RESOLVED (closed); a later critical reading opens
                                                            a NEW episode with its own single attempt
        any reading measured at/before completed_at      -> recorded as a late reading (decides nothing)
  * A hold is released only by a documented doctor clearance; the episode is then CLEARED (closed).
Controlled abnormal readings never set a hold and never stop GMP. An updated plan for them is generated only when an
approved policy requires it (none is approved: CONTROLLED_UPDATE_RULE is None).
Duplicate event ids change nothing. A hold never disables GMP permanently and never removes plans or history.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

from dms_ml.meal_plan.contracts import PlanVersion

from .state import (COMPLETED, MAX_PROCESSED_EVENTS, CriticalEpisode, GenerationHold, GlucoseEvent,
                    MealPlanPatientState, ProcessedEvent)

CONTROLLED_UPDATE_RULE = None          # no approved rule regenerates plans for controlled abnormal readings
MAX_TECHNICAL_FAILURES = 5             # technical retries of the ONE clinical attempt (operational setting)
CLAIM_LEASE = timedelta(minutes=5)


class LifecycleError(ValueError):
    pass


def regeneration_request_id(event_id: str) -> str:
    return "crit-" + hashlib.sha256(f"gmp-critical|{event_id}".encode()).hexdigest()[:24]


def _next(state: MealPlanPatientState, now: datetime, **changes) -> MealPlanPatientState:
    data = {**{k: getattr(state, k) for k in type(state).model_fields}, **changes,
            "revision": state.revision + 1, "updated_at": now}
    # full re-validation (model_copy does not validate): every nested record and every invariant is checked again
    return MealPlanPatientState.model_validate(MealPlanPatientState(**data).model_dump())


def _record(state, event: GlucoseEvent, outcome: str, now) -> tuple[ProcessedEvent, ...]:
    entry = ProcessedEvent(event_id=event.event_id, classification=event.classification, outcome=outcome, at=now)
    return (*state.processed_events, entry)[-MAX_PROCESSED_EVENTS:]


def _replace(items, old, new):
    return tuple(new if x is old else x for x in items)


def _episode(state, episode_id) -> CriticalEpisode:
    ep = next((e for e in state.episodes if e.episode_id == episode_id), None)
    if ep is None:
        raise LifecycleError("unknown episode")
    return ep


def attempt_runnable(ep: CriticalEpisode | None, now: datetime) -> bool:
    """The episode's attempt is owed and nobody holds a live claim on it."""
    if ep is None or ep.status != "open":
        return False
    return ep.regeneration == "pending" or (ep.regeneration == "in_progress" and ep.claimed_until <= now)


def on_glucose_event(state: MealPlanPatientState, event: GlucoseEvent,
                     now: datetime) -> tuple[MealPlanPatientState, str]:
    """-> (new state, action): duplicate / recorded / late_reading / episode_resolved / episode_opened /
    already_regenerating / hold_set / recorded_during_hold."""
    if event.patient_id != state.patient_id:
        raise LifecycleError("the event belongs to another patient")
    if state.processed(event.event_id) is not None:
        return state, "duplicate"
    ep = state.open_episode
    if state.active_hold is not None:
        return _next(state, now, processed_events=_record(state, event, "recorded_during_hold", now)), \
            "recorded_during_hold"
    if ep is not None and ep.attempt_completed and event.measured_at <= ep.completed_at:
        return _next(state, now, processed_events=_record(state, event, "late_reading", now)), "late_reading"
    if event.classification != "critical":
        if ep is not None and ep.attempt_completed:
            closed = ep.model_copy(update={"status": "resolved", "closed_at": now})
            return _next(state, now, episodes=_replace(state.episodes, ep, closed),
                         processed_events=_record(state, event, "episode_resolved", now)), "episode_resolved"
        return _next(state, now, processed_events=_record(state, event, "recorded", now)), "recorded"
    if ep is None:
        opened = CriticalEpisode(episode_id=f"ep-{event.event_id}"[:128], opened_by_event=event.event_id,
                                 opened_at=now, regeneration="pending",
                                 regeneration_request_id=regeneration_request_id(event.event_id), status="open")
        return _next(state, now, episodes=(*state.episodes, opened),
                     processed_events=_record(state, event, "episode_opened", now)), "episode_opened"
    if not ep.attempt_completed:
        return _next(state, now, processed_events=_record(state, event, "already_regenerating", now)), \
            "already_regenerating"
    hold = GenerationHold(hold_id=f"hold-{event.event_id}"[:128], reason="critical_after_regeneration",
                          episode_id=ep.episode_id, critical_event_id=event.event_id, set_at=now, status="active")
    on_hold = ep.model_copy(update={"status": "on_hold"})
    return _next(state, now, episodes=_replace(state.episodes, ep, on_hold), holds=(*state.holds, hold),
                 processed_events=_record(state, event, "hold_set", now)), "hold_set"


def claim_attempt(state: MealPlanPatientState, episode_id: str, claim_id: str, now: datetime,
                  lease: timedelta = CLAIM_LEASE) -> MealPlanPatientState:
    ep = _episode(state, episode_id)
    if not attempt_runnable(ep, now):
        raise LifecycleError("the attempt is not runnable (completed, closed or claimed by another worker)")
    claimed = ep.model_copy(update={"regeneration": "in_progress", "claim_id": claim_id,
                                    "claimed_until": now + lease})
    return _next(state, now, episodes=_replace(state.episodes, ep, claimed))


def _owned(state, episode_id, claim_id) -> CriticalEpisode:
    ep = _episode(state, episode_id)
    if ep.regeneration != "in_progress" or ep.claim_id != claim_id:
        raise LifecycleError("this worker no longer holds the claim")
    return ep


def complete_attempt(state: MealPlanPatientState, episode_id: str, claim_id: str, outcome: str, now: datetime, *,
                     plan_version: PlanVersion | None = None, detail: str | None = None) -> MealPlanPatientState:
    """Record the CLINICAL outcome of the ONE attempt; a success also activates the new plan in the SAME revision
    (atomic replacement: the previous plan becomes superseded)."""
    if outcome not in ("succeeded", "refused", "not_applicable"):
        raise LifecycleError(f"{outcome} is not a clinical outcome")
    if (outcome == "succeeded") != (plan_version is not None):
        raise LifecycleError("a successful regeneration activates exactly one plan")
    ep = _owned(state, episode_id, claim_id)
    done = ep.model_copy(update={"regeneration": outcome, "claim_id": None, "claimed_until": None,
                                 "completed_at": now, "regeneration_detail": detail,
                                 "regeneration_plan_id": plan_version.plan_id if plan_version else None})
    episodes = _replace(state.episodes, ep, done)
    if plan_version is None:
        return _next(state, now, episodes=episodes)
    versions, active_id = _activated(state, plan_version, now)
    return _next(state, now, episodes=episodes, versions=versions, active_plan_id=active_id)


def technical_failure(state: MealPlanPatientState, episode_id: str, claim_id: str, now: datetime,
                      error: str) -> MealPlanPatientState:
    """A TECHNICAL failure releases the claim (the clinical attempt stays owed), up to MAX_TECHNICAL_FAILURES."""
    ep = _owned(state, episode_id, claim_id)
    n = ep.technical_failures + 1
    exhausted = n >= MAX_TECHNICAL_FAILURES
    upd = {"regeneration": "technical_failure_exhausted" if exhausted else "pending", "claim_id": None,
           "claimed_until": None, "technical_failures": n, "last_technical_error": error[:200],
           "completed_at": now if exhausted else None,
           "regeneration_detail": "technical failures exhausted" if exhausted else None}
    return _next(state, now, episodes=_replace(state.episodes, ep, ep.model_copy(update=upd)))


def _activated(state: MealPlanPatientState, version: PlanVersion, now: datetime):
    if any(v.plan_id == version.plan_id for v in state.versions):
        raise LifecycleError("this plan is already committed")
    if state.version_for_request(version.request_id) is not None:
        raise LifecycleError("a plan for this request is already committed")
    if version.status != "active" or version.version_number != len(state.versions) + 1:
        raise LifecycleError("the new version must be active and numbered next")
    versions = tuple(v.model_copy(update={"status": "superseded", "superseded_at": now,
                                          "superseded_by": version.plan_id}) if v.status == "active" else v
                     for v in state.versions)
    return (*versions, version), version.plan_id


def activate_plan(state: MealPlanPatientState, version: PlanVersion, now: datetime) -> MealPlanPatientState:
    """A validated, stored plan becomes the ONE active plan; the previous one is superseded (kept in history)."""
    if state.active_hold is not None:
        raise LifecycleError("generation is on hold: no new plan can be activated")
    versions, active_id = _activated(state, version, now)
    return _next(state, now, versions=versions, active_plan_id=active_id)


def clear_hold(state: MealPlanPatientState, *, doctor_uid: str, decision_reference: str,
               now: datetime) -> MealPlanPatientState:
    hold = state.active_hold
    if hold is None:
        raise LifecycleError("there is no active generation hold")
    cleared = GenerationHold.model_validate(hold.model_copy(update={
        "status": "cleared", "cleared_by": doctor_uid, "cleared_at": now,
        "decision_reference": decision_reference}).model_dump())
    ep = _episode(state, hold.episode_id)
    closed = ep.model_copy(update={"status": "cleared", "closed_at": now})
    return _next(state, now, holds=_replace(state.holds, hold, cleared),
                 episodes=_replace(state.episodes, ep, closed))


def next_version(state: MealPlanPatientState, *, plan, trigger: str, trigger_event_id: str | None,
                 now: datetime) -> PlanVersion:
    return PlanVersion(plan_id=plan.plan_id, version_number=len(state.versions) + 1, request_id=plan.request_id,
                       status="active", trigger=trigger, trigger_event_id=trigger_event_id,
                       duration_days=plan.duration_days, start_date=plan.start_date, end_date=plan.end_date,
                       activated_at=now, content_sha256=plan.validation.plan_content_sha256)

