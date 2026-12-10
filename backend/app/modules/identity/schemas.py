from datetime import datetime
from unicodedata import category
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator


class RegisterInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    email: EmailStr = Field(max_length=320)
    password: SecretStr = Field(
        min_length=8,
        max_length=20,
        repr=False,
        description="8–20 个字符，至少包含一个字母或符号",
    )

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        # 字母、标点或符号至少一个；数字和空白不计入。
        if not any(category(char)[0] in "LPS" for char in value.get_secret_value()):
            raise ValueError("密码至少包含一个字母或符号")
        return value


class UserOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    created_at: datetime


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    email: EmailStr = Field(max_length=320)
    password: SecretStr = Field(min_length=1, max_length=128)
