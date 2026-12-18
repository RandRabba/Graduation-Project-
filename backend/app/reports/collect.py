"""The patient's stored data for one reporting period. Nothing is estimated or filled in.

Read with the Admin SDK (backend only):

* ``users/{uid}``               name, date of birth, diabetes type (what the patient entered in the app)
* ``patients/{uid}/readings``   glucose readings (``value`` mg/dL, ``at``, ``source``, ``timing``, ``note``)
* ``patients/{uid}/weights``    weights (``kg``, optional ``heightCm``, ``at``, ``source``)
* ``conversations/{doctor}_{uid}/prescriptions`` and ``patients/{uid}/doses``  medications and doses taken
  (the schedule is the backend's own, ``dose_service``, the same as the doctor's adherence: a scheduled dose that
  was not marked as taken 3 hours after its time counts as missed)

Meals and symptoms are not stored anywhere (the Patient App keeps meals in memory), so they are reported as not
recorded. Records outside the plausible range of their kind are left out (as the backend's other readers do).
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any

from google.cloud.firestore_v1.base_query import FieldFilter

from app.reports.periods import PERIOD_DAYS, Period
from app.services import dose_service

# Sources that are a continuous glucose monitor (the Patient App stores "manual" for typed-in readings)
CGM_SOURCES = ("dexcom", "cgm", "libre")
SIMULATOR_SOURCE = "simulator"
# The reading timings the Patient App stores (manual_reading.dart kReadingTypes)
TIMINGS = ("fasting", "before_meal", "after_meal", "random")


@dataclass(frozen=True)
class Reading:
    at: datetime
    value: float  # mg/dL
    cgm: bool
    timing: str | None = None  # one of TIMINGS, when the patient chose one
    note: str | None = None
    source: str = "manual"


@dataclass(frozen=True)
class Weight:
    at: datetime
    kg: float
    height_cm: float | None
    source: str


@dataclass
class Medication:
    drug: str
    dose: str  # as the doctor wrote it, e.g. "500 mg"
    frequency: str
    insulin: bool
    times: tuple[str, ...] = ()  # "HH:MM"
    route: str = ""
    due: int = 0  # scheduled doses whose time came in the period
    taken: int = 0  # of those, marked as taken by the patient

    @property
    def missed(self) -> int:
        return self.due - self.taken


@dataclass(frozen=True)
class Profile:
    name: str = ""
    date_of_birth: date | None = None
    diabetes_type: str | None = None


@dataclass
class PeriodData:
    period: Period
    readings: list[Reading] = field(default_factory=list)
    weights: list[Weight] = field(default_factory=list)
    medications: list[Medication] = field(default_factory=list)
    doses_due: int = 0  # scheduled doses whose time came in the period
    doses_taken: int = 0
    profile: Profile = field(default_factory=Profile)
    latest_height_cm: float | None = None  # the newest height stored with any weight up to the period's end

    @property
    def empty(self) -> bool:
        """No health data at all in the period (such a period gets no report)."""
        return not self.readings and not self.weights and self.doses_due == 0 and not self.medications


def _aware(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _number(value: Any, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if low <= value <= high else None


def _text(value: Any, limit: int = 300) -> str | None:
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None


def _in_period(collection, p: Period):
    query = collection.where(filter=FieldFilter("at", ">=", p.start)).where(filter=FieldFilter("at", "<", p.end))
    return [s.to_dict() or {} for s in query.order_by("at").stream()]


def profile(db, uid: str) -> Profile:
    d = db.collection("users").document(uid).get()
    data = (d.to_dict() or {}) if d.exists else {}
    born = None
    try:
        born = date.fromisoformat(data["dateOfBirth"]) if isinstance(data.get("dateOfBirth"), str) else None
    except ValueError:
        born = None
    return Profile(_text(data.get("fullName"), 120) or "", born, _text(data.get("diabetesType"), 60))


def readings(db, uid: str, p: Period) -> list[Reading]:
    out = []
    for d in _in_period(db.collection("patients").document(uid).collection("readings"), p):
        at, value = _aware(d.get("at")), _number(d.get("value"), 20, 600)
        if at is None or value is None:
            continue
        source = d.get("source") if isinstance(d.get("source"), str) else "manual"
        if source.lower() == SIMULATOR_SOURCE:
            continue  # sensor simulator readings are test data: they are never part of a patient's report
        timing = d.get("timing") if d.get("timing") in TIMINGS else None
        out.append(Reading(at, value, source.lower() in CGM_SOURCES, timing, _text(d.get("note")), source.lower()))
    return out


def weights(db, uid: str, p: Period) -> list[Weight]:
    out = []
    for d in _in_period(db.collection("patients").document(uid).collection("weights"), p):
        at, kg = _aware(d.get("at")), _number(d.get("kg"), 2, 300)
        if at is None or kg is None:
            continue
        source = d.get("source") if d.get("source") in ("mi_scale_2", "manual") else "manual"
        out.append(Weight(at, kg, _number(d.get("heightCm"), 50, 250), source))
    return out


def latest_height(db, uid: str, before: datetime) -> float | None:
    """The newest height the patient stored with a weight, before ``before`` (also before the period)."""
    query = (
        db.collection("patients").document(uid).collection("weights")
        .where(filter=FieldFilter("at", "<", before)).order_by("at", direction="DESCENDING").limit(50)
    )
    for s in query.stream():
        h = _number((s.to_dict() or {}).get("heightCm"), 50, 250)
        if h is not None:
            return h
    return None


def _dose_text(p: dict[str, Any]) -> str:
    dose, unit = p.get("dose"), p.get("unit")
    if isinstance(dose, (int, float)) and not isinstance(dose, bool):
        return f"{dose:g} {unit}".strip() if isinstance(unit, str) else f"{dose:g}"
    return ""


def medications(db, uid: str, p: Period, zone: tzinfo, *, now: datetime) -> tuple[list[Medication], int, int]:
    """(medications in effect during the period with their own dose counts, doses due, doses taken), from every
    doctor's prescriptions."""
    conversations = db.collection("conversations").where(filter=FieldFilter("patientUid", "==", uid)).stream()
    since_day = (p.start_day - timedelta(days=1)).isoformat()
    dose_logs = (
        db.collection("patients").document(uid).collection("doses").where(filter=FieldFilter("day", ">=", since_day))
    )
    logs = [s.to_dict() or {} for s in dose_logs.stream()]
    taken = dose_service.taken_keys(logs)
    meds: dict[tuple, Medication] = {}
    due = took = 0
    for conv in conversations:
        doctor_uid = (conv.to_dict() or {}).get("doctorUid")
        prescriptions = [
            s.to_dict() or {}
            for s in db.collection("conversations").document(conv.id).collection("prescriptions").stream()
        ]
        if not prescriptions or not isinstance(doctor_uid, str):
            continue
        consultations = (
            db.collection("doctors").document(doctor_uid).collection("patients").document(uid)
            .collection("consultations").stream()
        )
        consultation_at = {s.id: (s.to_dict() or {}).get("at") for s in consultations}
        active = set(dose_service.versions_in(prescriptions, consultation_at, zone, start=p.start, end=p.end))
        by_version: dict[str, Medication] = {}
        for rx in prescriptions:
            if rx.get("versionId") not in active:
                continue
            drug = rx.get("drugName") if isinstance(rx.get("drugName"), str) else "?"
            times = tuple(t for t in (rx.get("times") or []) if isinstance(t, str))
            key = (drug, _dose_text(rx), rx.get("frequency") or "")
            med = meds.setdefault(
                key,
                Medication(drug, _dose_text(rx), rx.get("frequency") or "", "insulin" in drug.lower(), times,
                           rx.get("route") if isinstance(rx.get("route"), str) else ""),
            )
            by_version[rx.get("versionId")] = med
        # The period is [start, end) by the dose's SCHEDULED time. The grace only delays the evaluation: the schedule
        # is evaluated as at ``settled_at`` (end + 3 h; earlier only for a test report, whose window ends now, so a
        # dose that has not happened yet is never counted as missed). A dose due late on the last day counts (taken
        # if the patient marked it, missed if not), while a dose scheduled at or after the end belongs to the next
        # period, even if it was marked during the grace. The window is one day wider than the period and trimmed
        # exactly here, so it never depends on the grace's length; each scheduled slot is one entry, counted once.
        first, last = p.start.timestamp(), p.end.timestamp()
        evaluated_at = min(settled_at(p), now)
        schedule = dose_service.build_doses(
            prescriptions, consultation_at, taken, now=evaluated_at, zone=zone, days=(p.end_day - p.start_day).days + 1
        )
        for dose in schedule:
            if first <= dose["at"] < last:
                due += 1
                took += dose["taken"] is True
                med = by_version.get(dose["ver"])
                if med is not None:
                    med.due += 1
                    med.taken += dose["taken"] is True
    return sorted(meds.values(), key=lambda m: m.drug.lower()), due, took


def settled_at(p: Period) -> datetime:
    """When a period's data is final: its end plus the dose schedule's grace (a dose due at 22:00 on the last day may
    still be marked as taken until 01:00). The job reports a period only from this moment on."""
    return p.end + dose_service.GRACE


class PeriodNotSettled(Exception):
    """The period's data is not final yet (before ``settled_at``): reporting it now would count doses that can still
    be marked as taken as missed."""


def collect(db, uid: str, p: Period, zone: tzinfo, *, now: datetime, require_settled: bool = True) -> PeriodData:
    """The period's stored data. Refuses to run before the period has settled (``PeriodNotSettled``), except for a
    test report (``require_settled=False``), whose window ends now."""
    if require_settled and now < settled_at(p):
        raise PeriodNotSettled(f"period {p.start_day} settles at {settled_at(p).isoformat()}")
    meds, due, took = medications(db, uid, p, zone, now=now)
    ws = weights(db, uid, p)
    height = next((w.height_cm for w in sorted(ws, key=lambda w: w.at, reverse=True) if w.height_cm), None)
    return PeriodData(
        p,
        readings(db, uid, p),
        ws,
        meds,
        due,
        took,
        profile(db, uid),
        height if height is not None else latest_height(db, uid, p.start),
    )
