"""User records. Shared by the auth router and the admin CLI (doctor accounts)."""

import hashlib
import re
import uuid

from .config import iso, now
from .security import hash_password
from .store import AlreadyExists, Store

ROLES = ("patient", "doctor", "caregiver")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Fields that are safe to return to the account owner.
_PUBLIC = ("id", "role", "email", "full_name", "date_of_birth", "diabetes_type", "phone", "doctor_id", "specialty", "created_at")


class EmailTaken(Exception):
    pass


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _email_key(email: str) -> str:
    # hashed so any address is a valid document id
    return hashlib.sha256(normalize_email(email).encode()).hexdigest()


def public_user(user: dict) -> dict:
    return {k: user.get(k) for k in _PUBLIC}


def profile_card(user: dict) -> dict:
    """What other people (doctor, caregiver, patient) may see about an account."""
    return {"id": user["id"], "role": user["role"], "full_name": user["full_name"], "email": user["email"], "specialty": user.get("specialty")}


def create_user(store: Store, *, role: str, full_name: str, email: str, password: str, **extra) -> dict:
    assert role in ROLES
    uid = uuid.uuid4().hex
    email = normalize_email(email)
    try:
        # the email index is created first and atomically, so two sign-ups can't share an address
        store.create("user_emails", _email_key(email), {"user_id": uid})
    except AlreadyExists as e:
        raise EmailTaken(email) from e
    user = {
        "role": role,
        "email": email,
        "full_name": full_name.strip(),
        "password_hash": hash_password(password),
        "created_at": iso(now()),
        **{k: v for k, v in extra.items() if v is not None},
    }
    return store.create("users", uid, user)


def find_by_email(store: Store, email: str) -> dict | None:
    ref = store.get("user_emails", _email_key(email))
    return store.get("users", ref["user_id"]) if ref else None
