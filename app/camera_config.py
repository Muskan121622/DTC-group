from __future__ import annotations

from typing import Any


def default_camera_config() -> dict[str, Any]:
    """Resolution-independent starter rules for a gate camera."""

    return {
        "person_line": {
            "enabled": True,
            "start": [0.42, 0.05],
            "end": [0.42, 0.95],
            "classes": ["person"],
            "cooldown_seconds": 3.0,
            "min_displacement_pixels": 18,
        },
        "vehicle_line": {
            "enabled": True,
            "start": [0.42, 0.05],
            "end": [0.42, 0.95],
            "classes": ["car", "truck", "bus", "motorcycle"],
            "cooldown_seconds": 4.0,
            "min_displacement_pixels": 24,
        },
        "zones": [
            {
                "id": "material-yard",
                "name": "Material Yard",
                "type": "material",
                "polygon": [[0.58, 0.18], [0.96, 0.18], [0.96, 0.88], [0.58, 0.88]],
                "cooldown_seconds": 30,
            },
            {
                "id": "restricted-zone",
                "name": "Restricted Perimeter",
                "type": "restricted",
                "polygon": [[0.58, 0.18], [0.96, 0.18], [0.96, 0.88], [0.58, 0.88]],
                "min_dwell_seconds": 1.5,
                "cooldown_seconds": 30,
            },
        ],
        "unsafe_labels": ["no_helmet", "no_vest", "smoking", "fall"],
        "material_exit_window_seconds": 120,
        "anpr_enabled": True,
        "anpr_cooldown_seconds": 30,
    }


def merge_camera_config(config: dict[str, Any] | None) -> dict[str, Any]:
    defaults = default_camera_config()
    if not config:
        return defaults
    merged = {**defaults, **config}
    for key in ("person_line", "vehicle_line"):
        merged[key] = {**defaults[key], **config.get(key, {})}
    return merged
