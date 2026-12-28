from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from ..accounts import EMAIL, EmailTaken, create_user, find_by_email, normalize_email, public_user
from ..config import now
from ..security import current_user, issue_token, verify_password
from ..store import Store, get_store

router = APIRouter(prefix="/auth", tags=["auth"])


def check_password(v: str) -> str:
    if not any(c.isalpha() for c in v) or not any(c.isdigit() for c in v):
        raise ValueError("Password must contain at least one letter and one number.")
    return v


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=80)
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)
    # Doctors are created by an administrator (python -m app.manage), never by self sign-up.
    role: Literal["patient", "caregiver"] = "patient"
    date_of_birth: date | None = None
    diabetes_type: Literal["type1", "type2", "gestational", "prediabetes", "other"] | None = None
    phone: str | None = Field(None, max_length=20, pattern=r"^\+?[0-9 ()-]{6,20}$")

    @field_validator("full_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("Enter your full name.")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = normalize_email(v)
        if not EMAIL.match(v):
            raise ValueError("Enter a valid email address.")
        return v

    _password = field_validator("password")(check_password)

    @field_validator("date_of_birth")
    @classmethod
    def _dob(cls, v: date | None) -> date | None:
        if v and not (date(1900, 1, 1) <= v <= now().date()):
            raise ValueError("Enter a valid date of birth.")
        return v


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


def _session(user: dict) -> dict:
    return {"token": issue_token(user), "user": public_user(user)}


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: RegisterIn, store: Store = Depends(get_store)):
    extra = body.model_dump(exclude={"full_name", "email", "password", "role"})
    if extra["date_of_birth"]:
        extra["date_of_birth"] = extra["date_of_birth"].isoformat()
    try:
        user = create_user(store, role=body.role, full_name=body.full_name, email=body.email, password=body.password, **extra)
    except EmailTaken:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists.")
    return _session(user)


@router.post("/login")
def login(body: LoginIn, store: Store = Depends(get_store)):
    user = find_by_email(store, body.email)
    if not verify_password(body.password, user["password_hash"] if user else None):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password.")
    return _session(user)


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return public_user(user)
