from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from math import hypot
from typing import Iterable

BBox = tuple[float, float, float, float]
Point = tuple[float, float]


@dataclass(slots=True)
class Detection:
    bbox: BBox
    label: str
    confidence: float


@dataclass(slots=True)
class Track:
    id: int
    label: str
    bbox: BBox
    confidence: float
    age: int = 0
    hits: int = 1
    time_since_update: int = 0
    visible: bool = True
    velocity: Point = (0.0, 0.0)
    history: deque[tuple[Point, float]] = field(default_factory=lambda: deque(maxlen=40))

    @property
    def foot_point(self) -> Point:
        x1, y1, x2, y2 = self.bbox
        return ((x1 + x2) / 2.0, y2)

    @property
    def center(self) -> Point:
        x1, y1, x2, y2 = self.bbox
        return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)


def bbox_iou(a: BBox, b: BBox) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    intersection_x1 = max(ax1, bx1)
    intersection_y1 = max(ay1, by1)
    intersection_x2 = min(ax2, bx2)
    intersection_y2 = min(ay2, by2)
    intersection_width = max(0.0, intersection_x2 - intersection_x1)
    intersection_height = max(0.0, intersection_y2 - intersection_y1)
    intersection = intersection_width * intersection_height
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - intersection
    return intersection / union if union > 0 else 0.0


def point_distance(a: Point, b: Point) -> float:
    return hypot(a[0] - b[0], a[1] - b[1])


class IoUTracker:
    """Small deterministic tracker for fixed CCTV cameras.

    It intentionally keeps identity local to one camera. Cross-camera ReID is a
    separate service and must not be inferred from these track IDs.
    """

    def __init__(
        self,
        *,
        max_age: int = 30,
        min_hits: int = 2,
        iou_threshold: float = 0.2,
        smoothing: float = 0.35,
    ) -> None:
        self.max_age = max_age
        self.min_hits = min_hits
        self.iou_threshold = iou_threshold
        self.smoothing = smoothing
        self._tracks: list[Track] = []
        self._next_id = 1

    def update(self, detections: Iterable[Detection], now: float) -> list[Track]:
        detection_list = list(detections)
        candidates: list[tuple[float, int, int]] = []

        for track_index, track in enumerate(self._tracks):
            if not track.visible:
                continue
            for detection_index, detection in enumerate(detection_list):
                if track.label != detection.label:
                    continue
                iou = bbox_iou(track.bbox, detection.bbox)
                if iou >= self.iou_threshold:
                    candidates.append((iou, track_index, detection_index))

        candidates.sort(reverse=True)
        matched_tracks: set[int] = set()
        matched_detections: set[int] = set()

        for _, track_index, detection_index in candidates:
            if track_index in matched_tracks or detection_index in matched_detections:
                continue
            track = self._tracks[track_index]
            detection = detection_list[detection_index]
            old_center = track.center
            new_bbox = tuple(
                old * (1.0 - self.smoothing) + new * self.smoothing
                for old, new in zip(track.bbox, detection.bbox)
            )
            track.bbox = new_bbox  # type: ignore[assignment]
            track.confidence = detection.confidence
            track.hits += 1
            track.age += 1
            track.time_since_update = 0
            track.visible = True
            track.velocity = (
                track.center[0] - old_center[0],
                track.center[1] - old_center[1],
            )
            track.history.append((track.foot_point, now))
            matched_tracks.add(track_index)
            matched_detections.add(detection_index)

        for index, track in enumerate(self._tracks):
            if index in matched_tracks:
                continue
            track.age += 1
            track.time_since_update += 1
            track.visible = False
            vx, vy = track.velocity
            x1, y1, x2, y2 = track.bbox
            track.bbox = (x1 + vx, y1 + vy, x2 + vx, y2 + vy)

        for detection_index, detection in enumerate(detection_list):
            if detection_index in matched_detections:
                continue
            track = Track(
                id=self._next_id,
                label=detection.label,
                bbox=detection.bbox,
                confidence=detection.confidence,
                history=deque([(self._foot_point(detection.bbox), now)], maxlen=40),
            )
            self._next_id += 1
            self._tracks.append(track)

        self._tracks = [
            track for track in self._tracks if track.time_since_update <= self.max_age
        ]
        return [
            track
            for track in self._tracks
            if track.visible and track.hits >= self.min_hits
        ]

    @staticmethod
    def _foot_point(bbox: BBox) -> Point:
        return ((bbox[0] + bbox[2]) / 2.0, bbox[3])
