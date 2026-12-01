from datetime import datetime, timezone

from app.event_engine import EventEngine
from vision.tracker import Track


def config():
    return {
        "person_line": {
            "enabled": True,
            "start": [0.5, 0.0],
            "end": [0.5, 1.0],
            "classes": ["person"],
            "cooldown_seconds": 0.2,
            "min_displacement_pixels": 5,
        },
        "vehicle_line": {"enabled": False},
        "zones": [],
        "unsafe_labels": [],
    }


def person_at(x, track_id=1):
    return Track(
        id=track_id,
        label="person",
        bbox=(x - 10, 20, x + 10, 150),
        confidence=0.9,
        hits=3,
    )


def test_line_crossing_emits_entry_and_exit_once():
    engine = EventEngine("cam-1", config())
    occurred = datetime.now(timezone.utc)

    engine.process([person_at(100)], (400, 200), 0.0, occurred)
    entries = engine.process([person_at(300)], (400, 200), 0.3, occurred)
    exits = engine.process([person_at(100)], (400, 200), 0.8, occurred)

    assert [event.event_type for event in entries] == ["ENTRY"]
    assert entries[0].count_delta == 1
    assert [event.event_type for event in exits] == ["EXIT"]
    assert exits[0].count_delta == -1


def test_restricted_zone_requires_dwell_and_deduplicates():
    zone_config = config()
    zone_config["zones"] = [
        {
            "id": "restricted",
            "name": "Restricted Yard",
            "type": "restricted",
            "polygon": [[0.2, 0.2], [0.8, 0.2], [0.8, 0.9], [0.2, 0.9]],
            "min_dwell_seconds": 1.5,
            "cooldown_seconds": 30,
        }
    ]
    engine = EventEngine("cam-1", zone_config)
    occurred = datetime.now(timezone.utc)
    track = person_at(200)

    assert engine.process([track], (400, 200), 0.0, occurred) == []
    assert engine.process([track], (400, 200), 1.0, occurred) == []
    events = engine.process([track], (400, 200), 1.6, occurred)
    assert [event.event_type for event in events] == ["RESTRICTED_AREA_INTRUSION"]
    assert engine.process([track], (400, 200), 2.0, occurred) == []


def test_unsafe_custom_model_label_emits_warning():
    unsafe_config = config()
    unsafe_config["unsafe_labels"] = ["no_helmet"]
    engine = EventEngine("cam-1", unsafe_config)
    track = Track(
        id=7,
        label="no_helmet",
        bbox=(100, 20, 160, 180),
        confidence=0.82,
        hits=3,
    )

    events = engine.process([track], (400, 200), 1.0, datetime.now(timezone.utc))
    assert events[0].event_type == "UNSAFE_ACTIVITY"
    assert events[0].severity == "warning"
    assert events[0].details["unsafe_label"] == "no_helmet"
