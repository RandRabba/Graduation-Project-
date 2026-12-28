"""M2.2 - doctor-patient confirmation (D6; A1-A4; B1, B2; C1-C9).

A patient's selection is a REQUEST; only the doctor's confirmation grants access, and only while the latest link
revision is ACTIVE for exactly users.doctor_id. Covered: the contract and its transition table, append-only storage,
the resolver (fail closed), every flow through the real API, the authorization matrix (pending grants nothing),
concurrency (switch vs confirm, lost appends, half-finished switches), B2 (escalations open before confirmation are
never rewritten; T9 works at once; counts in the confirm response), read-only lists and logging.
"""
import ast
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.accounts import create_user
from app.gmp import storage as gs
from app.gmp import trusted as gt
from app.gmp.contracts.common import Recipient
from app.gmp.contracts.cycle import DeliveryStatus, classify_reading, record_alert_delivery, record_critical_event
from app.gmp.contracts.safety_config import trusted_config
from app.relationships import service as ls
from app.relationships import storage as lst
from app.relationships.contracts import (DoctorLinkOrigin, DoctorLinkStatus, DoctorPatientLinkRevision,
                                         InvalidLinkTransition, validate_link_transition)
from app.security import issue_token
from app.store import CreateNotApplied, StoreUnavailable
from conftest import auth, register

APP = Path(__file__).resolve().parent.parent / "app"
T0 = datetime(2026, 12, 5, 8, 0, tzinfo=timezone.utc)
NOT_FOUND = b'{"detail":"Not Found"}'
CRITICAL_LOW = trusted_config().threshold("glucose_critical_low_mg_dl") - 1
PENDING_KEYS = {"request_ref", "patient_id", "full_name", "origin", "requested_at"}
S = DoctorLinkStatus


# ------------------------------------------------------------------ helpers
def _rows(store):
    with store._lock:
        return store._db.execute("SELECT coll, id, data FROM docs ORDER BY coll, id").fetchall()


def _links(store, pid):
    return [(l.revision, l.status.value, l.doctor_id, l.origin.value, l.changed_by_role)
            for l in lst.link_history(store, pid)]


def _doctor(store, name):
    user = create_user(store, role="doctor", full_name=f"Dr {name}", email=f"{name}@clinic.example",
                       password="secret123", specialty="Endocrinology")
    return user["id"], {"Authorization": f"Bearer {issue_token(user)}"}


def _patient(client, name):
    s = register(client, f"{name}@example.com", name=f"Patient {name}")
    return s["user"]["id"], auth(s)


def _select(client, headers, doctor_id):
    return client.put("/patients/me/doctor", json={"doctor_id": doctor_id}, headers=headers)


def _doctor_of(store, pid):
    return gt.resolve_care_team(store, pid).doctor_id


_rid = iter(range(10 ** 9))


def _t6(store, pid):
    state = gs.get_or_create_cycle_state(store, pid, T0)
    a = classify_reading(reading_id=f"r{next(_rid)}", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    new, _ = record_critical_event(state, assessment=a, care_team=gt.resolve_care_team(store, pid), now=T0)
    return gs.save_cycle_state(store, state, new)


def _t9_url(pid, eid):
    return f"/gmp/patients/{pid}/escalations/{eid}/follow-up"


@pytest.fixture
def world(store, client):
    class W:
        pass
    w = W()
    w.store, w.client = store, client
    w.doc_a, w.h_a = _doctor(store, "a")
    w.doc_b, w.h_b = _doctor(store, "b")
    w.pid, w.h_p = _patient(client, "pat")
    return w


def rev(status, *, previous=None, doctor="docD", patient="patP", origin=None, role=None, revision=None):
    role = role or ("patient" if status == S.PENDING else "doctor")
    origin = origin or (previous.origin if previous is not None and status != S.PENDING
                        else DoctorLinkOrigin.PATIENT_SELECTION)
    return DoctorPatientLinkRevision(
        patient_id=patient, doctor_id=doctor, status=status, origin=origin, changed_by_role=role,
        changed_by_id=patient if role == "patient" else doctor, changed_at=T0,
        revision=(0 if previous is None else previous.revision + 1) if revision is None else revision)


# ================================================================== contract and transitions
@pytest.mark.parametrize("fields,match", [
    ({"status": "active", "changed_by_role": "patient", "changed_by_id": "patP"}, "cannot be written by the patient"),
    ({"status": "declined", "changed_by_role": "patient", "changed_by_id": "patP"}, "cannot be written by the patient"),
    ({"status": "pending", "changed_by_role": "doctor", "changed_by_id": "docD"}, "cannot be written by the doctor"),
    ({"changed_by_id": "someone"}, "changed_by_id must be"),
    ({"doctor_id": "patP", "changed_by_id": "patP"}, "own doctor"),
    ({"status": "pending", "origin": "legacy_selection", "changed_by_role": "patient", "changed_by_id": "patP"},
     "always a patient selection"),
    ({"contract_version": "9.9.9"}, "contract_version"),
    ({"revision": -1}, "greater than or equal"),
    ({"patient_id": "   ", "changed_by_id": "   "}, "non-blank"),
    ({"extra": 1}, "Extra inputs"),
    ({"changed_at": "2026-12-05T08:00:00"}, "timezone"),
])
def test_the_contract_rejects_invalid_revisions(fields, match):
    base = dict(patient_id="patP", doctor_id="docD", revision=0, status="active", origin="legacy_selection",
                changed_by_role="doctor", changed_by_id="docD", changed_at=T0)
    with pytest.raises(ValidationError, match=match):
        DoctorPatientLinkRevision(**{**base, **fields})


def test_a_revision_is_immutable():
    r = rev(S.PENDING)
    with pytest.raises(ValidationError):
        r.status = S.ACTIVE


_P = rev(S.PENDING)
_A = rev(S.ACTIVE, previous=_P)
_DECL = rev(S.DECLINED, previous=_P)
_END = rev(S.ENDED, previous=_A, role="patient")


@pytest.mark.parametrize("previous,new,users", [
    (None, rev(S.PENDING), "docD"),
    (None, rev(S.ACTIVE, origin=DoctorLinkOrigin.LEGACY_SELECTION), "docD"),
    (None, rev(S.DECLINED, origin=DoctorLinkOrigin.LEGACY_SELECTION), "docD"),
    (None, rev(S.ENDED, origin=DoctorLinkOrigin.LEGACY_SELECTION, role="patient"), "docD"),
    (_P, rev(S.ACTIVE, previous=_P), "docD"),
    (_P, rev(S.DECLINED, previous=_P), "docD"),
    (_P, rev(S.ENDED, previous=_P, role="patient"), "docD"),
    (_A, rev(S.ENDED, previous=_A, role="doctor"), "docD"),
    (_A, rev(S.ENDED, previous=_A, role="patient"), "docD"),
    (_A, rev(S.PENDING, previous=_A, doctor="docE"), "docE"),                       # switch
    (_DECL, rev(S.PENDING, previous=_DECL), "docD"),                                 # C5: ask again after a decline
    (_END, rev(S.PENDING, previous=_END), "docD"),
    # M2.2 correction (E3): the request is written BEFORE users.doctor_id changes - pending only
    (None, rev(S.PENDING), None),                                                    # first-ever selection
    (_A, rev(S.PENDING, previous=_A, doctor="docE"), "docD"),                       # switch, users not yet updated
    (_DECL, rev(S.PENDING, previous=_DECL), "docX"),
    (_A, rev(S.PENDING, previous=_A), "docE"),                                      # E5: stale confirmation
], ids=["request", "legacy_confirm", "legacy_decline", "legacy_withdraw", "confirm", "decline", "withdraw",
        "doctor_ends", "patient_ends", "switch", "re_request_after_decline", "re_request_after_end",
        "request_before_first_selection", "request_before_switching_users", "request_after_decline_before_users",
        "stale_confirmation_needs_a_new_request"])
def test_permitted_transitions(previous, new, users):
    validate_link_transition(previous, new, users_doctor_id=users)


@pytest.mark.parametrize("previous,new,users,match", [
    (None, rev(S.ACTIVE), "docD", "legacy request"),
    (None, rev(S.ENDED, origin=DoctorLinkOrigin.LEGACY_SELECTION), "docD", "only the patient"),
    (_P, rev(S.PENDING, previous=_P), "docD", "already has a pending"),
    (_P, rev(S.PENDING, previous=_P), "docE", "already has a pending"),             # never a duplicate request
    (_A, rev(S.PENDING, previous=_A), "docD", "already has an active relationship"),
    # requirement 1: ONLY pending is relaxed - every answer / ending keeps the users.doctor_id check
    (None, rev(S.ACTIVE, origin=DoctorLinkOrigin.LEGACY_SELECTION), "docE", "users.doctor_id"),
    (None, rev(S.DECLINED, origin=DoctorLinkOrigin.LEGACY_SELECTION), None, "users.doctor_id"),
    (_P, rev(S.DECLINED, previous=_P), "docE", "users.doctor_id"),
    (_P, rev(S.ENDED, previous=_P, role="patient"), "docE", "users.doctor_id"),
    (_A, rev(S.ENDED, previous=_A, role="doctor"), "docE", "users.doctor_id"),
    (None, rev(S.ENDED, origin=DoctorLinkOrigin.LEGACY_SELECTION, role="patient"), "docE", "users.doctor_id"),
    (_P, rev(S.ACTIVE, previous=_P, doctor="docE"), "docE", "only a pending request for this doctor"),
    (_DECL, rev(S.ACTIVE, previous=_DECL), "docD", "only a pending request"),
    (_A, rev(S.ACTIVE, previous=_A), "docD", "only a pending request"),
    (_P, rev(S.ENDED, previous=_P, role="doctor"), "docD", "only an active relationship"),
    (_DECL, rev(S.ENDED, previous=_DECL, role="patient"), "docD", "pending request or an active"),
    (_P, rev(S.ACTIVE, previous=_P, revision=_P.revision + 2), "docD", "revision: must be"),
    (_P, rev(S.ACTIVE, previous=_P, revision=_P.revision), "docD", "revision: must be"),
    (_P, rev(S.ACTIVE, previous=_P), "docE", "users.doctor_id"),
    (_P, rev(S.ACTIVE, previous=_P), None, "users.doctor_id"),
    (_P, rev(S.ACTIVE, previous=_P, patient="patQ"), "docD", "same patient"),
    (_P, rev(S.ACTIVE, previous=_P, origin=DoctorLinkOrigin.LEGACY_SELECTION), "docD", "keeps the origin"),
])
def test_forbidden_transitions(previous, new, users, match):
    with pytest.raises(InvalidLinkTransition, match=match):
        validate_link_transition(previous, new, users_doctor_id=users)


# ================================================================== storage: append-only
def test_two_writers_of_the_same_revision_exactly_one_wins(store):
    store.set("users", "patP", {"role": "patient", "doctor_id": "docD"})
    first = lst.append_link(store, None, rev(S.PENDING), users_doctor_id="docD")
    with pytest.raises(lst.LinkRevisionConflict):
        lst.append_link(store, None, rev(S.PENDING), users_doctor_id="docD")
    assert lst.link_history(store, "patP") == [first]


@pytest.mark.parametrize("corrupt", [
    lambda d: {**d, "contract_version": "2.0.0"}, lambda d: {**d, "status": "approved"},
    lambda d: {**d, "changed_by_role": "patient", "changed_by_id": "patP"}, lambda d: {**d, "unknown": 1},
])
def test_unreadable_records_are_errors_never_guesses(store, corrupt):
    doc = corrupt(lst._payload(rev(S.ACTIVE, origin=DoctorLinkOrigin.LEGACY_SELECTION)))
    store.create(lst.LINKS, lst.link_doc_id("patP", 0), doc)
    with pytest.raises(lst.LinkRecordError):
        lst.latest_link(store, "patP")


def test_a_record_stored_under_another_id_is_rejected(store):
    store.create(lst.LINKS, "patP_00000007", lst._payload(rev(S.ACTIVE, origin=DoctorLinkOrigin.LEGACY_SELECTION)))
    with pytest.raises(lst.LinkRecordError, match="id"):
        lst.latest_link(store, "patP")


def _module_sources():
    return {p.relative_to(APP).as_posix(): p.read_text(encoding="utf-8") for p in APP.rglob("*.py")}


def _uses_collection_name(source: str) -> bool:
    """The collection name used as a VALUE (a string constant that is not a docstring)."""
    tree = ast.parse(source)
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body
                  and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return any(isinstance(n, ast.Constant) and n.value == lst.LINKS and id(n) not in docstrings
               for n in ast.walk(tree))


def test_only_the_link_storage_module_writes_links_and_only_by_create():
    sources = _module_sources()
    assert [m for m, s in sources.items() if _uses_collection_name(s)] == ["relationships/storage.py"]
    importers = sorted(m for m, s in sources.items() if "append_link" in s and m != "relationships/storage.py")
    assert importers == ["relationships/service.py"]
    tree = ast.parse(sources["relationships/storage.py"])
    calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "store"}
    assert calls == {"create", "query"}                                  # never set / update / delete


def test_the_relationship_code_never_writes_users():
    for name in ("relationships/service.py", "relationships/storage.py", "routers/doctor_links.py"):
        tree = ast.parse(_module_sources()[name])
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in (
                    "set", "update", "delete", "create") and n.args:
                first = n.args[0]
                assert not (isinstance(first, ast.Constant) and first.value == "users"), name
                assert not (isinstance(first, ast.Name) and first.id == "USERS"), name


# ================================================================== the resolver (fail closed)
@pytest.mark.parametrize("setup,confirmed", [
    ("legacy", False), ("pending", False), ("declined", False), ("ended", False), ("switched", False),
    ("active", True),
])
def test_the_doctor_counts_only_when_confirmed(store, setup, confirmed):
    store.create("users", "docD", {"role": "doctor", "full_name": "Dr D", "email": "d@x"})
    store.create("users", "docE", {"role": "doctor", "full_name": "Dr E", "email": "e@x"})
    store.set("users", "patP", {"role": "patient", "full_name": "P", "email": "p@x", "doctor_id": "docD"})
    if setup != "legacy":
        p = lst.append_link(store, None, rev(S.PENDING), users_doctor_id="docD")
        if setup in ("active", "ended", "switched"):
            a = lst.append_link(store, p, rev(S.ACTIVE, previous=p), users_doctor_id="docD")
            if setup == "ended":
                lst.append_link(store, a, rev(S.ENDED, previous=a, role="patient"), users_doctor_id="docD")
            if setup == "switched":
                store.update("users", "patP", {"doctor_id": "docE"})      # users switched, no request yet
        if setup == "declined":
            lst.append_link(store, p, rev(S.DECLINED, previous=p), users_doctor_id="docD")
    team = gt.resolve_care_team(store, "patP")
    assert (team.doctor_id is not None) is confirmed
    if not confirmed:
        assert team.doctor_id is None and any("has not confirmed" in x for x in team.problems)


def test_an_unreadable_link_record_is_no_doctor(store):
    store.create("users", "docD", {"role": "doctor", "full_name": "Dr D", "email": "d@x"})
    store.set("users", "patP", {"role": "patient", "doctor_id": "docD"})
    store.create(lst.LINKS, lst.link_doc_id("patP", 0),
                 {**lst._payload(rev(S.ACTIVE, origin=DoctorLinkOrigin.LEGACY_SELECTION)), "contract_version": "9"})
    team = gt.resolve_care_team(store, "patP")
    assert team.doctor_id is None and any("cannot be verified" in x for x in team.problems)


def test_a_store_outage_is_never_turned_into_no_doctor(store):
    store.create("users", "docD", {"role": "doctor", "full_name": "Dr D", "email": "d@x"})
    store.set("users", "patP", {"role": "patient", "doctor_id": "docD"})
    real = store.query

    def failing(coll, *a, **k):
        if coll == lst.LINKS:
            raise StoreUnavailable("down")
        return real(coll, *a, **k)
    store.query = failing
    with pytest.raises(StoreUnavailable):
        gt.resolve_care_team(store, "patP")


def test_the_existing_account_checks_still_come_first(store):
    store.set("users", "patP", {"role": "patient", "doctor_id": "ghost"})
    team = gt.resolve_care_team(store, "patP")
    assert any("not a doctor account" in x for x in team.problems)
    assert not any("has not confirmed" in x for x in team.problems)


# ================================================================== flows through the API
def test_a_legacy_selection_is_a_request_and_never_access(world):
    w = world
    w.store.update("users", w.pid, {"doctor_id": w.doc_a})                 # selected before M2.2: no link
    users_before = w.store.get("users", w.pid)
    assert _doctor_of(w.store, w.pid) is None
    assert w.client.get("/patients/me/doctor-link", headers=w.h_p).json() == {
        "doctor": {"id": w.doc_a, "role": "doctor", "full_name": "Dr a", "email": "a@clinic.example",
                   "specialty": "Endocrinology"},
        "status": "awaiting_confirmation", "origin": "legacy_selection", "requested_at": None, "responded_at": None}
    reqs = w.client.get("/doctor/patient-requests", headers=w.h_a).json()
    assert reqs == [{"request_ref": f"legacy:{w.pid}", "patient_id": w.pid, "full_name": "Patient pat",
                     "origin": "legacy_selection", "requested_at": None}]
    assert w.client.get("/doctor/patient-requests", headers=w.h_b).json() == []
    r = w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    assert r.status_code == 200 and r.json() == {"patient_id": w.pid, "status": "active", "revision": 0,
                                                 "origin": "legacy_selection", "open_escalations": 0,
                                                 "undelivered_to_doctor": 0, "changed": True}
    assert _links(w.store, w.pid) == [(0, "active", w.doc_a, "legacy_selection", "doctor")]
    assert _doctor_of(w.store, w.pid) == w.doc_a
    assert w.store.get("users", w.pid) == users_before                     # users never rewritten
    assert w.client.get("/doctor/patient-requests", headers=w.h_a).json() == []


def test_a_new_selection_waits_for_the_doctor(world):
    w = world
    r = _select(w.client, w.h_p, w.doc_a)
    assert r.status_code == 200 and set(r.json()) == {"user", "doctor", "conversation"}   # response unchanged
    assert _links(w.store, w.pid) == [(0, "pending", w.doc_a, "patient_selection", "patient")]
    assert _doctor_of(w.store, w.pid) is None
    view = w.client.get("/patients/me/doctor-link", headers=w.h_p).json()
    assert view["status"] == "pending" and view["requested_at"] and view["responded_at"] is None
    reqs = w.client.get("/doctor/patient-requests", headers=w.h_a).json()
    assert len(reqs) == 1 and set(reqs[0]) == PENDING_KEYS and "email" not in json.dumps(reqs)
    assert reqs[0]["request_ref"] == f"pending:{w.pid}:0" and reqs[0]["origin"] == "patient_selection"
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a).json()["revision"] == 1
    view = w.client.get("/patients/me/doctor-link", headers=w.h_p).json()
    assert view["status"] == "active" and view["requested_at"] and view["responded_at"]
    mine = w.client.get("/doctor/patients", headers=w.h_a).json()
    assert len(mine) == 1 and set(mine[0]) == {"patient_id", "full_name", "confirmed_at"}
    assert _doctor_of(w.store, w.pid) == w.doc_a


def test_repeated_selection_and_confirmation_write_nothing(world):
    w = world
    _select(w.client, w.h_p, w.doc_a)
    before = _rows(w.store)
    assert _select(w.client, w.h_p, w.doc_a).status_code == 200                 # still pending: nothing written
    assert [r for r in _rows(w.store) if r[0] == lst.LINKS] == [r for r in before if r[0] == lst.LINKS]
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    links = _links(w.store, w.pid)
    assert _select(w.client, w.h_p, w.doc_a).status_code == 200                 # active is never reset to pending
    again = w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a).json()
    assert again["changed"] is False and again["revision"] == 1 and _links(w.store, w.pid) == links
    assert _doctor_of(w.store, w.pid) == w.doc_a


def test_decline_then_the_patient_may_ask_again(world):
    w = world
    _select(w.client, w.h_p, w.doc_a)
    r = w.client.post(f"/doctor/patients/{w.pid}/decline", headers=w.h_a)
    assert r.json() == {"patient_id": w.pid, "status": "declined", "revision": 1}
    assert w.client.get("/patients/me/doctor-link", headers=w.h_p).json()["status"] == "declined"
    for action in ("confirm", "decline", "end"):
        assert w.client.post(f"/doctor/patients/{w.pid}/{action}", headers=w.h_a).content == NOT_FOUND
    _select(w.client, w.h_p, w.doc_a)                                             # C5
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a).status_code == 200
    assert [x[1] for x in _links(w.store, w.pid)] == ["pending", "declined", "pending", "active"]


def test_the_doctor_ends_the_relationship(world):
    w = world
    _select(w.client, w.h_p, w.doc_a)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    s = _t6(w.store, w.pid)
    r = w.client.post(f"/doctor/patients/{w.pid}/end", headers=w.h_a)
    assert r.json() == {"patient_id": w.pid, "status": "ended", "revision": 2}
    assert w.client.post(_t9_url(w.pid, s.open_escalations[0].escalation_id), headers=w.h_a).content == NOT_FOUND
    assert w.client.get("/doctor/patients", headers=w.h_a).json() == []
    assert w.client.post(f"/doctor/patients/{w.pid}/end", headers=w.h_a).content == NOT_FOUND


@pytest.mark.parametrize("setup", ["active", "pending", "legacy"])
def test_the_patient_removes_the_doctor_without_rewriting_users(world, setup):
    w = world
    if setup == "legacy":
        w.store.update("users", w.pid, {"doctor_id": w.doc_a})
    else:
        _select(w.client, w.h_p, w.doc_a)
        if setup == "active":
            w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    users_before = w.store.get("users", w.pid)
    assert w.client.delete("/patients/me/doctor", headers=w.h_p).status_code == 204
    assert _links(w.store, w.pid)[-1][1:] == ("ended", w.doc_a,
                                              "legacy_selection" if setup == "legacy" else "patient_selection",
                                              "patient")
    assert w.store.get("users", w.pid) == users_before                     # A3
    assert _doctor_of(w.store, w.pid) is None
    before = _rows(w.store)
    assert w.client.delete("/patients/me/doctor", headers=w.h_p).status_code == 204   # idempotent
    assert _rows(w.store) == before
    assert w.client.get("/doctor/patient-requests", headers=w.h_a).json() == []


def test_removing_without_any_doctor_writes_nothing(world):
    before = _rows(world.store)
    assert world.client.delete("/patients/me/doctor", headers=world.h_p).status_code == 204
    assert _rows(world.store) == before
    assert world.client.get("/patients/me/doctor-link", headers=world.h_p).json()["status"] == "none"


def test_switching_revokes_the_previous_doctor_immediately(world):
    w = world
    _select(w.client, w.h_p, w.doc_a)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    esc = _t6(w.store, w.pid).open_escalations[0].escalation_id
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200
    assert _doctor_of(w.store, w.pid) is None
    for headers in (w.h_a, w.h_b):
        assert w.client.post(_t9_url(w.pid, esc), headers=headers).content == NOT_FOUND
    assert w.client.get("/doctor/patients", headers=w.h_a).json() == []
    assert w.client.post(f"/doctor/patients/{w.pid}/end", headers=w.h_a).content == NOT_FOUND
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a).content == NOT_FOUND
    assert w.client.get("/doctor/patient-requests", headers=w.h_a).json() == []
    assert [r["patient_id"] for r in w.client.get("/doctor/patient-requests", headers=w.h_b).json()] == [w.pid]
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b).status_code == 200
    assert w.client.post(_t9_url(w.pid, esc), headers=w.h_a).content == NOT_FOUND
    assert w.client.post(_t9_url(w.pid, esc), headers=w.h_b).status_code == 200


def test_a_half_finished_switch_gives_nobody_access(world):
    """users.doctor_id changed but no request recorded (e.g. the link write failed): fail closed."""
    w = world
    _select(w.client, w.h_p, w.doc_a)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    w.store.update("users", w.pid, {"doctor_id": w.doc_b})
    assert _doctor_of(w.store, w.pid) is None
    assert w.client.get("/patients/me/doctor-link", headers=w.h_p).json()["status"] == "selection_incomplete"
    for h in (w.h_a, w.h_b):
        assert w.client.get("/doctor/patient-requests", headers=h).json() == []
        assert w.client.get("/doctor/patients", headers=h).json() == []
        assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=h).content == NOT_FOUND
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200                   # selecting again repairs it
    assert w.client.get("/patients/me/doctor-link", headers=w.h_p).json()["status"] == "pending"


def test_a_pending_request_disappears_when_the_patient_switches_away(world):
    """Pending for A, then users.doctor_id moves to B before any new request is recorded: A must not see (or be able
    to answer) a request from a patient who no longer selects them."""
    w = world
    _select(w.client, w.h_p, w.doc_a)
    w.store.update("users", w.pid, {"doctor_id": w.doc_b})
    assert w.client.get("/doctor/patient-requests", headers=w.h_a).json() == []
    assert w.client.get("/doctor/patient-requests", headers=w.h_b).json() == []
    for action in ("confirm", "decline"):
        assert w.client.post(f"/doctor/patients/{w.pid}/{action}", headers=w.h_a).content == NOT_FOUND
    assert _doctor_of(w.store, w.pid) is None


@pytest.mark.parametrize("pid", ["p" * 129, "p\x01x", "p\x7fx"])
def test_the_path_rules_apply_even_to_a_real_stored_patient(world, pid):
    """A stored patient whose id breaks the path rules (1-128 characters, no control characters) and who selected
    this doctor still gets the shared 404: the path check runs before any lookup."""
    w = world
    w.store.set("users", pid, {"role": "patient", "full_name": "Edge", "email": "edge@example.com",
                               "doctor_id": w.doc_a})
    encoded = pid.replace("\x01", "%01").replace("\x7f", "%7F")
    for action in ("confirm", "decline", "end"):
        r = w.client.post(f"/doctor/patients/{encoded}/{action}", headers=w.h_a)
        assert (r.status_code, r.content) == (404, NOT_FOUND)
    assert lst.link_history(w.store, pid) == [] and _doctor_of(w.store, pid) is None


# ================================================================== authorization matrix
@pytest.mark.parametrize("state", ["legacy", "pending", "declined", "ended", "switched", "other_doctor"])
def test_an_unconfirmed_relationship_grants_nothing(world, state):
    w = world
    if state == "legacy":
        w.store.update("users", w.pid, {"doctor_id": w.doc_a})
    else:
        _select(w.client, w.h_p, w.doc_b if state == "other_doctor" else w.doc_a)
        if state == "declined":
            w.client.post(f"/doctor/patients/{w.pid}/decline", headers=w.h_a)
        if state in ("ended", "switched"):
            w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
            if state == "ended":
                w.client.delete("/patients/me/doctor", headers=w.h_p)
            else:
                _select(w.client, w.h_p, w.doc_b)
        if state == "other_doctor":
            w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b)
    esc = _t6(w.store, w.pid).open_escalations[0].escalation_id
    before = _rows(w.store)
    assert w.client.post(_t9_url(w.pid, esc), headers=w.h_a).content == NOT_FOUND
    assert w.client.post(f"/doctor/patients/{w.pid}/end", headers=w.h_a).content == NOT_FOUND
    assert w.pid not in json.dumps(w.client.get("/doctor/patients", headers=w.h_a).json())
    assert _rows(w.store) == before
    assert gt.resolve_care_team(w.store, w.pid).doctor_id != w.doc_a


ROUTES = [("get", "/patients/me/doctor-link"), ("delete", "/patients/me/doctor"),
          ("get", "/doctor/patient-requests"), ("post", "/doctor/patients/{pid}/confirm"),
          ("post", "/doctor/patients/{pid}/decline"), ("post", "/doctor/patients/{pid}/end"),
          ("get", "/doctor/patients")]


def test_logins_and_roles(world, caregiver):
    w = world
    for method, path in ROUTES:
        url = path.format(pid=w.pid)
        assert getattr(w.client, method)(url).status_code == 401
        assert getattr(w.client, method)(url, headers={"Authorization": "Bearer junk"}).status_code == 401
        assert getattr(w.client, method)(url, headers=auth(caregiver)).status_code == 403          # D7
        wrong = w.h_a if path.startswith("/patients") else w.h_p
        assert getattr(w.client, method)(url, headers=wrong).status_code == 403


def test_one_identical_404_for_every_not_found_case(world):
    w = world
    _select(w.client, w.h_p, w.doc_a)
    other, _ = _patient(w.client, "other")
    bodies = {
        "unknown patient": w.client.post("/doctor/patients/nobody/confirm", headers=w.h_a),
        "another doctor's request": w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b),
        "no request": w.client.post(f"/doctor/patients/{other}/decline", headers=w.h_a),
        "a doctor id as patient": w.client.post(f"/doctor/patients/{w.doc_a}/confirm", headers=w.h_b),
        "too long": w.client.post(f"/doctor/patients/{'p' * 129}/confirm", headers=w.h_a),
        "control character": w.client.post("/doctor/patients/p%01x/confirm", headers=w.h_a),
        "nothing to end": w.client.post(f"/doctor/patients/{w.pid}/end", headers=w.h_a),
    }
    for why, r in bodies.items():
        assert (r.status_code, r.content) == (404, NOT_FOUND), why
    assert _links(w.store, w.pid) == [(0, "pending", w.doc_a, "patient_selection", "patient")]


def test_request_values_never_choose_the_actor(world):
    w = world
    _select(w.client, w.h_p, w.doc_a)
    spoof = {"doctor_id": w.doc_a, "changed_by_id": w.doc_a, "patient_id": w.pid}
    r = w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b, json=spoof, params=spoof)
    assert r.content == NOT_FOUND and _doctor_of(w.store, w.pid) is None
    r = w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a, json={"x": 1}, params={"y": "z"})
    assert r.status_code == 200 and _links(w.store, w.pid)[-1][4] == "doctor"


def test_the_lists_only_read(world):
    w = world
    _select(w.client, w.h_p, w.doc_a)
    before = _rows(w.store)
    w.client.get("/doctor/patient-requests", headers=w.h_a)
    w.client.get("/doctor/patients", headers=w.h_a)
    w.client.get("/patients/me/doctor-link", headers=w.h_p)
    assert _rows(w.store) == before


# ================================================================== concurrency
def _intercept_append(monkeypatch, before_real):
    """Wrap the service's append: `before_real(call_no)` runs before the real append of call `call_no`."""
    real, calls = ls.append_link, []

    def wrapped(store, previous, new, **kw):
        calls.append(new)
        before_real(len(calls))
        return real(store, previous, new, **kw)
    monkeypatch.setattr(ls, "append_link", wrapped)
    return calls


def test_a_switch_that_lands_while_the_old_doctor_confirms_wins(world, monkeypatch):
    """A reads (users = A, pending A), then the patient switches to B before A's write: A's write loses, the retry
    sees the switch, and A gets the same 404. A never gains access."""
    w = world
    _select(w.client, w.h_p, w.doc_a)

    def switch(n):
        if n == 1:
            w.store.update("users", w.pid, {"doctor_id": w.doc_b})
            lst.append_link(w.store, lst.latest_link(w.store, w.pid),
                            rev(S.PENDING, previous=lst.latest_link(w.store, w.pid), doctor=w.doc_b, patient=w.pid),
                            users_doctor_id=w.doc_b)
    _intercept_append(monkeypatch, switch)
    r = w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    assert r.content == NOT_FOUND
    assert [x[1:3] for x in _links(w.store, w.pid)] == [("pending", w.doc_a), ("pending", w.doc_b)]
    assert _doctor_of(w.store, w.pid) is None


def test_a_confirmation_that_lands_after_the_switch_began_still_gives_nobody_access(world, monkeypatch):
    """The patient's users update lands between A's checks and A's write; A's write succeeds but users and links now
    disagree, so the resolver grants nobody; the patient's own request then revokes A for good."""
    w = world
    _select(w.client, w.h_p, w.doc_a)
    _intercept_append(monkeypatch, lambda n: n == 1 and w.store.update("users", w.pid, {"doctor_id": w.doc_b}))
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a).status_code == 200
    monkeypatch.undo()
    assert _doctor_of(w.store, w.pid) is None
    assert w.client.get("/doctor/patients", headers=w.h_a).json() == []
    assert w.client.get("/patients/me/doctor-link", headers=w.h_p).json()["status"] == "selection_incomplete"
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200
    assert _links(w.store, w.pid)[-1][1:3] == ("pending", w.doc_b) and _doctor_of(w.store, w.pid) is None


def test_two_confirmations_write_once(world, monkeypatch):
    w = world
    _select(w.client, w.h_p, w.doc_a)

    def other_confirms_first(n):
        if n == 1:
            latest = lst.latest_link(w.store, w.pid)
            lst.append_link(w.store, latest, rev(S.ACTIVE, previous=latest, doctor=w.doc_a, patient=w.pid),
                            users_doctor_id=w.doc_a)
    _intercept_append(monkeypatch, other_confirms_first)
    r = w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a).json()
    assert r["changed"] is False and r["revision"] == 1
    assert [x[1] for x in _links(w.store, w.pid)] == ["pending", "active"]


def test_losing_twice_is_409_and_writes_nothing(world, monkeypatch):
    w = world
    w.store.update("users", w.pid, {"doctor_id": w.doc_a})

    def always_lose(*a, **k):
        raise lst.LinkRevisionConflict("lost")
    monkeypatch.setattr(ls, "append_link", always_lose)
    before = _rows(w.store)
    for r in (w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a),
              w.client.post(f"/doctor/patients/{w.pid}/decline", headers=w.h_a),
              w.client.delete("/patients/me/doctor", headers=w.h_p)):
        assert r.status_code == 409 and r.json() == {"code": "revision_conflict"}
    assert _rows(w.store) == before
    r = _select(w.client, w.h_p, w.doc_b)
    assert r.status_code == 409 and r.json() == {"code": "revision_conflict"}
    assert _doctor_of(w.store, w.pid) is None


# ================================================================== M2.2 correction: request first, then selection
def _lenient():
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app, raise_server_exceptions=False)          # store failures stay 500 (E8)


def _failing_request_write(monkeypatch):
    def broken(*a, **k):
        raise CreateNotApplied("statement failed")
    monkeypatch.setattr(ls, "append_link", broken)


def _failing_selection_update(monkeypatch, store):
    """users.doctor_id cannot be written (the step after the request)."""
    from app.store import StoreWriteNotApplied
    real = store.update

    def update(coll, doc_id, fields):
        if coll == "users" and "doctor_id" in fields:
            raise StoreWriteNotApplied("statement failed")
        return real(coll, doc_id, fields)
    monkeypatch.setattr(store, "update", update)


def _status(w):
    r = w.client.get("/patients/me/doctor-link", headers=w.h_p)
    assert r.status_code == 200
    return r.json()["status"]


def _confirm_directly(w, doctor_id):
    """A doctor's confirmation through the service (used while a request is paused inside another request)."""
    try:
        ls.confirm(w.store, w.store.get("users", doctor_id), w.pid, T0)
        return 200
    except ls.LinkNotFound:
        return 404


def test_a_failed_request_write_changes_nothing(world, monkeypatch):
    """Confirmed A; switching to B fails at step 1 (the request): nothing changed - A stays confirmed and selected."""
    w = world
    _select(w.client, w.h_p, w.doc_a)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    before = _rows(w.store)
    _failing_request_write(monkeypatch)
    assert _select(_lenient(), w.h_p, w.doc_b).status_code == 500
    monkeypatch.undo()
    assert [r for r in _rows(w.store) if r[0] != "conversations"] == [r for r in before if r[0] != "conversations"]
    assert w.store.get("users", w.pid)["doctor_id"] == w.doc_a and _status(w) == "active"
    assert _doctor_of(w.store, w.pid) == w.doc_a                          # the switch never happened


def test_a_failed_selection_update_is_incomplete_and_grants_nobody(world, monkeypatch):
    """Confirmed A; switching to B fails at step 2 (users): the request for B exists, A is revoked, nobody has access,
    B can neither see nor confirm the incomplete request."""
    w = world
    _select(w.client, w.h_p, w.doc_a)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    esc = _t6(w.store, w.pid).open_escalations[0].escalation_id
    _failing_selection_update(monkeypatch, w.store)
    assert _select(_lenient(), w.h_p, w.doc_b).status_code == 500
    monkeypatch.undo()
    assert _links(w.store, w.pid)[-1][1:3] == ("pending", w.doc_b)
    assert w.store.get("users", w.pid)["doctor_id"] == w.doc_a
    assert _status(w) == "selection_incomplete" and _doctor_of(w.store, w.pid) is None
    for h in (w.h_a, w.h_b):
        assert w.client.get("/doctor/patient-requests", headers=h).json() == []
        assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=h).content == NOT_FOUND
        assert w.client.post(_t9_url(w.pid, esc), headers=h).content == NOT_FOUND
    assert w.client.post(f"/doctor/patients/{w.pid}/end", headers=w.h_a).content == NOT_FOUND


def test_recovering_an_incomplete_selection_writes_no_duplicate(world, monkeypatch):
    w = world
    _select(w.client, w.h_p, w.doc_a)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    _failing_selection_update(monkeypatch, w.store)
    _select(_lenient(), w.h_p, w.doc_b)
    monkeypatch.undo()
    links = _links(w.store, w.pid)
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200
    assert _links(w.store, w.pid) == links                                # the existing request is reused
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200 and _links(w.store, w.pid) == links
    assert _status(w) == "pending" and _doctor_of(w.store, w.pid) is None
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a).content == NOT_FOUND
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b).status_code == 200
    assert _doctor_of(w.store, w.pid) == w.doc_b


def test_a_first_selection_whose_request_write_fails_leaves_nothing(world, monkeypatch):
    w = world
    _failing_request_write(monkeypatch)
    assert _select(_lenient(), w.h_p, w.doc_b).status_code == 500
    monkeypatch.undo()
    assert _links(w.store, w.pid) == [] and "doctor_id" not in w.store.get("users", w.pid)
    assert _status(w) == "none" and _doctor_of(w.store, w.pid) is None
    assert w.client.get("/doctor/patient-requests", headers=w.h_b).json() == []


def test_a_first_selection_whose_user_update_fails_is_not_legacy(world, monkeypatch):
    """F-B: the failed first selection leaves a request record, so it can never look like a legacy selection."""
    w = world
    _failing_selection_update(monkeypatch, w.store)
    assert _select(_lenient(), w.h_p, w.doc_b).status_code == 500
    monkeypatch.undo()
    assert _links(w.store, w.pid) == [(0, "pending", w.doc_b, "patient_selection", "patient")]
    assert "doctor_id" not in w.store.get("users", w.pid)
    assert _status(w) == "selection_incomplete"                           # not awaiting_confirmation
    assert w.client.get("/doctor/patient-requests", headers=w.h_b).json() == []          # not a legacy request
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b).content == NOT_FOUND
    assert _doctor_of(w.store, w.pid) is None
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200           # recovery: same request, now complete
    assert _links(w.store, w.pid) == [(0, "pending", w.doc_b, "patient_selection", "patient")]
    reqs = w.client.get("/doctor/patient-requests", headers=w.h_b).json()
    assert [(r["origin"], r["requested_at"] is not None) for r in reqs] == [("patient_selection", True)]


@pytest.mark.parametrize("ended_by", ["doctor_declined", "patient_ended"])
def test_a_failed_reselection_after_a_decline_or_end_changes_nothing(world, monkeypatch, ended_by):
    """F-C: the re-selection fails at step 1, so no half state exists and the old status is the true status."""
    w = world
    _select(w.client, w.h_p, w.doc_b)
    if ended_by == "doctor_declined":
        w.client.post(f"/doctor/patients/{w.pid}/decline", headers=w.h_b)
    else:
        w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b)
        w.client.delete("/patients/me/doctor", headers=w.h_p)
    status, links = _status(w), _links(w.store, w.pid)
    _failing_request_write(monkeypatch)
    assert _select(_lenient(), w.h_p, w.doc_b).status_code == 500
    monkeypatch.undo()
    assert _status(w) == status in ("declined", "ended") and _links(w.store, w.pid) == links
    assert _doctor_of(w.store, w.pid) is None
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200           # recovery: a fresh request
    assert _links(w.store, w.pid)[-1][1:3] == ("pending", w.doc_b) and len(_links(w.store, w.pid)) == len(links) + 1
    assert _doctor_of(w.store, w.pid) is None                             # never active without a confirmation
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b).status_code == 200
    assert _doctor_of(w.store, w.pid) == w.doc_b


def test_reselecting_after_an_end_needs_a_new_confirmation(world):
    w = world
    _select(w.client, w.h_p, w.doc_b)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b)
    esc = _t6(w.store, w.pid).open_escalations[0].escalation_id
    w.client.post(f"/doctor/patients/{w.pid}/end", headers=w.h_b)
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200
    assert [x[1] for x in _links(w.store, w.pid)] == ["pending", "active", "ended", "pending"]
    assert _status(w) == "pending" and w.client.post(_t9_url(w.pid, esc), headers=w.h_b).content == NOT_FOUND
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b).status_code == 200
    assert w.client.post(_t9_url(w.pid, esc), headers=w.h_b).status_code == 200


def test_switching_back_to_a_formerly_confirmed_doctor_needs_confirmation(world):
    w = world
    _select(w.client, w.h_p, w.doc_a)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    _select(w.client, w.h_p, w.doc_b)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b)
    esc = _t6(w.store, w.pid).open_escalations[0].escalation_id
    assert _select(w.client, w.h_p, w.doc_a).status_code == 200
    assert _links(w.store, w.pid)[-1][1:3] == ("pending", w.doc_a) and _doctor_of(w.store, w.pid) is None
    for h in (w.h_a, w.h_b):
        assert w.client.post(_t9_url(w.pid, esc), headers=h).content == NOT_FOUND
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b).content == NOT_FOUND
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a).status_code == 200
    assert w.client.post(_t9_url(w.pid, esc), headers=w.h_a).status_code == 200


def test_a_stale_confirmation_is_never_reused(world):
    """E5: latest = ACTIVE for B while users.doctor_id names A (an inconsistent state, e.g. from the earlier order).
    Re-selecting B appends a new request: B must confirm again."""
    w = world
    _select(w.client, w.h_p, w.doc_b)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b)
    w.store.update("users", w.pid, {"doctor_id": w.doc_a})
    links = _links(w.store, w.pid)
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200
    assert _links(w.store, w.pid) == links + [(2, "pending", w.doc_b, "patient_selection", "patient")]
    assert _doctor_of(w.store, w.pid) is None and _status(w) == "pending"
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b).status_code == 200


def test_concurrent_selections_end_consistent_or_conflict_never_with_access(world, monkeypatch):
    """PUT B is paused between its request and its users update while a whole selection of C runs: B's request is
    superseded, C's later users write is overwritten by B's - the records disagree, B gets 409 selection_conflict,
    nobody has access; selecting again repairs it with one new request."""
    w = world
    doc_c, h_c = _doctor(w.store, "c")
    real, ran = w.store.update, []

    def update(coll, doc_id, fields):
        if coll == "users" and fields.get("doctor_id") == w.doc_b and not ran:
            ran.append(1)
            ls.record_patient_selection(w.store, w.pid, doc_c, T0)
            real("users", w.pid, {"doctor_id": doc_c})
            ls.require_consistent_selection(w.store, w.pid, doc_c)        # C's own check passes at its moment
        return real(coll, doc_id, fields)
    monkeypatch.setattr(w.store, "update", update)
    r = _select(w.client, w.h_p, w.doc_b)
    monkeypatch.undo()
    assert r.status_code == 409 and r.json() == {"code": "selection_conflict"}
    assert w.store.get("users", w.pid)["doctor_id"] == w.doc_b and _links(w.store, w.pid)[-1][2] == doc_c
    assert _status(w) == "selection_incomplete" and _doctor_of(w.store, w.pid) is None
    for doctor, h in ((w.doc_b, w.h_b), (doc_c, h_c)):
        assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=h).content == NOT_FOUND
    count = len(_links(w.store, w.pid))
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200
    assert len(_links(w.store, w.pid)) == count + 1 and _status(w) == "pending"


def test_no_doctor_can_confirm_between_the_request_and_the_selection(world, monkeypatch):
    w = world
    _select(w.client, w.h_p, w.doc_a)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    real, seen = w.store.update, []

    def update(coll, doc_id, fields):
        if coll == "users" and fields.get("doctor_id") == w.doc_b and not seen:
            seen.append((_confirm_directly(w, w.doc_a), _confirm_directly(w, w.doc_b), _doctor_of(w.store, w.pid)))
        return real(coll, doc_id, fields)
    monkeypatch.setattr(w.store, "update", update)
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200
    monkeypatch.undo()
    assert seen == [(404, 404, None)]                                     # A revoked, B not yet selected
    assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_b).status_code == 200


def test_an_earlier_confirmation_cannot_survive_a_switch(world, monkeypatch):
    """A confirms (wins the race) right before the patient's request is written: the patient's request is appended on
    top after a fresh read, so A is revoked and B still needs to confirm."""
    w = world
    _select(w.client, w.h_p, w.doc_a)
    real, done = ls.append_link, []

    def append(store, previous, new, **kw):
        if new.doctor_id == w.doc_b and not done:
            done.append(_confirm_directly(w, w.doc_a))                    # A's confirmation lands first
        return real(store, previous, new, **kw)
    monkeypatch.setattr(ls, "append_link", append)
    assert _select(w.client, w.h_p, w.doc_b).status_code == 200           # retried once from a fresh read
    monkeypatch.undo()
    assert done == [200]
    assert [x[1:3] for x in _links(w.store, w.pid)] == [("pending", w.doc_a), ("active", w.doc_a), ("pending", w.doc_b)]
    assert _doctor_of(w.store, w.pid) is None


# ================================================================== F-A: unreadable / unsupported records
def _corrupt_latest(w, revision=0, **changes):
    doc = {**lst._payload(rev(S.PENDING, doctor=w.doc_a, patient=w.pid, revision=revision)), **changes}
    w.store.set(lst.LINKS, lst.link_doc_id(w.pid, revision), doc)        # test-only direct write


def test_an_unreadable_latest_record_has_a_safe_status_and_blocks_writes(world, caplog):
    w = world
    w.store.update("users", w.pid, {"doctor_id": w.doc_a})
    _corrupt_latest(w, contract_version="9.9.9")
    users_before, links_before = w.store.get("users", w.pid), [r for r in _rows(w.store) if r[0] == lst.LINKS]
    with caplog.at_level(logging.INFO):
        r = w.client.get("/patients/me/doctor-link", headers=w.h_p)
        assert r.status_code == 200 and r.json() == {"doctor": None, "status": "relationship_unverifiable",
                                                     "origin": None, "requested_at": None, "responded_at": None}
        code = {"code": "relationship_record_unverifiable"}
        for resp in (_select(w.client, w.h_p, w.doc_a), _select(w.client, w.h_p, w.doc_b),
                     w.client.delete("/patients/me/doctor", headers=w.h_p),
                     w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a),
                     w.client.post(f"/doctor/patients/{w.pid}/decline", headers=w.h_a),
                     w.client.post(f"/doctor/patients/{w.pid}/end", headers=w.h_a)):
            assert resp.status_code == 409 and resp.json() == code
        for action in ("confirm", "decline", "end"):                       # E2: other doctors learn nothing
            assert w.client.post(f"/doctor/patients/{w.pid}/{action}", headers=w.h_b).content == NOT_FOUND
    assert w.store.get("users", w.pid) == users_before
    assert [r for r in _rows(w.store) if r[0] == lst.LINKS] == links_before          # nothing appended or changed
    assert w.client.get("/doctor/patient-requests", headers=w.h_a).json() == []
    assert w.client.get("/doctor/patients", headers=w.h_a).json() == []
    assert _doctor_of(w.store, w.pid) is None
    app_logs = [rec.getMessage() for rec in caplog.records if rec.name.startswith("app.")]
    assert all(w.pid not in m and "9.9.9" not in m for m in app_logs)


def test_an_unreadable_older_record_does_not_hide_the_current_status(world):
    """E6: the latest revision stays authoritative; an unreadable OLDER one only blanks requested_at."""
    w = world
    _select(w.client, w.h_p, w.doc_a)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    _corrupt_latest(w, revision=0, contract_version=None)
    view = w.client.get("/patients/me/doctor-link", headers=w.h_p).json()
    assert view["status"] == "active" and view["requested_at"] is None and view["responded_at"]
    assert _doctor_of(w.store, w.pid) == w.doc_a


# ================================================================== F-D: contract versions
_GOOD = dict(patient_id="patP", doctor_id="docD", revision=0, status="active", origin="legacy_selection",
             changed_by_role="doctor", changed_by_id="docD", changed_at="2026-12-05T08:00:00.000000Z",
             id="patP_00000000")


def test_storage_rejects_a_missing_contract_version(store):
    assert "contract_version" not in _GOOD
    DoctorPatientLinkRevision.model_validate({k: v for k, v in _GOOD.items() if k != "id"})   # the model alone accepts
    with pytest.raises(lst.LinkRecordError, match="contract_version"):
        lst._load(dict(_GOOD))                                            # ... storage does not (F-D)
    store.create("users", "docD", {"role": "doctor", "full_name": "Dr D", "email": "d@x"})
    store.set("users", "patP", {"role": "patient", "doctor_id": "docD"})
    store.create(lst.LINKS, "patP_00000000", {k: v for k, v in _GOOD.items() if k != "id"})
    assert gt.resolve_care_team(store, "patP").doctor_id is None


def test_storage_rejects_an_explicit_null_contract_version():
    with pytest.raises(lst.LinkRecordError, match="contract_version"):
        lst._load({**_GOOD, "contract_version": None})


@pytest.mark.parametrize("version", ["2.0.0", "1.1.0", "9.9.9", "", 1, 1.0, ["1.0.0"]])
def test_storage_rejects_unsupported_contract_versions(version):
    with pytest.raises(lst.LinkRecordError, match="contract_version"):
        lst._load({**_GOOD, "contract_version": version})


@pytest.mark.parametrize("changes", [
    {"revision": "0"}, {"revision": True}, {"revision": 1.5}, {"status": 7}, {"status": "approved"},
    {"changed_at": "2026-12-05T08:00:00"}, {"changed_at": "yesterday"}, {"doctor_id": None}, {"patient_id": ""},
    {"origin": None}, {"changed_by_role": "admin"},
])
def test_storage_rejects_corrupted_records(changes):
    with pytest.raises(lst.LinkRecordError):
        lst._load({**_GOOD, "contract_version": "1.0.0", **changes})


def test_a_corrupted_revision_type_never_grants_access(store):
    """§7: revision 0 = ACTIVE (legacy confirmation), revision 1 = ENDED by the patient. If only the TYPE of revision
    0's stored `revision` becomes the string "0", SQLite orders that text above every integer, so it becomes the
    'latest' record. Before the §7 fix it was coerced back to 0 and the ended relationship counted as active again;
    now it is unreadable and fails closed."""
    store.create("users", "docD", {"role": "doctor", "full_name": "Dr D", "email": "d@x"})
    store.set("users", "patP", {"role": "patient", "doctor_id": "docD"})
    a = lst.append_link(store, None, rev(S.ACTIVE, origin=DoctorLinkOrigin.LEGACY_SELECTION), users_doctor_id="docD")
    lst.append_link(store, a, rev(S.ENDED, previous=a, role="patient"), users_doctor_id="docD")
    assert gt.resolve_care_team(store, "patP").doctor_id is None
    doc = {k: v for k, v in store.get(lst.LINKS, "patP_00000000").items() if k != "id"}
    store.set(lst.LINKS, "patP_00000000", {**doc, "revision": "0"})            # test-only corruption
    assert gt.resolve_care_team(store, "patP").doctor_id is None


_NOT_INTEGERS = ["0", "1", "", True, False, 0.0, 1.0, 1.5, None, [0], {"n": 0}]


@pytest.mark.parametrize("value", _NOT_INTEGERS, ids=repr)
def test_storage_rejects_non_integer_revisions(value):
    """§7: only an exact int is a revision - no string, bool, float or other type, even when it 'looks like' 0."""
    with pytest.raises(lst.LinkRecordError):
        lst._load({**_GOOD, "contract_version": "1.0.0", "revision": value})


@pytest.mark.parametrize("value", _NOT_INTEGERS, ids=repr)
def test_a_revision_must_be_an_exact_int_when_built(value):
    with pytest.raises(ValidationError, match="revision"):
        DoctorPatientLinkRevision(**{**{k: v for k, v in _GOOD.items() if k != "id"}, "revision": value})


def test_exact_integer_revisions_are_still_accepted():
    for revision in (0, 1, 7, 10 ** 6):
        doc = {**_GOOD, "contract_version": "1.0.0", "revision": revision,
               "id": lst.link_doc_id("patP", revision)}
        assert lst._load(doc).revision == revision


@pytest.mark.parametrize("value", ["0", True, 0.0])
def test_a_malformed_latest_revision_is_handled_as_unverifiable(world, value):
    """§7 + F-A: a malformed revision on the latest record goes through the fail-closed unverifiable path - status
    relationship_unverifiable, writes refused with 409, nobody has access, nothing written."""
    w = world
    _select(w.client, w.h_p, w.doc_a)
    w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    w.client.delete("/patients/me/doctor", headers=w.h_p)                 # 0 pending, 1 active, 2 ended
    assert _doctor_of(w.store, w.pid) is None
    doc = {k: v for k, v in w.store.get(lst.LINKS, lst.link_doc_id(w.pid, 1)).items() if k != "id"}
    w.store.set(lst.LINKS, lst.link_doc_id(w.pid, 1), {**doc, "revision": value})   # the ACTIVE record, corrupted
    before = _rows(w.store)
    assert _doctor_of(w.store, w.pid) is None                             # the ended relationship stays ended
    assert _status(w) == "relationship_unverifiable" if value == "0" else _status(w) == "ended"
    if value == "0":                                                     # text sorts above integers: it is "latest"
        code = {"code": "relationship_record_unverifiable"}
        assert _select(w.client, w.h_p, w.doc_a).json() == code
        assert w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a).json() == code
        assert _rows(w.store) == before
    assert w.pid not in json.dumps(w.client.get("/doctor/patients", headers=w.h_a).json())


def test_a_missing_doctor_id_field_is_rejected():
    with pytest.raises(lst.LinkRecordError):
        lst._load({k: v for k, v in {**_GOOD, "contract_version": "1.0.0"}.items() if k != "doctor_id"})


# ================================================================== B2: escalations open at confirmation
def test_escalations_from_before_the_confirmation_are_kept_as_they_were(world):
    w = world
    w.store.update("users", w.pid, {"doctor_id": w.doc_a})               # legacy, unconfirmed
    s = _t6(w.store, w.pid)
    esc = s.open_escalations[0]
    doctor_delivery = next(d for d in esc.deliveries if d.recipient == Recipient.DOCTOR)
    assert doctor_delivery.status == DeliveryStatus.NOT_APPLICABLE and "has not confirmed" in doctor_delivery.detail
    same, sent = record_alert_delivery(s, escalation_id=esc.escalation_id, recipient=Recipient.DOCTOR,
                                       success=True, now=T0)
    assert same == s and sent is False                                     # T8 can never "deliver" it later
    r = w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a).json()
    assert (r["open_escalations"], r["undelivered_to_doctor"]) == (1, 1)
    assert gs.load_cycle_state(w.store, w.pid) == s                          # confirming wrote no cycle state
    assert w.client.post(_t9_url(w.pid, esc.escalation_id), headers=w.h_a).status_code == 200   # T9 at once
    closed = gs.load_cycle_state(w.store, w.pid).escalation_history[-1]
    assert closed.escalation_id == esc.escalation_id and closed.acknowledged_by == w.doc_a
    assert [d.model_dump() for d in closed.deliveries] == [d.model_dump() for d in esc.deliveries]   # untouched
    fresh = _t6(w.store, w.pid).open_escalations[-1]
    assert next(d for d in fresh.deliveries if d.recipient == Recipient.DOCTOR).status == DeliveryStatus.PENDING


def test_confirmation_counts_are_null_when_the_cycle_state_cannot_be_read(world):
    w = world
    w.store.update("users", w.pid, {"doctor_id": w.doc_a})
    w.store.create(gs.CYCLE_STATES, gs._state_id(w.pid, 0), {"patient_id": w.pid, "revision": 0,
                                                              "schema_version": "9.9.9"})
    r = w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    assert r.status_code == 200 and (r.json()["open_escalations"], r.json()["undelivered_to_doctor"]) == (None, None)
    assert _doctor_of(w.store, w.pid) == w.doc_a                             # C8: the confirmation stands


# ================================================================== failures and logging
def test_an_unavailable_store_is_503(world):
    w = world
    _select(w.client, w.h_p, w.doc_a)
    real = w.store.query

    def failing(coll, *a, **k):
        if coll == lst.LINKS:
            raise StoreUnavailable("down")
        return real(coll, *a, **k)
    w.store.query = failing
    for r in (w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a),
              w.client.get("/doctor/patient-requests", headers=w.h_a),
              w.client.get("/patients/me/doctor-link", headers=w.h_p)):
        assert r.status_code == 503 and r.json() == {"detail": "Service temporarily unavailable. Please try again later."}


def test_an_unreadable_link_blocks_the_selected_doctor_and_lists_nothing(world, caplog):
    """M2.2 correction (E1/E2): previously a generic 500; now 409 relationship_record_unverifiable, nothing written."""
    w = world
    w.store.update("users", w.pid, {"doctor_id": w.doc_a})
    w.store.create(lst.LINKS, lst.link_doc_id(w.pid, 0),
                   {**lst._payload(rev(S.PENDING, doctor=w.doc_a, patient=w.pid)), "contract_version": "9.9.9"})
    before = _rows(w.store)
    with caplog.at_level(logging.INFO):
        r = w.client.post(f"/doctor/patients/{w.pid}/confirm", headers=w.h_a)
    assert r.status_code == 409 and r.json() == {"code": "relationship_record_unverifiable"}
    assert _rows(w.store) == before
    app_logs = [rec.getMessage() for rec in caplog.records if rec.name.startswith("app.")]
    assert all(w.pid not in m and "9.9.9" not in m for m in app_logs)
    assert w.client.get("/doctor/patient-requests", headers=w.h_a).json() == []
    assert _doctor_of(w.store, w.pid) is None


def test_the_patient_still_selects_through_the_unchanged_chat_route(world):
    w = world
    r = _select(w.client, w.h_p, "not-a-doctor")
    assert r.status_code == 404 and _links(w.store, w.pid) == []
    chosen = _select(w.client, w.h_p, w.doc_a).json()
    assert chosen["user"]["doctor_id"] == w.doc_a and chosen["conversation"]["doctor_id"] == w.doc_a
