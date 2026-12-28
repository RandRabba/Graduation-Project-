"""The patient's time zone, and the patient's local date of a UTC moment.

Every moment stays stored in UTC (Firestore Timestamps). The local date is worked out when it is needed: the UTC
moment is converted with the patient's IANA time zone (``Asia/Hebron``, ``Europe/Berlin``...), so a meal eaten at
00:30 in Hebron belongs to that local day even though it is still the day before in UTC. ``zoneinfo`` applies the
daylight-saving rules of the zone, so the offset is the one in force at that moment (+02:00 in winter and +03:00 in
summer for ``Asia/Hebron``), not a fixed one.

Where the zone comes from
-------------------------
* ``users/{uid}.timeZone``: the IANA name the Patient App detected on the phone and saved through
  ``PUT /api/v1/me/time-zone`` (checked here before it is stored).
* Otherwise the temporary fallback :data:`FALLBACK_TIME_ZONE` (``Asia/Hebron``). A fallback is never silent:
  :class:`ResolvedTimeZone` says ``source="fallback"`` and why (``not_set`` or ``invalid_saved``).

A saved value is checked again when it is read: the profile document can also be written by the app straight to
Firestore (``firebase/firestore.rules`` only checks the owner, the role and the email), so a value that did not come
through the endpoint is never trusted.

Valid names are the keys of the IANA time zone database this server has (``zoneinfo.available_timezones()``, from the
``tzdata`` package on Windows), spelled exactly, in the ``Area/Location`` form (``Asia/Hebron``, ``Etc/GMT+3``) or
``UTC``: ``asia/hebron`` is refused, because on a computer whose files ignore case it would otherwise load, and so
are the database's old one-word aliases (``EST``, ``EET``, ``CET``, ``GMT``...), which are abbreviations rather
than a place's zone. A UTC offset (``+03:00``) is never a zone name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from typing import Any, Literal
from zoneinfo import ZoneInfo, available_timezones

# The approved temporary fallback for a patient without a (valid) saved time zone. Deliberately fixed here and not
# read from CLINIC_TIMEZONE (which the dose schedule uses and a deployment may change).
FALLBACK_TIME_ZONE = "Asia/Hebron"

# Field of users/{uid}.
PROFILE_FIELD = "timeZone"
PROFILE_UPDATED_FIELD = "timeZoneUpdatedAt"

# The longest IANA name is about 30 characters; anything much longer is not a zone name.
MAX_NAME_LENGTH = 64
_NAME_RE = re.compile(r"[A-Za-z0-9_+\-]+(?:/[A-Za-z0-9_+\-]+)*")
# The only name without an "Area/" part that is accepted.
SINGLE_WORD_NAMES = frozenset({"UTC"})

TimeZoneSource = Literal["saved", "fallback"]
FallbackReason = Literal["not_set", "invalid_saved"]


class InvalidTimeZone(ValueError):
    """Not a time zone name of the IANA database."""


@lru_cache(maxsize=1)
def _known_names() -> frozenset[str]:
    return frozenset(available_timezones())


def validate_time_zone(name: Any) -> str:
    """``name`` unchanged when it is an IANA time zone name this server knows; otherwise :class:`InvalidTimeZone`.

    No trimming and no change of case: the name is stored exactly as checked.
    """
    if not isinstance(name, str):
        raise InvalidTimeZone("the time zone must be text")
    if not name or len(name) > MAX_NAME_LENGTH or not _NAME_RE.fullmatch(name):
        raise InvalidTimeZone("not an IANA time zone name")
    if "/" not in name and name not in SINGLE_WORD_NAMES:
        # EST, EET, CET, MST, GMT, Zulu, Egypt...: old aliases kept in the database for compatibility. They read as
        # abbreviations or countries, not as a place's zone, so a phone or a patient is never trusted with them.
        raise InvalidTimeZone("not an Area/Location IANA time zone name")
    if name not in _known_names():
        raise InvalidTimeZone("unknown IANA time zone name")
    return name


def is_valid_time_zone(name: Any) -> bool:
    try:
        validate_time_zone(name)
    except InvalidTimeZone:
        return False
    return True


@dataclass(frozen=True)
class ResolvedTimeZone:
    """The zone to use for one patient, and whether it is the patient's own or the fallback."""

    name: str
    source: TimeZoneSource
    fallback_reason: FallbackReason | None = None

    @property
    def is_fallback(self) -> bool:
        return self.source == "fallback"

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.name)


def resolve_time_zone(profile: dict[str, Any] | None) -> ResolvedTimeZone:
    """The saved zone of ``profile`` (the ``users/{uid}`` data) when it is valid, else the explicit fallback."""
    saved = (profile or {}).get(PROFILE_FIELD)
    if saved is None or saved == "":
        return ResolvedTimeZone(FALLBACK_TIME_ZONE, "fallback", "not_set")
    if not is_valid_time_zone(saved):
        return ResolvedTimeZone(FALLBACK_TIME_ZONE, "fallback", "invalid_saved")
    return ResolvedTimeZone(saved, "saved")


def _require_aware(moment: datetime) -> datetime:
    if not isinstance(moment, datetime):
        raise TypeError("expected a datetime")
    if moment.tzinfo is None or moment.utcoffset() is None:
        # A naive time could be UTC or local; guessing would put a meal on the wrong day.
        raise ValueError("the moment must carry its time zone (UTC)")
    return moment


def to_local(moment: datetime, zone: ResolvedTimeZone | ZoneInfo) -> datetime:
    """``moment`` (an aware datetime, normally UTC) as the patient's local wall-clock time."""
    tz = zone.zone if isinstance(zone, ResolvedTimeZone) else zone
    return _require_aware(moment).astimezone(tz)


def local_date(moment: datetime, zone: ResolvedTimeZone | ZoneInfo) -> date:
    """The patient's local calendar day of ``moment``.

    A UTC moment has exactly one local time, also on the days the clocks change, so this is never ambiguous.
    """
    return to_local(moment, zone).date()


def local_day_bounds(day: date, zone: ResolvedTimeZone | ZoneInfo) -> tuple[datetime, datetime]:
    """The UTC moments ``[start, end)`` of the patient's local calendar ``day``.

    Use it to ask for "everything of that local day" in UTC. A day on which the clocks change is 23 or 25 hours
    long, and this follows it. If local midnight does not exist that day (a zone that springs forward at 00:00),
    the day starts at the first local moment after the gap.
    """
    tz = zone.zone if isinstance(zone, ResolvedTimeZone) else zone
    return _local_midnight_utc(day, tz), _local_midnight_utc(day + timedelta(days=1), tz)


def _local_midnight_utc(day: date, tz: ZoneInfo) -> datetime:
    # fold=0: for a midnight that happens twice, the first one. For a midnight that is skipped, zoneinfo uses the
    # offset in force before the gap, which is exactly the instant the clocks jump, the first moment of the day.
    return datetime.combine(day, time(0, 0), tzinfo=tz).astimezone(timezone.utc)


# --- the time zone of one meal --------------------------------------------------------------------------------------
# A confirmed meal keeps the zone it was confirmed in (a snapshot), so a later change of the patient's zone (travel,
# a new phone setting) never moves an older meal to another local day.
MealTimeZoneSource = Literal["device", "profile", "fallback"]
# Shown for meals confirmed before snapshots existed: their zone is not known and is never guessed.
ZONE_UNKNOWN = "zone_unknown"


@dataclass(frozen=True)
class MealTimeZone:
    name: str
    source: MealTimeZoneSource


def resolve_meal_time_zone(device_time_zone: Any, profile: dict[str, Any] | None) -> MealTimeZone:
    """The zone to store with a meal being confirmed, by the approved priority:

    1. ``device_time_zone``: what the Patient App read on the phone when the meal was confirmed, if it is a valid
       IANA name (an offset such as ``+03:00``, an abbreviation such as ``EET`` that is not an IANA key, a wrong
       spelling or anything else is not used; the next source is taken instead);
    2. the patient's saved profile zone (``users/{uid}.timeZone``), if valid;
    3. the fallback ``Asia/Hebron``.

    The source is decided here, never by the client.
    """
    if is_valid_time_zone(device_time_zone):
        return MealTimeZone(device_time_zone, "device")
    resolved = resolve_time_zone(profile)
    return MealTimeZone(resolved.name, "fallback" if resolved.is_fallback else "profile")
