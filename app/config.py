from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        env_prefix="DTC_",
    )

    app_name: str = "DTC Site Intelligence"
    host: str = "127.0.0.1"
    port: int = 8000

    database_url: str = "sqlite:///./data/dtc.db"
    evidence_dir: Path = Path("./data/evidence")
    report_dir: Path = Path("./data/reports")
    log_dir: Path = Path("./data/logs")

    yolo_model: str = "yolov8n.pt"
    device: Literal["auto", "cpu", "cuda"] = "auto"
    confidence: float = Field(default=0.35, ge=0.05, le=0.95)
    inference_fps: float = Field(default=4.0, ge=0.5, le=30.0)
    inference_size: int = Field(default=640, ge=320, le=1280)
    jpeg_quality: int = Field(default=82, ge=40, le=95)

    clip_seconds_before: float = Field(default=5.0, ge=0.0, le=30.0)
    clip_seconds_after: float = Field(default=5.0, ge=0.0, le=30.0)
    clip_fps: int = Field(default=10, ge=2, le=30)

    default_camera_source: str = "0"
    default_camera_name: str = "Main Gate"
    default_camera_location: str = "Main Gate"
    autostart_camera: bool = False
    loop_video_files: bool = True

    whatsapp_mode: Literal["mock", "meta"] = "mock"
    whatsapp_phone_number_id: str | None = None
    whatsapp_access_token: str | None = None
    whatsapp_recipient: str | None = None
    whatsapp_template: str = "dtc_security_alert"
    public_base_url: str = "http://127.0.0.1:8000"

    camera_offline_after_seconds: float = Field(default=15.0, ge=3.0, le=120.0)
    report_hour: int = Field(default=7, ge=0, le=23)

    def ensure_directories(self) -> None:
        for path in (self.evidence_dir, self.report_dir, self.log_dir):
            path.mkdir(parents=True, exist_ok=True)
        if self.database_url.startswith("sqlite:///"):
            database_path = Path(self.database_url.removeprefix("sqlite:///"))
            database_path.parent.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    return Settings()
