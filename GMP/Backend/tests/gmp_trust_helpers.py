"""Test helpers for GMP Safety Hardening Phase 1.1.

The cycle rules accept only a TrustedCareTeam (resolved from stored users / caregiver_links) and the actual evaluated
Plan. These helpers produce both through the REAL code paths - nothing here bypasses the trust checks:
  * trusted_team() writes the described patient / doctor / caregiver records into an in-memory SqliteStore and calls
    app.gmp.trusted.resolve_care_team on it;
  * plan_for() builds a valid Plan (the contract example) that matches the cycle state's active plan.
"""
from datetime import datetime, timezone

from app.gmp.contracts.common import PlanDuration
from app.gmp.contracts.cycle import CareTeam, PlanCycleState
from app.gmp.contracts.examples import example_plan
from app.gmp.contracts.plan import Plan, PlanKind
from app.gmp.trusted import resolve_care_team
from app.relationships.contracts import DoctorLinkOrigin, DoctorLinkStatus, DoctorPatientLinkRevision
from app.relationships.storage import append_link, latest_link
from app.store import SqliteStore


SEEDED_AT = datetime(2026, 11, 18, 7, 0, tzinfo=timezone.utc)


def seed_relationships(store, patient_id, doctor_id=None, caregiver_id=None, link_status="active",
                       doctor_link="active"):
    """Write the stored relationships the trusted resolver reads (same shapes as the auth / caregiver routers).

    M2.2: a doctor counts only once they confirmed. With doctor_link="active" (default) the doctor-patient link history
    is recorded through the real append path (relationships.storage.append_link): the patient's pending request, then
    the doctor's confirmation. doctor_link="pending" records only the request; doctor_link=None records no link (a
    legacy users.doctor_id selection, never confirmed)."""
    patient = {"role": "patient", "full_name": f"Patient {patient_id}", "email": f"{patient_id}@example.com"}
    if doctor_id:
        patient["doctor_id"] = doctor_id
        if store.get("users", doctor_id) is None:
            store.create("users", doctor_id, {"role": "doctor", "full_name": f"Dr {doctor_id}",
                                              "email": f"{doctor_id}@example.com"})
    store.set("users", patient_id, patient)
    if doctor_id and doctor_link in ("pending", "active"):
        _seed_doctor_link(store, patient_id, doctor_id, doctor_link)
    if caregiver_id:
        if store.get("users", caregiver_id) is None:
            store.create("users", caregiver_id, {"role": "caregiver", "full_name": f"Carer {caregiver_id}",
                                                 "email": f"{caregiver_id}@example.com"})
        store.set("caregiver_links", patient_id, {"patient_id": patient_id, "caregiver_id": caregiver_id,
                                                  "status": link_status, "share_glucose": False})


def _seed_doctor_link(store, patient_id, doctor_id, target):
    latest = latest_link(store, patient_id)
    if latest is not None and latest.doctor_id == doctor_id and latest.status == DoctorLinkStatus.ACTIVE:
        return
    if not (latest is not None and latest.doctor_id == doctor_id and latest.status == DoctorLinkStatus.PENDING):
        request = DoctorPatientLinkRevision(
            patient_id=patient_id, doctor_id=doctor_id, revision=0 if latest is None else latest.revision + 1,
            status=DoctorLinkStatus.PENDING, origin=DoctorLinkOrigin.PATIENT_SELECTION, changed_by_role="patient",
            changed_by_id=patient_id, changed_at=SEEDED_AT)
        latest = append_link(store, latest, request, users_doctor_id=doctor_id)
    if target == "active":
        confirmed = DoctorPatientLinkRevision(
            patient_id=patient_id, doctor_id=doctor_id, revision=latest.revision + 1, status=DoctorLinkStatus.ACTIVE,
            origin=latest.origin, changed_by_role="doctor", changed_by_id=doctor_id, changed_at=SEEDED_AT)
        append_link(store, latest, confirmed, users_doctor_id=doctor_id)


def trusted_team(patient_id, care: CareTeam | None = None, *, doctor_id="doc1", caregiver_id="cg1", active=True):
    """A TrustedCareTeam for `patient_id`, resolved from real stored records. `care` (a CareTeam contract) may describe
    the relationships instead of the keyword arguments."""
    if care is not None:
        doctor_id, caregiver_id, active = care.doctor_id, care.caregiver_id, care.caregiver_link_active
    store = SqliteStore(":memory:")
    try:
        seed_relationships(store, patient_id, doctor_id, caregiver_id, "active" if active else "pending")
        return resolve_care_team(store, patient_id)
    finally:
        close(store)


def close(store) -> None:
    """SqliteStore has no close(); close its connection so tests leave no open databases behind."""
    store._db.close()


def plan_for(state: PlanCycleState, plan_id: str, success_outcome_id: str = "o_post_meal") -> Plan:
    """A valid plan `plan_id` of this patient matching the cycle state's active (or already recorded) plan; its one
    success criterion gets the id `success_outcome_id`."""
    rec = next((r for r in reversed(state.plan_history) if r.plan_id == plan_id), None)
    active = plan_id == state.active_plan_id
    kind = state.active_plan_kind if active else (rec.kind if rec else PlanKind.INITIAL)
    duration = state.active_plan_duration if active else (rec.duration if rec else PlanDuration.SEVEN_DAYS)
    previous = "previous_plan" if kind == PlanKind.ADAPTED_SECOND else None
    data = example_plan(duration, kind=kind, previous_plan_id=previous).model_dump()
    data.update(plan_id=plan_id, patient_id=state.patient_id, cycle_id=state.cycle_id)
    for o in data["expected_outcomes"]:
        if o["used_for_success_evaluation"]:
            o["outcome_id"] = success_outcome_id
    return Plan.model_validate(data)



# ------------------------------------------------------------------------------------------ Step 5a (TEST-ONLY)
# Principals here are issued by the test suite itself. This is NOT user authentication - Stage 5b will issue
# principals from the API's verified session token. No app module may issue principals (guard test).
import sqlite3                                                                     # noqa: E402

from app.gmp import authorization as _ga                                          # noqa: E402
from app.gmp import storage as _gs                                                # noqa: E402
from app.gmp.contracts import cycle as _cycle                                     # noqa: E402
from app.gmp.contracts.trust import _issue_principal                              # noqa: E402

DELIVERY_SERVICE_ID = "svc_gmp_delivery"


def make_principal(principal_id: str, role: str):
    return _issue_principal(principal_id=principal_id, role=role)


def delivery_service():
    return make_principal(DELIVERY_SERVICE_ID, _ga.DELIVERY_SERVICE_ROLE)


def doctor_principal(doctor_id: str):
    return make_principal(doctor_id, _ga.DOCTOR_ROLE)


class AuthorizedTransitions:
    """Test migration helper for Step 5a. Genuine T8 / T9 successors built through the AUTHORIZED entry points (with
    test principals) are remembered with their authorization, keyed by object identity (the object is kept alive, so
    an id is never reused while remembered). install() routes a test module's record_alert_delivery /
    acknowledge_medical_follow_up through them and lets storage.save_cycle_state pick up the remembered authorization
    when the caller passed none. A forged copy (model_copy) is a different object and carries no authorization; tests
    that need an UNauthorized T8 / T9 call app.gmp.contracts.cycle directly."""

    def __init__(self):
        self._issued: dict[int, tuple] = {}

    def remember(self, successor, authorization):
        if authorization is not None:
            self._issued[id(successor)] = (successor, authorization)

    def authorization_for(self, successor):
        entry = self._issued.get(id(successor))
        return entry[1] if entry is not None and entry[0] is successor else None

    def record_alert_delivery(self, state, **kwargs):
        new, sent, authorization = _ga.authorized_alert_delivery(state, principal=delivery_service(), **kwargs)
        self.remember(new, authorization)
        return new, sent

    def acknowledge_medical_follow_up(self, state, *, escalation_id, actor_role, actor_id, care_team, now):
        if actor_role != _ga.DOCTOR_ROLE or type(actor_id) is not str or not actor_id.strip():
            return _cycle.acknowledge_medical_follow_up(state, escalation_id=escalation_id, actor_role=actor_role,
                                                        actor_id=actor_id, care_team=care_team, now=now)
        new, authorization = _ga.authorized_medical_follow_up(state, principal=doctor_principal(actor_id),
                                                              escalation_id=escalation_id, care_team=care_team, now=now)
        self.remember(new, authorization)
        return new

    def install(self, monkeypatch, *modules):
        real = _gs.save_cycle_state

        def save_cycle_state(store, previous, new, **kwargs):
            if "authorization" not in kwargs:
                authorization = self.authorization_for(new)
                if authorization is not None:
                    kwargs["authorization"] = authorization
            return real(store, previous, new, **kwargs)
        monkeypatch.setattr(_gs, "save_cycle_state", save_cycle_state)
        for module in modules:
            monkeypatch.setattr(module, "record_alert_delivery", self.record_alert_delivery)
            monkeypatch.setattr(module, "acknowledge_medical_follow_up", self.acknowledge_medical_follow_up)
        return self


class FailingConnection:
    """Test-only stand-in for SqliteStore._db: forwards everything to the REAL sqlite3 connection and fails on command.
      fail_statement   substring of SQL whose execute() raises before running (one-shot)
      fail_statement_after  substring of SQL that RUNS, then raises (worst case: work left pending)
      fail_commit      "before": raise WITHOUT committing; "after": commit for real, THEN raise (one-shot)
      fail_rollback    rollback() raises
      lie_in_transaction  in_transaction reports True"""

    def __init__(self, real):
        self.real = real
        self.fail_statement = None
        self.fail_statement_after = None
        self.fail_commit = None
        self.fail_rollback = False
        self.lie_in_transaction = False
        self.closed = False

    def execute(self, sql, *args):
        if self.fail_statement is not None and self.fail_statement in sql:
            self.fail_statement = None
            raise sqlite3.OperationalError("injected statement failure")
        result = self.real.execute(sql, *args)
        if self.fail_statement_after is not None and self.fail_statement_after in sql:
            self.fail_statement_after = None
            raise sqlite3.OperationalError("injected failure after the statement ran")
        return result

    def commit(self):
        mode, self.fail_commit = self.fail_commit, None
        if mode == "before":
            raise sqlite3.OperationalError("injected commit failure (nothing committed)")
        self.real.commit()
        if mode == "after":
            raise sqlite3.OperationalError("injected commit failure (reported after the commit)")

    def rollback(self):
        if self.fail_rollback:
            raise sqlite3.OperationalError("injected rollback failure")
        return self.real.rollback()

    @property
    def in_transaction(self):
        return True if self.lie_in_transaction else self.real.in_transaction

    def close(self):
        self.closed = True
        return self.real.close()


def durable_ids(path: str, coll: str) -> set[str]:
    """What is ACTUALLY committed, read through an independent connection."""
    db = sqlite3.connect(path)
    try:
        return {row[0] for row in db.execute("SELECT id FROM docs WHERE coll=?", (coll,))}
    finally:
        db.close()
