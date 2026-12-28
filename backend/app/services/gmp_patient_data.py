"""Builds the GMP PatientDataBundle from what this server actually stores (pure functions on plain dicts, so they
are tested without Firestore). Nothing is invented, defaulted or converted; every field says where it came from.

Data availability today (verified in this code base)
  date_of_birth     users/{uid}.dateOfBirth (patient app registration)               -> provided / not_collected
  diabetes_type     users/{uid}.diabetesType (patient-reported) AND the latest consultation's dx.type (doctor-
                    confirmed): one source -> that one; equal -> confirmed; DIFFERENT -> unknown (conflict, nothing
                    chosen) - services/patient_info.diabetes_type_field
  sex, height, weight, allergies, dietary restrictions, nutrition targets
                    patients/{uid}/gmp* records written by this server (api/v1/patient_info.py) with provenance;
                    mapped in services/patient_info.py (unreviewed patient-reported allergies / restrictions and
                    unapproved targets are NEVER sent as confirmed / approved). No record -> not_collected.
  conditions        the latest consultation's dx.conditions (doctor-entered)           -> provided / not_collected
  medications       prescription versions with status "active" (doctor-entered)        -> provided / not_collected
                    (names only - GMP never reads doses)
  glucose readings  patients/{uid}/readings in the window; classification "unclassified": this server has no
                    AUTHORITATIVE classifier (it is not invented here)
  confirmed meals   confirmed meal analyses in the window; a meal is included only if EVERY component has a matched
                    bahrain_fct / usda_fdc record and a portion (otherwise it is skipped, never partly included)
  nutrition targets clinician-entered target sets (newest approved, else newest pending_approval)
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.schemas.gmp_patient_data import (ConditionEntry, ConditionsField, ConfirmedMeal, ConfirmedMealItem,
                                          ConfirmedMealsField, DateOfBirthField, DiabetesTypeField,
                                          GlucoseReadingEntry, GlucoseReadingsField, MedicationEntry,
                                          MedicationsField, PatientDataBundle)
from app.services import patient_info as pinfo
from app.services.patient_info import DIABETES_TYPES

SOURCE = "dms-system-backend"
TIMING_CONTEXT = {"fasting": "fasting", "before_meal": "pre_meal", "after_meal": "post_meal", "random": "random"}
PORTION_SOURCES = {"ai_visual_estimate": "ai_visual_estimate", "user_entered": "user_entered"}


def _as_dt(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            v = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return v if v.tzinfo else None
        except ValueError:
            return None
    return None


def date_of_birth(profile: dict) -> DateOfBirthField:
    raw = profile.get("dateOfBirth")
    if not raw:
        return DateOfBirthField(status="not_collected")
    try:
        return DateOfBirthField(status="provided", value=date.fromisoformat(str(raw)),
                                source="patient_app_registration")
    except ValueError:
        return DateOfBirthField(status="unknown", source="patient_app_registration")


def diabetes_type(profile: dict) -> DiabetesTypeField:
    raw = profile.get("diabetesType")
    if not isinstance(raw, str) or not raw.strip():
        return DiabetesTypeField(status="not_collected")
    code = DIABETES_TYPES.get(raw.strip().lower())
    if code is None:
        return DiabetesTypeField(status="unknown", source="patient_app_registration")
    return DiabetesTypeField(status="provided", value=code, patient_reported=True, source="patient_app_registration")


def conditions(consultations: list[dict]) -> ConditionsField:
    """The latest consultation that recorded a diagnosis section."""
    with_dx = [c for c in consultations if isinstance(c.get("dx"), dict)]
    if not with_dx:
        return ConditionsField(status="not_collected")
    latest = max(with_dx, key=lambda c: (c.get("at") or 0, str(c.get("id"))))
    codes = latest["dx"].get("conditions") or []
    recorded = datetime.fromtimestamp(latest["at"], tz=timezone.utc).date() if isinstance(latest.get("at"), int) \
        else None
    items = []
    for code in sorted(set(c for c in codes if isinstance(c, str))):
        try:
            items.append(ConditionEntry(code=code, recorded_on=recorded))
        except ValueError:
            return ConditionsField(status="unknown", source="doctor_consultation")
    return ConditionsField(status="provided", source="doctor_consultation", items=tuple(items))


def medications(prescriptions: list[dict], today: date) -> MedicationsField:
    if not prescriptions:
        return MedicationsField(status="not_collected")
    names = set()
    for p in prescriptions:
        if p.get("status") != "active":
            continue
        end = p.get("endDate")
        if isinstance(end, str):
            try:
                if date.fromisoformat(end) < today:
                    continue
            except ValueError:
                return MedicationsField(status="unknown", source="doctor_prescriptions")
        name = str(p.get("drugName") or "").strip()
        if name:
            names.add(name[:200])
    return MedicationsField(status="provided", source="doctor_prescriptions",
                            items=tuple(MedicationEntry(name=n, status="active") for n in sorted(names)))


def readings(docs: list[dict], *, window_days: int) -> GlucoseReadingsField:
    items = []
    for d in docs:
        v, at = d.get("value"), _as_dt(d.get("at"))
        if isinstance(v, bool) or not isinstance(v, (int, float)) or at is None or not 20 <= float(v) <= 600:
            continue                    # unusable stored reading: left out, never repaired
        items.append(GlucoseReadingEntry(reading_id=str(d["id"])[:128], measured_at=at, value_mg_dl=float(v),
                                         context=TIMING_CONTEXT.get(d.get("timing"), "unknown"),
                                         classification="unclassified",
                                         classification_source="no authoritative classifier in the System Backend"))
    items.sort(key=lambda r: (r.measured_at, r.reading_id))
    if not items:
        return GlucoseReadingsField(status="not_collected", window_days=window_days)
    return GlucoseReadingsField(status="provided", source="patient_readings", window_days=window_days,
                                items=tuple(items))


def _meal(doc: dict) -> ConfirmedMeal | None:
    c = doc.get("confirmation") or {}
    if doc.get("status") != "confirmed" or not c.get("components"):
        return None
    items = []
    for comp in c["components"]:
        match, portion = comp.get("nutrition_match") or {}, comp.get("portion") or {}
        src, rid = match.get("source"), match.get("record_id")
        source = PORTION_SOURCES.get(portion.get("source"))
        if match.get("status") != "matched" or src not in ("bahrain_fct", "usda_fdc") or not rid \
                or portion.get("amount") is None or portion.get("unit") not in ("g", "ml") or source is None:
            return None                 # one unknown component -> the meal cannot be represented faithfully
        try:
            items.append(ConfirmedMealItem(food_ref=f"{src}:{rid}", amount=float(portion["amount"]),
                                           unit=portion["unit"], portion_source=source))
        except ValueError:
            return None
    eaten = _as_dt(c.get("eaten_at"))
    if eaten is None or c.get("meal_type") not in ("breakfast", "lunch", "dinner", "snack"):
        return None
    return ConfirmedMeal(meal_record_id=str(doc["id"])[:128], revision=int(c.get("revision") or 1),
                         meal_type=c["meal_type"], eaten_at=eaten, items=tuple(items))


def confirmed_meals(docs: list[dict]) -> tuple[ConfirmedMealsField, int]:
    meals, skipped = [], 0
    for d in docs:
        m = _meal(d)
        if m is None:
            skipped += 1
        else:
            meals.append(m)
    meals.sort(key=lambda m: (m.eaten_at, m.meal_record_id), reverse=True)
    if not meals:
        return ConfirmedMealsField(status="not_collected"), skipped
    return ConfirmedMealsField(status="provided", source="confirmed_meal_analyses", items=tuple(meals)), skipped


EMPTY_INFO = {"sections": {}, "measurements": [], "target_sets": []}


def build_bundle(*, patient_uid: str, profile: dict, consultations: list[dict], prescriptions: list[dict],
                 reading_docs: list[dict], meal_docs: list[dict], now: datetime,
                 window_days: int, patient_info: dict | None = None) -> PatientDataBundle:
    """``patient_info``: {"sections": {name: record}, "measurements": [...], "target_sets": [...]} as stored by
    PatientInfoRepository (None = nothing stored)."""
    meals, _ = confirmed_meals(meal_docs)
    info = patient_info or EMPTY_INFO
    sections = info["sections"]
    return PatientDataBundle(
        patient_id=patient_uid, generated_at=now, source=SOURCE,
        date_of_birth=date_of_birth(profile), sex=pinfo.sex_field(sections.get("sex")),
        diabetes_type=pinfo.diabetes_type_field(profile, consultations),
        height=pinfo.measurement_field(info["measurements"], "height"),
        weight=pinfo.measurement_field(info["measurements"], "weight"),
        allergies=pinfo.allergies_field(sections.get("allergies")),
        conditions=conditions(consultations), medications=medications(prescriptions, now.date()),
        dietary_restrictions=pinfo.restrictions_field(sections.get("dietary_restrictions")),
        glucose_readings=readings(reading_docs, window_days=window_days), confirmed_meals=meals,
        nutrition_targets=pinfo.targets_field(info["target_sets"], patient_uid))


def window_start(now: datetime, window_days: int) -> datetime:
    return now - timedelta(days=window_days)


def linked_doctor_uids(db_links: list[dict]) -> list[str]:
    return sorted({str(d["doctorUid"]) for d in db_links if d.get("doctorUid")})


def collect(repo: Any, patient_uid: str, *, now: datetime, window_days: int) -> PatientDataBundle:
    """Read everything the bundle needs through ``repo`` (GmpDataRepository) and build it."""
    since = window_start(now, window_days)
    doctors = repo.linked_doctors(patient_uid)
    consultations = [c for d in doctors for c in repo.consultations(d, patient_uid)]
    prescriptions = [p for d in doctors for p in repo.prescriptions(d, patient_uid)]
    return build_bundle(patient_uid=patient_uid, profile=repo.profile(patient_uid) or {},
                        consultations=consultations, prescriptions=prescriptions,
                        reading_docs=repo.readings(patient_uid, since=since),
                        meal_docs=repo.confirmed_meals(patient_uid, since=since), now=now, window_days=window_days,
                        patient_info=repo.patient_info(patient_uid))
