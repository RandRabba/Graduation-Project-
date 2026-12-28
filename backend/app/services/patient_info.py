"""GMP patient information: provenance, review, the nutrition-target lifecycle, and the mapping to the GMP
PatientDataBundle fields (the ONLY place that decides what GMP receives for these fields).

Provenance (every stored record)
  supplied_by_uid / supplied_by_role ("patient" | "clinician") / supplied_at  - who entered it and when (server time,
  from the verified Firebase identity: never taken from the request body)
  review_status: patient_reported (entered by the patient, not reviewed) | clinician_entered | clinician_reviewed
  (a clinician confirmed the patient's record unchanged: reviewed_by_uid / reviewed_at)

What GMP receives (bundle field status / source)
  allergies, dietary restrictions
    nothing stored                                   -> not_collected
    patient_reported and the matching
      GMP_ACCEPT_UNREVIEWED_PATIENT_* setting False  -> unknown   "patient_reported_unreviewed"   (GMP refuses)
    an entry outside the supported codes             -> unknown   "..._outside_supported_codes"   (GMP refuses: it
                                                                                                   cannot filter it)
    otherwise                                        -> provided  (confirmed_none or the codes) with the review
                                                                  status as source
  sex            female / male -> provided; "declined" -> unknown "declined"; nothing -> not_collected
  height/weight  the measurement with the latest measured_on (then recorded_at), with ITS date - an old measurement
                 is never re-dated as current; whether it is too old is decided downstream (no age limit is
                 approved here)
  nutrition targets  newest APPROVED set -> provided, approval_status approved; else newest PENDING set -> provided,
                 approval_status pending_approval (GMP refuses: "awaiting approval"); only drafts / rejected sets ->
                 unknown; nothing -> not_collected
  diabetes type  patient-reported (users/{uid}.diabetesType) and doctor-confirmed (latest consultation dx.type):
                 only one -> that one (patient_reported True / False); both equal -> the confirmed one;
                 both DIFFERENT -> unknown "conflict_patient_vs_doctor" (nothing is chosen; the discrepancy is shown
                 in GET .../patient-info). The patient-reported value is never overwritten.

Nutrition-target lifecycle (no approval POLICY is invented; the safe defaults block approval until configured)
  draft --submit--> pending_approval --approve--> approved (older approved sets -> superseded)
                                    \\--reject---> rejected
  Entered, edited and submitted by a doctor linked to the patient (the author edits only their own drafts).
  Approved / rejected only by a linked doctor listed in GMP_NUTRITION_TARGET_APPROVER_UIDS (empty = nobody), and
  not by the author unless GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL. Submitted sets are never edited (a change = a
  new set). Nothing is ever computed: no target is derived from age, weight, readings or anything else.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from app.core.config import settings
from app.schemas.gmp_patient_data import (AllergyField, DiabetesTypeField, MeasurementField, RestrictionsField,
                                          SexField, TargetsField)

DIABETES_TYPES = {"type1": "type1", "type 1": "type1", "type2": "type2", "type 2": "type2",
                  "gestational": "gestational", "prediabetes": "prediabetes", "other": "other"}
ROLE_PATIENT, ROLE_CLINICIAN = "patient", "clinician"
TARGET_SOURCE = "dms_doctor_dashboard"


class TransitionRefused(Exception):
    """A lifecycle step that is not allowed now (status 409) or for this user (status 403)."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _utc(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            v = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return v if v.tzinfo else None
        except ValueError:
            return None
    return None


# ------------------------------------------------------------------------------------------------ records
def section_record(data: dict, *, uid: str, role: str, now: datetime) -> dict[str, Any]:
    return {"data": data, "supplied_by_uid": uid, "supplied_by_role": role, "supplied_at": now,
            "review_status": "patient_reported" if role == ROLE_PATIENT else "clinician_entered",
            "reviewed_by_uid": None, "reviewed_at": None}


def reviewed_record(current: dict | None, *, expected_supplied_at: datetime, doctor_uid: str,
                    now: datetime) -> dict[str, Any]:
    """A clinician confirms the patient's CURRENT record, unchanged. ``expected_supplied_at`` must be the version the
    clinician looked at: a record the patient changed meanwhile is never confirmed unseen."""
    if current is None:
        raise TransitionRefused(404, "nothing to review")
    if current.get("review_status") != "patient_reported":
        raise TransitionRefused(409, "only patient-reported information is reviewed")
    if _utc(current.get("supplied_at")) != _utc(expected_supplied_at):
        raise TransitionRefused(409, "the information changed since it was opened; review the current version")
    return {**current, "review_status": "clinician_reviewed", "reviewed_by_uid": doctor_uid, "reviewed_at": now}


def measurement_record(m, *, uid: str, role: str, now: datetime) -> dict[str, Any]:
    if m.measured_on > now.date():
        raise TransitionRefused(422, "a measurement cannot be dated in the future")
    if m.measured_on < date(1900, 1, 1):
        raise TransitionRefused(422, "measurement date is not plausible")
    return {"kind": m.kind, "value": float(m.value), "unit": m.unit, "measured_on": m.measured_on.isoformat(),
            "recorded_by_uid": uid, "recorded_by_role": role, "recorded_at": now}


def _ranges(ranges: dict) -> dict:
    return {k: {"minimum": r.minimum, "maximum": r.maximum, "unit": r.unit} for k, r in ranges.items()}


def target_content(body) -> dict[str, Any]:
    return {"daily": _ranges(body.daily), "per_slot": {s: _ranges(r) for s, r in body.per_slot.items()},
            "effective_from": body.effective_from.isoformat(),
            "effective_until": body.effective_until.isoformat() if body.effective_until else None,
            "notes": body.notes}


def new_target_record(body, *, doctor_uid: str, now: datetime) -> dict[str, Any]:
    return {**target_content(body), "status": "draft", "created_by_uid": doctor_uid, "created_at": now,
            "updated_at": now, "submitted_at": None, "approved_by_uid": None, "approved_at": None,
            "rejected_by_uid": None, "rejected_at": None, "reject_reason": None, "superseded_at": None,
            "superseded_by": None}


# -------------------------------------------------------------------------------------- target transitions
def edit_draft(body, doctor_uid: str, now: datetime):
    def change(current, _others):
        if current["status"] != "draft":
            raise TransitionRefused(409, f"a {current['status']} target set cannot be edited; enter a new one")
        if current["created_by_uid"] != doctor_uid:
            raise TransitionRefused(403, "only the author edits a draft")
        return {current["id"]: {**target_content(body), "updated_at": now}}
    return change


def submit(doctor_uid: str, now: datetime):
    def change(current, _others):
        if current["status"] != "draft":
            raise TransitionRefused(409, f"a {current['status']} target set cannot be submitted")
        if current["created_by_uid"] != doctor_uid:
            raise TransitionRefused(403, "only the author submits a draft")
        return {current["id"]: {"status": "pending_approval", "submitted_at": now, "updated_at": now}}
    return change


def may_approve(doctor_uid: str, author_uid: str) -> None:
    if doctor_uid not in settings.GMP_NUTRITION_TARGET_APPROVER_UIDS:
        raise TransitionRefused(403, "not an approver of nutrition targets (no approver is configured unless "
                                     "GMP_NUTRITION_TARGET_APPROVER_UIDS lists this doctor)")
    if doctor_uid == author_uid and not settings.GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL:
        raise TransitionRefused(403, "the author of a target set cannot approve it")


def approve(doctor_uid: str, now: datetime):
    def change(current, others):
        if current["status"] != "pending_approval":
            raise TransitionRefused(409, f"a {current['status']} target set cannot be approved")
        may_approve(doctor_uid, current["created_by_uid"])
        updates = {current["id"]: {"status": "approved", "approved_by_uid": doctor_uid, "approved_at": now,
                                   "updated_at": now}}
        for o in others:
            if o.get("status") == "approved":
                updates[o["id"]] = {"status": "superseded", "superseded_at": now, "superseded_by": current["id"],
                                    "updated_at": now}
        return updates
    return change


def reject(doctor_uid: str, reason: str, now: datetime):
    def change(current, _others):
        if current["status"] != "pending_approval":
            raise TransitionRefused(409, f"a {current['status']} target set cannot be rejected")
        may_approve(doctor_uid, current["created_by_uid"])
        return {current["id"]: {"status": "rejected", "rejected_by_uid": doctor_uid, "rejected_at": now,
                                "reject_reason": reason, "updated_at": now}}
    return change


# ------------------------------------------------------------------------------- mapping to bundle fields
def _source(record: dict) -> str:
    return {"patient_reported": "patient_reported", "clinician_entered": "clinician_entered",
            "clinician_reviewed": "clinician_reviewed"}[record["review_status"]]


def allergies_field(record: dict | None) -> AllergyField:
    if record is None:
        return AllergyField(status="not_collected")
    if record["review_status"] == "patient_reported" and not settings.GMP_ACCEPT_UNREVIEWED_PATIENT_ALLERGIES:
        return AllergyField(status="unknown", source="patient_reported_unreviewed")
    data = record["data"]
    if data.get("other_allergies"):
        return AllergyField(status="unknown", source="allergy_outside_supported_codes")
    if data.get("confirmed_none"):
        return AllergyField(status="provided", source=_source(record), confirmed_none=True)
    return AllergyField(status="provided", source=_source(record),
                        allergens=tuple(sorted({a["code"] for a in data.get("allergens", [])})))


def restrictions_field(record: dict | None) -> RestrictionsField:
    if record is None:
        return RestrictionsField(status="not_collected")
    if record["review_status"] == "patient_reported" and not settings.GMP_ACCEPT_UNREVIEWED_PATIENT_RESTRICTIONS:
        return RestrictionsField(status="unknown", source="patient_reported_unreviewed")
    data = record["data"]
    if data.get("other_restrictions"):
        return RestrictionsField(status="unknown", source="restriction_outside_supported_codes")
    return RestrictionsField(status="provided", source=_source(record),
                             items=tuple(sorted({r["code"] for r in data.get("restrictions", [])})))


def sex_field(record: dict | None) -> SexField:
    if record is None:
        return SexField(status="not_collected")
    value = record["data"]["value"]
    if value == "declined":
        return SexField(status="unknown", source="declined")
    return SexField(status="provided", value=value, source=_source(record))


def latest_measurement(measurements: list[dict], kind: str) -> dict | None:
    of_kind = [m for m in measurements if m.get("kind") == kind]
    if not of_kind:
        return None
    return max(of_kind, key=lambda m: (m["measured_on"], _utc(m.get("recorded_at")) or datetime.min.replace(
        tzinfo=timezone.utc), m.get("id", "")))


def measurement_field(measurements: list[dict], kind: str) -> MeasurementField:
    unit = "cm" if kind == "height" else "kg"
    m = latest_measurement(measurements, kind)
    if m is None:
        return MeasurementField(status="not_collected", unit=unit)
    return MeasurementField(status="provided", value=float(m["value"]), unit=unit,
                            measured_on=date.fromisoformat(m["measured_on"]),
                            source="patient_reported" if m["recorded_by_role"] == ROLE_PATIENT
                            else "clinician_recorded")


def _iso_z(value) -> str:
    return _utc(value).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def target_set_contract(record: dict, patient_uid: str) -> dict[str, Any]:
    """The GMP contract TargetSet (dms_ml.meal_plan.contracts.TargetSet) for a submitted / approved record. Units are
    not part of the contract (they are fixed per nutrient and were checked on entry)."""
    approved = record["status"] == "approved"
    strip = lambda ranges: {k: {"minimum": r["minimum"], "maximum": r["maximum"]} for k, r in ranges.items()}  # noqa
    return {
        "schema_version": "1.0.0", "target_set_id": f"nt-{record['id']}", "version": "1.0.0",
        "patient_id": patient_uid, "data_use": "production",
        "effective_from": record["effective_from"], "effective_until": record.get("effective_until"),
        "daily": strip(record["daily"]), "per_slot": {s: strip(r) for s, r in record["per_slot"].items()},
        "provenance": {
            "kind": "clinician_entered", "supplied_by": record["created_by_uid"], "supplier_role": "clinician",
            "source": TARGET_SOURCE, "source_reference": record["id"],
            "recorded_at": _iso_z(record["submitted_at"]),
            "approval_status": "approved" if approved else "pending_approval",
            "approved_by": record["approved_by_uid"] if approved else None,
            "approved_at": _iso_z(record["approved_at"]) if approved else None,
            "method_id": None, "method_version": None},
    }


def _latest(records, field):
    return max(records, key=lambda r: (_utc(r.get(field)) or datetime.min.replace(tzinfo=timezone.utc), r["id"]))


def current_target_record(records: list[dict]) -> dict | None:
    """The set GMP uses: the newest approved one, else the newest pending one (never a draft or rejected one)."""
    approved = [r for r in records if r.get("status") == "approved"]
    if approved:
        return _latest(approved, "approved_at")
    pending = [r for r in records if r.get("status") == "pending_approval"]
    return _latest(pending, "submitted_at") if pending else None


def targets_field(records: list[dict], patient_uid: str) -> TargetsField:
    current = current_target_record(records)
    if current is not None:
        return TargetsField(status="provided", source="clinician_entered",
                            target_set=target_set_contract(current, patient_uid))
    if any(r.get("status") == "draft" for r in records):
        return TargetsField(status="unknown", source="nutrition_targets_not_submitted")
    if any(r.get("status") == "rejected" for r in records):
        return TargetsField(status="unknown", source="nutrition_targets_rejected")
    return TargetsField(status="not_collected")


def _map_type(raw) -> str | None | bool:
    """mapped code; None = absent; False = present but not recognised."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    return DIABETES_TYPES.get(raw.strip().lower(), False)


def diabetes_type_sources(profile: dict, consultations: list[dict]) -> dict[str, Any]:
    with_type = [c for c in consultations if isinstance(c.get("dx"), dict) and c["dx"].get("type")]
    latest = max(with_type, key=lambda c: (c.get("at") or 0, str(c.get("id")))) if with_type else None
    return {"patient_reported": profile.get("diabetesType") or None,
            "doctor_confirmed": latest["dx"]["type"] if latest else None,
            "doctor_confirmed_consultation_at": latest.get("at") if latest else None}


def diabetes_type_field(profile: dict, consultations: list[dict]) -> DiabetesTypeField:
    src = diabetes_type_sources(profile, consultations)
    reported, confirmed = _map_type(src["patient_reported"]), _map_type(src["doctor_confirmed"])
    if confirmed is False:
        return DiabetesTypeField(status="unknown", source="doctor_consultation_unrecognised")
    if confirmed is None:
        if reported is None:
            return DiabetesTypeField(status="not_collected")
        if reported is False:
            return DiabetesTypeField(status="unknown", source="patient_app_registration")
        return DiabetesTypeField(status="provided", value=reported, patient_reported=True,
                                 source="patient_app_registration")
    if reported not in (None, False) and reported != confirmed:
        return DiabetesTypeField(status="unknown", source="conflict_patient_vs_doctor")
    return DiabetesTypeField(status="provided", value=confirmed, patient_reported=False, source="doctor_consultation")


def gmp_view(info: dict, profile: dict, consultations: list[dict], patient_uid: str) -> dict[str, Any]:
    """What GMP would receive for these fields (shown to patients and doctors, so nothing is hidden)."""
    fields = {"allergies": allergies_field(info["sections"].get("allergies")),
              "dietary_restrictions": restrictions_field(info["sections"].get("dietary_restrictions")),
              "sex": sex_field(info["sections"].get("sex")),
              "height": measurement_field(info["measurements"], "height"),
              "weight": measurement_field(info["measurements"], "weight"),
              "diabetes_type": diabetes_type_field(profile, consultations),
              "nutrition_targets": targets_field(info["target_sets"], patient_uid)}
    out = {k: {"status": f.status, "source": f.source} for k, f in fields.items()}
    out["diabetes_type"]["sources"] = diabetes_type_sources(profile, consultations)
    return out
