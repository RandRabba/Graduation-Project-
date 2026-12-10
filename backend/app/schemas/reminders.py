"""A reminder the doctor sets for a linked patient, and how it maps to what the Patient App reads.

The Patient App reads ``patients/{uid}/reminders`` (patient_interface/lib/firestore_reminders.dart):
``category`` is one of its four categories and ``repeat`` one of its ``ReminderRepeat`` names. The
dashboard uses its own keys (``type``, ``rep``); the maps below translate both ways.
"""

import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

# Dashboard reminder type -> Patient App category (patient_interface/lib/reminders_screen.dart)
CATEGORY_OF_TYPE = {"glu": "glucose", "meal": "meal", "appt": "appointment", "custom": "general"}
TYPE_OF_CATEGORY = {category: kind for kind, category in CATEGORY_OF_TYPE.items()}
# Dashboard repeat key -> Patient App ReminderRepeat name (patient_interface/lib/models.dart)
REPEAT_OF_REP = {"once": "none", "daily": "daily", "weekly": "weekly"}
REP_OF_REPEAT = {repeat: rep for rep, repeat in REPEAT_OF_REP.items()}

TITLE_MAX = 120
NOTES_MAX = 500


class ReminderIn(BaseModel):
    """What the dashboard's reminder form sends. Unknown fields (such as a client id) are ignored."""

    model_config = ConfigDict(extra="ignore")

    type: Literal["glu", "meal", "appt", "custom"]
    title: str = Field(max_length=TITLE_MAX)
    at: StrictInt = Field(description="When it is due, Unix seconds; must be in the future")
    rep: Literal["once", "daily", "weekly"]
    notes: str = Field("", max_length=NOTES_MAX)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("The title is empty")
        return value

    @field_validator("notes")
    @classmethod
    def _notes(cls, value: str) -> str:
        return value.strip()

    @field_validator("at")
    @classmethod
    def _in_the_future(cls, value: int) -> int:
        if value <= time.time():
            raise ValueError("The reminder time must be later than now")
        if value > time.time() + 5 * 366 * 86400:
            raise ValueError("The reminder time is too far ahead")
        return value
