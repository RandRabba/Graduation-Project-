"""LOCAL TEST INSTANCE of the DMS System Backend for the GMP <-> DMS integration test. NEVER for real data.

Run with the DMS System Backend's OWN virtual environment (run_dms_integration.py does this):
    <dms>/.venv/Scripts/python.exe dms_test_server.py --dms-dir <dms>/backend --port 8011

What it is
  * the REAL DMS app code from --dms-dir (refuses to start if any app / tests module would come from elsewhere);
  * the DMS repository's own test doubles: the in-memory FakeFirestore (tests/fake_firestore.py) instead of Firestore
    and a test token checker instead of Firebase Auth. Firebase Admin is never initialised: app lifespan is off and
    every Firebase entry point is replaced by a function that raises;
  * SYNTHETIC patients only, seeded with the real Phase 10B record builders (app/services/patient_info.py);
  * bound to 127.0.0.1 only; starts only with DMS_GMP_INTEGRATION_TEST=1 and a GMP_SERVICE_SECRET (>= 32 chars) in the
    process environment (no .env file is read or written).

Test tokens (the DMS side of the contract; the GMP test uses the same ones)
  it-<uid>            valid token for <uid>
  it-revoked-<uid>    passes a normal check, fails the revocation check (check_revoked=True) -> 401
Synthetic patients (scenario -> uid): see SCENARIOS below. "it-slow" delays its bundle by DMS_IT_SLOW_SECONDS.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

NOW = datetime.now(timezone.utc)
SCENARIOS = ("it-complete", "it-noallergy", "it-unreviewed", "it-nomeasure", "it-notargets", "it-pending",
             "it-rejected", "it-conflict", "it-slow")


def refuse(msg: str) -> None:
    print(f"REFUSED: {msg}", flush=True)
    sys.exit(2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dms-dir", required=True)
    ap.add_argument("--port", type=int, default=8011)
    a = ap.parse_args()
    if os.environ.get("DMS_GMP_INTEGRATION_TEST") != "1":
        refuse("set DMS_GMP_INTEGRATION_TEST=1 (local integration test only)")
    if len(os.environ.get("GMP_SERVICE_SECRET", "")) < 32:
        refuse("GMP_SERVICE_SECRET (>= 32 characters) must come from the process environment")
    dms = Path(a.dms_dir).resolve()
    if not (dms / "app" / "api" / "v1" / "gmp_data.py").is_file():
        refuse(f"{dms} is not the DMS System Backend backend/ folder with the GMP endpoint")
    if (dms / ".env").exists():
        refuse(f"{dms / '.env'} exists: this test instance must not read real configuration")
    os.chdir(dms)
    sys.path.insert(0, str(dms))

    # ---- import the REAL DMS app and prove every module comes from --dms-dir ---------------------------------
    import firebase_admin
    import uvicorn

    import app.core.firebase as firebase_mod
    import app.main as main_mod
    from app.api.v1 import gmp_data
    from app.auth import deps
    from app.auth.tokens import InvalidTokenError
    from app.core.config import settings
    from app.core.firebase import get_db
    from app.repositories import patient_info_repository
    from app.repositories.gmp_data_repository import GmpDataRepository
    from app.repositories.patient_info_repository import PatientInfoRepository
    from app.schemas.patient_info import AllergiesIn, MeasurementIn, NutritionTargetsIn, RestrictionsIn, SexIn
    from app.services import patient_info as svc
    from tests.fake_firestore import FakeFirestore

    for name, mod in list(sys.modules.items()):
        if name == "app" or name.startswith(("app.", "tests.")) or name == "tests":
            f = getattr(mod, "__file__", None)
            if f and not Path(f).resolve().is_relative_to(dms):
                refuse(f"module {name} was imported from {f}, not from {dms}")
    if settings.GMP_SERVICE_SECRET.get_secret_value() != os.environ["GMP_SERVICE_SECRET"]:
        refuse("the service secret did not come from the process environment")

    # ---- no Firebase, ever ------------------------------------------------------------------------------------
    def no_firebase(*_a, **_k):
        raise RuntimeError("Firebase is disabled in the local GMP integration test instance")
    for target in (firebase_mod, main_mod):
        for fn in ("initialize_firebase", "get_firestore_client"):
            if hasattr(target, fn):
                setattr(target, fn, no_firebase)
    if firebase_admin._apps:
        refuse("a Firebase app is initialised")

    # ---- in-memory store, synthetic patients --------------------------------------------------------------------
    db = FakeFirestore()
    pinfo = PatientInfoRepository(db)
    patient_info_repository.run_transaction = lambda d, work: work(d.transaction())
    db.put("users", "doc1", {"role": "doctor", "email": "doc1@example.test", "fullName": "SYNTHETIC Doctor"})
    db.put("doctors", "doc1", {"lastSeq": len(SCENARIOS)})

    def patient(uid, *, reported="Type 2", confirmed="Type 2"):
        profile = {"role": "patient", "email": f"{uid}@example.test", "fullName": f"SYNTHETIC {uid}",
                   "dateOfBirth": "1980-05-01"}
        if reported:
            profile["diabetesType"] = reported
        db.put("users", uid, profile)
        db.put("doctors", "doc1", "patients", uid, {"patientUid": uid, "seq": 1})
        if confirmed:
            db.put("doctors", "doc1", "patients", uid, "consultations", "c1",
                   {"at": int(NOW.timestamp()) - 86400, "dx": {"type": confirmed, "conditions": []}})

    def section(uid, name, body, *, reviewed: bool):
        rec = svc.section_record(body.model_dump(), uid=uid, role=svc.ROLE_PATIENT, now=NOW - timedelta(days=3))
        if reviewed:
            rec = svc.reviewed_record(rec, expected_supplied_at=rec["supplied_at"], doctor_uid="doc1",
                                      now=NOW - timedelta(days=2))
        pinfo.put_section(uid, name, rec)

    def measurements(uid):
        for kind, value, unit in (("height", 172.0, "cm"), ("weight", 78.5, "kg")):
            m = MeasurementIn(kind=kind, value=value, unit=unit, measured_on=(NOW - timedelta(days=5)).date())
            pinfo.add_measurement(uid, svc.measurement_record(m, uid=uid, role=svc.ROLE_PATIENT, now=NOW))

    def r(lo, hi, unit):
        return {"minimum": lo, "maximum": hi, "unit": unit}

    def target_set(uid, status):
        body = NutritionTargetsIn.model_validate({     # SYNTHETIC test numbers - not clinical values
            "daily": {"energy_kcal": r(1500, 1900, "kcal"), "carbohydrate_g": r(150, 220, "g")},
            "per_slot": {"breakfast": {"energy_kcal": r(300, 500, "kcal")},
                         "lunch": {"energy_kcal": r(450, 700, "kcal")},
                         "dinner": {"energy_kcal": r(400, 650, "kcal")}},
            "effective_from": (NOW - timedelta(days=10)).date().isoformat(),
            "notes": "SYNTHETIC integration-test targets - not clinical values"})
        rec = svc.new_target_record(body, doctor_uid="doc1", now=NOW - timedelta(days=4))
        if status in ("pending_approval", "approved", "rejected"):
            rec.update(status="pending_approval", submitted_at=NOW - timedelta(days=3))
        if status == "approved":       # as the DMS lifecycle records an approval by a configured approver
            rec.update(status="approved", approved_by_uid="doc2", approved_at=NOW - timedelta(days=2))
        if status == "rejected":
            rec.update(status="rejected", rejected_by_uid="doc2", rejected_at=NOW - timedelta(days=2),
                       reject_reason="SYNTHETIC rejection")
        pinfo.create_target_set(uid, rec)

    def complete(uid, *, allergies=True, reviewed=True, measure=True, targets="approved", **types):
        patient(uid, **types)
        if allergies:
            section(uid, "allergies", AllergiesIn(confirmed_none=True), reviewed=reviewed)
        section(uid, "dietary_restrictions", RestrictionsIn(confirmed_none=True), reviewed=reviewed)
        section(uid, "sex", SexIn(value="female"), reviewed=False)
        if measure:
            measurements(uid)
        if targets:
            target_set(uid, targets)

    complete("it-complete")
    complete("it-noallergy", allergies=False)
    complete("it-unreviewed", reviewed=False)
    complete("it-nomeasure", measure=False)
    complete("it-notargets", targets=None)
    complete("it-pending", targets="pending_approval")
    complete("it-rejected", targets="rejected")
    complete("it-conflict", reported="Type 1", confirmed="Type 2")
    complete("it-slow")
    slow_seconds = float(os.environ.get("DMS_IT_SLOW_SECONDS", "6"))

    class LinkedRepo(GmpDataRepository):
        """The real repository on the fake store; only the collection-group link query (not supported by the fake)
        is answered directly. 'it-slow' simulates a slow System Backend."""

        def linked_doctors(self, patient_uid):
            return ["doc1"] if db.collection("doctors").document("doc1").collection("patients") \
                .document(patient_uid).get().exists else []

        def profile(self, patient_uid):
            if patient_uid == "it-slow":
                time.sleep(slow_seconds)
            return super().profile(patient_uid)

    # ---- test tokens (the DMS repository's own approach: deps.verify_token replaced) ---------------------------
    def verify(token, check_revoked=False, **_):
        if token.startswith("it-revoked-"):
            if check_revoked:
                raise InvalidTokenError("revoked")
            return {"uid": token[len("it-revoked-"):]}
        if token.startswith("it-"):
            return {"uid": token[3:]}
        raise InvalidTokenError("bad token")

    deps.verify_token = verify
    app = main_mod.app
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[gmp_data.get_gmp_repository] = lambda: LinkedRepo(db)

    print(f"DMS TEST INSTANCE dms_dir={dms}", flush=True)
    print(f"DMS TEST INSTANCE gmp_data={Path(gmp_data.__file__).resolve()}", flush=True)
    print(f"DMS TEST INSTANCE patients={','.join(SCENARIOS)} firebase_apps={len(firebase_admin._apps)}", flush=True)
    print(f"DMS TEST INSTANCE READY http://127.0.0.1:{a.port}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning", lifespan="off")


if __name__ == "__main__":
    main()
