"""Changing the signed-in patient's email (``PUT /me/email``)."""

import re

from pydantic import BaseModel, field_validator

# Like the Patient App's check. No "/" either: the email is a document id in
# links/{email} (firebase/firestore.rules), where "/" would start a new path.
EMAIL_RE = re.compile(r"^[^@\s/]+@[^@\s/]+\.[^@\s/]+$")
MAX_EMAIL = 254


class EmailChangeIn(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        email = value.strip().lower()
        if len(email) > MAX_EMAIL or not EMAIL_RE.fullmatch(email):
            raise ValueError("not a valid email address")
        return email


class EmailChangeOut(BaseModel):
    email: str
    # A Firebase custom token: the app signs in with it so its session goes on.
    token: str
