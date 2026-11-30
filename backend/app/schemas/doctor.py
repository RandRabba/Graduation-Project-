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


# One chat message as the dashboard reads it: [who, text, at] (at = Unix seconds)
ChatEntry = tuple[Literal["doctor", "patient"], str, int]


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
