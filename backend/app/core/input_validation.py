"""Shared validation for textual request metadata, not uploaded binary files."""

from pydantic import BaseModel, ConfigDict, model_validator


def contains_nul(value):
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, BaseModel):
        return contains_nul(value.model_dump())
    if isinstance(value, dict):
        return any(
            contains_nul(key) or contains_nul(item) for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(contains_nul(item) for item in value)
    return False


class InputModel(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    @model_validator(mode="before")
    @classmethod
    def reject_nul_text(cls, value):
        if contains_nul(value):
            raise ValueError("文本参数不能包含 NUL 字符")
        return value
