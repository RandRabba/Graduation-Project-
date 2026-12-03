"""Response shapes. Field names follow doctor_dashboard/js/data/http.js, so the
dashboard can use the answers without changes (camelCase where it uses it)."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class MeOut(BaseModel):
    uid: str
    email: str
    role: str
    name: str


class DoctorOut(BaseModel):
    id: str
    name: str
    email: str


class PatientOut(BaseModel):
    name: str
    age: int | None
    sex: str | None
    reportedType: str | None
    linkedAt: int | None  # Unix seconds


class ReadingOut(BaseModel):
    id: str
    v: float  # mg/dL
    at: int  # Unix seconds
    src: Literal["cgm", "manual"]
    type: Literal["FBS", "RBS", "PPBS"]


class SosOut(BaseModel):
    """One SOS call of the patient, as ``GET /patients/{id}/sos`` answers (doctor_dashboard/js/data/http.js)."""

    id: str  # "sos-<unix ms>": the dashboard's notification id is built from it
    at: int  # Unix seconds: when the patient sent it
    note: str  # what the patient wrote; empty when nothing
    notified: bool  # a caregiver was told (false: the patient has no active caregiver)
    seen: bool  # the caregiver opened it


# One chat message as the dashboard reads it: [who, text, at] (at = Unix seconds)
ChatEntry = tuple[Literal["doctor", "patient"], str, int]


class DoseOut(BaseModel):
    """One scheduled dose, as ``GET /patients/{id}/doses`` answers (doctor_dashboard/js/data/http.js)."""

    rx: str  # the prescription line
    ver: str  # the prescription version the dose belongs to
    at: int  # Unix seconds: when the dose was due
    slot: str  # before_breakfast, with_breakfast, with_lunch, with_dinner, bedtime; or the "HH:MM" time
    taken: bool


# A medical instruction as the dashboard reads it: [text, at] (at = Unix seconds)
InstructionEntry = tuple[str, int]


class ChatIn(BaseModel):
    text: str = Field(max_length=2000)

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("The message is empty")
        return value


class InstructionIn(ChatIn):
    """Same limits as a chat message: 1 to 2000 characters, not blank."""
