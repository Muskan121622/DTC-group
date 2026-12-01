from __future__ import annotations

from datetime import datetime
from typing import Any

import cv2
import numpy as np

from vision.tracker import Track

COLORS: dict[str, tuple[int, int, int]] = {
    "person": (82, 220, 160),
    "car": (255, 190, 70),
    "truck": (70, 200, 255),
    "bus": (70, 200, 255),
    "motorcycle": (255, 190, 70),
    "no_helmet": (80, 80, 255),
    "no_vest": (80, 80, 255),
    "smoking": (80, 80, 255),
    "fall": (80, 80, 255),
}


def _point(point: list[float], width: int, height: int) -> tuple[int, int]:
    return int(point[0] * width), int(point[1] * height)


def draw_frame(
    frame: np.ndarray,
    tracks: list[Track],
    config: dict[str, Any],
    *,
    camera_name: str,
    location: str,
    fps: float,
    detector_name: str,
) -> np.ndarray:
    height, width = frame.shape[:2]
    output = frame.copy()

    for zone in config.get("zones", []):
        polygon = [_point(point, width, height) for point in zone.get("polygon", [])]
        if len(polygon) < 3:
            continue
        restricted = zone.get("type") == "restricted"
        color = (70, 70, 255) if restricted else (255, 170, 60)
        overlay = output.copy()
        cv2.fillPoly(overlay, [np.array(polygon, dtype=np.int32)], color)
        output = cv2.addWeighted(overlay, 0.12, output, 0.88, 0)
        cv2.polylines(output, [np.array(polygon, dtype=np.int32)], True, color, 2)
        label_point = polygon[0]
        cv2.putText(
            output,
            str(zone.get("name", zone.get("id", "Zone"))).upper(),
            (label_point[0], max(18, label_point[1] - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            color,
            2,
            cv2.LINE_AA,
        )

    for key, color in (("person_line", (82, 220, 160)), ("vehicle_line", (255, 190, 70))):
        rule = config.get(key, {})
        if not rule.get("enabled", True):
            continue
        start = _point(rule.get("start", [0.5, 0.0]), width, height)
        end = _point(rule.get("end", [0.5, 1.0]), width, height)
        cv2.line(output, start, end, color, 3)
        cv2.circle(output, start, 5, color, -1)
        cv2.circle(output, end, 5, color, -1)

    for track in tracks:
        x1, y1, x2, y2 = (int(value) for value in track.bbox)
        color = COLORS.get(track.label, (82, 220, 160))
        cv2.rectangle(output, (x1, y1), (x2, y2), color, 2)
        label = f"#{track.id} {track.label} {track.confidence:.0%}"
        label_size = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)[0]
        label_y = max(22, y1)
        cv2.rectangle(
            output,
            (x1, label_y - label_size[1] - 8),
            (x1 + label_size[0] + 10, label_y),
            color,
            -1,
        )
        cv2.putText(
            output,
            label,
            (x1 + 5, label_y - 4),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (15, 23, 35),
            1,
            cv2.LINE_AA,
        )

    panel_height = 82
    overlay = output.copy()
    cv2.rectangle(overlay, (0, 0), (width, panel_height), (12, 20, 31), -1)
    output = cv2.addWeighted(overlay, 0.82, output, 0.18, 0)
    cv2.putText(
        output,
        camera_name,
        (18, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.72,
        (235, 244, 255),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        output,
        f"{location}  |  {fps:.1f} FPS  |  {detector_name}",
        (18, 54),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.52,
        (135, 164, 190),
        1,
        cv2.LINE_AA,
    )
    timestamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    text_size = cv2.getTextSize(timestamp, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)[0]
    cv2.putText(
        output,
        timestamp,
        (width - text_size[0] - 18, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (235, 244, 255),
        1,
        cv2.LINE_AA,
    )
    return output


def placeholder_frame(name: str, message: str) -> np.ndarray:
    frame = np.zeros((360, 640, 3), dtype=np.uint8)
    frame[:] = (31, 24, 18)
    cv2.putText(
        frame, name, (28, 150), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (230, 238, 248), 2
    )
    cv2.putText(
        frame, message, (28, 195), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (130, 155, 180), 1
    )
    return frame
