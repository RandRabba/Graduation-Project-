"""Trusted resolvers for Generate My Plan safety decisions (GMP Safety Hardening Phase 1.1).

The cycle rules (contracts/cycle.py) are pure functions; they must not decide WHO is notified, WHO may close an
escalation or WHICH glucose episode a reading belongs to from values a caller made up. This module derives those
values from the backend's own records, using only the patient's identity:

    resolve_care_team(store, patient_id)
        users/<patient_id>               must exist with role "patient"
        users/<patient>.doctor_id        -> users/<doctor_id> must exist with role "doctor"     (the selected doctor)
        doctor_patient_links (latest)    -> M2.2 (D6): the selected doctor counts ONLY while the patient's latest link
                                            revision is "active" for exactly that doctor (the doctor confirmed). No
                                            revision, pending / declined / ended, another doctor, or an unreadable
                                            record -> no doctor (fail closed), recorded in `problems`
        caregiver_links/<patient_id>     -> caregiver users/<id> with role "caregiver", link for THIS patient;
                                            authorized (active) only when the link status is "active"
        Anything that cannot be verified is left out AND recorded in `problems`, so a missing / broken relationship is
        visible: the escalation is then never reported as fully delivered (Escalation.delivered).

    assess_stored_reading(store, patient_id, reading_id, now)
        classifies a STORED glucose reading with the TRUSTED safety configuration and derives its episode from the
        patient's stored readings (same rule as backend/app/alerts_service.py: an episode starts when glucose ENTERS
        a band; consecutive stored readings in the same band continue it). Returns the assessment and, for flagged
        readings, a VerifiedEpisode for record_critical_event.

Note on "assigned doctor": the PATIENT selects their doctor (PUT /patients/me/doctor, which sets users.doctor_id);
since M2.2 that selection is only a REQUEST, and the doctor becomes the assigned doctor once they confirm it
(app/relationships). Store availability errors are never turned into "no doctor": they propagate. That a caller really
is the doctor (authentication) is the API's job.

This module only READS users, doctor_patient_links, caregiver_links and glucose_readings. Saving cycle states stays in
storage.py; doctor-patient links are written only by app/relationships/storage.py.

Stage 5b - the ONLY app module that issues TrustedPrincipals:
    principal_for_user(store, user, role)
        a signed-in user (from app.security.current_user) re-read from users/<id>: the STORED record must exist with
        the same id and exactly `role`; the principal's id and role come from that stored record only.
    delivery_service_principal(presented)
        the in-process T8 delivery service; requires DMS_GMP_DELIVERY_SERVICE_KEY (see the function). This proves
        that the key is configured and that the calling code holds it, inside the backend process. It is NOT an
        isolation boundary against other code running in that same process (U2). It proves nothing about delivery.
"""
from __future__ import annotations

import hmac
import os
from datetime import datetime, timedelta

from ..config import get_settings, iso
from ..relationships.contracts import DoctorLinkStatus
from ..relationships.storage import LinkRecordError, latest_link
from ..store import NotFound, Store
from .authorization import DELIVERY_SERVICE_ROLE
from .contracts.cycle import (InvalidReading, ReadingAssessment, ReadingClass, RecentReading, _hits, _valid_number,
                              classify_reading)
from .contracts.safety_config import ClinicalSafetyConfig, trusted_config
from .contracts.trust import (TrustedCareTeam, TrustedPrincipal, TrustError, VerifiedEpisode, _issue_care_team,
                              _issue_episode, _issue_principal)

USERS = "users"
CAREGIVER_LINKS = "caregiver_links"
READINGS = "glucose_readings"
_PAGE = 500


class CareTeamError(TrustError):
    """The patient itself cannot be verified, so no care team can be resolved."""


def _is_id(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _user(store: Store, user_id, role: str) -> dict | None:
    if not _is_id(user_id):
        return None
    doc = store.get(USERS, user_id)
    if not isinstance(doc, dict) or doc.get("id", user_id) != user_id or doc.get("role") != role:
        return None
    return doc


def _doctor_link_problem(store: Store, patient_id: str, doctor_id: str) -> str | None:
    """M2.2 (D6): None only if the patient's latest link revision is ACTIVE for exactly `doctor_id`. Every other case
    is a problem and the doctor is left out. Store errors propagate (an outage is never 'no doctor')."""
    try:
        link = latest_link(store, patient_id)
    except LinkRecordError:
        return "doctor: the doctor-patient relationship record cannot be verified"
    if (link is None or link.status != DoctorLinkStatus.ACTIVE or link.doctor_id != doctor_id
            or link.patient_id != patient_id):
        return "doctor: the selected doctor has not confirmed this patient"
    return None


def resolve_care_team(store: Store, patient_id: str) -> TrustedCareTeam:
    """The patient's verified doctor and authorized caregiver, from the stored relationships only."""
    if not _is_id(patient_id):
        raise CareTeamError("patient_id must be a non-empty string")
    if _user(store, patient_id, "patient") is None:
        raise CareTeamError(f"patient {patient_id} not found")
    patient = store.get(USERS, patient_id)
    problems: list[str] = []

    doctor_id = patient.get("doctor_id")
    if doctor_id is None:
        problems.append("doctor: no doctor assigned to this patient")
    elif _user(store, doctor_id, "doctor") is None:
        problems.append(f"doctor: assigned doctor {doctor_id!r} is not a doctor account")
        doctor_id = None
    else:
        unconfirmed = _doctor_link_problem(store, patient_id, doctor_id)
        if unconfirmed is not None:
            problems.append(unconfirmed)
            doctor_id = None

    caregiver_id, active = None, False
    link = store.get(CAREGIVER_LINKS, patient_id)
    if link is None:
        problems.append("caregiver: no caregiver linked")
    elif not isinstance(link, dict) or link.get("patient_id") != patient_id:
        problems.append("caregiver: the caregiver link does not belong to this patient")
    elif _user(store, link.get("caregiver_id"), "caregiver") is None:
        problems.append(f"caregiver: linked user {link.get('caregiver_id')!r} is not a caregiver account")
    else:
        caregiver_id = link["caregiver_id"]
        active = link.get("status") == "active"
        if not active:
            problems.append(f"caregiver: link status is {link.get('status')!r}, not 'active'")
    return _issue_care_team(patient_id=patient_id, doctor_id=doctor_id, caregiver_id=caregiver_id,
                            caregiver_link_active=active, problems=tuple(problems))


# ------------------------------------------------------------------------------------------ principals (Stage 5b)
DELIVERY_SERVICE_KEY_ENV = "DMS_GMP_DELIVERY_SERVICE_KEY"
DELIVERY_SERVICE_ID = "svc_gmp_delivery"
_GMP_AUTH_KEY_ENV = "DMS_GMP_AUTH_KEY"
_MIN_SERVICE_KEY_LENGTH = 32


class PrincipalError(TrustError):
    """No principal was issued: the signed-in user's STORED record does not exist / differs / has another role."""


class ServiceCredentialError(TrustError):
    """No delivery-service principal was issued. The message never contains any key or presented value."""


def principal_for_user(store: Store, user, role: str) -> TrustedPrincipal:
    """A principal for a signed-in user, from the STORED users/<id> record only (never from the token or request)."""
    user_id = user.get("id") if isinstance(user, dict) else None
    if type(user_id) is not str or _user(store, user_id, role) is None:
        raise PrincipalError(f"the signed-in account is not a stored {role} account")
    return _issue_principal(principal_id=user_id, role=role)


def _same_secret(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def delivery_service_principal(presented) -> TrustedPrincipal:
    """The T8 delivery-service principal, only for the configured credential. Fails closed (ServiceCredentialError)
    when DMS_GMP_DELIVERY_SERVICE_KEY is missing / empty (no fallback, also not in development), shorter than 32
    characters, equal to the JWT secret in use or to DMS_GMP_AUTH_KEY, or when `presented` is not exactly a str or
    does not match (constant-time comparisons). The key is read on every call and never logged or echoed."""
    configured = os.environ.get(DELIVERY_SERVICE_KEY_ENV)
    if not configured:
        raise ServiceCredentialError(f"{DELIVERY_SERVICE_KEY_ENV} is not configured")
    if len(configured) < _MIN_SERVICE_KEY_LENGTH:
        raise ServiceCredentialError(f"{DELIVERY_SERVICE_KEY_ENV} must be at least {_MIN_SERVICE_KEY_LENGTH} characters")
    for other, name in ((get_settings().jwt_secret, "the JWT secret"),
                        (os.environ.get(_GMP_AUTH_KEY_ENV), _GMP_AUTH_KEY_ENV)):
        if other and _same_secret(configured, other):
            raise ServiceCredentialError(f"{DELIVERY_SERVICE_KEY_ENV} must differ from {name}")
    if type(presented) is not str or not _same_secret(presented, configured):
        raise ServiceCredentialError("the presented delivery-service credential is not valid")
    return _issue_principal(principal_id=DELIVERY_SERVICE_ID, role=DELIVERY_SERVICE_ROLE)


# ------------------------------------------------------------------------------------------ stored readings
def _reading(doc: dict) -> tuple[str, float, datetime]:
    try:
        value = _valid_number(doc.get("value"), f"stored reading {doc.get('id')} value")
        taken = datetime.fromisoformat(doc["timestamp"])
    except (KeyError, TypeError, ValueError) as e:
        raise InvalidReading(f"stored reading {doc.get('id')!r} is not a valid reading: {e}") from e
    if taken.tzinfo is None:
        raise InvalidReading(f"stored reading {doc.get('id')!r} has no timezone")
    return doc["id"], value, taken


def _band(config: ClinicalSafetyConfig, value: float) -> str | None:
    """The first usable rule (by priority) whose threshold the value crosses - the 'band' the reading is in."""
    for rule in sorted(config.safety_rules, key=lambda r: r.priority):
        if config.rule_usable(rule) and _hits(rule, value, config):
            return rule.rule_id
    return None


def _episode_start(store: Store, patient_id: str, rule_id: str, reading_id: str, taken: datetime,
                   config: ClinicalSafetyConfig) -> str:
    """Walk back through the stored readings while they stay in the same band; the earliest one started the episode."""
    start, before = reading_id, taken
    while True:
        docs = store.query(READINGS, [("patient_id", "==", patient_id), ("timestamp", "<", iso(before))],
                           order_by="timestamp", descending=True, limit=_PAGE)
        for doc in sorted(docs, key=lambda d: (d.get("timestamp", ""), d.get("id", "")), reverse=True):
            try:
                rid, value, t = _reading(doc)
            except InvalidReading:
                return start                     # an unreadable record ends the episode (a new one alerts again)
            if _band(config, value) != rule_id:
                return start
            start, before = rid, t
        if len(docs) < _PAGE:
            return start


def _recent(store: Store, patient_id: str, reading_id: str, taken: datetime,
            config: ClinicalSafetyConfig) -> list[RecentReading]:
    windows = [config.threshold(r.within_minutes_ref) for r in config.safety_rules
               if r.within_minutes_ref and config.rule_usable(r)]
    if not windows:
        return []
    since = taken - timedelta(minutes=max(windows))
    docs = store.query(READINGS, [("patient_id", "==", patient_id), ("timestamp", ">=", iso(since)),
                                  ("timestamp", "<=", iso(taken))])
    out = []
    for doc in docs:
        rid, value, t = _reading(doc)
        if rid != reading_id:
            out.append(RecentReading(reading_id=rid, taken_at=t, value_mg_dl=value))
    return out


def assess_stored_reading(store: Store, patient_id: str, reading_id: str,
                          now: datetime) -> tuple[ReadingAssessment, VerifiedEpisode | None]:
    """Classify a stored reading of this patient with the trusted configuration and derive its episode.

    NotFound if the reading does not exist or belongs to another patient (same answer for both).
    """
    doc = store.get(READINGS, reading_id) if _is_id(reading_id) else None
    if not isinstance(doc, dict) or doc.get("patient_id") != patient_id:
        raise NotFound(f"{READINGS}/{reading_id}")
    rid, value, taken = _reading({**doc, "id": reading_id})
    config = trusted_config()
    a = classify_reading(reading_id=rid, value_mg_dl=value, taken_at=taken, now=now,
                         recent=_recent(store, patient_id, rid, taken, config))
    if a.classification not in (ReadingClass.CRITICAL, ReadingClass.ABNORMAL):
        return a, None
    start = _episode_start(store, patient_id, a.rule_id, rid, taken, config)
    if start != rid:
        episode = f"ep_{a.rule_id}_{start}"
        a = a.model_copy(update={"episode_id": episode, "starts_new_episode": False,
                                 "flag": a.flag.model_copy(update={"episode_id": episode})})
    verified = _issue_episode(patient_id=patient_id, reading_id=rid, rule_id=a.rule_id, episode_id=a.episode_id,
                              value_mg_dl=a.value_mg_dl, taken_at=a.taken_at)
    return a, verified
