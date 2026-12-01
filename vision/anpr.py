"""
ANPR / LPR (Automatic Number Plate Recognition) pipeline.

Stage 1 — Plate Localisation:
  Crops vehicle bounding boxes from the frame and runs a lightweight
  Hough / contour pass to find the rectangle most likely to be a plate.

Stage 2 — OCR:
  EasyOCR reads the cropped plate region. Results are post-processed
  with a regex to filter noise and produce a clean plate string.

The whole module is import-safe: if EasyOCR is not installed the
PlateReader falls back gracefully and logs a warning.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

logger = logging.getLogger(__name__)

# Vehicle classes tracked by YOLO that may carry a plate
VEHICLE_LABELS = {"car", "truck", "bus", "motorcycle"}

# Minimum OCR confidence to accept a reading
MIN_OCR_CONF = 0.35

# Minimum / maximum plate text length (characters after filtering spaces/dashes)
MIN_PLATE_LEN = 4
MAX_PLATE_LEN = 15

# Plate aspect-ratio range (width / height)
PLATE_ASPECT_MIN = 1.5
PLATE_ASPECT_MAX = 8.0

# How long (seconds) to suppress duplicate readings for the same track
PLATE_COOLDOWN = 30.0


def _clean_plate(text: str) -> str:
    """Remove low-value characters, normalise, uppercase."""
    cleaned = re.sub(r"[^A-Z0-9\-]", "", text.upper().replace(" ", "").replace(".", ""))
    return cleaned


def _is_valid_plate(text: str) -> bool:
    if not (MIN_PLATE_LEN <= len(text) <= MAX_PLATE_LEN):
        return False
    # Must contain at least one digit and one letter
    return bool(re.search(r"[A-Z]", text) and re.search(r"[0-9]", text))


def _crop_vehicle(frame: np.ndarray, bbox: tuple[float, float, float, float]) -> np.ndarray:
    """Crop vehicle region from frame with a small padding."""
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = (int(max(0, v)) for v in bbox)
    x2, y2 = min(x2, w), min(y2, h)
    return frame[y1:y2, x1:x2]


def _find_plate_region(vehicle_crop: np.ndarray) -> np.ndarray | None:
    """
    Attempt to localise the plate sub-rectangle inside a vehicle crop.
    Returns the plate sub-image or None if nothing convincing was found.
    Strategy:
      1. Convert to grey, CLAHE-enhance.
      2. Sobel-edge + threshold.
      3. Find rectangular contours with the right aspect ratio.
      4. Return the largest qualifying rectangle.
    """
    if vehicle_crop is None or vehicle_crop.size == 0:
        return None

    grey = cv2.cvtColor(vehicle_crop, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(grey)

    # Bilateral filter to reduce noise while keeping edges sharp
    blurred = cv2.bilateralFilter(enhanced, 11, 17, 17)

    # Edge detection
    edges = cv2.Canny(blurred, 30, 200)

    contours, _ = cv2.findContours(edges, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    contours = sorted(contours, key=cv2.contourArea, reverse=True)[:20]

    for contour in contours:
        perimeter = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.018 * perimeter, True)
        if len(approx) == 4:
            x, y, cw, ch = cv2.boundingRect(approx)
            if ch == 0:
                continue
            aspect = cw / ch
            if PLATE_ASPECT_MIN <= aspect <= PLATE_ASPECT_MAX and cw > 40 and ch > 10:
                return vehicle_crop[y : y + ch, x : x + cw]

    # Fallback: use the bottom-third of the vehicle crop (most plates live there)
    h = vehicle_crop.shape[0]
    if h > 20:
        return vehicle_crop[h * 2 // 3 :, :]
    return None


class PlateReader:
    """
    Thread-safe EasyOCR-based plate reader.
    Initialised lazily on first use to avoid blocking the main thread.
    """

    def __init__(self) -> None:
        self._reader: Any | None = None
        self._error: str | None = None
        self._lock = threading.Lock()

    def _get_reader(self) -> Any | None:
        if self._reader is not None or self._error:
            return self._reader
        with self._lock:
            if self._reader is not None or self._error:
                return self._reader
            try:
                import easyocr  # noqa: PLC0415
                self._reader = easyocr.Reader(["en"], gpu=False, verbose=False)
                logger.info("ANPR: EasyOCR reader initialised (CPU)")
            except Exception as exc:
                self._error = str(exc)
                logger.warning("ANPR: EasyOCR unavailable – %s", exc)
        return self._reader

    def read(self, image: np.ndarray) -> list[tuple[str, float]]:
        """
        Return list of (plate_text, confidence) sorted by confidence desc.
        """
        reader = self._get_reader()
        if reader is None or image is None or image.size == 0:
            return []
        try:
            results = reader.readtext(image, detail=1, paragraph=False)
            plates: list[tuple[str, float]] = []
            for (_bbox, text, conf) in results:
                cleaned = _clean_plate(text)
                if conf >= MIN_OCR_CONF and _is_valid_plate(cleaned):
                    plates.append((cleaned, round(float(conf), 3)))
            plates.sort(key=lambda x: x[1], reverse=True)
            return plates
        except Exception as exc:
            logger.debug("ANPR OCR error: %s", exc)
            return []


@dataclass
class PlateReading:
    track_id: int
    plate: str
    confidence: float
    bbox: tuple[float, float, float, float]
    label: str  # car / truck / bus / motorcycle


class ANPREngine:
    """
    Per-camera ANPR engine.
    Call ``process()`` each inference tick — it returns PlateReading objects
    whenever a new high-confidence plate is extracted from a vehicle track.
    """

    _shared_reader: PlateReader | None = None
    _reader_lock = threading.Lock()

    def __init__(self, *, enabled: bool = True, cooldown: float = PLATE_COOLDOWN) -> None:
        self.enabled = enabled
        self.cooldown = cooldown
        # track_id -> (plate_text, last_seen_monotonic)
        self._last_read: dict[int, tuple[str, float]] = {}

    @classmethod
    def _get_shared_reader(cls) -> PlateReader:
        if cls._shared_reader is None:
            with cls._reader_lock:
                if cls._shared_reader is None:
                    cls._shared_reader = PlateReader()
        return cls._shared_reader

    def process(
        self,
        frame: np.ndarray,
        tracks: list[Any],
        now: float,
    ) -> list[PlateReading]:
        if not self.enabled:
            return []

        reader = self._get_shared_reader()
        results: list[PlateReading] = []

        for track in tracks:
            if not track.visible or track.label not in VEHICLE_LABELS:
                continue

            last_plate, last_time = self._last_read.get(track.id, ("", -9999.0))
            if now - last_time < self.cooldown:
                continue

            vehicle_crop = _crop_vehicle(frame, track.bbox)
            if vehicle_crop is None or vehicle_crop.size == 0:
                continue

            plate_region = _find_plate_region(vehicle_crop)
            if plate_region is None:
                continue

            readings = reader.read(plate_region)
            if not readings:
                # Try on the full vehicle crop as fallback
                readings = reader.read(vehicle_crop)
            if not readings:
                continue

            plate_text, conf = readings[0]
            # Suppress if same plate was read recently for this track
            if plate_text == last_plate and now - last_time < self.cooldown * 3:
                continue

            self._last_read[track.id] = (plate_text, now)
            results.append(
                PlateReading(
                    track_id=track.id,
                    plate=plate_text,
                    confidence=conf,
                    bbox=track.bbox,
                    label=track.label,
                )
            )

        # Purge stale track entries
        cutoff = now - self.cooldown * 10
        self._last_read = {
            tid: v for tid, v in self._last_read.items() if v[1] > cutoff
        }

        return results
