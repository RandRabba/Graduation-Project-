"""Client that would send AUTHORITATIVE glucose classifications to the GMP Backend (POST /gmp/internal/glucose-events).

NOT WIRED: readings are written by the patient app directly to Firestore (this server never sees them arrive) and no
clinically approved classifier exists here. Connecting it needs (1) an approved classification of readings
(normal / abnormal_controlled / critical) and (2) an ingestion point (e.g. a backend reading endpoint or a Cloud
Function). Until then this module is only tested with a fake transport.
"""
from __future__ import annotations

from typing import Any

from app.auth.service_assertions import system_assertion
from app.core.config import settings
from app.schemas.gmp_patient_data import PatientDataBundle

PATH = "/gmp/internal/glucose-events"


class GmpUnavailable(Exception):
    pass


def send_glucose_event(event: dict[str, Any], bundle: PatientDataBundle | None, *, http, base_url: str | None = None):
    base = (base_url or settings.GMP_BACKEND_BASE_URL).rstrip("/")
    if not base:
        raise GmpUnavailable("GMP_BACKEND_BASE_URL is not configured")
    token = system_assertion(subject=event["patient_id"], purpose="gmp.glucose_event")
    payload = {"event": event, "bundle": bundle.model_dump(mode="json") if bundle else None}
    try:
        r = http.post(f"{base}{PATH}", json=payload, headers={"X-DMS-Service-Assertion": token})
    except Exception as exc:              # transport errors of any client library -> one clear error type
        raise GmpUnavailable("the GMP Backend could not be reached") from exc
    if r.status_code >= 500 or r.status_code == 429:
        raise GmpUnavailable(f"the GMP Backend answered {r.status_code}")
    return r.status_code, r.json()
