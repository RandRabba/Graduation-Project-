"""Response shapes. Field names follow doctor_dashboard/js/data/http.js, so the
dashboard can use the answers without changes (camelCase where it uses it)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MeOut(BaseModel):
    uid: str
    email: str
    role: str
    name: str


class DoctorOut(BaseModel):
    id: str
    name: str
    email: str
    # The doctor's own profile details (``users/{uid}.doctorProfile``); empty when never set.
    specialty: str = ""
    hospital: str = ""
    phone: str = ""
    location: str = ""


class DoctorProfileIn(BaseModel):
    """What the doctor may change on their own profile. The email is not here: it is the
    sign-in email and changes only through Firebase Authentication's verified email change."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    specialty: str = Field(default="", max_length=120)
    hospital: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=30, pattern=r"^[0-9+()\-\s]*$")
    location: str = Field(default="", max_length=120)

    @field_validator("name", "specialty", "hospital", "phone", "location", mode="before")
    @classmethod
    def _trim(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name is required")
        return v


class ReviewedOut(BaseModel):
    """One notification the doctor reviewed: the dashboard's notification id and when."""

    id: str
    at: int | None = None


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
    src: Literal["cgm", "manual", "simulator"]
    type: Literal["FBS", "RBS", "PPBS"]


class WeightOut(BaseModel):
    """One body weight of the patient (Patient App: Mi Smart Scale 2 or typed in)."""

    id: str
    kg: float
    heightCm: float | None  # the height the patient gave with this reading
    bmi: float | None  # from kg and heightCm, one decimal; None without a valid height
    at: int  # Unix seconds: when it was measured
    src: Literal["mi_scale_2", "manual"]


class SosOut(BaseModel):
    """One SOS call of the patient, as ``GET /patients/{id}/sos`` answers (doctor_dashboard/js/data/http.js)."""

    id: str  # "sos-<unix ms>": the dashboard's notification id is built from it
    at: int  # Unix seconds: when the patient sent it
    note: str  # what the patient wrote; empty when nothing
    notified: bool  # a caregiver was told (false: the patient has no active caregiver)
    seen: bool  # the caregiver opened it


class DeletedAlertOut(BaseModel):
    """A critical glucose alert whose reading the patient deleted (``GET /patients/{id}/deleted-alerts``)."""

    id: str  # the deleted reading's id ("manual-<unix seconds>"); the dashboard's alert id is "a-" + this
    v: float  # mg/dL
    at: int  # Unix seconds: when the reading was taken
    type: Literal["critical_low", "critical_high"]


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


class ChatMessageIn(ChatIn):
    """A chat message from the dashboard. ``id``, when given, is the message's own id, made by the dashboard
    before sending: sending it again (a retry after a lost answer) never stores the message twice, and the
    live stream gives the same id back, so the dashboard swaps its "sending" bubble for the stored one."""

    id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9]{16,40}$")


class DeviceIn(BaseModel):
    """A patient's Android device for push notifications (the Patient App sends it after sign-in and when Firebase
    gives the device a new token)."""

    token: str = Field(min_length=20, max_length=4096, pattern=r"^[A-Za-z0-9_:\-.]+$")
    lang: Literal["en", "ar"] = "en"
    platform: Literal["android"] = "android"


class DeviceOut(BaseModel):
    token: str = Field(min_length=20, max_length=4096)


class InstructionIn(ChatIn):
    """Same limits as a chat message: 1 to 2000 characters, not blank."""
