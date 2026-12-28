"""Patient meal replacement in the GMP Backend (the ML side is dms_ml.meal_plan.replacement - never re-implemented).

    list_meals(...)         the approved catalogue meals the patient may choose from for a slot (names only)
    assess(...)             assess ONE chosen meal against the CURRENT patient data; a suitable result is stored as an
                            assessment (5 minutes); an unsuitable one comes with checked alternatives
    options(...)            meals GMP suggests for the slot - every one has passed every check (each stored)
    confirm(...)            the patient confirms an assessment: EVERYTHING is recomputed with freshly loaded data, the
                            binding must be identical, the whole new plan is validated again here, and ONE state
                            revision activates it (the previous plan becomes superseded)

Assessment validity (approved: at most 5 minutes)
* bound to: the authenticated patient, the active plan id and content, day, slot, meal, calculated portion and every
  input version (patient data without delivery time / glucose monitoring, targets, catalogue, templates, policy,
  category rules) - the ML binding hash - plus, checked here, "this plan is still the active plan and no Critical
  Glucose Hold is active" (an open critical episode WITHOUT a hold does not block: scope decision 2026-12-28).
* any change of these makes the stored binding differ from the recomputed one, so the assessment can no longer be
  confirmed (revoked immediately; nothing has to be deleted). A plan revision or hold is checked inside
  the atomic commit, so a concurrent change can never produce a partial or inconsistent save.
* the 5-minute lifetime never shortens confirmation: confirmation ALWAYS reloads, recomputes and re-validates.
"""
from __future__ import annotations

import json
import logging
import secrets
from datetime import timedelta
from zoneinfo import ZoneInfo

from ...store import StoreError
from . import lifecycle, plan_store
from .data_source import SourceInvalid, SourceRejected, SourceUnavailable
from .library import ml
from .orchestrator import Outcome, _commit, _fingerprint, _record_outcome, _refusal

logger = logging.getLogger(__name__)
ASSESSMENT_LIFETIME = timedelta(minutes=5)          # approved maximum lifetime of an assessment
MAX_ALTERNATIVES = 3


def _err(kind, detail, status):
    return Outcome(kind, detail=detail, status=status)


def _state_problem(state, plan_id):
    """Why a replacement of ``plan_id`` is not possible in this state (None = possible)."""
    if state is None or state.active_plan_id is None:
        return "plan_not_active", "there is no active meal plan"
    if state.active_plan_id != plan_id:
        return "plan_not_active", "this plan is no longer the active plan"
    # Scope decision D1 = (b) / D2 = (a), 2026-12-28: ONLY an active Critical Glucose Hold blocks replacement. An open
    # critical episode without a hold does not: its one regeneration attempt stays owed and, when it runs, it
    # supersedes whatever plan is then active (the replaced plan stays in history).
    if state.active_hold is not None:
        return "generation_on_hold", "plan changes are paused until a doctor evaluates and clears the hold"
    return None


def _context(store, *, identity, plan_id, day_index, source, engine, now, request_id):
    """-> (ReplacementInputs, state) or Outcome."""
    lib = ml()
    uid = identity.uid
    try:
        state = plan_store.load_state(store, uid)
    except StoreError:
        return _err("retryable_failure", "storage unavailable", 503)
    problem = _state_problem(state, plan_id)
    if problem:
        code, detail = problem
        return Outcome("on_hold" if code == "generation_on_hold" else "conflict", detail=detail, status=409,
                       refusal=_refusal(lib, request_id=request_id, patient_id=uid, now=now, stage="lifecycle",
                                        code=code, detail=detail))
    for name in ("catalogue", "registry", "policy"):
        if getattr(engine, name) is None:
            return Outcome("refused", status=200, refusal=_refusal(
                lib, request_id=request_id, patient_id=uid, now=now, stage="catalogue" if name == "catalogue" else
                "templates" if name == "registry" else "policy",
                code={"catalogue": "catalogue_not_approved", "registry": "templates_not_approved",
                      "policy": "policy_not_approved"}[name],
                detail=f"no approved {name} is configured for {engine.data_use} use"))
    try:
        plan = plan_store.load_plan(store, plan_id, uid)
    except (StoreError, plan_store.PlanUnreadable):
        return _err("retryable_failure", "the plan cannot be read right now", 503)
    if not (1 <= day_index <= plan.duration_days):
        return _err("invalid_request", "this day is not part of the plan", 422)
    today = now.astimezone(ZoneInfo(plan.time_zone)).date()
    if plan.days[day_index - 1].date < today:
        return _err("invalid_request", "meals of past days cannot be replaced", 422)
    try:
        bundle = source.fetch_bundle(identity)
    except SourceUnavailable as exc:
        return _err("retryable_failure", str(exc), 503)
    except SourceRejected as exc:
        return _err("source_rejected", str(exc), 403 if exc.status in (401, 403) else 404)
    except SourceInvalid as exc:
        return _err("retryable_failure", f"patient data invalid: {exc}", 502)
    if bundle.patient_id != uid:
        return _err("retryable_failure", "patient data belong to another patient", 502)
    from .orchestrator import with_targets
    bundle = with_targets(lib, bundle, engine, plan.start_date, plan.duration_days)
    try:
        _, request = lib.assessment.assess_plan_request(
            bundle, request_id=request_id, duration_days=plan.duration_days, start_date=plan.start_date,
            time_zone=plan.time_zone, data_use=engine.data_use, policy=engine.policy, now=now,
            trigger="patient_meal_replacement", slot_mapping=getattr(engine, "slot_mapping", None))
    except ValueError:
        return Outcome("refused", status=200, refusal=_refusal(
            lib, request_id=request_id, patient_id=uid, now=now, stage="request", code="plan_needs_new_generation",
            detail="the current targets no longer describe this plan; a new plan must be generated"))
    snapshot = lib.contracts.make_snapshot(bundle, request_id=request_id, created_at=now)
    inp = lib.replacement.ReplacementInputs(plan=plan, request=request, snapshot=snapshot, catalogue=engine.catalogue,
                                            registry=engine.registry, policy=engine.policy, now=now,
                                            category_rules=getattr(engine, "category_rules", None),
                                            new_plan_id=f"mp-{request_id}-{secrets.token_hex(5)}")
    return inp, state


def _store_assessment(store, uid, outcome, now):
    """Store a SUITABLE assessment; -> {"assessment", "assessment_id", "expires_at"} (id None when unsuitable)."""
    a = outcome.assessment
    entry = {"assessment": a, "assessment_id": None, "expires_at": None}
    if a.status != "suitable":
        return entry
    aid = f"ra-{secrets.token_hex(16)}"
    expires = now + ASSESSMENT_LIFETIME
    plan_store.put_assessment(store, {
        "assessment_id": aid, "patient_id": uid, "plan_id": a.plan_id, "day_index": a.day_index,
        "slot_id": a.slot_id, "template_id": a.template.template_id, "requested_kind": a.requested_kind,
        "binding_sha256": a.binding_sha256, "created_at": now.isoformat(), "expires_at": expires.isoformat()})
    entry.update(assessment_id=aid, expires_at=expires)
    return entry


def list_meals(store, *, identity, plan_id, day_index, slot_id, engine, now):
    """The approved catalogue meals for the slot's choice list (same category first). Nothing is assessed here."""
    lib = ml()
    try:
        state = plan_store.load_state(store, identity.uid)
    except StoreError:
        return _err("retryable_failure", "storage unavailable", 503)
    if state is None or state.active_plan_id != plan_id:
        return _err("conflict", "this plan is not the active plan", 409)
    if engine.registry is None:
        return Outcome("listed", extra={"meals": []})
    try:
        plan = plan_store.load_plan(store, plan_id, identity.uid)
    except (StoreError, plan_store.PlanUnreadable):
        return _err("retryable_failure", "the plan cannot be read right now", 503)
    if not (1 <= day_index <= plan.duration_days):
        return _err("invalid_request", "this day is not part of the plan", 422)
    slot = next((s for s in plan.days[day_index - 1].slots if s.slot_id == slot_id), None)
    if slot is None:
        return _err("invalid_request", "the plan has no such slot", 422)
    meals = []
    for t in engine.registry.usable_templates():
        same = lib.templates.fits_slot(t, slot)
        meals.append({"template_id": t.template_id, "version": t.version, "name_en": t.name_en,
                      "name_ar": t.name_ar if t.review.status == "reviewed" else None,
                      "categories": list(lib.category_rules.template_categories(t)), "same_category": same,
                      "current": slot.meal.template is not None and slot.meal.template.template_id == t.template_id})
    meals.sort(key=lambda m: (not m["same_category"], m["template_id"]))
    return Outcome("listed", extra={"meals": meals, "slot": {"slot_id": slot.slot_id, "meal_type": slot.meal_type,
                                                             "category": slot.category}})


def assess(store, *, identity, plan_id, day_index, slot_id, template_id, source, engine, now):
    lib = ml()
    rid = f"assess-{secrets.token_hex(12)}"
    ctx = _context(store, identity=identity, plan_id=plan_id, day_index=day_index, source=source, engine=engine,
                   now=now, request_id=rid)
    if isinstance(ctx, Outcome):
        return ctx
    inp, _ = ctx
    out = lib.replacement.assess_replacement(inp, day_index=day_index, slot_id=slot_id, template_id=template_id)
    try:
        chosen = _store_assessment(store, identity.uid, out, now)
        alternatives = []
        if out.assessment.status != "suitable":
            for alt in lib.replacement.replacement_alternatives(inp, day_index=day_index, slot_id=slot_id,
                                                                exclude=(template_id,), limit=MAX_ALTERNATIVES):
                alternatives.append(_store_assessment(store, identity.uid, alt, now))
    except StoreError:
        return _err("retryable_failure", "storage unavailable", 503)
    return Outcome("assessed", extra={"chosen": chosen, "alternatives": alternatives})


def options(store, *, identity, plan_id, day_index, slot_id, exclude, source, engine, now):
    lib = ml()
    rid = f"assess-{secrets.token_hex(12)}"
    ctx = _context(store, identity=identity, plan_id=plan_id, day_index=day_index, source=source, engine=engine,
                   now=now, request_id=rid)
    if isinstance(ctx, Outcome):
        return ctx
    inp, _ = ctx
    try:
        alts = [_store_assessment(store, identity.uid, o, now) for o in lib.replacement.replacement_alternatives(
            inp, day_index=day_index, slot_id=slot_id, exclude=tuple(exclude), limit=MAX_ALTERNATIVES)]
    except StoreError:
        return _err("retryable_failure", "storage unavailable", 503)
    return Outcome("assessed", extra={"chosen": None, "alternatives": alts})


def confirm(store, *, identity, plan_id, request_id, assessment_id, source, engine, now):
    lib = ml()
    C = lib.contracts
    uid = identity.uid
    fp = _fingerprint({"kind": "meal_replacement", "plan_id": plan_id, "assessment_id": assessment_id})
    # idempotency ----------------------------------------------------------------------------------------------------
    try:
        rec = plan_store.get_request_record(store, uid, request_id)
        state = plan_store.load_state(store, uid)
    except StoreError:
        return _err("retryable_failure", "storage unavailable", 503)
    if rec is not None:
        if rec.get("fingerprint") != fp:
            return _err("conflict", "this request id was used with different content", 409)
        if rec["outcome"] == "generated":
            plan = plan_store.visible_plan(store, state, rec["plan_id"]) if state else None
            return Outcome("generated", plan=plan, extra={"replayed": True})
        return Outcome("refused", refusal=C.GenerationRefusal.model_validate(rec["refusal"]),
                       extra={"replayed": True})
    if state is not None and state.version_for_request(request_id) is not None:
        committed = state.version_for_request(request_id)
        _record_outcome(store, uid, request_id, {"fingerprint": fp, "outcome": "generated",
                                                 "plan_id": committed.plan_id})
        return Outcome("generated", plan=plan_store.visible_plan(store, state, committed.plan_id),
                       extra={"replayed": True})

    def refuse(code, detail, stage="lifecycle", fresh=None, record=True):
        refusal = _refusal(lib, request_id=request_id, patient_id=uid, now=now, stage=stage, code=code,
                           detail=detail)
        if record:
            _record_outcome(store, uid, request_id, {"fingerprint": fp, "outcome": "refused",
                                                     "refusal": json.loads(refusal.model_dump_json())})
        return Outcome("refused", refusal=refusal, status=200, extra={"fresh": fresh} if fresh else {})
    # the stored assessment -----------------------------------------------------------------------------------------
    try:
        stored = plan_store.get_assessment(store, assessment_id)
    except StoreError:
        return _err("retryable_failure", "storage unavailable", 503)
    if stored is None or stored["patient_id"] != uid or stored["plan_id"] != plan_id:
        return refuse("assessment_invalid", "this assessment does not exist for this patient and plan",
                      record=False)
    from datetime import datetime
    if now >= datetime.fromisoformat(stored["expires_at"]):
        return refuse("assessment_expired", "the assessment is older than 5 minutes; please check the meal again",
                      record=False)
    # reload and recompute EVERYTHING ---------------------------------------------------------------------------------
    ctx = _context(store, identity=identity, plan_id=plan_id, day_index=stored["day_index"], source=source,
                   engine=engine, now=now, request_id=request_id)
    if isinstance(ctx, Outcome):
        if ctx.kind in ("conflict", "on_hold"):
            return refuse("assessment_invalid", f"the assessment is no longer valid: {ctx.detail}", record=False)
        return ctx
    inp, _ = ctx
    out = lib.replacement.assess_replacement(inp, day_index=stored["day_index"], slot_id=stored["slot_id"],
                                             template_id=stored["template_id"],
                                             requested_kind=stored["requested_kind"], assessment_id=assessment_id)
    if out.assessment.binding_sha256 != stored["binding_sha256"]:
        try:
            fresh = _store_assessment(store, uid, out, now)
        except StoreError:
            fresh = {"assessment": out.assessment, "assessment_id": None, "expires_at": None}
        return refuse("assessment_invalid", "information used by the assessment changed; the meal was checked again",
                      fresh=fresh, record=False)
    if out.assessment.status != "suitable" or out.plan is None:
        return refuse("replacement_unsuitable", "the meal does not fit the plan with the current data",
                      stage="generation", fresh={"assessment": out.assessment, "assessment_id": None,
                                                 "expires_at": None}, record=False)
    plan = out.plan
    # independent re-validation here, before anything is stored ----------------------------------------------------
    report = lib.validator.verify_meal_plan(plan, request=inp.request, snapshot=inp.snapshot,
                                            catalogue=inp.catalogue, registry=inp.registry, policy=inp.policy,
                                            validated_at=now, category_rules=inp.category_rules,
                                            previous_plan=inp.plan)
    if not report.passed or report.plan_content_sha256 != plan.validation.plan_content_sha256:
        failed = report.failed or (C.ValidationCheck(check_id="V18_completeness", passed=False, failures=1,
                                                     detail="report mismatch"),)
        refusal = C.GenerationRefusal(request_id=request_id, patient_id=uid, refused_at=now, stage="validation",
                                      reasons=(C.RefusalReason(code="validation_failed", field="plan",
                                                               detail="backend re-validation of the new plan "
                                                                      "failed"),), failed_checks=failed)
        return Outcome("refused", refusal=refusal, status=200)
    # store, then ONE atomic revision (re-checking the state inside the commit) --------------------------------------
    try:
        plan_store.save_snapshot(store, inp.snapshot)
        plan_store.stage_plan(store, plan)

        def activate(st):
            if st.version_for_request(request_id) is not None:      # a concurrent attempt of this request won
                return st
            problem = _state_problem(st, plan_id)
            if problem:
                raise lifecycle.LifecycleError(problem[1])
            return lifecycle.activate_plan(st, lifecycle.next_version(
                st, plan=plan, trigger="patient_meal_replacement", trigger_event_id=None, now=now), now)
        final = _commit(store, uid, now, activate)
    except (StoreError, plan_store.PlanUnreadable) as exc:
        logger.warning("GMP: storage failure during meal replacement (%s)", type(exc).__name__)
        return _err("retryable_failure", "storage unavailable; the current plan is unchanged", 503)
    except lifecycle.LifecycleError as exc:
        return refuse("assessment_invalid", f"the plan changed while confirming: {exc}", record=False)
    if final is None:
        return _err("retryable_failure", "concurrent updates; try again", 503)
    winner = final.version_for_request(request_id)
    _record_outcome(store, uid, request_id, {"fingerprint": fp, "outcome": "generated", "plan_id": winner.plan_id})
    result = plan if winner.plan_id == plan.plan_id else plan_store.visible_plan(store, final, winner.plan_id)
    return Outcome("generated", plan=result, extra={"version": winner})
