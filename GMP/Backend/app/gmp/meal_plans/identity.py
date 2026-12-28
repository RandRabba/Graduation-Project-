"""Firebase identity for GMP meal plans: ONE patient identity, the Firebase uid. No second login, no linking table.

The patient app (System Backend's Flutter app) signs in with Firebase and sends its Firebase ID token here.
FirebaseTokenVerifier checks it the way Firebase documents for third-party backends
(https://firebase.google.com/docs/auth/admin/verify-id-tokens#verify_id_tokens_using_a_third-party_jwt_library):
  * header alg RS256 and a kid that is one of Google's current securetoken certificates (fetched over HTTPS,
    cached for the max-age Google sends);
  * signature verified with that certificate's public key;
  * aud == the Firebase project id, iss == https://securetoken.google.com/<project id>;
  * exp in the future, iat and auth_time present and not in the future (5 s leeway), sub (= uid) non-empty.
Key rotation: certificates are cached for Google's max-age and re-fetched when they expire. A token whose kid is not
in the cache triggers at most ONE re-fetch per MIN_REFETCH_SECONDS (a newly rotated key is picked up; a flood of
tokens with made-up kids cannot turn into a flood of requests to Google).
It does NOT check revocation (that needs the Admin SDK, which this backend keeps out of app modules - the storage
guard tests treat firebase_admin as a database driver); tokens expire after at most one hour. Nothing else is
trusted: the uid always comes from the verified token, never from a request body.

Configuration: DMS_FIREBASE_PROJECT_ID (the patient app's Firebase project). Without it verification is NOT
configured and the routes answer 503 - nothing is accepted unverified. The patient ROLE lives in the System Backend
(users/{uid}.role); it is enforced there when GMP fetches the patient-data bundle.
"""
from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol

import jwt

CERTS_URL = "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"
LEEWAY = 5
MIN_REFETCH_SECONDS = 60.0


class IdentityNotConfigured(RuntimeError):
    """Firebase verification is not configured in this process."""


class InvalidIdentity(ValueError):
    """The token is missing, malformed, expired, signed by an unknown key or for another project."""


@dataclass(frozen=True)
class VerifiedIdentity:
    uid: str
    token: str           # kept only to forward to the System Backend inside the SAME request (never stored/logged)


class TokenVerifier(Protocol):
    def verify(self, token: str) -> VerifiedIdentity: ...


def fetch_google_certs() -> tuple[dict[str, str], float]:
    """Google's current securetoken certificates {kid: PEM} and how long they may be cached (seconds)."""
    import httpx
    try:
        r = httpx.get(CERTS_URL, timeout=5.0)
        r.raise_for_status()
        certs = r.json()
    except (httpx.HTTPError, ValueError):
        raise InvalidIdentity("Google signing certificates are unavailable") from None
    m = re.search(r"max-age=(\d+)", r.headers.get("cache-control", ""))
    return certs, float(m.group(1)) if m else 3600.0


class FirebaseTokenVerifier:
    def __init__(self, project_id: str | None = None, *,
                 cert_source: Callable[[], tuple[dict[str, str], float]] = fetch_google_certs,
                 clock: Callable[[], float] = time.time):
        self._project = project_id if project_id is not None else os.environ.get("DMS_FIREBASE_PROJECT_ID", "")
        self._source, self._clock = cert_source, clock
        self._certs: dict[str, str] = {}
        self._expires = 0.0
        self._last_fetch = float("-inf")
        self._lock = threading.Lock()

    def _cert(self, kid: str) -> str:
        with self._lock:
            now = self._clock()
            expired = now >= self._expires
            unknown_kid_refresh = kid not in self._certs and now - self._last_fetch >= MIN_REFETCH_SECONDS
            if expired or unknown_kid_refresh:
                certs, max_age = self._source()
                self._certs, self._expires, self._last_fetch = dict(certs), now + max_age, now
            pem = self._certs.get(kid)
        if pem is None:
            raise InvalidIdentity("the token was signed by an unknown key")
        return pem

    def verify(self, token: str) -> VerifiedIdentity:
        if not self._project:
            raise IdentityNotConfigured("DMS_FIREBASE_PROJECT_ID is not set: Firebase tokens cannot be verified")
        if not token or len(token) > 4096:
            raise InvalidIdentity("missing or oversized token")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise InvalidIdentity("malformed token") from None
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise InvalidIdentity("unexpected token header")
        from cryptography.x509 import load_pem_x509_certificate
        key = load_pem_x509_certificate(self._cert(header["kid"]).encode()).public_key()
        try:
            claims = jwt.decode(token, key, algorithms=["RS256"], audience=self._project,
                                issuer=f"https://securetoken.google.com/{self._project}", leeway=LEEWAY,
                                options={"require": ["exp", "iat", "aud", "iss", "sub", "auth_time"]})
        except jwt.PyJWTError:
            raise InvalidIdentity("the Firebase ID token was not accepted") from None
        now = self._clock()
        auth_time = claims.get("auth_time")
        if not isinstance(auth_time, (int, float)) or isinstance(auth_time, bool):
            raise InvalidIdentity("auth_time is not a time")
        if claims["iat"] > now + LEEWAY or auth_time > now + LEEWAY:
            raise InvalidIdentity("token issued in the future")
        uid = claims.get("sub")
        if not isinstance(uid, str) or not uid or len(uid) > 128:
            raise InvalidIdentity("the token has no valid uid")
        return VerifiedIdentity(uid=uid, token=token)
