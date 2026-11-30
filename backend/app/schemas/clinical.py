"""Consultations and prescriptions, in the shapes the doctor dashboard sends.

Consultation: ``doctor_dashboard/js/pages/consultation.js`` (what it saves) and ``js/data/http.js``.
Prescription: ``syncPayload()`` in ``doctor_dashboard/js/core/medications.js``.

A consultation is the doctor's own record (complaint, history, examination, plan...). Its fields are checked
where the dashboard depends on them (time, medication actions, text lengths) and everything else it sends is kept
as it came, so a field added to the form later is not lost. The doctor's name for a patient never leaves the
backend: only the prescriptions are copied where the Patient App can read them.
"""

import json
import re
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_TEXT = 5000  # characters of one free-text field
MAX_RECORD_CHARS = 200_000  # one whole consultation, as JSON
MAX_PRESCRIPTIONS = 200  # one sync (a Firestore batch holds 500 writes)

# Ids become Firestore document ids: no "/", never "." or "..", never "__x__"
SAFE_ID = r"^[A-Za-z0-9_.@:-]{1,150}$"
CLOCK_TIME = r"^([01]\d|2[0-3]):[0-5]\d$"

# Set by the server: a client that sends them is ignored
_SERVER_FIELDS = ("id", "createdAt", "doctorUid")


def _safe_id(value: str | None) -> str | None:
    if value is not None and (set(value) == {"."} or (value.startswith("__") and value.endswith("__"))):
        raise ValueError("not a usable id")
    return value


def _has_nested_list(value: Any, inside_list: bool = False) -> bool:
    """Firestore cannot store a list inside a list."""
    if isinstance(value, list):
        return inside_list or any(_has_nested_list(v, True) for v in value)
    if isinstance(value, dict):
        return any(_has_nested_list(v, False) for v in value.values())
    return False


class MedicationAction(BaseModel):
    """One medication action inside a consultation: start, change, stop or continue a prescription line."""

    model_config = ConfigDict(extra="allow")

    act: Literal["start", "change", "stop", "continue"]
    rx: str = Field(pattern=SAFE_ID)
    drug: str | None = Field(None, max_length=200)
    dose: float | None = Field(None, gt=0, allow_inf_nan=False)
    unit: str | None = Field(None, max_length=20)
    route: str | None = Field(None, max_length=40)
    freq: str | None = Field(None, max_length=40)
    timing: list[str] = Field(default_factory=list, max_length=10)
    days: int | None = Field(None, ge=1, le=3650)
    notes: str = Field("", max_length=2000)
    reason: str = Field("", max_length=2000)

    _rx = field_validator("rx")(_safe_id)


class ConsultationIn(BaseModel):
    """A documented consultation. Saved records are final (a draft stays in the dashboard's browser)."""

    model_config = ConfigDict(extra="allow")

    at: int = Field(ge=0, le=4_102_444_800)  # Unix seconds: when the consultation took place
    by: str | None = Field(None, max_length=200)
    status: Literal["final"] = "final"
    kind: str = Field(min_length=1, max_length=40)
    mode: str = Field(min_length=1, max_length=40)
    urgent: bool | None = None
    complaint: str = Field("", max_length=MAX_TEXT)
    history: str = Field("", max_length=MAX_TEXT)
    exam: dict[str, Any] | None = None
    dx: dict[str, Any] | None = None
    labs: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    protocol: str | None = Field(None, max_length=100)
    targets: dict[str, Any] | None = None
    meds: list[MedicationAction] = Field(default_factory=list, max_length=30)
    plan: str = Field("", max_length=MAX_TEXT)
    followUp: dict[str, Any] | None = None
    notes: str = Field("", max_length=MAX_TEXT)

    @model_validator(mode="before")
    @classmethod
    def _without_server_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k not in _SERVER_FIELDS}
        return data

    @model_validator(mode="after")
    def _storable(self) -> "ConsultationIn":
        record = self.stored()
        if _has_nested_list(record):
            raise ValueError("a list inside a list cannot be stored")
        try:
            size = len(json.dumps(record))
        except (TypeError, ValueError):
            raise ValueError("not plain data") from None
        if size > MAX_RECORD_CHARS:
            raise ValueError("the consultation is too long")
        return self

    def stored(self) -> dict[str, Any]:
        """Exactly what the client sent (known and extra fields), as plain data."""
        return self.model_dump(exclude_unset=True, mode="json")


class PrescriptionIn(BaseModel):
    """One prescription version for the Patient App (the dashboard's ``syncPayload``)."""

    model_config = ConfigDict(extra="ignore")  # patient_id and reminders are not stored

    prescription_id: str = Field(pattern=SAFE_ID)
    version_id: str = Field(pattern=SAFE_ID)
    consultation_id: str | None = Field(None, pattern=SAFE_ID)
    drug_name: str = Field(min_length=1, max_length=200)
    dose: float = Field(gt=0, allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=20)
    route: str = Field(min_length=1, max_length=40)
    frequency: str = Field(min_length=1, max_length=40)
    times: list[Annotated[str, Field(pattern=CLOCK_TIME)]] = Field(default_factory=list, max_length=10)
    start_date: date
    end_date: date | None = None
    status: Literal["active", "replaced", "stopped", "completed"]

    _ids = field_validator("prescription_id", "version_id", "consultation_id")(_safe_id)
