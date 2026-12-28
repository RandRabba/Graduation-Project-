"""Service assertions exchanged with the separate GMP Backend (Generate My Plan).

A short-lived HS256 JWT bound to one purpose and one subject (the patient's Firebase uid):
    iss "dms-gmp-backend" -> aud "dms-system-backend"   (GMP reads patient data / checks a doctor link)
    iss "dms-system-backend" -> aud "dms-gmp-backend"   (this server would send glucose events)
    purpose, sub, iat, exp (<= 120 s after iat), jti (single use - replays refused DURABLY: the first atomic
    Firestore create of gmpServiceAssertions/{sha256(jti)} wins, across processes and restarts; the Firestore rules
    match no such path, so apps can neither read nor write it)
The secret is settings.GMP_SERVICE_SECRET (>= 32 characters; empty = feature off, 503). The assertion proves the
CALLER is the GMP Backend; patient-data reads additionally require the patient's own Firebase ID token and its uid
must equal the assertion subject.
"""
from __future__ import annotations

import hashlib
import time
import uuid

import jwt

from app.core.config import settings

GMP = "dms-gmp-backend"
SYSTEM = "dms-system-backend"
MAX_LIFETIME_SECONDS = 120


class ServiceAuthNotConfigured(Exception):
    pass


class InvalidServiceAssertion(Exception):
    pass


def _secret() -> str:
    value = settings.GMP_SERVICE_SECRET.get_secret_value()
    if len(value) < 32:
        raise ServiceAuthNotConfigured("GMP_SERVICE_SECRET is not configured")
    return value


REPLAY_COLLECTION = "gmpServiceAssertions"


def _accept_once(db, jti: str, exp: float, now: float) -> bool:
    """Durable single use: True the first time ``jti`` is seen. Store errors propagate (fail closed)."""
    from google.api_core.exceptions import AlreadyExists
    doc = db.collection(REPLAY_COLLECTION).document(hashlib.sha256(jti.encode()).hexdigest())
    try:
        doc.create({"exp": exp, "seenAt": now})
        return True
    except AlreadyExists:
        return False


def verify_gmp_assertion(token: str | None, *, purpose: str, subject: str, db) -> dict:
    """Accept an assertion FROM the GMP Backend for ``purpose`` about ``subject`` (once)."""
    secret = _secret()
    if not token or len(token) > 4096:
        raise InvalidServiceAssertion("missing service assertion")
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"], audience=SYSTEM, issuer=GMP, leeway=5,
                            options={"require": ["iss", "aud", "sub", "iat", "exp", "jti"]})
    except jwt.PyJWTError:
        raise InvalidServiceAssertion("service assertion not accepted") from None
    now = time.time()
    if claims.get("purpose") != purpose or claims["sub"] != subject:
        raise InvalidServiceAssertion("service assertion made for another purpose or subject")
    if claims["exp"] - claims["iat"] > MAX_LIFETIME_SECONDS or claims["iat"] > now + 5:
        raise InvalidServiceAssertion("service assertion lifetime not acceptable")
    if not _accept_once(db, str(claims["jti"]), float(claims["exp"]), now):
        raise InvalidServiceAssertion("service assertion already used")
    return claims


def system_assertion(*, subject: str, purpose: str, lifetime: int = 60) -> str:
    """An assertion FROM this server to the GMP Backend (e.g. purpose 'gmp.glucose_event')."""
    t = int(time.time())
    return jwt.encode({"iss": SYSTEM, "aud": GMP, "sub": subject, "purpose": purpose, "iat": t,
                       "exp": t + min(lifetime, MAX_LIFETIME_SECONDS), "jti": uuid.uuid4().hex},
                      _secret(), algorithm="HS256")
