"""Settings read from environment variables (see .env.example)."""

import os
import secrets
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Glucose bands in mg/dL. Mirrors kTargetLow / kTargetHigh and GlucoseLevel in the
# patient app (lib/common.dart) — change both together.
GLUCOSE_CRITICAL_LOW = 54  # below this: very low
GLUCOSE_LOW = 70  # below this: low
GLUCOSE_HIGH = 180  # above this: high
GLUCOSE_CRITICAL_HIGH = 250  # above this: very high

# Critical alerts are forwarded to the caregiver only for readings this recent,
# so back-filled sensor data doesn't page anyone about old events.
CAREGIVER_FORWARD_MAX_AGE_MINUTES = 60


class Settings:
    def __init__(self) -> None:
        # Path to a Firebase service-account JSON. When set, data lives in Firestore;
        # otherwise a local SQLite file is used (development and tests).
        self.firebase_credentials = os.environ.get("DMS_FIREBASE_CREDENTIALS") or None
        self.sqlite_path = os.environ.get("DMS_SQLITE_PATH", str(BASE_DIR / "dms.db"))
        self.jwt_secret = os.environ.get("DMS_JWT_SECRET") or _local_secret()
        self.token_ttl_days = int(os.environ.get("DMS_TOKEN_TTL_DAYS", "14"))


def _local_secret() -> str:
    """Development fallback: a random secret kept in backend/.jwt_secret (git-ignored)."""
    path = BASE_DIR / ".jwt_secret"
    if path.exists():
        return path.read_text().strip()
    secret = secrets.token_urlsafe(48)
    path.write_text(secret)
    return secret


@lru_cache
def get_settings() -> Settings:
    return Settings()


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    """UTC timestamp in one fixed format, so string order equals time order in both stores."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
