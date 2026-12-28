"""GMP meal-plan API (Generate My Plan). Patients and doctors authenticate with their Firebase ID token (the same
identity as the patient app); the System Backend authenticates with a service assertion.

    POST /gmp/meal-plans                    patient: request a plan (idempotent request_id); a refusal caused by the
                                            patient assessment carries the structured assessment
    GET  /gmp/meal-plans/assessment         patient: the ML assessment of their CURRENT data for a plan request
                                            (duration_days, start_date, time_zone); read only
    GET  /gmp/clinician/patients/{uid}/assessment-preview
                                            linked doctor: READ-ONLY assessment of the patient's latest stored data
                                            snapshot (no approval or target editing - no such GMP contract exists)
    GET  /gmp/meal-plans/active             patient: the active plan (only committed, validated plans)
    GET  /gmp/meal-plans/history            patient: every committed plan version (active / superseded)
    GET  /gmp/meal-plans/status             patient: active plan id, generation hold, open critical episode
    GET  /gmp/meal-plans/{plan_id}          patient: one committed plan of their own
    POST /gmp/meal-plans/holds/clear        doctor (linked to the patient): documented clearance of a hold
    POST /gmp/internal/glucose-events       System Backend only: an authoritative reading classification. Recorded
                                            synchronously (202); an owed regeneration attempt runs in the background,
                                            so the caller's critical-event handling is never delayed by GMP.
    POST /gmp/internal/regenerations/run    System Backend / scheduler only: retry an owed attempt (after a
                                            technical failure or an expired claim). Never starts a second clinical
                                            attempt.

Patient meal replacement (app/gmp/meal_plans/replacements.py; GMP decides suitability, the patient chooses)
    GET  /gmp/meal-plans/{plan_id}/replacements/meals?day_index=&slot_id=   the approved catalogue meals to choose from
    POST /gmp/meal-plans/{plan_id}/replacements/assess    {day_index, slot_id, template_id}: the chosen meal assessed
                                            with the CURRENT patient data (portion, full nutrition, every check, the
                                            whole new plan validated); suitable -> assessment_id valid 5 minutes;
                                            unsuitable -> reasons + checked alternatives. Nothing changes the plan.
    POST /gmp/meal-plans/{plan_id}/replacements/options   {day_index, slot_id, exclude[]}: suggested meals, each checked
    POST /gmp/meal-plans/{plan_id}/replacements           {request_id, assessment_id}: confirm - everything is
                                            recomputed and re-validated; 201 new active plan | 200 refused | 409
    Bodies accept ids only (extra fields refused): no amount, nutrient value or suitability can be sent by a client.

Answers: 201 generated | 200 refused (with reasons) | 409 on hold / conflicting request id | 503 retry later
(source or storage unavailable; nothing changed) | 503 not configured (library, Firebase or service secret missing).
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

import hashlib
import logging

from ..config import now as clock
from ..gmp.meal_plans.identity import FirebaseTokenVerifier, IdentityNotConfigured, InvalidIdentity
from ..gmp.meal_plans.library import LibraryUnavailable
from ..gmp.meal_plans.service_auth import GMP, SYSTEM, InvalidAssertion, ServiceAuthNotConfigured, verify_assertion
from ..store import Store, StoreError, get_store

router = APIRouter(prefix="/gmp", tags=["gmp-meal-plans"])
audit = logging.getLogger("gmp.audit")      # consequential actions; pseudonymous ids only, never patient data


def _pid(uid: str) -> str:
    """Pseudonymous id for logs (sha256 prefix): a log line never contains a Firebase uid or patient data."""
    return hashlib.sha256(uid.encode()).hexdigest()[:12]


def get_rate_limiter():
    from ..gmp.meal_plans.rate_limit import limiter
    return limiter()


def _limit(limiter, uid: str, bucket: str) -> None:
    from ..gmp.meal_plans.rate_limit import RateLimited
    try:
        limiter.check(uid, bucket)
    except RateLimited as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests; please wait and try again",
                            headers={"Retry-After": str(int(exc.retry_after) + 1)}) from None
_bearer = HTTPBearer(auto_error=False)
_verifier = FirebaseTokenVerifier()
_client = None


def get_gmp_store(store: Store = Depends(get_store)) -> Store:
    """The shared store with GMP's Firestore operation timeout (plan_store.for_gmp). Overriding get_store (tests)
    still applies."""
    from ..gmp.meal_plans.plan_store import for_gmp
    try:
        return for_gmp(store)
    except ValueError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"GMP storage misconfigured: {exc}") from None


def get_token_verifier():
    return _verifier


def get_replay_guard(store: Store = Depends(get_gmp_store)):
    """Durable single-use check of service assertions (atomic create in the store; survives restarts)."""
    from ..gmp.meal_plans.plan_store import StoreReplayGuard
    return StoreReplayGuard(store)


def get_data_source():
    global _client
    from ..gmp.meal_plans.data_source import SystemBackendClient
    if _client is None:
        _client = SystemBackendClient()
    return _client


def get_doctor_authority():
    return get_data_source()


def get_engine_config():
    from ..gmp.meal_plans.orchestrator import production_engine_config
    try:
        return production_engine_config()
    except LibraryUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None


def get_clock():
    return clock


def _svc():
    try:
        from ..gmp.meal_plans import orchestrator, plan_store
        from ..gmp.meal_plans.library import ml
        ml()
        return orchestrator, plan_store
    except LibraryUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None


def firebase_identity(creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
                      verifier=Depends(get_token_verifier)):
    if creds is None or not creds.credentials:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing Firebase ID token",
                            headers={"WWW-Authenticate": "Bearer"})
    try:
        return verifier.verify(creds.credentials)
    except IdentityNotConfigured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Firebase verification is not configured") from None
    except InvalidIdentity:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired Firebase ID token",
                            headers={"WWW-Authenticate": "Bearer"}) from None


class MealPlanRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    duration_days: Literal[7, 14, 30, 90]
    start_date: date
    time_zone: str = Field(min_length=1, max_length=64)


class HoldClearanceIn(BaseModel):
    # stripped like the stored hold contract, so a blank reference is refused here (422), never at save time
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    patient_uid: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
    decision_reference: str = Field(min_length=3, max_length=200)


def _dump(model):
    import json
    return json.loads(model.model_dump_json()) if model is not None else None


def _meal_names(engine, plan) -> list[dict]:
    """Display names of the templates a plan uses, read from the engine's pinned template registry (same template id
    AND version as stored in the plan; nothing is derived from ingredients). Response-only: the stored plan, its
    content hash and every nutrient value are unchanged. An Arabic name is exposed only when the template carries a
    REVIEWED review record; unreviewed / synthetic-test translations are withheld (the client falls back to English).
    Production has no approved registry today, so the list is empty there."""
    registry = getattr(engine, "registry", None)
    if registry is None or plan is None:
        return []
    used = {(s.meal.template.template_id, s.meal.template.version)
            for d in plan.days for s in d.slots if s.meal.template is not None}
    return [{"template_id": t.template_id, "version": t.version, "name_en": t.name_en,
             "name_ar": t.name_ar if t.review.status == "reviewed" else None}
            for t in registry.templates if (t.template_id, t.version) in used]


def _respond(outcome, engine=None):
    if outcome.kind == "generated":
        return JSONResponse(status_code=201 if not outcome.extra.get("replayed") else 200,
                            content={"status": "generated", "plan": _dump(outcome.plan),
                                     "meal_names": _meal_names(engine, outcome.plan)})
    if outcome.kind == "refused":
        content = {"status": "refused", "refusal": _dump(outcome.refusal)}
        if outcome.extra.get("assessment") is not None:
            content["assessment"] = _dump(outcome.extra["assessment"])
        return JSONResponse(status_code=outcome.status or 200, content=content)
    if outcome.kind == "on_hold":
        hold = outcome.extra.get("hold")
        return JSONResponse(status_code=409, content={"status": "on_hold", "refusal": _dump(outcome.refusal),
                                                      "hold": _dump(hold), "detail": outcome.detail})
    if outcome.kind == "conflict":
        return JSONResponse(status_code=409, content={"status": "conflict", "detail": outcome.detail})
    return JSONResponse(status_code=outcome.status or 503,
                        content={"status": "retry_later" if outcome.kind == "retryable_failure" else outcome.kind,
                                 "detail": outcome.detail})


@router.post("/meal-plans")
def request_meal_plan(body: MealPlanRequestIn, identity=Depends(firebase_identity), store: Store = Depends(get_gmp_store),
                      source=Depends(get_data_source), engine=Depends(get_engine_config), now=Depends(get_clock),
                      limiter=Depends(get_rate_limiter)):
    _limit(limiter, identity.uid, "generate")
    orchestrator, _ = _svc()
    outcome = orchestrator.request_plan(store, identity=identity, request_id=body.request_id,
                                        duration_days=body.duration_days, start_date=body.start_date,
                                        time_zone=body.time_zone, source=source, engine=engine, now=now())
    return _respond(outcome, engine)


def _assessment_response(outcome, extra=None):
    if outcome.kind == "assessed":
        return {"status": "assessed", "assessment": _dump(outcome.extra["assessment"]), **(extra or {})}
    return JSONResponse(status_code=outcome.status or 503,
                        content={"status": "retry_later" if outcome.kind == "retryable_failure" else outcome.kind,
                                 "detail": outcome.detail})


def _duration(value: int) -> int:
    if value not in (7, 14, 30, 90):
        raise HTTPException(422, "duration_days must be 7, 14, 30 or 90")
    return value


@router.get("/meal-plans/assessment")
def meal_plan_assessment(duration_days: int, start_date: date,
                         time_zone: str = Query(min_length=1, max_length=64),
                         identity=Depends(firebase_identity), source=Depends(get_data_source),
                         engine=Depends(get_engine_config), now=Depends(get_clock)):
    """The ML assessment of the caller's current patient data (the caller's own data only; nothing is stored)."""
    orchestrator, _ = _svc()
    outcome = orchestrator.assess_for_patient(identity=identity, duration_days=_duration(duration_days),
                                              start_date=start_date,
                                              time_zone=time_zone, source=source, engine=engine, now=now())
    return _assessment_response(outcome)


@router.get("/clinician/patients/{patient_uid}/assessment-preview")
def clinician_assessment_preview(patient_uid: str, duration_days: int, start_date: date,
                                 time_zone: str = Query(min_length=1, max_length=64),
                                 identity=Depends(firebase_identity), store: Store = Depends(get_gmp_store),
                                 authority=Depends(get_doctor_authority), engine=Depends(get_engine_config),
                                 now=Depends(get_clock)):
    """READ-ONLY: a linked doctor sees the ML assessment of the patient's latest stored data snapshot. Nothing can be
    approved or edited here (GMP has no target-entry or approval contract)."""
    orchestrator, _ = _svc()
    from ..gmp.meal_plans.data_source import SourceRejected, SourceUnavailable
    try:
        authority.linked_doctor(identity, patient_uid)
    except SourceRejected:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the patient's linked doctor can view this") from None
    except (SourceUnavailable, ServiceAuthNotConfigured):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Doctor authorization unavailable") from None
    outcome = orchestrator.assess_snapshot_for_clinician(store, patient_id=patient_uid,
                                                         duration_days=_duration(duration_days),
                                                         start_date=start_date, time_zone=time_zone, engine=engine,
                                                         now=now())
    return _assessment_response(outcome, {"read_only": True, "approval_available": False,
                                          "source": {"kind": "latest_patient_data_snapshot",
                                                     **outcome.extra.get("snapshot", {})}})


def _state(plan_store, store, uid):
    try:
        return plan_store.load_state(store, uid)
    except StoreError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Meal plans cannot be read right now") from None


@router.get("/meal-plans/active")
def active_meal_plan(identity=Depends(firebase_identity), store: Store = Depends(get_gmp_store),
                     engine=Depends(get_engine_config)):
    _, plan_store = _svc()
    st = _state(plan_store, store, identity.uid)
    if st is None or st.active_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No active meal plan")
    try:
        plan = plan_store.visible_plan(store, st, st.active_plan_id)
    except (plan_store.PlanUnreadable, StoreError):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The active plan cannot be read right now") from None
    return {"status": "active", "version": _dump(st.active_version), "plan": _dump(plan),
            "hold": _dump(st.active_hold), "meal_names": _meal_names(engine, plan)}


@router.get("/meal-plans/history")
def meal_plan_history(identity=Depends(firebase_identity), store: Store = Depends(get_gmp_store)):
    _, plan_store = _svc()
    st = _state(plan_store, store, identity.uid)
    versions = [] if st is None else [_dump(v) for v in reversed(st.versions)]
    return {"active_plan_id": None if st is None else st.active_plan_id, "versions": versions}


@router.get("/meal-plans/status")
def meal_plan_status(identity=Depends(firebase_identity), store: Store = Depends(get_gmp_store)):
    _, plan_store = _svc()
    st = _state(plan_store, store, identity.uid)
    if st is None:
        return {"active_plan_id": None, "hold": None, "open_episode": None}
    ep = st.open_episode
    return {"active_plan_id": st.active_plan_id, "hold": _dump(st.active_hold),
            "open_episode": None if ep is None else {"status": ep.status, "regeneration": ep.regeneration,
                                                     "opened_at": ep.opened_at.isoformat()},
            "doctor_evaluation_required": st.active_hold is not None}


@router.get("/meal-plans/{plan_id}")
def one_meal_plan(plan_id: str, identity=Depends(firebase_identity), store: Store = Depends(get_gmp_store),
                  engine=Depends(get_engine_config)):
    _, plan_store = _svc()
    st = _state(plan_store, store, identity.uid)
    plan = None
    if st is not None:
        try:
            plan = plan_store.visible_plan(store, st, plan_id)
        except (plan_store.PlanUnreadable, StoreError):
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The plan cannot be read right now") from None
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such meal plan")
    version = next(v for v in st.versions if v.plan_id == plan_id)
    return {"status": version.status, "version": _dump(version), "plan": _dump(plan),
            "meal_names": _meal_names(engine, plan)}


# ------------------------------------------------------------------------------------------ patient meal replacement
class ReplacementAssessIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day_index: int = Field(ge=1, le=90)
    slot_id: str = Field(pattern=r"^(breakfast|lunch|dinner|snack_[1-4])$")
    template_id: str = Field(pattern=r"^MT-[A-Z0-9-]{3,40}$")


class ReplacementOptionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day_index: int = Field(ge=1, le=90)
    slot_id: str = Field(pattern=r"^(breakfast|lunch|dinner|snack_[1-4])$")
    exclude: list[str] = Field(default_factory=list, max_length=60)


class ReplacementConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    assessment_id: str = Field(pattern=r"^ra-[0-9a-f]{32}$")


def _replacements():
    _svc()
    from ..gmp.meal_plans import replacements
    return replacements


def _template_names(engine, ids) -> list[dict]:
    registry = getattr(engine, "registry", None)
    if registry is None:
        return []
    return [{"template_id": t.template_id, "version": t.version, "name_en": t.name_en,
             "name_ar": t.name_ar if t.review.status == "reviewed" else None}
            for t in registry.templates if t.template_id in ids]


def _entry(e):
    return None if e is None else {"assessment": _dump(e["assessment"]), "assessment_id": e["assessment_id"],
                                   "expires_at": e["expires_at"].isoformat() if e["expires_at"] else None}


def _replacement_error(outcome):
    content = {"status": "retry_later" if outcome.kind == "retryable_failure" else outcome.kind,
               "detail": outcome.detail}
    if outcome.refusal is not None:
        content["refusal"] = _dump(outcome.refusal)
    return JSONResponse(status_code=outcome.status or 503, content=content)


def _assessed_response(outcome, engine):
    chosen, alts = outcome.extra.get("chosen"), outcome.extra.get("alternatives", [])
    ids = {e["assessment"].template.template_id for e in ([chosen] if chosen else []) + alts
           if e["assessment"].template is not None}
    for e in ([chosen] if chosen else []) + alts:
        if e["assessment"].current_meal and e["assessment"].current_meal.template:
            ids.add(e["assessment"].current_meal.template.template_id)
    return {"status": "assessed", "chosen": _entry(chosen), "alternatives": [_entry(e) for e in alts],
            "meal_names": _template_names(engine, ids)}


@router.get("/meal-plans/{plan_id}/replacements/meals")
def replacement_meals(plan_id: str, day_index: int = Query(ge=1, le=90),
                      slot_id: str = Query(pattern=r"^(breakfast|lunch|dinner|snack_[1-4])$"),
                      identity=Depends(firebase_identity), store: Store = Depends(get_gmp_store),
                      engine=Depends(get_engine_config), now=Depends(get_clock)):
    out = _replacements().list_meals(store, identity=identity, plan_id=plan_id, day_index=day_index,
                                     slot_id=slot_id, engine=engine, now=now())
    if out.kind != "listed":
        return _replacement_error(out)
    return {"status": "listed", **out.extra}


@router.post("/meal-plans/{plan_id}/replacements/assess")
def assess_replacement(plan_id: str, body: ReplacementAssessIn, identity=Depends(firebase_identity),
                       store: Store = Depends(get_gmp_store), source=Depends(get_data_source),
                       engine=Depends(get_engine_config), now=Depends(get_clock), limiter=Depends(get_rate_limiter)):
    _limit(limiter, identity.uid, "assess")
    out = _replacements().assess(store, identity=identity, plan_id=plan_id, day_index=body.day_index,
                                 slot_id=body.slot_id, template_id=body.template_id, source=source, engine=engine,
                                 now=now())
    return _assessed_response(out, engine) if out.kind == "assessed" else _replacement_error(out)


@router.post("/meal-plans/{plan_id}/replacements/options")
def replacement_options(plan_id: str, body: ReplacementOptionsIn, identity=Depends(firebase_identity),
                        store: Store = Depends(get_gmp_store), source=Depends(get_data_source),
                        engine=Depends(get_engine_config), now=Depends(get_clock), limiter=Depends(get_rate_limiter)):
    _limit(limiter, identity.uid, "assess")
    out = _replacements().options(store, identity=identity, plan_id=plan_id, day_index=body.day_index,
                                  slot_id=body.slot_id, exclude=body.exclude, source=source, engine=engine, now=now())
    return _assessed_response(out, engine) if out.kind == "assessed" else _replacement_error(out)


@router.post("/meal-plans/{plan_id}/replacements")
def confirm_replacement(plan_id: str, body: ReplacementConfirmIn, identity=Depends(firebase_identity),
                        store: Store = Depends(get_gmp_store), source=Depends(get_data_source),
                        engine=Depends(get_engine_config), now=Depends(get_clock), limiter=Depends(get_rate_limiter)):
    _limit(limiter, identity.uid, "confirm")
    out = _replacements().confirm(store, identity=identity, plan_id=plan_id, request_id=body.request_id,
                                  assessment_id=body.assessment_id, source=source, engine=engine, now=now())
    if out.kind == "generated":
        plan = out.plan
        if not out.extra.get("replayed"):
            audit.info("meal_replaced patient=%s previous_plan=%s new_plan=%s", _pid(identity.uid), plan_id,
                       plan.plan_id)
        record = next((s.meal.replacement for d in plan.days for s in d.slots
                       if s.meal.replacement is not None and s.meal.replacement.previous_plan_id == plan_id), None)
        return JSONResponse(status_code=200 if out.extra.get("replayed") else 201, content={
            "status": "replaced", "plan": _dump(plan), "replacement": _dump(record),
            "version": _dump(out.extra.get("version")), "meal_names": _meal_names(engine, plan)})
    if out.kind == "refused":
        content = {"status": "refused", "refusal": _dump(out.refusal)}
        if out.extra.get("fresh"):
            content["assessment"] = _entry(out.extra["fresh"])
        return JSONResponse(status_code=200, content=content)
    return _replacement_error(out)


@router.post("/meal-plans/holds/clear")
def clear_generation_hold(body: HoldClearanceIn, identity=Depends(firebase_identity),
                          store: Store = Depends(get_gmp_store), authority=Depends(get_doctor_authority),
                          now=Depends(get_clock)):
    orchestrator, _ = _svc()
    from ..gmp.meal_plans.data_source import SourceRejected, SourceUnavailable
    try:
        doctor_uid = authority.linked_doctor(identity, body.patient_uid)
    except SourceRejected:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the patient's linked doctor can clear a hold") from None
    except (SourceUnavailable, ServiceAuthNotConfigured):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Doctor authorization unavailable") from None
    outcome = orchestrator.clear_hold(store, patient_id=body.patient_uid, doctor_uid=doctor_uid,
                                      decision_reference=body.decision_reference, now=now())
    if outcome.kind != "cleared":
        return JSONResponse(status_code=outcome.status or 409, content={"status": outcome.kind,
                                                                         "detail": outcome.detail})
    st = outcome.extra["state"]
    audit.info("hold_cleared patient=%s doctor=%s", _pid(body.patient_uid), _pid(doctor_uid))
    return {"status": "cleared", "holds": [_dump(h) for h in st.holds]}


# --------------------------------------------------------------------------------- doctor read-only views (gaps)
def _linked_doctor(authority, identity, patient_uid: str):
    from ..gmp.meal_plans.data_source import SourceRejected, SourceUnavailable
    try:
        return authority.linked_doctor(identity, patient_uid)
    except SourceRejected:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the patient's linked doctor can view this") from None
    except (SourceUnavailable, ServiceAuthNotConfigured):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Doctor authorization unavailable") from None


@router.get("/clinician/patients/{patient_uid}/hold")
def clinician_hold(patient_uid: str, identity=Depends(firebase_identity), store: Store = Depends(get_gmp_store),
                   authority=Depends(get_doctor_authority)):
    """READ-ONLY for the linked doctor: the active generation hold (if any), the open critical episode and the hold
    history, so the doctor can evaluate before clearing (POST /gmp/meal-plans/holds/clear). Nothing is changed."""
    _, plan_store = _svc()
    doctor_uid = _linked_doctor(authority, identity, patient_uid)
    st = _state(plan_store, store, patient_uid)
    audit.info("clinician_hold_viewed patient=%s doctor=%s", _pid(patient_uid), _pid(doctor_uid))
    if st is None:
        return {"active_hold": None, "open_episode": None, "holds": [], "doctor_evaluation_required": False}
    ep = st.open_episode
    return {"active_hold": _dump(st.active_hold), "open_episode": _dump(ep),
            "holds": [_dump(h) for h in st.holds], "doctor_evaluation_required": st.active_hold is not None}


@router.get("/clinician/patients/{patient_uid}/plans/history")
def clinician_plan_history(patient_uid: str, limit: int = Query(20, ge=1, le=50), identity=Depends(firebase_identity),
                           store: Store = Depends(get_gmp_store), authority=Depends(get_doctor_authority)):
    """READ-ONLY for the linked doctor: the patient's plan versions (newest first, at most ``limit``) and, for each
    version created by a patient meal replacement, what was replaced (day, slot, previous / new meal, when)."""
    _, plan_store = _svc()
    doctor_uid = _linked_doctor(authority, identity, patient_uid)
    st = _state(plan_store, store, patient_uid)
    audit.info("clinician_history_viewed patient=%s doctor=%s", _pid(patient_uid), _pid(doctor_uid))
    if st is None:
        return {"active_plan_id": None, "versions": []}
    by_number = {v.version_number: v for v in st.versions}
    out = []
    for v in list(reversed(st.versions))[:limit]:
        entry = {"version": _dump(v), "replacement": None}
        prev = by_number.get(v.version_number - 1)
        if v.trigger == "patient_meal_replacement" and prev is not None:
            try:
                plan = plan_store.load_plan(store, v.plan_id, patient_uid)
            except (plan_store.PlanUnreadable, StoreError):
                entry["replacement"] = {"unreadable": True}
            else:
                for d in plan.days:
                    for s in d.slots:
                        rec = s.meal.replacement        # the ONE meal replaced in this version (validator V23)
                        if rec is not None and rec.previous_plan_id == prev.plan_id:
                            entry["replacement"] = {"day_index": d.day_index, "slot_id": s.slot_id,
                                                    "new_template": _dump(s.meal.template),
                                                    "previous_meal": _dump(rec.previous_meal),
                                                    "requested_kind": rec.requested_kind,
                                                    "category_basis": rec.category_basis,
                                                    "replaced_at": rec.replaced_at.isoformat()}
        out.append(entry)
    return {"active_plan_id": st.active_plan_id, "versions": out}


@router.get("/health")
def gmp_health(engine=Depends(get_engine_config)):
    """Liveness + configuration status (no secrets, no patient data). production_inputs_ready is False until a
    released catalogue, template registry and policy are pinned - production then refuses every plan.
    target_protocol: a released protocol calculates targets from patient data (else targets must be entered)."""
    return {"status": "ok", "data_use": engine.data_use,
            "production_inputs_ready": all(getattr(engine, n) is not None for n in ("catalogue", "registry", "policy")),
            "inputs": {n: getattr(engine, n, None) is not None for n in ("catalogue", "registry", "policy",
                                                                         "category_rules", "target_protocol")}}


class GlucoseEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: dict
    bundle: dict | None = None


def _service_check(assertion, *, purpose, subject, replay):
    try:
        verify_assertion(assertion or "", issuer=SYSTEM, audience=GMP, purpose=purpose, subject=subject,
                         replay=replay)
    except ServiceAuthNotConfigured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Service authentication is not configured") from None
    except InvalidAssertion:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid service assertion") from None
    except StoreError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Replay protection unavailable") from None


def _run_in_background(store, patient_id, engine, now_fn):
    orchestrator, _ = _svc()
    try:
        orchestrator.run_pending_regeneration(store, patient_id=patient_id, engine=engine, now=now_fn())
    except Exception:                    # never let a background failure escape; the claim lease bounds the damage
        import logging
        logging.getLogger(__name__).exception("GMP: background regeneration crashed; retry via the run endpoint")


@router.post("/internal/glucose-events", status_code=status.HTTP_202_ACCEPTED)
def glucose_event(body: GlucoseEventIn, background: BackgroundTasks,
                  assertion: str | None = Header(None, alias="X-DMS-Service-Assertion"),
                  store: Store = Depends(get_gmp_store), engine=Depends(get_engine_config),
                  replay=Depends(get_replay_guard), now=Depends(get_clock)):
    orchestrator, _ = _svc()
    from ..gmp.meal_plans.library import ml
    from ..gmp.meal_plans.state import GlucoseEvent
    try:
        event = GlucoseEvent.model_validate(body.event)
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid glucose event") from None
    _service_check(assertion, purpose="gmp.glucose_event", subject=event.patient_id, replay=replay)
    bundle = None
    if body.bundle is not None:
        try:
            bundle = ml().contracts.PatientDataBundle.model_validate(body.bundle)
        except ValueError:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid patient-data bundle") from None
    outcome = orchestrator.record_glucose_event(store, event=event, bundle=bundle, now=now())
    if outcome.kind != "recorded":
        return JSONResponse(status_code=outcome.status or 503, content={"status": outcome.kind,
                                                                         "detail": outcome.detail})
    runnable = outcome.extra["runnable"]
    if runnable:
        background.add_task(_run_in_background, store, event.patient_id, engine, now)
    return {"status": "accepted", "action": outcome.extra["action"],
            "regeneration": "scheduled" if runnable else None}


class RegenerationRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_uid: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")


class AssessmentPurgeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(500, ge=1, le=2000)


@router.post("/internal/assessments/purge")
def purge_assessments(body: AssessmentPurgeIn, assertion: str | None = Header(None, alias="X-DMS-Service-Assertion"),
                      store: Store = Depends(get_gmp_store), replay=Depends(get_replay_guard), now=Depends(get_clock)):
    """Scheduler only (service assertion, purpose gmp.assessment_purge, subject "gmp-maintenance"): delete expired
    replacement assessments (retention). Run e.g. every 15 minutes; bounded per call."""
    _, plan_store = _svc()
    _service_check(assertion, purpose="gmp.assessment_purge", subject="gmp-maintenance", replay=replay)
    try:
        n = plan_store.purge_expired_assessments(store, now(), limit=body.limit)
    except StoreError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Storage unavailable") from None
    audit.info("assessments_purged count=%d", n)
    return {"status": "purged", "deleted": n}


@router.post("/internal/regenerations/run")
def run_regeneration(body: RegenerationRunIn, assertion: str | None = Header(None, alias="X-DMS-Service-Assertion"),
                     store: Store = Depends(get_gmp_store), engine=Depends(get_engine_config),
                     replay=Depends(get_replay_guard), now=Depends(get_clock)):
    orchestrator, _ = _svc()
    _service_check(assertion, purpose="gmp.regeneration_retry", subject=body.patient_uid, replay=replay)
    outcome = orchestrator.run_pending_regeneration(store, patient_id=body.patient_uid, engine=engine, now=now())
    code = 200 if outcome.kind in ("generated", "refused", "recorded") else (outcome.status or 503)
    return JSONResponse(status_code=code, content={"status": outcome.kind, "action": outcome.extra.get("action"),
                                                   "plan_id": getattr(outcome.plan, "plan_id", None),
                                                   "detail": outcome.detail})
