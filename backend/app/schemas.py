import re
from typing import Literal, Annotated
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator, StringConstraints

Password = Annotated[str, StringConstraints(strip_whitespace=False, min_length=12, max_length=128)]

Role = Literal["MANAGER", "LOCATION_ADMIN", "EMPLOYEE"]

class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class EmployeeFields(Model):
    name: str = Field(min_length=1, max_length=150)
    email: str = Field(min_length=3, max_length=254)
    role: Role
    active: bool = True
    home_branch: str | None = Field(default=None,min_length=1,max_length=200)
    branch_id: UUID | None = None

    @field_validator("email")
    @classmethod
    def email_address(cls, value):
        value = value.lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address")
        return value

class EmployeeCreate(EmployeeFields):
    password: Password

class EmployeeUpdate(EmployeeFields):
    password: Password | None = None

class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str | None = Field(default=None,min_length=1,max_length=254)
    identifier: str | None = Field(default=None,min_length=1,max_length=254)

    @model_validator(mode="after")
    def one_identifier(self):
        if bool(self.email)==bool(self.identifier): raise ValueError("Supply one login identifier")
        return self
    password: str = Field(min_length=1, max_length=128)

class EmployeeView(Model):
    must_change_password: bool = False
    id: UUID
    name: str
    email: str
    role: Role
    active: bool
    home_branch: str | None = None
    branch_id: UUID | None = None
    branch_name: str | None = None
    employee_code: str | None = None
    branch_review_required: bool = False
