"""Reporting periods: consecutive 14-day blocks from a patient's anchor day.

Days are local days of the clinic's time zone (``CLINIC_TIMEZONE``). A period runs from local midnight of its first
day to local midnight 14 days later, so a daylight-saving change makes a period 1 hour shorter or longer but never
moves its days. Period ``k`` of a patient is always the same days, so it always has the same report id: that is
what makes a report exactly-once (see the job).

A period is reported only once it has fully ended: the first report comes after 14 complete days.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo

PERIOD_DAYS = 14


@dataclass(frozen=True)
class Period:
    index: int  # 0 = the first period from the anchor day
    start_day: date  # first local day (included)
    end_day: date  # the local day after the period (excluded)
    zone: tzinfo

    @property
    def start(self) -> datetime:
        """Local midnight starting the period (time-zone aware)."""
        return datetime.combine(self.start_day, time.min, self.zone)

    @property
    def end(self) -> datetime:
        """Local midnight ending the period (excluded)."""
        return datetime.combine(self.end_day, time.min, self.zone)

    @property
    def last_day(self) -> date:
        return self.end_day - timedelta(days=1)

    def contains(self, moment: datetime) -> bool:
        return self.start <= moment < self.end


def period(anchor: date, index: int, zone: tzinfo) -> Period:
    """Period number ``index`` (0, 1, 2...) counted from the ``anchor`` day."""
    if index < 0:
        raise ValueError("a period index is 0 or more")
    start = anchor + timedelta(days=index * PERIOD_DAYS)
    return Period(index, start, start + timedelta(days=PERIOD_DAYS), zone)


def completed_periods(anchor: date, now: datetime, zone: tzinfo) -> list[Period]:
    """Every period that has fully ended at ``now``, oldest first (none during the first 14 days)."""
    out = []
    i = 0
    while True:
        p = period(anchor, i, zone)
        if p.end > now:
            return out
        out.append(p)
        i += 1


def previous(p: Period, anchor: date) -> Period | None:
    """The period before ``p`` (for comparisons), or None for the first one."""
    return period(anchor, p.index - 1, p.zone) if p.index > 0 else None


def report_id(patient_uid: str, p: Period) -> str:
    """The id of the report of period ``p``: the same period always gives the same id."""
    return f"{patient_uid}_{p.start_day.isoformat()}"
