from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.camera_config import merge_camera_config
from app.models import Camera, Event, utc_now


class Repository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.sessions = session_factory

    def seed_default_camera(self, settings: Any) -> Camera:
        with self.sessions() as session:
            existing = session.scalar(select(Camera).limit(1))
            if existing:
                return existing
            camera = Camera(
                id=uuid4().hex,
                name=settings.default_camera_name,
                source=settings.default_camera_source,
                location=settings.default_camera_location,
                enabled=settings.autostart_camera,
                status="offline",
                config=merge_camera_config(None),
            )
            session.add(camera)
            session.commit()
            session.refresh(camera)
            return camera

    def list_cameras(self) -> list[Camera]:
        with self.sessions() as session:
            return list(session.scalars(select(Camera).order_by(Camera.created_at)).all())

    def get_camera(self, camera_id: str) -> Camera | None:
        with self.sessions() as session:
            return session.get(Camera, camera_id)

    def create_camera(self, values: dict[str, Any]) -> Camera:
        camera = Camera(
            id=uuid4().hex,
            name=values["name"],
            source=values["source"],
            location=values.get("location", "Unassigned"),
            enabled=values.get("enabled", True),
            status="offline",
            config=merge_camera_config(values.get("config")),
        )
        with self.sessions() as session:
            session.add(camera)
            session.commit()
            session.refresh(camera)
            return camera

    def update_camera(self, camera_id: str, values: dict[str, Any]) -> Camera | None:
        with self.sessions() as session:
            camera = session.get(Camera, camera_id)
            if not camera:
                return None
            for key, value in values.items():
                if key == "config" and value is not None:
                    value = merge_camera_config(value)
                setattr(camera, key, value)
            session.commit()
            session.refresh(camera)
            return camera

    def update_camera_runtime(
        self,
        camera_id: str,
        *,
        status: str | None = None,
        last_seen: datetime | None = None,
        fps: float | None = None,
        width: int | None = None,
        height: int | None = None,
        error_message: str | None = None,
    ) -> None:
        with self.sessions() as session:
            camera = session.get(Camera, camera_id)
            if not camera:
                return
            for key, value in (
                ("status", status),
                ("last_seen", last_seen),
                ("fps", fps),
                ("width", width),
                ("height", height),
                ("error_message", error_message),
            ):
                if value is not None:
                    setattr(camera, key, value)
            if status == "online":
                camera.error_message = None
            session.commit()

    def delete_camera(self, camera_id: str) -> bool:
        with self.sessions() as session:
            camera = session.get(Camera, camera_id)
            if not camera:
                return False
            events = session.scalars(select(Event).where(Event.camera_id == camera_id)).all()
            for event in events:
                session.delete(event)
            session.delete(camera)
            session.commit()
            return True

    def create_event(self, values: dict[str, Any]) -> Event | None:
        event_values = dict(values)
        event_id = event_values.pop("id", uuid4().hex)
        event = Event(id=event_id, **event_values)
        try:
            with self.sessions() as session:
                session.add(event)
                session.commit()
                session.refresh(event)
                return event
        except IntegrityError:
            return None

    def get_event(self, event_id: str) -> Event | None:
        with self.sessions() as session:
            return session.get(Event, event_id)

    def list_events(
        self,
        *,
        camera_id: str | None = None,
        event_type: str | None = None,
        severity: str | None = None,
        status: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[Event], int]:
        conditions = []
        if camera_id:
            conditions.append(Event.camera_id == camera_id)
        if event_type:
            conditions.append(Event.event_type == event_type)
        if severity:
            conditions.append(Event.severity == severity)
        if status:
            conditions.append(Event.status == status)
        if start:
            conditions.append(Event.occurred_at >= start)
        if end:
            conditions.append(Event.occurred_at <= end)

        with self.sessions() as session:
            statement = select(Event).where(*conditions)
            total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
            events = list(
                session.scalars(
                    statement.order_by(Event.occurred_at.desc()).limit(limit).offset(offset)
                ).all()
            )
            return events, total

    def review_event(self, event_id: str, values: dict[str, Any]) -> Event | None:
        with self.sessions() as session:
            event = session.get(Event, event_id)
            if not event:
                return None
            for key, value in values.items():
                setattr(event, "review_note" if key == "note" else key, value)
            session.commit()
            session.refresh(event)
            return event

    def update_event_clip(self, event_id: str, clip_path: str) -> None:
        with self.sessions() as session:
            event = session.get(Event, event_id)
            if event:
                event.clip_path = clip_path
                session.commit()

    def update_notification_status(self, event_id: str, status: str) -> None:
        with self.sessions() as session:
            event = session.get(Event, event_id)
            if event:
                event.notification_status = status
                session.commit()

    def dashboard_summary(self) -> dict[str, Any]:
        now = utc_now()
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        activity_start = now - timedelta(hours=24)

        with self.sessions() as session:
            cameras = list(session.scalars(select(Camera)).all())
            online = sum(camera.status == "online" for camera in cameras)
            events_today = session.scalar(
                select(func.count()).select_from(Event).where(Event.occurred_at >= day_start)
            ) or 0
            active_alerts = session.scalar(
                select(func.count())
                .select_from(Event)
                .where(Event.status == "open", Event.severity.in_(["warning", "critical"]))
            ) or 0

            occupancy_rows = session.execute(
                select(Event.event_type, func.sum(Event.count_delta)).group_by(Event.event_type)
            ).all()
            deltas = {event_type: int(value or 0) for event_type, value in occupancy_rows}
            people_inside = max(0, deltas.get("ENTRY", 0) + deltas.get("EXIT", 0))
            vehicles_inside = max(
                0, deltas.get("VEHICLE_ENTRY", 0) + deltas.get("VEHICLE_EXIT", 0)
            )

            recent = list(
                session.scalars(
                    select(Event)
                    .where(Event.occurred_at >= activity_start)
                    .order_by(Event.occurred_at)
                ).all()
            )
            distribution = Counter(event.event_type for event in recent)
            hourly: dict[str, int] = defaultdict(int)
            for event in recent:
                occurred = event.occurred_at
                if occurred.tzinfo is None:
                    occurred = occurred.replace(tzinfo=timezone.utc)
                key = occurred.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:00")
                hourly[key] += 1

            latest = list(
                session.scalars(select(Event).order_by(Event.occurred_at.desc()).limit(8)).all()
            )

        hourly_activity = [
            {"hour": (activity_start + timedelta(hours=index)).strftime("%H:00"), "events": 0}
            for index in range(24)
        ]
        for key, count in hourly.items():
            hour_dt = datetime.fromisoformat(key).replace(tzinfo=timezone.utc)
            index = int((hour_dt - activity_start).total_seconds() // 3600)
            if 0 <= index < 24:
                hourly_activity[index]["events"] = count

        return {
            "cameras_total": len(cameras),
            "cameras_online": online,
            "cameras_offline": len(cameras) - online,
            "people_inside": people_inside,
            "vehicles_inside": vehicles_inside,
            "events_today": events_today,
            "active_alerts": active_alerts,
            "hourly_activity": hourly_activity,
            "event_distribution": dict(distribution),
            "latest_events": latest,
        }
