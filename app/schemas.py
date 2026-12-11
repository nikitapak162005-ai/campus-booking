"""Request and response models (strict input validation happens here, before any logic runs)."""

import re
import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class StrictIn(BaseModel):
    """Inputs reject unknown fields and trim whitespace."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------- auth


class RegisterIn(StrictIn):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=120)

    @field_validator("password")
    @classmethod
    def letters_and_digits(cls, v: str) -> str:
        if not (re.search(r"[A-Za-z]", v) and re.search(r"\d", v)):
            raise ValueError("password must contain letters and digits")
        return v


class LoginIn(StrictIn):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    created_at: datetime


# ---------------------------------------------------------------- rooms


class BuildingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    address: str


class RoomOut(BaseModel):
    id: int
    building_id: int
    building: str
    name: str
    capacity: int
    is_active: bool
    equipment: list[str]


class RoomCreateIn(StrictIn):
    building_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=50)
    capacity: int = Field(ge=1, le=1000)
    equipment: list[str] = Field(default_factory=list, max_length=20)


class RoomUpdateIn(StrictIn):
    capacity: int | None = Field(default=None, ge=1, le=1000)
    equipment: list[str] | None = Field(default=None, max_length=20)
    is_active: bool | None = Field(default=None, description="false = take the room out of service "
                                                             "(its upcoming bookings are cancelled)")


class BusySlot(BaseModel):
    starts_at: datetime
    ends_at: datetime


class ScheduleOut(BaseModel):
    room_id: int
    date: date
    busy: list[BusySlot]


# ---------------------------------------------------------------- bookings


class BookingCreateIn(StrictIn):
    room_id: int = Field(gt=0)
    title: str = Field(min_length=3, max_length=120)
    attendees: int = Field(ge=1, le=1000)
    starts_at: datetime = Field(examples=["2026-12-15T10:00:00+05:00"])
    ends_at: datetime = Field(examples=["2026-12-15T11:30:00+05:00"])


class BookingOut(BaseModel):
    id: uuid.UUID
    room_id: int
    room: str
    user_id: uuid.UUID
    title: str
    attendees: int
    starts_at: datetime
    ends_at: datetime
    status: str
    created_at: datetime
    cancelled_at: datetime | None


# ---------------------------------------------------------------- admin


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor_id: uuid.UUID | None
    action: str
    entity_id: str
    details: dict | None
    created_at: datetime


class StatsOut(BaseModel):
    users: int
    rooms_active: int
    bookings_upcoming: int
    bookings_created_today: int
    busiest_rooms: list[dict]
