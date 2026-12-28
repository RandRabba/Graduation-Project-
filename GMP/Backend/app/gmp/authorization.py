"""GMP Step 5a - one-time authorization of T8 (alert delivery) and T9 (doctor follow-up) cycle-state transitions.

A TransitionAuthorization is a short-lived HMAC-signed statement that a permitted principal approved ONE exact change:
from the exact stored previous state (patient, revision, fingerprint) to the exact successor payload (fingerprint),
for one action and its parameters. It is never stored and never attached to PlanCycleState. It is consumed by the
existing atomic create of revision P+1 in storage.save_cycle_state: that create can succeed only once, so a used
authorization can never authorize another transition; there is no token registry (bounded memory).

What it does NOT prove:
* T8: that any alert was actually delivered or seen, or that external_alert_id refers to a real alert (Stage 5c).
* Identity: in Stage 5a principals are issued ONLY by tests (tests/gmp_trust_helpers.py); this is not real user
  authentication (Stage 5b: principals from the API's verified session token).
* Code running inside the server process can still call these functions (no in-process security boundary, U2).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from ..config import iso
from .contracts.common import Recipient
from .contracts.cycle import CycleError, PlanCycleState, acknowledge_medical_follow_up, record_alert_delivery
from .contracts.trust import TrustError, TrustedPrincipal, require_principal

AUTHORIZATION_TTL = timedelta(minutes=5)
DELIVERY_SERVICE_ROLE = "gmp_delivery_service"
DOCTOR_ROLE = "doctor"
ACTION_T8 = "t8_delivery"
ACTION_T9 = "t9_follow_up"
_ACTIONS = {"t8": ACTION_T8, "t9": ACTION_T9}
_CLAIMS = {"v", "action", "patient_id", "previous_revision", "previous_sha256", "successor_sha256", "params",
           "principal", "issued_at", "expires_at"}
_KEY_ENV = "DMS_GMP_AUTH_KEY"
_FIRESTORE_ENV = "DMS_FIREBASE_CREDENTIALS"
_MIN_KEY_LENGTH = 32
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"                               # = app.config.iso


class TransitionNotAuthorized(CycleError):
    """A T8 / T9 successor without a valid authorization for exactly this change. `problems` lists the reasons;
    nothing is stored. Never contains the signing key."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("transition not authorized: " + "; ".join(problems))


def clock() -> datetime:
    """The SERVER clock used for issuing and expiry (tests replace it). Independent of a transition's `now`."""
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------------------------------ signing key
_key_lock = threading.Lock()
_development_key: bytes | None = None


def _signing_key() -> bytes:
    """DMS_GMP_AUTH_KEY (separate from DMS_JWT_SECRET). Without it, and only when Firestore is NOT configured
    (local development / SQLite), a random key held in memory for this process only: never written, never logged;
    a restart invalidates every outstanding authorization. With Firestore configured and no key: refuse."""
    global _development_key
    configured = os.environ.get(_KEY_ENV)
    if configured:
        if len(configured) < _MIN_KEY_LENGTH:
            raise TransitionNotAuthorized([f"key: {_KEY_ENV} must be at least {_MIN_KEY_LENGTH} characters"])
        return configured.encode("utf-8")
    if os.environ.get(_FIRESTORE_ENV):
        raise TransitionNotAuthorized([f"key: {_KEY_ENV} must be set when Firestore is configured"])
    with _key_lock:
        if _development_key is None:
            _development_key = secrets.token_bytes(32)
        return _development_key


def _forget_development_key() -> None:
    """What a process restart does to the in-memory development key (used by tests)."""
    global _development_key
    with _key_lock:
        _development_key = None


# ------------------------------------------------------------------------------------------ the authorization
@dataclass(frozen=True)
class TransitionAuthorization:
    claims_json: str
    signature: str

    def __repr__(self) -> str:                                        # the claims are not secret; the key never is here
        return f"TransitionAuthorization({self.claims_json})"


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _sign(text: str) -> str:
    digest = hmac.new(_signing_key(), text.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def state_fingerprint(state: PlanCycleState) -> str:
    """SHA-256 of exactly what storage writes for `state`: model_dump(mode='json') with top-level datetimes in the
    storage format (app.config.iso), canonical JSON. (Storage writes top-level timestamps in UTC while nested ones
    keep their offset, so a plain model_dump would differ for non-UTC states.)"""
    data = state.model_dump(mode="json")
    for name in PlanCycleState.model_fields:
        value = getattr(state, name)
        if isinstance(value, datetime):
            data[name] = iso(value)
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _issue(*, action: str, previous: PlanCycleState, successor: PlanCycleState, params: dict,
           principal: TrustedPrincipal) -> TransitionAuthorization:
    issued = clock().astimezone(timezone.utc)
    claims = {"v": 1, "action": action, "patient_id": previous.patient_id, "previous_revision": previous.revision,
              "previous_sha256": state_fingerprint(previous), "successor_sha256": state_fingerprint(successor),
              "params": params, "principal": {"id": principal.principal_id, "role": principal.role},
              "issued_at": issued.strftime(_TIME_FORMAT), "expires_at": (issued + AUTHORIZATION_TTL).strftime(_TIME_FORMAT)}
    text = _canonical(claims)
    return TransitionAuthorization(claims_json=text, signature=_sign(text))


def _principal(principal, role: str) -> TrustedPrincipal:
    try:
        principal = require_principal(principal)
    except TrustError as e:
        raise TransitionNotAuthorized([f"principal: {e}"]) from e
    if principal.role != role:
        raise TransitionNotAuthorized([f"principal: role {principal.role!r} may not perform this action ({role!r})"])
    return principal


# ------------------------------------------------------------------------------------------ authorized entry points
def authorized_alert_delivery(state: PlanCycleState, *, principal, escalation_id: str, recipient: Recipient,
                              success: bool, now: datetime, detail: str | None = None,
                              external_alert_id: str | None = None):
    """T8 for the delivery service: (new_state, sent_now, authorization). The pure record_alert_delivery is
    unchanged; a no-op (delivery already final) needs no save and gets no authorization (None)."""
    principal = _principal(principal, DELIVERY_SERVICE_ROLE)
    if type(success) is not bool:
        raise TransitionNotAuthorized(["params: success must be exactly a bool"])
    new, sent_now = record_alert_delivery(state, escalation_id=escalation_id, recipient=recipient, success=success,
                                          now=now, detail=detail, external_alert_id=external_alert_id)
    if new is state:
        return new, sent_now, None
    params = {"escalation_id": escalation_id, "recipient": Recipient(recipient).value, "success": success}
    return new, sent_now, _issue(action=ACTION_T8, previous=state, successor=new, params=params, principal=principal)


def authorized_medical_follow_up(state: PlanCycleState, *, principal, escalation_id: str, care_team, now: datetime):
    """T9 for the patient's doctor: (new_state, authorization). The actor comes from the principal, never from caller
    strings; the pure acknowledge_medical_follow_up (unchanged) still checks the trusted care team."""
    principal = _principal(principal, DOCTOR_ROLE)
    new = acknowledge_medical_follow_up(state, escalation_id=escalation_id, actor_role=principal.role,
                                        actor_id=principal.principal_id, care_team=care_team, now=now)
    return new, _issue(action=ACTION_T9, previous=state, successor=new, params={"escalation_id": escalation_id},
                       principal=principal)


# ------------------------------------------------------------------------------------------ verification (storage)
def _instant(text) -> datetime | None:
    if type(text) is not str:
        return None
    try:
        return datetime.strptime(text, _TIME_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def verify_transition_authorization(authorization, *, kind: str, details: dict, previous: PlanCycleState,
                                    successor: PlanCycleState, care_team_doctor_id: str | None) -> None:
    """Storage's check, AFTER every structural check: `authorization` must be a genuine, unexpired authorization of
    exactly this change - `previous` the STORED state, `successor` the WRITTEN (reloaded) state, `kind` / `details`
    from cycle.escalation_change_kind, `care_team_doctor_id` from the care team storage resolved (T9).
    Raises TransitionNotAuthorized; never returns partial results."""
    if authorization is None:
        raise TransitionNotAuthorized([f"authorization: a {_ACTIONS[kind]} transition needs an authorization"])
    if type(authorization) is not TransitionAuthorization or type(authorization.claims_json) is not str \
            or type(authorization.signature) is not str:
        raise TransitionNotAuthorized(["authorization: must be exactly a TransitionAuthorization"])
    if not hmac.compare_digest(_sign(authorization.claims_json), authorization.signature):
        raise TransitionNotAuthorized(["authorization: the signature does not match"])
    try:
        claims = json.loads(authorization.claims_json)
    except ValueError:
        raise TransitionNotAuthorized(["authorization: the claims are not valid JSON"]) from None
    if type(claims) is not dict or set(claims) != _CLAIMS or _canonical(claims) != authorization.claims_json:
        raise TransitionNotAuthorized(["authorization: the claims are not in the expected canonical form"])
    p: list[str] = []
    if claims["v"] != 1 or type(claims["v"]) is not int:
        p.append("authorization: unknown version")
    if claims["action"] != _ACTIONS[kind]:
        p.append(f"action: this is a {_ACTIONS[kind]} transition, the authorization is for {claims['action']!r}")
    if claims["patient_id"] != previous.patient_id:
        p.append("patient_id: the authorization is for another patient")
    if type(claims["previous_revision"]) is not int or claims["previous_revision"] != previous.revision:
        p.append("previous_revision: the authorization is for another revision")
    if claims["previous_sha256"] != state_fingerprint(previous):
        p.append("previous_sha256: the stored previous state is not the one authorized")
    if claims["successor_sha256"] != state_fingerprint(successor):
        p.append("successor_sha256: the successor is not exactly the one authorized")
    if kind == "t8":
        want = {"escalation_id": details["escalation_id"], "recipient": details["recipient"],
                "success": details["status"] == "sent"}
    else:
        want = {"escalation_id": details["escalation_id"]}
    if claims["params"] != want or (kind == "t8" and type(claims["params"].get("success")) is not bool):
        p.append("params: the authorized action parameters do not match the change")
    principal = claims["principal"]
    role = principal.get("role") if type(principal) is dict else None
    pid = principal.get("id") if type(principal) is dict else None
    if kind == "t8" and role != DELIVERY_SERVICE_ROLE:
        p.append(f"principal: a delivery update needs role {DELIVERY_SERVICE_ROLE!r}")
    if kind == "t9":
        if role != DOCTOR_ROLE:
            p.append(f"principal: a medical follow-up needs role {DOCTOR_ROLE!r}")
        if type(pid) is not str or pid != details["acknowledged_by"]:
            p.append("principal: acknowledged_by must be the authorizing doctor")
        if care_team_doctor_id is None or pid != care_team_doctor_id:
            p.append("principal: the authorizing doctor is not the patient's assigned doctor")
    issued, expires, now = _instant(claims["issued_at"]), _instant(claims["expires_at"]), clock()
    if issued is None or expires is None or expires - issued != AUTHORIZATION_TTL:
        p.append("time: issued_at / expires_at are not a valid authorization window")
    elif not (issued <= now < expires):
        p.append("time: the authorization is not valid now (expired or not yet valid)")
    if p:
        raise TransitionNotAuthorized(p)
