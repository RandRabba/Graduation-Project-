"""Who may be sent to the ML service: only VERIFIED synthetic test accounts (decision D-01). Phase 5.2, Option C.

    SyntheticAccountVerifier.is_verified_synthetic_account(patient_uid) -> bool
    NoVerifiedSyntheticAccounts()          the production default: verifies nobody, ever
    check_synthetic_account(verifier, patient_uid) -> "verified" | "unverified" | "verifier_unavailable"

The repository has no trustworthy record of synthetic test accounts yet (Phase 5.2 finding): every field of
``users/{uid}`` except the role, the email and the backend-only time zone can be written by the account owner, and
readings can be written, changed and deleted by the owner with no field checks. So NOTHING the account or its readings
say is proof: not a profile or reading flag, not the email or the name, not a ``data_use`` value. Provenance comes
only from an injected verifier. A trustworthy registry (Option A: an Admin-SDK-only collection written by a script)
is reserved for a separately authorised stage; until then production verifies nobody and every request ends in
``needs_action``. Tests inject a fake verifier that names their synthetic test accounts explicitly.

Fail closed: a missing verifier, an exception, or any answer other than exactly ``True`` is never "verified".
Only the patient's uid is given to the verifier, never the profile or readings, so it cannot be tempted to trust them.
"""
from __future__ import annotations

from typing import Literal, Protocol

ProvenanceStatus = Literal["verified", "unverified", "verifier_unavailable"]


class SyntheticAccountVerifier(Protocol):
    def is_verified_synthetic_account(self, patient_uid: str) -> bool:
        """True only when ``patient_uid`` is a registered synthetic test account (from a trusted, server-side
        record). Must never decide from data the account itself can write."""


class NoVerifiedSyntheticAccounts:
    """The production verifier until a trusted registry is authorised: no account is ever verified."""

    def is_verified_synthetic_account(self, patient_uid: str) -> bool:
        return False


def check_synthetic_account(verifier: SyntheticAccountVerifier | None, patient_uid: str) -> ProvenanceStatus:
    if verifier is None or not callable(getattr(verifier, "is_verified_synthetic_account", None)):
        return "verifier_unavailable"
    try:
        answer = verifier.is_verified_synthetic_account(patient_uid)
    except Exception:                                    # any failure of the verifier: fail closed
        return "verifier_unavailable"
    return "verified" if answer is True else "unverified"
