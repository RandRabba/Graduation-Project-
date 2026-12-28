"""Values that only the trusted resolvers in app/gmp/trusted.py may create (GMP Safety Hardening Phase 1.1).

TrustedCareTeam   the patient's doctor / caregiver as resolved from the backend's own records (users.doctor_id,
                  caregiver_links), bound to ONE patient. The cycle rules accept nothing else as a care team.
VerifiedPlanEvaluation  the inputs of an end-of-plan evaluation assembled by the server-side flow
                  (app/gmp/evaluation.py) from STORED records only: the original stored plan, and an outcome / adherence
                  built by that flow - never a caller-supplied plan, outcome value, verdict or adherence level.
VerifiedEpisode   proof that a critical reading's glucose episode was derived from the patient's STORED readings,
                  not taken from a caller-supplied id. Only a verified episode can be treated as a duplicate of an
                  escalation the doctor already closed.

These are plain Python objects, not Pydantic contracts: they are never stored or sent, so no JSON schema changes.
Creation requires the module-private _ISSUER token. This prevents ACCIDENTAL construction (a caller building a care
team by hand); it is not a defence against malicious code running in the same process, which could import anything.
tests/test_gmp_safety_hardening_p11.py checks that only app/gmp/trusted.py references the issuing functions.
"""
from __future__ import annotations

from dataclasses import InitVar, dataclass
from datetime import datetime

_ISSUER = object()


class TrustError(ValueError):
    """A care team / episode was not issued by the trusted resolver, or does not belong to this patient."""


def _require_id(value, what: str, optional: bool = True) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip():
        raise TrustError(f"{what} must be a non-empty string, got {type(value).__name__}")
    return value


@dataclass(frozen=True)
class TrustedCareTeam:
    patient_id: str
    doctor_id: str | None                 # verified: users/<id> exists with role "doctor" and is the patient's doctor
    caregiver_id: str | None              # verified: users/<id> exists with role "caregiver", linked to this patient
    caregiver_link_active: bool           # the caregiver accepted the link (status "active")
    problems: tuple[str, ...] = ()        # why a doctor / caregiver could not be verified (recorded, never hidden)
    _token: InitVar[object] = None        # InitVar: never stored, and dataclasses.replace() cannot copy it

    def __post_init__(self, _token):
        if _token is not _ISSUER:
            raise TrustError("a TrustedCareTeam can only be created by app.gmp.trusted.resolve_care_team")
        _require_id(self.patient_id, "patient_id", optional=False)
        _require_id(self.doctor_id, "doctor_id")
        _require_id(self.caregiver_id, "caregiver_id")
        if not isinstance(self.caregiver_link_active, bool):
            raise TrustError("caregiver_link_active must be a bool")
        if self.caregiver_link_active and self.caregiver_id is None:
            raise TrustError("an active caregiver link needs a caregiver_id")
        if not isinstance(self.problems, tuple) or not all(isinstance(p, str) for p in self.problems):
            raise TrustError("problems must be a tuple of strings")


@dataclass(frozen=True)
class VerifiedEpisode:
    patient_id: str
    reading_id: str
    rule_id: str
    episode_id: str
    value_mg_dl: float
    taken_at: datetime
    _token: InitVar[object] = None

    def __post_init__(self, _token):
        if _token is not _ISSUER:
            raise TrustError("a VerifiedEpisode can only be created by app.gmp.trusted.assess_stored_reading")


def _issue_care_team(**kwargs) -> TrustedCareTeam:
    return TrustedCareTeam(**kwargs, _token=_ISSUER)


def _issue_episode(**kwargs) -> VerifiedEpisode:
    return VerifiedEpisode(**kwargs, _token=_ISSUER)


def require_care_team(care_team, patient_id: str) -> TrustedCareTeam:
    """The care team must be a TrustedCareTeam issued for THIS patient."""
    if not isinstance(care_team, TrustedCareTeam):
        raise TrustError("the care team must be resolved from the patient's records (app.gmp.trusted.resolve_care_team)")
    if care_team.patient_id != patient_id:
        raise TrustError(f"the care team belongs to patient {care_team.patient_id}, not {patient_id}")
    return care_team


# ------------------------------------------------------------------------------------------ principals (Step 5a)
# An authenticated actor that may authorize a GMP transition (T8 delivery service / T9 doctor). Stage 5a: ONLY tests
# issue principals (tests/gmp_trust_helpers.py) - this is NOT real user authentication; Stage 5b will issue them
# from the API's verified session token. Issued instances are remembered by identity (weakly, so memory stays
# bounded) so a look-alike built with object.__new__ / a subclass is refused by require_principal.
import weakref                                                       # noqa: E402

_ISSUED_PRINCIPALS: "weakref.WeakValueDictionary[int, TrustedPrincipal]" = weakref.WeakValueDictionary()


@dataclass(frozen=True)
class TrustedPrincipal:
    principal_id: str
    role: str
    _token: InitVar[object] = None

    def __post_init__(self, _token):
        if _token is not _ISSUER:
            raise TrustError("a TrustedPrincipal can only be issued by the trusted authentication layer")
        _require_id(self.principal_id, "principal_id", optional=False)
        if type(self.principal_id) is not str or type(self.role) is not str or not self.role:
            raise TrustError("principal_id and role must be exactly non-empty strings")


def _issue_principal(*, principal_id: str, role: str) -> TrustedPrincipal:
    principal = TrustedPrincipal(principal_id=principal_id, role=role, _token=_ISSUER)
    _ISSUED_PRINCIPALS[id(principal)] = principal
    return principal


def require_principal(principal) -> TrustedPrincipal:
    """Exactly an issued TrustedPrincipal (no subclass, no hand-built look-alike)."""
    if type(principal) is not TrustedPrincipal or _ISSUED_PRINCIPALS.get(id(principal)) is not principal:
        raise TrustError("the principal must be issued by the trusted authentication layer")
    return principal


@dataclass(frozen=True)
class VerifiedPlanEvaluation:
    """Kept as immutable JSON snapshots taken at issue time, so the contained Pydantic objects cannot be edited in
    place afterwards (every property parses - and fully validates - a fresh copy)."""
    patient_id: str
    plan_id: str
    plan_json: str
    outcome_json: str
    adherence_json: str | None
    _token: InitVar[object] = None

    def __post_init__(self, _token):
        if _token is not _ISSUER:
            raise TrustError("a VerifiedPlanEvaluation can only be created by app.gmp.evaluation")
        _require_id(self.patient_id, "patient_id", optional=False)
        _require_id(self.plan_id, "plan_id", optional=False)

    @property
    def plan(self):
        from .plan import Plan
        return Plan.model_validate_json(self.plan_json)

    @property
    def outcome(self):
        from .plan import OutcomeEvaluation
        return OutcomeEvaluation.model_validate_json(self.outcome_json)

    @property
    def adherence(self):
        from .plan import AdherenceEvaluation
        return None if self.adherence_json is None else AdherenceEvaluation.model_validate_json(self.adherence_json)


def _issue_plan_evaluation(*, plan, outcome, adherence) -> VerifiedPlanEvaluation:
    return VerifiedPlanEvaluation(patient_id=plan.patient_id, plan_id=plan.plan_id, plan_json=plan.model_dump_json(),
                                  outcome_json=outcome.model_dump_json(),
                                  adherence_json=None if adherence is None else adherence.model_dump_json(),
                                  _token=_ISSUER)
