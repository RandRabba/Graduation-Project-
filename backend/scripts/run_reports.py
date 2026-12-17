"""Make every automatic 14-day health report that is due, and deliver it (the scheduled job).

Run from the backend folder, with the virtual environment (Windows Task Scheduler runs scripts\\run_reports.cmd):

    python -m scripts.run_reports            # make and deliver what is due
    python -m scripts.run_reports --dry-run  # only list the reports that are due (writes nothing)

It uses the service-account key in backend/secrets/ (as the other scripts; it never prints it) and does not need
the API server to be running. Safe to run as often as wanted (every hour is the plan): a report is made once, and a
run after downtime catches up on every missed period. Prints one JSON line with the counts; the exit code is 1 when
the run itself could not start (for example no Firestore access), so Task Scheduler shows it as failed.
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone

from app.core.config import settings
from app.core.firebase import get_firestore_client
from app.reports.job import run_due_reports
from app.reports.store import FirestorePdfStore
from app.services.dose_service import load_zone


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="only list the reports that are due")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    started = datetime.now(timezone.utc)
    try:
        db = get_firestore_client()
        result = run_due_reports(
            db,
            FirestorePdfStore(db),
            now=started,
            zone=load_zone(settings.CLINIC_TIMEZONE),
            max_attempts=settings.REPORTS_MAX_ATTEMPTS,
            patient_alerts=settings.REPORTS_PATIENT_ALERTS,
            dry_run=args.dry_run,
        )
    except Exception:
        logging.getLogger("app.reports.job").exception("reports: the run could not complete")
        return 1
    print(json.dumps({"startedAt": started.isoformat(timespec="seconds"), "dryRun": args.dry_run, **result.to_dict()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
