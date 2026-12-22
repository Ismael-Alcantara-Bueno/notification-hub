from typing import Any

from pydantic import BaseModel, Field, field_validator


class DispatchRequest(BaseModel):
    event_type: str = Field(min_length=1, examples=["USER_WELCOME"])
    channels: list[str] = Field(min_length=1, examples=[["slack", "email"]])
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("channels")
    @classmethod
    def normalize(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(c.strip().lower() for c in v))  # dedupe, keep order


class DispatchAccepted(BaseModel):
    notification_id: str
    status: str = "accepted"
    channels: list[str]
    status_url: str
