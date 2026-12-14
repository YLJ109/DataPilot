from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field

from app.core.input_validation import InputModel


class Input(InputModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class OrganizationCreate(Input):
    name: str = Field(min_length=1, max_length=120, pattern=r"^[^\x00]*$")


class RoleInput(Input):
    role: Literal["admin", "member"] = "member"


class InviteAccept(Input):
    token: str = Field(min_length=32, max_length=200)


class ShareCreate(Input):
    report_id: UUID
