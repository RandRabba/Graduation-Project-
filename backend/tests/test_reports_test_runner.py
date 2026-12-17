"""The TEST REPORT runner (scripts/run_test_reports.py): off by default, only on the emulator or for accounts
marked as test accounts, one report per 30-minute cycle, never delivered to a real doctor."""

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.repositories.report_repository import TEST_REPORTS, ReportRepository
from scripts import run_test_reports as runner

NOW = datetime(2026, 11, 28, 10, 7, tzinfo=timezone.utc)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "REPORTS_TEST_MODE", True)


@pytest.fixture
def linked(db):
    db.put("conversations", "doc1_p1", {"doctorUid": "doc1", "patientUid": "p1"})
    return db


def test_it_is_off_by_default(db, monkeypatch, capsys):
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    assert settings.REPORTS_TEST_MODE is False
    assert runner.main(["--patient-email", "sobhi@example.com", "--once"], db=db) == 2
    assert "REPORTS_TEST_MODE" in capsys.readouterr().err
    assert list(db.collection(TEST_REPORTS).stream()) == []


def test_outside_the_emulator_it_needs_the_flag_and_a_test_patient(db, on, monkeypatch, capsys):
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)
    assert runner.main(["--patient-email", "sobhi@example.com", "--once"], db=db) == 2
    assert runner.main(["--patient-email", "sobhi@example.com", "--once", "--test-accounts"], db=db) == 2
    assert "not a test account" in capsys.readouterr().err
    assert list(db.collection(TEST_REPORTS).stream()) == []


def test_unknown_or_non_patient_accounts_are_refused(db, on, monkeypatch):
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    assert runner.main(["--patient-email", "nobody@example.com", "--once"], db=db) == 2
    assert runner.main(["--patient-email", "roa@example.com", "--once"], db=db) == 2  # a doctor


def test_on_the_emulator_one_cycle_makes_and_delivers_a_test_report(linked, on, monkeypatch, capsys):
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    assert runner.main(["--patient-email", "SOBHI@example.com", "--once"], db=linked, clock=lambda: NOW) == 0
    out = capsys.readouterr().out
    assert '"generated": 1' in out and '"delivered": 1' in out
    [rep] = ReportRepository(linked, TEST_REPORTS).of_patient("p1")
    assert rep["id"].startswith("test_p1_") and rep["test"] is True
    assert ReportRepository(linked).of_patient("p1") == []  # no real report


def test_with_test_accounts_only_test_doctors_receive(linked, on, monkeypatch):
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)
    linked.put("users", "p1", {"role": "patient", "email": "sobhi@example.com", "fullName": "Sobhi",
                               "testAccount": True})
    linked.put("users", "doc2", {"role": "doctor", "email": "second@example.com", "testAccount": True})
    linked.put("doctors", "doc2", "patients", "p1", {"patientUid": "p1", "linkedAt": NOW - timedelta(days=1), "seq": 4})
    linked.put("conversations", "doc2_p1", {"doctorUid": "doc2", "patientUid": "p1"})
    runner.check(linked, emulator=False, test_accounts=True, uid="p1")
    rid, counts = runner.cycle(linked, "p1", emulator=False, now=NOW)
    assert counts["delivered"] == 1
    repo = ReportRepository(linked, TEST_REPORTS)
    assert repo.delivery(rid, "doc2")["linkSeq"] == 4
    assert repo.delivery(rid, "doc1") is None  # doc1 is a real doctor


def test_a_cycle_runs_once_per_30_minutes(linked, on):
    rid, first = runner.cycle(linked, "p1", emulator=True, now=NOW)
    _, again = runner.cycle(linked, "p1", emulator=True, now=NOW + timedelta(minutes=22))
    rid2, nxt = runner.cycle(linked, "p1", emulator=True, now=NOW + timedelta(minutes=23))
    assert (first["generated"], again["generated"], nxt["generated"]) == (1, 0, 1)
    assert rid == "test_p1_20261128T1000" and rid2 == "test_p1_20261128T1030"
