"""Which doses a patient should have taken, and which of them were taken.

The doctor's prescriptions say "08:00 and 19:00 every day from this consultation until it is replaced", and
the Patient App records only the doses the patient marked as taken (``patients/{uid}/doses``, see
``firebase/README.md``). The doses the dashboard needs for the adherence are worked out here: every slot that
was due in the last days, and whether a logged dose covers it. A slot that was due and has no logged dose is a
missed dose.

Dose times are wall-clock times ("08:00"), read in the clinic's time zone (``CLINIC_TIMEZONE``). The patient's
log says the day and the time of the slot it covers ("2026-11-30", "08:00") rather than an absolute time, so a log
still matches its slot when the patient's phone is in another zone.

Kept free of FastAPI and Firestore so it can be tested on plain dictionaries.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

# The dose times of doctor_dashboard/js/core/medications.js (TIMING), by their names
SLOT_NAMES = {
    "07:30": "before_breakfast",
    "08:00": "with_breakfast",
    "13:00": "with_lunch",
    "19:00": "with_dinner",
    "22:00": "bedtime",
}

# A dose that is not logged is only counted as missed this long after its time, so the dashboard does not show a
# missed dose at 08:05 for a patient who takes it at 08:30
GRACE = timedelta(hours=3)


def load_zone(name: str) -> tzinfo:
    """The time zone called ``name``; UTC (with a warning) when this computer does not know the name."""
    try:
        return ZoneInfo(name)
    except Exception:  # unknown name, or no time zone data on this computer (Windows without ``tzdata``)
        logger.warning("Time zone %r is not available (install the tzdata package); using UTC for the doses.", name)
        return timezone.utc


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _clock(value: Any) -> time | None:
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        return None
    try:
        return time(int(value[:2]), int(value[3:]))
    except ValueError:
        return None


@dataclass(frozen=True)
class _Version:
    rx: str
    version: str
    frequency: str
    times: tuple[time, ...]
    start_at: datetime
    end_at: datetime | None

    @property
    def start_day(self) -> date:
        return self.start_at.date()


def _versions(prescriptions: list[dict[str, Any]], consultation_at: dict[str, Any], zone: tzinfo) -> list[_Version]:
    """The prescription versions with the moment each one starts and ends.

    A version starts when its consultation took place (the stored version only has the day). It ends when the
    next version of the same prescription line starts, or on its end day, whichever comes first.
    """
    parsed = []
    for p in prescriptions:
        rx, version, start_day = p.get("prescriptionId"), p.get("versionId"), _day(p.get("startDate"))
        if not isinstance(rx, str) or not isinstance(version, str) or start_day is None:
            continue
        at = consultation_at.get(p.get("consultationId"))
        if isinstance(at, int) and not isinstance(at, bool):
            start_at = datetime.fromtimestamp(at, zone)
        else:
            start_at = datetime.combine(start_day, time.min, zone)
        end_day = _day(p.get("endDate"))
        end_at = datetime.combine(end_day, time.min, zone) if end_day else None
        if end_at is None and p.get("status") in ("replaced", "stopped"):
            end_at = start_at  # ended, and nobody says when: no doses count
        times = p.get("times")
        clocks = sorted({c for c in (_clock(t) for t in times) if c} if isinstance(times, list) else set())
        parsed.append((rx, version, p.get("frequency") or "", tuple(clocks), start_at, end_at))

    by_line = defaultdict(list)
    for item in parsed:
        by_line[item[0]].append(item)
    out = []
    for line in by_line.values():
        line.sort(key=lambda item: item[4])
        for i, (rx, version, frequency, clocks, start_at, end_at) in enumerate(line):
            later = [item[4] for item in line[i + 1 :] if item[4] > start_at]
            ends = [e for e in (end_at, later[0] if later else None) if e is not None]
            out.append(_Version(rx, version, frequency, clocks, start_at, min(ends) if ends else None))
    return out


def taken_keys(logs: list[dict[str, Any]]) -> set[tuple[str, str, str]]:
    """``(version, day, "HH:MM")`` of every dose the patient logged as taken."""
    keys = set()
    for log in logs:
        version, day, clock = log.get("versionId"), log.get("day"), log.get("time")
        if log.get("taken") is True and isinstance(version, str) and _day(day) and _clock(clock):
            keys.add((version, day, clock))
    return keys


def build_doses(
    prescriptions: list[dict[str, Any]],
    consultation_at: dict[str, Any],
    taken: set[tuple[str, str, str]],
    *,
    now: datetime,
    zone: tzinfo,
    days: int,
) -> list[dict[str, Any]]:
    """The doses due in the last ``days`` days, oldest first: ``{rx, ver, at, slot, taken}``.

    Only slots whose time has come count (a slot later today is not missed yet), and a slot that is not logged
    waits ``GRACE`` before it counts as missed. Medicines taken "as needed" have no schedule. A weekly medicine is due
    on the same weekday as the day it started.
    """
    now = now.astimezone(zone)
    first_day = (now - timedelta(days=days)).date()
    doses = []
    for v in _versions(prescriptions, consultation_at, zone):
        if v.frequency == "as_needed" or not v.times:
            continue
        day = max(first_day, v.start_day)
        while day <= now.date():
            if v.frequency != "weekly" or (day - v.start_day).days % 7 == 0:
                for t in v.times:
                    due = datetime.combine(day, t, zone)
                    if due < v.start_at or (v.end_at is not None and due >= v.end_at) or due > now:
                        continue
                    clock = t.strftime("%H:%M")
                    was_taken = (v.version, day.isoformat(), clock) in taken
                    if not was_taken and due + GRACE > now:
                        continue
                    doses.append(
                        {"rx": v.rx, "ver": v.version, "at": int(due.timestamp()), "slot": SLOT_NAMES.get(clock, clock), "taken": was_taken}
                    )
            day += timedelta(days=1)
    return sorted(doses, key=lambda d: (d["at"], d["ver"]))


def versions_in(
    prescriptions: list[dict[str, Any]],
    consultation_at: dict[str, Any],
    zone: tzinfo,
    *,
    start: datetime,
    end: datetime,
) -> list[str]:
    """The ids of the prescription versions that were in effect at some moment in ``[start, end)``.

    The same start and end as the dose schedule above (``_versions``), so a report and the adherence agree.
    """
    return [
        v.version
        for v in _versions(prescriptions, consultation_at, zone)
        if v.start_at < end and (v.end_at is None or v.end_at > start) and (v.end_at is None or v.end_at > v.start_at)
    ]
