"""GMP Stage 5b - the two authorized escalation updates as backend services.

record_medical_follow_up (T9) is used by the ONE doctor HTTP route (app/routers/gmp.py). record_alert_delivery (T8)
has NO route: it is called in-process with the delivery-service principal (trusted.delivery_service_principal).

Who the actor is comes only from stored records (trusted.principal_for_user / the service credential) - never from a
request. The patient's assigned doctor is the stored users/<patient>.doctor_id (the patient's own choice), checked on
EVERY request here and once more by storage (Stage 5a) at write time.

Errors raised here (the route maps them, see app/routers/gmp.py):
  NotFound            unknown patient / cycle state / escalation, or not this doctor's patient (one answer for all)
  RelationshipChanged a NotFound: the stored relationship no longer matched when storage refused the write
  NotPermitted        the signed-in account is not (any longer) a stored account of the needed role
  SigningUnavailable  Stage 5a refused because the server cannot sign / verify (signing-key configuration)
  UnclassifiedRefusal Stage 5a refused, but where the refusal came from cannot be positively identified
Everything else (TransitionNotAuthorized, the structural CycleErrors, RevisionConflict, store availability / write
outcome errors, unexpected errors) is propagated unchanged.

Classifying a Stage 5a refusal (_classify) uses ONLY the refusal's own traceback: its innermost frame is where it was
raised. Never the message, never a second key read, never __cause__ / __context__:
  CONFIG   raised inside authorization._signing_key (key missing with Firestore configured / too short)
  REFUSAL  raised inside one of the known Stage 5a refusal functions (_REFUSAL_FUNCTIONS)
  UNKNOWN  no traceback, or raised anywhere else (e.g. a stripped traceback or a wrapping exception) - fails closed:
           never treated as a configuration failure or as a genuine refusal.
"""
from __future__ import annotations

from datetime import datetime

from ..config import now as server_now
from ..store import Store
from . import authorization as _authorization
from . import storage as _storage
from .authorization import (DELIVERY_SERVICE_ROLE, TransitionNotAuthorized, authorized_alert_delivery,
                            authorized_medical_follow_up)
from .contracts.common import Recipient
from .contracts.cycle import PlanCycleState
from .contracts.trust import TrustedPrincipal, TrustError, require_principal
from .storage import load_cycle_state, save_cycle_state
from .trusted import PrincipalError, principal_for_user, resolve_care_team

DOCTOR = "doctor"


class ServiceError(Exception):
    pass


class NotFound(ServiceError):
    """Not found, or not this doctor's patient. Deliberately one answer, so a doctor learns nothing about patients
    that are not theirs."""


class RelationshipChanged(NotFound):
    """Storage refused the write and the re-read stored relationship no longer makes this doctor the patient's
    assigned doctor (or the patient / relationship cannot be resolved any more)."""


class NotPermitted(ServiceError):
    """The principal is not (any longer) allowed to perform this action."""


class SigningUnavailable(ServiceError):
    """Stage 5a refused because the server cannot sign or verify authorizations (its signing-key configuration).
    A server problem, not the caller's: nothing was written. Carries no key or configuration detail."""


class UnclassifiedRefusal(ServiceError):
    """Stage 5a refused, but the refusal's origin could not be positively identified. Never reported as a
    configuration failure or as an authorization refusal (the route answers a generic 500); nothing was written."""


# ------------------------------------------------------------------------------------------ refusal origin
CONFIG, REFUSAL, UNKNOWN = "config", "refusal", "unknown"
_KEY_CODE = _authorization._signing_key.__code__
# Every Stage 5a function other than _signing_key that raises TransitionNotAuthorized (pinned by a test).
_REFUSAL_FUNCTIONS = (_authorization._principal, _authorization.authorized_alert_delivery,
                      _authorization.verify_transition_authorization, _storage.save_cycle_state)
_REFUSAL_CODES = tuple(f.__code__ for f in _REFUSAL_FUNCTIONS)


def _classify(exc) -> str:
    """Where a Stage 5a refusal was raised, from its own traceback's innermost frame (code-object identity)."""
    tb = getattr(exc, "__traceback__", None)
    if tb is None:
        return UNKNOWN
    while tb.tb_next is not None:
        tb = tb.tb_next
    code = tb.tb_frame.f_code
    if code is _KEY_CODE:
        return CONFIG
    if any(code is c for c in _REFUSAL_CODES):
        return REFUSAL
    return UNKNOWN


def _now() -> datetime:
    return server_now()


def _open_state(store: Store, patient_id: str, escalation_id: str) -> PlanCycleState:
    state = load_cycle_state(store, patient_id)
    if state is None or not any(e.escalation_id == escalation_id for e in state.open_escalations):
        raise NotFound("no such open escalation")
    return state


def _is_assigned_doctor(store: Store, patient_id: str, principal: TrustedPrincipal) -> bool:
    """The CURRENT stored relationship. Only a genuine relationship failure answers False (patient missing, no /
    unverifiable doctor, a different doctor). Store availability errors and unexpected errors propagate unchanged:
    an infrastructure failure is never turned into 'not your patient'."""
    try:
        team = resolve_care_team(store, patient_id)
    except TrustError:                                     # CareTeamError: the patient itself cannot be verified
        return False
    return team.doctor_id is not None and team.doctor_id == principal.principal_id


def record_medical_follow_up(store: Store, user: dict, patient_id: str, escalation_id: str) -> PlanCycleState:
    """T9 by the signed-in doctor `user` (from app.security.current_user). Returns the stored new revision."""
    try:
        principal = principal_for_user(store, user, DOCTOR)
    except PrincipalError as e:
        raise NotPermitted("not a doctor account") from e
    state = _open_state(store, patient_id, escalation_id)
    try:
        care_team = resolve_care_team(store, patient_id)
    except TrustError as e:
        raise NotFound("no such open escalation") from e
    if care_team.doctor_id is None or care_team.doctor_id != principal.principal_id:
        raise NotFound("no such open escalation")
    try:
        new, authorization = authorized_medical_follow_up(state, principal=principal, escalation_id=escalation_id,
                                                          care_team=care_team, now=_now())
        return save_cycle_state(store, state, new, authorization=authorization)
    except (TransitionNotAuthorized, TrustError) as refused:
        # Stage 5a refused. First WHERE (its own traceback): a signing-key failure -> 503; an unidentifiable origin
        # -> generic 500. Then, for a genuine refusal (e.g. its write-time care-team check), the current stored
        # relationship: changed -> the same 404 as 'not your patient'; still assigned -> re-raised (403).
        if isinstance(refused, TransitionNotAuthorized):
            origin = _classify(refused)
            if origin == CONFIG:
                raise SigningUnavailable("the server cannot sign or verify authorizations") from refused
            if origin == UNKNOWN:
                raise UnclassifiedRefusal("an authorization refusal of unknown origin") from refused
        if not _is_assigned_doctor(store, patient_id, principal):
            raise RelationshipChanged("no such open escalation") from refused
        raise


def record_alert_delivery(store: Store, principal, patient_id: str, escalation_id: str, recipient: Recipient,
                          success: bool, *, detail: str | None = None,
                          external_alert_id: str | None = None) -> tuple[PlanCycleState, bool]:
    """T8 by the in-process delivery service (no HTTP route). `principal` must be the delivery-service principal from
    trusted.delivery_service_principal. Returns (stored state, sent_now); an already-final delivery writes nothing.
    Records that the service REPORTED a delivery outcome - it does not prove delivery (Stage 5c)."""
    try:
        principal = require_principal(principal)
    except TrustError as e:
        raise NotPermitted("not an issued principal") from e
    if principal.role != DELIVERY_SERVICE_ROLE:
        raise NotPermitted("only the delivery service records alert deliveries")
    state = _open_state(store, patient_id, escalation_id)
    try:
        new, sent_now, authorization = authorized_alert_delivery(
            state, principal=principal, escalation_id=escalation_id, recipient=recipient, success=success,
            now=_now(), detail=detail, external_alert_id=external_alert_id)
        if authorization is None:                          # nothing changed (the delivery is already final)
            return state, sent_now
        return save_cycle_state(store, state, new, authorization=authorization), sent_now
    except TransitionNotAuthorized as refused:
        if _classify(refused) == CONFIG:                   # only a signing-key failure is converted
            raise SigningUnavailable("the server cannot sign or verify authorizations") from refused
        raise                                              # genuine or unclassifiable: the original, unchanged
