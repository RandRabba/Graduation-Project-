"""GMP meal-plan orchestration. Every step has its own outcome; a plan becomes patient-visible only at step 7.

    1 idempotency   the same (patient, request_id) returns the stored outcome (or the plan already committed for it
                    when the outcome record was lost); a different body -> conflict
    2 hold check    an active generation hold refuses new plans (lifecycle refusal, recorded)
    3 patient data  System Backend bundle (retryable failure if unavailable; never cached, never guessed)
    4 snapshot      auditable, hash-bound PatientDataSnapshot (a retry reuses the stored one)
    5 assessment    dms_ml.meal_plan.assessment (the ML assessment - never re-implemented here); a missing,
                    invalid, contradictory or unapproved requirement -> refusal WITH the structured assessment
      generation    dms_ml.meal_plan.generator (in-process); refusal -> recorded, returned, nothing activated
    6 validation    INDEPENDENT re-validation here (verify_meal_plan) before anything is stored as a plan
    7 storage       day documents + header staged under a per-attempt plan id, then ONE state revision activates
                    the plan (atomic commit; the previous plan becomes 'superseded' in the same revision). One
                    committed plan per request id. A storage failure leaves the previous active plan unchanged.

Glucose events (see lifecycle.py for the precise episode semantics)
    record_glucose_event     fast and durable: ledger check, ONE state revision, ledger entry, inputs for the episode.
                             It never runs generation, so the System Backend's critical-event handling is never
                             delayed by GMP.
    run_pending_regeneration claims the episode's ONE clinical attempt (atomic), runs it and records the outcome.
                             Technical failures release the claim (retryable); clinical outcomes complete it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ...store import StoreError
from . import lifecycle, plan_store
from .data_source import SourceInvalid, SourceRejected, SourceUnavailable
from .identity import VerifiedIdentity
from .library import LibraryUnavailable, ml
from .state import GlucoseEvent

logger = logging.getLogger(__name__)
MAX_START_DAYS_AHEAD = 30            # product rule (not clinical): a plan starts today or within 30 days
COMMIT_ATTEMPTS = 3
TECHNICAL = (StoreError, SourceUnavailable, plan_store.PlanUnreadable, LibraryUnavailable)


@dataclass(frozen=True)
class EngineConfig:
    """The pinned generation inputs. In production every one of them must be approved; today none is
    (production_engine_config() returns None for policy and templates), so production requests are refused."""
    data_use: str
    catalogue: object | None
    registry: object | None
    policy: object | None
    slot_mapping: object | None = None      # dms_ml SlotCategoryMapping; None = slots matched on meal type only
    category_rules: object | None = None    # dms_ml CategoryRuleSet (approved cross-category replacement rules)
    target_protocol: object | None = None   # dms_ml TargetProtocol (released): targets calculated from patient data


def _pinned(path_var: str, sha_var: str, model, is_production):
    """A production input from the environment: the file at $path_var must parse as ``model``, its content hash must
    equal $sha_var, and the ML library must list it as production-approved. Anything else -> None (the request is then
    refused with the matching reason). Nothing is ever loaded unpinned or approved here."""
    import json
    import os
    path, sha = os.environ.get(path_var), os.environ.get(sha_var)
    if not (path and sha):
        return None
    try:
        with open(path, "rb") as f:
            obj = model.model_validate(json.loads(f.read()))
    except (OSError, ValueError):
        logger.warning("GMP: pinned production input %s cannot be loaded; it is not used", path_var)
        return None
    if obj.sha256 != sha or not is_production(obj):
        logger.warning("GMP: pinned production input %s is not an approved production version; it is not used",
                       path_var)
        return None
    return obj


def production_engine_config() -> EngineConfig:
    """The ONLY engine configuration the running service builds: data_use is always "production" and only
    production-pinned, production-REGISTERED inputs are accepted (catalogue, template registry, policy - each by path +
    SHA-256 from the environment). Today no catalogue, registry or policy is registered in the ML library, so every
    request is still refused. The slot-category mapping is the approved one. Test configurations exist only through
    test dependency overrides."""
    import os
    lib = ml()
    cat = None
    path, sha = os.environ.get("DMS_GMP_CATALOGUE_PATH"), os.environ.get("DMS_GMP_CATALOGUE_SHA256")
    if path and sha:
        try:
            loaded = lib.catalogue.load_catalogue(path, expected_sha256=sha)
        except ValueError:
            logger.warning("GMP: pinned production catalogue cannot be loaded; it is not used")
            loaded = None
        cat = loaded if loaded is not None and lib.catalogue.is_production_catalogue(loaded) else None
    registry = _pinned("DMS_GMP_TEMPLATE_REGISTRY_PATH", "DMS_GMP_TEMPLATE_REGISTRY_SHA256",
                       lib.templates.TemplateRegistry, lib.templates.is_production_registry)
    policy = _pinned("DMS_GMP_POLICY_PATH", "DMS_GMP_POLICY_SHA256", lib.policy.GenerationPolicy,
                     lib.policy.is_production_policy)
    # cross-category replacement rules: only a pinned AND production-registered rule set (none exists today, so every
    # cross-category replacement is refused - fail safe)
    rules = _pinned("DMS_GMP_CATEGORY_RULES_PATH", "DMS_GMP_CATEGORY_RULES_SHA256",
                    lib.category_rules.CategoryRuleSet, lib.category_rules.is_production_category_rules)
    # targets calculated from patient data: only a RELEASED target protocol (pinned by path + SHA-256 and listed in
    # the ML library's release registry). Unset = targets must be entered for each patient.
    protocol = _pinned("DMS_GMP_TARGET_PROTOCOL_PATH", "DMS_GMP_TARGET_PROTOCOL_SHA256",
                       lib.target_protocol.TargetProtocol, lib.target_protocol.is_released_protocol)
    return EngineConfig(data_use="production", catalogue=cat, registry=registry, policy=policy,
                        slot_mapping=lib.assessment.APPROVED_SLOT_CATEGORY_MAPPING, category_rules=rules,
                        target_protocol=protocol)


@dataclass
class Outcome:
    kind: str     # generated | refused | on_hold | retryable_failure | source_rejected | conflict | recorded | cleared
    plan: object | None = None
    refusal: object | None = None
    detail: str | None = None
    status: int | None = None
    extra: dict = field(default_factory=dict)


def _fingerprint(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def with_targets(lib, bundle, engine, start: date, duration: int):
    """Entered (submitted) targets win; otherwise, with a released target protocol, the targets are CALCULATED from
    the patient's data for this plan's dates (deterministic, so a replacement re-derives the same set). A refused
    calculation leaves the bundle without targets: the request is then refused with the missing-targets reason."""
    protocol = getattr(engine, "target_protocol", None)
    if protocol is None:
        return bundle
    end = start + timedelta(days=duration - 1)
    calculated, why = lib.target_protocol.with_plan_targets(bundle, protocol, start_date=start, end_date=end,
                                                            data_use=engine.data_use)
    if why is not None:
        logger.info("GMP: targets not calculated (%s)", why.code)
    return calculated


def _refusal(lib, *, request_id, patient_id, now, stage, code, detail, field_name=None):
    C = lib.contracts
    return C.GenerationRefusal(request_id=request_id, patient_id=patient_id, refused_at=now, stage=stage,
                               reasons=(C.RefusalReason(code=code, detail=detail, field=field_name),))


def _generate(lib, store, *, bundle, request_id, patient_id, duration, start, time_zone, trigger, trigger_event_id,
              engine: EngineConfig, now):
    """-> (MealPlan | GenerationRefusal, NutritionalAssessment | None) (steps 4-6).
    Raises StoreError / PlanUnreadable on storage failure."""
    C = lib.contracts
    bundle = with_targets(lib, bundle, engine, start, duration)
    snapshot = plan_store.save_snapshot(store, C.make_snapshot(bundle, request_id=request_id, created_at=now))
    try:
        assessment, request = lib.assessment.assess_plan_request(
            bundle, request_id=request_id, duration_days=duration, start_date=start, time_zone=time_zone,
            data_use=engine.data_use, policy=engine.policy, now=now, trigger=trigger,
            trigger_event_id=trigger_event_id, slot_mapping=getattr(engine, "slot_mapping", None))
    except ValueError:
        return _refusal(lib, request_id=request_id, patient_id=patient_id, now=now, stage="request",
                        code="targets_invalid", detail="the request or the target slots are not valid"), None
    if not assessment.proceed:
        return lib.assessment.refusal_from_assessment(assessment, request, now), assessment
    for name, code, stage in (("catalogue", "catalogue_not_approved", "catalogue"),
                              ("registry", "templates_not_approved", "templates")):
        if getattr(engine, name) is None:
            return _refusal(lib, request_id=request_id, patient_id=patient_id, now=now, stage=stage, code=code,
                            field_name=name, detail=f"no approved {name} is configured for {engine.data_use} use"), \
                assessment
    plan_id = f"mp-{request_id}-{uuid.uuid4().hex[:10]}"           # unique per attempt: retries never collide
    result = lib.generator.generate_meal_plan(request=request, snapshot=snapshot, catalogue=engine.catalogue,
                                              registry=engine.registry, policy=engine.policy, now=now,
                                              plan_id=plan_id)
    if isinstance(result, C.GenerationRefusal):
        return result, assessment
    report = lib.validator.verify_meal_plan(result, request=request, snapshot=snapshot, catalogue=engine.catalogue,
                                            registry=engine.registry, policy=engine.policy, validated_at=now)
    if not report.passed or report.plan_content_sha256 != result.validation.plan_content_sha256:
        failed = report.failed or (C.ValidationCheck(check_id="V18_completeness", passed=False, failures=1,
                                                     detail="report mismatch"),)
        return C.GenerationRefusal(request_id=request_id, patient_id=patient_id, refused_at=now, stage="validation",
                                   reasons=(C.RefusalReason(code="validation_failed", field="plan",
                                                            detail="backend re-validation failed"),),
                                   failed_checks=failed), assessment
    return result, assessment


def _commit(store, patient_id, now, change):
    """Apply ``change`` to the latest state and commit it (compare-and-set), reloading on conflicts."""
    for _ in range(COMMIT_ATTEMPTS):
        state = plan_store.load_or_new_state(store, patient_id, now)
        new = change(state)
        try:
            return plan_store.commit_state(store, state, new)
        except plan_store.StateConflict:
            continue
    return None


def _record_outcome(store, uid, request_id, record) -> None:
    """The plan or refusal is already final; a lost outcome record is recovered from the state on retry."""
    try:
        plan_store.put_request_record(store, uid, request_id, record)
    except StoreError as exc:
        logger.warning("GMP: request outcome record not written (%s); recoverable on retry", type(exc).__name__)


def request_plan(store, *, identity: VerifiedIdentity, request_id: str, duration_days: int, start_date: date,
                 time_zone: str, source, engine: EngineConfig, now: datetime) -> Outcome:
    lib = ml()
    uid = identity.uid
    body = {"request_id": request_id, "duration_days": duration_days, "start_date": start_date.isoformat(),
            "time_zone": time_zone}
    fp = _fingerprint(body)
    # 1 idempotency -----------------------------------------------------------------------------------------------
    try:
        rec = plan_store.get_request_record(store, uid, request_id)
        state = plan_store.load_or_new_state(store, uid, now)
    except StoreError:
        return Outcome("retryable_failure", detail="storage unavailable", status=503)
    if rec is not None:
        if rec.get("fingerprint") != fp:
            return Outcome("conflict", detail="this request id was used with different content", status=409)
        return _replay(lib, store, uid, rec)
    committed = state.version_for_request(request_id)
    if committed is not None:                             # committed earlier, outcome record lost
        _record_outcome(store, uid, request_id, {"fingerprint": fp, "outcome": "generated",
                                                 "plan_id": committed.plan_id})
        return Outcome("generated", plan=plan_store.visible_plan(store, state, committed.plan_id),
                       extra={"replayed": True})
    try:
        today = now.astimezone(ZoneInfo(time_zone)).date()
    except (ZoneInfoNotFoundError, ValueError):
        return Outcome("refused", refusal=_refusal(lib, request_id=request_id, patient_id=uid, now=now,
                                                   stage="request", code="targets_invalid",
                                                   detail="unknown time zone"), status=422)
    if not (today <= start_date <= today + timedelta(days=MAX_START_DAYS_AHEAD)):
        return Outcome("refused", refusal=_refusal(lib, request_id=request_id, patient_id=uid, now=now,
                                                   stage="request", code="targets_invalid",
                                                   detail="the plan must start today or within 30 days"),
                       status=422)
    # 2 hold ------------------------------------------------------------------------------------------------------
    if state.active_hold is not None:
        refusal = _refusal(lib, request_id=request_id, patient_id=uid, now=now, stage="lifecycle",
                           code="generation_on_hold", field_name="hold",
                           detail="plan generation is paused until a doctor evaluates and clears it")
        _record_outcome(store, uid, request_id, {"fingerprint": fp, "outcome": "on_hold",
                                                 "refusal": json.loads(refusal.model_dump_json())})
        return Outcome("on_hold", refusal=refusal, extra={"hold": state.active_hold})
    # 3 patient data ----------------------------------------------------------------------------------------------
    try:
        bundle = source.fetch_bundle(identity)
    except SourceUnavailable as exc:
        return Outcome("retryable_failure", detail=str(exc), status=503)
    except SourceRejected as exc:
        return Outcome("source_rejected", detail=str(exc), status=403 if exc.status in (401, 403) else 404)
    except SourceInvalid as exc:
        return Outcome("retryable_failure", detail=f"patient data invalid: {exc}", status=502)
    if bundle.patient_id != uid:
        return Outcome("retryable_failure", detail="patient data belong to another patient", status=502)
    # 4-7 ---------------------------------------------------------------------------------------------------------
    try:
        result, assessment = _generate(lib, store, bundle=bundle, request_id=request_id, patient_id=uid,
                                       duration=duration_days, start=start_date, time_zone=time_zone,
                                       trigger="patient_request", trigger_event_id=None, engine=engine, now=now)
        if isinstance(result, lib.contracts.GenerationRefusal):
            _record_outcome(store, uid, request_id, {"fingerprint": fp, "outcome": "refused",
                                                     "refusal": json.loads(result.model_dump_json())})
            return Outcome("refused", refusal=result,
                           extra={"assessment": assessment} if assessment is not None and not assessment.proceed
                           else {})
        plan_store.stage_plan(store, result)

        def activate(st):
            if st.version_for_request(request_id) is not None:   # a concurrent attempt of this request won
                return st
            return lifecycle.activate_plan(st, lifecycle.next_version(
                st, plan=result, trigger="patient_request", trigger_event_id=None, now=now), now)
        final = _commit(store, uid, now, activate)
    except (StoreError, plan_store.PlanUnreadable) as exc:
        logger.warning("GMP: storage failure during plan generation (%s)", type(exc).__name__)
        return Outcome("retryable_failure", detail="storage unavailable; the current plan is unchanged", status=503)
    except lifecycle.LifecycleError as exc:            # a hold was set while generating
        return Outcome("on_hold", detail=str(exc), status=409)
    if final is None:
        return Outcome("retryable_failure", detail="concurrent updates; try again", status=503)
    winner = final.version_for_request(request_id)
    plan = result if winner.plan_id == result.plan_id else plan_store.visible_plan(store, final, winner.plan_id)
    _record_outcome(store, uid, request_id, {"fingerprint": fp, "outcome": "generated", "plan_id": winner.plan_id})
    return Outcome("generated", plan=plan)


def _replay(lib, store, uid, rec) -> Outcome:
    if rec["outcome"] == "generated":
        state = plan_store.load_state(store, uid)
        plan = plan_store.visible_plan(store, state, rec["plan_id"]) if state else None
        return Outcome("generated", plan=plan, extra={"replayed": True})
    refusal = lib.contracts.GenerationRefusal.model_validate(rec["refusal"])
    return Outcome("on_hold" if rec["outcome"] == "on_hold" else "refused", refusal=refusal,
                   extra={"replayed": True})


# ---------------------------------------------------------------------------------------------- glucose events
def record_glucose_event(store, *, event: GlucoseEvent, bundle, now: datetime) -> Outcome:
    """Durably record one authoritative classification. Never generates. extra['runnable'] tells the caller whether
    the patient's open episode owes its regeneration attempt (to be run by run_pending_regeneration)."""
    if bundle is not None and bundle.patient_id != event.patient_id:
        return Outcome("source_rejected", detail="the bundle belongs to another patient", status=422)
    try:
        if plan_store.event_seen(store, event.patient_id, event.event_id):
            action, state = "duplicate", plan_store.load_state(store, event.patient_id)
        else:
            box = {}

            def change(st):
                new, act = lifecycle.on_glucose_event(st, event, now)
                box["action"] = act
                return new
            state = _commit(store, event.patient_id, now, change)
            if state is None:
                return Outcome("retryable_failure", detail="concurrent updates; resend the event", status=503)
            action = box["action"]
            plan_store.record_event(store, event.patient_id, event.event_id, action, now)
        ep = state.open_episode if state else None
        if bundle is not None and ep is not None and not ep.attempt_completed:
            plan_store.put_regeneration_inputs(store, ep.episode_id, event.patient_id, bundle)
    except StoreError:
        return Outcome("retryable_failure", detail="storage unavailable; resend the event", status=503)
    runnable = lifecycle.attempt_runnable(ep, now)
    return Outcome("recorded", detail=action, extra={"action": action, "runnable": runnable})


def run_pending_regeneration(store, *, patient_id: str, engine: EngineConfig, now: datetime) -> Outcome:
    """Claim and run the open episode's ONE clinical regeneration attempt (if it is owed and unclaimed)."""
    lib = ml()
    claim_id = f"claim-{uuid.uuid4().hex[:16]}"
    box = {}

    def claim(st):
        ep = st.open_episode
        if not lifecycle.attempt_runnable(ep, now):
            box["episode"] = None
            return st
        box["episode"] = ep.episode_id
        return lifecycle.claim_attempt(st, ep.episode_id, claim_id, now)
    try:
        state = _commit(store, patient_id, now, claim)
    except StoreError:
        return Outcome("retryable_failure", detail="storage unavailable", status=503)
    episode_id = box.get("episode")
    if state is None or episode_id is None:
        return Outcome("recorded", detail="nothing to run", extra={"action": "nothing_to_run"})
    episode = next(e for e in state.episodes if e.episode_id == episode_id)

    def finish(outcome, **kw):
        return _commit(store, patient_id, now, lambda st: lifecycle.complete_attempt(
            st, episode_id, claim_id, outcome, now, **kw))

    def technical(error):
        try:
            _commit(store, patient_id, now, lambda st: lifecycle.technical_failure(st, episode_id, claim_id, now,
                                                                                  error))
        except (StoreError, lifecycle.LifecycleError):
            logger.warning("GMP: technical failure not recorded; the claim expires after its lease")
        return Outcome("retryable_failure", detail=f"technical failure: {error}", status=503,
                       extra={"action": "technical_failure"})
    try:
        active = state.active_version
        if active is None:
            finish("not_applicable", detail="no active plan to regenerate")
            return Outcome("recorded", detail="regeneration_not_applicable",
                           extra={"action": "regeneration_not_applicable"})
        bundle = plan_store.get_regeneration_inputs(store, episode_id, patient_id)
        if bundle is None:
            return technical("no patient data delivered for this episode yet")
        current = plan_store.load_plan(store, active.plan_id, patient_id)
        start = now.astimezone(ZoneInfo(current.time_zone)).date()
        result, _ = _generate(lib, store, bundle=bundle, request_id=episode.regeneration_request_id,
                           patient_id=patient_id, duration=current.duration_days, start=start,
                           time_zone=current.time_zone, trigger="critical_glucose_regeneration",
                           trigger_event_id=episode.opened_by_event, engine=engine, now=now)
        if isinstance(result, lib.contracts.GenerationRefusal):
            codes = ",".join(r.code for r in result.reasons)[:250]
            finish("refused", detail=f"refused: {codes}")
            return Outcome("refused", refusal=result, extra={"action": "regeneration_refused"})
        plan_store.stage_plan(store, result)
        done = _commit(store, patient_id, now, lambda st: lifecycle.complete_attempt(
            st, episode_id, claim_id, "succeeded", now,
            plan_version=lifecycle.next_version(st, plan=result, trigger="critical_glucose_regeneration",
                                                trigger_event_id=episode.opened_by_event, now=now)))
        if done is None:
            return technical("commit conflict")
        return Outcome("generated", plan=result, extra={"action": "regenerated"})
    except TECHNICAL as exc:
        return technical(type(exc).__name__)
    except lifecycle.LifecycleError as exc:            # the claim was lost (lease expired and taken over)
        return Outcome("recorded", detail=str(exc), extra={"action": "claim_lost"})


def handle_glucose_event(store, *, event: GlucoseEvent, bundle, engine: EngineConfig, now: datetime) -> Outcome:
    """Record the event and, when an attempt is owed, run it synchronously (used by operations tooling and tests;
    the HTTP endpoint records synchronously and runs the attempt in the background)."""
    rec = record_glucose_event(store, event=event, bundle=bundle, now=now)
    if rec.kind != "recorded" or not rec.extra.get("runnable"):
        return rec
    return run_pending_regeneration(store, patient_id=event.patient_id, engine=engine, now=now)


def clear_hold(store, *, patient_id: str, doctor_uid: str, decision_reference: str, now: datetime) -> Outcome:
    try:
        state = _commit(store, patient_id, now, lambda st: lifecycle.clear_hold(
            st, doctor_uid=doctor_uid, decision_reference=decision_reference, now=now))
    except lifecycle.LifecycleError as exc:
        return Outcome("conflict", detail=str(exc), status=409)
    except StoreError:
        return Outcome("retryable_failure", detail="storage unavailable", status=503)
    if state is None:
        return Outcome("retryable_failure", detail="concurrent updates; try again", status=503)
    return Outcome("cleared", extra={"state": state})


# ------------------------------------------------------------------------------------------- assessment only
def assess_for_patient(*, identity: VerifiedIdentity, duration_days: int, start_date: date, time_zone: str, source,
                       engine: EngineConfig, now: datetime) -> Outcome:
    """The ML assessment of the patient's CURRENT data for a plan request (read only: nothing is stored)."""
    lib = ml()
    try:
        bundle = source.fetch_bundle(identity)
    except SourceUnavailable as exc:
        return Outcome("retryable_failure", detail=str(exc), status=503)
    except SourceRejected as exc:
        return Outcome("source_rejected", detail=str(exc), status=403 if exc.status in (401, 403) else 404)
    except SourceInvalid as exc:
        return Outcome("retryable_failure", detail=f"patient data invalid: {exc}", status=502)
    if bundle.patient_id != identity.uid:
        return Outcome("retryable_failure", detail="patient data belong to another patient", status=502)
    return _assessed(lib, bundle, duration_days, start_date, time_zone, engine, now)


def assess_snapshot_for_clinician(store, *, patient_id: str, duration_days: int, start_date: date, time_zone: str,
                                  engine: EngineConfig, now: datetime) -> Outcome:
    """Read-only clinician preview: the ML assessment of the patient's LATEST stored snapshot (the data of their last
    plan request). No live patient data are fetched (the System Backend serves those only to the patient), nothing is
    stored, nothing is approved."""
    lib = ml()
    try:
        snap = plan_store.latest_snapshot(store, patient_id)
    except StoreError:
        return Outcome("retryable_failure", detail="storage unavailable", status=503)
    if snap is None:
        return Outcome("not_found", detail="no patient data snapshot yet (the patient has not requested a plan)",
                       status=404)
    out = _assessed(lib, snap.bundle, duration_days, start_date, time_zone, engine, now)
    out.extra["snapshot"] = {"snapshot_id": snap.snapshot_id, "taken_at": snap.created_at.isoformat(),
                             "data_generated_at": snap.bundle.generated_at.isoformat()}
    return out


def _assessed(lib, bundle, duration_days, start_date, time_zone, engine, now) -> Outcome:
    bundle = with_targets(lib, bundle, engine, start_date, duration_days)
    try:
        assessment, _ = lib.assessment.assess_plan_request(
            bundle, request_id=f"assess-{uuid.uuid4().hex[:16]}", duration_days=duration_days, start_date=start_date,
            time_zone=time_zone, data_use=engine.data_use, policy=engine.policy, now=now,
            slot_mapping=getattr(engine, "slot_mapping", None))
    except ValueError:
        return Outcome("invalid_request", detail="the duration, start date or time zone is not valid", status=422)
    return Outcome("assessed", extra={"assessment": assessment})
