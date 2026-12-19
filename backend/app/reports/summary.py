"""What a report may show, from one period's stored data. Pure: no Firestore, no PDF.

A value is only computed when the data is sufficient; otherwise it is None and the reason is listed in
``missing``. Counts, lowest and highest are facts and are always shown when there is data.

Thresholds (kept here so they are easy to review):

* Glucose ranges: the international consensus on time in range (Battelino et al., Diabetes Care 2019): very low
  < 54, low 54-69, in range 70-180, high 181-250, very high > 250 mg/dL. Reports use these standard targets.
* Mean glucose and "readings in range" percentages: at least ``MIN_READINGS`` readings in the period.
* Time in Range and GMI: CGM data covering at least ``MIN_CGM_COVERAGE`` of the period (the same consensus), at
  ``CGM_INTERVAL_MIN`` minutes per reading. GMI = 3.31 + 0.02392 x mean CGM glucose (Bergenstal et al. 2018).
* Weight change: at least 2 weights in the period. BMI: only from the height stored with that weight.
* Period-over-period comparison of a value: only when both periods have that value.
* A glucose timing group (fasting, before / after a meal, random): its mean only with at least
  ``MIN_GROUP_READINGS`` readings; counts, lowest and highest always.
* Observations are statements of recorded facts (counts, changes, gaps), never diagnoses or advice.

The result is a plain JSON-safe dict, stored with the report (``summary``) so it can be audited and reproduced.
"""

from datetime import date, timedelta
from typing import Any

from app.reports.collect import TIMINGS, PeriodData, Reading

TEMPLATE_VERSION = 2

MIN_READINGS = 10
MIN_GROUP_READINGS = 5
MAX_TABLE_ROWS = 400  # manual readings listed one by one (sensor readings are summarized per day)
SIGNIFICANT_WEIGHT_CHANGE_KG = 2.0
MIN_CGM_COVERAGE = 0.70
CGM_INTERVAL_MIN = 5
# the consensus ranges, lowest first (see _band for their limits)
BANDS = ("very_low", "low", "in_range", "high", "very_high")
TARGET_LOW, TARGET_HIGH = 70, 180


def _band(value: float) -> str:
    if value < 54:
        return "very_low"
    if value < 70:
        return "low"
    if value <= 180:
        return "in_range"
    if value <= 250:
        return "high"
    return "very_high"


def _r1(v: float) -> float:
    return round(v + 1e-9, 1)


def _r0(v: float) -> int:
    """A whole number, half up, like the dashboard's Math.round and ``bmi`` below. Python's round() goes to the
    even number (182.5 -> 182), which made a mean differ by 1 from the dashboard. Glucose is never negative."""
    return int(v + 0.5 + 1e-9)


def _pct(n: int, of: int) -> float:
    return _r1(100 * n / of)


def bmi(kg: float, height_cm: float | None) -> float | None:
    """kg/m2 to one decimal (half up, as the apps); None without a height."""
    if height_cm is None:
        return None
    return int(kg / (height_cm / 100) ** 2 * 10 + 0.5) / 10


def glucose(readings: list[Reading], days: int) -> dict[str, Any]:
    n = len(readings)
    if n == 0:
        return {"count": 0, "status": "none"}
    values = [r.value for r in readings]
    cgm = [r for r in readings if r.cgm]
    out: dict[str, Any] = {
        "count": n,
        "manualCount": n - len(cgm),
        "cgmCount": len(cgm),
        "lowest": min(values),
        "highest": max(values),
        "mean": None,
        "bands": None,  # counts per range, with percentages when there are enough readings
        "cgmCoverage": None,
        "timeInRange": None,
        "gmi": None,
        "status": "insufficient" if n < MIN_READINGS else "ok",
    }
    counts = {key: 0 for key in BANDS}
    for v in values:
        counts[_band(v)] += 1
    out["bands"] = {
        key: {"n": counts[key], "pct": _pct(counts[key], n) if n >= MIN_READINGS else None} for key in BANDS
    }
    if n >= MIN_READINGS:
        out["mean"] = _r0(sum(values) / n)
    expected = days * 24 * 60 // CGM_INTERVAL_MIN
    if cgm:
        coverage = min(1.0, len(cgm) / expected)
        out["cgmCoverage"] = _r1(100 * coverage)
        if coverage >= MIN_CGM_COVERAGE:
            cgm_values = [r.value for r in cgm]
            in_bands = {key: 0 for key in BANDS}
            for v in cgm_values:
                in_bands[_band(v)] += 1
            out["timeInRange"] = {key: _pct(in_bands[key], len(cgm_values)) for key in BANDS}
            out["gmi"] = _r1(3.31 + 0.02392 * (sum(cgm_values) / len(cgm_values)))
    return out


def daily_means(readings: list[Reading], zone, first_day: date, days: int) -> list[dict[str, Any]]:
    """One point per local day that has readings (days without readings are left out, never interpolated)."""
    by_day: dict[date, list[float]] = {}
    for r in readings:
        by_day.setdefault(r.at.astimezone(zone).date(), []).append(r.value)
    out = []
    for i in range(days):
        d = first_day + timedelta(days=i)
        if d in by_day:
            vs = by_day[d]
            out.append({"day": d.isoformat(), "mean": _r0(sum(vs) / len(vs)), "n": len(vs)})
    return out


def weight(data: PeriodData) -> dict[str, Any]:
    ws = sorted(data.weights, key=lambda w: w.at)
    if not ws:
        return {"count": 0, "status": "none"}
    zone = data.period.zone
    rows = [
        {
            "at": w.at.astimezone(zone).isoformat(timespec="minutes"),
            "kg": w.kg,
            "heightCm": w.height_cm,
            "bmi": bmi(w.kg, w.height_cm),
            "source": w.source,
        }
        for w in ws
    ]
    first, last = rows[0], rows[-1]
    return {
        "count": len(rows),
        "readings": rows,
        "latest": last,
        "change": round(last["kg"] - first["kg"], 2) if len(rows) >= 2 else None,
        "status": "ok" if len(rows) >= 2 else "insufficient",
    }


def medications(data: PeriodData) -> dict[str, Any]:
    meds = [
        {
            "drug": m.drug,
            "dose": m.dose,
            "frequency": m.frequency,
            "times": list(m.times),
            "route": m.route,
            "insulin": m.insulin,
            "due": m.due,
            "taken": m.taken,
            "missed": m.missed,
            "pct": _pct(m.taken, m.due) if m.due > 0 else None,
        }
        for m in data.medications
    ]
    adherence = (
        {"due": data.doses_due, "taken": data.doses_taken, "pct": _pct(data.doses_taken, data.doses_due)}
        if data.doses_due > 0
        else None
    )
    return {
        "items": meds,
        "adherence": adherence,
        "status": "ok" if meds else "none",
    }


def by_timing(readings: list[Reading]) -> dict[str, Any]:
    """Manual readings by when they were taken, as the patient recorded it."""
    out = {}
    for key in (*TIMINGS, "unspecified"):
        vs = [r.value for r in readings if not r.cgm and (r.timing or "unspecified") == key]
        if not vs:
            continue
        out[key] = {
            "n": len(vs),
            "lowest": min(vs),
            "highest": max(vs),
            "mean": _r0(sum(vs) / len(vs)) if len(vs) >= MIN_GROUP_READINGS else None,
        }
    return out


def readings_table(readings: list[Reading], zone) -> dict[str, Any]:
    """The detailed readings: every manual reading (date, time, value, timing, note, source), at most
    ``MAX_TABLE_ROWS`` (newest kept), and sensor readings as one row per day (they come every 5 minutes)."""
    manual = [r for r in readings if not r.cgm]
    rows = [
        {
            "at": r.at.astimezone(zone).isoformat(timespec="minutes"),
            "value": r.value,
            "timing": r.timing,
            "note": r.note,
            "source": r.source,
        }
        for r in manual[-MAX_TABLE_ROWS:]
    ]
    by_day: dict[str, list[float]] = {}
    for r in readings:
        if r.cgm:
            by_day.setdefault(r.at.astimezone(zone).date().isoformat(), []).append(r.value)
    sensor = [
        {"day": d, "n": len(vs), "mean": _r0(sum(vs) / len(vs)), "lowest": min(vs), "highest": max(vs)}
        for d, vs in sorted(by_day.items())
    ]
    return {"manual": rows, "manualOmitted": max(0, len(manual) - MAX_TABLE_ROWS), "sensorDaily": sensor}


def patient_notes(readings: list[Reading], zone) -> list[dict[str, Any]]:
    """The notes the patient wrote with their readings (the only notes the system stores)."""
    return [
        {"at": r.at.astimezone(zone).isoformat(timespec="minutes"), "text": r.note, "value": r.value}
        for r in readings
        if r.note
    ]


def _age(born, on) -> int | None:
    if born is None or born > on:
        return None
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def observations(data: PeriodData, g: dict[str, Any], w: dict[str, Any], m: dict[str, Any]) -> list[dict[str, Any]]:
    """Objective statements about the recorded data (what was recorded, how much, what is missing). Never a
    diagnosis, a complication or advice."""
    p = data.period
    days = (p.end_day - p.start_day).days
    out: list[dict[str, Any]] = []
    if g["count"]:
        recorded = {r.at.astimezone(p.zone).date() for r in data.readings}
        without = days - len(recorded)
        if without > 0:
            out.append({"key": "days_without_glucose", "n": without, "days": days})
        if g["status"] == "insufficient":
            out.append({"key": "few_glucose_readings", "n": g["count"], "need": MIN_READINGS})
        low = g["bands"]["very_low"]["n"]
        high = g["bands"]["very_high"]["n"]
        if low:
            out.append({"key": "readings_below_54", "n": low})
        if high:
            out.append({"key": "readings_above_250", "n": high})
    else:
        out.append({"key": "no_glucose", "days": days})
    if w["count"] == 0:
        out.append({"key": "no_weight"})
    elif w["change"] is not None and abs(w["change"]) >= SIGNIFICANT_WEIGHT_CHANGE_KG:
        out.append({"key": "weight_changed", "kg": w["change"]})
    if m["adherence"]:
        missed = m["adherence"]["due"] - m["adherence"]["taken"]
        if missed:
            out.append({"key": "doses_not_marked", "n": missed, "due": m["adherence"]["due"]})
    elif m["status"] == "ok":
        out.append({"key": "no_scheduled_doses"})
    return out


def _compare(now: Any, before: Any) -> dict[str, Any] | None:
    if now is None or before is None:
        return None
    return {"current": now, "previous": before, "difference": round(now - before, 2)}


def summarize(
    data: PeriodData,
    previous: PeriodData | None = None,
    *,
    doctors: list[str] | None = None,
    reference: str | None = None,
    test: bool = False,
) -> dict[str, Any]:
    """The summary of one period. ``doctors``: the names of the doctors the report goes to; ``reference``: a short
    report reference (never a Firebase id); ``test``: a TEST REPORT (labelled everywhere)."""
    p = data.period
    days = (p.end_day - p.start_day).days
    g = glucose(data.readings, days)
    if g["count"]:
        g["daily"] = daily_means(data.readings, p.zone, p.start_day, days)
    w = weight(data)
    m = medications(data)

    missing = []
    if g["count"] == 0:
        missing.append("glucose_none")
    elif g["status"] == "insufficient":
        missing.append("glucose_insufficient")
    if g["count"] and g.get("timeInRange") is None:
        missing.append("tir_insufficient")
    if w["count"] == 0:
        missing.append("weight_none")
    elif w["change"] is None:
        missing.append("weight_change_insufficient")
    if w["count"] and w["latest"]["bmi"] is None:
        missing.append("bmi_no_height")
    if m["status"] == "none":
        missing.append("medications_none")
    elif m["adherence"] is None:
        missing.append("adherence_none")
    missing.append("meals_not_recorded")  # meals are not stored by the system yet
    missing.append("symptoms_not_recorded")  # the system has no symptom records

    comparison = None
    if previous is not None:
        pg = glucose(previous.readings, days)
        pw = weight(previous)
        pm = medications(previous)
        comparison = {
            "meanGlucose": _compare(g.get("mean"), pg.get("mean")),
            "inRangePct": _compare(
                (g.get("bands") or {}).get("in_range", {}).get("pct"),
                (pg.get("bands") or {}).get("in_range", {}).get("pct"),
            ),
            "timeInRange": _compare(
                (g.get("timeInRange") or {}).get("in_range"), (pg.get("timeInRange") or {}).get("in_range")
            ),
            "latestWeight": _compare(
                w["latest"]["kg"] if w["count"] else None, pw["latest"]["kg"] if pw["count"] else None
            ),
            "adherencePct": _compare(
                (m["adherence"] or {}).get("pct"), (pm["adherence"] or {}).get("pct")
            ),
        }
        if all(v is None for v in comparison.values()):
            comparison = None

    height = data.latest_height_cm
    prof = data.profile
    patient = {
        "name": prof.name,
        "dateOfBirth": prof.date_of_birth.isoformat() if prof.date_of_birth else None,
        "age": _age(prof.date_of_birth, p.last_day),
        "diabetesType": prof.diabetes_type,
        "heightCm": height,
        "doctors": sorted(d for d in (doctors or []) if d),
    }
    if g["count"]:
        g["byTiming"] = by_timing(data.readings)
        g["table"] = readings_table(data.readings, p.zone)
    if w["count"]:
        first, last = w["readings"][0], w["readings"][-1]
        w["first"] = first
        w["heightCm"] = height
        w["bmiLatest"] = bmi(last["kg"], last["heightCm"] or height)

    return {
        "templateVersion": TEMPLATE_VERSION,
        "test": test,
        "reference": reference,
        "patient": patient,
        "notes": patient_notes(data.readings, p.zone),
        "observations": observations(data, g, w, m),
        "period": {
            "index": p.index,
            "firstDay": p.start_day.isoformat(),
            "lastDay": p.last_day.isoformat(),
            "days": days,
            "timezone": getattr(p.zone, "key", str(p.zone)),
        },
        "targets": {"low": TARGET_LOW, "high": TARGET_HIGH, "source": "standard"},
        "glucose": g,
        "weight": w,
        "medications": m,
        "meals": {"status": "not_recorded"},
        "comparison": comparison,
        "missing": missing,
    }
