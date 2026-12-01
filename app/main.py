from __future__ import annotations

import asyncio
import logging
import shutil
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Query, Response, UploadFile, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import Settings, load_settings
from app.db import build_database
from app.evidence import EvidenceStore
from app.models import Base, Event
from app.notifications import NotificationService
from app.realtime import WebSocketManager
from app.reporting import DailyReportScheduler, export_csv, export_pdf, export_xlsx
from app.repository import Repository
from app.schemas import (
    CameraCreate,
    CameraRead,
    CameraUpdate,
    DashboardSummary,
    EventRead,
    EventReview,
    HealthRead,
)
from app.worker import CameraManager
from vision.detector import DetectorPool

logger = logging.getLogger(__name__)
DASHBOARD_DIR = Path(__file__).resolve().parent.parent / "dashboard"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.ensure_directories()
    engine, session_factory = build_database(settings.database_url)
    Base.metadata.create_all(engine)

    repository = Repository(session_factory)
    repository.seed_default_camera(settings)
    evidence_store = EvidenceStore(settings.evidence_dir, settings.jpeg_quality)
    detector_pool = DetectorPool(settings)
    websocket_manager = WebSocketManager()
    notification_service = NotificationService(settings, repository)
    report_scheduler = DailyReportScheduler(settings, repository)

    def handle_event(event: Event) -> None:
        notification_service.submit(event)
        websocket_manager.broadcast_sync(
            {"type": "event", "data": EventRead.model_validate(event).model_dump(mode="json")}
        )

    def handle_status(camera_id: str, status: str) -> None:
        websocket_manager.broadcast_sync(
            {"type": "camera_status", "data": {"camera_id": camera_id, "status": status}}
        )

    camera_manager = CameraManager(
        settings=settings,
        repository=repository,
        detector_pool=detector_pool,
        evidence_store=evidence_store,
        on_event=handle_event,
        on_status=handle_status,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        websocket_manager.set_loop(asyncio.get_running_loop())
        notification_service.start()
        report_scheduler.start()
        camera_manager.start_enabled()
        try:
            yield
        finally:
            camera_manager.stop_all()
            notification_service.stop()
            report_scheduler.stop()
            engine.dispose()

    app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.repository = repository
    app.state.evidence_store = evidence_store
    app.state.detector_pool = detector_pool
    app.state.camera_manager = camera_manager
    app.state.websocket_manager = websocket_manager
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def repo() -> Repository:
        return app.state.repository

    @app.get("/api/health", response_model=HealthRead)
    def health() -> HealthRead:
        runtime = detector_pool.describe()
        return HealthRead(
            status="ok",
            app=settings.app_name,
            version=__version__,
            detector=runtime["detector"],
            device=runtime["device"],
            whatsapp_mode=settings.whatsapp_mode,
        )

    @app.get("/api/dashboard", response_model=DashboardSummary)
    def dashboard() -> DashboardSummary:
        return DashboardSummary.model_validate(repo().dashboard_summary())

    @app.get("/api/cameras", response_model=list[CameraRead])
    def list_cameras() -> list[CameraRead]:
        return [CameraRead.model_validate(camera) for camera in repo().list_cameras()]

    @app.post("/api/cameras", response_model=CameraRead, status_code=201)
    def create_camera(payload: CameraCreate) -> CameraRead:
        camera = repo().create_camera(payload.model_dump())
        if camera.enabled:
            camera_manager.start(camera)
        return CameraRead.model_validate(camera)

    @app.post("/api/cameras/upload", response_model=CameraRead, status_code=201)
    def upload_camera_video(
        name: str = Form(...),
        location: str = Form("Test Site"),
        enabled: bool = Form(True),
        file: UploadFile = File(...),
    ) -> CameraRead:
        suffix = Path(file.filename or "clip.mp4").suffix.lower() or ".mp4"
        if suffix not in {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}:
            raise HTTPException(status_code=400, detail=f"Unsupported video format: {suffix}")
        upload_dir = settings.evidence_dir.parent / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        safe_stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in Path(file.filename or "clip").stem)[:48]
        target_path = (upload_dir / f"{uuid4().hex[:8]}_{safe_stem}{suffix}").resolve()
        with target_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        camera = repo().create_camera(
            {
                "name": name.strip() or safe_stem or "Uploaded Clip",
                "location": location.strip() or "Test Site",
                "source": str(target_path),
                "enabled": enabled,
            }
        )
        if camera.enabled:
            camera_manager.start(camera)
        return CameraRead.model_validate(camera)

    @app.get("/api/cameras/{camera_id}", response_model=CameraRead)
    def get_camera(camera_id: str) -> CameraRead:
        camera = repo().get_camera(camera_id)
        if not camera:
            raise HTTPException(status_code=404, detail="Camera not found")
        return CameraRead.model_validate(camera)

    @app.patch("/api/cameras/{camera_id}", response_model=CameraRead)
    def update_camera(camera_id: str, payload: CameraUpdate) -> CameraRead:
        values = payload.model_dump(exclude_unset=True)
        camera = repo().update_camera(camera_id, values)
        if not camera:
            raise HTTPException(status_code=404, detail="Camera not found")
        camera_manager.stop(camera_id)
        if camera.enabled:
            camera_manager.start(camera)
        return CameraRead.model_validate(camera)

    @app.post("/api/cameras/{camera_id}/restart", response_model=CameraRead)
    def restart_camera(camera_id: str) -> CameraRead:
        camera = repo().get_camera(camera_id)
        if not camera:
            raise HTTPException(status_code=404, detail="Camera not found")
        camera_manager.stop(camera_id)
        if camera.enabled:
            camera_manager.start(camera)
        return CameraRead.model_validate(camera)

    @app.delete("/api/cameras/{camera_id}", status_code=204)
    def delete_camera(camera_id: str) -> Response:
        camera_manager.stop(camera_id)
        if not repo().delete_camera(camera_id):
            raise HTTPException(status_code=404, detail="Camera not found")
        return Response(status_code=204)

    @app.get("/api/events", response_model=dict)
    def list_events(
        camera_id: str | None = None,
        event_type: str | None = None,
        severity: str | None = None,
        status: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        events, total = repo().list_events(
            camera_id=camera_id,
            event_type=event_type,
            severity=severity,
            status=status,
            start=start,
            end=end,
            limit=limit,
            offset=offset,
        )
        return {
            "items": [EventRead.model_validate(event).model_dump(mode="json") for event in events],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @app.get("/api/events/{event_id}", response_model=EventRead)
    def get_event(event_id: str) -> EventRead:
        event = repo().get_event(event_id)
        if not event:
            raise HTTPException(status_code=404, detail="Event not found")
        return EventRead.model_validate(event)

    @app.post("/api/events/{event_id}/review", response_model=EventRead)
    def review_event(event_id: str, payload: EventReview) -> EventRead:
        event = repo().review_event(event_id, payload.model_dump(exclude_unset=True))
        if not event:
            raise HTTPException(status_code=404, detail="Event not found")
        data = EventRead.model_validate(event).model_dump(mode="json")
        websocket_manager.broadcast_sync({"type": "event_reviewed", "data": data})
        return EventRead.model_validate(event)

    @app.get("/api/evidence/{event_id}/{kind}")
    def evidence(event_id: str, kind: str) -> FileResponse:
        event = repo().get_event(event_id)
        if not event:
            raise HTTPException(status_code=404, detail="Event not found")
        relative = event.snapshot_path if kind == "snapshot" else event.clip_path if kind == "clip" else None
        if not relative:
            raise HTTPException(status_code=404, detail=f"Event {kind} is not available")
        path = app.state.evidence_store.resolve(relative)
        if not path.exists():
            raise HTTPException(status_code=404, detail="Evidence file is missing")
        media_type = "image/jpeg" if kind == "snapshot" else "video/mp4"
        return FileResponse(path, media_type=media_type, filename=path.name)

    @app.get("/api/stream/{camera_id}")
    def stream_camera(camera_id: str) -> StreamingResponse:
        worker = camera_manager.get(camera_id)
        if not worker:
            raise HTTPException(status_code=404, detail="Camera worker is not running")
        return StreamingResponse(
            worker.mjpeg_generator(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/reports/export")
    def export_report(
        format: str = Query(default="xlsx", pattern="^(csv|xlsx|pdf)$"),
        camera_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> Response:
        end = end or datetime.now(timezone.utc)
        start = start or end - timedelta(days=30)
        events, _ = repo().list_events(
            camera_id=camera_id, start=start, end=end, limit=10000
        )
        if format == "csv":
            content, media_type, extension = export_csv(events), "text/csv", "csv"
        elif format == "pdf":
            content, media_type, extension = export_pdf(events), "application/pdf", "pdf"
        else:
            content, media_type, extension = export_xlsx(events), (
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ), "xlsx"
        filename = f"dtc-events-{start.strftime('%Y%m%d')}-{end.strftime('%Y%m%d')}.{extension}"
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/capabilities")
    def capabilities() -> dict:
        return {
            "camera_sources": ["webcam", "video_file", "rtsp", "http_stream"],
            "detection": ["person", "vehicle"],
            "tracking": "per_camera_iou",
            "events": [
                "ENTRY",
                "EXIT",
                "VEHICLE_ENTRY",
                "VEHICLE_EXIT",
                "RESTRICTED_AREA_INTRUSION",
                "MATERIAL_MOVEMENT_REVIEW",
                "UNSAFE_ACTIVITY",
            ],
            "custom_model_required_for": ["helmet", "vest", "materials", "ANPR"],
            "cross_camera_identity": False,
            "whatsapp_mode": settings.whatsapp_mode,
            "reports": ["csv", "xlsx", "pdf", "scheduled_daily_xlsx"],
        }

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await websocket_manager.connect(websocket)
        await websocket_manager.send(
            websocket,
            {
                "type": "connected",
                "data": {
                    "app": settings.app_name,
                    "version": __version__,
                    "server_time": datetime.now(timezone.utc).isoformat(),
                },
            },
        )
        await websocket_manager.listen(websocket)

    if DASHBOARD_DIR.exists():
        app.mount("/", StaticFiles(directory=DASHBOARD_DIR, html=True), name="dashboard")

    return app


app = create_app()
