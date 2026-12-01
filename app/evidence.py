from __future__ import annotations

import shutil
import subprocess
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


class EvidenceStore:
    def __init__(self, root: Path, jpeg_quality: int = 82) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.jpeg_quality = jpeg_quality

    def encode_jpeg(self, frame: np.ndarray, quality: int | None = None) -> bytes:
        success, encoded = cv2.imencode(
            ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality or self.jpeg_quality]
        )
        if not success:
            raise RuntimeError("Could not encode frame as JPEG")
        return encoded.tobytes()

    def save_snapshot(self, camera_id: str, event_id: str, frame: np.ndarray) -> str:
        relative = Path("events") / camera_id / f"{event_id}.jpg"
        absolute = self._safe_path(relative)
        absolute.parent.mkdir(parents=True, exist_ok=True)
        absolute.write_bytes(self.encode_jpeg(frame))
        return relative.as_posix()

    def save_clip(
        self, camera_id: str, event_id: str, frames: list[bytes], fps: int
    ) -> str:
        if not frames:
            raise ValueError("Cannot save an empty clip")
        relative = Path("events") / camera_id / f"{event_id}.mp4"
        absolute = self._safe_path(relative)
        absolute.parent.mkdir(parents=True, exist_ok=True)
        first = cv2.imdecode(np.frombuffer(frames[0], dtype=np.uint8), cv2.IMREAD_COLOR)
        if first is None:
            raise RuntimeError("Could not decode first clip frame")
        height, width = first.shape[:2]
        used_codec = "avc1"
        writer = cv2.VideoWriter(
            str(absolute), cv2.VideoWriter_fourcc(*"avc1"), fps, (width, height)
        )
        if not writer.isOpened():
            used_codec = "mp4v"
            writer = cv2.VideoWriter(
                str(absolute), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height)
            )
        if not writer.isOpened():
            raise RuntimeError("Could not open video writer")
        try:
            for encoded in frames:
                frame = cv2.imdecode(np.frombuffer(encoded, dtype=np.uint8), cv2.IMREAD_COLOR)
                if frame is not None:
                    writer.write(frame)
        finally:
            writer.release()
        if used_codec != "avc1" and shutil.which("ffmpeg"):
            transcoded = absolute.with_suffix(".h264.mp4")
            result = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(absolute),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    str(transcoded),
                ],
                capture_output=True,
            )
            if result.returncode == 0 and transcoded.exists() and transcoded.stat().st_size >= 1024:
                transcoded.replace(absolute)
            else:
                transcoded.unlink(missing_ok=True)
        if absolute.stat().st_size < 1024:
            raise RuntimeError("Encoded clip is unexpectedly small; video writer may have failed")
        return relative.as_posix()

    def resolve(self, relative_path: str) -> Path:
        return self._safe_path(Path(relative_path))

    def _safe_path(self, relative: Path) -> Path:
        candidate = (self.root / relative).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError("Evidence path escapes the evidence directory")
        return candidate


@dataclass(slots=True)
class ActiveClip:
    frames: list[bytes]
    started_at: float
    ends_at: float
    next_frame_at: float


class ClipRecorder:
    """Compressed pre/post-event buffer with bounded memory use."""

    def __init__(
        self,
        *,
        fps: int,
        seconds_before: float,
        seconds_after: float,
        max_width: int = 640,
    ) -> None:
        self.fps = fps
        self.seconds_before = seconds_before
        self.seconds_after = seconds_after
        self.max_width = max_width
        self.interval = 1.0 / fps
        self.prebuffer: deque[tuple[float, bytes]] = deque()
        self.active: dict[str, ActiveClip] = {}
        self.last_sample = 0.0

    def observe(self, frame: np.ndarray, now: float) -> None:
        if now - self.last_sample < self.interval:
            return
        self.last_sample = now
        height, width = frame.shape[:2]
        if width > self.max_width:
            scale = self.max_width / width
            frame = cv2.resize(frame, None, fx=scale, fy=scale)
        success, encoded = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
        if not success:
            return
        payload = encoded.tobytes()
        self.prebuffer.append((now, payload))
        cutoff = now - self.seconds_before
        while self.prebuffer and self.prebuffer[0][0] < cutoff:
            self.prebuffer.popleft()
        for clip in self.active.values():
            if now >= clip.next_frame_at:
                clip.frames.append(payload)
                clip.next_frame_at = now + self.interval

    def start(self, event_id: str, now: float) -> None:
        if event_id in self.active:
            return
        self.active[event_id] = ActiveClip(
            frames=[payload for _, payload in self.prebuffer],
            started_at=now,
            ends_at=now + self.seconds_after,
            next_frame_at=now + self.interval,
        )

    def finish_due(self, now: float) -> list[tuple[str, list[bytes]]]:
        completed: list[tuple[str, list[bytes]]] = []
        for event_id, clip in list(self.active.items()):
            if now >= clip.ends_at:
                completed.append((event_id, clip.frames))
                self.active.pop(event_id, None)
        return completed

    def close(self) -> None:
        self.prebuffer.clear()
        self.active.clear()
