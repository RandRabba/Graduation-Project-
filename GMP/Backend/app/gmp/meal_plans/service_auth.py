"""Service-to-service assertions between the GMP Backend and the System Backend.

An assertion is a short-lived HS256 JWT bound to ONE purpose and ONE subject:
    iss  "dms-gmp-backend" | "dms-system-backend"      (who sends it)
    aud  "dms-system-backend" | "dms-gmp-backend"      (who must accept it - reflection is impossible)
    sub  the patient's Firebase uid the call is about
    purpose  e.g. "gmp.patient_bundle", "gmp.doctor_link_check", "gmp.glucose_event"
    iat / exp (lifetime <= 120 s), jti (single use; replays are refused by the receiver through a DURABLE
         store record - plan_store.StoreReplayGuard)
It proves the CALLER is an authorized service. For patient-data reads GMP also forwards the patient's own verified
Firebase ID token and the System Backend checks that token's uid == sub: a stolen service secret alone cannot read
an arbitrary patient's data through the bundle endpoint.

Configuration: DMS_GMP_SERVICE_SECRET (>= 32 characters, the same value on both backends). Without it, nothing is
sent or accepted (ServiceAuthNotConfigured -> 503). Production secret distribution / rotation is a deployment task.
"""
from __future__ import annotations

import os
import time
import uuid

import jwt

GMP = "dms-gmp-backend"
SYSTEM = "dms-system-backend"
MAX_LIFETIME_SECONDS = 120
PURPOSES = frozenset({"gmp.patient_bundle", "gmp.doctor_link_check", "gmp.glucose_event", "gmp.regeneration_retry",
                      "gmp.assessment_purge"})


class ServiceAuthNotConfigured(RuntimeError):
    pass


class InvalidAssertion(ValueError):
    pass


def _secret(secret: str | None) -> str:
    value = secret if secret is not None else os.environ.get("DMS_GMP_SERVICE_SECRET", "")
    if len(value) < 32:
        raise ServiceAuthNotConfigured("DMS_GMP_SERVICE_SECRET is not configured (>= 32 characters required)")
    return value


def encode_assertion(*, issuer: str, audience: str, subject: str, purpose: str, secret: str | None = None,
                     now: float | None = None, lifetime: int = 60) -> str:
    if purpose not in PURPOSES or not subject or lifetime > MAX_LIFETIME_SECONDS:
        raise ValueError("unknown purpose, empty subject or lifetime too long")
    t = int(now if now is not None else time.time())
    claims = {"iss": issuer, "aud": audience, "sub": subject, "purpose": purpose, "iat": t, "exp": t + lifetime,
              "jti": uuid.uuid4().hex}
    return jwt.encode(claims, _secret(secret), algorithm="HS256")


class ReplayGuardProtocol:
    """accept(jti, exp, now) -> False when the jti was already used. The production guard is DURABLE:
    plan_store.StoreReplayGuard (atomic create in the store; survives restarts and spans processes)."""

    def accept(self, jti: str, exp: float, now: float) -> bool:  # pragma: no cover - protocol
        raise NotImplementedError


def verify_assertion(token: str, *, issuer: str, audience: str, purpose: str, subject: str | None = None,
                     secret: str | None = None, replay: ReplayGuardProtocol | None = None,
                     now: float | None = None) -> dict:
    if not token or len(token) > 4096:
        raise InvalidAssertion("missing service assertion")
    t = now if now is not None else time.time()
    try:
        claims = jwt.decode(token, _secret(secret), algorithms=["HS256"], audience=audience, issuer=issuer,
                            options={"require": ["iss", "aud", "sub", "iat", "exp", "jti"]}, leeway=5)
    except jwt.PyJWTError:
        raise InvalidAssertion("the service assertion was not accepted") from None
    if claims.get("purpose") != purpose:
        raise InvalidAssertion("the service assertion was made for another purpose")
    if claims["exp"] - claims["iat"] > MAX_LIFETIME_SECONDS or claims["iat"] > t + 5:
        raise InvalidAssertion("the service assertion lifetime is not acceptable")
    if subject is not None and claims["sub"] != subject:
        raise InvalidAssertion("the service assertion is about another subject")
    if replay is not None and not replay.accept(str(claims["jti"]), float(claims["exp"]), t):
        raise InvalidAssertion("the service assertion was already used")
    return claims
