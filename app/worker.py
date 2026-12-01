from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

import cv2
import numpy as np

from app.config import Settings
from app.drawing import draw_frame, placeholder_frame
from app.event_engine import EventCandidate, EventEngine
from app.evidence import ClipRecorder, EvidenceStore
from app.models import Camera, Event
from app.repository import Repository
from vision.detector import DetectorPool, resolve_source
from vision.tracker import IoUTracker, Track
from vision.anpr import ANPREngine, PlateReading

logger = logging.getLogger(__name__)

EventCallback = Callable[[Event], None]
StatusCallback = Callable[[str, str], None]


class CameraWorker:
    def __init__(
        self,
        camera: Camera,
        *,
        settings: Settings,
        repository: Repository,
        detector_pool: DetectorPool,
        evidence_store: EvidenceStore,
        on_event: EventCallback,
        on_status: StatusCallback,
    ) -> None:
        self.camera_id = camera.id
        self.camera_name = camera.name
        self.camera_location = camera.location
        self.source = camera.source
        self.config = camera.config
        self.settings = settings
        self.repository = repository
        self.detector_pool = detector_pool
        self.evidence_store = evidence_store
        self.on_event = on_event
        self.on_status = on_status
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, name=f"camera-{camera.id[:8]}", daemon=True)
        self._latest_lock = threading.Lock()
        self._latest_jpeg: bytes | None = None
        self._engine: EventEngine | None = None
        self._tracker = IoUTracker(max_age=max(8, int(settings.inference_fps * 5)))
        self._last_tracks: list[Track] = []
        self._anpr = ANPREngine(
            enabled=bool(self.config.get("anpr_enabled", True)),
            cooldown=float(self.config.get("anpr_cooldown_seconds", 30.0)),
        )
        self._clip_recorder = ClipRecorder(
            fps=settings.clip_fps,
            seconds_before=settings.clip_seconds_before,
            seconds_after=settings.clip_seconds_after,
        )

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.thread.join(timeout=5)
        self._clip_recorder.close()

    def mjpeg_generator(self):
        fallback = self.evidence_store.encode_jpeg(
            placeholder_frame(self.camera_name, "Waiting for camera frames...")
        )
        while not self.stop_event.is_set():
            with self._latest_lock:
                payload = self._latest_jpeg
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + (payload or fallback) + b"\r\n"
            time.sleep(0.08)

    def _set_status(self, status: str, error: str | None = None) -> None:
        self.repository.update_camera_runtime(
            self.camera_id, status=status, error_message=error
        )
        self.on_status(self.camera_id, status)

    def _open_capture(self) -> cv2.VideoCapture:
        source = resolve_source(self.source)
        capture = cv2.VideoCapture(source)
        if isinstance(source, str) and source.startswith(("rtsp://", "http://")):
            capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return capture

    def _is_file_source(self) -> bool:
        source = self.source.strip()
        if source.isdigit() or source.startswith(("rtsp://", "http://", "https://")):
            return False
        return Path(source).expanduser().is_file()

    def _run(self) -> None:
        self._set_status("connecting")
        capture: cv2.VideoCapture | None = None
        retry_started = time.monotonic()
        last_runtime_update = 0.0
        display_fps = 0.0
        frame_count = 0
        fps_started = time.monotonic()

        try:
            while not self.stop_event.is_set():
                if capture is None or not capture.isOpened():
                    if capture is not None:
                        capture.release()
                    self._set_status("connecting")
                    capture = self._open_capture()
                    retry_started = time.monotonic()
                    if not capture.isOpened():
                        self._set_status(
                            "offline", f"Could not open source: {self.source}"
                        )
                        self.stop_event.wait(2)
                        continue

                success, frame = capture.read()
                if not success or frame is None:
                    if self._is_file_source() and self.settings.loop_video_files:
                        capture.release()
                        capture = self._open_capture()
                        self._tracker = IoUTracker(
                            max_age=max(8, int(self.settings.inference_fps * 5))
                        )
                        self._engine = EventEngine(self.camera_id, self.config)
                        self._last_tracks = []
                        self._anpr._last_read.clear()
                        continue
                    if time.monotonic() - retry_started > self.settings.camera_offline_after_seconds:
                        self._set_status("offline", "Camera stopped returning frames")
                    else:
                        self._set_status("reconnecting", "No frame received")
                    self.stop_event.wait(1)
                    continue

                retry_started = time.monotonic()
                height, width = frame.shape[:2]
                if self._engine is None:
                    self._engine = EventEngine(self.camera_id, self.config)
                now = time.monotonic()
                occurred_at = datetime.now(timezone.utc)

                if now - getattr(self, "_last_inference", 0.0) >= 1.0 / self.settings.inference_fps:
                    try:
                        detections = self.detector_pool.detect(frame)
                        self._last_tracks = self._tracker.update(detections, now)
                        candidates = self._engine.process(
                            self._last_tracks, (width, height), now, occurred_at
                        )
                        self._last_inference = now
                        for candidate in candidates:
                            self._persist_event(candidate, frame, now, occurred_at, width, height)
                        # --- ANPR: run plate reader on vehicle tracks ---
                        for reading in self._anpr.process(frame, self._last_tracks, now):
                            self._persist_plate_event(reading, frame, now, occurred_at)
                    except Exception:
                        logger.exception("Inference failed for camera %s", self.camera_id)

                detector_name = self.detector_pool.describe()["detector"]
                annotated = draw_frame(
                    frame,
                    self._last_tracks,
                    self.config,
                    camera_name=self.camera_name,
                    location=self.camera_location,
                    fps=display_fps,
                    detector_name=detector_name,
                )
                payload = self.evidence_store.encode_jpeg(annotated)
                with self._latest_lock:
                    self._latest_jpeg = payload

                self._clip_recorder.observe(annotated, now)
                for event_id, frames in self._clip_recorder.finish_due(now):
                    try:
                        clip_path = self.evidence_store.save_clip(
                            self.camera_id, event_id, frames, self.settings.clip_fps
                        )
                        self.repository.update_event_clip(event_id, clip_path)
                    except Exception:
                        logger.exception("Could not save clip for event %s", event_id)

                frame_count += 1
                if now - fps_started >= 1.0:
                    display_fps = frame_count / (now - fps_started)
                    frame_count = 0
                    fps_started = now
                if now - last_runtime_update >= 2.0:
                    self.repository.update_camera_runtime(
                        self.camera_id,
                        status="online",
                        last_seen=occurred_at,
                        fps=round(display_fps, 2),
                        width=width,
                        height=height,
                        error_message=None,
                    )
                    self._set_status("online")
                    last_runtime_update = now

                if self._is_file_source():
                    source_fps = capture.get(cv2.CAP_PROP_FPS) or 25.0
                    processing_time = time.monotonic() - now
                    time.sleep(max(0.0, 1.0 / source_fps - processing_time))
        except Exception:
            logger.exception("Camera worker crashed for %s", self.camera_id)
            self._set_status("error", "Worker failed; check server logs")
        finally:
            if capture is not None:
                capture.release()
            if not self.stop_event.is_set():
                self._set_status("offline", "Camera worker stopped")
            self._clip_recorder.close()

    def _persist_event(
        self,
        candidate: EventCandidate,
        frame: np.ndarray,
        now: float,
        occurred_at: datetime,
        width: int,
        height: int,
    ) -> None:
        event_id = uuid4().hex
        dedup_key = (
            f"{self.camera_id}:{candidate.event_type}:{candidate.track_id}:"
            f"{candidate.zone}:{int(now // max(1.0, candidate.dedup_window))}"
        )
        snapshot_path = self.evidence_store.save_snapshot(self.camera_id, event_id, frame)
        details = {
            **candidate.details,
            "camera_name": self.camera_name,
            "camera_location": self.camera_location,
            "resolution": [width, height],
        }
        event = self.repository.create_event(
            {
                "id": event_id,
                "camera_id": self.camera_id,
                "event_type": candidate.event_type,
                "severity": candidate.severity,
                "status": "open",
                "track_id": candidate.track_id,
                "confidence": round(candidate.confidence, 4),
                "direction": candidate.direction,
                "count_delta": candidate.count_delta,
                "zone": candidate.zone,
                "snapshot_path": snapshot_path,
                "notification_status": (
                    "pending" if candidate.severity in {"warning", "critical"} else "not_required"
                ),
                "dedup_key": dedup_key,
                "details": details,
                "occurred_at": occurred_at,
            }
        )
        if event is None:
            return
        if candidate.severity in {"warning", "critical"}:
            self._clip_recorder.start(event.id, now)
        self.on_event(event)

    def _persist_plate_event(
        self,
        reading: PlateReading,
        frame: np.ndarray,
        now: float,
        occurred_at: datetime,
    ) -> None:
        from uuid import uuid4 as _uuid4
        event_id = _uuid4().hex
        dedup_key = (
            f"{self.camera_id}:PLATE_READ:{reading.track_id}:"
            f"{reading.plate}:{int(now // 60)}"
        )
        snapshot_path = self.evidence_store.save_snapshot(self.camera_id, event_id, frame)
        details = {
            "plate": reading.plate,
            "vehicle_type": reading.label,
            "track_id": reading.track_id,
            "rule": "anpr_easyocr",
            "camera_name": self.camera_name,
            "camera_location": self.camera_location,
        }
        event = self.repository.create_event(
            {
                "id": event_id,
                "camera_id": self.camera_id,
                "event_type": "PLATE_READ",
                "severity": "info",
                "status": "open",
                "track_id": reading.track_id,
                "confidence": reading.confidence,
                "direction": None,
                "count_delta": 0,
                "zone": f"Plate: {reading.plate}",
                "snapshot_path": snapshot_path,
                "notification_status": "not_required",
                "dedup_key": dedup_key,
                "details": details,
                "occurred_at": occurred_at,
            }
        )
        if event:
            self.on_event(event)
            logger.info(
                "ANPR [%s] Track #%s → %s (%.0f%%)",
                self.camera_name, reading.track_id, reading.plate, reading.confidence * 100
            )


class CameraManager:
    def __init__(
        self,
        *,
        settings: Settings,
        repository: Repository,
        detector_pool: DetectorPool,
        evidence_store: EvidenceStore,
        on_event: EventCallback,
        on_status: StatusCallback,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.detector_pool = detector_pool
        self.evidence_store = evidence_store
        self.on_event = on_event
        self.on_status = on_status
        self._workers: dict[str, CameraWorker] = {}
        self._lock = threading.Lock()

    def start(self, camera: Camera) -> None:
        self.stop(camera.id)
        worker = CameraWorker(
            camera,
            settings=self.settings,
            repository=self.repository,
            detector_pool=self.detector_pool,
            evidence_store=self.evidence_store,
            on_event=self.on_event,
            on_status=self.on_status,
        )
        with self._lock:
            self._workers[camera.id] = worker
        worker.start()

    def start_enabled(self) -> None:
        for camera in self.repository.list_cameras():
            if camera.enabled:
                self.start(camera)

    def stop(self, camera_id: str) -> None:
        with self._lock:
            worker = self._workers.pop(camera_id, None)
        if worker:
            worker.stop()

    def stop_all(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
        for worker in workers:
            worker.stop()

    def get(self, camera_id: str) -> CameraWorker | None:
        with self._lock:
            return self._workers.get(camera_id)
