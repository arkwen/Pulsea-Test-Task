import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ClientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    phone: str = Field(min_length=7, max_length=30)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Имя не должно быть пустым")
        return value

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        value = value.strip()
        digits = re.sub(r"\D", "", value)
        if not re.fullmatch(r"\+?[0-9][0-9\s().-]*", value) or not 7 <= len(digits) <= 15:
            raise ValueError("Некорректный номер телефона")
        return value


class ClientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    phone: str


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    visits: int | None
    days: int
    price: int


class MembershipCreate(BaseModel):
    plan_id: int = Field(gt=0)


class MembershipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plan_id: int
    purchased_at: datetime
    expires_at: datetime
    remaining_visits: int | None


class ClientDetail(ClientOut):
    active_membership: MembershipOut | None


class VisitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: int
    membership_id: int
    visited_at: datetime


class VisitCreateOut(VisitOut):
    remaining_visits: int | None
