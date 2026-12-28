"""app/services/patient_time_zone.py: checking IANA names, the explicit fallback, and UTC -> local dates.

Dates of daylight-saving changes are written out only for America/New_York (fixed by US law). For Asia/Hebron and
America/Santiago, whose dates change from year to year by decision, the tests check properties instead, so a newer
tzdata release does not break them.
"""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.core.config import settings
from app.services.patient_time_zone import (
    FALLBACK_TIME_ZONE,
    InvalidTimeZone,
    ResolvedTimeZone,
    is_valid_time_zone,
    local_date,
    local_day_bounds,
    resolve_time_zone,
    to_local,
    validate_time_zone,
)

UTC = timezone.utc
HEBRON = ZoneInfo("Asia/Hebron")
NEW_YORK = ZoneInfo("America/New_York")


def utc(*args):
    return datetime(*args, tzinfo=UTC)


# --- validation --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", [
    "Asia/Hebron", "Asia/Gaza", "Asia/Jerusalem", "Europe/Berlin", "America/New_York",
    "America/Argentina/Buenos_Aires", "Asia/Kolkata", "UTC", "Etc/GMT+3",
])
def test_valid_iana_names_are_accepted_unchanged(name):
    assert validate_time_zone(name) == name
    assert is_valid_time_zone(name)


@pytest.mark.parametrize("name", [
    "",
    " ",
    " Asia/Hebron",           # no trimming: stored exactly as checked
    "Asia/Hebron ",
    "Asia/Hebron\n",
    "Asia/Hebron\x00",
    "asia/hebron",            # wrong case (would load on a case-insensitive disk)
    "ASIA/HEBRON",
    "Hebron",
    "Mars/Olympus_Mons",
    "Asia/Hebron/",
    "Asia//Hebron",
    "/Asia/Hebron",
    "../../etc/passwd",
    "/etc/localtime",
    "C:\\Windows\\Temp",
    "+03:00",
    "GMT+3",                  # only Etc/GMT+3 exists
    "Asia/" + "x" * 70,       # too long
    "Asia/Héb",
])
def test_invalid_names_are_rejected(name):
    with pytest.raises(InvalidTimeZone):
        validate_time_zone(name)
    assert not is_valid_time_zone(name)


@pytest.mark.parametrize("value", [None, 3, 3.5, True, ["Asia/Hebron"], {"tz": "Asia/Hebron"}, b"Asia/Hebron"])
def test_non_text_is_rejected(value):
    with pytest.raises(InvalidTimeZone):
        validate_time_zone(value)


# --- resolution and the explicit fallback ------------------------------------------------------------------------

def test_the_fallback_is_asia_hebron_and_not_tied_to_the_clinic_setting(monkeypatch):
    assert FALLBACK_TIME_ZONE == "Asia/Hebron"
    monkeypatch.setattr(settings, "CLINIC_TIMEZONE", "Europe/London")
    assert resolve_time_zone({}).name == "Asia/Hebron"


def test_a_saved_valid_zone_is_preferred():
    r = resolve_time_zone({"role": "patient", "timeZone": "Europe/Berlin"})
    assert r == ResolvedTimeZone("Europe/Berlin", "saved", None)
    assert not r.is_fallback
    assert r.zone == ZoneInfo("Europe/Berlin")


def test_a_saved_asia_hebron_is_saved_not_fallback():
    r = resolve_time_zone({"timeZone": "Asia/Hebron"})
    assert (r.name, r.source, r.fallback_reason) == ("Asia/Hebron", "saved", None)


@pytest.mark.parametrize("profile", [
    None,                                                        # no profile document
    {},
    {"role": "patient", "email": "a@b.c", "fullName": "Old"},    # a profile made before time zones existed
    {"timeZone": None},
    {"timeZone": ""},
])
def test_no_saved_zone_uses_the_fallback_and_says_so(profile):
    r = resolve_time_zone(profile)
    assert (r.name, r.source, r.fallback_reason) == ("Asia/Hebron", "fallback", "not_set")
    assert r.is_fallback


@pytest.mark.parametrize("saved", ["asia/hebron", "Mars/Olympus_Mons", "+03:00", " Asia/Hebron", 7, ["Asia/Hebron"]])
def test_an_invalid_saved_zone_is_never_used(saved):
    # The app can write users/{uid} straight to Firestore, so a stored value is checked again here.
    r = resolve_time_zone({"timeZone": saved})
    assert (r.name, r.source, r.fallback_reason) == ("Asia/Hebron", "fallback", "invalid_saved")


# --- UTC -> local date -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("moment,expected_local", [
    # winter, +02:00
    (utc(2026, 1, 15, 21, 59), datetime(2026, 1, 15, 23, 59)),
    (utc(2026, 1, 15, 22, 0), datetime(2026, 1, 16, 0, 0)),
    (utc(2026, 1, 15, 22, 30), datetime(2026, 1, 16, 0, 30)),
    # summer, +03:00
    (utc(2026, 7, 15, 20, 59), datetime(2026, 7, 15, 23, 59)),
    (utc(2026, 7, 15, 21, 0), datetime(2026, 7, 16, 0, 0)),
    (utc(2026, 7, 15, 21, 30), datetime(2026, 7, 16, 0, 30)),
])
def test_asia_hebron_meals_near_local_midnight(moment, expected_local):
    for zone in (HEBRON, resolve_time_zone({"timeZone": "Asia/Hebron"}), resolve_time_zone({})):
        local = to_local(moment, zone)
        assert local.replace(tzinfo=None) == expected_local
        assert local_date(moment, zone) == expected_local.date()


def test_asia_hebron_uses_the_offset_of_the_season():
    assert to_local(utc(2026, 1, 15, 12), HEBRON).utcoffset() == timedelta(hours=2)
    assert to_local(utc(2026, 7, 15, 12), HEBRON).utcoffset() == timedelta(hours=3)


@pytest.mark.parametrize("zone_name,moment,expected", [
    # the same UTC moment is a different local day in different zones
    ("America/New_York", utc(2026, 1, 16, 3, 0), date(2026, 1, 15)),    # 22:00 the day before
    ("Asia/Hebron", utc(2026, 1, 16, 3, 0), date(2026, 1, 16)),
    ("Asia/Tokyo", utc(2026, 1, 15, 15, 30), date(2026, 1, 16)),         # 00:30 the next day
    ("Asia/Hebron", utc(2026, 1, 15, 15, 30), date(2026, 1, 15)),
    ("Asia/Kolkata", utc(2026, 1, 15, 18, 29), date(2026, 1, 15)),       # +05:30: 23:59
    ("Asia/Kolkata", utc(2026, 1, 15, 18, 30), date(2026, 1, 16)),       # 00:00
    ("UTC", utc(2026, 1, 15, 23, 59), date(2026, 1, 15)),
])
def test_another_zone_gives_its_own_local_date(zone_name, moment, expected):
    assert local_date(moment, resolve_time_zone({"timeZone": zone_name})) == expected


def test_a_moment_with_another_offset_is_converted_too():
    plus5 = timezone(timedelta(hours=5))
    moment = datetime(2026, 1, 16, 3, 0, tzinfo=plus5)   # = 2026-01-15 22:00 UTC = 00:00 in Hebron
    assert local_date(moment, HEBRON) == date(2026, 1, 16)


def test_a_naive_moment_is_refused():
    with pytest.raises(ValueError):
        local_date(datetime(2026, 1, 15, 22, 30), HEBRON)
    with pytest.raises(TypeError):
        local_date(date(2026, 1, 15), HEBRON)


# --- daylight saving ---------------------------------------------------------------------------------------------

def test_new_york_spring_forward():
    # 2026-03-08 02:00 EST -> 03:00 EDT (07:00 UTC)
    before, after = to_local(utc(2026, 3, 8, 6, 59), NEW_YORK), to_local(utc(2026, 3, 8, 7, 0), NEW_YORK)
    assert (before.hour, before.minute, before.utcoffset()) == (1, 59, timedelta(hours=-5))
    assert (after.hour, after.minute, after.utcoffset()) == (3, 0, timedelta(hours=-4))
    assert before.date() == after.date() == date(2026, 3, 8)


def test_new_york_fall_back_repeated_hour_keeps_the_right_day():
    # 2026-11-01 02:00 EDT -> 01:00 EST (06:00 UTC); 01:30 happens twice, both on Nov 1
    first, second = to_local(utc(2026, 11, 1, 5, 30), NEW_YORK), to_local(utc(2026, 11, 1, 6, 30), NEW_YORK)
    assert (first.hour, first.minute, first.fold) == (1, 30, 0)
    assert (second.hour, second.minute, second.fold) == (1, 30, 1)
    assert first.date() == second.date() == date(2026, 11, 1)


def test_a_fixed_offset_would_get_the_day_wrong_but_the_zone_does_not():
    # 00:30 on Nov 1 in New York is still EDT (-4); a fixed -5 offset would say Oct 31.
    moment = utc(2026, 11, 1, 4, 30)
    assert local_date(moment, NEW_YORK) == date(2026, 11, 1)
    assert moment.astimezone(timezone(timedelta(hours=-5))).date() == date(2026, 10, 31)


def test_new_york_day_bounds_follow_the_clock_changes():
    def hours(day):
        start, end = local_day_bounds(day, NEW_YORK)
        return (end - start) / timedelta(hours=1)

    assert hours(date(2026, 3, 8)) == 23
    assert hours(date(2026, 11, 1)) == 25
    assert hours(date(2026, 7, 1)) == 24
    assert local_day_bounds(date(2026, 1, 15), NEW_YORK) == (utc(2026, 1, 15, 5), utc(2026, 1, 16, 5))


def _days_of(year):
    day = date(year, 1, 1)
    while day.year == year:
        yield day
        day += timedelta(days=1)


@pytest.mark.parametrize("zone_name", ["Asia/Hebron", "America/New_York", "America/Santiago", "Europe/Berlin",
                                       "Asia/Tokyo", "Asia/Kolkata", "UTC"])
def test_day_bounds_cover_every_moment_of_the_year_exactly_once(zone_name):
    tz = ZoneInfo(zone_name)
    resolved = resolve_time_zone({"timeZone": zone_name})
    previous_end = None
    for day in _days_of(2026):
        start, end = local_day_bounds(day, resolved)
        assert start.tzinfo is not None and start.utcoffset() == timedelta(0)
        assert start < end
        assert local_date(start, tz) == day                                   # the first moment is that day
        assert local_date(end - timedelta(microseconds=1), tz) == day          # so is the last
        assert local_date(start - timedelta(microseconds=1), tz) == day - timedelta(days=1)
        assert previous_end is None or start == previous_end                  # no gap, no overlap
        assert (end - start) in (timedelta(hours=23), timedelta(hours=24), timedelta(hours=25))
        previous_end = end


def _day_lengths(zone_name, year=2026):
    tz = ZoneInfo(zone_name)
    lengths = {}
    for day in _days_of(year):
        start, end = local_day_bounds(day, tz)
        lengths[day] = (end - start) / timedelta(hours=1)
    return lengths


def test_asia_hebron_has_one_short_and_one_long_day():
    lengths = _day_lengths("Asia/Hebron")
    assert sorted(h for h in lengths.values() if h != 24) == [23, 25]


def test_asia_hebron_meals_around_its_clock_changes():
    """Whatever days tzdata gives for the change: a meal just before and just after it keeps the right day."""
    for day, hours in _day_lengths("Asia/Hebron").items():
        if hours == 24:
            continue
        start, end = local_day_bounds(day, HEBRON)
        for moment in (start, start + timedelta(minutes=30), end - timedelta(minutes=1)):
            assert local_date(moment, HEBRON) == day
        assert local_date(start - timedelta(minutes=1), HEBRON) == day - timedelta(days=1)
        assert local_date(end, HEBRON) == day + timedelta(days=1)


def test_a_day_whose_midnight_is_skipped_starts_after_the_gap():
    """America/Santiago moves its clocks at midnight; on that day 00:00 does not exist."""
    tz = ZoneInfo("America/Santiago")
    gap_days = [d for d in _days_of(2026) if local_day_bounds(d, tz)[0].astimezone(tz).time() != time(0, 0)]
    if not gap_days:
        pytest.skip("this tzdata has no skipped midnight for America/Santiago in 2026")
    for day in gap_days:
        start, end = local_day_bounds(day, tz)
        assert start.astimezone(tz).date() == day
        assert start.astimezone(tz).time() == time(1, 0)
        assert (end - start) == timedelta(hours=23)
        assert local_date(start - timedelta(microseconds=1), tz) == day - timedelta(days=1)
