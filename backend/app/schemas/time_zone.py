"""The signed-in patient's time zone (``GET`` / ``PUT /me/time-zone``)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services.patient_time_zone import MAX_NAME_LENGTH, InvalidTimeZone, validate_time_zone


class TimeZoneIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timeZone: str = Field(max_length=MAX_NAME_LENGTH)

    @field_validator("timeZone")
    @classmethod
    def iana_name(cls, value: str) -> str:
        try:
            return validate_time_zone(value)
        except InvalidTimeZone as e:
            raise ValueError(str(e)) from None


class TimeZoneOut(BaseModel):
    # The zone the backend uses for this patient's local dates.
    timeZone: str
    # "saved": the patient's own; "fallback": none saved (or the saved one is not valid), Asia/Hebron is used.
    source: Literal["saved", "fallback"]
    fallbackReason: Literal["not_set", "invalid_saved"] | None = None
