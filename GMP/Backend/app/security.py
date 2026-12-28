"""Password hashing, access tokens and the auth dependencies every router uses."""

import base64
import hashlib
import hmac
import os
from datetime import timedelta

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import get_settings, now
from .store import Store, get_store

_SCRYPT = dict(n=2**14, r=8, p=1, dklen=32)
_bearer = HTTPBearer(auto_error=False)


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    key = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${_b64(salt)}${_b64(key)}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        # still do the work so a missing account takes as long as a wrong password
        hashlib.scrypt(password.encode(), salt=b"0" * 16, **_SCRYPT)
        return False
    _, salt, key = stored.split("$")
    candidate = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), **_SCRYPT)
    return hmac.compare_digest(candidate, base64.b64decode(key))


def issue_token(user: dict) -> str:
    s = get_settings()
    t = now()
    claims = {"sub": user["id"], "role": user["role"], "iat": t, "exp": t + timedelta(days=s.token_ttl_days)}
    return jwt.encode(claims, s.jwt_secret, algorithm="HS256")


def _unauthorized(detail: str = "Not signed in.") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    store: Store = Depends(get_store),
) -> dict:
    if creds is None:
        raise _unauthorized()
    try:
        claims = jwt.decode(creds.credentials, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Your session has expired. Please sign in again.")
    except jwt.PyJWTError:
        raise _unauthorized("Invalid session.")
    user = store.get("users", claims.get("sub", ""))
    if not user:
        raise _unauthorized("Account not found.")
    return user


def require_role(*roles: str):
    """Dependency that also checks the account type, e.g. Depends(require_role("patient"))."""

    def check(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This account can't do that.")
        return user

    return check
