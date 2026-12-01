from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _as_utc(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class CameraCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    source: str = Field(min_length=1, max_length=1024)
    location: str = Field(default="Unassigned", max_length=255)
    enabled: bool = True
    config: dict[str, Any] | None = None


class CameraUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    source: str | None = Field(default=None, min_length=1, max_length=1024)
    location: str | None = Field(default=None, max_length=255)
    enabled: bool | None = None
    config: dict[str, Any] | None = None


class CameraRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    source: str
    location: str
    enabled: bool
    status: str
    last_seen: datetime | None
    fps: float
    width: int
    height: int
    error_message: str | None
    config: dict[str, Any]
    created_at: datetime

    @field_validator("last_seen", "created_at", mode="after")
    @classmethod
    def normalize_camera_time(cls, value: datetime | None) -> datetime | None:
        return _as_utc(value)


class EventReview(BaseModel):
    status: Literal["open", "confirmed", "dismissed", "resolved"]
    note: str | None = Field(default=None, max_length=2000)
    reviewed_by: str = Field(default="Operator", min_length=1, max_length=160)


class EventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    camera_id: str
    event_type: str
    severity: str
    status: str
    track_id: int | None
    confidence: float
    direction: str | None
    count_delta: int
    zone: str | None
    snapshot_path: str | None
    clip_path: str | None
    notification_status: str
    details: dict[str, Any]
    review_note: str | None
    reviewed_by: str | None
    occurred_at: datetime
    created_at: datetime

    @field_validator("occurred_at", "created_at", mode="after")
    @classmethod
    def normalize_event_time(cls, value: datetime) -> datetime:
        return _as_utc(value)  # type: ignore[return-value]


class HourlyActivity(BaseModel):
    hour: str
    events: int


class DashboardSummary(BaseModel):
    cameras_total: int
    cameras_online: int
    cameras_offline: int
    people_inside: int
    vehicles_inside: int
    events_today: int
    active_alerts: int
    hourly_activity: list[HourlyActivity]
    event_distribution: dict[str, int]
    latest_events: list[EventRead]


class HealthRead(BaseModel):
    status: str
    app: str
    version: str
    detector: str
    device: str
    whatsapp_mode: str
