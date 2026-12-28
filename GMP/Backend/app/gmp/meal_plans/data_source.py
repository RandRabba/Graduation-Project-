"""System Backend patient-data API client. The System Backend owns patient information; GMP only reads the versioned
PatientDataBundle for the authenticated patient, plus a doctor-link check for hold clearance.

    GET {DMS_SYSTEM_BACKEND_URL}/api/v1/gmp/patient-data-bundle
        Authorization: Bearer <the patient's own, already verified Firebase ID token>
        X-DMS-Service-Assertion: <purpose gmp.patient_bundle, sub = patient uid>
    GET {DMS_SYSTEM_BACKEND_URL}/api/v1/gmp/doctor-authorization?patient_uid=<uid>
        Authorization: Bearer <the doctor's Firebase ID token>
        X-DMS-Service-Assertion: <purpose gmp.doctor_link_check, sub = patient uid>

Errors: SourceUnavailable (timeout, network, 429, 5xx: retryable), SourceRejected (401 / 403 / 404: not retryable),
SourceInvalid (the answer does not match the pinned contract or names another patient: never used).
No response body, token or patient value is ever logged.
"""
from __future__ import annotations

import logging
import os
from typing import Protocol

from .identity import VerifiedIdentity
from .service_auth import GMP, SYSTEM, ServiceAuthNotConfigured, encode_assertion

logger = logging.getLogger(__name__)
BUNDLE_PATH = "/api/v1/gmp/patient-data-bundle"
DOCTOR_PATH = "/api/v1/gmp/doctor-authorization"


class SourceUnavailable(RuntimeError):
    """Temporary: the patient-data API could not be used. The request may be retried."""


class SourceRejected(RuntimeError):
    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status


class SourceInvalid(RuntimeError):
    """The answer is not a valid bundle for this patient. Nothing from it is used."""


class PatientDataSource(Protocol):
    def fetch_bundle(self, identity: VerifiedIdentity): ...


class DoctorAuthority(Protocol):
    def linked_doctor(self, doctor: VerifiedIdentity, patient_uid: str) -> str: ...


class SystemBackendClient:
    def __init__(self, base_url: str | None = None, *, timeout: float = 5.0, http=None):
        self._base = (base_url or os.environ.get("DMS_SYSTEM_BACKEND_URL") or "").rstrip("/")
        self._timeout = timeout
        self._http = http

    def _client(self):
        if not self._base:
            raise SourceUnavailable("DMS_SYSTEM_BACKEND_URL is not configured")
        if self._http is None:
            import httpx
            self._http = httpx.Client(timeout=self._timeout)
        return self._http

    def _get(self, path: str, *, token: str, assertion: str, params=None) -> dict:
        import httpx
        try:
            r = self._client().get(f"{self._base}{path}", params=params,
                                   headers={"Authorization": f"Bearer {token}",
                                            "X-DMS-Service-Assertion": assertion})
        except httpx.HTTPError:
            raise SourceUnavailable("the System Backend could not be reached") from None
        if r.status_code in (401, 403, 404):
            raise SourceRejected(r.status_code, "the System Backend refused the request")
        if r.status_code == 429 or r.status_code >= 500:
            raise SourceUnavailable(f"the System Backend answered {r.status_code}")
        if r.status_code != 200:
            raise SourceInvalid(f"unexpected status {r.status_code}")
        try:
            return r.json()
        except ValueError:
            raise SourceInvalid("the answer is not JSON") from None

    @staticmethod
    def _assertion(*, subject: str, purpose: str) -> str:
        """A missing DMS_GMP_SERVICE_SECRET is a temporary configuration problem: nothing is sent, the caller answers
        503 (retry later) instead of failing with an internal error."""
        try:
            return encode_assertion(issuer=GMP, audience=SYSTEM, subject=subject, purpose=purpose)
        except ServiceAuthNotConfigured:
            raise SourceUnavailable("service authentication with the System Backend is not configured") from None

    def fetch_bundle(self, identity: VerifiedIdentity):
        from .library import ml
        assertion = self._assertion(subject=identity.uid, purpose="gmp.patient_bundle")
        data = self._get(BUNDLE_PATH, token=identity.token, assertion=assertion)
        try:
            bundle = ml().contracts.PatientDataBundle.model_validate(data)
        except ValueError:
            raise SourceInvalid("the answer does not match the PatientDataBundle contract") from None
        if bundle.patient_id != identity.uid:
            raise SourceInvalid("the bundle belongs to another patient")
        logger.info("GMP: patient-data bundle received")
        return bundle

    def linked_doctor(self, doctor: VerifiedIdentity, patient_uid: str) -> str:
        assertion = self._assertion(subject=patient_uid, purpose="gmp.doctor_link_check")
        data = self._get(DOCTOR_PATH, token=doctor.token, assertion=assertion, params={"patient_uid": patient_uid})
        if data.get("linked") is not True or data.get("doctor_uid") != doctor.uid:
            raise SourceRejected(403, "the doctor is not linked to this patient")
        return doctor.uid
