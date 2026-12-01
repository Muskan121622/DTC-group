from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from vision.tracker import Point, Track, point_distance


@dataclass(slots=True)
class EventCandidate:
    event_type: str
    severity: str
    track_id: int | None
    confidence: float
    direction: str | None = None
    count_delta: int = 0
    zone: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    dedup_window: float = 8.0


def orientation(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def point_on_segment(a: Point, b: Point, p: Point, epsilon: float = 1e-6) -> bool:
    return (
        min(a[0], b[0]) - epsilon <= p[0] <= max(a[0], b[0]) + epsilon
        and min(a[1], b[1]) - epsilon <= p[1] <= max(a[1], b[1]) + epsilon
        and abs(orientation(a, b, p)) <= epsilon
    )


def segments_intersect(a: Point, b: Point, c: Point, d: Point) -> bool:
    o1 = orientation(a, b, c)
    o2 = orientation(a, b, d)
    o3 = orientation(c, d, a)
    o4 = orientation(c, d, b)
    if ((o1 > 0 and o2 < 0) or (o1 < 0 and o2 > 0)) and (
        (o3 > 0 and o4 < 0) or (o3 < 0 and o4 > 0)
    ):
        return True
    return (
        (abs(o1) < 1e-6 and point_on_segment(a, b, c))
        or (abs(o2) < 1e-6 and point_on_segment(a, b, d))
        or (abs(o3) < 1e-6 and point_on_segment(c, d, a))
        or (abs(o4) < 1e-6 and point_on_segment(c, d, b))
    )


def point_in_polygon(point: Point, polygon: list[Point]) -> bool:
    inside = False
    x, y = point
    previous = polygon[-1]
    for current in polygon:
        x1, y1 = previous
        x2, y2 = current
        if (y1 > y) != (y2 > y):
            crossing_x = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < crossing_x:
                inside = not inside
        previous = current
    return inside


def normalized_point(point: list[float], size: tuple[int, int]) -> Point:
    width, height = size
    return (float(point[0]) * width, float(point[1]) * height)


class LineCrossingRule:
    def __init__(self, config: dict[str, Any], *, prefix: str) -> None:
        self.config = config
        self.prefix = prefix
        self.classes = {str(value) for value in config.get("classes", [])}
        self.cooldown = float(config.get("cooldown_seconds", 3.0))
        self.min_displacement = float(config.get("min_displacement_pixels", 18))
        self.history: dict[int, deque[tuple[Point, float]]] = {}
        self.last_crossing: dict[int, float] = {}

    def process(
        self, tracks: list[Track], size: tuple[int, int], now: float, occurred_at: datetime
    ) -> list[EventCandidate]:
        if not self.config.get("enabled", True):
            return []
        start = normalized_point(self.config.get("start", [0.5, 0.0]), size)
        end = normalized_point(self.config.get("end", [0.5, 1.0]), size)
        events: list[EventCandidate] = []

        for track in tracks:
            if track.label not in self.classes or not track.visible:
                continue
            current = track.foot_point
            history = self.history.setdefault(track.id, deque(maxlen=30))
            history.append((current, now))
            while history and now - history[0][1] > 1.0:
                history.popleft()
            if len(history) < 2:
                continue

            current_side = orientation(start, end, current)
            if current_side == 0:
                continue
            previous: tuple[Point, float] | None = None
            for point, timestamp in reversed(list(history)[:-1]):
                if now - timestamp > 1.0:
                    break
                previous_side = orientation(start, end, point)
                if (
                    previous_side * current_side < 0
                    and point_distance(point, current) >= self.min_displacement
                ):
                    previous = (point, timestamp)
                    break
            if previous is None:
                continue
            if not segments_intersect(previous[0], current, start, end):
                continue
            if now - self.last_crossing.get(track.id, -999.0) < self.cooldown:
                continue

            previous_side = orientation(start, end, previous[0])
            entry = previous_side > 0 > current_side
            direction = "ENTRY" if entry else "EXIT"
            event_type = f"{self.prefix}_{direction}" if self.prefix else direction
            self.last_crossing[track.id] = now
            events.append(
                EventCandidate(
                    event_type=event_type,
                    severity="info",
                    track_id=track.id,
                    confidence=track.confidence,
                    direction=direction,
                    count_delta=1 if entry else -1,
                    details={"label": track.label, "rule": "virtual_line_crossing"},
                    dedup_window=self.cooldown,
                )
            )

        active_ids = {track.id for track in tracks}
        for track_id in list(self.history):
            if track_id not in active_ids and now - self.last_crossing.get(track_id, now) > 2:
                self.history.pop(track_id, None)
                self.last_crossing.pop(track_id, None)
        return events


@dataclass(slots=True)
class ZoneState:
    entered_at: float
    last_seen: float
    alerted: bool = False


class ZoneRule:
    def __init__(self, zones: list[dict[str, Any]]) -> None:
        self.zones = zones
        self.states: dict[tuple[int, str], ZoneState] = {}

    def process(
        self, tracks: list[Track], size: tuple[int, int], now: float, occurred_at: datetime
    ) -> list[EventCandidate]:
        events: list[EventCandidate] = []
        visible_ids = {track.id for track in tracks if track.visible}

        for zone in self.zones:
            polygon = [normalized_point(point, size) for point in zone.get("polygon", [])]
            if len(polygon) < 3:
                continue
            zone_type = str(zone.get("type", "restricted"))
            zone_id = str(zone.get("id", zone.get("name", "zone")))
            zone_name = str(zone.get("name", zone_id))
            cooldown = float(zone.get("cooldown_seconds", 30))

            for track in tracks:
                if not track.visible or track.label != "person" and zone_type == "restricted":
                    continue
                if zone_type == "material" and track.label not in {
                    "car", "truck", "bus", "motorcycle"
                }:
                    continue
                key = (track.id, zone_id)
                inside = point_in_polygon(track.foot_point, polygon)
                state = self.states.get(key)

                if inside:
                    if state is None:
                        state = ZoneState(entered_at=now, last_seen=now)
                        self.states[key] = state
                    state.last_seen = now
                    if zone_type == "restricted" and not state.alerted:
                        dwell = float(zone.get("min_dwell_seconds", 1.5))
                        if now - state.entered_at >= dwell:
                            state.alerted = True
                            events.append(
                                EventCandidate(
                                    event_type="RESTRICTED_AREA_INTRUSION",
                                    severity="critical",
                                    track_id=track.id,
                                    confidence=track.confidence,
                                    zone=zone_name,
                                    details={
                                        "zone_id": zone_id,
                                        "dwell_seconds": round(now - state.entered_at, 2),
                                        "rule": "zone_dwell",
                                    },
                                    dedup_window=cooldown,
                                )
                            )
                elif zone_type == "restricted":
                    self.states.pop(key, None)

        for key in list(self.states):
            if key[0] not in visible_ids:
                self.states.pop(key, None)
        return events

    def recent_material_zone(self, track_id: int, now: float, window: float) -> str | None:
        for (candidate_track_id, zone_id), state in self.states.items():
            if candidate_track_id != track_id:
                continue
            if now - state.last_seen <= window:
                for zone in self.zones:
                    if str(zone.get("id", zone.get("name", "zone"))) == zone_id:
                        if zone.get("type") == "material":
                            return str(zone.get("name", zone_id))
        return None


class UnsafeLabelRule:
    def __init__(self, labels: list[str]) -> None:
        self.labels = {str(label) for label in labels}
        self.last_event: dict[tuple[int, str], float] = {}

    def process(
        self, tracks: list[Track], now: float, occurred_at: datetime
    ) -> list[EventCandidate]:
        events: list[EventCandidate] = []
        for track in tracks:
            if not track.visible or track.label not in self.labels:
                continue
            key = (track.id, track.label)
            if now - self.last_event.get(key, -999.0) < 20:
                continue
            self.last_event[key] = now
            events.append(
                EventCandidate(
                    event_type="UNSAFE_ACTIVITY",
                    severity="warning",
                    track_id=track.id,
                    confidence=track.confidence,
                    details={"unsafe_label": track.label, "rule": "custom_model_label"},
                    dedup_window=20,
                )
            )
        return events


class EventEngine:
    def __init__(self, camera_id: str, config: dict[str, Any]) -> None:
        self.camera_id = camera_id
        self.person_line = LineCrossingRule(config.get("person_line", {}), prefix="")
        self.vehicle_line = LineCrossingRule(config.get("vehicle_line", {}), prefix="VEHICLE")
        self.zones = ZoneRule(config.get("zones", []))
        self.unsafe = UnsafeLabelRule(config.get("unsafe_labels", []))
        self.material_window = float(config.get("material_exit_window_seconds", 120))

    def process(
        self,
        tracks: list[Track],
        size: tuple[int, int],
        now: float,
        occurred_at: datetime | None = None,
    ) -> list[EventCandidate]:
        occurred_at = occurred_at or datetime.now(timezone.utc)
        events = self.person_line.process(tracks, size, now, occurred_at)
        events.extend(self.vehicle_line.process(tracks, size, now, occurred_at))
        events.extend(self.zones.process(tracks, size, now, occurred_at))
        events.extend(self.unsafe.process(tracks, now, occurred_at))

        for event in list(events):
            if event.event_type != "VEHICLE_EXIT" or event.track_id is None:
                continue
            zone = self.zones.recent_material_zone(event.track_id, now, self.material_window)
            if zone:
                events.append(
                    EventCandidate(
                        event_type="MATERIAL_MOVEMENT_REVIEW",
                        severity="warning",
                        track_id=event.track_id,
                        confidence=event.confidence,
                        zone=zone,
                        details={
                            "rule": "material_zone_then_vehicle_exit",
                            "authorization": "not_checked",
                            "requires_human_review": True,
                        },
                        dedup_window=30,
                    )
                )
        return events
