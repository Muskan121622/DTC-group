from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.config import Settings
from vision.tracker import Detection

logger = logging.getLogger(__name__)


class YoloDetector:
    name = "yolo"

    def __init__(self, settings: Settings) -> None:
        try:
            import torch
            from ultralytics import YOLO
        except ImportError as exc:  # pragma: no cover - depends on optional install
            raise RuntimeError("Ultralytics is not installed") from exc

        requested_device = settings.device
        if requested_device == "auto":
            requested_device = "cuda" if torch.cuda.is_available() else "cpu"
        if requested_device == "cuda" and not torch.cuda.is_available():
            logger.warning("CUDA requested but unavailable; using CPU")
            requested_device = "cpu"

        self.device = requested_device
        self.confidence = settings.confidence
        self.inference_size = settings.inference_size
        self.model = YOLO(settings.yolo_model)
        self.class_names = self.model.names

    def detect(self, frame: np.ndarray) -> list[Detection]:
        results = self.model.predict(
            frame,
            conf=self.confidence,
            imgsz=self.inference_size,
            device=self.device,
            verbose=False,
        )
        detections: list[Detection] = []
        for result in results:
            names = result.names or self.class_names
            boxes = result.boxes
            if boxes is None:
                continue
            for box, confidence, class_id in zip(
                boxes.xyxy.cpu().numpy(),
                boxes.conf.cpu().numpy(),
                boxes.cls.cpu().numpy(),
            ):
                x1, y1, x2, y2 = (float(value) for value in box)
                label = names[int(class_id)]
                detections.append(
                    Detection(
                        bbox=(x1, y1, x2, y2),
                        label=str(label),
                        confidence=float(confidence),
                    )
                )
        return detections


class HogDetector:
    """Offline fallback used when a YOLO model cannot be loaded."""

    name = "hog-fallback"

    def __init__(self, settings: Settings) -> None:
        self.confidence = settings.confidence
        self.hog = cv2.HOGDescriptor()
        self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

    def detect(self, frame: np.ndarray) -> list[Detection]:
        scale = 640.0 / max(1, frame.shape[1])
        resized = cv2.resize(frame, None, fx=scale, fy=scale)
        rectangles, weights = self.hog.detectMultiScale(
            resized, winStride=(8, 8), padding=(8, 8), scale=1.05
        )
        detections: list[Detection] = []
        for (x, y, width, height), weight in zip(rectangles, weights):
            confidence = min(0.95, 0.45 + float(weight) * 0.1)
            if confidence < self.confidence:
                continue
            detections.append(
                Detection(
                    bbox=(x / scale, y / scale, (x + width) / scale, (y + height) / scale),
                    label="person",
                    confidence=confidence,
                )
            )
        return detections


class DetectorPool:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._detector: Any | None = None
        self._error: str | None = None
        self._lock = threading.Lock()

    def get(self) -> Any:
        if self._detector is not None:
            return self._detector
        with self._lock:
            if self._detector is not None:
                return self._detector
            try:
                self._detector = YoloDetector(self.settings)
                logger.info("Loaded %s on %s", self._detector.name, self._detector.device)
            except Exception as exc:
                self._error = str(exc)
                logger.exception("YOLO load failed; using HOG fallback: %s", exc)
                self._detector = HogDetector(self.settings)
            return self._detector

    def detect(self, frame: np.ndarray) -> list[Detection]:
        detector = self.get()
        with self._lock:
            return detector.detect(frame)

    def describe(self) -> dict[str, str]:
        detector = self._detector
        if detector is None:
            return {"detector": "not_loaded", "device": self.settings.device}
        return {
            "detector": detector.name,
            "device": getattr(detector, "device", "cpu"),
        }

    def is_fallback(self) -> bool:
        return self._detector is not None and self._detector.name == HogDetector.name


def resolve_source(source: str) -> int | str:
    stripped = source.strip()
    if stripped.isdigit():
        return int(stripped)
    if stripped.startswith(("rtsp://", "http://", "https://", "file://")):
        return stripped
    path = Path(stripped).expanduser()
    return str(path)
