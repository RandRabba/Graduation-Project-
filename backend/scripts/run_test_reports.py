"""TEST REPORT runner: a health report every 30 minutes for ONE test patient, until you stop it (Ctrl+C).

For trying the reports end to end without waiting 14 days. Nothing is scheduled: it runs only while this command
runs, in its own window. Each 30-minute cycle (:00 and :30 UTC) makes one report of the last 14 local days up to
now, labelled TEST REPORT, kept apart from real reports (collection ``testHealthReports``, ids ``test_...``), and
delivered to the patient's linked doctors under the same link rules as real reports. The real 14-day job is not
touched and never sees these reports. A failed cycle is retried (5 min, 10, ...) while its 30 minutes last.

Refuses to start unless ALL of these hold:

* ``REPORTS_TEST_MODE=true`` (environment or backend/.env; off by default);
* either the Firestore emulator is used (``FIRESTORE_EMULATOR_HOST`` set: nothing real can be reached), or
  ``--test-accounts`` is given and the patient's ``users`` document has ``testAccount: true``. With test accounts,
  only doctors whose ``users`` document also has ``testAccount: true`` receive test reports; a real doctor never
  does, and a real patient is refused.

Run from the backend folder, with the virtual environment:

    set FIRESTORE_EMULATOR_HOST=127.0.0.1:8080
    set REPORTS_TEST_MODE=true
    python -m scripts.run_test_reports --patient-email test.patient@example.com          # start; Ctrl+C stops
    python -m scripts.run_test_reports --patient-email test.patient@example.com --once   # one cycle, then stop

Prints one JSON line per cycle that did something (ids and counts only, never health values).
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone

from google.cloud.firestore_v1.base_query import FieldFilter

from app.core.config import settings
from app.reports.job import TestReportJob
from app.reports.store import FirestorePdfStore
from app.repositories.report_repository import TEST_REPORTS
from app.services.dose_service import load_zone

log = logging.getLogger("app.reports.test_runner")


class Refused(Exception):
    """The runner may not run with these settings or accounts."""


def is_test_account(db, uid: str) -> bool:
    snap = db.collection("users").document(uid).get()
    return snap.exists and (snap.to_dict() or {}).get("testAccount") is True


def patient_uid(db, email: str) -> str:
    found = {}
    for variant in {email.strip(), email.strip().lower()}:
        query = db.collection("users").where(filter=FieldFilter("email", "==", variant)).limit(2)
        found.update({s.id: s for s in query.stream() if (s.to_dict() or {}).get("role") == "patient"})
    if len(found) != 1:
        raise Refused(f"no single patient account with the email {email!r}")
    return next(iter(found))


def check(db, *, emulator: bool, test_accounts: bool, uid: str) -> None:
    """Raises ``Refused`` unless the runner may make test reports for this patient."""
    if not settings.REPORTS_TEST_MODE:
        raise Refused("REPORTS_TEST_MODE is not true (test mode is off by default)")
    if emulator:
        return
    if not test_accounts:
        raise Refused("not on the Firestore emulator: set FIRESTORE_EMULATOR_HOST, or use --test-accounts")
    if not is_test_account(db, uid):
        raise Refused("this patient is not a test account (users/{uid}.testAccount is not true)")


def cycle(db, uid: str, *, emulator: bool, now: datetime | None = None) -> tuple[str, dict]:
    """One test cycle; returns (report id, counts)."""
    may_deliver = (lambda doctor: True) if emulator else (lambda doctor: is_test_account(db, doctor))
    job = TestReportJob(
        db,
        FirestorePdfStore(db, TEST_REPORTS),
        patient_uid=uid,
        zone=load_zone(settings.CLINIC_TIMEZONE),
        now=now or datetime.now(timezone.utc),
        max_attempts=settings.REPORTS_MAX_ATTEMPTS,
        may_deliver=may_deliver,
    )
    result = job.run()
    return job.report_id, result.to_dict()


def main(argv: list[str] | None = None, *, db=None, clock=None) -> int:
    """``db`` and ``clock`` (a function giving the time) are for tests."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--patient-email", required=True, help="the test patient's email")
    parser.add_argument("--once", action="store_true", help="run one cycle, then stop")
    parser.add_argument("--test-accounts", action="store_true",
                        help="allow the real project, for accounts marked testAccount: true only")
    parser.add_argument("--interval", type=int, default=60, help="seconds between checks (default 60)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    emulator = bool(os.environ.get("FIRESTORE_EMULATOR_HOST"))
    try:
        if not settings.REPORTS_TEST_MODE:  # before touching any database
            raise Refused("REPORTS_TEST_MODE is not true (test mode is off by default)")
        if db is None:
            from app.core.firebase import get_firestore_client

            db = get_firestore_client()
        uid = patient_uid(db, args.patient_email)
        check(db, emulator=emulator, test_accounts=args.test_accounts, uid=uid)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    log.info("test reports: started (%s); Ctrl+C stops", "emulator" if emulator else "test accounts")
    try:
        while True:
            rid, counts = cycle(db, uid, emulator=emulator, now=clock() if clock else None)
            if any(counts[k] for k in ("generated", "skipped_no_data", "retried", "attempt_failures", "failed", "delivered")):
                print(json.dumps({"reportId": rid, **{k: v for k, v in counts.items() if k != "due"}}), flush=True)
            if args.once:
                return 0
            time.sleep(max(5, args.interval))
    except KeyboardInterrupt:
        log.info("test reports: stopped")
        return 0


if __name__ == "__main__":
    sys.exit(main())
